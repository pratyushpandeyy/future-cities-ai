"""Stage 15 — Urban Attribute Intelligence, Ward-to-Ward Comparison & Descriptive Heat-Attribute Analysis.

Reuses existing canonical deployment assets without downloading new datasets or modifying
existing Stage 3–14 formulas:
- `bengaluru_lst/bengaluru_static_h3_r8_v1.parquet` (OSM morphology, Copernicus DEM terrain, WorldCover)
- `bengaluru_vulnerability/bengaluru_static_env_h3_r8_v1.parquet` (WorldCover 4,752 cells, WorldPop 2020 linear density)
- `bengaluru_gba_wards/bengaluru_gba_wards_r8_crosswalk_v1.parquet` (exact EPSG:32643 ward-H3 area weights)
- `bengaluru_viirs_lst/bengaluru_viirs_gba_wards_summary_v1.parquet` & `bengaluru_viirs_h3_r8_summary_v1.parquet`
- Existing `urban_ward_aggregation.py` (Track B ΔLST, vulnerability scores, accessibility) and `urban_lst_serving.py`

Scientific guardrails:
- Built-up land-cover fraction (ESA WorldCover 2021) is strictly distinct from OSM building footprint coverage.
- Building footprint coverage is NOT impervious/cement/paved surface fraction.
- WorldPop 2020 linear population density (`people/km²`) is area-weighted; log1p values are NEVER summed as population.
- Missing values are preserved as `None` (never coerced to `0.0`).
- Metropolitan VIIRS correlations collapse H3 cells to unique native `viirs_pixel_id` records to avoid pseudo-replication.
- All statistical correlations are explicitly framed as observational associations, never causal effects.
"""

from __future__ import annotations

from functools import lru_cache
import math
from pathlib import Path
from typing import Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field
from scipy import stats

from app.services.urban_lst_serving import get_urban_lst_service
from app.services.urban_ward_aggregation import (
    WardNotFoundError,
    get_urban_ward_detail,
)

BACKEND_ROOT = Path(__file__).resolve().parents[2]
DEPLOY_ROOT = BACKEND_ROOT / "data" / "deployment"
STATIC_LST_PARQUET = DEPLOY_ROOT / "bengaluru_lst" / "bengaluru_static_h3_r8_v1.parquet"
STATIC_ENV_PARQUET = DEPLOY_ROOT / "bengaluru_vulnerability" / "bengaluru_static_env_h3_r8_v1.parquet"
GBA_CROSSWALK_PARQUET = DEPLOY_ROOT / "bengaluru_gba_wards" / "bengaluru_gba_wards_r8_crosswalk_v1.parquet"
VIIRS_WARD_PARQUET = DEPLOY_ROOT / "bengaluru_viirs_lst" / "bengaluru_viirs_gba_wards_summary_v1.parquet"
VIIRS_H3_PARQUET = DEPLOY_ROOT / "bengaluru_viirs_lst" / "bengaluru_viirs_h3_r8_summary_v1.parquet"

CompletenessStatus = Literal["complete", "partial", "unavailable"]


class AttributeMetricItem(BaseModel):
    key: str
    label: str
    section: Literal[
        "urban_form",
        "natural_environment",
        "terrain_and_population",
        "thermal_context",
    ]
    value: float | None = None
    unit: str
    source: str
    data_period: str
    native_resolution: str
    aggregation_method: str
    valid_area_coverage_fraction: float | None = None
    contributing_cell_count: int = 0
    missing_cell_count: int = 0
    completeness_status: CompletenessStatus = "unavailable"
    city_ward_median: float | None = None
    limitation_note: str


class WardAttributeProfileResponse(BaseModel):
    ward_uid: str
    ward_name: str
    corporation: str
    ward_area_km2: float
    intersecting_h3_cell_count: int
    morphology_gap_area_fraction: float
    urban_form: list[AttributeMetricItem]
    natural_environment: list[AttributeMetricItem]
    terrain_and_population: list[AttributeMetricItem]
    thermal_context: list[AttributeMetricItem]
    scientific_disclosures: list[str]


class WardComparisonMetricRow(BaseModel):
    key: str
    label: str
    group: Literal[
        "urban_form",
        "natural_environment",
        "terrain_and_population",
        "thermal_context",
        "vulnerability_and_accessibility",
    ]
    unit: str
    ward_a_value: float | None = None
    ward_b_value: float | None = None
    absolute_diff: float | None = None
    relative_diff_pct: float | None = None
    ward_a_available: bool
    ward_b_available: bool
    comparable: bool
    scale_min: float = 0.0
    scale_max: float = 100.0
    source: str
    data_period: str
    note: str | None = None


class WardComparisonSummarySide(BaseModel):
    ward_uid: str
    ward_name: str
    corporation: str
    ward_area_km2: float
    intersecting_h3_cell_count: int
    morphology_gap_area_fraction: float


class WardComparisonResponse(BaseModel):
    ward_a: WardComparisonSummarySide
    ward_b: WardComparisonSummarySide
    scenario_context: dict[str, object]
    key_differences: list[str]
    rows: list[WardComparisonMetricRow]
    scientific_disclosures: list[str]


class HeatAttributeCorrelationItem(BaseModel):
    attribute_key: str
    attribute_label: str
    attribute_unit: str
    thermal_key: str
    thermal_label: str
    thermal_unit: str
    pearson_r: float | None = None
    pearson_p: float | None = None
    spearman_rho: float | None = None
    spearman_p: float | None = None
    sample_size: int
    total_units_in_scope: int
    coverage_fraction: float
    spatial_unit: str
    spatial_support_note: str
    direction: Literal["positive", "negative", "negligible", "unavailable"]


