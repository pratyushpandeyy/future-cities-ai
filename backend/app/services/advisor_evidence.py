"""Milestone 4 (Phase 2) — Structured Evidence Aggregation Service for AI Advisor.

Gathers compact, strictly typed, provenance-preserving evidence for a Bengaluru
H3 r8 cell or locality centroid across four distinct scientific categories:
  1. Modelled surface heat (Track B static CatBoost ΔLST, H3 r8)
  2. Gridded live atmospheric estimates (Open-Meteo NWP Weather + CAMS AQ; NOT direct sensors)
  3. Projected macro-climate scenarios (WorldClim v2.1 CMIP6 4-SSP / 3-GCM, ~4.5 km)
  4. Urban context (10m WorldCover 2021, 100m WorldPop 2020, 30m Copernicus DEM,
     2026 descriptive 2D morphology, and optional exact-resolution vulnerability)

Scientific integrity rules enforced here:
- Never silently convert H3 r6 vulnerability outputs into H3 r8 evidence.
- Never invent missing values (preserve None / unavailable).
- Never fabricate neighbourhood-wide or city-wide aggregates when unsupported.
- Keep CMIP6 macro-climate projections strictly separate from Track B ΔLST.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import math
from typing import Any, Literal

import h3
from pydantic import BaseModel, Field

from app.services.climate_data.bengaluru_climate_store import (
    ClimateDeploymentAssetIntegrityError,
    ENSEMBLE_DESCRIPTION,
)
from app.services.climate_data.ssp_resolution import (
    UnsupportedScenarioError,
    resolve_ssp_scenario,
)
from app.services.live_environment import (
    BENGALURU_NEIGHBOURHOOD_CENTROIDS,
    LiveEnvironmentCurrentResponse,
    SPATIAL_LIMITATION_NOTE,
    get_live_environment_service,
)
from app.services.urban_climate import get_urban_climate
from app.services.urban_lst_inference import ModelArtifactIntegrityError
from app.services.urban_lst_serving import (
    DeploymentAssetIntegrityError,
    TARGET_DEFINITION_TEXT,
    get_urban_lst_service,
)


SCHEMA_VERSION = "advisor_structured_evidence_v1"

CORE_SCIENTIFIC_GUARDRAILS: list[str] = [
    "Landsat daytime Land Surface Temperature (LST) is NOT 2m air temperature, UTCI, or human thermal comfort.",
    "Track B ΔLST is scene-relative to the Bengaluru terrestrial median (~10:30 AM local solar time), not absolute temperature.",
    "Track B is a static 2021–2025 structural baseline and does NOT vary across CMIP6 SSP pathways.",
    "CMIP6 projections are 20-year regional climate scenarios (~4.5 km native), not deterministic forecasts or future urban LST.",
    "H3 resolution 8 (~0.74 km²) is an analytical join grid and does not increase native 2.5 arc-minute (~4.5 km) climate resolution.",
    "Feature associations and model importances do not establish causal intervention effects; do not invent quantified cooling impacts.",
]


# ---------------------------------------------------------------------------
# Request & Typed Evidence Schemas
# ---------------------------------------------------------------------------


class AdvisorEvidenceRequest(BaseModel):
    h3_cell_id: str | None = None
    ward_uid: str | None = None
    comparison_ward_uid: str | None = None
    admin_level: Literal["municipality", "gram_panchayat", "village", "taluk"] | None = None
    admin_unit_id: str | None = None
    comparison_admin_unit_id: str | None = None
    neighbourhood: str | None = None
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0)
    requested_aggregation: Literal["cell", "ward", "admin_unit", "neighbourhood", "city_wide"] = "cell"
    scenario: str = "ssp245"
    warming_level: float | None = Field(default=None, ge=1.0, le=4.0)
    climate_model: str | None = None
    year: int = Field(default=2050, ge=2021, le=2100)
    month: int | None = Field(default=None, ge=1, le=12)
    season: str | None = "spring"
    comparison_scenario: str | None = None
    comparison_year: int | None = Field(default=None, ge=2021, le=2100)
    comparison_month: int | None = Field(default=None, ge=1, le=12)
    comparison_climate_model: str | None = None
    include_live_environment: bool = True
    include_vulnerability: bool = False


class SpatialScopeMetadata(BaseModel):
    input_mode: Literal[
        "h3_cell",
        "gba_ward",
        "metro_admin_unit",
        "neighbourhood_centroid",
        "coordinates",
        "unresolved",
    ]
    city: str = "bengaluru"
    resolved_h3_cell_id: str | None = None
    resolved_h3_resolution: int | None = None
    resolved_ward_uid: str | None = None
    resolved_ward_name: str | None = None
    resolved_corporation: str | None = None
    resolved_admin_level: str | None = None
    resolved_admin_unit_id: str | None = None
    resolved_admin_unit_name: str | None = None
    centroid_latitude: float | None = None
    centroid_longitude: float | None = None
    requested_neighbourhood: str | None = None
    requested_aggregation: Literal["cell", "ward", "admin_unit", "neighbourhood", "city_wide"] = "cell"
    spatial_aggregation_status: Literal[
        "supported_single_cell",
        "supported_gba_ward",
        "supported_metro_admin_unit",
        "unavailable",
    ]
    spatial_aggregation_note: str


class SurfaceHeatModelEvidence(BaseModel):
    evidence_type: Literal["modelled"] = "modelled"
    availability: Literal["available", "unavailable"]
    status: str
    predicted_delta_lst_c: float | None = None
    unit: str = "degC_scene_relative_delta_lst"
    model_track: str | None = None
    model_version: str | None = None
    model_sha256: str | None = None
    dominant_land_cover: str | None = None
    spatial_resolution: str = (
        "~100m native Landsat TIRS (30m delivered) aggregated to H3 r8 (~0.74 km²)"
    )
    temporal_coverage: str = (
        "2021–2025 pre-monsoon (March–May) daytime (~10:30 AM local solar time)"
    )
    source: str = "Frozen Bengaluru CatBoost Track B Static v1 (Landsat 8/9 C2 L2 ST_B10)"
    reference_definition: str = (
        "Scene-relative daytime Land Surface Temperature anomaly (ΔLST, °C) referenced "
        "to the per-scene Bengaluru terrestrial median (cells with water_fraction < 0.20) "
        "at ~10:30 AM local solar time. Not an absolute surface temperature, not 2m air "
        "temperature, and not a direct neighbourhood-wide comparison."
    )
    target_definition: str = TARGET_DEFINITION_TEXT
    limitations: list[str] = Field(
        default_factory=lambda: [
            "Daytime surface-temperature anomaly relative to Bengaluru terrestrial median, not 2m air temperature or UTCI.",
            "Static structural baseline (Core-8 + Terrain-5); does not change with CMIP6 SSP pathways.",
            "Observational associations do not establish causal cooling effects of interventions.",
        ]
    )
    unavailable_reason: str | None = None


class LiveAtmosphericEvidence(BaseModel):
    evidence_type: Literal["gridded_live_estimate"] = "gridded_live_estimate"
    is_direct_observation: bool = False
    availability: Literal["available", "partial", "unavailable"]
    temperature_2m_c: float | None = None
    apparent_temperature_c: float | None = None
    relative_humidity_pct: float | None = None
    wind_speed_10m_kmh: float | None = None
    precipitation_mm: float | None = None
    us_aqi: float | None = None
    european_aqi: float | None = None
    pm2_5_ug_m3: float | None = None
    pm10_ug_m3: float | None = None
    units: dict[str, str] = Field(
        default_factory=lambda: {
            "temperature_2m_c": "°C",
            "apparent_temperature_c": "°C",
            "relative_humidity_pct": "%",
            "wind_speed_10m_kmh": "km/h",
            "precipitation_mm": "mm",
            "us_aqi": "US EPA AQI (0-500)",
            "european_aqi": "European EEA AQI (0-100+)",
            "pm2_5_ug_m3": "µg/m³",
            "pm10_ug_m3": "µg/m³",
        }
    )
    weather_observation_time_utc: str | None = None
    air_quality_observation_time_utc: str | None = None
    retrieved_at_utc: str | None = None
    cache_hit: bool | None = None
    providers: list[str] = Field(default_factory=list)
    product_provenance: dict[str, str] = Field(
        default_factory=lambda: {
            "weather": "Open-Meteo Weather API (gridded NWP atmospheric model)",
            "air_quality": "Open-Meteo Air Quality API / Copernicus CAMS (gridded chemical transport model)",
        }
    )
    spatial_resolution: str = (
        "Gridded atmospheric estimates (~1–11 km NWP weather; ~10–40 km CAMS AQ); "
        "NOT in-situ H3 cell ground sensors."
    )
    limitations: list[str] = Field(default_factory=lambda: [SPATIAL_LIMITATION_NOTE])
    unavailable_reason: str | None = None


class ClimateScenarioProjectionItem(BaseModel):
    availability: Literal["available", "partial", "unavailable"]
    resolved_ssp: str | None = None
    ssp_label: str | None = None
    ssp_resolution_source: str | None = None
    model: str | None = None
    is_ensemble: bool = False
    gcm_count: int | None = None
    models_used: list[str] = Field(default_factory=list)
    requested_year: int
    resolved_period: str | None = None
    month: int | None = None
    tmax_c: float | None = None
    tmax_ensemble_min_c: float | None = None
    tmax_ensemble_max_c: float | None = None
    tmin_c: float | None = None
    tmin_ensemble_min_c: float | None = None
    tmin_ensemble_max_c: float | None = None
    prec_mm: float | None = None
    prec_ensemble_min_mm: float | None = None
    prec_ensemble_max_mm: float | None = None
    units: dict[str, str] = Field(
        default_factory=lambda: {
            "tmax_c": "°C",
            "tmin_c": "°C",
            "prec_mm": "mm/month",
        }
    )
    native_spatial_resolution: str = "2.5 arc-minutes (~4.5 km at Bengaluru's latitude)"
    h3_join_resolution: int | None = None
    grid_cell_id: str | None = None
    source: str = "WorldClim v2.1 CMIP6 future climate deployment asset"
    variable_semantics: str = (
        "20-year monthly mean daily maximum (Tmax) and minimum (Tmin) near-surface "
        "climatology and monthly total precipitation at 2.5 arc-minute (~4.5 km) native "
        "resolution. Distinct from local Landsat surface temperature (LST) and live NWP 2m air temperature."
    )
    ensemble_note: str | None = None
    unavailable_reason: str | None = None


class ClimateProjectionEvidence(BaseModel):
    evidence_type: Literal["projected"] = "projected"
    availability: Literal["available", "partial", "unavailable"]
    primary: ClimateScenarioProjectionItem
    comparison: ClimateScenarioProjectionItem | None = None
    scenario_delta: dict[str, float | None] | None = None
    limitations: list[str] = Field(
        default_factory=lambda: [
            "WorldClim v2.1 CMIP6 values are 20-year regional climatologies (~4.5 km native), not deterministic forecasts.",
            "Mapping 2.5 arc-minute pixels onto H3 r8 cells does not create independent 800m climate projections.",
            ENSEMBLE_DESCRIPTION,
            "CMIP6 air-temperature scenarios are strictly separate from Track B daytime urban surface ΔLST.",
        ]
    )


class UrbanContextEvidence(BaseModel):
    evidence_type: Literal["urban_context"] = "urban_context"
    availability: Literal["available", "partial", "unavailable"]
    h3_resolution: int | None = None
    land_cover_fractions: dict[str, float | None] = Field(default_factory=dict)
    land_cover_provenance: str = (
        "ESA WorldCover 2021 v200 (10m native full zonal pixel aggregation; "
        "tree canopy separated from cropland, grassland, and shrubland)"
    )
    population_density_per_km2: float | None = None
    population_provenance: str = (
        "WorldPop 2020 UN-adjusted baseline (~100m native; not a future projection)"
    )
    terrain: dict[str, float | None] = Field(default_factory=dict)
    terrain_provenance: str = "Copernicus DEM GLO-30 (~30m native)"
    descriptive_morphology: dict[str, float | str | None] | None = None
    morphology_provenance: str = (
        "2026 Microsoft Global ML Building Footprints + OSM Roads "
        "(descriptive 2D context only; excluded from Track B ML inputs)"
    )
    source_provenance: dict[str, dict[str, Any]] = Field(
        default_factory=lambda: {
            "land_cover": {
                "service": "UrbanLstModelService",
                "asset": "backend/data/deployment/bengaluru_lst/bengaluru_static_h3_r8_v1.parquet",
                "upstream_dataset": "ESA WorldCover 2021 v200",
                "reference_year": "2021",
                "native_resolution": "10m (full zonal pixel aggregation)",
                "used_in_track_b_ml": True,
            },
            "population": {
                "service": "UrbanLstModelService",
                "asset": "backend/data/deployment/bengaluru_lst/bengaluru_static_h3_r8_v1.parquet",
                "upstream_dataset": "WorldPop 2020 UN-adjusted population density",
                "reference_year": "2020",
                "native_resolution": "~100m (baseline only, not a future projection)",
                "used_in_track_b_ml": True,
                "track_b_model_feature": "log1p_population_density_per_km2",
            },
            "terrain": {
                "service": "UrbanLstModelService",
                "asset": "backend/data/deployment/bengaluru_lst/bengaluru_static_h3_r8_v1.parquet",
                "upstream_dataset": "Copernicus DEM GLO-30",
                "reference_year": "2011-2015 (TanDEM-X reference epoch)",
                "native_resolution": "~30m",
                "used_in_track_b_ml": True,
            },
            "descriptive_morphology": {
                "service": "UrbanLstModelService",
                "asset": "backend/data/deployment/bengaluru_lst/bengaluru_static_h3_r8_v1.parquet",
                "upstream_dataset": "Microsoft Global ML Building Footprints + OpenStreetMap Roads",
                "reference_year": "2026",
                "native_resolution": "2D vector footprints & street graph (no building heights)",
                "used_in_track_b_ml": False,
            },
        }
    )
    vulnerability_context: dict[str, Any] | None = None
    vulnerability_status: str = "not_requested"
    limitations: list[str] = Field(
        default_factory=lambda: [
            "WorldCover (2021), WorldPop (2020), and MS Buildings/OSM (2026) represent distinct reference years.",
            "2D building footprints lack height data (height == -1.0 in source) and are descriptive context only.",
        ]
    )
    unavailable_reason: str | None = None


class WardCorporationMetricComparison(BaseModel):
    metric: str
    unit: str
    ward_value: float | None = None
    corporation_aggregate: float | None = None
    delta_vs_corporation: float | None = None
    rank_in_corporation: int | None = None
    valid_wards_in_corporation: int = 0
    percentile_in_corporation: float | None = None
    higher_means_higher_risk: bool = True
    relative_position: str = "unavailable"


class WardCorporationComparison(BaseModel):
    corporation: str
    corporation_ward_count: int
    corporation_area_km2: float
    aggregation_method: str = (
        "Direct area-weighted H3-to-corporation aggregation (not unweighted mean of ward averages)"
    )
    comparisons: dict[str, WardCorporationMetricComparison] = Field(default_factory=dict)


class WardAdvisorEvidence(BaseModel):
    gba_ward_uid: str
    ward_name: str
    corporation: str
    ward_no_in_corp: int
    ward_area_km2: float
    intersecting_h3_cell_count: int
    is_small_ward_sub_h3_r8: bool
    underlying_resolution_warning: str | None = None
    assembly_constituency: str | None = None
    zone_name: str | None = None
    metrics: dict[str, Any]
    corporation_comparison: WardCorporationComparison | None = None
    adaptation_priority: dict[str, Any] | None = None
    intervention_intelligence: dict[str, Any] | None = None
    comparison_ward: dict[str, Any] | None = None
    partial_metrics: list[str] = Field(default_factory=list)
    unavailable_metrics: list[str] = Field(default_factory=list)
    provenance: dict[str, Any] = Field(default_factory=dict)


class AdvisorStructuredEvidence(BaseModel):
    schema_version: str = SCHEMA_VERSION
    generated_at_utc: str
    spatial_scope: SpatialScopeMetadata
    surface_heat_model: SurfaceHeatModelEvidence
    live_atmospheric: LiveAtmosphericEvidence
    climate_projection: ClimateProjectionEvidence
    urban_context: UrbanContextEvidence
    ward_evidence: WardAdvisorEvidence | None = None
    metro_admin_evidence: dict[str, Any] | None = None
    multi_hazard_context: dict[str, Any] | None = None
    historical_viirs_heat: dict[str, Any] | None = None
    spatial_heat_analysis: dict[str, Any] | None = None
    adaptation_decision_intelligence: dict[str, Any] | None = None
    scientific_guardrails: list[str] = Field(
        default_factory=lambda: list(CORE_SCIENTIFIC_GUARDRAILS)
    )
    unavailable_sections: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _safe_float(val: Any, digits: int = 4) -> float | None:
    if val is None:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return None if not math.isfinite(f) else round(f, digits)


def _resolve_spatial_scope(request: AdvisorEvidenceRequest) -> SpatialScopeMetadata:
    agg = request.requested_aggregation
    agg_status: Literal["supported_single_cell", "unavailable"] = (
        "supported_single_cell" if agg == "cell" else "unavailable"
    )
    if agg == "neighbourhood":
        agg_note = (
            "Multi-cell administrative neighbourhood aggregation is unavailable; "
            "evidence below reflects only a single resolved H3 r8 cell (~0.74 km²), "
            "not an aggregated neighbourhood average."
        )
    elif agg == "city_wide":
        agg_note = (
            "City-wide aggregated advisor evidence is not computed here to avoid "
            "fabricating averages; evidence reflects a single resolved H3 r8 cell (~0.74 km²)."
        )
    else:
        agg_note = "Single H3 resolution-8 cell (~0.74 km²) evidence scope."

    if request.h3_cell_id and request.h3_cell_id.strip():
        cid = request.h3_cell_id.strip()
        if not h3.is_valid_cell(cid):
            return SpatialScopeMetadata(
                input_mode="unresolved",
                requested_neighbourhood=request.neighbourhood,
                requested_aggregation=agg,
                spatial_aggregation_status="unavailable",
                spatial_aggregation_note=f"Invalid H3 cell identifier '{cid}'.",
            )
        res = int(h3.get_resolution(cid))
        lat, lon = h3.cell_to_latlng(cid)
        if res != 8:
            return SpatialScopeMetadata(
                input_mode="h3_cell",
                resolved_h3_cell_id=cid,
                resolved_h3_resolution=res,
                centroid_latitude=round(float(lat), 6),
                centroid_longitude=round(float(lon), 6),
                requested_neighbourhood=request.neighbourhood,
                requested_aggregation=agg,
                spatial_aggregation_status="unavailable",
                spatial_aggregation_note=(
                    f"Provided H3 cell '{cid}' is resolution r{res}; Bengaluru Track B "
                    f"LST and static r8 features require H3 resolution 8. Coarser r{res} "
                    "outputs are not silently converted into r8 evidence."
                ),
            )
        return SpatialScopeMetadata(
            input_mode="h3_cell",
            resolved_h3_cell_id=cid,
            resolved_h3_resolution=res,
            centroid_latitude=round(float(lat), 6),
            centroid_longitude=round(float(lon), 6),
            requested_neighbourhood=request.neighbourhood,
            requested_aggregation=agg,
            spatial_aggregation_status=agg_status,
            spatial_aggregation_note=agg_note,
        )

    if request.neighbourhood and request.neighbourhood.strip():
        key = request.neighbourhood.strip().lower()
        match = BENGALURU_NEIGHBOURHOOD_CENTROIDS.get(key)
        if match is None:
            for k, v in BENGALURU_NEIGHBOURHOOD_CENTROIDS.items():
                if k in key or key in k:
                    match = v
                    break
        if match is not None:
            lat, lon, canonical = match
            cid = str(h3.latlng_to_cell(lat, lon, 8))
            c_lat, c_lon = h3.cell_to_latlng(cid)
            centroid_note = (
                f"Locality '{canonical}' resolved to its canonical centroid H3 r8 cell "
                f"({cid}, ~0.74 km²). {agg_note}"
            )
            return SpatialScopeMetadata(
                input_mode="neighbourhood_centroid",
                resolved_h3_cell_id=cid,
                resolved_h3_resolution=8,
                centroid_latitude=round(float(c_lat), 6),
                centroid_longitude=round(float(c_lon), 6),
                requested_neighbourhood=canonical,
                requested_aggregation=agg,
                spatial_aggregation_status=agg_status,
                spatial_aggregation_note=centroid_note,
            )
        return SpatialScopeMetadata(
            input_mode="unresolved",
            requested_neighbourhood=request.neighbourhood,
            requested_aggregation=agg,
            spatial_aggregation_status="unavailable",
            spatial_aggregation_note=(
                f"Locality '{request.neighbourhood}' is not in the canonical Bengaluru "
                "locality registry; supply valid coordinates or an H3 r8 cell ID."
            ),
        )

    if request.latitude is not None and request.longitude is not None:
        cid = str(h3.latlng_to_cell(request.latitude, request.longitude, 8))
        c_lat, c_lon = h3.cell_to_latlng(cid)
        return SpatialScopeMetadata(
            input_mode="coordinates",
            resolved_h3_cell_id=cid,
            resolved_h3_resolution=8,
            centroid_latitude=round(float(c_lat), 6),
            centroid_longitude=round(float(c_lon), 6),
            requested_aggregation=agg,
            spatial_aggregation_status=agg_status,
            spatial_aggregation_note=agg_note,
        )

    return SpatialScopeMetadata(
        input_mode="unresolved",
        requested_aggregation=agg,
        spatial_aggregation_status="unavailable",
        spatial_aggregation_note="No H3 cell, Bengaluru locality, or coordinates provided.",
    )


def _gather_surface_heat_and_urban_context(
    scope: SpatialScopeMetadata,
) -> tuple[SurfaceHeatModelEvidence, UrbanContextEvidence]:
    if not scope.resolved_h3_cell_id or scope.resolved_h3_resolution != 8:
        reason = (
            scope.spatial_aggregation_note
            if scope.resolved_h3_resolution not in (None, 8)
            else "No valid Bengaluru H3 r8 cell resolved."
        )
        return (
            SurfaceHeatModelEvidence(
                availability="unavailable",
                status="unavailable_resolution_or_scope",
                unavailable_reason=reason,
            ),
            UrbanContextEvidence(
                availability="unavailable",
                h3_resolution=scope.resolved_h3_resolution,
                unavailable_reason=reason,
            ),
        )

    cid = scope.resolved_h3_cell_id
    try:
        service = get_urban_lst_service()
        pred_resp = service.get_predictions(
            location="bengaluru",
            requested_track="track_b_static_v1",
            h3_indices=[cid],
            limit=1,
            include_descriptive_morphology=True,
        )
        static_rec = service._static_lookup.get(cid)
    except (ModelArtifactIntegrityError, DeploymentAssetIntegrityError, Exception) as exc:
        err_msg = f"Track B LST service unavailable: {exc}"
        return (
            SurfaceHeatModelEvidence(
                availability="unavailable",
                status="model_service_unavailable",
                unavailable_reason=err_msg,
            ),
            UrbanContextEvidence(
                availability="unavailable",
                h3_resolution=8,
                unavailable_reason=err_msg,
            ),
        )

    cell_pred = pred_resp.predictions[0] if pred_resp.predictions else None
    if (
        cell_pred is not None
        and cell_pred.status == "ok"
        and cell_pred.predicted_delta_lst_c is not None
    ):
        surface_ev = SurfaceHeatModelEvidence(
            availability="available",
            status=cell_pred.status,
            predicted_delta_lst_c=_safe_float(cell_pred.predicted_delta_lst_c, 4),
            model_track=pred_resp.model_track,
            model_version=pred_resp.model_version,
            model_sha256=pred_resp.model_sha256,
            dominant_land_cover=cell_pred.dominant_land_cover,
        )
    else:
        surface_ev = SurfaceHeatModelEvidence(
            availability="unavailable",
            status=cell_pred.status if cell_pred else "not_in_lst_store",
            model_track=pred_resp.model_track,
            model_version=pred_resp.model_version,
            model_sha256=pred_resp.model_sha256,
            dominant_land_cover=cell_pred.dominant_land_cover if cell_pred else None,
            unavailable_reason=(
                cell_pred.fallback_reason
                if cell_pred and cell_pred.fallback_reason
                else f"Track B prediction unavailable for H3 cell '{cid}' (status={cell_pred.status if cell_pred else 'not_in_lst_store'})."
            ),
        )

    if static_rec is None:
        urban_ev = UrbanContextEvidence(
            availability="unavailable",
            h3_resolution=8,
            unavailable_reason=(
                f"H3 r8 cell '{cid}' is not present in the Bengaluru static deployment feature store."
            ),
        )
        return surface_ev, urban_ev

    land_cover = {
        "tree_cover_fraction": _safe_float(static_rec.get("tree_cover_fraction"), 4),
        "built_up_fraction": _safe_float(static_rec.get("built_up_fraction"), 4),
        "cropland_fraction": _safe_float(static_rec.get("cropland_fraction"), 4),
        "grassland_fraction": _safe_float(static_rec.get("grassland_fraction"), 4),
        "shrubland_fraction": _safe_float(static_rec.get("shrubland_fraction"), 4),
        "bare_land_fraction": _safe_float(static_rec.get("bare_land_fraction"), 4),
        "water_fraction": _safe_float(static_rec.get("water_fraction"), 4),
    }
    log_pop = _safe_float(static_rec.get("log1p_population_density_per_km2"), 6)
    pop_density = round(math.expm1(log_pop), 2) if log_pop is not None else None

    terrain = {
        "elevation_median_m": _safe_float(static_rec.get("elevation_median_m"), 2),
        "slope_deg_median": _safe_float(static_rec.get("slope_deg_median"), 3),
        "aspect_northness": _safe_float(static_rec.get("aspect_northness"), 4),
        "aspect_eastness": _safe_float(static_rec.get("aspect_eastness"), 4),
        "tpi_500m_median_m": _safe_float(static_rec.get("tpi_500m_median_m"), 3),
    }

    morph_dict: dict[str, float | str | None] | None = None
    if cell_pred and cell_pred.descriptive_morphology is not None:
        dm = cell_pred.descriptive_morphology
        morph_dict = {
            "building_footprint_coverage_fraction": dm.building_footprint_coverage_fraction,
            "building_count_density_per_km2": dm.building_count_density_per_km2,
            "mean_building_footprint_area_m2": dm.mean_building_footprint_area_m2,
            "road_length_density_km_per_km2": dm.road_length_density_km_per_km2,
            "intersection_density_per_km2": dm.intersection_density_per_km2,
            "completeness_flag": dm.completeness_flag,
        }

    missing_core = any(v is None for v in land_cover.values()) or pop_density is None
    urban_ev = UrbanContextEvidence(
        availability="partial" if missing_core else "available",
        h3_resolution=8,
        land_cover_fractions=land_cover,
        population_density_per_km2=pop_density,
        terrain=terrain,
        descriptive_morphology=morph_dict,
    )
    return surface_ev, urban_ev


def _run_live_env_sync(
    *,
    latitude: float | None,
    longitude: float | None,
    h3_index: str | None,
) -> LiveEnvironmentCurrentResponse:
    service = get_live_environment_service()
    coro = service.get_current_environment(
        latitude=latitude,
        longitude=longitude,
        h3_index=h3_index,
    )
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    # If already inside an active event loop, run in a dedicated worker thread
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


def _gather_live_atmospheric(
    scope: SpatialScopeMetadata,
    *,
    include_live: bool,
) -> LiveAtmosphericEvidence:
    if not include_live:
        return LiveAtmosphericEvidence(
            availability="unavailable",
            unavailable_reason="Live environmental fetch was disabled for this evidence request.",
        )
    if scope.centroid_latitude is None or scope.centroid_longitude is None:
        return LiveAtmosphericEvidence(
            availability="unavailable",
            unavailable_reason="No coordinates or H3 cell available to query live weather/AQ.",
        )

    try:
        resp = _run_live_env_sync(
            latitude=scope.centroid_latitude,
            longitude=scope.centroid_longitude,
            h3_index=scope.resolved_h3_cell_id,
        )
    except Exception as exc:
        return LiveAtmosphericEvidence(
            availability="unavailable",
            unavailable_reason=f"Live environmental service failed: {exc}",
        )

    providers = [p for p in (resp.weather.provider, resp.air_quality.provider) if p]
    errors = [e for e in (resp.weather.error, resp.air_quality.error) if e]
    return LiveAtmosphericEvidence(
        availability=resp.freshness.overall_status,
        temperature_2m_c=resp.weather.temperature_2m_c,
        apparent_temperature_c=resp.weather.apparent_temperature_c,
        relative_humidity_pct=resp.weather.relative_humidity_pct,
        wind_speed_10m_kmh=resp.weather.wind_speed_10m_kmh,
        precipitation_mm=resp.weather.precipitation_mm,
        us_aqi=resp.air_quality.us_aqi,
        european_aqi=resp.air_quality.european_aqi,
        pm2_5_ug_m3=resp.air_quality.pm2_5_ug_m3,
        pm10_ug_m3=resp.air_quality.pm10_ug_m3,
        weather_observation_time_utc=resp.weather.observation_time_utc,
        air_quality_observation_time_utc=resp.air_quality.observation_time_utc,
        retrieved_at_utc=resp.freshness.retrieved_at_utc,
        cache_hit=resp.freshness.cache_hit,
        providers=providers,
        unavailable_reason="; ".join(errors) if errors else None,
    )


def _fetch_single_climate_projection(
    *,
    scope: SpatialScopeMetadata,
    scenario: str,
    warming_level: float | None,
    climate_model: str | None,
    year: int,
    month: int | None,
    season: str | None,
) -> ClimateScenarioProjectionItem:
    try:
        ssp = resolve_ssp_scenario(
            requested_scenario=scenario,
            warming_level=warming_level,
        )
    except UnsupportedScenarioError as exc:
        return ClimateScenarioProjectionItem(
            availability="unavailable",
            requested_year=year,
            month=month,
            unavailable_reason=str(exc),
        )

    if not scope.resolved_h3_cell_id:
        return ClimateScenarioProjectionItem(
            availability="unavailable",
            resolved_ssp=ssp.scenario,
            ssp_label=ssp.label,
            ssp_resolution_source=ssp.resolution_source,
            requested_year=year,
            month=month,
            unavailable_reason="No Bengaluru H3 cell resolved for climate projection lookup.",
        )

    target_res = scope.resolved_h3_resolution or 8
    try:
        resp = get_urban_climate(
            location="bengaluru",
            year=year,
            scenario=ssp.scenario,
            model=climate_model,
            season=season,
            month=month,
            resolution=target_res,
        )
    except ClimateDeploymentAssetIntegrityError as exc:
        return ClimateScenarioProjectionItem(
            availability="unavailable",
            resolved_ssp=ssp.scenario,
            ssp_label=ssp.label,
            ssp_resolution_source=ssp.resolution_source,
            requested_year=year,
            month=month,
            h3_join_resolution=target_res,
            unavailable_reason=f"Bengaluru climate deployment asset error: {exc}",
        )

    if not resp.supported or resp.data_quality == "climate_unavailable":
        return ClimateScenarioProjectionItem(
            availability="unavailable",
            resolved_ssp=resp.resolved_ssp or ssp.scenario,
            ssp_label=resp.ssp_label or ssp.label,
            ssp_resolution_source=ssp.resolution_source,
            model=climate_model or resp.model,
            requested_year=year,
            resolved_period=resp.resolved_climate_period,
            month=resp.month,
            h3_join_resolution=target_res,
            unavailable_reason=resp.warnings[0] if resp.warnings else "Climate projection unavailable.",
        )

    cell = next(
        (c for c in resp.cell_features if c.h3_cell_id == scope.resolved_h3_cell_id),
        None,
    )
    if cell is None:
        return ClimateScenarioProjectionItem(
            availability="unavailable",
            resolved_ssp=resp.resolved_ssp or ssp.scenario,
            ssp_label=resp.ssp_label or ssp.label,
            ssp_resolution_source=ssp.resolution_source,
            model=resp.model,
            requested_year=year,
            resolved_period=resp.resolved_climate_period,
            month=resp.month,
            h3_join_resolution=target_res,
            unavailable_reason=(
                f"H3 cell '{scope.resolved_h3_cell_id}' was not found in the Bengaluru "
                f"r{target_res} climate projection grid."
            ),
        )

    tmax = cell.future_tmax_c
    tmin = cell.future_tmin_c
    prec = cell.future_precipitation_mm
    avail_count = sum(
        1 for f in (tmax, tmin, prec) if f is not None and not f.unavailable and f.value is not None
    )
    availability: Literal["available", "partial", "unavailable"] = (
        "available" if avail_count == 3 else ("partial" if avail_count > 0 else "unavailable")
    )
    is_ensemble = bool(tmax and tmax.is_ensemble)
    return ClimateScenarioProjectionItem(
        availability=availability,
        resolved_ssp=resp.resolved_ssp or ssp.scenario,
        ssp_label=resp.ssp_label or ssp.label,
        ssp_resolution_source=ssp.resolution_source,
        model=resp.model,
        is_ensemble=is_ensemble,
        gcm_count=tmax.gcm_count if tmax else None,
        models_used=list(tmax.models_used) if tmax and tmax.models_used else [],
        requested_year=year,
        resolved_period=resp.resolved_climate_period,
        month=resp.month,
        tmax_c=tmax.value if tmax and not tmax.unavailable else None,
        tmax_ensemble_min_c=tmax.ensemble_min if tmax and is_ensemble else None,
        tmax_ensemble_max_c=tmax.ensemble_max if tmax and is_ensemble else None,
        tmin_c=tmin.value if tmin and not tmin.unavailable else None,
        tmin_ensemble_min_c=tmin.ensemble_min if tmin and is_ensemble else None,
        tmin_ensemble_max_c=tmin.ensemble_max if tmin and is_ensemble else None,
        prec_mm=prec.value if prec and not prec.unavailable else None,
        prec_ensemble_min_mm=prec.ensemble_min if prec and is_ensemble else None,
        prec_ensemble_max_mm=prec.ensemble_max if prec and is_ensemble else None,
        h3_join_resolution=target_res,
        grid_cell_id=tmax.grid_cell_id if tmax else None,
        ensemble_note=ENSEMBLE_DESCRIPTION if is_ensemble else None,
    )


def _compute_corp_metric_comparison(
    metric: str,
    unit: str,
    ward_value: float | None,
    corp_aggregate: float | None,
    corp_ward_values: list[float],
    *,
    higher_means_higher_risk: bool = True,
) -> WardCorporationMetricComparison:
    if ward_value is None or not corp_ward_values:
        return WardCorporationMetricComparison(
            metric=metric,
            unit=unit,
            ward_value=ward_value,
            corporation_aggregate=corp_aggregate,
            valid_wards_in_corporation=len(corp_ward_values),
            higher_means_higher_risk=higher_means_higher_risk,
            relative_position="unavailable",
        )
    # Rank 1 = highest value
    sorted_desc = sorted(corp_ward_values, reverse=True)
    rank = 1 + sum(1 for v in sorted_desc if v > ward_value)
    n = len(sorted_desc)
    # Empirical percentile (% of corporation wards <= ward_value)
    pct = round(100.0 * sum(1 for v in sorted_desc if v <= ward_value) / n, 1)
    delta = (
        round(ward_value - corp_aggregate, 3) if corp_aggregate is not None else None
    )
    if pct >= 85.0:
        rel = "upper_outlier_top_15pct"
    elif pct >= 65.0:
        rel = "above_corporation_typical"
    elif pct <= 15.0:
        rel = "lower_outlier_bottom_15pct"
    elif pct <= 35.0:
        rel = "below_corporation_typical"
    else:
        rel = "near_corporation_typical"

    return WardCorporationMetricComparison(
        metric=metric,
        unit=unit,
        ward_value=ward_value,
        corporation_aggregate=corp_aggregate,
        delta_vs_corporation=delta,
        rank_in_corporation=rank,
        valid_wards_in_corporation=n,
        percentile_in_corporation=pct,
        higher_means_higher_risk=higher_means_higher_risk,
        relative_position=rel,
    )


def _build_ward_structured_evidence(
    request: AdvisorEvidenceRequest,
) -> AdvisorStructuredEvidence:
    """Build complete, resolution-honest structured evidence for a GBA 369-ward entity."""
    from app.services.urban_ward_aggregation import (
        WardNotFoundError,
        get_urban_ward_detail,
        get_urban_ward_grid_scores,
        list_urban_ward_corporations,
    )

    ward_uid = (request.ward_uid or "").strip().lower()
    month = request.month if request.month is not None else 4
    try:
        detail = get_urban_ward_detail(
            ward_uid,
            year=request.year,
            scenario=request.scenario,
            model=request.climate_model,
            month=month,
        )
    except WardNotFoundError:
        scope = SpatialScopeMetadata(
            input_mode="unresolved",
            resolved_ward_uid=ward_uid or None,
            requested_aggregation="ward",
            spatial_aggregation_status="unavailable",
            spatial_aggregation_note=(
                f"Requested GBA ward UID {request.ward_uid!r} was not found in the "
                "369-ward Greater Bengaluru Authority deployment dataset."
            ),
        )
        return AdvisorStructuredEvidence(
            generated_at_utc=datetime.now(timezone.utc).isoformat(),
            spatial_scope=scope,
            surface_heat_model=SurfaceHeatModelEvidence(
                availability="unavailable",
                status="ward_not_found",
                unavailable_reason="Unknown GBA ward UID.",
            ),
            live_atmospheric=LiveAtmosphericEvidence(
                availability="unavailable",
                unavailable_reason="Unknown GBA ward UID.",
            ),
            climate_projection=ClimateProjectionEvidence(
                availability="unavailable",
                primary=ClimateScenarioProjectionItem(
                    availability="unavailable",
                    requested_year=request.year,
                    unavailable_reason="Unknown GBA ward UID.",
                ),
            ),
            urban_context=UrbanContextEvidence(
                availability="unavailable",
                unavailable_reason="Unknown GBA ward UID.",
            ),
            ward_evidence=None,
            unavailable_sections=[
                "spatial_aggregation",
                "surface_heat_model",
                "live_atmospheric",
                "climate_projection",
                "urban_context",
            ],
        )

    ward = detail.ward
    m = detail.metrics

    # Resolve centroid H3 cell for optional gridded live weather/AQ context
    centroid_h3 = h3.latlng_to_cell(ward.centroid_latitude, ward.centroid_longitude, 8)
    scope = SpatialScopeMetadata(
        input_mode="gba_ward",
        resolved_h3_cell_id=centroid_h3,
        resolved_h3_resolution=8,
        resolved_ward_uid=ward.gba_ward_uid,
        resolved_ward_name=ward.ward_name,
        resolved_corporation=ward.corporation,
        centroid_latitude=ward.centroid_latitude,
        centroid_longitude=ward.centroid_longitude,
        requested_neighbourhood=ward.ward_name,
        requested_aggregation="ward",
        spatial_aggregation_status="supported_gba_ward",
        spatial_aggregation_note=(
            f"Exact EPSG:32643 area-weighted ward aggregate for {ward.ward_name} "
            f"({ward.gba_ward_uid}, {ward.corporation} Corporation, "
            f"{ward.ward_area_km2:.2f} km²) across {ward.intersecting_h3_cell_count} "
            "intersecting H3 r8 analytical cells."
            + (
                f" RESOLUTION WARNING: {ward.underlying_resolution_warning}"
                if ward.is_small_ward_sub_h3_r8 and ward.underlying_resolution_warning
                else ""
            )
        ),
    )

    # Corporation-level direct area-weighted aggregate + actual distribution rank/percentile
    corp_comparison: WardCorporationComparison | None = None
    try:
        corps_resp = list_urban_ward_corporations(
            year=request.year,
            scenario=request.scenario,
            model=request.climate_model,
            month=month,
        )
        corp_summary = next(
            (c for c in corps_resp.corporations if c.corporation == ward.corporation),
            None,
        )
        corp_wards_resp = get_urban_ward_grid_scores(
            year=request.year,
            scenario=request.scenario,
            model=request.climate_model,
            month=month,
            corporation=ward.corporation,
        )
        corp_items = corp_wards_resp.wards
        if corp_summary is not None and corp_items:
            comparisons = {
                "predicted_delta_lst_c": _compute_corp_metric_comparison(
                    "predicted_delta_lst_c",
                    "degC_delta_lst",
                    m.track_b_lst.predicted_delta_lst_c.value,
                    corp_summary.predicted_delta_lst_c.value,
                    [
                        w.predicted_delta_lst_c
                        for w in corp_items
                        if w.predicted_delta_lst_c is not None
                    ],
                    higher_means_higher_risk=True,
                ),
                "composite_vulnerability": _compute_corp_metric_comparison(
                    "composite_vulnerability",
                    "0-100_index",
                    m.vulnerability.composite_vulnerability.value,
                    corp_summary.composite_vulnerability.value,
                    [
                        w.composite_vulnerability_score
                        for w in corp_items
                        if w.composite_vulnerability_score is not None
                    ],
                    higher_means_higher_risk=True,
                ),
                "heat_hazard": _compute_corp_metric_comparison(
                    "heat_hazard",
                    "0-100_index",
                    m.vulnerability.heat_hazard.value,
                    corp_summary.heat_hazard.value,
                    [
                        w.heat_hazard_score
                        for w in corp_items
                        if w.heat_hazard_score is not None
                    ],
                    higher_means_higher_risk=True,
                ),
                "heat_sensitivity": _compute_corp_metric_comparison(
                    "heat_sensitivity",
                    "0-100_index",
                    m.vulnerability.heat_sensitivity.value,
                    corp_summary.heat_sensitivity.value,
                    [
                        w.heat_sensitivity_score
                        for w in corp_items
                        if w.heat_sensitivity_score is not None
                    ],
                    higher_means_higher_risk=True,
                ),
                "green_cooling": _compute_corp_metric_comparison(
                    "green_cooling",
                    "0-100_index",
                    m.vulnerability.green_cooling.value,
                    corp_summary.green_cooling.value,
                    [
                        w.green_cooling_score
                        for w in corp_items
                        if w.green_cooling_score is not None
                    ],
                    higher_means_higher_risk=False,
                ),
                "population_exposure": _compute_corp_metric_comparison(
                    "population_exposure",
                    "0-100_index",
                    m.vulnerability.population_exposure.value,
                    corp_summary.population_exposure.value,
                    [
                        w.population_exposure_score
                        for w in corp_items
                        if w.population_exposure_score is not None
                    ],
                    higher_means_higher_risk=True,
                ),
                "network_accessibility": _compute_corp_metric_comparison(
                    "network_accessibility",
                    "0-100_index",
                    m.accessibility.network_accessibility_score.value,
                    corp_summary.network_accessibility.value,
                    [
                        w.network_accessibility_score
                        for w in corp_items
                        if w.network_accessibility_score is not None
                    ],
                    higher_means_higher_risk=False,
                ),
                "cmip6_tmax_c": _compute_corp_metric_comparison(
                    "cmip6_tmax_c",
                    "degC",
                    m.cmip6.tmax_c.value,
                    corp_summary.cmip6_tmax_c.value,
                    [w.cmip6_tmax_c for w in corp_items if w.cmip6_tmax_c is not None],
                    higher_means_higher_risk=True,
                ),
            }
            corp_comparison = WardCorporationComparison(
                corporation=ward.corporation,
                corporation_ward_count=corp_summary.ward_count,
                corporation_area_km2=corp_summary.area_km2,
                comparisons=comparisons,
            )
    except Exception:
        corp_comparison = None

    # Track partial and unavailable metrics explicitly
    partial_metrics: list[str] = []
    unavailable_metrics: list[str] = []
    metric_checks = {
        "track_b_delta_lst": m.track_b_lst.predicted_delta_lst_c.completeness_status,
        "composite_vulnerability": m.vulnerability.composite_vulnerability.completeness_status,
        "heat_hazard": m.vulnerability.heat_hazard.completeness_status,
        "heat_sensitivity": m.vulnerability.heat_sensitivity.completeness_status,
        "green_cooling": m.vulnerability.green_cooling.completeness_status,
        "population_exposure": m.vulnerability.population_exposure.completeness_status,
        "network_accessibility": m.accessibility.accessibility_completeness_status,
        "cmip6_tmax": m.cmip6.tmax_c.completeness_status,
    }
    for m_name, status in metric_checks.items():
        if status == "partial":
            partial_metrics.append(m_name)
        elif status == "unavailable":
            unavailable_metrics.append(m_name)

    # Stage 7: Attach compact Adaptation Priority Index + sensitivity evidence
    adaptation_priority_payload: dict[str, Any] | None = None
    try:
        from app.services.adaptation_prioritisation import (
            get_adaptation_priority_ward_detail,
        )

        ap_detail = get_adaptation_priority_ward_detail(
            ward.gba_ward_uid,
            year=request.year,
            scenario=request.scenario,
            model=request.climate_model,
            month=month,
        )
        adaptation_priority_payload = {
            "methodology_version": ap_detail.methodology_version,
            "priority_score": ap_detail.priority_score,
            "priority_category": ap_detail.priority_category,
            "baseline_rank": ap_detail.baseline_rank,
            "eligible_ward_count": ap_detail.eligible_ward_count,
            "corporation_rank": ap_detail.corporation_rank,
            "corporation_eligible_wards": ap_detail.corporation_eligible_wards,
            "dominant_driver": ap_detail.dominant_driver,
            "driver_summary": ap_detail.driver_summary,
            "data_completeness": ap_detail.data_completeness,
            "missing_dimensions": ap_detail.missing_dimensions,
            "effective_weights": ap_detail.effective_weights,
            "ranking_robustness": ap_detail.ranking_robustness,
            "dimensions": {
                k: {
                    "label": d.label,
                    "value": d.value,
                    "effective_weight": d.effective_weight,
                    "weighted_contribution": d.weighted_contribution,
                    "valid_area_coverage_fraction": d.valid_area_coverage_fraction,
                    "completeness_status": d.completeness_status,
                }
                for k, d in ap_detail.dimensions.items()
            },
            "weighting_scenarios": [
                {
                    "scenario_key": s.scenario_key,
                    "label": s.label,
                    "score": s.score,
                    "rank": s.rank,
                    "priority_category": s.priority_category,
                }
                for s in ap_detail.weighting_scenarios
            ],
            "monte_carlo": (
                ap_detail.sensitivity_summary.model_dump(exclude_none=True)
                if ap_detail.sensitivity_summary is not None
                else None
            ),
            "climate_scenario_sensitivity": [
                c.model_dump(exclude_none=True)
                for c in ap_detail.climate_scenario_sensitivity
            ],
        }
    except Exception:
        adaptation_priority_payload = None

    # Stage 8: Attach compact Intervention Intelligence evidence (suitability screening + provenance)
    intervention_intelligence_payload: dict[str, Any] | None = None
    try:
        from app.services.intervention_intelligence import get_ward_interventions

        wi_resp = get_ward_interventions(
            ward.gba_ward_uid,
            year=request.year,
            scenario=request.scenario,
            model=request.climate_model,
            month=month,
        )
        intervention_intelligence_payload = {
            "library_version": wi_resp.library_version,
            "ward_data_completeness": wi_resp.ward_data_completeness,
            "suitability_counts": wi_resp.suitability_counts,
            "interventions": [
                {
                    "intervention_id": a.intervention_id,
                    "name": a.name,
                    "category": a.category,
                    "suitability_category": a.suitability_category,
                    "suitability_score": a.suitability_score,
                    "evidence_quality": a.evidence_quality,
                    "evidence_confidence": a.evidence_confidence,
                    "evidence_confidence_rationale": a.evidence_confidence_rationale,
                    "implementation_feasibility_status": a.implementation_feasibility_status,
                    "indicative_time_horizon": a.indicative_time_horizon,
                    "indicative_complexity": a.indicative_complexity,
                    "problem_addressed": a.problem_addressed,
                    "scoring_breakdown": [f.model_dump() for f in a.scoring_breakdown],
                    "lower_rank_explanation": a.lower_rank_explanation,
                    "supporting_indicators": [
                        {
                            "indicator_key": si.indicator_key,
                            "label": si.label,
                            "value": si.value,
                            "unit": si.unit,
                        }
                        for si in a.supporting_indicators
                    ],
                    "reasons_for_suitability": a.reasons_for_suitability,
                    "reasons_against_suitability": a.reasons_against_suitability,
                    "missing_information": a.missing_information,
                    "implementation_considerations": a.implementation_considerations,
                    "evidence_sources": [
                        {
                            "title": s.title,
                            "publisher_or_authors": s.publisher_or_authors,
                            "publication_year": s.publication_year,
                            "url_or_doi": s.url_or_doi,
                            "what_evidence_establishes": s.what_evidence_establishes,
                        }
                        for s in a.evidence_sources
                    ],
                }
                for a in wi_resp.interventions
            ],
        }
    except Exception:
        intervention_intelligence_payload = None

    # Stage 9: Optional cross-ward comparison evidence
    comparison_ward_payload: dict[str, Any] | None = None
    comp_uid = (request.comparison_ward_uid or "").strip().lower()
    if comp_uid and comp_uid != ward.gba_ward_uid.lower():
        try:
            from app.services.adaptation_prioritisation import (
                get_adaptation_priority_ward_detail,
            )
            from app.services.intervention_intelligence import get_ward_interventions

            c_ap = get_adaptation_priority_ward_detail(
                comp_uid,
                year=request.year,
                scenario=request.scenario,
                model=request.climate_model,
                month=month,
            )
            c_wi = get_ward_interventions(
                comp_uid,
                year=request.year,
                scenario=request.scenario,
                model=request.climate_model,
                month=month,
            )
            comparison_ward_payload = {
                "gba_ward_uid": c_ap.gba_ward_uid,
                "ward_name": c_ap.ward_name,
                "corporation": c_ap.corporation,
                "ward_area_km2": c_ap.ward_area_km2,
                "is_small_ward_sub_h3_r8": c_ap.is_small_ward_sub_h3_r8,
                "data_completeness": c_ap.data_completeness,
                "priority_score": c_ap.priority_score,
                "priority_category": c_ap.priority_category,
                "baseline_rank": c_ap.baseline_rank,
                "eligible_ward_count": c_ap.eligible_ward_count,
                "dominant_driver": c_ap.dominant_driver,
                "ranking_robustness": c_ap.ranking_robustness,
                "monte_carlo_p10_p90_width": (
                    c_ap.sensitivity_summary.rank_interval_width
                    if c_ap.sensitivity_summary
                    else None
                ),
                "dimensions": {
                    k: d.value for k, d in c_ap.dimensions.items()
                },
                "intervention_suitability_counts": c_wi.suitability_counts,
                "strong_interventions": [
                    {"intervention_id": a.intervention_id, "name": a.name, "category": a.category}
                    for a in c_wi.interventions
                    if a.suitability_category == "Strong candidate"
                ],
                "urban_greening_candidates": [
                    {
                        "intervention_id": a.intervention_id,
                        "name": a.name,
                        "suitability_category": a.suitability_category,
                    }
                    for a in c_wi.interventions
                    if a.category == "Urban greening"
                ],
            }
        except Exception:
            comparison_ward_payload = None

    ward_ev = WardAdvisorEvidence(
        gba_ward_uid=ward.gba_ward_uid,
        ward_name=ward.ward_name,
        corporation=ward.corporation,
        ward_no_in_corp=ward.ward_no_in_corp,
        ward_area_km2=ward.ward_area_km2,
        intersecting_h3_cell_count=ward.intersecting_h3_cell_count,
        is_small_ward_sub_h3_r8=ward.is_small_ward_sub_h3_r8,
        underlying_resolution_warning=ward.underlying_resolution_warning,
        assembly_constituency=ward.assembly_constituency,
        zone_name=ward.zone_name,
        metrics=m.model_dump(),
        corporation_comparison=corp_comparison,
        adaptation_priority=adaptation_priority_payload,
        intervention_intelligence=intervention_intelligence_payload,
        comparison_ward=comparison_ward_payload,
        partial_metrics=partial_metrics,
        unavailable_metrics=unavailable_metrics,
        provenance=detail.provenance,
    )

    # Populate standard evidence sections from ward aggregates so all downstream consumers stay consistent
    lst_val = m.track_b_lst.predicted_delta_lst_c
    surface_ev = SurfaceHeatModelEvidence(
        availability="available" if lst_val.value is not None else "unavailable",
        status=lst_val.completeness_status,
        predicted_delta_lst_c=lst_val.value,
        model_track="track_b_static_v1",
        model_version=m.track_b_lst.model_version,
        model_sha256=m.track_b_lst.model_sha256,
        spatial_resolution=(
            f"Area-weighted ward aggregate of H3 r8 (~0.74 km²) over "
            f"{ward.intersecting_h3_cell_count} intersecting cells (~100m native Landsat TIRS)"
        ),
        unavailable_reason=(
            None
            if lst_val.value is not None
            else "No valid terrestrial Track B H3 cells intersect this ward."
        ),
    )

    live_ev = _gather_live_atmospheric(scope, include_live=request.include_live_environment)

    prim_avail: Literal["available", "partial", "unavailable"] = (
        "available"
        if m.cmip6.tmax_c.completeness_status == "complete"
        else ("partial" if m.cmip6.tmax_c.value is not None else "unavailable")
    )
    primary_climate = ClimateScenarioProjectionItem(
        availability=prim_avail,
        resolved_ssp=m.cmip6.resolved_ssp or m.cmip6.scenario,
        ssp_label=m.cmip6.ssp_label or m.cmip6.scenario.upper(),
        model=m.cmip6.model,
        is_ensemble=m.cmip6.is_ensemble,
        gcm_count=3 if m.cmip6.is_ensemble else 1,
        requested_year=request.year,
        resolved_period=m.cmip6.resolved_climate_period,
        month=m.cmip6.month,
        tmax_c=m.cmip6.tmax_c.value,
        tmax_ensemble_min_c=m.cmip6.tmax_c.ensemble_min if m.cmip6.is_ensemble else None,
        tmax_ensemble_max_c=m.cmip6.tmax_c.ensemble_max if m.cmip6.is_ensemble else None,
        tmin_c=m.cmip6.tmin_c.value,
        tmin_ensemble_min_c=m.cmip6.tmin_c.ensemble_min if m.cmip6.is_ensemble else None,
        tmin_ensemble_max_c=m.cmip6.tmin_c.ensemble_max if m.cmip6.is_ensemble else None,
        prec_mm=m.cmip6.precipitation_mm.value,
        prec_ensemble_min_mm=(
            m.cmip6.precipitation_mm.ensemble_min if m.cmip6.is_ensemble else None
        ),
        prec_ensemble_max_mm=(
            m.cmip6.precipitation_mm.ensemble_max if m.cmip6.is_ensemble else None
        ),
        h3_join_resolution=8,
        ensemble_note=ENSEMBLE_DESCRIPTION if m.cmip6.is_ensemble else None,
    )

    comparison_climate: ClimateScenarioProjectionItem | None = None
    scenario_delta: dict[str, float | None] | None = None
    if request.comparison_scenario or request.comparison_year is not None:
        try:
            comp_detail = get_urban_ward_detail(
                ward_uid,
                year=request.comparison_year or request.year,
                scenario=request.comparison_scenario or request.scenario,
                model=request.comparison_climate_model or request.climate_model,
                month=request.comparison_month or month,
            )
            cm = comp_detail.metrics.cmip6
            comparison_climate = ClimateScenarioProjectionItem(
                availability="available" if cm.tmax_c.value is not None else "unavailable",
                resolved_ssp=cm.resolved_ssp or cm.scenario,
                ssp_label=cm.ssp_label or cm.scenario.upper(),
                model=cm.model,
                is_ensemble=cm.is_ensemble,
                gcm_count=3 if cm.is_ensemble else 1,
                requested_year=request.comparison_year or request.year,
                resolved_period=cm.resolved_climate_period,
                month=cm.month,
                tmax_c=cm.tmax_c.value,
                tmax_ensemble_min_c=cm.tmax_c.ensemble_min if cm.is_ensemble else None,
                tmax_ensemble_max_c=cm.tmax_c.ensemble_max if cm.is_ensemble else None,
                tmin_c=cm.tmin_c.value,
                prec_mm=cm.precipitation_mm.value,
                h3_join_resolution=8,
                ensemble_note=ENSEMBLE_DESCRIPTION if cm.is_ensemble else None,
            )
            scenario_delta = {
                "delta_tmax_c": (
                    round(cm.tmax_c.value - m.cmip6.tmax_c.value, 3)
                    if cm.tmax_c.value is not None and m.cmip6.tmax_c.value is not None
                    else None
                ),
                "delta_tmin_c": (
                    round(cm.tmin_c.value - m.cmip6.tmin_c.value, 3)
                    if cm.tmin_c.value is not None and m.cmip6.tmin_c.value is not None
                    else None
                ),
                "delta_prec_mm": (
                    round(
                        cm.precipitation_mm.value - m.cmip6.precipitation_mm.value, 3
                    )
                    if cm.precipitation_mm.value is not None
                    and m.cmip6.precipitation_mm.value is not None
                    else None
                ),
            }
        except Exception:
            comparison_climate = None

    climate_ev = ClimateProjectionEvidence(
        availability=primary_climate.availability,
        primary=primary_climate,
        comparison=comparison_climate,
        scenario_delta=scenario_delta,
    )

    urban_ev = UrbanContextEvidence(
        availability="available",
        land_cover_fractions={
            "tree_cover_fraction": (
                m.track_b_lst.tree_cover_fraction.value
                if m.track_b_lst.tree_cover_fraction
                else None
            ),
            "built_up_fraction": (
                m.track_b_lst.built_up_fraction.value
                if m.track_b_lst.built_up_fraction
                else None
            ),
            "water_fraction": (
                m.track_b_lst.water_fraction.value
                if m.track_b_lst.water_fraction
                else None
            ),
        },
        population_density_per_km2=(
            m.population.worldpop_density_per_km2_estimate.value
            if m.population.worldpop_density_per_km2_estimate
            else None
        ),
        vulnerability_context=m.vulnerability.model_dump(),
        vulnerability_status="ward_area_weighted_h3_r8",
    )

    unavailable_sections: list[str] = []
    if surface_ev.availability == "unavailable":
        unavailable_sections.append("surface_heat_model")
    if live_ev.availability == "unavailable":
        unavailable_sections.append("live_atmospheric")
    if climate_ev.availability == "unavailable":
        unavailable_sections.append("climate_projection")
    if unavailable_metrics:
        unavailable_sections.extend(unavailable_metrics)

    guardrails = [
        *CORE_SCIENTIFIC_GUARDRAILS,
        "Vulnerability indices are not direct measurements of health outcomes.",
        "Population exposure scores (0–100) and WorldPop density estimates are NOT ward population headcount totals.",
        "Missing or partial ward metrics must never be interpreted as zero or low risk.",
    ]
    if ward.is_small_ward_sub_h3_r8 and ward.underlying_resolution_warning:
        guardrails.append(ward.underlying_resolution_warning)

    # Stage 12.8: Attach regional CAMS multi-hazard context for GBA ward (preserving shared-node disclosure)
    from app.services.air_quality_intelligence import (
        get_nearest_caaqms_stations,
        nearest_cams_grid_node,
    )
    from app.services.multi_hazard_intelligence import (
        MULTI_HAZARD_GUARDRAILS,
        _gba_ward_counts_by_cams_node,
        classify_multi_hazard_combination,
    )

    w_cams_id, w_cams_lat, w_cams_lon = nearest_cams_grid_node(
        ward.centroid_latitude, ward.centroid_longitude
    )
    w_shared_count = _gba_ward_counts_by_cams_node().get(w_cams_id, 1)
    w_comp_cams_id: str | None = None
    if comp_uid:
        try:
            from app.services.urban_ward_aggregation import get_urban_ward_detail

            c_det = get_urban_ward_detail(comp_uid, year=request.year, scenario=request.scenario, month=month)
            w_comp_cams_id, _, _ = nearest_cams_grid_node(
                c_det.ward.centroid_latitude, c_det.ward.centroid_longitude
            )
        except Exception:
            w_comp_cams_id = None

    w_haz = m.vulnerability.heat_hazard.value
    w_api_score = (
        adaptation_priority_payload.get("priority_score")
        if adaptation_priority_payload
        else None
    )
    # Stage 13.0A: Strictly separate CMIP6 heat hazard from Stage 7 adaptation priority
    w_is_elev_heat_hazard: bool | None = None if w_haz is None else (w_haz >= 55.0)
    w_is_elev_api: bool | None = (
        None if w_api_score is None else (float(w_api_score) >= 55.0)
    )
    # Stage 13.0B: Never compare instantaneous hourly CAMS PM2.5/PM10 against CPCB 24-hour NAAQS
    w_is_elev_aq: bool | None = (
        None
        if live_ev.availability == "unavailable" or live_ev.us_aqi is None
        else (live_ev.us_aqi > 100.0)
    )
    w_mh = classify_multi_hazard_combination(
        is_elevated_heat=w_is_elev_heat_hazard,
        is_elevated_aq=w_is_elev_aq,
        heat_completeness=detail.ward.ward_data_completeness if hasattr(detail.ward, "ward_data_completeness") else "complete",
        aq_completeness="complete" if live_ev.availability == "available" else ("partial" if live_ev.availability == "partial" else "unavailable"),
        heat_temporal_basis=f"CMIP6 {m.cmip6.resolved_climate_period or request.year} ({m.cmip6.scenario.upper()}) + static 2021–2025 Track B ΔLST",
        aq_temporal_basis=f"live CAMS snapshot ({getattr(live_ev, 'air_quality_observation_time_utc', None) or 'UTC'})",
        heat_spatial_res="GBA ward aggregate of H3 r8 (~0.74 km²) + CMIP6 ~4.5 km",
        cams_node_id=w_cams_id,
        shared_ward_count=w_shared_count,
    )
    w_nearest_st = get_nearest_caaqms_stations(ward.centroid_latitude, ward.centroid_longitude, limit=1)
    ward_multi_hazard_payload = {
        **w_mh.model_dump(),
        "is_elevated_heat_hazard": w_is_elev_heat_hazard,
        "is_elevated_adaptation_priority": w_is_elev_api,
        "heat_vulnerability_context": (
            f"Composite thermal vulnerability={m.vulnerability.composite_vulnerability.value}, "
            f"heat sensitivity={m.vulnerability.heat_sensitivity.value}, "
            f"green cooling={m.vulnerability.green_cooling.value}."
        ),
        "aq_averaging_period_note": (
            "Live Open-Meteo CAMS PM2.5/PM10 are instantaneous hourly values and are NOT compared against CPCB 24-hour NAAQS standards."
        ),
        "cams_grid_node_id": w_cams_id,
        "cams_grid_coords": {"latitude": w_cams_lat, "longitude": w_cams_lon},
        "shared_gba_ward_count_on_node": w_shared_count,
        "shared_cams_grid_with_comparison": (
            w_cams_id == w_comp_cams_id if w_comp_cams_id else None
        ),
        "nearest_caaqms_station": w_nearest_st[0].model_dump() if w_nearest_st else None,
        "guardrails": list(MULTI_HAZARD_GUARDRAILS),
    }

    # Stage 13: Attach historical NASA VIIRS VNP21A2.002 day/night LST evidence for GBA ward
    ward_viirs_payload: dict[str, Any] | None = None
    try:
        from app.services.historical_heat_intelligence import (
            compare_historical_heat_units,
            get_historical_heat_ward_detail,
        )

        v_det = get_historical_heat_ward_detail(ward_uid)
        ward_viirs_payload = {
            "product": "NASA VIIRS VNP21A2.002 (8-Day 1 km Day/Night LST&E, TES algorithm)",
            "doi": v_det.doi_url,
            "temporal_window": v_det.temporal_window,
            "native_resolution_m": v_det.native_resolution_m,
            "day_lst_median_c": v_det.day_lst_median_c,
            "night_lst_median_c": v_det.night_lst_median_c,
            "day_night_diff_c": v_det.day_night_diff_c,
            "paired_day_night_diff_c": v_det.paired_day_night_diff_c,
            "day_anomaly_vs_metro_c": v_det.day_anomaly_vs_metro_c,
            "night_anomaly_vs_metro_c": v_det.night_anomaly_vs_metro_c,
            "day_valid_fraction": v_det.day_valid_fraction,
            "night_valid_fraction": v_det.night_valid_fraction,
            "day_obs_count": v_det.day_obs_count,
            "night_obs_count": v_det.night_obs_count,
            "unique_viirs_pixel_count": v_det.unique_viirs_pixel_count,
            "is_small_ward_sub_viirs_1km": v_det.is_small_ward_sub_viirs_1km,
            "resolution_warning": v_det.resolution_warning,
            "persistent_day_warmth": v_det.persistent_day_warmth,
            "persistent_night_warmth": v_det.persistent_night_warmth,
            "persistent_day_and_night_warmth": v_det.persistent_day_and_night_warmth,
            "small_diurnal_cooling_with_warm_night": v_det.small_diurnal_cooling_with_warm_night,
            "seasonal_profiles": [s.model_dump() for s in v_det.seasonal_profiles],
        }
        if comp_uid:
            try:
                v_cmp = compare_historical_heat_units("gba_ward", ward_uid, comp_uid)
                ward_viirs_payload["comparison"] = {
                    "unit_b_name": v_cmp.unit_b.unit_name,
                    "day_lst_diff_a_minus_b_c": v_cmp.day_lst_diff_a_minus_b_c,
                    "night_lst_diff_a_minus_b_c": v_cmp.night_lst_diff_a_minus_b_c,
                    "diurnal_range_diff_a_minus_b_c": v_cmp.diurnal_range_diff_a_minus_b_c,
                    "spatial_support_note": v_cmp.spatial_support_note,
                }
            except Exception:
                pass
    except Exception:
        ward_viirs_payload = None

    # Stage 16: Attach spatially robust urban heat analysis evidence (Moran's I, LISA, urban vs peri-urban)
    ward_spatial_heat_payload: dict[str, Any] | None = None
    try:
        from app.services.spatial_heat_analysis import build_advisor_spatial_heat_evidence

        ward_spatial_heat_payload = build_advisor_spatial_heat_evidence(ward_uid=ward_uid)
    except Exception:
        ward_spatial_heat_payload = None

    # Stage 17: Attach unified ward adaptation decision intelligence (observations vs projections vs screening hypotheses)
    ward_decision_payload: dict[str, Any] | None = None
    try:
        from app.services.adaptation_decision_intelligence import (
            build_advisor_adaptation_decision_evidence,
        )

        ward_decision_payload = build_advisor_adaptation_decision_evidence(
            ward_uid=ward_uid,
            year=request.year,
            scenario=request.scenario,
            model=request.climate_model,
            month=month,
        )
    except Exception:
        ward_decision_payload = None

    return AdvisorStructuredEvidence(
        generated_at_utc=datetime.now(timezone.utc).isoformat(),
        spatial_scope=scope,
        surface_heat_model=surface_ev,
        live_atmospheric=live_ev,
        climate_projection=climate_ev,
        urban_context=urban_ev,
        ward_evidence=ward_ev,
        multi_hazard_context=ward_multi_hazard_payload,
        historical_viirs_heat=ward_viirs_payload,
        spatial_heat_analysis=ward_spatial_heat_payload,
        adaptation_decision_intelligence=ward_decision_payload,
        scientific_guardrails=guardrails,
        unavailable_sections=unavailable_sections,
    )


def _build_metro_admin_structured_evidence(
    request: AdvisorEvidenceRequest,
) -> AdvisorStructuredEvidence:
    """Build grounded Stage 12.5 structured evidence for a metropolitan administrative unit."""
    from app.services.admin_analytics_aggregation import get_admin_unit_profile

    month = request.month or 4
    level = request.admin_level
    unit_id = (request.admin_unit_id or "").strip()
    if not level or not unit_id:
        raise ValueError("Both admin_level and admin_unit_id are required for admin_unit evidence.")

    profile = get_admin_unit_profile(
        level=level,
        unit_id=unit_id,
        year=request.year,
        scenario=request.scenario,
        model=request.climate_model,
        month=month,
    )
    unit = profile.unit
    m = profile.metrics

    scope = SpatialScopeMetadata(
        input_mode="metro_admin_unit",
        resolved_admin_level=unit.admin_level,
        resolved_admin_unit_id=unit.admin_id,
        resolved_admin_unit_name=unit.name,
        centroid_latitude=unit.centroid_lat,
        centroid_longitude=unit.centroid_lon,
        requested_aggregation="admin_unit",
        spatial_aggregation_status="supported_metro_admin_unit",
        spatial_aggregation_note=(
            f"Area-weighted H3 r8 aggregate for {unit.admin_level_label} '{unit.name}' "
            f"({unit.area_km2:.2f} km², {unit.intersecting_h3_cell_count} intersecting H3 r8 cells, "
            f"{unit.h3_coverage_fraction * 100:.1f}% H3 grid coverage)."
        ),
    )

    lst_val = m.track_b_lst.predicted_delta_lst_c
    surface_ev = SurfaceHeatModelEvidence(
        availability="available" if lst_val.value is not None else "unavailable",
        status=lst_val.completeness_status,
        predicted_delta_lst_c=lst_val.value,
        model_track="track_b_static_v1",
        model_version=m.track_b_lst.model_version,
        model_sha256=m.track_b_lst.model_sha256,
        spatial_resolution=(
            f"Area-weighted {unit.admin_level_label} aggregate of H3 r8 (~0.74 km²) over "
            f"{unit.intersecting_h3_cell_count} intersecting cells (~100m native Landsat TIRS)"
        ),
        unavailable_reason=(
            None
            if lst_val.value is not None
            else f"No valid terrestrial Track B H3 cells intersect {unit.name}."
        ),
    )

    live_ev = _gather_live_atmospheric(scope, include_live=request.include_live_environment)

    prim_avail: Literal["available", "partial", "unavailable"] = (
        "available"
        if m.cmip6.tmax_c.completeness_status == "complete"
        else ("partial" if m.cmip6.tmax_c.value is not None else "unavailable")
    )
    primary_climate = ClimateScenarioProjectionItem(
        availability=prim_avail,
        resolved_ssp=m.cmip6.resolved_ssp,
        ssp_label=m.cmip6.ssp_label,
        model=m.cmip6.model,
        is_ensemble=m.cmip6.is_ensemble,
        requested_year=m.cmip6.year,
        resolved_period=m.cmip6.resolved_climate_period,
        month=m.cmip6.month,
        tmax_c=m.cmip6.tmax_c.value,
        tmin_c=m.cmip6.tmin_c.value,
        prec_mm=m.cmip6.precipitation_mm.value,
        tmax_ensemble_min_c=m.cmip6.tmax_c.ensemble_min,
        tmax_ensemble_max_c=m.cmip6.tmax_c.ensemble_max,
        tmin_ensemble_min_c=m.cmip6.tmin_c.ensemble_min,
        tmin_ensemble_max_c=m.cmip6.tmin_c.ensemble_max,
        prec_ensemble_min_mm=m.cmip6.precipitation_mm.ensemble_min,
        prec_ensemble_max_mm=m.cmip6.precipitation_mm.ensemble_max,
    )

    comparison_climate: ClimateScenarioProjectionItem | None = None
    scenario_delta: dict[str, float | None] | None = None
    if request.comparison_scenario or request.comparison_year is not None:
        comp_profile = get_admin_unit_profile(
            level=level,
            unit_id=unit_id,
            year=request.comparison_year or request.year,
            scenario=request.comparison_scenario or request.scenario,
            model=request.comparison_climate_model or request.climate_model,
            month=request.comparison_month or month,
        )
        cm = comp_profile.metrics.cmip6
        comp_avail: Literal["available", "partial", "unavailable"] = (
            "available"
            if cm.tmax_c.completeness_status == "complete"
            else ("partial" if cm.tmax_c.value is not None else "unavailable")
        )
        comparison_climate = ClimateScenarioProjectionItem(
            availability=comp_avail,
            resolved_ssp=cm.resolved_ssp,
            ssp_label=cm.ssp_label,
            model=cm.model,
            is_ensemble=cm.is_ensemble,
            requested_year=cm.year,
            resolved_period=cm.resolved_climate_period,
            month=cm.month,
            tmax_c=cm.tmax_c.value,
            tmin_c=cm.tmin_c.value,
            prec_mm=cm.precipitation_mm.value,
            tmax_ensemble_min_c=cm.tmax_c.ensemble_min,
            tmax_ensemble_max_c=cm.tmax_c.ensemble_max,
            tmin_ensemble_min_c=cm.tmin_c.ensemble_min,
            tmin_ensemble_max_c=cm.tmin_c.ensemble_max,
            prec_ensemble_min_mm=cm.precipitation_mm.ensemble_min,
            prec_ensemble_max_mm=cm.precipitation_mm.ensemble_max,
        )
        if primary_climate.tmax_c is not None and comparison_climate.tmax_c is not None:
            scenario_delta = {
                "tmax_delta_c": _safe_float(
                    comparison_climate.tmax_c - primary_climate.tmax_c, 2
                ),
                "tmin_delta_c": (
                    _safe_float(comparison_climate.tmin_c - primary_climate.tmin_c, 2)
                    if primary_climate.tmin_c is not None
                    and comparison_climate.tmin_c is not None
                    else None
                ),
                "precipitation_delta_mm": (
                    _safe_float(
                        comparison_climate.prec_mm - primary_climate.prec_mm,
                        1,
                    )
                    if primary_climate.prec_mm is not None
                    and comparison_climate.prec_mm is not None
                    else None
                ),
            }

    climate_ev = ClimateProjectionEvidence(
        availability=prim_avail,
        primary=primary_climate,
        comparison=comparison_climate,
        scenario_delta=scenario_delta,
    )

    urban_ev = UrbanContextEvidence(
        availability="available" if m.land_cover.built_up_fraction.value is not None else "unavailable",
        land_cover_fractions={
            "tree_cover_fraction": m.land_cover.tree_cover_fraction.value,
            "built_up_fraction": m.land_cover.built_up_fraction.value,
            "water_fraction": m.land_cover.water_fraction.value,
        },
        population_density_per_km2=m.population.worldpop_density_per_km2_estimate.value
        if m.population.worldpop_density_per_km2_estimate
        else None,
        vulnerability_context={
            "composite_vulnerability": m.vulnerability.composite_vulnerability.value,
            "heat_hazard": m.vulnerability.heat_hazard.value,
            "heat_sensitivity": m.vulnerability.heat_sensitivity.value,
            "green_cooling": m.vulnerability.green_cooling.value,
            "population_exposure": m.vulnerability.population_exposure.value,
            "network_accessibility": m.accessibility.network_accessibility_score.value,
            "nearest_park_walk_m": m.accessibility.nearest_park_walk_m.value,
            "nearest_hospital_walk_m": m.accessibility.nearest_hospital_walk_m.value,
        },
        vulnerability_status=m.vulnerability.composite_vulnerability.completeness_status,
    )

    comparison_unit_payload: dict[str, Any] | None = None
    comp_uid = (request.comparison_admin_unit_id or "").strip()
    if comp_uid and comp_uid != unit.admin_id:
        try:
            cp = get_admin_unit_profile(
                level=level,
                unit_id=comp_uid,
                year=request.year,
                scenario=request.scenario,
                model=request.climate_model,
                month=month,
            )
            comparison_unit_payload = {
                "admin_id": cp.unit.admin_id,
                "name": cp.unit.name,
                "admin_level": cp.unit.admin_level,
                "area_km2": cp.unit.area_km2,
                "h3_coverage_fraction": cp.unit.h3_coverage_fraction,
                "overall_completeness": cp.overall_completeness,
                "predicted_delta_lst_c": cp.metrics.track_b_lst.predicted_delta_lst_c.value,
                "cmip6_tmax_c": cp.metrics.cmip6.tmax_c.value,
                "heat_hazard": cp.metrics.vulnerability.heat_hazard.value,
                "composite_vulnerability": cp.metrics.vulnerability.composite_vulnerability.value,
                "green_cooling": cp.metrics.vulnerability.green_cooling.value,
                "population_exposure": cp.metrics.vulnerability.population_exposure.value,
                "network_accessibility": cp.metrics.accessibility.network_accessibility_score.value,
            }
        except Exception:
            comparison_unit_payload = None

    # Stage 12.6: Attach structured Air Quality intelligence (CAAQMS proximity + native CAMS grid node)
    from app.services.air_quality_intelligence import (
        CAMS_NATIVE_RESOLUTION_TEXT,
        SOURCE_ATTRIBUTION_DISCLAIMER,
        get_nearest_caaqms_stations,
        nearest_cams_grid_node,
    )

    aq_lat = float(unit.centroid_lat or 12.9716)
    aq_lon = float(unit.centroid_lon or 77.5946)
    cams_node_id, cams_lat, cams_lon = nearest_cams_grid_node(aq_lat, aq_lon)
    nearest_stations = get_nearest_caaqms_stations(aq_lat, aq_lon, limit=3)
    comp_cams_node_id: str | None = None
    if comparison_unit_payload and request.comparison_admin_unit_id:
        try:
            from app.services.admin_analytics_aggregation import (
                get_metro_admin_analytics_store,
            )

            c_meta = get_metro_admin_analytics_store().units_by_level[level].get(
                request.comparison_admin_unit_id
            )
            if c_meta and c_meta.centroid_lat and c_meta.centroid_lon:
                comp_cams_node_id, _, _ = nearest_cams_grid_node(
                    c_meta.centroid_lat, c_meta.centroid_lon
                )
        except Exception:
            comp_cams_node_id = None

    air_quality_intel_payload = {
        "cams_grid_node_id": cams_node_id,
        "cams_grid_node_coords": {"latitude": cams_lat, "longitude": cams_lon},
        "cams_native_resolution": CAMS_NATIVE_RESOLUTION_TEXT,
        "measurement_category_model": "atmospheric_model_estimate",
        "measurement_category_station": "ground_monitoring_station",
        "live_model_pollutants": {
            "pm2_5_ug_m3": live_ev.pm2_5_ug_m3,
            "pm10_ug_m3": live_ev.pm10_ug_m3,
            "us_aqi": live_ev.us_aqi,
            "european_aqi": live_ev.european_aqi,
            "observation_time_utc": getattr(live_ev, "air_quality_observation_time_utc", None)
            or getattr(live_ev, "weather_observation_time_utc", None),
            "availability": live_ev.availability,
        },
        "nearest_caaqms_stations": [
            {
                "station_id": s.station_id,
                "name": s.name,
                "operator": s.operator,
                "distance_km": s.distance_km,
                "inside_gba": s.inside_gba,
                "observation_status": s.observation_status,
            }
            for s in nearest_stations
        ],
        "shared_cams_grid_with_comparison": (
            cams_node_id == comp_cams_node_id if comp_cams_node_id else None
        ),
        "source_attribution_disclaimer": SOURCE_ATTRIBUTION_DISCLAIMER,
    }

    metro_admin_payload = {
        "unit": unit.model_dump(),
        "overall_completeness": profile.overall_completeness,
        "underlying_resolution_warning": profile.underlying_resolution_warning,
        "metrics": m.model_dump(),
        "comparison_unit": comparison_unit_payload,
        "adaptation_priority_status": profile.adaptation_priority_status,
        "adaptation_priority_note": profile.adaptation_priority_note,
        "air_quality_assessment": profile.air_quality_assessment.model_dump(),
        "air_quality_intelligence": air_quality_intel_payload,
        "methodology": profile.methodology,
        "provenance": profile.provenance,
    }

    guardrails = list(CORE_SCIENTIFIC_GUARDRAILS) + [
        f"This profile aggregates H3 r8 cells (~0.74 km²) to {unit.admin_level_label} '{unit.name}' using exact EPSG:32643 intersections.",
        "GBA-only Adaptation Priority Index (API) is NOT available for non-GBA administrative units.",
        "WorldPop population exposure and density estimates are NOT population headcount totals.",
        "Live CAMS air quality (~40 km native atmospheric model) is NOT ground-station observed and must not be attributed to road dust or vehicles.",
        "Any Indian AQI derived from CAMS model data must be labelled 'CPCB-method-derived AQI estimate (based on CAMS)', NOT an official CPCB-observed station AQI.",
        "A 365-day CAMS archive is a rolling one-year retrospective archive, NOT multi-year historical pollution intelligence.",
        "Do not mix US EPA AQI, European EEA AQI, and CPCB-method-derived AQI estimates.",
    ]

    unavailable_sections: list[str] = []
    if surface_ev.availability == "unavailable":
        unavailable_sections.append("surface_heat_model")
    if climate_ev.availability == "unavailable":
        unavailable_sections.append("climate_projection")
    if m.accessibility.accessibility_completeness_status == "unavailable":
        unavailable_sections.append("accessibility")

    # Stage 12.8: Multi-hazard combination context for metropolitan admin unit
    from app.services.multi_hazard_intelligence import (
        MULTI_HAZARD_GUARDRAILS,
        classify_multi_hazard_combination,
    )

    ma_haz = m.vulnerability.heat_hazard.value
    ma_comp = m.vulnerability.composite_vulnerability.value
    # Stage 13.0A: Strictly separate CMIP6 heat hazard from composite vulnerability context
    ma_is_elev_heat_hazard: bool | None = None if ma_haz is None else (ma_haz >= 55.0)
    # Stage 13.0B: Never compare instantaneous hourly CAMS PM2.5/PM10 against CPCB 24-hour NAAQS
    ma_is_elev_aq: bool | None = (
        None
        if live_ev.availability == "unavailable" or live_ev.us_aqi is None
        else (live_ev.us_aqi > 100.0)
    )
    ma_mh = classify_multi_hazard_combination(
        is_elevated_heat=ma_is_elev_heat_hazard,
        is_elevated_aq=ma_is_elev_aq,
        heat_completeness=profile.overall_completeness,
        aq_completeness="complete" if live_ev.availability == "available" else ("partial" if live_ev.availability == "partial" else "unavailable"),
        heat_temporal_basis=f"CMIP6 {m.cmip6.resolved_climate_period or request.year} ({m.cmip6.scenario.upper()}) + static 2021–2025 Track B ΔLST",
        aq_temporal_basis=f"live CAMS snapshot ({getattr(live_ev, 'air_quality_observation_time_utc', None) or 'UTC'})",
        heat_spatial_res=f"{unit.admin_level_label} aggregate of H3 r8 (~0.74 km²) + CMIP6 ~4.5 km",
        cams_node_id=cams_node_id,
    )
    metro_multi_hazard_payload = {
        **ma_mh.model_dump(),
        "is_elevated_heat_hazard": ma_is_elev_heat_hazard,
        "is_elevated_adaptation_priority": None,
        "heat_vulnerability_context": (
            f"Composite thermal vulnerability={ma_comp}, "
            f"heat sensitivity={m.vulnerability.heat_sensitivity.value}, "
            f"green cooling={m.vulnerability.green_cooling.value}."
        ),
        "aq_averaging_period_note": (
            "Live Open-Meteo CAMS PM2.5/PM10 are instantaneous hourly values and are NOT compared against CPCB 24-hour NAAQS standards."
        ),
        "cams_grid_node_id": cams_node_id,
        "shared_cams_grid_with_comparison": air_quality_intel_payload.get(
            "shared_cams_grid_with_comparison"
        ),
        "guardrails": list(MULTI_HAZARD_GUARDRAILS),
    }

    return AdvisorStructuredEvidence(
        generated_at_utc=datetime.now(timezone.utc).isoformat(),
        spatial_scope=scope,
        surface_heat_model=surface_ev,
        live_atmospheric=live_ev,
        climate_projection=climate_ev,
        urban_context=urban_ev,
        metro_admin_evidence=metro_admin_payload,
        multi_hazard_context=metro_multi_hazard_payload,
        scientific_guardrails=guardrails,
        unavailable_sections=unavailable_sections,
    )


def build_advisor_evidence(
    request: AdvisorEvidenceRequest,
) -> AdvisorStructuredEvidence:
    """Aggregate compact, resolution-honest structured evidence for the AI Advisor."""
    if request.ward_uid or request.requested_aggregation == "ward":
        return _build_ward_structured_evidence(request)
    if (
        request.admin_unit_id and request.admin_level
    ) or request.requested_aggregation == "admin_unit":
        return _build_metro_admin_structured_evidence(request)

    scope = _resolve_spatial_scope(request)
    surface_ev, urban_ev = _gather_surface_heat_and_urban_context(scope)
    live_ev = _gather_live_atmospheric(scope, include_live=request.include_live_environment)

    primary_climate = _fetch_single_climate_projection(
        scope=scope,
        scenario=request.scenario,
        warming_level=request.warming_level,
        climate_model=request.climate_model,
        year=request.year,
        month=request.month,
        season=request.season,
    )

    comparison_climate: ClimateScenarioProjectionItem | None = None
    scenario_delta: dict[str, float | None] | None = None
    if request.comparison_scenario or request.comparison_year is not None:
        comparison_climate = _fetch_single_climate_projection(
            scope=scope,
            scenario=request.comparison_scenario or request.scenario,
            warming_level=None,
            climate_model=request.comparison_climate_model or request.climate_model,
            year=request.comparison_year or request.year,
            month=request.comparison_month or request.month,
            season=request.season,
        )
        if (
            primary_climate.availability != "unavailable"
            and comparison_climate.availability != "unavailable"
        ):
            scenario_delta = {
                "delta_tmax_c": (
                    round(comparison_climate.tmax_c - primary_climate.tmax_c, 3)
                    if comparison_climate.tmax_c is not None and primary_climate.tmax_c is not None
                    else None
                ),
                "delta_tmin_c": (
                    round(comparison_climate.tmin_c - primary_climate.tmin_c, 3)
                    if comparison_climate.tmin_c is not None and primary_climate.tmin_c is not None
                    else None
                ),
                "delta_prec_mm": (
                    round(comparison_climate.prec_mm - primary_climate.prec_mm, 3)
                    if comparison_climate.prec_mm is not None and primary_climate.prec_mm is not None
                    else None
                ),
            }

    climate_ev = ClimateProjectionEvidence(
        availability=primary_climate.availability,
        primary=primary_climate,
        comparison=comparison_climate,
        scenario_delta=scenario_delta,
    )

    unavailable_sections: list[str] = []
    if scope.spatial_aggregation_status == "unavailable":
        unavailable_sections.append("spatial_aggregation")
    if surface_ev.availability == "unavailable":
        unavailable_sections.append("surface_heat_model")
    if live_ev.availability == "unavailable":
        unavailable_sections.append("live_atmospheric")
    if climate_ev.availability == "unavailable":
        unavailable_sections.append("climate_projection")
    if urban_ev.availability == "unavailable":
        unavailable_sections.append("urban_context")

    # Stage 13: Attach historical NASA VIIRS VNP21A2.002 day/night LST evidence for H3 cell
    cell_viirs_payload: dict[str, Any] | None = None
    if scope.resolved_h3_cell_id:
        try:
            from app.services.historical_heat_intelligence import get_historical_heat_grid_cell_detail

            vc = get_historical_heat_grid_cell_detail(scope.resolved_h3_cell_id)
            cell_viirs_payload = {
                "product": "NASA VIIRS VNP21A2.002 (8-Day 1 km Day/Night LST&E, TES algorithm)",
                "doi": vc.doi_url,
                "temporal_window": vc.temporal_window,
                "native_resolution_m": vc.native_resolution_m,
                "viirs_pixel_id": vc.viirs_pixel_id,
                "day_lst_median_c": vc.day_lst_median_c,
                "night_lst_median_c": vc.night_lst_median_c,
                "day_night_diff_c": vc.day_night_diff_c,
                "day_anomaly_vs_metro_c": vc.day_anomaly_vs_metro_c,
                "night_anomaly_vs_metro_c": vc.night_anomaly_vs_metro_c,
                "day_valid_fraction": vc.day_valid_fraction,
                "night_valid_fraction": vc.night_valid_fraction,
                "persistent_day_and_night_warmth": vc.persistent_day_and_night_warmth,
                "resolution_warning": vc.resolution_warning,
            }
        except Exception:
            cell_viirs_payload = None

    return AdvisorStructuredEvidence(
        generated_at_utc=datetime.now(timezone.utc).isoformat(),
        spatial_scope=scope,
        surface_heat_model=surface_ev,
        live_atmospheric=live_ev,
        climate_projection=climate_ev,
        urban_context=urban_ev,
        historical_viirs_heat=cell_viirs_payload,
        unavailable_sections=unavailable_sections,
    )
