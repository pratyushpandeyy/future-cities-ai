"""Stage 6C — Backend Ward Aggregation Service for Bengaluru GBA 369 Wards.

Loads and checksum-verifies the Stage 6B GBA 369-ward deployment assets once via a
cached singleton, then aggregates existing H3 r8 metrics (Track B ΔLST, vulnerability
indices, precomputed walking-network accessibility, static land cover, and CMIP6
projections) to the 369 GBA wards and 5 city corporations using exact EPSG:32643
polygon-intersection overlap areas (`bengaluru_gba_wards_r8_crosswalk_v1.parquet`).

Scientific integrity guarantees:
- Never modifies Stage 6B assets, frozen ML binaries, or existing H3 formulas.
- Uses area-weighted means (`sum(val * overlap_area) / sum(valid_overlap_area)`) for
  intensive metrics and 0–100 indices; exposes valid area coverage, contributing/missing
  cell counts, and explicit completeness status (`complete` | `partial` | `unavailable`).
- Never silently renormalizes unavailable components into a `complete` status.
- Never treats missing accessibility components as 0.0.
- Never sums `log1p_population_density_per_km2` or fabricates ward population totals.
- Preserves CMIP6 native ~4.5 km provenance and explicitly flags sub-H3-r8 small wards
  (`is_small_ward_sub_h3_r8`) with `underlying_resolution_warning`.
"""

from __future__ import annotations

from collections import defaultdict
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
import threading
import time
from types import SimpleNamespace
from typing import Any, Literal, Sequence

import pandas as pd
from pydantic import BaseModel, Field

from app.services.climate_data.bengaluru_climate_store import (
    ENSEMBLE_MODEL_ALIASES,
    get_bengaluru_climate_store,
)
from app.services.climate_data.loaders.worldclim_locator import period_for_year
from app.services.climate_data.ssp_resolution import (
    UnsupportedScenarioError,
    resolve_ssp_scenario,
)
from app.services.single_flight import SingleFlightCache
from app.services.urban_accessibility_store import (
    AccessibilityAssetIntegrityError,
    get_urban_accessibility_grid_scores,
)
from app.services.urban_climate import (
    WORLDCLIM_NATIVE_RESOLUTION,
    get_urban_climate,
    month_for_season,
)
from app.services.urban_grid import get_urban_grid
from app.services.urban_lst_serving import (
    DeploymentAssetIntegrityError,
    TARGET_DEFINITION_TEXT,
    get_urban_lst_service,
)
from app.services.urban_vulnerability import get_urban_vulnerability_grid_scores

BACKEND_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_GBA_WARDS_DIR = BACKEND_ROOT / "data" / "deployment" / "bengaluru_gba_wards"
MANIFEST_FILENAME = "manifest.json"
EXPECTED_WARD_COUNT = 369
EXPECTED_CORPORATION_COUNT = 5
EXPECTED_CORPORATIONS = ("Central", "East", "North", "South", "West")

SMALL_WARD_RESOLUTION_WARNING = (
    "This ward is smaller than a typical H3 resolution-8 cell (~0.737 km²). "
    "Aggregated metrics are spatially smoothed by the underlying H3 r8 analytical "
    "resolution and do not represent sub-H3-r8 measurements."
)

CMIP6_WARD_RESOLUTION_NOTE = (
    "WorldClim v2.1 CMIP6 native spatial resolution is 2.5 arc-minutes (~4.5 km). "
    "H3-to-ward area weighting summarizes overlapping regional climate pixels and does "
    "NOT create independent ward-scale climate resolution."
)

CompletenessStatus = Literal["complete", "partial", "unavailable"]


class GbaWardAssetIntegrityError(RuntimeError):
    """Raised when Stage 6B GBA ward deployment assets are missing, corrupt, or invalid."""


class WardNotFoundError(KeyError):
    """Raised when a requested canonical gba_ward_uid does not exist."""


# ---------------------------------------------------------------------------
# Pydantic Schemas
# ---------------------------------------------------------------------------


class WardMetadata(BaseModel):
    gba_ward_uid: str
    source_feature_id: str | None = None
    corporation: str
    corporation_id: str | None = None
    corporation_kn: str | None = None
    ward_no_in_corp: int
    ward_name: str
    ward_name_kn: str | None = None
    zone: str | None = None
    zone_name: str | None = None
    assembly_constituency: str | None = None
    assembly_constituency_no: str | None = None
    ro_division: str | None = None
    ward_area_km2: float
    intersecting_h3_cell_count: int
    is_small_ward_sub_h3_r8: bool
    centroid_latitude: float
    centroid_longitude: float
    underlying_resolution_warning: str | None = None


class AggregatedMetricValue(BaseModel):
    value: float | None = None
    unit: str
    aggregation_method: str = "area_weighted_mean"
    valid_area_coverage_fraction: float = Field(ge=0.0, le=1.0)
    contributing_cell_count: int = Field(ge=0)
    missing_cell_count: int = Field(ge=0)
    completeness_status: CompletenessStatus


class WardTrackBLstMetrics(BaseModel):
    predicted_delta_lst_c: AggregatedMetricValue
    model_version: str | None = None
    model_sha256: str | None = None
    target_definition: str = TARGET_DEFINITION_TEXT
    tree_cover_fraction: AggregatedMetricValue | None = None
    built_up_fraction: AggregatedMetricValue | None = None
    water_fraction: AggregatedMetricValue | None = None


class WardVulnerabilityMetrics(BaseModel):
    composite_vulnerability: AggregatedMetricValue
    heat_hazard: AggregatedMetricValue
    heat_sensitivity: AggregatedMetricValue
    green_cooling: AggregatedMetricValue
    population_exposure: AggregatedMetricValue
    network_included: bool = False
    note: str = (
        "Area-weighted 0–100 indices from full-grid Bengaluru H3 r8 vulnerability scores "
        "(network_included=False). Unavailable cells are excluded from the denominator "
        "and tracked via valid_area_coverage_fraction and missing_cell_count."
    )


class WardAccessibilityMetrics(BaseModel):
    network_accessibility_score: AggregatedMetricValue
    network_connectivity_score: AggregatedMetricValue
    nearest_park_walk_m: AggregatedMetricValue
    nearest_hospital_walk_m: AggregatedMetricValue
    complete_cell_count: int = Field(ge=0)
    partial_cell_count: int = Field(ge=0)
    unavailable_cell_count: int = Field(ge=0)
    accessibility_completeness_status: CompletenessStatus
    source_snapshot_utc: str | None = None
    note: str = (
        "Area-weighted pedestrian walking-network metrics from precomputed 2026 OSM snapshot. "
        "Missing or disconnected cells are never treated as 0.0."
    )


class WardPopulationContext(BaseModel):
    population_exposure_index: AggregatedMetricValue
    worldpop_density_per_km2_estimate: AggregatedMetricValue | None = None
    ward_population_total: None = None
    population_total_status: Literal["unavailable_not_invented"] = (
        "unavailable_not_invented"
    )
    note: str = (
        "Baseline 2020 WorldPop density (~100m) aggregated as an area-weighted density "
        "estimate (people/km²) where available; log-transformed ML density features are "
        "never summed and ward headcount totals are not invented."
    )


