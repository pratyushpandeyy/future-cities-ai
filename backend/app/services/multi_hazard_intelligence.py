"""Stage 12.8 — Integrated Heat & Air-Quality Multi-Hazard Intelligence Service.

Brings together existing Stage 6/7/12.5 heat & vulnerability evidence and Stage 12.6
air-quality evidence into a scientifically defensible multi-dimensional profile.

Core scientific guardrails:
- NO unsupported composite multi-hazard score (`combined_multi_hazard_score = None`,
  `combined_score_status = "not_implemented_scientifically_unsupported"`).
- Heat and Air Quality remain strictly separated dimensions with explicit native
  spatial resolutions and reference periods.
- CAMS (~10–40 km native) is NEVER upsampled to ward or H3 r8 precision; shared CAMS
  grid-node support across wards/administrative units is explicitly computed and disclosed.
- Four descriptive evidence combinations (plus `insufficient_evidence`) reuse documented
  thresholds (Stage 7 API >= 55 / Heat Hazard >= 55; CPCB-method AQI > 100 / US AQI > 100 /
  CPCB 24h NAAQS PM2.5 > 60 or PM10 > 100 µg/m³) and are explicitly labelled contextual
  (non-contemporaneous and non-co-located) rather than medical/epidemiological risk classes.
"""

from __future__ import annotations

import asyncio
from functools import lru_cache
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.services.adaptation_prioritisation import (
    _validate_ssp,
    get_adaptation_priority_ward_detail,
)
from app.services.admin_analytics_aggregation import get_admin_unit_profile
from app.services.air_quality_intelligence import (
    CAMS_NATIVE_RESOLUTION_TEXT,
    SOURCE_ATTRIBUTION_DISCLAIMER,
    AqiReading,
    CamsGridNodeSnapshot,
    HistoricalAirQualitySummary,
    MonitoringStationRecord,
    fetch_cams_historical_summary,
    fetch_cams_node_snapshot,
    get_nearest_caaqms_stations,
    nearest_cams_grid_node,
)
from app.services.providers.open_meteo_client import OpenMeteoClient
from app.services.urban_ward_aggregation import (
    CompletenessStatus,
    get_urban_ward_detail,
    list_urban_wards,
)

MultiHazardCombinationKey = Literal[
    "elevated_heat_and_elevated_aq",
    "elevated_heat_and_lower_aq",
    "lower_heat_and_elevated_aq",
    "neither_elevated",
    "insufficient_evidence",
]

COMBINATION_LABELS: dict[MultiHazardCombinationKey, str] = {
    "elevated_heat_and_elevated_aq": "Elevated heat hazard + elevated air-pollution estimate",
    "elevated_heat_and_lower_aq": "Elevated heat hazard + lower air-pollution estimate",
    "lower_heat_and_elevated_aq": "Lower heat hazard + elevated air-pollution estimate",
    "neither_elevated": "Neither heat hazard nor air-quality estimate is elevated",
    "insufficient_evidence": "Insufficient evidence to classify both dimensions",
}

MULTI_HAZARD_GUARDRAILS: tuple[str, ...] = (
    "No single combined multi-hazard score is calculated: combining future CMIP6 heat projections, static Landsat ΔLST, and coarse live CAMS AQI into one weighted number is not scientifically supportable.",
    "Heat and air-quality dimensions have mismatched spatial resolutions (ward/H3 r8 ~0.74 km² & CMIP6 ~4.5 km vs. CAMS ~40 km native) and mismatched time periods (20-year CMIP6 period + 2021–2025 Track B vs. live/rolling 1-year CAMS).",
    "Descriptive combinations are contextual screening indicators, NOT contemporaneous exposures, medical diagnoses, or epidemiological risk classifications.",
    "CAMS-derived Indian AQI is a 'CPCB-method-derived AQI estimate (based on CAMS)', NOT an official CPCB-observed station AQI.",
    "Coincident heat and pollution signals do not establish a causal relationship or identify emission sources (PM10 is not road dust; PM2.5 is not vehicle emissions).",
)