class HeatAttributeAnalysisResponse(BaseModel):
    scope: Literal["gba_wards", "metro_unique_viirs_pixels"]
    scope_label: str
    spatial_support_summary: str
    observational_disclaimer: str
    correlations: list[HeatAttributeCorrelationItem]


# Metadata catalogue for physical + thermal attributes
_ATTR_META: dict[str, dict[str, str]] = {
    "building_footprint_coverage_pct": {
        "label": "Building Footprint Coverage",
        "section": "urban_form",
        "unit": "%",
        "source": "OpenStreetMap Building Footprints (Stage 5B static snapshot)",
        "data_period": "2024–2025 OSM snapshot",
        "native_resolution": "Vector footprints aggregated to H3 r8 (~0.74 km²)",
        "aggregation_method": "EPSG:32643 area-weighted mean from H3 r8 cells",
        "limitation_note": (
            "Measures mapped OSM building footprints only; distinct from ESA WorldCover built-up land cover "
            "and does not measure paved/impervious surfaces or building height."
        ),
    },
    "built_up_pct": {
        "label": "Built-Up Land Cover",
        "section": "urban_form",
        "unit": "%",
        "source": "ESA WorldCover v200 (Class 50 Built-up)",
        "data_period": "2021",
        "native_resolution": "10 m native raster aggregated to H3 r8",
        "aggregation_method": "EPSG:32643 area-weighted mean from H3 r8 cells",
        "limitation_note": (
            "Captures 10 m satellite-classified built-up land cover (buildings, roads, paved yards); "
            "distinct from vector OSM building footprint coverage."
        ),
    },
    "road_length_density_km_per_km2": {
        "label": "Road-Length Density",
        "section": "urban_form",
        "unit": "km/km²",
        "source": "OpenStreetMap Road Network (Stage 5B static snapshot)",
        "data_period": "2024–2025 OSM snapshot",
        "native_resolution": "Vector road centerlines aggregated to H3 r8",
        "aggregation_method": "EPSG:32643 area-weighted mean from H3 r8 cells",
        "limitation_note": "Measures linear road centerline density per km²; does not measure lane width or traffic volume.",
    },
    "intersection_density_per_km2": {
        "label": "Street Intersection Density",
        "section": "urban_form",
        "unit": "nodes/km²",
        "source": "OpenStreetMap Road Network (Stage 5B static snapshot)",
        "data_period": "2024–2025 OSM snapshot",
        "native_resolution": "Vector road graph nodes aggregated to H3 r8",
        "aggregation_method": "EPSG:32643 area-weighted mean from H3 r8 cells",
        "limitation_note": "Reflects street-grid granularity from OSM topology; private gated layouts may be under-mapped.",
    },
    "tree_cover_pct": {
        "label": "Tree Cover",
        "section": "natural_environment",
        "unit": "%",
        "source": "ESA WorldCover v200 (Class 10 Tree cover)",
        "data_period": "2021",
        "native_resolution": "10 m native raster aggregated to H3 r8",
        "aggregation_method": "EPSG:32643 area-weighted mean from H3 r8 cells",
        "limitation_note": "2021 canopy baseline at 10 m resolution; does not capture post-2021 tree loss or canopy height.",
    },
    "water_cover_pct": {
        "label": "Surface Water Cover",
        "section": "natural_environment",
        "unit": "%",
        "source": "ESA WorldCover v200 (Class 80 Permanent water bodies)",
        "data_period": "2021",
        "native_resolution": "10 m native raster aggregated to H3 r8",
        "aggregation_method": "EPSG:32643 area-weighted mean from H3 r8 cells",
        "limitation_note": "Permanent water bodies in 2021; seasonal lakes/tanks or narrowed channels may differ seasonally.",
    },
    "bare_land_pct": {
        "label": "Bare / Sparse Land",
        "section": "natural_environment",
        "unit": "%",
        "source": "ESA WorldCover v200 (Class 60 Bare / sparse vegetation)",
        "data_period": "2021",
        "native_resolution": "10 m native raster aggregated to H3 r8",
        "aggregation_method": "EPSG:32643 area-weighted mean from H3 r8 cells",
        "limitation_note": "Includes open soil, construction clearing, and sparse ground as of 2021.",
    },
    "cropland_pct": {
        "label": "Cropland",
        "section": "natural_environment",
        "unit": "%",
        "source": "ESA WorldCover v200 (Class 40 Cropland)",
        "data_period": "2021",
        "native_resolution": "10 m native raster aggregated to H3 r8",
        "aggregation_method": "EPSG:32643 area-weighted mean from H3 r8 cells",
        "limitation_note": "Primarily present in peri-urban outer wards; rapidly urbanising parcels may have changed since 2021.",
    },
    "elevation_m": {
        "label": "Elevation",
        "section": "terrain_and_population",
        "unit": "m",
        "source": "Copernicus DEM GLO-30",
        "data_period": "2011–2015 TanDEM-X reference (GLO-30 release)",
        "native_resolution": "30 m native DEM (H3 r8 cell median)",
        "aggregation_method": "EPSG:32643 area-weighted mean of H3 r8 medians",
        "limitation_note": "Surface elevation above sea level; micro-topographic drainage depressions below 30 m are smoothed.",
    },
    "slope_deg": {
        "label": "Terrain Slope",
        "section": "terrain_and_population",
        "unit": "°",
        "source": "Copernicus DEM GLO-30 (derived slope)",
        "data_period": "2011–2015 TanDEM-X reference",
        "native_resolution": "30 m native DEM (H3 r8 cell median)",
        "aggregation_method": "EPSG:32643 area-weighted mean of H3 r8 medians",
        "limitation_note": "Macro-slope in degrees; Bengaluru is predominantly gentle plateau terrain (median ~2.4°).",
    },
    "population_density_per_km2": {
        "label": "Population Density",
        "section": "terrain_and_population",
        "unit": "people/km²",
        "source": "WorldPop 2020 UN-Adjusted Constrained",
        "data_period": "2020 baseline",
        "native_resolution": "~100 m native raster aggregated to H3 r8",
        "aggregation_method": "EPSG:32643 area-weighted mean of linear density (never summed from log1p)",
        "limitation_note": (
            "Modelled 2020 residential population density, not official municipal census headcount "
            "or daytime commuter occupancy."
        ),
    },
    "landsat_track_b_delta_lst_c": {
        "label": "Landsat Track B Daytime ΔLST",
        "section": "thermal_context",
        "unit": "°C (ΔLST)",
        "source": "Frozen CatBoost Track B Model (Landsat 8/9 Collection 2 ST_B10)",
        "data_period": "Multi-scene daytime climatology (~10:30 AM local)",
        "native_resolution": "~100 m native TIRS (30 m resampled) → H3 r8",
        "aggregation_method": "EPSG:32643 area-weighted mean from eligible terrestrial H3 r8 cells",
        "limitation_note": (
            "Scene-relative daytime skin-temperature anomaly, NOT absolute temperature, 2m air temperature, "
            "or human thermal comfort (UTCI)."
        ),
    },
    "viirs_day_lst_median_c": {
        "label": "VIIRS Historical Daytime LST",
        "section": "thermal_context",
        "unit": "°C",
        "source": "NASA VNP21A2.002 (8-day composites, 229 scenes)",
        "data_period": "2021–2025 (~1:30 PM local solar time)",
        "native_resolution": "~740 m–1 km native sinusoidal pixels",
        "aggregation_method": "Stage 13 area-weighted H3-to-ward aggregation (audited in Stage 14.2)",
        "limitation_note": (
            "Observed clear-sky land surface skin temperature (~1 km native), NOT 2m air temperature; "
            "small wards may share native VIIRS pixels."
        ),
    },
    "viirs_night_lst_median_c": {
        "label": "VIIRS Historical Nighttime LST",
        "section": "thermal_context",
        "unit": "°C",
        "source": "NASA VNP21A2.002 (8-day composites, 229 scenes)",
        "data_period": "2021–2025 (~1:30 AM local solar time)",
        "native_resolution": "~740 m–1 km native sinusoidal pixels",
        "aggregation_method": "Stage 13 area-weighted H3-to-ward aggregation (audited in Stage 14.2)",
        "limitation_note": (
            "Observed clear-sky nighttime surface skin temperature (~1 km native), NOT indoor or 2m air temperature."
        ),
    },
    "viirs_day_night_diff_c": {
        "label": "VIIRS Day–Night Surface Range",
        "section": "thermal_context",
        "unit": "°C",
        "source": "NASA VNP21A2.002 (Daytime minus Nighttime median)",
        "data_period": "2021–2025",
        "native_resolution": "~740 m–1 km native sinusoidal pixels",
        "aggregation_method": "Stage 13 area-weighted H3-to-ward aggregation",
        "limitation_note": "Surface diurnal skin-temperature amplitude across clear-sky composites.",
    },
}