class WardCmip6VariableMetric(BaseModel):
    value: float | None = None
    ensemble_min: float | None = None
    ensemble_max: float | None = None
    unit: str
    valid_area_coverage_fraction: float = Field(ge=0.0, le=1.0)
    contributing_cell_count: int = Field(ge=0)
    missing_cell_count: int = Field(ge=0)
    completeness_status: CompletenessStatus


class WardCmip6Metrics(BaseModel):
    scenario: str
    resolved_ssp: str | None = None
    ssp_label: str | None = None
    model: str
    is_ensemble: bool = True
    year: int
    resolved_climate_period: str | None = None
    month: int | None = None
    native_resolution: str = "2.5 arc-minutes (~4.5 km)"
    tmax_c: WardCmip6VariableMetric
    tmin_c: WardCmip6VariableMetric
    precipitation_mm: WardCmip6VariableMetric
    provenance_note: str = CMIP6_WARD_RESOLUTION_NOTE


class WardMetricsBundle(BaseModel):
    track_b_lst: WardTrackBLstMetrics
    vulnerability: WardVulnerabilityMetrics
    accessibility: WardAccessibilityMetrics
    population: WardPopulationContext
    cmip6: WardCmip6Metrics


class UrbanWardsListResponse(BaseModel):
    city: str = "bengaluru"
    administrative_framework: str
    total_wards: int
    returned_wards: int
    corporations: list[str]
    filters_applied: dict[str, str | None]
    wards: list[WardMetadata]
    provenance: dict[str, Any]


class UrbanWardDetailResponse(BaseModel):
    city: str = "bengaluru"
    ward: WardMetadata
    metrics: WardMetricsBundle
    underlying_resolution_warning: str | None = None
    provenance: dict[str, Any]
    generation_time_ms: float


class UrbanWardMetricsResponse(BaseModel):
    city: str = "bengaluru"
    gba_ward_uid: str
    ward_name: str
    corporation: str
    ward_area_km2: float
    intersecting_h3_cell_count: int
    is_small_ward_sub_h3_r8: bool
    underlying_resolution_warning: str | None = None
    metrics: WardMetricsBundle
    provenance: dict[str, Any]
    generation_time_ms: float


class CorporationSummary(BaseModel):
    corporation: str
    corporation_id: str | None = None
    corporation_kn: str | None = None
    ward_count: int
    area_km2: float
    small_ward_count: int
    intersecting_h3_cell_count: int
    centroid_latitude: float
    centroid_longitude: float
    predicted_delta_lst_c: AggregatedMetricValue
    composite_vulnerability: AggregatedMetricValue
    heat_hazard: AggregatedMetricValue
    heat_sensitivity: AggregatedMetricValue
    green_cooling: AggregatedMetricValue
    population_exposure: AggregatedMetricValue
    network_accessibility: AggregatedMetricValue
    cmip6_tmax_c: WardCmip6VariableMetric


class UrbanWardCorporationsResponse(BaseModel):
    city: str = "bengaluru"
    administrative_framework: str
    corporation_count: int
    total_wards: int
    scenario: str
    resolved_ssp: str | None = None
    ssp_label: str | None = None
    model: str
    year: int
    resolved_climate_period: str | None = None
    month: int | None = None
    climate_native_resolution: str = "2.5 arc-minutes (~4.5 km)"
    corporations: list[CorporationSummary]
    provenance: dict[str, Any]
    generation_time_ms: float


class UrbanWardGridScoreItem(BaseModel):
    gba_ward_uid: str
    ward_name: str
    corporation: str
    ward_area_km2: float
    intersecting_h3_cell_count: int
    is_small_ward_sub_h3_r8: bool
    underlying_resolution_warning: str | None = None
    predicted_delta_lst_c: float | None = None
    lst_coverage_fraction: float
    lst_completeness: CompletenessStatus
    composite_vulnerability_score: float | None = None
    heat_hazard_score: float | None = None
    heat_sensitivity_score: float | None = None
    green_cooling_score: float | None = None
    population_exposure_score: float | None = None
    vulnerability_coverage_fraction: float
    vulnerability_completeness: CompletenessStatus
    network_accessibility_score: float | None = None
    network_connectivity_score: float | None = None
    nearest_park_walk_m: float | None = None
    nearest_hospital_walk_m: float | None = None
    accessibility_coverage_fraction: float
    accessibility_completeness: CompletenessStatus
    cmip6_tmax_c: float | None = None
    cmip6_tmin_c: float | None = None
    cmip6_precipitation_mm: float | None = None


class UrbanWardGridScoresResponse(BaseModel):
    city: str = "bengaluru"
    administrative_framework: str
    ward_count: int
    small_ward_count: int
    scenario: str
    resolved_ssp: str | None = None
    ssp_label: str | None = None
    model: str
    year: int
    resolved_climate_period: str | None = None
    month: int | None = None
    climate_native_resolution: str = "2.5 arc-minutes (~4.5 km)"
    geometry_asset_note: str = (
        "Compact choropleth scores omit polygon geometry; join by gba_ward_uid "
        "against bengaluru_gba_369_wards_v1.geojson."
    )
    wards: list[UrbanWardGridScoreItem]
    provenance: dict[str, Any]
    generation_time_ms: float


# ---------------------------------------------------------------------------
# Pure Aggregation Helpers (Unit-Testable with Synthetic Data)
# ---------------------------------------------------------------------------


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _is_finite(val: Any) -> bool:
    if val is None:
        return False
    try:
        return math.isfinite(float(val))
    except (TypeError, ValueError):
        return False


def aggregate_area_weighted_metric(
    crosswalk_rows: Sequence[dict[str, Any]],
    value_by_h3: dict[str, float | None],
    *,
    unit: str,
    digits: int = 3,
    aggregation_method: str = "area_weighted_mean",
    total_area_km2: float | None = None,
    complete_coverage_tolerance: float = 0.999,
) -> AggregatedMetricValue:
    """Compute exact area-weighted mean over valid intersecting H3 cells.

    `ward_value = sum(h3_value * overlap_area_km2) / sum(valid overlap_area_km2)`
    `valid_area_coverage_fraction = sum(valid overlap_area_km2) / total_area_km2`
    Missing/NaN H3 values are excluded from the denominator and reported explicitly
    via `valid_area_coverage_fraction`, `missing_cell_count`, and `completeness_status`.
    """
    sum_overlap = 0.0
    valid_overlap = 0.0
    weighted_sum = 0.0
    contributing = 0
    missing = 0

    for row in crosswalk_rows:
        overlap = float(row["overlap_area_km2"])
        if overlap <= 0.0:
            continue
        sum_overlap += overlap
        raw_val = value_by_h3.get(str(row["h3_cell_id"]))
        if _is_finite(raw_val):
            weighted_sum += float(raw_val) * overlap
            valid_overlap += overlap
            contributing += 1
        else:
            missing += 1

    denominator_area = (
        float(total_area_km2)
        if total_area_km2 is not None and total_area_km2 > 0.0
        else sum_overlap
    )

    if denominator_area <= 0.0 or contributing == 0 or valid_overlap <= 0.0:
        return AggregatedMetricValue(
            value=None,
            unit=unit,
            aggregation_method=aggregation_method,
            valid_area_coverage_fraction=0.0,
            contributing_cell_count=0,
            missing_cell_count=missing,
            completeness_status="unavailable",
        )

    coverage = max(0.0, min(1.0, valid_overlap / denominator_area))
    status: CompletenessStatus = (
        "complete"
        if missing == 0 and coverage >= complete_coverage_tolerance
        else "partial"
    )
    return AggregatedMetricValue(
        value=round(weighted_sum / valid_overlap, digits),
        unit=unit,
        aggregation_method=aggregation_method,
        valid_area_coverage_fraction=round(coverage, 4),
        contributing_cell_count=contributing,
        missing_cell_count=missing,
        completeness_status=status,
    )