class HeatDimensionEvidence(BaseModel):
    geography_scope: Literal["gba_ward", "metro_admin_unit"]
    scenario: str
    resolved_ssp: str | None = None
    ssp_label: str | None = None
    model: str
    year: int
    resolved_climate_period: str | None = None
    month: int
    heat_hazard_score: float | None = None
    composite_vulnerability_score: float | None = None
    heat_sensitivity_score: float | None = None
    green_cooling_score: float | None = None
    population_exposure_score: float | None = None
    predicted_delta_lst_c: float | None = None
    delta_lst_note: str = (
        "Static 2021–2025 daytime (~10:30 AM) scene-relative Landsat ΔLST; NOT 2m air temperature or UTCI."
    )
    adaptation_priority_score: float | None = None
    adaptation_priority_category: str | None = None
    adaptation_priority_status: Literal["available_gba_ward", "not_available_gba_wards_only"]
    spatial_resolution: str
    temporal_basis: str
    completeness_status: CompletenessStatus
    is_elevated_heat_hazard: bool | None = None
    is_elevated_adaptation_priority: bool | None = None
    heat_vulnerability_context: str = ""
    is_elevated_heat: bool | None = None
    elevation_basis: str


class AirQualityDimensionEvidence(BaseModel):
    cams_grid_node_id: str
    cams_grid_latitude: float
    cams_grid_longitude: float
    cams_native_resolution: str = CAMS_NATIVE_RESOLUTION_TEXT
    shared_gba_ward_count_on_node: int | None = None
    shared_spatial_support_disclosure: str
    averaging_period_note: str = (
        "Live CAMS PM2.5/PM10 snapshots are instantaneous hourly model estimates and are NEVER "
        "compared against CPCB 24-hour NAAQS thresholds. CPCB 24-hour standards (>60 µg/m³ PM2.5, "
        ">100 µg/m³ PM10) are evaluated strictly against complete (>=18h) 24-hour daily CAMS means."
    )
    cams_snapshot: CamsGridNodeSnapshot
    rolling_one_year_archive: HistoricalAirQualitySummary
    nearest_monitoring_stations: list[MonitoringStationRecord]
    station_representativeness_note: str
    dominant_pollutant_note: str | None = None
    completeness_status: CompletenessStatus
    is_elevated_aq: bool | None = None
    elevation_basis: str


class MultiHazardCombinationAssessment(BaseModel):
    combination_key: MultiHazardCombinationKey
    combination_label: str
    is_contextual_only: bool = True
    spatial_compatibility: Literal["mismatched_coarse_cams_vs_local_heat"] = (
        "mismatched_coarse_cams_vs_local_heat"
    )
    spatial_compatibility_note: str
    temporal_compatibility: Literal["contextual_non_contemporaneous"] = (
        "contextual_non_contemporaneous"
    )
    temporal_compatibility_note: str
    combined_multi_hazard_score: None = None
    combined_score_status: Literal["not_implemented_scientifically_unsupported"] = (
        "not_implemented_scientifically_unsupported"
    )
    combined_score_rationale: str = (
        "A single combined heat + air-quality numerical score is intentionally NOT computed "
        "because the inputs span incompatible units, spatial supports (~0.74 km² / ~4.5 km vs. ~40 km), "
        "and time horizons (20-year future projections vs. live/1-year retrospective atmospheric model)."
    )
    evidence_confidence: Literal["moderate", "low"]
    evidence_confidence_rationale: str
    missing_information: list[str] = Field(default_factory=list)


class MultiHazardProfileResponse(BaseModel):
    city: str = "bengaluru"
    geography_scope: Literal["gba_ward", "metro_admin_unit"]
    admin_level: str
    unit_id: str
    unit_name: str
    parent_jurisdiction: str | None = None
    area_km2: float
    centroid_latitude: float
    centroid_longitude: float
    heat: HeatDimensionEvidence
    air_quality: AirQualityDimensionEvidence
    combined_interpretation: MultiHazardCombinationAssessment
    source_attribution_disclaimer: str = SOURCE_ATTRIBUTION_DISCLAIMER
    scientific_guardrails: list[str] = Field(
        default_factory=lambda: list(MULTI_HAZARD_GUARDRAILS)
    )


class MultiHazardComparisonResponse(BaseModel):
    city: str = "bengaluru"
    scope: str
    unit_a: MultiHazardProfileResponse
    unit_b: MultiHazardProfileResponse
    shared_cams_grid_cell: bool
    heat_comparison_note: str
    air_quality_comparison_note: str
    scientific_guardrails: list[str] = Field(
        default_factory=lambda: list(MULTI_HAZARD_GUARDRAILS)
    )