_SCIENTIFIC_DISCLOSURES = [
    "Built-up land-cover fraction (ESA WorldCover 2021, 10 m) is distinct from OpenStreetMap building footprint coverage; neither directly measures paved/impervious surface fraction or building height.",
    "WorldPop 2020 population density (people/km²) is an area-weighted modelled baseline, not an official ward census headcount or daytime occupancy measurement.",
    "Landsat Track B ΔLST and NASA VIIRS day/night LST measure land surface skin temperature under clear-sky satellite overpasses, not 2m air temperature, UTCI, or human thermal comfort.",
    "Ward-level physical attributes are area-weighted from H3 resolution-8 cells (~0.74 km²) using exact EPSG:32643 intersections; small wards (< 0.74 km²) inherit H3-scale neighbourhood values.",
]


def _classify_completeness(coverage: float | None, valid_count: int) -> CompletenessStatus:
    if valid_count <= 0 or coverage is None or not math.isfinite(coverage) or coverage <= 0.0:
        return "unavailable"
    if coverage >= 0.90:
        return "complete"
    return "partial"


def _clean_float(val: object, digits: int = 3) -> float | None:
    if val is None:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f):
        return None
    return round(f, digits)


@lru_cache(maxsize=1)
def _build_ward_attributes_table() -> tuple[pd.DataFrame, dict[str, float | None]]:
    """Precompute area-weighted physical & historical thermal attributes for all 369 GBA wards."""
    crosswalk = pd.read_parquet(GBA_CROSSWALK_PARQUET)
    static_lst = pd.read_parquet(
        STATIC_LST_PARQUET,
        columns=[
            "h3_cell_id",
            "building_footprint_coverage_fraction",
            "road_length_density_km_per_km2",
            "intersection_density_per_km2",
            "elevation_median_m",
            "slope_deg_median",
            "morphology_completeness_flag",
        ],
    )
    static_env = pd.read_parquet(
        STATIC_ENV_PARQUET,
        columns=[
            "h3_cell_id",
            "built_up_fraction",
            "tree_cover_fraction",
            "water_fraction",
            "bare_land_fraction",
            "cropland_fraction",
            "population_density_per_km2",
        ],
    )
    viirs_wards = pd.read_parquet(
        VIIRS_WARD_PARQUET,
        columns=[
            "gba_ward_uid",
            "ward_name",
            "corporation",
            "ward_area_km2",
            "intersecting_h3_cell_count",
            "unique_viirs_pixel_count",
            "day_lst_median_c",
            "night_lst_median_c",
            "day_night_diff_c",
            "valid_area_coverage_fraction",
        ],
    )
    # Track B ΔLST directly from frozen Track B serving predictions (fast, scenario-independent)
    tb_resp = get_urban_lst_service().get_predictions(
        requested_track="track_b_static_v1", limit=5000
    )
    tb_df = pd.DataFrame(
        [
            {
                "h3_cell_id": p.h3_index,
                "landsat_track_b_delta_lst_c": p.predicted_delta_lst_c,
            }
            for p in tb_resp.predictions
            if p.predicted_delta_lst_c is not None
        ]
    )

    joined = (
        crosswalk.merge(static_lst, on="h3_cell_id", how="left")
        .merge(static_env, on="h3_cell_id", how="left")
        .merge(tb_df, on="h3_cell_id", how="left")
    )
    # Convert 0..1 fractions to 0..100 percentages for clear urban planning interpretation
    joined["building_footprint_coverage_pct"] = joined["building_footprint_coverage_fraction"] * 100.0
    joined["built_up_pct"] = joined["built_up_fraction"] * 100.0
    joined["tree_cover_pct"] = joined["tree_cover_fraction"] * 100.0
    joined["water_cover_pct"] = joined["water_fraction"] * 100.0
    joined["bare_land_pct"] = joined["bare_land_fraction"] * 100.0
    joined["cropland_pct"] = joined["cropland_fraction"] * 100.0
    joined["elevation_m"] = joined["elevation_median_m"]
    joined["slope_deg"] = joined["slope_deg_median"]
    joined["is_morph_gap"] = (joined["morphology_completeness_flag"] == "potential_building_gap").astype(float)

    agg_cols = [
        "building_footprint_coverage_pct",
        "built_up_pct",
        "road_length_density_km_per_km2",
        "intersection_density_per_km2",
        "tree_cover_pct",
        "water_cover_pct",
        "bare_land_pct",
        "cropland_pct",
        "elevation_m",
        "slope_deg",
        "population_density_per_km2",
        "landsat_track_b_delta_lst_c",
    ]

    viirs_idx = viirs_wards.set_index("gba_ward_uid")
    rows: list[dict[str, object]] = []

    for ward_uid, grp in joined.groupby("gba_ward_uid", sort=True):
        w_uid = str(ward_uid)
        weights = grp["ward_area_weight"].to_numpy(dtype=np.float64)
        total_w = float(np.nansum(weights))
        total_cells = int(len(grp))

        if w_uid in viirs_idx.index:
            vr = viirs_idx.loc[w_uid]
            ward_name = str(vr["ward_name"])
            corp = str(vr["corporation"])
            ward_area_km2 = float(vr["ward_area_km2"])
            cell_cnt = int(vr["intersecting_h3_cell_count"])
        else:
            ward_name = w_uid
            corp = str(grp["corporation"].iloc[0])
            ward_area_km2 = float(grp["overlap_area_km2"].sum())
            cell_cnt = total_cells

        gap_w = float(np.nansum(weights * grp["is_morph_gap"].to_numpy(dtype=np.float64)))
        gap_frac = round(min(1.0, max(0.0, gap_w / total_w)) if total_w > 0 else 0.0, 4)

        rec: dict[str, object] = {
            "gba_ward_uid": w_uid,
            "ward_name": ward_name,
            "corporation": corp,
            "ward_area_km2": round(float(ward_area_km2), 3),
            "intersecting_h3_cell_count": int(cell_cnt),
            "morphology_gap_area_fraction": gap_frac,
        }

        for col in agg_cols:
            vals = grp[col].to_numpy(dtype=np.float64)
            valid_mask = np.isfinite(vals) & np.isfinite(weights) & (weights > 0)
            valid_cnt = int(np.sum(valid_mask))
            miss_cnt = total_cells - valid_cnt
            if valid_cnt > 0 and total_w > 0:
                valid_w_sum = float(np.sum(weights[valid_mask]))
                val = float(np.sum(vals[valid_mask] * weights[valid_mask]) / valid_w_sum)
                cov = min(1.0, valid_w_sum / total_w)
            else:
                val = None
                cov = 0.0
            rec[col] = val
            rec[f"{col}__cov"] = round(cov, 4)
            rec[f"{col}__valid_cells"] = valid_cnt
            rec[f"{col}__missing_cells"] = miss_cnt

        # VIIRS Thermal Context (Stage 13 ward summary)

        if w_uid in viirs_idx.index:
            vr = viirs_idx.loc[w_uid]
            v_cov = float(vr["valid_area_coverage_fraction"]) if pd.notna(vr["valid_area_coverage_fraction"]) else 0.0
            for v_col, dst_col in (
                ("day_lst_median_c", "viirs_day_lst_median_c"),
                ("night_lst_median_c", "viirs_night_lst_median_c"),
                ("day_night_diff_c", "viirs_day_night_diff_c"),
            ):
                vv = float(vr[v_col]) if pd.notna(vr[v_col]) else None
                rec[dst_col] = vv
                rec[f"{dst_col}__cov"] = round(min(1.0, max(0.0, v_cov)), 4) if vv is not None else 0.0
                rec[f"{dst_col}__valid_cells"] = total_cells if vv is not None else 0
                rec[f"{dst_col}__missing_cells"] = 0 if vv is not None else total_cells
        else:
            for dst_col in ("viirs_day_lst_median_c", "viirs_night_lst_median_c", "viirs_day_night_diff_c"):
                rec[dst_col] = None
                rec[f"{dst_col}__cov"] = 0.0
                rec[f"{dst_col}__valid_cells"] = 0
                rec[f"{dst_col}__missing_cells"] = total_cells

        rows.append(rec)

    df = pd.DataFrame(rows).set_index("gba_ward_uid")

    medians: dict[str, float | None] = {}
    for key in _ATTR_META:
        if key in df.columns:
            s = pd.to_numeric(df[key], errors="coerce").dropna()
            medians[key] = round(float(s.median()), 2) if len(s) > 0 else None
        else:
            medians[key] = None
    return df, medians