def aggregate_accessibility_rows(
    crosswalk_rows: Sequence[dict[str, Any]],
    access_by_h3: dict[str, Any],
    *,
    source_snapshot_utc: str | None = None,
    total_area_km2: float | None = None,
) -> WardAccessibilityMetrics:
    """Aggregate walking-network accessibility preserving complete/partial/unavailable status."""
    score_map: dict[str, float | None] = {}
    conn_map: dict[str, float | None] = {}
    park_map: dict[str, float | None] = {}
    hosp_map: dict[str, float | None] = {}

    complete_cells = 0
    partial_cells = 0
    unavailable_cells = 0

    for row in crosswalk_rows:
        cid = str(row["h3_cell_id"])
        rec = access_by_h3.get(cid)
        if rec is None:
            unavailable_cells += 1
            score_map[cid] = None
            conn_map[cid] = None
            park_map[cid] = None
            hosp_map[cid] = None
            continue

        comp = getattr(rec, "score_completeness", None)
        status = getattr(rec, "status", "unavailable")
        if comp == "complete" and status == "ok":
            complete_cells += 1
        elif comp == "partial" and status == "ok":
            partial_cells += 1
        else:
            unavailable_cells += 1

        score_map[cid] = (
            getattr(rec, "network_accessibility_score", None)
            if status == "ok"
            else None
        )
        conn_map[cid] = getattr(rec, "network_connectivity_score", None)
        park_map[cid] = (
            getattr(rec, "nearest_park_walk_m", None)
            if getattr(rec, "park_available", False)
            else None
        )
        hosp_map[cid] = (
            getattr(rec, "nearest_hospital_walk_m", None)
            if getattr(rec, "hospital_available", False)
            else None
        )

    score_agg = aggregate_area_weighted_metric(
        crosswalk_rows,
        score_map,
        unit="0-100_index",
        digits=2,
        total_area_km2=total_area_km2,
    )
    conn_agg = aggregate_area_weighted_metric(
        crosswalk_rows,
        conn_map,
        unit="0-100_index",
        digits=2,
        total_area_km2=total_area_km2,
    )
    park_agg = aggregate_area_weighted_metric(
        crosswalk_rows,
        park_map,
        unit="meters_walk",
        digits=1,
        total_area_km2=total_area_km2,
    )
    hosp_agg = aggregate_area_weighted_metric(
        crosswalk_rows,
        hosp_map,
        unit="meters_walk",
        digits=1,
        total_area_km2=total_area_km2,
    )

    if (
        complete_cells > 0
        and partial_cells == 0
        and unavailable_cells == 0
        and score_agg.completeness_status == "complete"
    ):
        acc_status: CompletenessStatus = "complete"
    elif complete_cells > 0 or partial_cells > 0:
        acc_status = "partial"
    else:
        acc_status = "unavailable"

    # Keep score_agg.completeness_status honest when underlying cells are partial
    if acc_status == "partial" and score_agg.completeness_status == "complete":
        score_agg = score_agg.model_copy(update={"completeness_status": "partial"})

    return WardAccessibilityMetrics(
        network_accessibility_score=score_agg,
        network_connectivity_score=conn_agg,
        nearest_park_walk_m=park_agg,
        nearest_hospital_walk_m=hosp_agg,
        complete_cell_count=complete_cells,
        partial_cell_count=partial_cells,
        unavailable_cell_count=unavailable_cells,
        accessibility_completeness_status=acc_status,
        source_snapshot_utc=source_snapshot_utc,
    )


def aggregate_cmip6_variable(
    crosswalk_rows: Sequence[dict[str, Any]],
    climate_by_h3: dict[str, Any],
    attr_name: str,
    *,
    unit: str,
    digits: int = 2,
    total_area_km2: float | None = None,
) -> WardCmip6VariableMetric:
    val_map: dict[str, float | None] = {}
    min_map: dict[str, float | None] = {}
    max_map: dict[str, float | None] = {}

    for row in crosswalk_rows:
        cid = str(row["h3_cell_id"])
        cf = climate_by_h3.get(cid)
        fv = getattr(cf, attr_name, None) if cf is not None else None
        if fv is None or getattr(fv, "unavailable", True):
            val_map[cid] = None
            min_map[cid] = None
            max_map[cid] = None
        else:
            val_map[cid] = getattr(fv, "value", None)
            min_map[cid] = getattr(fv, "ensemble_min", None)
            max_map[cid] = getattr(fv, "ensemble_max", None)

    val_agg = aggregate_area_weighted_metric(
        crosswalk_rows,
        val_map,
        unit=unit,
        digits=digits,
        total_area_km2=total_area_km2,
    )
    min_agg = aggregate_area_weighted_metric(
        crosswalk_rows,
        min_map,
        unit=unit,
        digits=digits,
        total_area_km2=total_area_km2,
    )
    max_agg = aggregate_area_weighted_metric(
        crosswalk_rows,
        max_map,
        unit=unit,
        digits=digits,
        total_area_km2=total_area_km2,
    )

    return WardCmip6VariableMetric(
        value=val_agg.value,
        ensemble_min=min_agg.value,
        ensemble_max=max_agg.value,
        unit=unit,
        valid_area_coverage_fraction=val_agg.valid_area_coverage_fraction,
        contributing_cell_count=val_agg.contributing_cell_count,
        missing_cell_count=val_agg.missing_cell_count,
        completeness_status=val_agg.completeness_status,
    )


# ---------------------------------------------------------------------------
# Validated Singleton Store for Stage 6B Assets
# ---------------------------------------------------------------------------