@lru_cache(maxsize=1)
def _gba_ward_counts_by_cams_node() -> dict[str, int]:
    """Count how many of the 369 official GBA wards map to each coarse ~40 km CAMS grid node."""
    counts: dict[str, int] = {}
    for w in list_urban_wards().wards:
        nid, _, _ = nearest_cams_grid_node(w.centroid_latitude, w.centroid_longitude)
        counts[nid] = counts.get(nid, 0) + 1
    return counts


def classify_multi_hazard_combination(
    *,
    is_elevated_heat: bool | None,
    is_elevated_aq: bool | None,
    heat_completeness: CompletenessStatus,
    aq_completeness: CompletenessStatus,
    heat_temporal_basis: str,
    aq_temporal_basis: str,
    heat_spatial_res: str,
    cams_node_id: str,
    shared_ward_count: int | None = None,
) -> MultiHazardCombinationAssessment:
    """Deterministically classify the 4 descriptive heat + AQ evidence combinations without a composite score."""
    missing_info: list[str] = [
        "No authenticated ground-monitoring station readings (CPCB/KSPCB CAAQMS live feed requires OPENAQ_API_KEY).",
        "No contemporaneous street-level or indoor heat-and-pollution co-exposure measurements.",
        "No local epidemiological or health-outcome data linking combined exposures to mortality/morbidity.",
    ]
    if is_elevated_heat is None:
        missing_info.insert(0, "Heat hazard and priority indicators are unavailable for this area.")
    if is_elevated_aq is None:
        missing_info.insert(0, "CAMS atmospheric-model air-quality snapshot is unavailable.")

    if is_elevated_heat is None or is_elevated_aq is None:
        key: MultiHazardCombinationKey = "insufficient_evidence"
    elif is_elevated_heat and is_elevated_aq:
        key = "elevated_heat_and_elevated_aq"
    elif is_elevated_heat and not is_elevated_aq:
        key = "elevated_heat_and_lower_aq"
    elif not is_elevated_heat and is_elevated_aq:
        key = "lower_heat_and_elevated_aq"
    else:
        key = "neither_elevated"

    # Confidence is capped at "moderate" (never "high") because CAMS is coarse ~40 km modelled AQ
    if (
        key == "insufficient_evidence"
        or heat_completeness == "unavailable"
        or aq_completeness == "unavailable"
    ):
        conf: Literal["moderate", "low"] = "low"
        conf_rat = (
            "Low confidence: one or more primary heat or air-quality evidence dimensions are unavailable."
        )
    elif heat_completeness == "partial" or aq_completeness == "partial":
        conf = "low"
        conf_rat = (
            "Low confidence: partial spatial/temporal coverage combined with coarse (~40 km) modelled air quality."
        )
    else:
        conf = "moderate"
        conf_rat = (
            "Moderate contextual confidence: heat indicators have full spatial coverage, while air quality "
            f"reflects coarse regional CAMS node {cams_node_id} (~40 km native, not station-observed)."
        )

    shared_str = (
        f" ({shared_ward_count} of 369 GBA wards share this exact CAMS node)"
        if shared_ward_count is not None
        else ""
    )

    return MultiHazardCombinationAssessment(
        combination_key=key,
        combination_label=COMBINATION_LABELS[key],
        spatial_compatibility_note=(
            f"Spatial mismatch: heat uses {heat_spatial_res}, whereas air quality uses coarse "
            f"CAMS node {cams_node_id} (~40 km native){shared_str}. Not spatially co-located at ward scale."
        ),
        temporal_compatibility_note=(
            f"Temporal mismatch (contextual only): heat reflects {heat_temporal_basis}, whereas air quality "
            f"reflects {aq_temporal_basis}. Do not interpret as contemporaneous real-time co-exposure."
        ),
        evidence_confidence=conf,
        evidence_confidence_rationale=conf_rat,
        missing_information=missing_info,
    )