def _build_metric_item(row: pd.Series, key: str, medians: dict[str, float | None]) -> AttributeMetricItem:
    meta = _ATTR_META[key]
    raw_val = row.get(key)
    val = _clean_float(raw_val, digits=2 if meta["unit"] != "people/km²" else 1)
    cov = _clean_float(row.get(f"{key}__cov"), digits=4)
    valid_cells = int(row.get(f"{key}__valid_cells", 0))
    missing_cells = int(row.get(f"{key}__missing_cells", 0))
    status = _classify_completeness(cov, valid_cells)
    return AttributeMetricItem(
        key=key,
        label=meta["label"],
        section=meta["section"],  # type: ignore[arg-type]
        value=val,
        unit=meta["unit"],
        source=meta["source"],
        data_period=meta["data_period"],
        native_resolution=meta["native_resolution"],
        aggregation_method=meta["aggregation_method"],
        valid_area_coverage_fraction=cov,
        contributing_cell_count=valid_cells,
        missing_cell_count=missing_cells,
        completeness_status=status,
        city_ward_median=medians.get(key),
        limitation_note=meta["limitation_note"],
    )


def get_ward_attribute_profile(ward_uid: str) -> WardAttributeProfileResponse:
    """Return structured physical attributes and separated thermal context for a GBA ward."""
    uid = ward_uid.strip()
    df, medians = _build_ward_attributes_table()
    if uid not in df.index:
        raise WardNotFoundError(f"GBA ward '{uid}' not found.")

    row = df.loc[uid]
    urban_form = [
        _build_metric_item(row, k, medians)
        for k in (
            "building_footprint_coverage_pct",
            "built_up_pct",
            "road_length_density_km_per_km2",
            "intersection_density_per_km2",
        )
    ]
    natural_environment = [
        _build_metric_item(row, k, medians)
        for k in ("tree_cover_pct", "water_cover_pct", "bare_land_pct", "cropland_pct")
    ]
    terrain_and_population = [
        _build_metric_item(row, k, medians)
        for k in ("elevation_m", "slope_deg", "population_density_per_km2")
    ]
    thermal_context = [
        _build_metric_item(row, k, medians)
        for k in (
            "landsat_track_b_delta_lst_c",
            "viirs_day_lst_median_c",
            "viirs_night_lst_median_c",
            "viirs_day_night_diff_c",
        )
    ]
    return WardAttributeProfileResponse(
        ward_uid=uid,
        ward_name=str(row["ward_name"]),
        corporation=str(row["corporation"]),
        ward_area_km2=float(row["ward_area_km2"]),
        intersecting_h3_cell_count=int(row["intersecting_h3_cell_count"]),
        morphology_gap_area_fraction=float(row["morphology_gap_area_fraction"]),
        urban_form=urban_form,
        natural_environment=natural_environment,
        terrain_and_population=terrain_and_population,
        thermal_context=thermal_context,
        scientific_disclosures=list(_SCIENTIFIC_DISCLOSURES),
    )