class BengaluruGbaWardStore:
    """Thread-safe, checksum-verified runtime store for Stage 6B GBA 369-ward assets."""

    def __init__(
        self,
        deployment_dir: Path = DEFAULT_GBA_WARDS_DIR,
        canonical_h3_ids: frozenset[str] | None = None,
    ) -> None:
        self.deployment_dir = Path(deployment_dir)
        manifest_path = self.deployment_dir / MANIFEST_FILENAME
        if not manifest_path.is_file():
            raise GbaWardAssetIntegrityError(
                f"GBA wards manifest not found at {manifest_path}"
            )

        try:
            self.manifest: dict[str, Any] = json.loads(
                manifest_path.read_text(encoding="utf-8")
            )
        except Exception as exc:
            raise GbaWardAssetIntegrityError(
                f"Failed to parse GBA wards manifest {manifest_path}: {exc}"
            ) from exc

        assets_meta = self.manifest.get("assets") or {}
        wards_meta = assets_meta.get("wards_geojson") or {}
        corps_meta = assets_meta.get("corporations_geojson") or {}
        xwalk_meta = assets_meta.get("h3_r8_crosswalk_parquet") or {}

        for label, meta in (
            ("wards_geojson", wards_meta),
            ("corporations_geojson", corps_meta),
            ("h3_r8_crosswalk_parquet", xwalk_meta),
        ):
            fname = meta.get("filename")
            expected_sha = meta.get("sha256")
            if not fname or not expected_sha:
                raise GbaWardAssetIntegrityError(
                    f"Manifest missing filename or sha256 for {label}"
                )
            fpath = self.deployment_dir / fname
            if not fpath.is_file():
                raise GbaWardAssetIntegrityError(
                    f"Stage 6B asset {label} missing at {fpath}"
                )
            actual_sha = _sha256_file(fpath)
            if actual_sha.lower() != str(expected_sha).lower():
                raise GbaWardAssetIntegrityError(
                    f"SHA-256 mismatch for {fname}: expected {expected_sha}, got {actual_sha}"
                )

        # Load ward metadata (369 unique canonical wards)
        wards_geo = json.loads(
            (self.deployment_dir / wards_meta["filename"]).read_text(encoding="utf-8")
        )
        ward_features = wards_geo.get("features") or []
        if len(ward_features) != EXPECTED_WARD_COUNT:
            raise GbaWardAssetIntegrityError(
                f"Expected {EXPECTED_WARD_COUNT} wards, found {len(ward_features)}"
            )

        self.wards_by_uid: dict[str, WardMetadata] = {}
        self.wards_ordered: list[WardMetadata] = []
        corps_seen: set[str] = set()

        for feat in ward_features:
            p = feat.get("properties") or {}
            uid = str(p.get("gba_ward_uid", "")).strip()
            corp = str(p.get("corporation", "")).strip()
            if not uid or uid in self.wards_by_uid:
                raise GbaWardAssetIntegrityError(
                    f"Invalid or duplicate gba_ward_uid in wards GeoJSON: {uid!r}"
                )
            corps_seen.add(corp)
            is_small = bool(p.get("is_small_ward_sub_h3_r8", False))
            meta_obj = WardMetadata(
                gba_ward_uid=uid,
                source_feature_id=p.get("source_feature_id"),
                corporation=corp,
                corporation_id=p.get("corporation_id"),
                corporation_kn=p.get("corporation_kn"),
                ward_no_in_corp=int(p["ward_no_in_corp"]),
                ward_name=str(p["ward_name"]),
                ward_name_kn=p.get("ward_name_kn"),
                zone=p.get("zone"),
                zone_name=p.get("zone_name"),
                assembly_constituency=p.get("assembly_constituency"),
                assembly_constituency_no=p.get("assembly_constituency_no"),
                ro_division=p.get("ro_division"),
                ward_area_km2=float(p["ward_area_km2"]),
                intersecting_h3_cell_count=int(p["intersecting_h3_cell_count"]),
                is_small_ward_sub_h3_r8=is_small,
                centroid_latitude=float(p["centroid_latitude"]),
                centroid_longitude=float(p["centroid_longitude"]),
                underlying_resolution_warning=(
                    SMALL_WARD_RESOLUTION_WARNING if is_small else None
                ),
            )
            self.wards_by_uid[uid] = meta_obj
            self.wards_ordered.append(meta_obj)

        if len(corps_seen) != EXPECTED_CORPORATION_COUNT or corps_seen != set(
            EXPECTED_CORPORATIONS
        ):
            raise GbaWardAssetIntegrityError(
                f"Expected corporations {EXPECTED_CORPORATIONS}, got {sorted(corps_seen)}"
            )

        # Load corporation metadata (5 corporations)
        corps_geo = json.loads(
            (self.deployment_dir / corps_meta["filename"]).read_text(encoding="utf-8")
        )
        corp_features = corps_geo.get("features") or []
        if len(corp_features) != EXPECTED_CORPORATION_COUNT:
            raise GbaWardAssetIntegrityError(
                f"Expected {EXPECTED_CORPORATION_COUNT} corporations, found {len(corp_features)}"
            )
        self.wards_geojson_data: dict[str, Any] = wards_geo
        self.corporations_geojson_data: dict[str, Any] = corps_geo
        self.corporations_meta: dict[str, dict[str, Any]] = {
            str(f["properties"]["corporation"]): dict(f["properties"])
            for f in corp_features
        }

        # Load & validate crosswalk Parquet
        xwalk_df = pd.read_parquet(self.deployment_dir / xwalk_meta["filename"])
        required_cols = {
            "gba_ward_uid",
            "corporation",
            "h3_cell_id",
            "overlap_area_km2",
            "ward_area_weight",
            "cell_area_fraction",
            "is_boundary_cell",
        }
        missing_cols = required_cols - set(xwalk_df.columns)
        if missing_cols:
            raise GbaWardAssetIntegrityError(
                f"Crosswalk Parquet missing required columns: {sorted(missing_cols)}"
            )

        if xwalk_df.duplicated(subset=["gba_ward_uid", "h3_cell_id"]).any():
            raise GbaWardAssetIntegrityError(
                "Duplicate (gba_ward_uid, h3_cell_id) pairs in crosswalk Parquet"
            )
        if (xwalk_df["overlap_area_km2"] <= 0.0).any() or (
            xwalk_df["ward_area_weight"] <= 0.0
        ).any():
            raise GbaWardAssetIntegrityError(
                "Crosswalk contains non-positive overlap_area_km2 or ward_area_weight"
            )

        # Verify no outside-GBA / unknown H3 cells in crosswalk
        if canonical_h3_ids is None:
            grid = get_urban_grid("bengaluru", 8)
            canonical_h3_ids = frozenset(c.h3_cell_id for c in grid.cells)
        xwalk_h3_ids = set(xwalk_df["h3_cell_id"].astype(str).unique())
        unknown_cells = xwalk_h3_ids - canonical_h3_ids
        if unknown_cells:
            raise GbaWardAssetIntegrityError(
                f"Crosswalk contains {len(unknown_cells)} H3 cells outside canonical Bengaluru grid"
            )

        # Verify all 369 wards exist in crosswalk
        xwalk_uids = set(xwalk_df["gba_ward_uid"].astype(str).unique())
        if xwalk_uids != set(self.wards_by_uid.keys()):
            raise GbaWardAssetIntegrityError(
                "Crosswalk ward UIDs do not match the 369 canonical GBA wards"
            )

        self.crosswalk_df = xwalk_df
        self.gba_h3_ids: frozenset[str] = frozenset(xwalk_h3_ids)

        # Group crosswalk rows by ward and by corporation (pre-indexed dicts for fast aggregation)
        self.rows_by_ward: dict[str, list[dict[str, Any]]] = defaultdict(list)
        corp_cell_overlap: dict[str, dict[str, float]] = defaultdict(
            lambda: defaultdict(float)
        )
        for rec in xwalk_df.to_dict(orient="records"):
            uid = str(rec["gba_ward_uid"])
            corp = str(rec["corporation"])
            cid = str(rec["h3_cell_id"])
            ov = float(rec["overlap_area_km2"])
            self.rows_by_ward[uid].append(rec)
            corp_cell_overlap[corp][cid] += ov

        self.rows_by_corporation: dict[str, list[dict[str, Any]]] = {
            corp: [
                {"h3_cell_id": cid, "overlap_area_km2": ov}
                for cid, ov in sorted(cell_map.items())
            ]
            for corp, cell_map in corp_cell_overlap.items()
        }

        self.provenance_summary: dict[str, Any] = {
            "schema_version": self.manifest.get("schema_version"),
            "administrative_framework": self.manifest.get("administrative_framework"),
            "gazette_notifications": (
                self.manifest.get("source_provenance") or {}
            ).get("gazette_notifications", []),
            "licensing_and_attribution": (
                self.manifest.get("source_provenance") or {}
            ).get("licensing_and_attribution", {}),
            "crosswalk_sha256": xwalk_meta.get("sha256"),
            "wards_geojson_sha256": wards_meta.get("sha256"),
            "projection_crs_for_areas": self.manifest.get("projection_crs_for_areas"),
            "h3_resolution": 8,
            "small_ward_smoothing_caveat": (
                self.manifest.get("small_ward_diagnostics") or {}
            ).get("smoothing_caveat"),
        }