def _evaluate_aq_elevation(
    snap: CamsGridNodeSnapshot,
    hist: HistoricalAirQualitySummary,
) -> tuple[bool | None, str, str | None]:
    """Evaluate AQ elevation using averaging-period-compatible documented thresholds.

    Instantaneous hourly CAMS PM2.5/PM10 snapshots are NEVER compared directly against
    CPCB 24-hour NAAQS standards (60 / 100 µg/m³). Those 24-hour thresholds are only
    applied to genuine >=18h daily-mean CAMS values from the retrospective archive.
    """
    us_aqi = next((a.value for a in snap.aqi_readings if a.system == "us_epa_aqi"), None)
    cpcb_naqi = hist.latest_24h_cpcb_naqi
    pm25_24h = hist.latest_24h_pm25_mean_ug_m3
    pm10_24h = hist.latest_24h_pm10_mean_ug_m3
    day_24h = hist.latest_24h_date

    if (
        snap.status == "unavailable"
        and (cpcb_naqi is None or cpcb_naqi.value is None)
        and pm25_24h is None
        and pm10_24h is None
    ):
        return (None, "Air-quality model snapshot and rolling 1-year archive are unavailable.", None)

    triggers: list[str] = []
    if cpcb_naqi and cpcb_naqi.value is not None and cpcb_naqi.value > 100.0:
        triggers.append(
            f"CPCB-method-derived AQI estimate (based on CAMS 24h/8h archive) is {cpcb_naqi.value:.0f} "
            f"({cpcb_naqi.category}, >100 Moderate threshold; dominant: {cpcb_naqi.dominant_pollutant})"
        )
    if us_aqi is not None and us_aqi > 100.0:
        triggers.append(f"live CAMS US EPA AQI is {us_aqi:.0f} (>100 USG threshold)")
    if pm25_24h is not None and pm25_24h > 60.0:
        triggers.append(
            f"CAMS 24-hour daily-mean PM2.5 ({day_24h or 'latest complete day'}, >=18h valid) is "
            f"{pm25_24h:.1f} µg/m³ (>60 µg/m³ CPCB 24h NAAQS)"
        )
    if pm10_24h is not None and pm10_24h > 100.0:
        triggers.append(
            f"CAMS 24-hour daily-mean PM10 ({day_24h or 'latest complete day'}, >=18h valid) is "
            f"{pm10_24h:.1f} µg/m³ (>100 µg/m³ CPCB 24h NAAQS)"
        )

    dom_note = (
        f"Dominant pollutant in 24h/8h CPCB-method CAMS estimate: {cpcb_naqi.dominant_pollutant} "
        f"(sub-index {cpcb_naqi.value:.0f}, {cpcb_naqi.category})."
        if cpcb_naqi and cpcb_naqi.value is not None and cpcb_naqi.dominant_pollutant
        else None
    )

    no_24h_caveat = (
        " (24-hour CAMS daily averages unavailable; instantaneous hourly PM2.5/PM10 are not compared against 24h NAAQS.)"
        if pm25_24h is None and pm10_24h is None
        else ""
    )

    if triggers:
        return (
            True,
            "Elevated regional CAMS air-pollution estimate: " + "; ".join(triggers) + "." + no_24h_caveat,
            dom_note,
        )
    if us_aqi is None and (cpcb_naqi is None or cpcb_naqi.value is None) and pm25_24h is None and pm10_24h is None:
        return (
            None,
            "No averaging-period-compatible AQI or 24-hour daily-mean PM values are available to classify elevation."
            + no_24h_caveat,
            dom_note,
        )
    return (
        False,
        "Below documented elevated thresholds (CPCB-method 24h/8h CAMS AQI <= 100, US AQI <= 100, "
        "24h daily-mean PM2.5 <= 60 µg/m³, 24h daily-mean PM10 <= 100 µg/m³)." + no_24h_caveat,
        dom_note,
    )