def _compute_diff(
    a: float | None,
    b: float | None,
    *,
    allow_relative: bool = True,
    min_rel_denom: float = 0.5,
    digits: int = 2,
) -> tuple[float | None, float | None]:
    if a is None or b is None or not (math.isfinite(a) and math.isfinite(b)):
        return None, None
    abs_diff = round(a - b, digits)
    rel_diff: float | None = None
    if allow_relative and abs(b) >= min_rel_denom:
        rel_diff = round(((a - b) / abs(b)) * 100.0, 1)
    return abs_diff, rel_diff


def compare_gba_wards(
    ward_a_uid: str,
    ward_b_uid: str,
    *,
    year: int = 2050,
    scenario: str = "ssp245",
    model: str | None = None,
    month: int | None = 4,
) -> WardComparisonResponse:
    """Compare two GBA wards across physical attributes, historical heat, vulnerability, and accessibility."""
    uid_a = ward_a_uid.strip()
    uid_b = ward_b_uid.strip()
    if not uid_a or not uid_b:
        raise ValueError("Both ward_a and ward_b must be non-empty GBA ward UIDs.")
    if uid_a == uid_b:
        raise ValueError("Please select two distinct GBA wards to compare.")

    df, _ = _build_ward_attributes_table()
    if uid_a not in df.index:
        raise WardNotFoundError(f"GBA ward '{uid_a}' not found.")
    if uid_b not in df.index:
        raise WardNotFoundError(f"GBA ward '{uid_b}' not found.")

    row_a = df.loc[uid_a]
    row_b = df.loc[uid_b]

    # Fetch existing Stage 6C ward details for vulnerability & accessibility metrics
    detail_a = get_urban_ward_detail(uid_a, year=year, scenario=scenario, model=model, month=month)
    detail_b = get_urban_ward_detail(uid_b, year=year, scenario=scenario, model=model, month=month)

    rows: list[WardComparisonMetricRow] = []

    def _add_attr_row(
        key: str,
        *,
        allow_relative: bool = True,
        min_rel_denom: float = 0.5,
        scale_min: float = 0.0,
        scale_max: float = 100.0,
        digits: int = 2,
    ) -> None:
        meta = _ATTR_META[key]
        va = _clean_float(row_a.get(key), digits=digits)
        vb = _clean_float(row_b.get(key), digits=digits)
        ad, rd = _compute_diff(va, vb, allow_relative=allow_relative, min_rel_denom=min_rel_denom, digits=digits)
        rows.append(
            WardComparisonMetricRow(
                key=key,
                label=meta["label"],
                group=meta["section"],  # type: ignore[arg-type]
                unit=meta["unit"],
                ward_a_value=va,
                ward_b_value=vb,
                absolute_diff=ad,
                relative_diff_pct=rd,
                ward_a_available=va is not None,
                ward_b_available=vb is not None,
                comparable=(va is not None and vb is not None),
                scale_min=scale_min,
                scale_max=scale_max,
                source=meta["source"],
                data_period=meta["data_period"],
                note=meta["limitation_note"],
            )
        )

    # 1. Urban Form
    _add_attr_row("building_footprint_coverage_pct", scale_max=60.0)
    _add_attr_row("built_up_pct", scale_max=100.0)
    _add_attr_row("road_length_density_km_per_km2", scale_max=45.0)
    _add_attr_row("intersection_density_per_km2", scale_max=650.0, digits=1)

    # 2. Natural Environment
    _add_attr_row("tree_cover_pct", scale_max=100.0)
    _add_attr_row("water_cover_pct", scale_max=50.0, allow_relative=False)
    _add_attr_row("bare_land_pct", scale_max=30.0, allow_relative=False)
    _add_attr_row("cropland_pct", scale_max=100.0, allow_relative=False)

    # 3. Terrain & Population
    _add_attr_row("elevation_m", scale_min=750.0, scale_max=960.0, allow_relative=False, digits=1)
    _add_attr_row("slope_deg", scale_max=10.0, allow_relative=False)
    pop_max = max(
        float(row_a.get("population_density_per_km2") or 0.0),
        float(row_b.get("population_density_per_km2") or 0.0),
        25000.0,
    )
    _add_attr_row("population_density_per_km2", scale_max=round(pop_max * 1.1, 0), digits=1)

    # 4. Thermal Context (interval °C -> absolute diff only, no misleading % diff on Celsius!)
    _add_attr_row("landsat_track_b_delta_lst_c", allow_relative=False, scale_min=-4.0, scale_max=4.0)
    _add_attr_row("viirs_day_lst_median_c", allow_relative=False, scale_min=33.0, scale_max=40.0)
    _add_attr_row("viirs_night_lst_median_c", allow_relative=False, scale_min=18.5, scale_max=23.0)
    _add_attr_row("viirs_day_night_diff_c", allow_relative=False, scale_min=12.0, scale_max=19.5)

    # 5. Existing Vulnerability & Accessibility Context
    vuln_specs = [
        ("composite_thermal_vulnerability_score", "Composite Thermal Vulnerability", "0–100", 100.0, True, "Stage 6C/7 Ward Vulnerability", detail_a.metrics.vulnerability.composite_vulnerability, detail_b.metrics.vulnerability.composite_vulnerability),
        ("heat_sensitivity_score", "Surface Heat Sensitivity", "0–100", 100.0, True, "Stage 2/6C Land Cover Sensitivity", detail_a.metrics.vulnerability.heat_sensitivity, detail_b.metrics.vulnerability.heat_sensitivity),
        ("green_cooling_score", "Green & Blue Cooling Capacity", "0–100", 100.0, True, "Stage 2/6C Cooling Index", detail_a.metrics.vulnerability.green_cooling, detail_b.metrics.vulnerability.green_cooling),
        ("population_exposure_score", "Population Exposure Score", "0–100", 100.0, True, "WorldPop 2020 Exposure Index", detail_a.metrics.vulnerability.population_exposure, detail_b.metrics.vulnerability.population_exposure),
        ("cmip6_heat_hazard_score", "CMIP6 Macro Heat Hazard", "0–100", 100.0, True, f"WorldClim CMIP6 ({scenario.upper()}, {year})", detail_a.metrics.vulnerability.heat_hazard, detail_b.metrics.vulnerability.heat_hazard),
        ("network_accessibility_score", "Street & Amenity Accessibility", "0–100", 100.0, True, "Stage 3 NetworkX Walking Graph", detail_a.metrics.accessibility.network_accessibility_score, detail_b.metrics.accessibility.network_accessibility_score),
        ("nearest_park_walk_m", "Nearest Park Walking Distance", "m", 3000.0, True, "Stage 3 NetworkX Walking Graph", detail_a.metrics.accessibility.nearest_park_walk_m, detail_b.metrics.accessibility.nearest_park_walk_m),
        ("nearest_hospital_walk_m", "Nearest Hospital Walking Distance", "m", 3000.0, True, "Stage 3 NetworkX Walking Graph", detail_a.metrics.accessibility.nearest_hospital_walk_m, detail_b.metrics.accessibility.nearest_hospital_walk_m),
    ]
    for metric_key, label, unit, smax, allow_rel, source, ma, mb in vuln_specs:
        va = _clean_float(ma.value if ma else None, digits=1)
        vb = _clean_float(mb.value if mb else None, digits=1)
        ad, rd = _compute_diff(va, vb, allow_relative=allow_rel, min_rel_denom=1.0, digits=1)
        rows.append(
            WardComparisonMetricRow(
                key=metric_key,
                label=label,
                group="vulnerability_and_accessibility",
                unit=unit,
                ward_a_value=va,
                ward_b_value=vb,
                absolute_diff=ad,
                relative_diff_pct=rd,
                ward_a_available=va is not None,
                ward_b_available=vb is not None,
                comparable=(va is not None and vb is not None),
                scale_min=0.0,
                scale_max=max(smax, va or 0.0, vb or 0.0),
                source=source,
                data_period=f"{scenario.upper()} · {year}" if metric_key == "cmip6_heat_hazard_score" else "Baseline",
            )
        )

    # Plain factual summary of largest physical & thermal differences (descriptive, non-causal)
    name_a = str(row_a["ward_name"])
    name_b = str(row_b["ward_name"])
    key_diffs: list[str] = []
    for k, fmt_unit in (
        ("built_up_pct", "percentage points"),
        ("tree_cover_pct", "percentage points"),
        ("building_footprint_coverage_pct", "percentage points"),
        ("viirs_day_lst_median_c", "°C"),
        ("viirs_night_lst_median_c", "°C"),
        ("population_density_per_km2", "people/km²"),
    ):
        r_match = next((r for r in rows if r.key == k and r.comparable and r.absolute_diff is not None), None)
        if r_match is None or r_match.absolute_diff is None:
            continue
        diff_val = r_match.absolute_diff
        if abs(diff_val) < 0.05:
            continue
        direction = "higher" if diff_val > 0 else "lower"
        key_diffs.append(
            f"{name_a} has {abs(diff_val):.1f} {fmt_unit} {direction} {r_match.label.lower()} than {name_b} "
            f"({r_match.ward_a_value} vs. {r_match.ward_b_value} {r_match.unit})."
        )
        if len(key_diffs) >= 4:
            break

    return WardComparisonResponse(
        ward_a=WardComparisonSummarySide(
            ward_uid=uid_a,
            ward_name=name_a,
            corporation=str(row_a["corporation"]),
            ward_area_km2=float(row_a["ward_area_km2"]),
            intersecting_h3_cell_count=int(row_a["intersecting_h3_cell_count"]),
            morphology_gap_area_fraction=float(row_a["morphology_gap_area_fraction"]),
        ),
        ward_b=WardComparisonSummarySide(
            ward_uid=uid_b,
            ward_name=name_b,
            corporation=str(row_b["corporation"]),
            ward_area_km2=float(row_b["ward_area_km2"]),
            intersecting_h3_cell_count=int(row_b["intersecting_h3_cell_count"]),
            morphology_gap_area_fraction=float(row_b["morphology_gap_area_fraction"]),
        ),
        scenario_context={
            "year": year,
            "scenario": scenario,
            "model": model or "ensemble_median",
            "month": month,
        },
        key_differences=key_diffs,
        rows=rows,
        scientific_disclosures=list(_SCIENTIFIC_DISCLOSURES),
    )