_STORE_LOCK = threading.Lock()
_STORE_SINGLETON: BengaluruGbaWardStore | None = None


def get_bengaluru_gba_ward_store() -> BengaluruGbaWardStore:
    global _STORE_SINGLETON
    if _STORE_SINGLETON is not None:
        return _STORE_SINGLETON
    with _STORE_LOCK:
        if _STORE_SINGLETON is None:
            _STORE_SINGLETON = BengaluruGbaWardStore()
    return _STORE_SINGLETON


_STATIC_H3_CACHE: SingleFlightCache[str, dict[str, Any]] = SingleFlightCache(maxsize=1)
_SCENARIO_H3_CACHE: SingleFlightCache[tuple[int, str, str, int | None], dict[str, Any]] = (
    SingleFlightCache(maxsize=32)
)
_WARD_GRID_SCORES_CACHE: SingleFlightCache[
    tuple[int, str, str, int | None, str | None], UrbanWardGridScoresResponse
] = SingleFlightCache(maxsize=64)


def reset_bengaluru_gba_ward_store_cache() -> None:
    """Clear singleton and scenario caches (primarily for isolated tests)."""
    global _STORE_SINGLETON
    with _STORE_LOCK:
        _STORE_SINGLETON = None
    _STATIC_H3_CACHE.clear()
    _SCENARIO_H3_CACHE.clear()
    _WARD_GRID_SCORES_CACHE.clear()


# ---------------------------------------------------------------------------
# Cached H3 Data Lookups (Reuses Existing Services Without Duplicating Logic)
# ---------------------------------------------------------------------------


def _cached_static_h3_maps() -> dict[str, Any]:
    """Load static H3 r8 maps (Track B LST, land cover, WorldPop density, accessibility) once."""
    return _STATIC_H3_CACHE.get_or_compute("static_h3_r8", _compute_static_h3_maps)


def _compute_static_h3_maps() -> dict[str, Any]:
    lst_service = get_urban_lst_service()
    lst_resp = lst_service.get_predictions(
        location="bengaluru",
        requested_track="track_b_static_v1",
        limit=5000,
        include_descriptive_morphology=False,
    )
    lst_delta_by_h3: dict[str, float | None] = {}
    for pred in lst_resp.predictions:
        lst_delta_by_h3[pred.h3_index] = (
            pred.predicted_delta_lst_c if pred.status == "ok" else None
        )

    # Read static land-cover fractions & WorldPop density (reversing log1p ONLY to density,
    # NEVER summing log1p and NEVER fabricating ward population totals).
    static_df = lst_service._static_cells_df  # noqa: SLF001
    tree_by_h3: dict[str, float | None] = {}
    built_by_h3: dict[str, float | None] = {}
    water_by_h3: dict[str, float | None] = {}
    pop_density_by_h3: dict[str, float | None] = {}
    for rec in static_df[
        [
            "h3_cell_id",
            "tree_cover_fraction",
            "built_up_fraction",
            "water_fraction",
            "log1p_population_density_per_km2",
        ]
    ].to_dict(orient="records"):
        cid = str(rec["h3_cell_id"])
        tree_by_h3[cid] = (
            float(rec["tree_cover_fraction"])
            if _is_finite(rec["tree_cover_fraction"])
            else None
        )
        built_by_h3[cid] = (
            float(rec["built_up_fraction"])
            if _is_finite(rec["built_up_fraction"])
            else None
        )
        water_by_h3[cid] = (
            float(rec["water_fraction"])
            if _is_finite(rec["water_fraction"])
            else None
        )
        log_pop = rec["log1p_population_density_per_km2"]
        pop_density_by_h3[cid] = (
            max(0.0, math.expm1(float(log_pop))) if _is_finite(log_pop) else None
        )

    access_resp = get_urban_accessibility_grid_scores(
        location="bengaluru", h3_resolution=8, limit=5000
    )
    access_by_h3 = {c.h3_cell_id: c for c in access_resp.cells}

    return {
        "lst_model_version": lst_resp.model_version,
        "lst_model_sha256": lst_resp.model_sha256,
        "lst_delta_by_h3": lst_delta_by_h3,
        "tree_by_h3": tree_by_h3,
        "built_by_h3": built_by_h3,
        "water_by_h3": water_by_h3,
        "pop_density_by_h3": pop_density_by_h3,
        "access_by_h3": access_by_h3,
        "access_snapshot_utc": access_resp.generated_at_utc,
    }


def _cached_scenario_h3_maps(
    year: int,
    scenario: str,
    model_key: str,
    month: int | None,
) -> dict[str, Any]:
    """Load scenario-dependent H3 r8 maps (CMIP6 + full-grid vulnerability scores)."""
    return _SCENARIO_H3_CACHE.get_or_compute(
        (year, scenario, model_key, month),
        lambda: _compute_scenario_h3_maps(year, scenario, model_key, month),
    )


