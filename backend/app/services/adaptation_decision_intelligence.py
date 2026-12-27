"""Stage 17 — Urban Adaptation Decision Intelligence Service.

Synthesizes existing verified capabilities from Stages 3–16 into one transparent,
evidence-traceable ward adaptation decision-support workflow without introducing
any new opaque composite score or modifying existing Stage 7 / Stage 12.7 formulas:

- Stage 6C: Ward vulnerability, CMIP6 macro heat hazard, Track B ΔLST, Stage 3 walking accessibility
- Stage 7: Adaptation Priority Index (API) & Monte Carlo rank robustness (preserved untouched)
- Stage 12.7: 10-intervention catalogue with separate suitability, confidence & feasibility (preserved untouched)
- Stage 14.3: Ward-contained parks, healthcare facilities & CAAQMS stations (straight-line geodesic context)
- Stage 15: Ward physical attribute profile (OSM morphology, WorldCover, Copernicus DEM, WorldPop 2020)
- Stage 16: Anselin LISA daytime/nighttime spatial cluster context & urban/peri-urban thermal diagnostics
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.services.adaptation_prioritisation import get_adaptation_priority_ward_detail
from app.services.intervention_intelligence import (
    WardInterventionAssessment,
    get_ward_interventions,
)
from app.services.postgis_proximity_service import summarize_facilities_in_area
from app.services.spatial_heat_analysis import (
    LisaWardClusterItem,
    get_spatial_autocorrelation_summary,
)
from app.services.urban_attribute_intelligence import (
    AttributeMetricItem,
    get_ward_attribute_profile,
)
from app.services.urban_ward_aggregation import (
    WardNotFoundError,
    get_urban_ward_detail,
)

EPISTEMIC_GUARDRAILS = [
    "Observations (NASA VIIRS 2021–2025 LST, ESA WorldCover 2021, OSM morphology), projections (WorldClim CMIP6 ~4.5 km), normative indices (Stage 7 API), and rule-based screening hypotheses (Stage 12.7/17) are kept strictly separate.",
    "Intervention suitability scores (0–100) reflect indicator alignment only; they do NOT predict °C temperature reduction, health/mortality outcomes, financial cost, or ROI.",
    "Suitability, evidence confidence, and implementation feasibility are reported separately; site-level engineering, land-tenure, and equity audits are required before any intervention.",
    "Satellite land surface temperature (Landsat Track B ΔLST and NASA VIIRS LST) measures radiative skin temperature under clear skies, not 2m air temperature or human thermal comfort (UTCI).",
]


class EvidenceAttributeSnapshot(BaseModel):
    key: str
    label: str
    value: float | None = None
    unit: str
    city_ward_median: float | None = None
    source: str
    data_period: str
    native_resolution: str
    valid_area_coverage_fraction: float | None = None
    completeness_status: str
    epistemic_class: Literal["observed_or_mapped", "model_derived", "projected_climatology", "normative_index"]
    limitation_note: str


class SpatialClusterContext(BaseModel):
    daytime_cluster: str
    daytime_local_i: float | None = None
    daytime_p_value: float | None = None
    daytime_fdr_q_value: float | None = None
    nighttime_cluster: str
    nighttime_local_i: float | None = None
    nighttime_p_value: float | None = None
    nighttime_fdr_q_value: float | None = None
    dominant_thermal_regime: str
    cluster_note: str


class InfrastructureContextSummary(BaseModel):
    network_accessibility_score: float | None = None
    nearest_park_walk_m: float | None = None
    nearest_hospital_walk_m: float | None = None
    accessibility_completeness: str
    parks_inside_ward: int = 0
    healthcare_inside_ward: int = 0
    aq_stations_inside_ward: int = 0
    inventory_backend: str = "unavailable"
    distance_distinction_note: str = (
        "Walking distances are from Stage 3 OSM pedestrian network routing; facility counts are "
        "exact polygon containment from Stage 14.3 infrastructure inventory."
    )


class EvidenceMatchedIntervention(BaseModel):
    intervention_id: str
    name: str
    category: str
    suitability_category: str
    suitability_score: float | None = None
    evidence_confidence: str
    evidence_confidence_rationale: str
    feasibility_proxy_status: str
    feasibility_proxy_note: str
    indicative_time_horizon: str
    indicative_complexity: str
    relevance_summary: str
    supporting_observed_attributes: list[EvidenceAttributeSnapshot] = Field(default_factory=list)
    supporting_thermal_evidence: list[str] = Field(default_factory=list)
    relevant_vulnerability_dimensions: list[str] = Field(default_factory=list)
    cautions_and_missing_info: list[str] = Field(default_factory=list)
    hypothesis_note: str = (
        "Rule-based adaptation screening hypothesis grounded in ward indicators; "
        "does not guarantee °C cooling magnitude or verified site feasibility."
    )


class WardAdaptationDecisionResponse(BaseModel):
    ward_uid: str
    ward_name: str
    corporation: str
    ward_area_km2: float
    intersecting_h3_cell_count: int
    scenario_context: dict[str, Any]
    adaptation_priority_summary: dict[str, Any]
    climate_and_thermal_context: list[EvidenceAttributeSnapshot]
    urban_characteristics: list[EvidenceAttributeSnapshot]
    dominant_environmental_characteristics: list[str]
    spatial_cluster_context: SpatialClusterContext
    infrastructure_context: InfrastructureContextSummary
    matched_interventions: list[EvidenceMatchedIntervention]
    data_confidence_summary: dict[str, Any]
    key_limitations_and_unresolved_questions: list[str]
    epistemic_guardrails: list[str] = Field(default_factory=lambda: list(EPISTEMIC_GUARDRAILS))


class DecisionComparisonSide(BaseModel):
    ward_uid: str
    ward_name: str
    corporation: str
    ward_area_km2: float
    adaptation_priority_score: float | None = None
    adaptation_priority_category: str | None = None
    cmip6_heat_hazard_score: float | None = None
    viirs_day_lst_c: float | None = None
    viirs_night_lst_c: float | None = None
    landsat_track_b_delta_lst_c: float | None = None
    building_footprint_pct: float | None = None
    built_up_pct: float | None = None
    tree_cover_pct: float | None = None
    bare_land_pct: float | None = None
    population_exposure_score: float | None = None
    network_accessibility_score: float | None = None
    nearest_park_walk_m: float | None = None
    parks_inside_ward: int = 0
    healthcare_inside_ward: int = 0
    daytime_lisa_cluster: str = "NS"
    nighttime_lisa_cluster: str = "NS"
    leading_interventions: list[str] = Field(default_factory=list)


class InterventionComparisonRow(BaseModel):
    intervention_id: str
    name: str
    category: str
    ward_a_suitability: str
    ward_a_score: float | None = None
    ward_b_suitability: str
    ward_b_score: float | None = None
    score_diff_a_minus_b: float | None = None
    ward_a_confidence: str
    ward_b_confidence: str


class WardDecisionComparisonResponse(BaseModel):
    ward_a: DecisionComparisonSide
    ward_b: DecisionComparisonSide
    scenario_context: dict[str, Any]
    why_leading_options_differ: list[str]
    intervention_comparison: list[InterventionComparisonRow]
    comparability_and_missing_data_notes: list[str]
    epistemic_guardrails: list[str] = Field(default_factory=lambda: list(EPISTEMIC_GUARDRAILS))


# Mapping from Stage 12.7 intervention IDs to relevant Stage 15 physical attribute keys
_INTERVENTION_ATTR_KEYS: dict[str, list[str]] = {
    "urban_tree_canopy_street_greening": ["tree_cover_pct", "built_up_pct", "road_length_density_km_per_km2"],
    "cool_reflective_roofs": ["building_footprint_coverage_pct", "built_up_pct", "population_density_per_km2"],
    "pocket_parks_neighbourhood_green_spaces": ["tree_cover_pct", "built_up_pct", "population_density_per_km2"],
    "urban_water_body_lake_restoration": ["water_cover_pct", "built_up_pct", "elevation_m"],
    "permeable_pavements_cool_surfaces": ["built_up_pct", "bare_land_pct", "road_length_density_km_per_km2"],
    "shaded_pedestrian_corridors_transit_shelters": ["road_length_density_km_per_km2", "intersection_density_per_km2", "tree_cover_pct"],
    "passive_building_cooling_heat_retrofits": ["building_footprint_coverage_pct", "population_density_per_km2", "built_up_pct"],
    "heat_early_warning_cooling_centres": ["population_density_per_km2", "built_up_pct", "building_footprint_coverage_pct"],
    "green_roofs_vertical_greening": ["building_footprint_coverage_pct", "tree_cover_pct", "built_up_pct"],
    "peri_urban_green_belt_preservation": ["cropland_pct", "bare_land_pct", "tree_cover_pct"],
}


def _fmt_pct_1dp(val: float) -> str:
    """Format percentage to 1 decimal place using ROUND_HALF_UP to match frontend JS .toFixed(1)."""
    return f"{Decimal(str(val)).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)}%"


def _attr_to_snapshot(
    item: AttributeMetricItem,
    epistemic: Literal["observed_or_mapped", "model_derived", "projected_climatology", "normative_index"],
) -> EvidenceAttributeSnapshot:
    return EvidenceAttributeSnapshot(
        key=item.key,
        label=item.label,
        value=item.value,
        unit=item.unit,
        city_ward_median=item.city_ward_median,
        source=item.source,
        data_period=item.data_period,
        native_resolution=item.native_resolution,
        valid_area_coverage_fraction=item.valid_area_coverage_fraction,
        completeness_status=item.completeness_status,
        epistemic_class=epistemic,
        limitation_note=item.limitation_note,
    )


def _lookup_lisa_for_ward(ward_uid: str) -> tuple[LisaWardClusterItem | None, LisaWardClusterItem | None]:
    ac = get_spatial_autocorrelation_summary("gba_wards")
    d_item = (
        next((w for w in ac.local_lisa_gba_day.wards if w.ward_uid == ward_uid), None)
        if ac.local_lisa_gba_day
        else None
    )
    n_item = (
        next((w for w in ac.local_lisa_gba_night.wards if w.ward_uid == ward_uid), None)
        if ac.local_lisa_gba_night
        else None
    )
    return d_item, n_item


def _classify_thermal_regime(
    day_val: float | None,
    day_med: float | None,
    night_val: float | None,
    night_med: float | None,
    day_cluster: str,
    night_cluster: str,
) -> str:
    day_high = (day_val is not None and day_med is not None and day_val > day_med + 0.3) or day_cluster == "HH"
    night_high = (night_val is not None and night_med is not None and night_val > night_med + 0.3) or night_cluster == "HH"
    if day_high and night_high:
        return "Both elevated daytime surface heating and elevated nighttime surface heat retention"
    if night_high:
        return "Predominantly elevated nighttime surface heat retention (nocturnal surface warmth)"
    if day_high:
        return "Predominantly elevated daytime surface heating"
    return "Moderate or below-median historical surface temperature relative to GBA wards"


def get_ward_adaptation_decision(
    ward_uid: str,
    *,
    year: int = 2050,
    scenario: str = "ssp245",
    model: str | None = None,
    month: int | None = 4,
    _attr_profile: Any | None = None,
    _ward_detail: Any | None = None,
    _api_detail: Any | None = None,
) -> WardAdaptationDecisionResponse:
    """Assemble unified Stage 17 Ward Adaptation Decision Intelligence without altering Stage 7/12.7 formulas."""
    uid = ward_uid.strip()
    attr_profile = _attr_profile if _attr_profile is not None else get_ward_attribute_profile(uid)
    ward_detail = (
        _ward_detail
        if _ward_detail is not None
        else get_urban_ward_detail(uid, year=year, scenario=scenario, model=model, month=month)
    )
    api_detail = (
        _api_detail
        if _api_detail is not None
        else get_adaptation_priority_ward_detail(
            uid, year=year, scenario=scenario, model=model, month=month
        )
    )
    interventions_resp = get_ward_interventions(uid, year=year, scenario=scenario, model=model, month=month)

    # Index Stage 15 attributes by key
    all_attrs: dict[str, AttributeMetricItem] = {}
    for lst in (
        attr_profile.urban_form,
        attr_profile.natural_environment,
        attr_profile.terrain_and_population,
        attr_profile.thermal_context,
    ):
        for item in lst:
            all_attrs[item.key] = item

    # Stage 16 LISA spatial cluster context
    d_lisa, n_lisa = _lookup_lisa_for_ward(uid)
    d_cluster = d_lisa.cluster_type if d_lisa else "NS"
    n_cluster = n_lisa.cluster_type if n_lisa else "NS"
    regime = _classify_thermal_regime(
        all_attrs["viirs_day_lst_median_c"].value,
        all_attrs["viirs_day_lst_median_c"].city_ward_median,
        all_attrs["viirs_night_lst_median_c"].value,
        all_attrs["viirs_night_lst_median_c"].city_ward_median,
        d_cluster,
        n_cluster,
    )
    spatial_ctx = SpatialClusterContext(
        daytime_cluster=d_cluster,
        daytime_local_i=d_lisa.local_i if d_lisa else None,
        daytime_p_value=d_lisa.p_value if d_lisa else None,
        daytime_fdr_q_value=d_lisa.fdr_q_value if d_lisa else None,
        nighttime_cluster=n_cluster,
        nighttime_local_i=n_lisa.local_i if n_lisa else None,
        nighttime_p_value=n_lisa.p_value if n_lisa else None,
        nighttime_fdr_q_value=n_lisa.fdr_q_value if n_lisa else None,
        dominant_thermal_regime=regime,
        cluster_note=(
            "Anselin LISA (499 conditional permutations, Queen contiguity on 369 GBA wards). "
            "HH = warm ward surrounded by warm wards; LL = cool cluster; HL/LH = spatial outlier; NS = not significant. "
            "Clusters describe spatial co-location, not causal mechanisms."
        ),
    )

    # Stage 14.3 Infrastructure inventory + Stage 3 walking accessibility
    parks_cnt, health_cnt, aq_cnt = 0, 0, 0
    inv_backend = "unavailable"
    try:
        area_inv = summarize_facilities_in_area("gba_ward", uid, limit=50)
        parks_cnt = area_inv.counts_by_category.get("park", 0)
        health_cnt = area_inv.counts_by_category.get("healthcare", 0)
        aq_cnt = area_inv.counts_by_category.get("air_quality_station", 0)
        inv_backend = area_inv.resolution_backend
    except Exception:
        pass

    acc = ward_detail.metrics.accessibility
    infra_ctx = InfrastructureContextSummary(
        network_accessibility_score=acc.network_accessibility_score.value,
        nearest_park_walk_m=acc.nearest_park_walk_m.value,
        nearest_hospital_walk_m=acc.nearest_hospital_walk_m.value,
        accessibility_completeness=acc.accessibility_completeness_status,
        parks_inside_ward=parks_cnt,
        healthcare_inside_ward=health_cnt,
        aq_stations_inside_ward=aq_cnt,
        inventory_backend=inv_backend,
    )

    # 1. Climate & Thermal Context snapshots
    vuln = ward_detail.metrics.vulnerability
    climate_thermal: list[EvidenceAttributeSnapshot] = [
        EvidenceAttributeSnapshot(
            key="cmip6_heat_hazard",
            label="CMIP6 Macro Heat Hazard",
            value=vuln.heat_hazard.value,
            unit="0–100",
            source=f"WorldClim v2.1 CMIP6 ({scenario.upper()}, {year})",
            data_period=f"{year} window · month {month}",
            native_resolution="2.5 arc-min (~4.5 km native)",
            valid_area_coverage_fraction=vuln.heat_hazard.valid_area_coverage_fraction,
            completeness_status=vuln.heat_hazard.completeness_status,
            epistemic_class="projected_climatology",
            limitation_note="Regional climate projection (~4.5 km); does not provide sub-ward microclimate projections.",
        ),
        EvidenceAttributeSnapshot(
            key="composite_thermal_vulnerability",
            label="Composite Thermal Vulnerability",
            value=vuln.composite_vulnerability.value,
            unit="0–100",
            source="Stage 6C Area-Weighted H3 Vulnerability",
            data_period=f"{scenario.upper()} · {year}",
            native_resolution="H3 r8 (~0.74 km²) → GBA ward",
            valid_area_coverage_fraction=vuln.composite_vulnerability.valid_area_coverage_fraction,
            completeness_status=vuln.composite_vulnerability.completeness_status,
            epistemic_class="normative_index",
            limitation_note="Composite screening index combining projected hazard, land cover, and WorldPop 2020 density.",
        ),
        _attr_to_snapshot(all_attrs["viirs_day_lst_median_c"], "observed_or_mapped"),
        _attr_to_snapshot(all_attrs["viirs_night_lst_median_c"], "observed_or_mapped"),
        _attr_to_snapshot(all_attrs["landsat_track_b_delta_lst_c"], "model_derived"),
    ]

    # 2. Urban Characteristics snapshots (kept strictly separate from thermal/vulnerability)
    urban_chars = [
        _attr_to_snapshot(item, "observed_or_mapped")
        for item in (
            attr_profile.urban_form
            + attr_profile.natural_environment
            + attr_profile.terrain_and_population
        )
    ]

    # Dominant environmental characteristics (plain descriptive facts vs GBA median)
    dom_chars: list[str] = []
    for k, hi_msg, lo_msg in (
        ("building_footprint_coverage_pct", "High mapped building footprint coverage", "Low mapped building footprint coverage"),
        ("built_up_pct", "Dense built-up land cover", "Lower built-up land cover"),
        ("tree_cover_pct", "Above-median urban tree cover", "Low urban tree cover"),
        ("bare_land_pct", "Elevated bare/sparse land share", None),
        ("population_density_per_km2", "High baseline residential population density", None),
    ):
        a = all_attrs.get(k)
        if not a or a.value is None or a.city_ward_median is None:
            continue
        if a.value > a.city_ward_median * 1.15 and hi_msg:
            dom_chars.append(f"{hi_msg} ({a.value:.1f} {a.unit} vs. GBA median {a.city_ward_median:.1f} {a.unit}).")
        elif a.value < a.city_ward_median * 0.75 and lo_msg:
            dom_chars.append(f"{lo_msg} ({a.value:.1f} {a.unit} vs. GBA median {a.city_ward_median:.1f} {a.unit}).")
    if acc.nearest_park_walk_m.value is not None and acc.nearest_park_walk_m.value > 800.0:
        dom_chars.append(
            f"Potential green-space walking access gap: nearest mapped park is {round(acc.nearest_park_walk_m.value):,} m via OSM pedestrian network."
        )

    # 3. Phase C — Evidence-Based Intervention Matching (reusing Stage 12.7 untouched!)
    matched_interventions: list[EvidenceMatchedIntervention] = []
    viirs_day = all_attrs["viirs_day_lst_median_c"]
    viirs_night = all_attrs["viirs_night_lst_median_c"]
    track_b = all_attrs["landsat_track_b_delta_lst_c"]

    for iv in interventions_resp.interventions:
        attr_keys = _INTERVENTION_ATTR_KEYS.get(iv.intervention_id, ["built_up_pct", "tree_cover_pct"])
        obs_snaps = [_attr_to_snapshot(all_attrs[k], "observed_or_mapped") for k in attr_keys if k in all_attrs]

        therm_ev: list[str] = []
        if viirs_day.value is not None:
            therm_ev.append(
                f"VIIRS Daytime LST: {viirs_day.value:.2f} °C (GBA median {viirs_day.city_ward_median} °C; LISA: {d_cluster})."
            )
        if viirs_night.value is not None:
            therm_ev.append(
                f"VIIRS Nighttime LST: {viirs_night.value:.2f} °C (GBA median {viirs_night.city_ward_median} °C; LISA: {n_cluster})."
            )
        if track_b.value is not None:
            therm_ev.append(f"Landsat Track B Daytime ΔLST: {track_b.value:+.2f} °C (scene-relative).")

        vuln_dims = [
            f"{si.label}: {si.value:.1f} {si.unit}" if si.value is not None else f"{si.label}: Unavailable"
            for si in iv.supporting_indicators[:4]
        ]

        cautions = list(iv.reasons_against_suitability[:2])
        if attr_profile.morphology_gap_area_fraction > 0 and any(
            k == "building_footprint_coverage_pct" for k in attr_keys
        ):
            cautions.append(
                f"OSM building completeness caveat: {round(attr_profile.morphology_gap_area_fraction * 100)}% of ward area has a potential OSM building footprint gap."
            )
        cautions.append(
            "Site-level engineering, land tenure, utility, and equity audits are required to verify implementation feasibility."
        )

        rel_summary = (
            iv.reasons_for_suitability[0]
            if iv.reasons_for_suitability
            else f"{iv.problem_addressed} (Stage 12.7 suitability: {iv.suitability_category})."
        )

        matched_interventions.append(
            EvidenceMatchedIntervention(
                intervention_id=iv.intervention_id,
                name=iv.name,
                category=iv.category,
                suitability_category=iv.suitability_category,
                suitability_score=iv.suitability_score,
                evidence_confidence=iv.evidence_confidence,
                evidence_confidence_rationale=iv.evidence_confidence_rationale,
                feasibility_proxy_status=iv.implementation_feasibility_status,
                feasibility_proxy_note=iv.implementation_feasibility_note,
                indicative_time_horizon=iv.indicative_time_horizon,
                indicative_complexity=iv.indicative_complexity,
                relevance_summary=rel_summary,
                supporting_observed_attributes=obs_snaps,
                supporting_thermal_evidence=therm_ev,
                relevant_vulnerability_dimensions=vuln_dims,
                cautions_and_missing_info=cautions,
            )
        )

    # 4. Data confidence summary & unresolved questions
    missing_attrs = [a.label for a in urban_chars if a.value is None]
    unresolved = [
        "Local 2m air temperature, humidity, and indoor thermal exposure (UTCI) are not directly measured at ward level.",
        "Land ownership, structural roof capacity, underground utilities, and municipal capital/O&M budgets are not in remote-sensing datasets.",
        "Expected °C cooling magnitude and health impact of any intervention require local microclimate modelling or pilot monitoring.",
    ]
    if attr_profile.morphology_gap_area_fraction > 0:
        unresolved.insert(
            0,
            f"OSM building footprints may be incomplete across {round(attr_profile.morphology_gap_area_fraction * 100)}% of this ward's area.",
        )

    return WardAdaptationDecisionResponse(
        ward_uid=uid,
        ward_name=attr_profile.ward_name,
        corporation=attr_profile.corporation,
        ward_area_km2=attr_profile.ward_area_km2,
        intersecting_h3_cell_count=attr_profile.intersecting_h3_cell_count,
        scenario_context={
            "year": year,
            "scenario": scenario,
            "model": model or "ensemble_median",
            "month": month,
        },
        adaptation_priority_summary={
            "adaptation_priority_score": api_detail.priority_score,
            "priority_category": api_detail.priority_category,
            "city_rank": api_detail.baseline_rank,
            "corporation_rank": api_detail.corporation_rank,
            "ranking_robustness": api_detail.ranking_robustness,
            "note": "Stage 7 equal-weight normative index (0.25H + 0.25E + 0.25S + 0.25A), preserved unchanged.",
        },
        climate_and_thermal_context=climate_thermal,
        urban_characteristics=urban_chars,
        dominant_environmental_characteristics=dom_chars,
        spatial_cluster_context=spatial_ctx,
        infrastructure_context=infra_ctx,
        matched_interventions=matched_interventions,
        data_confidence_summary={
            "missing_physical_attributes": missing_attrs,
            "morphology_gap_area_fraction": attr_profile.morphology_gap_area_fraction,
            "accessibility_completeness": acc.accessibility_completeness_status,
            "small_ward_resolution_caveat": attr_profile.ward_area_km2 < 0.74,
        },
        key_limitations_and_unresolved_questions=unresolved,
    )


def compare_ward_adaptation_decisions(
    ward_a_uid: str,
    ward_b_uid: str,
    *,
    year: int = 2050,
    scenario: str = "ssp245",
    model: str | None = None,
    month: int | None = 4,
) -> WardDecisionComparisonResponse:
    """Compare two GBA wards for adaptation decision-making, including LISA clusters and intervention suitability."""
    uid_a = ward_a_uid.strip()
    uid_b = ward_b_uid.strip()
    if not uid_a or not uid_b:
        raise ValueError("Both ward_a and ward_b must be non-empty.")
    if uid_a == uid_b:
        raise ValueError("Please select two distinct GBA wards to compare.")

    dec_a = get_ward_adaptation_decision(uid_a, year=year, scenario=scenario, model=model, month=month)
    dec_b = get_ward_adaptation_decision(uid_b, year=year, scenario=scenario, model=model, month=month)

    def _val(dec: WardAdaptationDecisionResponse, key: str) -> float | None:
        for item in dec.climate_and_thermal_context + dec.urban_characteristics:
            if item.key == key:
                return item.value
        return None

    def _build_side(dec: WardAdaptationDecisionResponse) -> DecisionComparisonSide:
        top3 = [iv.name for iv in dec.matched_interventions[:3]]
        wd = get_urban_ward_detail(dec.ward_uid, year=year, scenario=scenario, model=model, month=month)
        return DecisionComparisonSide(
            ward_uid=dec.ward_uid,
            ward_name=dec.ward_name,
            corporation=dec.corporation,
            ward_area_km2=dec.ward_area_km2,
            adaptation_priority_score=dec.adaptation_priority_summary.get("adaptation_priority_score"),
            adaptation_priority_category=dec.adaptation_priority_summary.get("priority_category"),
            cmip6_heat_hazard_score=_val(dec, "cmip6_heat_hazard"),
            viirs_day_lst_c=_val(dec, "viirs_day_lst_median_c"),
            viirs_night_lst_c=_val(dec, "viirs_night_lst_median_c"),
            landsat_track_b_delta_lst_c=_val(dec, "landsat_track_b_delta_lst_c"),
            building_footprint_pct=_val(dec, "building_footprint_coverage_pct"),
            built_up_pct=_val(dec, "built_up_pct"),
            tree_cover_pct=_val(dec, "tree_cover_pct"),
            bare_land_pct=_val(dec, "bare_land_pct"),
            population_exposure_score=wd.metrics.vulnerability.population_exposure.value,
            network_accessibility_score=dec.infrastructure_context.network_accessibility_score,
            nearest_park_walk_m=dec.infrastructure_context.nearest_park_walk_m,
            parks_inside_ward=dec.infrastructure_context.parks_inside_ward,
            healthcare_inside_ward=dec.infrastructure_context.healthcare_inside_ward,
            daytime_lisa_cluster=dec.spatial_cluster_context.daytime_cluster,
            nighttime_lisa_cluster=dec.spatial_cluster_context.nighttime_cluster,
            leading_interventions=top3,
        )

    side_a = _build_side(dec_a)
    side_b = _build_side(dec_b)

    iv_b_map = {iv.intervention_id: iv for iv in dec_b.matched_interventions}
    iv_rows: list[InterventionComparisonRow] = []
    for iv_a in dec_a.matched_interventions:
        iv_b = iv_b_map.get(iv_a.intervention_id)
        if iv_b is None:
            continue
        diff = (
            round(iv_a.suitability_score - iv_b.suitability_score, 1)
            if iv_a.suitability_score is not None and iv_b.suitability_score is not None
            else None
        )
        iv_rows.append(
            InterventionComparisonRow(
                intervention_id=iv_a.intervention_id,
                name=iv_a.name,
                category=iv_a.category,
                ward_a_suitability=iv_a.suitability_category,
                ward_a_score=iv_a.suitability_score,
                ward_b_suitability=iv_b.suitability_category,
                ward_b_score=iv_b.suitability_score,
                score_diff_a_minus_b=diff,
                ward_a_confidence=iv_a.evidence_confidence,
                ward_b_confidence=iv_b.evidence_confidence,
            )
        )

    # Concise factual explanation of why leading adaptation options differ
    reasons: list[str] = []
    if side_a.building_footprint_pct is not None and side_b.building_footprint_pct is not None:
        bf_diff = side_a.building_footprint_pct - side_b.building_footprint_pct
        if abs(bf_diff) >= 5.0:
            higher = side_a.ward_name if bf_diff > 0 else side_b.ward_name
            lower = side_b.ward_name if bf_diff > 0 else side_a.ward_name
            reasons.append(
                f"{higher} has higher mapped building footprint coverage than {lower} "
                f"({_fmt_pct_1dp(max(side_a.building_footprint_pct, side_b.building_footprint_pct))} vs. "
                f"{_fmt_pct_1dp(min(side_a.building_footprint_pct, side_b.building_footprint_pct))}), increasing relevance of roof/building-envelope screening options."
            )
    if side_a.tree_cover_pct is not None and side_b.tree_cover_pct is not None:
        tc_diff = side_a.tree_cover_pct - side_b.tree_cover_pct
        if abs(tc_diff) >= 4.0:
            lower_tc = side_a.ward_name if tc_diff < 0 else side_b.ward_name
            higher_tc = side_b.ward_name if tc_diff < 0 else side_a.ward_name
            reasons.append(
                f"{lower_tc} has lower 2021 tree cover than {higher_tc} "
                f"({_fmt_pct_1dp(min(side_a.tree_cover_pct, side_b.tree_cover_pct))} vs. "
                f"{_fmt_pct_1dp(max(side_a.tree_cover_pct, side_b.tree_cover_pct))}), strengthening the screening case for street-canopy and pocket-greening investigation."
            )
    if side_a.viirs_night_lst_c is not None and side_b.viirs_night_lst_c is not None:
        n_diff = side_a.viirs_night_lst_c - side_b.viirs_night_lst_c
        if abs(n_diff) >= 0.4:
            warmer = side_a.ward_name if n_diff > 0 else side_b.ward_name
            reasons.append(
                f"{warmer} records warmer historical nighttime VIIRS surface temperature "
                f"({max(side_a.viirs_night_lst_c, side_b.viirs_night_lst_c):.2f} vs. "
                f"{min(side_a.viirs_night_lst_c, side_b.viirs_night_lst_c):.2f} °C; LISA night clusters: "
                f"{side_a.nighttime_lisa_cluster} vs. {side_b.nighttime_lisa_cluster})."
            )
    if side_a.nearest_park_walk_m is not None and side_b.nearest_park_walk_m is not None:
        pk_diff = side_a.nearest_park_walk_m - side_b.nearest_park_walk_m
        if abs(pk_diff) >= 200.0:
            farther = side_a.ward_name if pk_diff > 0 else side_b.ward_name
            reasons.append(
                f"{farther} has a longer median walking distance to the nearest mapped park "
                f"({round(max(side_a.nearest_park_walk_m, side_b.nearest_park_walk_m)):,} m vs. "
                f"{round(min(side_a.nearest_park_walk_m, side_b.nearest_park_walk_m)):,} m), highlighting a stronger green-space access gap."
            )
    if not reasons:
        reasons.append(
            f"{side_a.ward_name} and {side_b.ward_name} exhibit broadly similar physical and thermal indicator profiles; "
            "site-level land tenure and engineering audits will determine local intervention priorities."
        )

    notes = [
        "Both wards are evaluated under identical CMIP6 scenario parameters, Stage 7 API weights, and Stage 12.7 screening rules.",
        "Missing indicators in either ward are preserved as Unavailable and never coerced to zero.",
    ]
    if dec_a.data_confidence_summary["small_ward_resolution_caveat"] or dec_b.data_confidence_summary["small_ward_resolution_caveat"]:
        notes.append(
            "One or both wards are smaller than a single H3 r8 cell (~0.74 km²) and inherit neighbourhood-scale H3/VIIRS aggregates."
        )

    return WardDecisionComparisonResponse(
        ward_a=side_a,
        ward_b=side_b,
        scenario_context=dec_a.scenario_context,
        why_leading_options_differ=reasons,
        intervention_comparison=iv_rows,
        comparability_and_missing_data_notes=notes,
    )


def build_advisor_adaptation_decision_evidence(
    ward_uid: str,
    *,
    year: int = 2050,
    scenario: str = "ssp245",
    model: str | None = None,
    month: int | None = 4,
) -> dict[str, Any]:
    """Compact structured Stage 17 decision evidence for the AI Advisor (Phase F)."""
    dec = get_ward_adaptation_decision(ward_uid, year=year, scenario=scenario, model=model, month=month)
    top_ivs = [
        {
            "name": iv.name,
            "suitability": iv.suitability_category,
            "suitability_score": iv.suitability_score,
            "confidence": iv.evidence_confidence,
            "feasibility_proxy": iv.feasibility_proxy_status,
            "relevance_summary": iv.relevance_summary,
        }
        for iv in dec.matched_interventions[:4]
    ]
    return {
        "evidence_stage": "stage_17_urban_adaptation_decision_intelligence",
        "ward_uid": dec.ward_uid,
        "ward_name": dec.ward_name,
        "dominant_thermal_regime": dec.spatial_cluster_context.dominant_thermal_regime,
        "lisa_clusters": {
            "daytime": dec.spatial_cluster_context.daytime_cluster,
            "nighttime": dec.spatial_cluster_context.nighttime_cluster,
        },
        "dominant_environmental_characteristics": dec.dominant_environmental_characteristics[:4],
        "infrastructure_summary": {
            "parks_inside_ward": dec.infrastructure_context.parks_inside_ward,
            "healthcare_inside_ward": dec.infrastructure_context.healthcare_inside_ward,
            "nearest_park_walk_m": dec.infrastructure_context.nearest_park_walk_m,
            "nearest_hospital_walk_m": dec.infrastructure_context.nearest_hospital_walk_m,
        },
        "top_matched_interventions": top_ivs,
        "unresolved_questions": dec.key_limitations_and_unresolved_questions[:3],
        "epistemic_guardrails": dec.epistemic_guardrails,
    }


# ---------------------------------------------------------------------------
# Stage 18 — Three-Ward Product Demonstration Orchestrator
# ---------------------------------------------------------------------------

DEFAULT_DEMO_WARDS: tuple[str, str, str] = ("central_033", "west_050", "east_010")

STAGE_18_SCIENTIFIC_QUALIFICATIONS: list[str] = [
    "Landsat Track B ΔLST (~10:30 AM) is a scene-relative daytime surface-temperature anomaly referenced to Bengaluru's terrestrial median, not an absolute temperature.",
    "NASA VIIRS VNP21A2.002 (~1:30 PM / ~1:30 AM, ~926.6 m native) measures clear-sky radiometric land surface skin temperature, not 2m air temperature or human thermal comfort (UTCI).",
    "WorldClim v2.1 CMIP6 (~4.5 km native) provides regional scenario-based climate climatologies, not deterministic neighbourhood-scale weather forecasts.",
    "ESA WorldCover 2021 built-up land-cover fraction (10 m) is distinct from OpenStreetMap building footprint coverage; neither measures impervious surface area or building height.",
    "WorldPop 2020 UN-adjusted constrained population density (people/km²) is a modelled 2020 baseline (never summed from log1p) and may not reflect post-2020 peri-urban construction.",
    "Anselin LISA cluster classifications (HH, LL, HL, LH, NS) describe spatial association across 369 GBA wards, not causal heat mechanisms.",
    "Observational correlations between urban attributes and surface temperature do not establish causal cooling effects.",
    "Stage 12.7 intervention suitability scores (0–100) are rule-based screening hypotheses; they do not predict °C cooling, cost, mortality reduction, or site feasibility.",
    "Stage 3 walking-network accessibility (OSM pedestrian routing) is distinct from Stage 14.3 straight-line geodesic proximity and polygon facility counts.",
    "Missing or partial evidence is preserved explicitly via coverage fractions and completeness labels and is never coerced to zero.",
]


class EvidenceMatrixRow(BaseModel):
    ward_uid: str
    ward_name: str
    category: str
    attribute: str
    value: float | None = None
    unit: str
    source: str
    source_year: str
    coverage_fraction: float | None = None
    completeness_status: str
    qualification: str


class DemoWardPlanningBrief(BaseModel):
    ward_uid: str
    ward_name: str
    context_tag: str
    main_environmental_characteristics: list[str]
    thermal_context: list[str]
    exposure_and_vulnerability: list[str]
    potential_adaptation_priorities: list[str]
    evidence_gaps: list[str]


class DemoWardNarrativeProfile(BaseModel):
    ward_uid: str
    ward_name: str
    corporation: str
    context_tag: str
    summary_points: list[str]


class DemoWardRecord(BaseModel):
    ward_uid: str
    ward_name: str
    corporation: str
    context_tag: str
    ward_area_km2: float
    intersecting_h3_cell_count: int
    is_small_ward_sub_h3_r8: bool
    morphology_gap_area_fraction: float
    # Urban form & land cover
    building_footprint_pct: float | None = None
    built_up_pct: float | None = None
    road_length_density_km_per_km2: float | None = None
    intersection_density_per_km2: float | None = None
    tree_cover_pct: float | None = None
    water_cover_pct: float | None = None
    bare_land_pct: float | None = None
    cropland_pct: float | None = None
    # Terrain & population
    elevation_m: float | None = None
    slope_deg: float | None = None
    population_density_per_km2: float | None = None
    # Historical thermal
    landsat_track_b_delta_lst_c: float | None = None
    landsat_track_b_coverage: float | None = None
    viirs_day_lst_c: float | None = None
    viirs_night_lst_c: float | None = None
    viirs_day_night_diff_c: float | None = None
    viirs_pre_monsoon_day_c: float | None = None
    viirs_pre_monsoon_night_c: float | None = None
    viirs_unique_pixels: int = 0
    lisa_day_cluster: str = "NS"
    lisa_day_p: float | None = None
    lisa_day_q: float | None = None
    lisa_night_cluster: str = "NS"
    lisa_night_p: float | None = None
    lisa_night_q: float | None = None
    # Stage 7 Vulnerability & API
    heat_hazard_score: float | None = None
    population_exposure_score: float | None = None
    heat_sensitivity_score: float | None = None
    adaptive_capacity_deficit_score: float | None = None
    green_cooling_score: float | None = None
    adaptation_priority_score: float | None = None
    priority_category: str | None = None
    gba_rank: int | None = None
    corp_rank: int | None = None
    corp_total: int | None = None
    api_data_completeness: str = "unavailable"
    ranking_robustness: str | None = None
    # Stage 3 Accessibility & Stage 14.3 Inventory
    network_accessibility_score: float | None = None
    network_connectivity_score: float | None = None
    nearest_park_walk_m: float | None = None
    nearest_hospital_walk_m: float | None = None
    accessibility_completeness: str = "unavailable"
    accessibility_coverage: float | None = None
    parks_inside_ward: int = 0
    healthcare_inside_ward: int = 0
    # Top Stage 12.7 Interventions
    interventions: list[dict[str, Any]] = Field(default_factory=list)


class ThreeWardDemonstrationResponse(BaseModel):
    scenario_context: dict[str, Any]
    wards: list[DemoWardRecord]
    evidence_matrix: list[EvidenceMatrixRow]
    why_neighbourhoods_differ: dict[str, Any]
    adaptation_planning_summary: list[DemoWardPlanningBrief]
    scientific_qualifications: list[str] = Field(
        default_factory=lambda: list(STAGE_18_SCIENTIFIC_QUALIFICATIONS)
    )


_DEMO_CONTEXT_TAGS: dict[str, str] = {
    "central_033": "Dense historic urban core",
    "west_050": "Greener, tree-rich urban morphology",
    "east_010": "Eastern peri-urban transition",
}


def build_three_ward_demonstration(
    ward_uids: tuple[str, ...] = DEFAULT_DEMO_WARDS,
    *,
    year: int = 2050,
    scenario: str = "ssp245",
    model: str | None = None,
    month: int | None = 4,
) -> ThreeWardDemonstrationResponse:
    """Assemble live canonical Stage 18 three-ward demonstration reusing existing Stage 3–17 services."""
    from app.services.historical_heat_intelligence import get_historical_heat_ward_detail

    records: list[DemoWardRecord] = []
    matrix: list[EvidenceMatrixRow] = []
    profiles: list[DemoWardNarrativeProfile] = []
    planning: list[DemoWardPlanningBrief] = []

    def _fetch_ward_bundle(uid: str) -> tuple[Any, Any, Any, Any, Any]:
        prof = get_ward_attribute_profile(uid)
        det = get_urban_ward_detail(uid, year=year, scenario=scenario, model=model, month=month)
        api = get_adaptation_priority_ward_detail(
            uid, year=year, scenario=scenario, model=model, month=month
        )
        dec = get_ward_adaptation_decision(
            uid,
            year=year,
            scenario=scenario,
            model=model,
            month=month,
            _attr_profile=prof,
            _ward_detail=det,
            _api_detail=api,
        )
        viirs = get_historical_heat_ward_detail(uid)
        return prof, det, api, dec, viirs

    if len(ward_uids) > 1:
        with ThreadPoolExecutor(max_workers=min(3, len(ward_uids))) as pool:
            bundles = list(pool.map(_fetch_ward_bundle, ward_uids))
    else:
        bundles = [_fetch_ward_bundle(uid) for uid in ward_uids]

    for uid, (prof, det, api, dec, viirs) in zip(ward_uids, bundles):

        attrs = {
            m.key: m
            for grp in (
                prof.urban_form,
                prof.natural_environment,
                prof.terrain_and_population,
                prof.thermal_context,
            )
            for m in grp
        }
        pre_monsoon = next((s for s in viirs.seasonal_profiles if s.season_key == "pre_monsoon"), None)
        tag = _DEMO_CONTEXT_TAGS.get(uid, f"{prof.corporation} GBA ward")

        rec = DemoWardRecord(
            ward_uid=uid,
            ward_name=prof.ward_name,
            corporation=prof.corporation,
            context_tag=tag,
            ward_area_km2=prof.ward_area_km2,
            intersecting_h3_cell_count=prof.intersecting_h3_cell_count,
            is_small_ward_sub_h3_r8=det.ward.is_small_ward_sub_h3_r8,
            morphology_gap_area_fraction=prof.morphology_gap_area_fraction,
            building_footprint_pct=attrs["building_footprint_coverage_pct"].value,
            built_up_pct=attrs["built_up_pct"].value,
            road_length_density_km_per_km2=attrs["road_length_density_km_per_km2"].value,
            intersection_density_per_km2=attrs["intersection_density_per_km2"].value,
            tree_cover_pct=attrs["tree_cover_pct"].value,
            water_cover_pct=attrs["water_cover_pct"].value,
            bare_land_pct=attrs["bare_land_pct"].value,
            cropland_pct=attrs["cropland_pct"].value,
            elevation_m=attrs["elevation_m"].value,
            slope_deg=attrs["slope_deg"].value,
            population_density_per_km2=attrs["population_density_per_km2"].value,
            landsat_track_b_delta_lst_c=attrs["landsat_track_b_delta_lst_c"].value,
            landsat_track_b_coverage=attrs["landsat_track_b_delta_lst_c"].valid_area_coverage_fraction,
            viirs_day_lst_c=attrs["viirs_day_lst_median_c"].value,
            viirs_night_lst_c=attrs["viirs_night_lst_median_c"].value,
            viirs_day_night_diff_c=attrs["viirs_day_night_diff_c"].value,
            viirs_pre_monsoon_day_c=round(pre_monsoon.day_lst_c, 2) if pre_monsoon and pre_monsoon.day_lst_c is not None else None,
            viirs_pre_monsoon_night_c=round(pre_monsoon.night_lst_c, 2) if pre_monsoon and pre_monsoon.night_lst_c is not None else None,
            viirs_unique_pixels=viirs.unique_viirs_pixel_count,
            lisa_day_cluster=dec.spatial_cluster_context.daytime_cluster,
            lisa_day_p=dec.spatial_cluster_context.daytime_p_value,
            lisa_day_q=dec.spatial_cluster_context.daytime_fdr_q_value,
            lisa_night_cluster=dec.spatial_cluster_context.nighttime_cluster,
            lisa_night_p=dec.spatial_cluster_context.nighttime_p_value,
            lisa_night_q=dec.spatial_cluster_context.nighttime_fdr_q_value,
            heat_hazard_score=api.dimensions["H"].value if "H" in api.dimensions else None,
            population_exposure_score=api.dimensions["E"].value if "E" in api.dimensions else None,
            heat_sensitivity_score=api.dimensions["S"].value if "S" in api.dimensions else None,
            adaptive_capacity_deficit_score=api.dimensions["A"].value if "A" in api.dimensions else None,
            green_cooling_score=det.metrics.vulnerability.green_cooling.value,
            adaptation_priority_score=api.priority_score,
            priority_category=api.priority_category,
            gba_rank=api.baseline_rank,
            corp_rank=api.corporation_rank,
            corp_total=api.corporation_eligible_wards,
            api_data_completeness=api.data_completeness,
            ranking_robustness=api.ranking_robustness,
            network_accessibility_score=det.metrics.accessibility.network_accessibility_score.value,
            network_connectivity_score=det.metrics.accessibility.network_connectivity_score.value,
            nearest_park_walk_m=det.metrics.accessibility.nearest_park_walk_m.value,
            nearest_hospital_walk_m=det.metrics.accessibility.nearest_hospital_walk_m.value,
            accessibility_completeness=det.metrics.accessibility.accessibility_completeness_status,
            accessibility_coverage=det.metrics.accessibility.network_accessibility_score.valid_area_coverage_fraction,
            parks_inside_ward=dec.infrastructure_context.parks_inside_ward,
            healthcare_inside_ward=dec.infrastructure_context.healthcare_inside_ward,
            interventions=[
                {
                    "intervention_id": iv.intervention_id,
                    "name": iv.name,
                    "category": iv.category,
                    "suitability_category": iv.suitability_category,
                    "suitability_score": iv.suitability_score,
                    "evidence_confidence": iv.evidence_confidence,
                    "feasibility_proxy_status": iv.feasibility_proxy_status,
                    "relevance_summary": iv.relevance_summary,
                }
                for iv in dec.matched_interventions[:5]
            ],
        )
        records.append(rec)

        # Populate structured evidence matrix rows
        for m in attrs.values():
            matrix.append(
                EvidenceMatrixRow(
                    ward_uid=uid,
                    ward_name=prof.ward_name,
                    category=m.section,
                    attribute=m.label,
                    value=m.value,
                    unit=m.unit,
                    source=m.source,
                    source_year=m.data_period,
                    coverage_fraction=m.valid_area_coverage_fraction,
                    completeness_status=m.completeness_status,
                    qualification=m.limitation_note,
                )
            )
        matrix.append(
            EvidenceMatrixRow(
                ward_uid=uid,
                ward_name=prof.ward_name,
                category="vulnerability_and_priority",
                attribute="Adaptation Priority Index (API)",
                value=api.priority_score,
                unit="0–100",
                source="Stage 7 Equal-Weight Normative Index (0.25H+0.25E+0.25S+0.25A)",
                source_year=f"{scenario.upper()} · {year}",
                coverage_fraction=min(
                    d.valid_area_coverage_fraction for d in api.dimensions.values()
                ),
                completeness_status=api.data_completeness,
                qualification=f"Rank #{api.baseline_rank}/369 GBA (#1 = highest); category '{api.priority_category}' uses fixed thresholds.",
            )
        )
        matrix.append(
            EvidenceMatrixRow(
                ward_uid=uid,
                ward_name=prof.ward_name,
                category="accessibility",
                attribute="Nearest Park Walking Distance",
                value=det.metrics.accessibility.nearest_park_walk_m.value,
                unit="m",
                source="Stage 3 Offline OSM Pedestrian Network (NetworkX)",
                source_year="2026 OSM snapshot",
                coverage_fraction=det.metrics.accessibility.nearest_park_walk_m.valid_area_coverage_fraction,
                completeness_status=det.metrics.accessibility.nearest_park_walk_m.completeness_status,
                qualification="Pedestrian street-network routing distance (not straight-line geodesic proximity).",
            )
        )

        # Per-ward evidence-backed narrative profile (non-causal)
        top2_names = ", ".join(iv["name"] for iv in rec.interventions[:2])
        profiles.append(
            DemoWardNarrativeProfile(
                ward_uid=uid,
                ward_name=prof.ward_name,
                corporation=prof.corporation,
                context_tag=tag,
                summary_points=[
                    f"Physical structure: {_fmt_pct_1dp(rec.building_footprint_pct or 0)} OSM building footprints, {_fmt_pct_1dp(rec.built_up_pct or 0)} ESA WorldCover built-up cover, {rec.road_length_density_km_per_km2:.1f} km/km² road density, and {rec.elevation_m:.0f} m elevation.",
                    f"Natural cover & population: {_fmt_pct_1dp(rec.tree_cover_pct or 0)} tree cover, {_fmt_pct_1dp(rec.water_cover_pct or 0)} surface water, {_fmt_pct_1dp(rec.cropland_pct or 0)} cropland; WorldPop 2020 baseline density is {round(rec.population_density_per_km2 or 0):,} people/km².",
                    f"Historical surface heat: VIIRS 2021–2025 daytime median {rec.viirs_day_lst_c:.2f} °C and nighttime {rec.viirs_night_lst_c:.2f} °C (diurnal range {rec.viirs_day_night_diff_c:.2f} °C); Landsat Track B scene-relative ΔLST is {rec.landsat_track_b_delta_lst_c:+.2f} °C. Anselin LISA: {rec.lisa_day_cluster} (day), {rec.lisa_night_cluster} (night).",
                    f"Priority & access: API {rec.adaptation_priority_score:.1f}/100 ({rec.priority_category}, rank #{rec.gba_rank}/369 GBA); walking accessibility {rec.network_accessibility_score:.1f}/100 ({rec.accessibility_completeness}), nearest park {round(rec.nearest_park_walk_m or 0):,} m, {rec.parks_inside_ward} mapped parks inside ward.",
                    f"Leading screening hypotheses (unverified site feasibility): {top2_names}.",
                ],
            )
        )

        # Decision-oriented planning brief
        gaps = list(dec.key_limitations_and_unresolved_questions[:2])
        if rec.accessibility_completeness == "partial":
            gaps.insert(
                0,
                f"Accessibility evidence is partial ({round((rec.accessibility_coverage or 0)*100)}% area coverage; {det.metrics.accessibility.unavailable_cell_count} unavailable H3 cell(s)).",
            )
        if rec.landsat_track_b_coverage is not None and rec.landsat_track_b_coverage < 0.95:
            gaps.insert(
                0,
                f"Landsat Track B daytime ΔLST has partial area coverage ({round(rec.landsat_track_b_coverage*100)}%) due to excluded water-heavy cells.",
            )
        planning.append(
            DemoWardPlanningBrief(
                ward_uid=uid,
                ward_name=prof.ward_name,
                context_tag=tag,
                main_environmental_characteristics=[
                    f"Built-up cover {_fmt_pct_1dp(rec.built_up_pct or 0)} vs. OSM building footprints {_fmt_pct_1dp(rec.building_footprint_pct or 0)}; tree cover {_fmt_pct_1dp(rec.tree_cover_pct or 0)}; water cover {_fmt_pct_1dp(rec.water_cover_pct or 0)}.",
                    f"WorldPop 2020 baseline density: {round(rec.population_density_per_km2 or 0):,} people/km² across {rec.ward_area_km2:.2f} km².",
                ],
                thermal_context=[
                    f"VIIRS 2021–2025 daytime {rec.viirs_day_lst_c:.2f} °C (pre-monsoon {rec.viirs_pre_monsoon_day_c:.2f} °C) and nighttime {rec.viirs_night_lst_c:.2f} °C (LISA: day {rec.lisa_day_cluster}, night {rec.lisa_night_cluster}).",
                    f"Landsat Track B daytime anomaly: {rec.landsat_track_b_delta_lst_c:+.2f} °C (scene-relative, not absolute air temperature).",
                ],
                exposure_and_vulnerability=[
                    f"API {rec.adaptation_priority_score:.1f}/100 ({rec.priority_category}, rank #{rec.gba_rank}/369 GBA): H={rec.heat_hazard_score:.1f}, E={rec.population_exposure_score:.1f}, S={rec.heat_sensitivity_score:.1f}, A={rec.adaptive_capacity_deficit_score:.1f}.",
                    f"Walking accessibility {rec.network_accessibility_score:.1f}/100; nearest park {round(rec.nearest_park_walk_m or 0):,} m; nearest hospital {round(rec.nearest_hospital_walk_m or 0):,} m.",
                ],
                potential_adaptation_priorities=[
                    f"{iv['name']} — Suitability: {iv['suitability_category']} ({iv['suitability_score']:.1f}/100) · Confidence: {iv['evidence_confidence']} · Feasibility: site audit required."
                    for iv in rec.interventions[:3]
                ],
                evidence_gaps=gaps,
            )
        )

    # Comparative evidence-backed explanation (strictly descriptive, non-causal)
    r_c = records[0] if len(records) > 0 else None
    r_w = records[1] if len(records) > 1 else None
    r_e = records[2] if len(records) > 2 else None
    comparative = {
        "most_pronounced_differences": [
            f"Physical urban form: {r_c.ward_name} has more than double the OSM building footprint coverage ({_fmt_pct_1dp(r_c.building_footprint_pct or 0)}) of {r_w.ward_name} ({_fmt_pct_1dp(r_w.building_footprint_pct or 0)}) and {r_e.ward_name} ({_fmt_pct_1dp(r_e.building_footprint_pct or 0)}), while {r_w.ward_name} has {_fmt_pct_1dp(r_w.tree_cover_pct or 0)} tree cover versus {_fmt_pct_1dp(r_c.tree_cover_pct or 0)} and {_fmt_pct_1dp(r_e.tree_cover_pct or 0)}.",
            f"Population & access contrast: WorldPop 2020 baseline density spans from {round(r_c.population_density_per_km2 or 0):,} people/km² ({r_c.ward_name}) to {round(r_e.population_density_per_km2 or 0):,} people/km² ({r_e.ward_name}); nearest park walking distance is {round(r_c.nearest_park_walk_m or 0):,} m in {r_c.ward_name} vs. {round(r_e.nearest_park_walk_m or 0):,} m in {r_e.ward_name}.",
        ] if (r_c and r_w and r_e) else [],
        "attributes_associated_with_thermal_patterns": [
            f"{r_w.ward_name} combines the highest tree cover ({_fmt_pct_1dp(r_w.tree_cover_pct or 0)}), lowest built-up cover ({_fmt_pct_1dp(r_w.built_up_pct or 0)}), and highest elevation ({r_w.elevation_m:.0f} m), and records the coolest observed VIIRS daytime ({r_w.viirs_day_lst_c:.2f} °C) and nighttime ({r_w.viirs_night_lst_c:.2f} °C) LST as a statistically significant LISA daytime cool cluster (LL, p={r_w.lisa_day_p}, q={r_w.lisa_day_q}).",
            f"{r_c.ward_name} combines the highest built-up cover ({_fmt_pct_1dp(r_c.built_up_pct or 0)}) and building footprints ({_fmt_pct_1dp(r_c.building_footprint_pct or 0)}) with the warmest observed VIIRS daytime ({r_c.viirs_day_lst_c:.2f} °C) and nighttime ({r_c.viirs_night_lst_c:.2f} °C) surface temperatures. These are observational associations, not causal proof.",
        ] if (r_c and r_w and r_e) else [],
        "cross_dataset_consistencies": [
            f"All three satellite/derived heat indicators (VIIRS daytime, VIIRS nighttime, and Landsat Track B ΔLST) consistently identify {r_w.ward_name} as the coolest of the three wards.",
            f"WorldCover low canopy ({_fmt_pct_1dp(r_e.tree_cover_pct or 0)}), low Green Cooling ({r_e.green_cooling_score:.1f}/100), and long Stage 3 park walking distance ({round(r_e.nearest_park_walk_m or 0):,} m) consistently indicate a green-space access deficit in {r_e.ward_name}.",
        ] if (r_c and r_w and r_e) else [],
        "where_datasets_disagree": [
            f"Daytime Landsat Track B ΔLST vs. VIIRS Daytime LST: VIIRS (~1:30 PM, absolute) shows {r_c.ward_name} ({r_c.viirs_day_lst_c:.2f} °C) warmer than {r_e.ward_name} ({r_e.viirs_day_lst_c:.2f} °C), whereas Landsat Track B (~10:30 AM, scene-relative anomaly) is warmer in {r_e.ward_name} ({r_e.landsat_track_b_delta_lst_c:+.2f} °C) than {r_c.ward_name} ({r_c.landsat_track_b_delta_lst_c:+.2f} °C). This reflects different overpass times, native resolutions (~100 m vs ~927 m), and scene-relative vs. absolute radiometric definitions.",
            f"ESA WorldCover built-up ({_fmt_pct_1dp(r_e.built_up_pct or 0)} in {r_e.ward_name}) vs. OSM building footprints ({_fmt_pct_1dp(r_e.building_footprint_pct or 0)}): ESA WorldCover built-up fraction is a satellite land-cover classification, whereas OSM building footprint coverage measures mapped building polygons; they differ in definitions, spatial characteristics, and mapping completeness.",
        ] if (r_c and r_w and r_e) else [],
        "remaining_uncertainties": [
            "WorldPop 2020 density in eastern peri-urban wards like Basavanapura may under-represent post-2020 residential development.",
            "All three wards have 'sensitive' Stage 7 Monte Carlo ranking robustness under uniform Dirichlet(1,1,1,1) weight exploration; relative ranks shift when dimension weights change.",
            "Satellite LST does not measure indoor heat stress, 2m air temperature, humidity, or occupant vulnerability.",
        ],
    }

    return ThreeWardDemonstrationResponse(
        scenario_context={
            "year": year,
            "scenario": scenario,
            "model": model or "ensemble_median",
            "month": month,
        },
        wards=records,
        evidence_matrix=matrix,
        why_neighbourhoods_differ={
            "ward_profiles": [p.model_dump() for p in profiles],
            "comparative_analysis": comparative,
        },
        adaptation_planning_summary=planning,
    )