def _compute_pair_correlation(
    x_series: pd.Series,
    y_series: pd.Series,
    *,
    attr_key: str,
    thermal_key: str,
    total_units: int,
    spatial_unit: str,
    spatial_support_note: str,
) -> HeatAttributeCorrelationItem:
    paired = pd.DataFrame({"x": pd.to_numeric(x_series, errors="coerce"), "y": pd.to_numeric(y_series, errors="coerce")}).dropna()
    n = int(len(paired))
    cov = round(n / total_units, 4) if total_units > 0 else 0.0
    attr_meta = _ATTR_META[attr_key]
    therm_meta = _ATTR_META[thermal_key]

    if n < 5 or paired["x"].nunique() < 2 or paired["y"].nunique() < 2:
        return HeatAttributeCorrelationItem(
            attribute_key=attr_key,
            attribute_label=attr_meta["label"],
            attribute_unit=attr_meta["unit"],
            thermal_key=thermal_key,
            thermal_label=therm_meta["label"],
            thermal_unit=therm_meta["unit"],
            sample_size=n,
            total_units_in_scope=total_units,
            coverage_fraction=cov,
            spatial_unit=spatial_unit,
            spatial_support_note=spatial_support_note,
            direction="unavailable",
        )

    pr, pp = stats.pearsonr(paired["x"].to_numpy(), paired["y"].to_numpy())
    sr, sp = stats.spearmanr(paired["x"].to_numpy(), paired["y"].to_numpy())
    pr_f = round(float(pr), 4)
    sr_f = round(float(sr), 4)
    if abs(sr_f) < 0.10:
        direction: Literal["positive", "negative", "negligible", "unavailable"] = "negligible"
    elif sr_f > 0:
        direction = "positive"
    else:
        direction = "negative"

    return HeatAttributeCorrelationItem(
        attribute_key=attr_key,
        attribute_label=attr_meta["label"],
        attribute_unit=attr_meta["unit"],
        thermal_key=thermal_key,
        thermal_label=therm_meta["label"],
        thermal_unit=therm_meta["unit"],
        pearson_r=pr_f,
        pearson_p=float(f"{float(pp):.3e}"),
        spearman_rho=sr_f,
        spearman_p=float(f"{float(sp):.3e}"),
        sample_size=n,
        total_units_in_scope=total_units,
        coverage_fraction=cov,
        spatial_unit=spatial_unit,
        spatial_support_note=spatial_support_note,
        direction=direction,
    )