def _compute_scenario_h3_maps(
    year: int,
    scenario: str,
    model_key: str,
    month: int | None,
) -> dict[str, Any]:
    model_param = model_key or None
    ssp = resolve_ssp_scenario(requested_scenario=scenario)
    period = period_for_year(year)
    resolved_month = month if month is not None else month_for_season("spring")

    store = get_bengaluru_gba_ward_store()
    climate_store = get_bengaluru_climate_store()
    grid = get_urban_grid("bengaluru", 8)
    gba_ids = store.gba_h3_ids
    gba_points = [
        (c.h3_cell_id, c.centroid_latitude, c.centroid_longitude)
        for c in grid.cells
        if c.h3_cell_id in gba_ids
    ]

    normalized_model = (model_param or "").strip()
    is_ensemble = normalized_model.lower() in ENSEMBLE_MODEL_ALIASES
    raw_by_var = climate_store.query_cells(
        cells=gba_points,
        scenario=ssp.scenario,
        period=period,
        month=resolved_month,
        model=None if is_ensemble else normalized_model,
    )
    tmax_samples = raw_by_var.get("tmax", {})
    tmin_samples = raw_by_var.get("tmin", {})
    prec_samples = raw_by_var.get("prec", {})

    def _mk_fv(sample: Any) -> Any:
        if sample is None or sample.value is None:
            return SimpleNamespace(
                value=None,
                ensemble_min=None,
                ensemble_max=None,
                unavailable=True,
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

    climate_by_h3: dict[str, Any] = {}
    for cid, _lat, _lon in gba_points:
        climate_by_h3[cid] = SimpleNamespace(
            h3_cell_id=cid,
            future_tmax_c=_mk_fv(tmax_samples.get(cid)),
            future_tmin_c=_mk_fv(tmin_samples.get(cid)),
            future_precipitation_mm=_mk_fv(prec_samples.get(cid)),
        )

    effective_model = (
        "ensemble_median"
        if is_ensemble
        else (normalized_model or "ensemble_median")
    )
    climate_meta = SimpleNamespace(
        scenario=ssp.scenario,
        resolved_ssp=ssp.scenario,
        ssp_label=ssp.label,
        model=effective_model,
        resolved_climate_period=period,
        month=resolved_month,
        climate_native_resolution=WORLDCLIM_NATIVE_RESOLUTION,
    )

    vuln_resp = get_urban_vulnerability_grid_scores(
        location="bengaluru",
        year=year,
        scenario=scenario,
        model=model_param,
        month=month,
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

    return {
        "climate_resp": climate_meta,
        "climate_by_h3": climate_by_h3,
        "comp_by_h3": comp_by_h3,
        "haz_by_h3": haz_by_h3,
        "sens_by_h3": sens_by_h3,
        "green_by_h3": green_by_h3,
        "pop_exp_by_h3": pop_exp_by_h3,
    }


def _build_metrics_bundle(
    rows: Sequence[dict[str, Any]],
    static_maps: dict[str, Any],
    scenario_maps: dict[str, Any],
    *,
    year: int,
    scenario: str,
    model: str | None,
    month: int | None,
    total_area_km2: float | None = None,
) -> WardMetricsBundle:
    climate_resp = scenario_maps["climate_resp"]
    climate_by_h3 = scenario_maps["climate_by_h3"]

    track_b = WardTrackBLstMetrics(
        predicted_delta_lst_c=aggregate_area_weighted_metric(
            rows,
            static_maps["lst_delta_by_h3"],
            unit="degC_delta_lst",
            digits=3,
            total_area_km2=total_area_km2,
        ),
        model_version=static_maps["lst_model_version"],
        model_sha256=static_maps["lst_model_sha256"],
        tree_cover_fraction=aggregate_area_weighted_metric(
            rows,
            static_maps["tree_by_h3"],
            unit="fraction_0_1",
            digits=4,
            total_area_km2=total_area_km2,
        ),
        built_up_fraction=aggregate_area_weighted_metric(
            rows,
            static_maps["built_by_h3"],
            unit="fraction_0_1",
            digits=4,
            total_area_km2=total_area_km2,
        ),
        water_fraction=aggregate_area_weighted_metric(
            rows,
            static_maps["water_by_h3"],
            unit="fraction_0_1",
            digits=4,
            total_area_km2=total_area_km2,
        ),
    )

    pop_exp_agg = aggregate_area_weighted_metric(
        rows,
        scenario_maps["pop_exp_by_h3"],
        unit="0-100_index",
        digits=2,
        total_area_km2=total_area_km2,
    )
    vuln = WardVulnerabilityMetrics(
        composite_vulnerability=aggregate_area_weighted_metric(
            rows,
            scenario_maps["comp_by_h3"],
            unit="0-100_index",
            digits=2,
            total_area_km2=total_area_km2,
        ),
        heat_hazard=aggregate_area_weighted_metric(
            rows,
            scenario_maps["haz_by_h3"],
            unit="0-100_index",
            digits=2,
            total_area_km2=total_area_km2,
        ),
        heat_sensitivity=aggregate_area_weighted_metric(
            rows,
            scenario_maps["sens_by_h3"],
            unit="0-100_index",
            digits=2,
            total_area_km2=total_area_km2,
        ),
        green_cooling=aggregate_area_weighted_metric(
            rows,
            scenario_maps["green_by_h3"],
            unit="0-100_index",
            digits=2,
            total_area_km2=total_area_km2,
        ),
        population_exposure=pop_exp_agg,
        network_included=False,
    )

    access = aggregate_accessibility_rows(
        rows,
        static_maps["access_by_h3"],
        source_snapshot_utc=static_maps["access_snapshot_utc"],
        total_area_km2=total_area_km2,
    )

    pop_context = WardPopulationContext(
        population_exposure_index=pop_exp_agg,
        worldpop_density_per_km2_estimate=aggregate_area_weighted_metric(
            rows,
            static_maps["pop_density_by_h3"],
            unit="people_per_km2",
            digits=1,
            total_area_km2=total_area_km2,
        ),
    )

    resolved_model = climate_resp.model or (model or "ensemble_median")
    cmip6 = WardCmip6Metrics(
        scenario=climate_resp.scenario or scenario,
        resolved_ssp=climate_resp.resolved_ssp or scenario,
        ssp_label=climate_resp.ssp_label,
        model=resolved_model,
        is_ensemble=(resolved_model == "ensemble_median"),
        year=year,
        resolved_climate_period=climate_resp.resolved_climate_period,
        month=climate_resp.month if climate_resp.month is not None else month,
        native_resolution=climate_resp.climate_native_resolution
        or "2.5 arc-minutes (~4.5 km)",
        tmax_c=aggregate_cmip6_variable(
            rows,
            climate_by_h3,
            "future_tmax_c",
            unit="degC",
            digits=2,
            total_area_km2=total_area_km2,
        ),
        tmin_c=aggregate_cmip6_variable(
            rows,
            climate_by_h3,
            "future_tmin_c",
            unit="degC",
            digits=2,
            total_area_km2=total_area_km2,
        ),
        precipitation_mm=aggregate_cmip6_variable(
            rows,
            climate_by_h3,
            "future_precipitation_mm",
            unit="mm_per_month",
            digits=1,
            total_area_km2=total_area_km2,
        ),
    )

    return WardMetricsBundle(
        track_b_lst=track_b,
        vulnerability=vuln,
        accessibility=access,
        population=pop_context,
        cmip6=cmip6,
    )


# ---------------------------------------------------------------------------
# Public Service API Functions
# ---------------------------------------------------------------------------


def list_urban_wards(
    *,
    corporation: str | None = None,
    search: str | None = None,
) -> UrbanWardsListResponse:
    store = get_bengaluru_gba_ward_store()
    corp_filter = corporation.strip().lower() if corporation else None
    search_filter = search.strip().lower() if search else None

    filtered: list[WardMetadata] = []
    for w in store.wards_ordered:
        if corp_filter and w.corporation.lower() != corp_filter:
            continue
        if search_filter and (
            search_filter not in w.ward_name.lower()
            and search_filter not in w.gba_ward_uid.lower()
            and (not w.assembly_constituency or search_filter not in w.assembly_constituency.lower())
        ):
            continue
        filtered.append(w)

    return UrbanWardsListResponse(
        administrative_framework=str(
            store.manifest.get("administrative_framework", "GBA 369 Wards")
        ),
        total_wards=len(store.wards_ordered),
        returned_wards=len(filtered),
        corporations=list(EXPECTED_CORPORATIONS),
        filters_applied={"corporation": corporation, "search": search},
        wards=filtered,
        provenance=store.provenance_summary,
    )


def get_urban_ward_detail(
    ward_uid: str,
    *,
    year: int = 2050,
    scenario: str = "ssp245",
    model: str | None = None,
    month: int | None = 4,
) -> UrbanWardDetailResponse:
    started = time.perf_counter()
    store = get_bengaluru_gba_ward_store()
    uid = ward_uid.strip().lower()
    ward = store.wards_by_uid.get(uid)
    if ward is None:
        raise WardNotFoundError(f"Unknown Bengaluru GBA ward UID: {ward_uid!r}")

    static_maps = _cached_static_h3_maps()
    scenario_maps = _cached_scenario_h3_maps(
        int(year), (scenario or "ssp245").strip(), (model or "").strip(), month
    )
    bundle = _build_metrics_bundle(
        store.rows_by_ward[uid],
        static_maps,
        scenario_maps,
        year=int(year),
        scenario=scenario,
        model=model,
        month=month,
        total_area_km2=ward.ward_area_km2,
    )
    return UrbanWardDetailResponse(
        ward=ward,
        metrics=bundle,
        underlying_resolution_warning=ward.underlying_resolution_warning,
        provenance=store.provenance_summary,
        generation_time_ms=round((time.perf_counter() - started) * 1000, 2),
    )


def get_urban_ward_metrics(
    ward_uid: str,
    *,
    year: int = 2050,
    scenario: str = "ssp245",
    model: str | None = None,
    month: int | None = 4,
) -> UrbanWardMetricsResponse:
    detail = get_urban_ward_detail(
        ward_uid, year=year, scenario=scenario, model=model, month=month
    )
    w = detail.ward
    return UrbanWardMetricsResponse(
        gba_ward_uid=w.gba_ward_uid,
        ward_name=w.ward_name,
        corporation=w.corporation,
        ward_area_km2=w.ward_area_km2,
        intersecting_h3_cell_count=w.intersecting_h3_cell_count,
        is_small_ward_sub_h3_r8=w.is_small_ward_sub_h3_r8,
        underlying_resolution_warning=w.underlying_resolution_warning,
        metrics=detail.metrics,
        provenance=detail.provenance,
        generation_time_ms=detail.generation_time_ms,
    )


def list_urban_ward_corporations(
    *,
    year: int = 2050,
    scenario: str = "ssp245",
    model: str | None = None,
    month: int | None = 4,
) -> UrbanWardCorporationsResponse:
    started = time.perf_counter()
    store = get_bengaluru_gba_ward_store()
    static_maps = _cached_static_h3_maps()
    scenario_maps = _cached_scenario_h3_maps(
        int(year), (scenario or "ssp245").strip(), (model or "").strip(), month
    )
    climate_resp = scenario_maps["climate_resp"]

    summaries: list[CorporationSummary] = []
    for corp_name in EXPECTED_CORPORATIONS:
        cmeta = store.corporations_meta[corp_name]
        corp_area = float(cmeta["area_km2"])
        rows = store.rows_by_corporation[corp_name]
        acc = aggregate_accessibility_rows(
            rows,
            static_maps["access_by_h3"],
            source_snapshot_utc=static_maps["access_snapshot_utc"],
            total_area_km2=corp_area,
        )
        summaries.append(
            CorporationSummary(
                corporation=corp_name,
                corporation_id=cmeta.get("corporation_id"),
                corporation_kn=cmeta.get("corporation_kn"),
                ward_count=int(cmeta["ward_count"]),
                area_km2=corp_area,
                small_ward_count=int(cmeta["small_ward_count"]),
                intersecting_h3_cell_count=int(cmeta["intersecting_h3_cell_count"]),
                centroid_latitude=float(cmeta["centroid_latitude"]),
                centroid_longitude=float(cmeta["centroid_longitude"]),
                predicted_delta_lst_c=aggregate_area_weighted_metric(
                    rows,
                    static_maps["lst_delta_by_h3"],
                    unit="degC_delta_lst",
                    digits=3,
                    total_area_km2=corp_area,
                ),
                composite_vulnerability=aggregate_area_weighted_metric(
                    rows,
                    scenario_maps["comp_by_h3"],
                    unit="0-100_index",
                    digits=2,
                    total_area_km2=corp_area,
                ),
                heat_hazard=aggregate_area_weighted_metric(
                    rows,
                    scenario_maps["haz_by_h3"],
                    unit="0-100_index",
                    digits=2,
                    total_area_km2=corp_area,
                ),
                heat_sensitivity=aggregate_area_weighted_metric(
                    rows,
                    scenario_maps["sens_by_h3"],
                    unit="0-100_index",
                    digits=2,
                    total_area_km2=corp_area,
                ),
                green_cooling=aggregate_area_weighted_metric(
                    rows,
                    scenario_maps["green_by_h3"],
                    unit="0-100_index",
                    digits=2,
                    total_area_km2=corp_area,
                ),
                population_exposure=aggregate_area_weighted_metric(
                    rows,
                    scenario_maps["pop_exp_by_h3"],
                    unit="0-100_index",
                    digits=2,
                    total_area_km2=corp_area,
                ),
                network_accessibility=acc.network_accessibility_score,
                cmip6_tmax_c=aggregate_cmip6_variable(
                    rows,
                    scenario_maps["climate_by_h3"],
                    "future_tmax_c",
                    unit="degC",
                    digits=2,
                    total_area_km2=corp_area,
                ),
            )
        )

    return UrbanWardCorporationsResponse(
        administrative_framework=str(
            store.manifest.get("administrative_framework", "GBA 369 Wards")
        ),
        corporation_count=len(summaries),
        total_wards=len(store.wards_ordered),
        scenario=climate_resp.scenario or scenario,
        resolved_ssp=climate_resp.resolved_ssp or scenario,
        ssp_label=climate_resp.ssp_label,
        model=climate_resp.model or (model or "ensemble_median"),
        year=int(year),
        resolved_climate_period=climate_resp.resolved_climate_period,
        month=climate_resp.month if climate_resp.month is not None else month,
        climate_native_resolution=climate_resp.climate_native_resolution
        or "2.5 arc-minutes (~4.5 km)",
        corporations=summaries,
        provenance=store.provenance_summary,
        generation_time_ms=round((time.perf_counter() - started) * 1000, 2),
    )


def get_urban_ward_grid_scores(
    *,
    year: int = 2050,
    scenario: str = "ssp245",
    model: str | None = None,
    month: int | None = 4,
    corporation: str | None = None,
) -> UrbanWardGridScoresResponse:
    started = time.perf_counter()
    norm_year = int(year)
    norm_scen = (scenario or "ssp245").strip()
    norm_model = (model or "").strip()
    corp_filter = corporation.strip().lower() if corporation else None

    cache_key = (norm_year, norm_scen, norm_model, month, corp_filter)
    cached = _WARD_GRID_SCORES_CACHE.get_or_compute(
        cache_key,
        lambda: _compute_urban_ward_grid_scores(
            year=norm_year,
            scenario=norm_scen,
            model_key=norm_model,
            model=model,
            month=month,
            corp_filter=corp_filter,
        ),
    )
    return cached.model_copy(
        update={"generation_time_ms": round((time.perf_counter() - started) * 1000, 2)}
    )


def _compute_urban_ward_grid_scores(
    *,
    year: int,
    scenario: str,
    model_key: str,
    model: str | None,
    month: int | None,
    corp_filter: str | None,
) -> UrbanWardGridScoresResponse:
    started = time.perf_counter()
    store = get_bengaluru_gba_ward_store()
    static_maps = _cached_static_h3_maps()
    scenario_maps = _cached_scenario_h3_maps(year, scenario, model_key, month)
    climate_resp = scenario_maps["climate_resp"]

    items: list[UrbanWardGridScoreItem] = []
    small_count = 0

    for w in store.wards_ordered:
        if corp_filter and w.corporation.lower() != corp_filter:
            continue
        if w.is_small_ward_sub_h3_r8:
            small_count += 1

        rows = store.rows_by_ward[w.gba_ward_uid]
        w_area = w.ward_area_km2
        lst_agg = aggregate_area_weighted_metric(
            rows,
            static_maps["lst_delta_by_h3"],
            unit="degC_delta_lst",
            digits=3,
            total_area_km2=w_area,
        )
        comp_agg = aggregate_area_weighted_metric(
            rows,
            scenario_maps["comp_by_h3"],
            unit="0-100_index",
            digits=2,
            total_area_km2=w_area,
        )
        haz_agg = aggregate_area_weighted_metric(
            rows,
            scenario_maps["haz_by_h3"],
            unit="0-100_index",
            digits=2,
            total_area_km2=w_area,
        )
        sens_agg = aggregate_area_weighted_metric(
            rows,
            scenario_maps["sens_by_h3"],
            unit="0-100_index",
            digits=2,
            total_area_km2=w_area,
        )
        green_agg = aggregate_area_weighted_metric(
            rows,
            scenario_maps["green_by_h3"],
            unit="0-100_index",
            digits=2,
            total_area_km2=w_area,
        )
        pop_agg = aggregate_area_weighted_metric(
            rows,
            scenario_maps["pop_exp_by_h3"],
            unit="0-100_index",
            digits=2,
            total_area_km2=w_area,
        )
        acc = aggregate_accessibility_rows(
            rows,
            static_maps["access_by_h3"],
            source_snapshot_utc=static_maps["access_snapshot_utc"],
            total_area_km2=w_area,
        )
        tmax = aggregate_cmip6_variable(
            rows,
            scenario_maps["climate_by_h3"],
            "future_tmax_c",
            unit="degC",
            digits=2,
            total_area_km2=w_area,
        )
        tmin = aggregate_cmip6_variable(
            rows,
            scenario_maps["climate_by_h3"],
            "future_tmin_c",
            unit="degC",
            digits=2,
            total_area_km2=w_area,
        )
        prec = aggregate_cmip6_variable(
            rows,
            scenario_maps["climate_by_h3"],
            "future_precipitation_mm",
            unit="mm_per_month",
            digits=1,
            total_area_km2=w_area,
        )

        items.append(
            UrbanWardGridScoreItem(
                gba_ward_uid=w.gba_ward_uid,
                ward_name=w.ward_name,
                corporation=w.corporation,
                ward_area_km2=w.ward_area_km2,
                intersecting_h3_cell_count=w.intersecting_h3_cell_count,
                is_small_ward_sub_h3_r8=w.is_small_ward_sub_h3_r8,
                underlying_resolution_warning=w.underlying_resolution_warning,
                predicted_delta_lst_c=lst_agg.value,
                lst_coverage_fraction=lst_agg.valid_area_coverage_fraction,
                lst_completeness=lst_agg.completeness_status,
                composite_vulnerability_score=comp_agg.value,
                heat_hazard_score=haz_agg.value,
                heat_sensitivity_score=sens_agg.value,
                green_cooling_score=green_agg.value,
                population_exposure_score=pop_agg.value,
                vulnerability_coverage_fraction=comp_agg.valid_area_coverage_fraction,
                vulnerability_completeness=comp_agg.completeness_status,
                network_accessibility_score=acc.network_accessibility_score.value,
                network_connectivity_score=acc.network_connectivity_score.value,
                nearest_park_walk_m=acc.nearest_park_walk_m.value,
                nearest_hospital_walk_m=acc.nearest_hospital_walk_m.value,
                accessibility_coverage_fraction=(
                    acc.network_accessibility_score.valid_area_coverage_fraction
                ),
                accessibility_completeness=acc.accessibility_completeness_status,
                cmip6_tmax_c=tmax.value,
                cmip6_tmin_c=tmin.value,
                cmip6_precipitation_mm=prec.value,
            )
        )

    return UrbanWardGridScoresResponse(
        administrative_framework=str(
            store.manifest.get("administrative_framework", "GBA 369 Wards")
        ),
        ward_count=len(items),
        small_ward_count=small_count,
        scenario=climate_resp.scenario or scenario,
        resolved_ssp=climate_resp.resolved_ssp or scenario,
        ssp_label=climate_resp.ssp_label,
        model=climate_resp.model or (model or "ensemble_median"),
        year=int(year),
        resolved_climate_period=climate_resp.resolved_climate_period,
        month=climate_resp.month if climate_resp.month is not None else month,
        climate_native_resolution=climate_resp.climate_native_resolution
        or "2.5 arc-minutes (~4.5 km)",
        wards=items,
        provenance=store.provenance_summary,
        generation_time_ms=round((time.perf_counter() - started) * 1000, 2),
    )


def get_urban_ward_boundaries() -> dict[str, Any]:
    """Return verified Stage 6B 369-ward and 5-corporation GeoJSON collections."""
    store = get_bengaluru_gba_ward_store()
    return {
        "city": "bengaluru",
        "administrative_framework": str(
            store.manifest.get("administrative_framework", "GBA 369 Wards")
        ),
        "wards_geojson": store.wards_geojson_data,
        "corporations_geojson": store.corporations_geojson_data,
        "provenance": store.provenance_summary,
    }


__all__ = [
    "AggregatedMetricValue",
    "BengaluruGbaWardStore",
    "CMIP6_WARD_RESOLUTION_NOTE",
    "CorporationSummary",
    "DEFAULT_GBA_WARDS_DIR",
    "GbaWardAssetIntegrityError",
    "SMALL_WARD_RESOLUTION_WARNING",
    "UrbanWardCorporationsResponse",
    "UrbanWardDetailResponse",
    "UrbanWardGridScoreItem",
    "UrbanWardGridScoresResponse",
    "UrbanWardMetricsResponse",
    "UrbanWardsListResponse",
    "WardAccessibilityMetrics",
    "WardCmip6Metrics",
    "WardCmip6VariableMetric",
    "WardMetadata",
    "WardMetricsBundle",
    "WardNotFoundError",
    "WardPopulationContext",
    "WardTrackBLstMetrics",
    "WardVulnerabilityMetrics",
    "aggregate_accessibility_rows",
    "aggregate_area_weighted_metric",
    "aggregate_cmip6_variable",
    "get_bengaluru_gba_ward_store",
    "get_urban_ward_detail",
    "get_urban_ward_grid_scores",
    "get_urban_ward_metrics",
    "list_urban_ward_corporations",
    "list_urban_wards",
    "reset_bengaluru_gba_ward_store_cache",
]