async def _build_aq_dimension(
    *,
    unit_name: str,
    lat: float,
    lon: float,
    include_historical: bool,
    shared_ward_count: int | None,
    client: OpenMeteoClient | None = None,
) -> AirQualityDimensionEvidence:
    node_id, nlat, nlon = nearest_cams_grid_node(lat, lon)
    om = client or OpenMeteoClient(timeout_seconds=10.0)
    snap = await fetch_cams_node_snapshot(node_id, nlat, nlon, client=om)
    if include_historical:
        hist = await fetch_cams_historical_summary(node_id, nlat, nlon, days_back=365, client=om)
    else:
        hist = HistoricalAirQualitySummary(
            status="unavailable",
            grid_node_id=node_id,
            start_date="",
            end_date="",
            retrieved_at_utc=snap.retrieved_at_utc,
            unavailable_reason="Rolling 1-year archive omitted by request parameter.",
        )

    if hist.latest_24h_cpcb_naqi and hist.latest_24h_cpcb_naqi.value is not None:
        snap = snap.model_copy(
            update={
                "aqi_readings": [
                    *snap.aqi_readings,
                    AqiReading(
                        system="indian_national_aqi_cpcb",
                        label="CPCB-method-derived AQI estimate (based on CAMS)",
                        value=hist.latest_24h_cpcb_naqi.value,
                        category=hist.latest_24h_cpcb_naqi.category,
                        dominant_pollutant=hist.latest_24h_cpcb_naqi.dominant_pollutant,
                        provider="Derived from Open-Meteo CAMS 24h/8h archive via CPCB breakpoint tables (NOT CPCB-observed station AQI)",
                        measurement_category="derived_estimate",
                        methodology_note=hist.latest_24h_cpcb_naqi.methodology,
                        status=hist.latest_24h_cpcb_naqi.status,
                    ),
                ]
            }
        )

    is_elev_aq, elev_basis, dom_note = _evaluate_aq_elevation(snap, hist)
    stations = get_nearest_caaqms_stations(lat, lon, limit=3)
    nearest_dist = stations[0].distance_km if stations else None
    shared_suffix = (
        f" {shared_ward_count} of 369 GBA wards share this exact CAMS grid node."
        if shared_ward_count is not None
        else ""
    )
    return AirQualityDimensionEvidence(
        cams_grid_node_id=node_id,
        cams_grid_latitude=nlat,
        cams_grid_longitude=nlon,
        shared_gba_ward_count_on_node=shared_ward_count,
        shared_spatial_support_disclosure=(
            f"Regional atmospheric context only: {unit_name} maps to coarse CAMS grid node "
            f"{node_id} ({nlat:.2f}°N, {nlon:.2f}°E; ~40 km native).{shared_suffix} "
            "This is shared model support, NOT an independently measured ward pollution value."
        ),
        cams_snapshot=snap,
        rolling_one_year_archive=hist,
        nearest_monitoring_stations=stations,
        station_representativeness_note=(
            f"Nearest CPCB/KSPCB CAAQMS ground station is {stations[0].name} ({nearest_dist} km away; "
            f"status: {stations[0].observation_status}). A point station does NOT represent area-wide pollution across {unit_name}."
            if stations
            else "No CPCB/KSPCB CAAQMS stations mapped nearby."
        ),
        dominant_pollutant_note=dom_note,
        completeness_status=snap.status,
        is_elevated_aq=is_elev_aq,
        elevation_basis=elev_basis,
    )