@lru_cache(maxsize=2)
def get_heat_attribute_correlations(
    scope: Literal["gba_wards", "metro_unique_viirs_pixels"] = "gba_wards",
) -> HeatAttributeAnalysisResponse:
    """Compute descriptive Pearson and Spearman associations between urban attributes and thermal observations."""
    attr_keys = [
        "building_footprint_coverage_pct",
        "built_up_pct",
        "tree_cover_pct",
        "water_cover_pct",
        "road_length_density_km_per_km2",
        "population_density_per_km2",
    ]
    thermal_keys = [
        "viirs_day_lst_median_c",
        "viirs_night_lst_median_c",
        "landsat_track_b_delta_lst_c",
    ]
    disclaimer = (
        "These correlations represent cross-sectional observational associations across spatial units, "
        "not causal intervention effects. They do not imply that changing a single attribute (e.g., tree cover "
        "or building density) will produce a specific °C temperature reduction."
    )

    if scope == "gba_wards":
        df, _ = _build_ward_attributes_table()
        total_units = int(len(df))
        corrs: list[HeatAttributeCorrelationItem] = []
        for ak in attr_keys:
            for tk in thermal_keys:
                note = (
                    "369 GBA administrative wards (area-weighted H3 r8 attributes vs. Stage 13 VIIRS ward medians; "
                    "small wards may share native ~1 km VIIRS pixels)."
                    if tk.startswith("viirs_")
                    else "369 GBA administrative wards (area-weighted H3 r8 attributes vs. Track B daytime ΔLST)."
                )
                corrs.append(
                    _compute_pair_correlation(
                        df[ak],
                        df[tk],
                        attr_key=ak,
                        thermal_key=tk,
                        total_units=total_units,
                        spatial_unit="gba_ward",
                        spatial_support_note=note,
                    )
                )
        return HeatAttributeAnalysisResponse(
            scope="gba_wards",
            scope_label="Greater Bengaluru Authority (369 Wards)",
            spatial_support_summary=(
                "Computed across 369 GBA municipal wards (~717 km²). Each ward is an administrative aggregation "
                "unit; spatial autocorrelation and shared ~1 km VIIRS pixels in small wards apply."
            ),
            observational_disclaimer=disclaimer,
            correlations=corrs,
        )

    # Metropolitan scope: collapse H3 cells to UNIQUE native VIIRS pixels (`viirs_pixel_id`) for VIIRS targets
    # so multiple H3 cells sharing the same native VIIRS pixel are NEVER treated as independent observations!
    static_lst = pd.read_parquet(
        STATIC_LST_PARQUET,
        columns=[
            "h3_cell_id",
            "building_footprint_coverage_fraction",
            "road_length_density_km_per_km2",
        ],
    )
    static_env = pd.read_parquet(
        STATIC_ENV_PARQUET,
        columns=[
            "h3_cell_id",
            "built_up_fraction",
            "tree_cover_fraction",
            "water_fraction",
            "population_density_per_km2",
        ],
    )
    viirs_h3 = pd.read_parquet(
        VIIRS_H3_PARQUET,
        columns=["h3_index", "viirs_pixel_id", "day_lst_median_c", "night_lst_median_c"],
    ).rename(columns={"h3_index": "h3_cell_id"})

    h3_merged = static_env.merge(static_lst, on="h3_cell_id", how="left").merge(
        viirs_h3, on="h3_cell_id", how="left"
    )
    h3_merged["building_footprint_coverage_pct"] = h3_merged["building_footprint_coverage_fraction"] * 100.0
    h3_merged["built_up_pct"] = h3_merged["built_up_fraction"] * 100.0
    h3_merged["tree_cover_pct"] = h3_merged["tree_cover_fraction"] * 100.0
    h3_merged["water_cover_pct"] = h3_merged["water_fraction"] * 100.0

    # Collapse to unique native VIIRS pixels for VIIRS day/night correlations
    viirs_pixel_df = (
        h3_merged.dropna(subset=["viirs_pixel_id"])
        .groupby("viirs_pixel_id", as_index=False)
        .agg(
            {
                "building_footprint_coverage_pct": "mean",
                "built_up_pct": "mean",
                "tree_cover_pct": "mean",
                "water_cover_pct": "mean",
                "road_length_density_km_per_km2": "mean",
                "population_density_per_km2": "mean",
                "day_lst_median_c": "first",
                "night_lst_median_c": "first",
            }
        )
        .rename(
            columns={
                "day_lst_median_c": "viirs_day_lst_median_c",
                "night_lst_median_c": "viirs_night_lst_median_c",
            }
        )
    )
    total_unique_pixels = int(len(viirs_pixel_df))

    # Track B ΔLST at H3 r8 (4,702 eligible terrestrial cells)
    tb_resp = get_urban_lst_service().get_predictions(
        requested_track="track_b_static_v1", limit=5000
    )
    tb_rows = [
        {
            "h3_cell_id": p.h3_index,
            "landsat_track_b_delta_lst_c": p.predicted_delta_lst_c,
        }
        for p in tb_resp.predictions
        if p.predicted_delta_lst_c is not None
    ]
    tb_df = pd.DataFrame(tb_rows)
    h3_tb = h3_merged.merge(tb_df, on="h3_cell_id", how="inner")
    total_tb_cells = int(len(h3_tb))

    corrs = []
    for ak in attr_keys:
        for tk in ("viirs_day_lst_median_c", "viirs_night_lst_median_c"):
            corrs.append(
                _compute_pair_correlation(
                    viirs_pixel_df[ak],
                    viirs_pixel_df[tk],
                    attr_key=ak,
                    thermal_key=tk,
                    total_units=total_unique_pixels,
                    spatial_unit="unique_viirs_native_pixel",
                    spatial_support_note=(
                        f"Collapsed from 4,752 H3 r8 cells to {total_unique_pixels:,} unique native VIIRS pixels "
                        "(~740 m–1 km) so shared pixels are not double-counted as independent observations."
                    ),
                )
            )
        corrs.append(
            _compute_pair_correlation(
                h3_tb[ak],
                h3_tb["landsat_track_b_delta_lst_c"],
                attr_key=ak,
                thermal_key="landsat_track_b_delta_lst_c",
                total_units=total_tb_cells,
                spatial_unit="h3_r8_eligible_cell",
                spatial_support_note=(
                    f"Computed across {total_tb_cells:,} eligible terrestrial Bengaluru H3 r8 cells "
                    "(Landsat TIRS ~100 m native resampled to 30 m)."
                ),
            )
        )

    return HeatAttributeAnalysisResponse(
        scope="metro_unique_viirs_pixels",
        scope_label="Metropolitan Bengaluru (Unique Native VIIRS Pixels & Eligible H3 Cells)",
        spatial_support_summary=(
            f"VIIRS day/night associations are computed on {total_unique_pixels:,} unique native VIIRS pixels "
            f"(not 4,752 H3 cells) to prevent pseudo-replication; Track B ΔLST associations use {total_tb_cells:,} "
            "eligible terrestrial H3 r8 cells."
        ),
        observational_disclaimer=disclaimer,
        correlations=corrs,
    )
