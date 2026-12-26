"""Stage 12.5 — Reusable Metropolitan Administrative Climate Aggregation Engine.

Aggregates existing Bengaluru H3 r8 analytical layers (CMIP6 climate scenarios,
Track B daytime ΔLST, WorldCover 2021 land-cover & cooling indicators, WorldPop 2020
population exposure, composite vulnerability, and 2026 OSM pedestrian accessibility)
into Stage 12.4 metropolitan administrative boundaries using exact EPSG:32643
polygon-to-H3 intersection areas.

Scientific & architectural guarantees:
- Reuses existing H3 static & scenario caches from urban_ward_aggregation.py (zero
  duplicated pipelines, zero modified formulas).
- Preserves GBA 369-ward Stage 6–9 implementation untouched.
- Never extrapolates GBA-only Adaptation Priority Index (API) to non-GBA levels.
- Never forces live CAMS air quality (~10–40 km gridded model) into static profiles.
- Never converts WorldPop log-density indicators into fabricated population totals.
- Never replaces missing values with 0.0; tracks contributing/missing cell counts,
  valid_area_coverage_fraction against total unit area, and complete/partial/unavailable.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Literal

import pandas as pd
from pydantic import BaseModel, Field

from types import SimpleNamespace

from app.services.climate_data.bengaluru_climate_store import (
    ENSEMBLE_MODEL_ALIASES,
    get_bengaluru_climate_store,
)
from app.services.climate_data.loaders.worldclim_locator import period_for_year
from app.services.climate_data.ssp_resolution import resolve_ssp_scenario
from app.services.urban_climate import month_for_season
from app.services.metro_admin_geography import (
    ADMIN_LEVEL_LABELS,
    DEFAULT_METRO_ADMIN_DIR,
    AdminLevelKey,
    MetroAdminLevelKey,
    _load_indexed_level_features,
    _load_manifest,
)
from app.services.single_flight import SingleFlightCache
from app.services.urban_grid import get_urban_grid
from app.services.urban_vulnerability import get_urban_vulnerability_grid_scores
from app.services.urban_ward_aggregation import (
    AggregatedMetricValue,
    CompletenessStatus,
    WardAccessibilityMetrics,
    WardCmip6Metrics,
    WardPopulationContext,
    WardTrackBLstMetrics,
    WardVulnerabilityMetrics,
    _cached_static_h3_maps,
    aggregate_accessibility_rows,
    aggregate_area_weighted_metric,
    aggregate_cmip6_variable,
)

METRO_ANALYTICAL_LEVELS: tuple[MetroAdminLevelKey, ...] = (
    "municipality",
    "gram_panchayat",
    "village",
    "taluk",
)

TYPICAL_H3_R8_AREA_KM2 = 0.74


class AdminAnalyticsAssetIntegrityError(RuntimeError):
    """Raised when the Stage 12.5 crosswalk asset is missing or fails checksum verification."""


class AdminUnitNotFoundError(LookupError):
    """Raised when an administrative unit_id does not exist for the requested level."""


class AdminLandCoverMetrics(BaseModel):
    tree_cover_fraction: AggregatedMetricValue
    built_up_fraction: AggregatedMetricValue
    water_fraction: AggregatedMetricValue
    source: str = "ESA WorldCover 2021 v200 (10m native → H3 r8 → area-weighted admin unit)"
    aggregation_method: str = "area_weighted_mean_over_valid_h3_r8_overlap"
    note: str = (
        "Fractions in [0, 1] aggregated via exact EPSG:32643 intersection areas with "
        "canonical H3 r8 cells. Missing cells are excluded from numerator and tracked "
        "in valid_area_coverage_fraction."
    )


class AirQualityIntegrationAssessment(BaseModel):
    aggregation_status: Literal["not_aggregated_live_gridded_model"] = (
        "not_aggregated_live_gridded_model"
    )
    available_live_variables: list[str] = Field(
        default_factory=lambda: [
            "pm2_5_ug_m3",
            "pm10_ug_m3",
            "nitrogen_dioxide_ug_m3",
            "ozone_ug_m3",
            "us_aqi",
            "european_aqi",
        ]
    )
    provider: str = "Open-Meteo Air Quality API (CAMS / regional atmospheric models)"
    native_resolution: str = "~10–40 km gridded atmospheric model (NOT ground monitoring stations)"
    live_endpoint: str = "/api/environment/current"
    reason_not_aggregated: str = (
        "Live CAMS air-quality estimates are coarse (~10–40 km) real-time atmospheric model "
        "outputs without historical multi-year H3 archive or station-level attribution. "
        "Aggregating repeated point queries across 1,800+ villages/GPs would misrepresent "
        "spatial precision and cannot identify road or construction dust. Retained as a "
        "separate live environmental capability."
    )


class AdminUnitMetadata(BaseModel):
    admin_id: str
    name: str
    admin_level: MetroAdminLevelKey
    admin_level_label: str
    subtype: str | None = None
    parent_district: str | None = None
    parent_taluk: str | None = None
    parent_block: str | None = None
    source_code: str | None = None
    source_name: str
    reference_date: str
    area_km2: float
    intersects_gba: bool
    outside_gba: bool
    centroid_lon: float | None = None
    centroid_lat: float | None = None
    intersecting_h3_cell_count: int
    h3_covered_area_km2: float
    h3_coverage_fraction: float = Field(ge=0.0, le=1.0)
    is_sub_h3_r8_unit: bool


class AdminUnitMetricsBundle(BaseModel):
    cmip6: WardCmip6Metrics
    track_b_lst: WardTrackBLstMetrics
    land_cover: AdminLandCoverMetrics
    vulnerability: WardVulnerabilityMetrics
    population: WardPopulationContext
    accessibility: WardAccessibilityMetrics


class AdminUnitProfileResponse(BaseModel):
    city: str = "bengaluru"
    geography_scope: Literal["metropolitan_admin_aggregated"] = (
        "metropolitan_admin_aggregated"
    )
    unit: AdminUnitMetadata
    metrics: AdminUnitMetricsBundle
    overall_completeness: CompletenessStatus
    underlying_resolution_warning: str | None = None
    adaptation_priority_status: Literal["not_available_gba_wards_only"] = (
        "not_available_gba_wards_only"
    )
    adaptation_priority_note: str = (
        "Stage 7 Adaptation Priority Index (API) is validated and defined exclusively "
        "for the 369 official GBA municipal wards and is not extrapolated to non-GBA jurisdictions."
    )
    air_quality_assessment: AirQualityIntegrationAssessment = Field(
        default_factory=AirQualityIntegrationAssessment
    )
    methodology: dict[str, Any]
    provenance: dict[str, Any]
    generation_time_ms: float


class AdminLevelScoreItem(BaseModel):
    admin_id: str
    name: str
    admin_level: MetroAdminLevelKey
    parent_district: str | None = None
    parent_taluk: str | None = None
    area_km2: float
    intersecting_h3_cell_count: int
    h3_coverage_fraction: float
    is_sub_h3_r8_unit: bool
    completeness_status: CompletenessStatus
    # Core analytical metrics (None when unavailable — never 0.0)
    predicted_delta_lst_c: float | None = None
    cmip6_tmax_c: float | None = None
    cmip6_tmin_c: float | None = None
    cmip6_precipitation_mm: float | None = None
    heat_hazard: float | None = None
    composite_vulnerability: float | None = None
    heat_sensitivity: float | None = None
    green_cooling: float | None = None
    population_exposure: float | None = None
    tree_cover_fraction: float | None = None
    built_up_fraction: float | None = None
    water_fraction: float | None = None
    network_accessibility: float | None = None
    network_connectivity_score: float | None = None
    nearest_park_walk_m: float | None = None
    nearest_hospital_walk_m: float | None = None


class AdminLevelScoresResponse(BaseModel):
    city: str = "bengaluru"
    admin_level: MetroAdminLevelKey
    admin_level_label: str
    total_units: int
    complete_units: int
    partial_units: int
    unavailable_units: int
    scenario: str
    resolved_ssp: str | None = None
    ssp_label: str | None = None
    model: str
    is_ensemble: bool
    year: int
    resolved_climate_period: str | None = None
    month: int | None = None
    requested_metric: str | None = None
    units: list[AdminLevelScoreItem]
    provenance: dict[str, Any]
    generation_time_ms: float


class AdminAnalyticsLevelSummary(BaseModel):
    level: AdminLevelKey
    label: str
    analytical_engine: Literal["dedicated_gba_ward_pipeline", "metro_admin_h3_aggregation"]
    available: bool
    total_units: int
    units_with_h3_overlap: int
    units_with_ge_95pct_h3_coverage: int
    units_with_partial_h3_coverage: int
    sub_h3_r8_units: int
    supported_metric_groups: list[str]
    unsupported_metrics: list[str]
    endpoint_hint: str


class AdminAnalyticsLevelsResponse(BaseModel):
    city: str = "bengaluru"
    schema_version: str
    h3_resolution: int = 8
    projection_crs_for_areas: str = "EPSG:32643"
    air_quality_assessment: AirQualityIntegrationAssessment = Field(
        default_factory=AirQualityIntegrationAssessment
    )
    levels: list[AdminAnalyticsLevelSummary]


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 256), b""):
            h.update(chunk)
    return h.hexdigest()


class BengaluruMetroAdminAnalyticsStore:
    """Checksum-verified singleton store for Stage 12.5 H3-to-metro-admin crosswalks."""

    def __init__(self, deploy_dir: Path = DEFAULT_METRO_ADMIN_DIR) -> None:
        self.deploy_dir = Path(deploy_dir)
        manifest_path = self.deploy_dir / "crosswalk_manifest.json"
        if not manifest_path.exists():
            raise AdminAnalyticsAssetIntegrityError(
                f"Crosswalk manifest missing at {manifest_path}"
            )
        self.crosswalk_manifest: dict[str, Any] = json.loads(
            manifest_path.read_text(encoding="utf-8")
        )
        self.admin_manifest: dict[str, Any] = _load_manifest(str(self.deploy_dir))

        pq_meta = self.crosswalk_manifest.get("crosswalk_parquet") or {}
        pq_path = self.deploy_dir / str(pq_meta.get("filename") or "")
        if not pq_path.exists():
            raise AdminAnalyticsAssetIntegrityError(
                f"Crosswalk Parquet missing at {pq_path}"
            )
        expected_sha = pq_meta.get("sha256")
        if expected_sha and _sha256_file(pq_path) != expected_sha:
            raise AdminAnalyticsAssetIntegrityError(
                f"SHA-256 mismatch on {pq_path.name}"
            )

        df = pd.read_parquet(pq_path)
        required = {
            "admin_level",
            "admin_id",
            "h3_cell_id",
            "overlap_area_km2",
            "unit_area_weight",
            "cell_area_fraction",
            "is_boundary_cell",
        }
        missing = required - set(df.columns)
        if missing:
            raise AdminAnalyticsAssetIntegrityError(
                f"Crosswalk Parquet missing columns: {sorted(missing)}"
            )

        self.rows_by_unit: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for rec in df.to_dict(orient="records"):
            key = (str(rec["admin_level"]), str(rec["admin_id"]))
            self.rows_by_unit[key].append(rec)

        # Load unit metadata per level from Stage 12.4 validated GeoJSONs
        self.units_by_level: dict[MetroAdminLevelKey, dict[str, AdminUnitMetadata]] = {}
        for level in METRO_ANALYTICAL_LEVELS:
            indexed, _ = _load_indexed_level_features(str(self.deploy_dir), level)
            unit_map: dict[str, AdminUnitMetadata] = {}
            for feat, _bbox in indexed:
                p = feat.get("properties") or {}
                uid = str(p["admin_id"])
                area_km2 = float(p.get("area_km2") or 0.0)
                xrows = self.rows_by_unit.get((level, uid), [])
                h3_cov_km2 = round(sum(float(r["overlap_area_km2"]) for r in xrows), 4)
                cov_frac = (
                    round(min(1.0, h3_cov_km2 / area_km2), 4) if area_km2 > 0 else 0.0
                )
                unit_map[uid] = AdminUnitMetadata(
                    admin_id=uid,
                    name=str(p["name"]),
                    admin_level=level,
                    admin_level_label=str(p.get("admin_level_label") or ADMIN_LEVEL_LABELS[level]),
                    subtype=p.get("subtype"),
                    parent_district=p.get("parent_district"),
                    parent_taluk=p.get("parent_taluk"),
                    parent_block=p.get("parent_block"),
                    source_code=p.get("source_code"),
                    source_name=str(p.get("source_name") or ""),
                    reference_date=str(p.get("reference_date") or ""),
                    area_km2=round(area_km2, 3),
                    intersects_gba=bool(p.get("intersects_gba", False)),
                    outside_gba=bool(p.get("outside_gba", True)),
                    centroid_lon=p.get("centroid_lon"),
                    centroid_lat=p.get("centroid_lat"),
                    intersecting_h3_cell_count=len(xrows),
                    h3_covered_area_km2=h3_cov_km2,
                    h3_coverage_fraction=cov_frac,
                    is_sub_h3_r8_unit=bool(area_km2 < TYPICAL_H3_R8_AREA_KM2),
                )
            self.units_by_level[level] = unit_map


_STORE_CACHE = SingleFlightCache()
_SCORES_CACHE = SingleFlightCache()
_METRO_SCENARIO_H3_CACHE = SingleFlightCache()


def _cached_metro_scenario_h3_maps(
    *,
    year: int,
    scenario: str,
    model_key: str,
    month: int | None,
) -> dict[str, Any]:
    """Query CMIP6 + full-grid vulnerability across ALL 4,752 canonical Bengaluru H3 r8 cells."""

    def _compute() -> dict[str, Any]:
        ssp = resolve_ssp_scenario(requested_scenario=scenario)
        period = period_for_year(year)
        resolved_month = month if month is not None else month_for_season("spring")
        normalized_model = (model_key or "").strip()
        is_ensemble = normalized_model.lower() in ENSEMBLE_MODEL_ALIASES
        model_param = None if is_ensemble else normalized_model

        climate_store = get_bengaluru_climate_store()
        grid = get_urban_grid("bengaluru", 8)
        all_points = [
            (c.h3_cell_id, c.centroid_latitude, c.centroid_longitude)
            for c in grid.cells
        ]
        raw_by_var = climate_store.query_cells(
            cells=all_points,
            scenario=ssp.scenario,
            period=period,
            month=resolved_month,
            model=model_param,
        )
        tmax_samples = raw_by_var.get("tmax", {})
        tmin_samples = raw_by_var.get("tmin", {})
        prec_samples = raw_by_var.get("prec", {})

        def _mk_fv(sample: Any) -> Any:
            if sample is None or sample.value is None:
                return SimpleNamespace(
                    value=None, ensemble_min=None, ensemble_max=None, unavailable=True
                )
            return SimpleNamespace(
                value=round(sample.value, 3),
                ensemble_min=(
                    round(sample.ensemble_min, 3)
                    if sample.ensemble_min is not None
                    else None
                ),
                ensemble_max=(
                    round(sample.ensemble_max, 3)
                    if sample.ensemble_max is not None
                    else None
                ),
                unavailable=False,
            )

        climate_by_h3: dict[str, Any] = {
            cid: SimpleNamespace(
                h3_cell_id=cid,
                future_tmax_c=_mk_fv(tmax_samples.get(cid)),
                future_tmin_c=_mk_fv(tmin_samples.get(cid)),
                future_precipitation_mm=_mk_fv(prec_samples.get(cid)),
            )
            for cid, _lat, _lon in all_points
        }

        vuln_resp = get_urban_vulnerability_grid_scores(
            location="bengaluru",
            year=year,
            scenario=ssp.scenario,
            model=model_param,
            month=resolved_month,
            resolution=8,
            limit=5000,
        )
        comp_by_h3: dict[str, float | None] = {}
        haz_by_h3: dict[str, float | None] = {}
        sens_by_h3: dict[str, float | None] = {}
        green_by_h3: dict[str, float | None] = {}
        pop_exp_by_h3: dict[str, float | None] = {}
        for vc in vuln_resp.cells:
            cid = vc.h3_cell_id
            comp_by_h3[cid] = vc.composite_vulnerability_score
            haz_by_h3[cid] = vc.heat_hazard_score
            sens_by_h3[cid] = vc.heat_sensitivity_score
            green_by_h3[cid] = vc.green_cooling_score
            pop_exp_by_h3[cid] = vc.population_exposure_score

        effective_model = (
            "ensemble_median"
            if is_ensemble
            else (normalized_model or "ensemble_median")
        )
        return {
            "scenario": ssp.scenario,
            "resolved_ssp": ssp.scenario,
            "ssp_label": ssp.label,
            "model": effective_model,
            "is_ensemble": is_ensemble,
            "year": year,
            "resolved_climate_period": period,
            "month": resolved_month,
            "climate_by_h3": climate_by_h3,
            "comp_by_h3": comp_by_h3,
            "haz_by_h3": haz_by_h3,
            "sens_by_h3": sens_by_h3,
            "green_by_h3": green_by_h3,
            "pop_exp_by_h3": pop_exp_by_h3,
        }

    return _METRO_SCENARIO_H3_CACHE.get_or_compute(
        (year, scenario, model_key, month), _compute
    )


def get_metro_admin_analytics_store(
    deploy_dir: Path = DEFAULT_METRO_ADMIN_DIR,
) -> BengaluruMetroAdminAnalyticsStore:
    return _STORE_CACHE.get_or_compute(
        str(deploy_dir),
        lambda: BengaluruMetroAdminAnalyticsStore(deploy_dir=deploy_dir),
    )


def _validate_metro_level(level: str) -> MetroAdminLevelKey:
    if level == "gba_ward":
        raise ValueError(
            "GBA wards retain their dedicated Stage 6–9 endpoints under /api/urban-wards."
        )
    if level not in METRO_ANALYTICAL_LEVELS:
        raise ValueError(
            f"Unsupported metropolitan administrative level '{level}'. "
            f"Supported levels: {', '.join(METRO_ANALYTICAL_LEVELS)}."
        )
    return level  # type: ignore[return-value]


def _aggregate_unit_metrics(
    xrows: list[dict[str, Any]],
    total_area_km2: float,
    static_maps: dict[str, Any],
    scen_maps: dict[str, Any],
) -> tuple[AdminUnitMetricsBundle, CompletenessStatus]:
    climate_by_h3 = scen_maps["climate_by_h3"]

    # A. CMIP6 Climate
    tmax_m = aggregate_cmip6_variable(
        xrows,
        climate_by_h3,
        "future_tmax_c",
        unit="°C",
        digits=2,
        total_area_km2=total_area_km2,
    )
    tmin_m = aggregate_cmip6_variable(
        xrows,
        climate_by_h3,
        "future_tmin_c",
        unit="°C",
        digits=2,
        total_area_km2=total_area_km2,
    )
    prec_m = aggregate_cmip6_variable(
        xrows,
        climate_by_h3,
        "future_precipitation_mm",
        unit="mm",
        digits=1,
        total_area_km2=total_area_km2,
    )
    cmip6_bundle = WardCmip6Metrics(
        scenario=scen_maps["scenario"],
        resolved_ssp=scen_maps["resolved_ssp"],
        ssp_label=scen_maps["ssp_label"],
        model=scen_maps["model"],
        is_ensemble=scen_maps["is_ensemble"],
        year=scen_maps["year"],
        resolved_climate_period=scen_maps["resolved_climate_period"],
        month=scen_maps["month"],
        tmax_c=tmax_m,
        tmin_c=tmin_m,
        precipitation_mm=prec_m,
        provenance_note=(
            "WorldClim v2.1 CMIP6 projections (native 2.5 arc-min ≈ 4.5 km) joined onto "
            "H3 r8 cells and area-weighted to this administrative unit. H3 r8 interpolation "
            "does NOT create independent fine-scale climate projections."
        ),
    )

    # B. Surface Temperature (Track B daytime ΔLST)
    lst_agg = aggregate_area_weighted_metric(
        xrows,
        static_maps["lst_delta_by_h3"],
        unit="°C_scene_relative_delta_lst",
        digits=3,
        total_area_km2=total_area_km2,
    )
    track_b_bundle = WardTrackBLstMetrics(
        predicted_delta_lst_c=lst_agg,
        model_version=static_maps["lst_model_version"],
        model_sha256=static_maps["lst_model_sha256"],
    )

    # C. Environmental Land Cover (ESA WorldCover 2021)
    tree_agg = aggregate_area_weighted_metric(
        xrows,
        static_maps["tree_by_h3"],
        unit="fraction_0_to_1",
        digits=4,
        total_area_km2=total_area_km2,
    )
    built_agg = aggregate_area_weighted_metric(
        xrows,
        static_maps["built_by_h3"],
        unit="fraction_0_to_1",
        digits=4,
        total_area_km2=total_area_km2,
    )
    water_agg = aggregate_area_weighted_metric(
        xrows,
        static_maps["water_by_h3"],
        unit="fraction_0_to_1",
        digits=4,
        total_area_km2=total_area_km2,
    )
    land_cover_bundle = AdminLandCoverMetrics(
        tree_cover_fraction=tree_agg,
        built_up_fraction=built_agg,
        water_fraction=water_agg,
    )

    # D. Vulnerability & Cooling & Exposure Indices
    comp_agg = aggregate_area_weighted_metric(
        xrows,
        scen_maps["comp_by_h3"],
        unit="0_to_100_index",
        digits=2,
        total_area_km2=total_area_km2,
    )
    haz_agg = aggregate_area_weighted_metric(
        xrows,
        scen_maps["haz_by_h3"],
        unit="0_to_100_index",
        digits=2,
        total_area_km2=total_area_km2,
    )
    sens_agg = aggregate_area_weighted_metric(
        xrows,
        scen_maps["sens_by_h3"],
        unit="0_to_100_index",
        digits=2,
        total_area_km2=total_area_km2,
    )
    cool_agg = aggregate_area_weighted_metric(
        xrows,
        scen_maps["green_by_h3"],
        unit="0_to_100_index",
        digits=2,
        total_area_km2=total_area_km2,
    )
    exp_agg = aggregate_area_weighted_metric(
        xrows,
        scen_maps["pop_exp_by_h3"],
        unit="0_to_100_index",
        digits=2,
        total_area_km2=total_area_km2,
    )
    vuln_bundle = WardVulnerabilityMetrics(
        composite_vulnerability=comp_agg,
        heat_hazard=haz_agg,
        heat_sensitivity=sens_agg,
        green_cooling=cool_agg,
        population_exposure=exp_agg,
    )

    # E. Population Context (never fabricates headcounts)
    pop_dens_agg = aggregate_area_weighted_metric(
        xrows,
        static_maps["pop_density_by_h3"],
        unit="people_per_km2_2020_estimate",
        digits=1,
        total_area_km2=total_area_km2,
    )
    pop_bundle = WardPopulationContext(
        population_exposure_index=exp_agg,
        worldpop_density_per_km2_estimate=pop_dens_agg,
    )

    # F. Accessibility (2026 OSM pedestrian network)
    acc_bundle = aggregate_accessibility_rows(
        xrows,
        static_maps["access_by_h3"],
        source_snapshot_utc=static_maps["access_snapshot_utc"],
        total_area_km2=total_area_km2,
    )

    statuses = [
        tmax_m.completeness_status,
        lst_agg.completeness_status,
        comp_agg.completeness_status,
        acc_bundle.accessibility_completeness_status,
    ]
    if all(s == "complete" for s in statuses):
        overall: CompletenessStatus = "complete"
    elif any(s in {"complete", "partial"} for s in statuses):
        overall = "partial"
    else:
        overall = "unavailable"

    return (
        AdminUnitMetricsBundle(
            cmip6=cmip6_bundle,
            track_b_lst=track_b_bundle,
            land_cover=land_cover_bundle,
            vulnerability=vuln_bundle,
            population=pop_bundle,
            accessibility=acc_bundle,
        ),
        overall,
    )


def get_admin_analytics_levels(
    deploy_dir: Path = DEFAULT_METRO_ADMIN_DIR,
) -> AdminAnalyticsLevelsResponse:
    store = get_metro_admin_analytics_store(deploy_dir)
    lstats = store.crosswalk_manifest.get("level_stats") or {}

    levels: list[AdminAnalyticsLevelSummary] = [
        AdminAnalyticsLevelSummary(
            level="gba_ward",
            label="GBA Wards",
            analytical_engine="dedicated_gba_ward_pipeline",
            available=True,
            total_units=369,
            units_with_h3_overlap=369,
            units_with_ge_95pct_h3_coverage=369,
            units_with_partial_h3_coverage=0,
            sub_h3_r8_units=124,
            supported_metric_groups=[
                "cmip6_climate",
                "track_b_delta_lst",
                "vulnerability_indices",
                "accessibility",
                "population_exposure",
                "adaptation_priority_index",
                "interventions",
            ],
            unsupported_metrics=["static_aggregated_air_quality", "population_headcount_total"],
            endpoint_hint="/api/urban-wards",
        )
    ]

    for lvl in METRO_ANALYTICAL_LEVELS:
        st = lstats.get(lvl) or {}
        levels.append(
            AdminAnalyticsLevelSummary(
                level=lvl,
                label=ADMIN_LEVEL_LABELS[lvl],
                analytical_engine="metro_admin_h3_aggregation",
                available=True,
                total_units=int(st.get("total_units") or 0),
                units_with_h3_overlap=int(st.get("units_intersecting_h3_grid") or 0),
                units_with_ge_95pct_h3_coverage=int(
                    st.get("units_with_ge_95pct_h3_coverage") or 0
                ),
                units_with_partial_h3_coverage=int(
                    st.get("units_with_partial_h3_coverage") or 0
                ),
                sub_h3_r8_units=int(st.get("sub_h3_r8_units") or 0),
                supported_metric_groups=[
                    "cmip6_climate",
                    "track_b_delta_lst",
                    "land_cover_fractions",
                    "vulnerability_indices",
                    "population_exposure",
                    "accessibility",
                ],
                unsupported_metrics=[
                    "adaptation_priority_index_gba_wards_only",
                    "static_aggregated_air_quality",
                    "population_headcount_total",
                ],
                endpoint_hint=f"/api/admin-analytics/{lvl}/scores",
            )
        )

    return AdminAnalyticsLevelsResponse(
        schema_version=str(
            store.crosswalk_manifest.get("schema_version")
            or "bengaluru_metro_admin_crosswalk_v1"
        ),
        levels=levels,
    )


def get_admin_unit_profile(
    level: str,
    unit_id: str,
    *,
    year: int = 2050,
    scenario: str = "ssp245",
    model: str | None = None,
    month: int | None = 4,
    deploy_dir: Path = DEFAULT_METRO_ADMIN_DIR,
) -> AdminUnitProfileResponse:
    t0 = time.perf_counter()
    typed_level = _validate_metro_level(level)
    store = get_metro_admin_analytics_store(deploy_dir)
    unit = store.units_by_level[typed_level].get(unit_id)
    if unit is None:
        raise AdminUnitNotFoundError(
            f"Administrative unit '{unit_id}' not found at level '{typed_level}'."
        )

    resolved_ssp = resolve_ssp_scenario(requested_scenario=scenario)
    model_key = (model or "ensemble_median").strip()
    static_maps = _cached_static_h3_maps()
    scen_maps = _cached_metro_scenario_h3_maps(
        year=year,
        scenario=resolved_ssp.scenario,
        model_key=model_key,
        month=month,
    )
    xrows = store.rows_by_unit.get((typed_level, unit_id), [])
    metrics, overall = _aggregate_unit_metrics(
        xrows=xrows,
        total_area_km2=unit.area_km2,
        static_maps=static_maps,
        scen_maps=scen_maps,
    )

    warnings: list[str] = []
    if unit.is_sub_h3_r8_unit:
        warnings.append(
            f"Small administrative unit ({unit.area_km2:.2f} km² < ~0.74 km² H3 r8 cell): "
            "values reflect area-weighted underlying H3 r8 cells, not independent sub-cell measurements."
        )
    if unit.h3_coverage_fraction < 0.95:
        warnings.append(
            f"Partial analytical grid coverage ({unit.h3_coverage_fraction * 100:.1f}% of unit area "
            "intersects the canonical 4,752-cell Bengaluru H3 r8 extent). Uncovered area is excluded "
            "from weighted denominators and reflected in completeness_status."
        )

    level_prov = ((store.admin_manifest.get("levels") or {}).get(typed_level) or {}).get(
        "provenance"
    ) or {}
    return AdminUnitProfileResponse(
        unit=unit,
        metrics=metrics,
        overall_completeness=overall,
        underlying_resolution_warning=" ".join(warnings) if warnings else None,
        methodology={
            "spatial_join": "Exact EPSG:32643 (UTM 43N) polygon-to-H3 r8 intersection areas",
            "weighting": "Area-weighted mean over valid overlapping H3 r8 cells; missing cells never coerced to 0.0",
            "coverage_denominator": "Total administrative polygon area in EPSG:32643",
            "completeness_thresholds": "complete (>=95% valid area & 0 missing cells), partial (>0% valid area), unavailable (0%)",
        },
        provenance={
            "boundary_source": level_prov,
            "crosswalk_schema": store.crosswalk_manifest.get("schema_version"),
            "h3_resolution": 8,
            "cmip6_native_resolution": "2.5 arc-minutes (~4.5 km)",
            "track_b_model_version": static_maps["lst_model_version"],
            "worldcover_source": "ESA WorldCover 2021 v200 (10m native)",
            "worldpop_source": "WorldPop 2020 UN-adjusted (~100m native; exposure index & density only)",
            "accessibility_snapshot_utc": static_maps["access_snapshot_utc"],
        },
        generation_time_ms=round((time.perf_counter() - t0) * 1000.0, 2),
    )


def get_admin_level_scores(
    level: str,
    *,
    year: int = 2050,
    scenario: str = "ssp245",
    model: str | None = None,
    month: int | None = 4,
    metric: str | None = None,
    deploy_dir: Path = DEFAULT_METRO_ADMIN_DIR,
) -> AdminLevelScoresResponse:
    typed_level = _validate_metro_level(level)
    resolved_ssp = resolve_ssp_scenario(requested_scenario=scenario)
    model_key = (model or "ensemble_median").strip()
    cache_key = (str(deploy_dir), typed_level, year, resolved_ssp.scenario, model_key, month)

    def _compute() -> AdminLevelScoresResponse:
        t0 = time.perf_counter()
        store = get_metro_admin_analytics_store(deploy_dir)
        static_maps = _cached_static_h3_maps()
        scen_maps = _cached_metro_scenario_h3_maps(
            year=year,
            scenario=resolved_ssp.scenario,
            model_key=model_key,
            month=month,
        )

        items: list[AdminLevelScoreItem] = []
        complete_n = 0
        partial_n = 0
        unavail_n = 0

        for uid, unit in sorted(
            store.units_by_level[typed_level].items(), key=lambda kv: kv[1].name
        ):
            xrows = store.rows_by_unit.get((typed_level, uid), [])
            bundle, overall = _aggregate_unit_metrics(
                xrows=xrows,
                total_area_km2=unit.area_km2,
                static_maps=static_maps,
                scen_maps=scen_maps,
            )
            if overall == "complete":
                complete_n += 1
            elif overall == "partial":
                partial_n += 1
            else:
                unavail_n += 1

            items.append(
                AdminLevelScoreItem(
                    admin_id=unit.admin_id,
                    name=unit.name,
                    admin_level=typed_level,
                    parent_district=unit.parent_district,
                    parent_taluk=unit.parent_taluk,
                    area_km2=unit.area_km2,
                    intersecting_h3_cell_count=unit.intersecting_h3_cell_count,
                    h3_coverage_fraction=unit.h3_coverage_fraction,
                    is_sub_h3_r8_unit=unit.is_sub_h3_r8_unit,
                    completeness_status=overall,
                    predicted_delta_lst_c=bundle.track_b_lst.predicted_delta_lst_c.value,
                    cmip6_tmax_c=bundle.cmip6.tmax_c.value,
                    cmip6_tmin_c=bundle.cmip6.tmin_c.value,
                    cmip6_precipitation_mm=bundle.cmip6.precipitation_mm.value,
                    heat_hazard=bundle.vulnerability.heat_hazard.value,
                    composite_vulnerability=bundle.vulnerability.composite_vulnerability.value,
                    heat_sensitivity=bundle.vulnerability.heat_sensitivity.value,
                    green_cooling=bundle.vulnerability.green_cooling.value,
                    population_exposure=bundle.vulnerability.population_exposure.value,
                    tree_cover_fraction=bundle.land_cover.tree_cover_fraction.value,
                    built_up_fraction=bundle.land_cover.built_up_fraction.value,
                    water_fraction=bundle.land_cover.water_fraction.value,
                    network_accessibility=bundle.accessibility.network_accessibility_score.value,
                    network_connectivity_score=bundle.accessibility.network_connectivity_score.value,
                    nearest_park_walk_m=bundle.accessibility.nearest_park_walk_m.value,
                    nearest_hospital_walk_m=bundle.accessibility.nearest_hospital_walk_m.value,
                )
            )

        level_prov = ((store.admin_manifest.get("levels") or {}).get(typed_level) or {}).get(
            "provenance"
        ) or {}
        return AdminLevelScoresResponse(
            admin_level=typed_level,
            admin_level_label=ADMIN_LEVEL_LABELS[typed_level],
            total_units=len(items),
            complete_units=complete_n,
            partial_units=partial_n,
            unavailable_units=unavail_n,
            scenario=scen_maps["scenario"],
            resolved_ssp=scen_maps["resolved_ssp"],
            ssp_label=scen_maps["ssp_label"],
            model=scen_maps["model"],
            is_ensemble=scen_maps["is_ensemble"],
            year=scen_maps["year"],
            resolved_climate_period=scen_maps["resolved_climate_period"],
            month=scen_maps["month"],
            requested_metric=None,
            units=items,
            provenance={
                "boundary_source": level_prov,
                "crosswalk_schema": store.crosswalk_manifest.get("schema_version"),
                "h3_resolution": 8,
                "cmip6_native_resolution": "2.5 arc-minutes (~4.5 km)",
                "adaptation_priority_note": "GBA Wards Only — not extrapolated to non-GBA levels.",
            },
            generation_time_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        )

    base = _SCORES_CACHE.get_or_compute(cache_key, _compute)
    if metric:
        return base.model_copy(update={"requested_metric": metric})
    return base