async def get_ward_multi_hazard_profile(
    ward_uid: str,
    *,
    year: int = 2050,
    scenario: str = "ssp245",
    model: str | None = None,
    month: int = 4,
    include_historical: bool = True,
    client: OpenMeteoClient | None = None,
) -> MultiHazardProfileResponse:
    norm_uid = ward_uid.strip().lower()
    norm_scen = _validate_ssp(scenario)
    norm_mod = (model or "").strip() or None

    ward_detail = get_urban_ward_detail(
        norm_uid, year=year, scenario=norm_scen, model=norm_mod, month=month
    )
    ap_detail = get_adaptation_priority_ward_detail(
        norm_uid, year=year, scenario=norm_scen, model=norm_mod, month=month
    )
    w = ward_detail.ward
    m = ward_detail.metrics

    haz = m.vulnerability.heat_hazard.value
    api_score = ap_detail.priority_score
    comp_vuln = m.vulnerability.composite_vulnerability.value
    sens_val = m.vulnerability.heat_sensitivity.value
    cool_val = m.vulnerability.green_cooling.value
    exp_val = m.vulnerability.population_exposure.value

    is_elev_heat_hazard: bool | None = None if haz is None else (haz >= 55.0)
    is_elev_api: bool | None = None if api_score is None else (api_score >= 55.0)
    vuln_context = (
        f"Composite thermal vulnerability={comp_vuln:.1f}/100, surface sensitivity={sens_val:.1f}/100, "
        f"green/blue cooling={cool_val:.1f}/100, 2020 population exposure={exp_val:.1f}/100 "
        "(tracked separately from CMIP6 climate heat hazard and Stage 7 adaptation priority)."
        if all(v is not None for v in (comp_vuln, sens_val, cool_val, exp_val))
        else f"Partial vulnerability context (composite={comp_vuln}, sensitivity={sens_val}, cooling={cool_val}, exposure={exp_val})."
    )
    if is_elev_heat_hazard is None:
        heat_basis = (
            "CMIP6 Heat Hazard is unavailable; Stage 7 Adaptation Priority Index "
            f"({api_score if api_score is not None else 'unavailable'}) is tracked separately and does not substitute for climate hazard."
        )
    elif is_elev_heat_hazard:
        heat_basis = (
            f"Elevated CMIP6 heat hazard ({haz:.1f}/100, >=55.0 threshold). "
            f"Separately, Stage 7 Adaptation Priority Index is {api_score:.1f}/100 ({ap_detail.priority_category})."
            if api_score is not None
            else f"Elevated CMIP6 heat hazard ({haz:.1f}/100, >=55.0 threshold)."
        )
    else:
        heat_basis = (
            f"Lower CMIP6 heat hazard ({haz:.1f}/100, <55.0 threshold). "
            f"Separately, Stage 7 Adaptation Priority Index is {api_score:.1f}/100 ({ap_detail.priority_category}, tracked independently)."
            if api_score is not None
            else f"Lower CMIP6 heat hazard ({haz:.1f}/100, <55.0 threshold)."
        )

    heat_ev = HeatDimensionEvidence(
        geography_scope="gba_ward",
        scenario=ap_detail.scenario,
        resolved_ssp=ap_detail.resolved_ssp,
        ssp_label=ap_detail.ssp_label,
        model=ap_detail.model,
        year=ap_detail.year,
        resolved_climate_period=m.cmip6.resolved_climate_period,
        month=month,
        heat_hazard_score=haz,
        composite_vulnerability_score=comp_vuln,
        heat_sensitivity_score=sens_val,
        green_cooling_score=cool_val,
        population_exposure_score=exp_val,
        predicted_delta_lst_c=m.track_b_lst.predicted_delta_lst_c.value,
        adaptation_priority_score=api_score,
        adaptation_priority_category=ap_detail.priority_category,
        adaptation_priority_status="available_gba_ward",
        spatial_resolution="GBA ward aggregate of H3 r8 (~0.74 km²) + CMIP6 ~4.5 km native",
        temporal_basis=f"CMIP6 {m.cmip6.resolved_climate_period or year} ({ap_detail.scenario.upper()}, month {month}) + static 2021–2025 Track B ΔLST",
        completeness_status=ap_detail.data_completeness,
        is_elevated_heat_hazard=is_elev_heat_hazard,
        is_elevated_adaptation_priority=is_elev_api,
        heat_vulnerability_context=vuln_context,
        is_elevated_heat=is_elev_heat_hazard,
        elevation_basis=heat_basis,
    )

    node_counts = _gba_ward_counts_by_cams_node()
    node_id, _, _ = nearest_cams_grid_node(w.centroid_latitude, w.centroid_longitude)
    aq_ev = await _build_aq_dimension(
        unit_name=w.ward_name,
        lat=w.centroid_latitude,
        lon=w.centroid_longitude,
        include_historical=include_historical,
        shared_ward_count=node_counts.get(node_id, 1),
        client=client,
    )

    aq_time_str = (
        f"live CAMS snapshot ({aq_ev.cams_snapshot.observation_time_utc or 'UTC'}) + "
        f"rolling 1-year archive ({aq_ev.rolling_one_year_archive.start_date} to {aq_ev.rolling_one_year_archive.end_date})"
        if aq_ev.rolling_one_year_archive.start_date
        else f"live CAMS snapshot ({aq_ev.cams_snapshot.observation_time_utc or 'UTC'})"
    )
    combined = classify_multi_hazard_combination(
        is_elevated_heat=heat_ev.is_elevated_heat,
        is_elevated_aq=aq_ev.is_elevated_aq,
        heat_completeness=heat_ev.completeness_status,
        aq_completeness=aq_ev.completeness_status,
        heat_temporal_basis=heat_ev.temporal_basis,
        aq_temporal_basis=aq_time_str,
        heat_spatial_res=heat_ev.spatial_resolution,
        cams_node_id=aq_ev.cams_grid_node_id,
        shared_ward_count=aq_ev.shared_gba_ward_count_on_node,
    )

    return MultiHazardProfileResponse(
        geography_scope="gba_ward",
        admin_level="gba_ward",
        unit_id=w.gba_ward_uid,
        unit_name=w.ward_name,
        parent_jurisdiction=f"GBA {w.corporation} Corporation",
        area_km2=w.ward_area_km2,
        centroid_latitude=w.centroid_latitude,
        centroid_longitude=w.centroid_longitude,
        heat=heat_ev,
        air_quality=aq_ev,
        combined_interpretation=combined,
    )


async def get_admin_unit_multi_hazard_profile(
    level: str,
    unit_id: str,
    *,
    year: int = 2050,
    scenario: str = "ssp245",
    model: str | None = None,
    month: int = 4,
    include_historical: bool = True,
    client: OpenMeteoClient | None = None,
) -> MultiHazardProfileResponse:
    prof = get_admin_unit_profile(
        level=level, unit_id=unit_id, year=year, scenario=scenario, model=model, month=month
    )
    u = prof.unit
    m = prof.metrics

    haz = m.vulnerability.heat_hazard.value
    comp = m.vulnerability.composite_vulnerability.value
    sens_val = m.vulnerability.heat_sensitivity.value
    cool_val = m.vulnerability.green_cooling.value
    exp_val = m.vulnerability.population_exposure.value

    is_elev_heat_hazard: bool | None = None if haz is None else (haz >= 55.0)
    vuln_context = (
        f"Composite thermal vulnerability={comp:.1f}/100, surface sensitivity={sens_val:.1f}/100, "
        f"green/blue cooling={cool_val:.1f}/100, 2020 population exposure={exp_val:.1f}/100 "
        "(tracked separately from CMIP6 climate heat hazard)."
        if all(v is not None for v in (comp, sens_val, cool_val, exp_val))
        else f"Partial vulnerability context (composite={comp}, sensitivity={sens_val}, cooling={cool_val}, exposure={exp_val})."
    )
    if is_elev_heat_hazard is None:
        heat_basis = "CMIP6 Heat Hazard is unavailable for this administrative unit."
    elif is_elev_heat_hazard:
        heat_basis = f"Elevated CMIP6 heat hazard ({haz:.1f}/100, >=55.0 threshold). Vulnerability indicators are tracked separately."
    else:
        heat_basis = f"Lower CMIP6 heat hazard ({haz:.1f}/100, <55.0 threshold). Vulnerability indicators are tracked separately."

    heat_ev = HeatDimensionEvidence(
        geography_scope="metro_admin_unit",
        scenario=m.cmip6.scenario,
        resolved_ssp=m.cmip6.resolved_ssp,
        ssp_label=m.cmip6.ssp_label,
        model=m.cmip6.model,
        year=m.cmip6.year,
        resolved_climate_period=m.cmip6.resolved_climate_period,
        month=month,
        heat_hazard_score=haz,
        composite_vulnerability_score=comp,
        heat_sensitivity_score=sens_val,
        green_cooling_score=cool_val,
        population_exposure_score=exp_val,
        predicted_delta_lst_c=m.track_b_lst.predicted_delta_lst_c.value,
        adaptation_priority_score=None,
        adaptation_priority_category=None,
        adaptation_priority_status="not_available_gba_wards_only",
        spatial_resolution=f"{u.admin_level_label} aggregate of H3 r8 (~0.74 km²) + CMIP6 ~4.5 km native",
        temporal_basis=f"CMIP6 {m.cmip6.resolved_climate_period or year} ({m.cmip6.scenario.upper()}, month {month}) + static 2021–2025 Track B ΔLST",
        completeness_status=prof.overall_completeness,
        is_elevated_heat_hazard=is_elev_heat_hazard,
        is_elevated_adaptation_priority=None,
        heat_vulnerability_context=vuln_context,
        is_elevated_heat=is_elev_heat_hazard,
        elevation_basis=heat_basis,
    )

    lat = float(u.centroid_lat or 12.9716)
    lon = float(u.centroid_lon or 77.5946)
    aq_ev = await _build_aq_dimension(
        unit_name=u.name,
        lat=lat,
        lon=lon,
        include_historical=include_historical,
        shared_ward_count=None,
        client=client,
    )

    aq_time_str = (
        f"live CAMS snapshot ({aq_ev.cams_snapshot.observation_time_utc or 'UTC'}) + "
        f"rolling 1-year archive ({aq_ev.rolling_one_year_archive.start_date} to {aq_ev.rolling_one_year_archive.end_date})"
        if aq_ev.rolling_one_year_archive.start_date
        else f"live CAMS snapshot ({aq_ev.cams_snapshot.observation_time_utc or 'UTC'})"
    )
    combined = classify_multi_hazard_combination(
        is_elevated_heat=heat_ev.is_elevated_heat,
        is_elevated_aq=aq_ev.is_elevated_aq,
        heat_completeness=heat_ev.completeness_status,
        aq_completeness=aq_ev.completeness_status,
        heat_temporal_basis=heat_ev.temporal_basis,
        aq_temporal_basis=aq_time_str,
        heat_spatial_res=heat_ev.spatial_resolution,
        cams_node_id=aq_ev.cams_grid_node_id,
    )

    return MultiHazardProfileResponse(
        geography_scope="metro_admin_unit",
        admin_level=u.admin_level,
        unit_id=u.admin_id,
        unit_name=u.name,
        parent_jurisdiction=u.parent_district,
        area_km2=u.area_km2,
        centroid_latitude=lat,
        centroid_longitude=lon,
        heat=heat_ev,
        air_quality=aq_ev,
        combined_interpretation=combined,
    )


async def compare_multi_hazard_units(
    scope: str,
    unit_a_id: str,
    unit_b_id: str,
    *,
    year: int = 2050,
    scenario: str = "ssp245",
    model: str | None = None,
    month: int = 4,
    include_historical: bool = False,
    client: OpenMeteoClient | None = None,
) -> MultiHazardComparisonResponse:
    if scope == "gba_ward":
        prof_a, prof_b = await asyncio.gather(
            get_ward_multi_hazard_profile(
                unit_a_id,
                year=year,
                scenario=scenario,
                model=model,
                month=month,
                include_historical=include_historical,
                client=client,
            ),
            get_ward_multi_hazard_profile(
                unit_b_id,
                year=year,
                scenario=scenario,
                model=model,
                month=month,
                include_historical=include_historical,
                client=client,
            ),
        )
    else:
        prof_a, prof_b = await asyncio.gather(
            get_admin_unit_multi_hazard_profile(
                scope,
                unit_a_id,
                year=year,
                scenario=scenario,
                model=model,
                month=month,
                include_historical=include_historical,
                client=client,
            ),
            get_admin_unit_multi_hazard_profile(
                scope,
                unit_b_id,
                year=year,
                scenario=scenario,
                model=model,
                month=month,
                include_historical=include_historical,
                client=client,
            ),
        )

    shared = prof_a.air_quality.cams_grid_node_id == prof_b.air_quality.cams_grid_node_id
    aq_note = (
        f"Shared CAMS spatial support: {prof_a.unit_name} and {prof_b.unit_name} both fall inside "
        f"coarse CAMS grid node {prof_a.air_quality.cams_grid_node_id} (~40 km native). "
        "Available air-quality data cannot differentiate local pollution between these two areas."
        if shared
        else (
            f"{prof_a.unit_name} ({prof_a.air_quality.cams_grid_node_id}) and {prof_b.unit_name} "
            f"({prof_b.air_quality.cams_grid_node_id}) map to different ~40 km CAMS grid nodes; "
            "differences reflect coarse regional model gradients, not local ground measurements."
        )
    )
    heat_note = (
        f"Heat comparison ({prof_a.heat.scenario.upper()}, {prof_a.heat.year}): "
        f"{prof_a.unit_name} heat hazard={prof_a.heat.heat_hazard_score}, ΔLST={prof_a.heat.predicted_delta_lst_c} °C "
        f"vs. {prof_b.unit_name} heat hazard={prof_b.heat.heat_hazard_score}, ΔLST={prof_b.heat.predicted_delta_lst_c} °C."
    )

    return MultiHazardComparisonResponse(
        scope=scope,
        unit_a=prof_a,
        unit_b=prof_b,
        shared_cams_grid_cell=shared,
        heat_comparison_note=heat_note,
        air_quality_comparison_note=aq_note,
    )
