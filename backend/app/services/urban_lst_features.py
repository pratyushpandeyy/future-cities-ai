"""Bengaluru Landsat LST ML feature dataset builder and schema validator.

Joins per-scene observed Landsat Collection 2 Level-2 daytime surface temperature
anomalies (delta_lst_median_c, delta_lst_mean_c) with Stage 1A ESA WorldCover 2021
zonal fractions and WorldPop 2020 baseline population density by exact h3_cell_id.

Design guarantees:
- Enforces a strict approved feature allowlist and rejects target-derived,
  proxy-derived, coordinate, and identifier columns from model inputs.
- Preserves missing values natively (e.g., single missing WorldPop cell) instead
  of imputing zeros.
- Separates terrestrial training rows (is_terrestrial_baseline_cell == True)
  from water-heavy cells (is_water_heavy == True, out-of-distribution stress test).
- Produces deterministic, cached outputs under backend/data/cache/lst/bengaluru/ml/.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
from typing import Any, Sequence

import h3
import numpy as np
import pandas as pd

from app.models.schemas import UrbanEnvironmentCellFeatures
from app.services.urban_environment import get_urban_environment
from app.services.urban_lst import (
    DEFAULT_LST_CACHE_DIR,
    combined_dataset_path,
)


DEFAULT_ML_CACHE_DIR = DEFAULT_LST_CACHE_DIR / "ml"

PRIMARY_TARGET_COLUMN = "delta_lst_median_c"
SECONDARY_TARGET_COLUMN = "delta_lst_mean_c"
TARGET_COLUMNS: tuple[str, ...] = (PRIMARY_TARGET_COLUMN, SECONDARY_TARGET_COLUMN)

# Approved 8-feature core model allowlist.
CORE_ML_FEATURES: tuple[str, ...] = (
    "tree_cover_fraction",
    "built_up_fraction",
    "cropland_fraction",
    "grassland_fraction",
    "shrubland_fraction",
    "bare_land_fraction",
    "water_fraction",
    "log1p_population_density_per_km2",
)

# Controlled ablation feature sets (never automatically merged into core).
ABLATION_ENTROPY_FEATURES: tuple[str, ...] = (
    *CORE_ML_FEATURES,
    "land_cover_entropy",
)
ABLATION_DOY_FEATURES: tuple[str, ...] = (
    *CORE_ML_FEATURES,
    "day_of_year_sin",
    "day_of_year_cos",
)

ALL_APPROVED_FEATURE_COLUMNS: frozenset[str] = frozenset(
    (*CORE_ML_FEATURES, "land_cover_entropy", "day_of_year_sin", "day_of_year_cos")
)

# Metadata & grouping columns preserved alongside features but forbidden as model inputs.
METADATA_COLUMNS: tuple[str, ...] = (
    "scene_id",
    "h3_cell_id",
    "h3_resolution",
    "h3_parent_r5",
    "h3_parent_r6",
    "acquisition_date",
    "year",
    "month",
    "day_of_year",
    "platform",
    "centroid_latitude",
    "centroid_longitude",
    "dominant_land_cover",
    "is_water_heavy",
    "is_terrestrial_baseline_cell",
    "valid_pixel_count",
    "total_pixel_count",
    "valid_pixel_fraction",
    "approx_native_100m_footprint_count",
    "lst_mean_c",
    "lst_median_c",
    "lst_std_c",
    "scene_terrestrial_mean_baseline_c",
    "scene_terrestrial_median_baseline_c",
    "raw_population_density_per_km2",
)

# Explicitly forbidden model input columns (target leakage, redundant proxies, spatial/temporal IDs).
FORBIDDEN_FEATURE_COLUMNS: frozenset[str] = frozenset(
    {
        # Target & LST-derived fields
        "delta_lst_median_c",
        "delta_lst_mean_c",
        "lst_mean_c",
        "lst_median_c",
        "lst_std_c",
        "st_b10_dn_mean",
        "st_b10_dn_median",
        "scene_terrestrial_mean_baseline_c",
        "scene_terrestrial_median_baseline_c",
        "valid_pixel_count",
        "total_pixel_count",
        "valid_pixel_fraction",
        "approx_native_100m_footprint_count",
        "scene_cloud_cover_pct",
        # Excluded land-cover aggregates & hand-crafted vulnerability proxies
        "green_cover_fraction",
        "other_land_cover_fraction",
        "imperviousness_proxy",
        "green_buffer_score",
        "urban_heat_retention_proxy",
        "dominant_land_cover",
        "worldcover_water_fraction",
        # Spatial/temporal identifiers & coordinates
        "centroid_latitude",
        "centroid_longitude",
        "latitude",
        "longitude",
        "h3_cell_id",
        "h3_parent_r5",
        "h3_parent_r6",
        "h3_resolution",
        "scene_id",
        "acquisition_date",
        "acquisition_datetime",
        "year",
        "month",
        "day_of_year",
        "platform",
        "wrs_path",
        "wrs_row",
        "is_water_heavy",
        "is_terrestrial_baseline_cell",
    }
)


def validate_feature_columns(feature_columns: Sequence[str]) -> tuple[str, ...]:
    """Validate that every requested model input column is explicitly approved."""
    if not feature_columns:
        raise ValueError("Feature column list must not be empty.")

    seen: set[str] = set()
    validated: list[str] = []
    for col in feature_columns:
        if col in seen:
            raise ValueError(f"Duplicate feature column requested: {col!r}")
        if col in FORBIDDEN_FEATURE_COLUMNS:
            raise ValueError(
                f"Forbidden column {col!r} cannot be used as a model input feature "
                "(target-derived, proxy, coordinate, or identifier leakage risk)."
            )
        if col not in ALL_APPROVED_FEATURE_COLUMNS:
            raise ValueError(
                f"Unapproved feature column {col!r}. Approved features: "
                f"{sorted(ALL_APPROVED_FEATURE_COLUMNS)}"
            )
        seen.add(col)
        validated.append(col)
    return tuple(validated)


def extract_numeric_feature(feature_obj: Any) -> float:
    if feature_obj is None or getattr(feature_obj, "unavailable", False):
        return float("nan")
    val = getattr(feature_obj, "value", None)
    if val is None:
        return float("nan")
    return float(val)


def extract_string_feature(feature_obj: Any) -> str:
    if feature_obj is None or getattr(feature_obj, "unavailable", False):
        return "unavailable"
    val = getattr(feature_obj, "value", None)
    return str(val) if val is not None else "unavailable"


def compute_day_of_year_cyclical(acquisition_date: str) -> tuple[int, float, float]:
    dt = datetime.strptime(acquisition_date, "%Y-%m-%d")
    doy = dt.timetuple().tm_yday
    angle = (2.0 * math.pi * float(doy)) / 365.25
    return doy, round(math.sin(angle), 6), round(math.cos(angle), 6)


def ml_dataset_path(ml_cache_dir: Path, h3_resolution: int = 8) -> Path:
    return ml_cache_dir / f"bengaluru_lst_ml_dataset_r{h3_resolution}.parquet"


def ml_manifest_path(ml_cache_dir: Path, h3_resolution: int = 8) -> Path:
    return ml_cache_dir / f"bengaluru_lst_ml_dataset_r{h3_resolution}_manifest.json"


def split_terrestrial_and_water_heavy(
    df: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Strictly separate terrestrial modeling rows from water-heavy OOD rows."""
    terrestrial = df[df["is_terrestrial_baseline_cell"] == True].copy()  # noqa: E712
    water_heavy = df[df["is_water_heavy"] == True].copy()  # noqa: E712
    return terrestrial.reset_index(drop=True), water_heavy.reset_index(drop=True)


def build_bengaluru_lst_feature_dataset(
    *,
    lst_jsonl_path: Path | None = None,
    ml_cache_dir: Path = DEFAULT_ML_CACHE_DIR,
    h3_resolution: int = 8,
    env_features_by_cell: dict[str, UrbanEnvironmentCellFeatures] | None = None,
    write_cache: bool = True,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Build deterministic joined (scene_id, h3_cell_id) ML dataset and manifest."""
    source_jsonl = lst_jsonl_path or combined_dataset_path(
        DEFAULT_LST_CACHE_DIR,
        h3_resolution,
    )
    if not source_jsonl.is_file():
        raise FileNotFoundError(f"Consolidated Landsat JSONL not found: {source_jsonl}")

    raw_rows: list[dict[str, Any]] = []
    seen_pairs: set[tuple[str, str]] = set()
    with source_jsonl.open("r", encoding="utf-8") as fh:
        for line_no, line in enumerate(fh, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            rec = json.loads(stripped)
            scene_id = str(rec.get("scene_id") or "").strip()
            cell_id = str(rec.get("h3_cell_id") or "").strip()
            if not scene_id or not cell_id:
                raise ValueError(
                    f"Line {line_no} in {source_jsonl} is missing scene_id or h3_cell_id."
                )
            pair = (scene_id, cell_id)
            if pair in seen_pairs:
                raise ValueError(
                    f"Duplicate (scene_id, h3_cell_id) pair detected: {pair}"
                )
            seen_pairs.add(pair)
            raw_rows.append(rec)

    if not raw_rows:
        raise ValueError(f"No observations found in {source_jsonl}.")

    if env_features_by_cell is None:
        env_resp = get_urban_environment("Bengaluru", resolution=h3_resolution)
        if not env_resp.supported or not env_resp.cell_features:
            raise RuntimeError("Bengaluru urban environment features are unavailable.")
        env_lookup = {feat.h3_cell_id: feat for feat in env_resp.cell_features}
    else:
        env_lookup = dict(env_features_by_cell)

    unique_lst_cells = {str(r["h3_cell_id"]) for r in raw_rows}
    missing_env_cells = sorted(unique_lst_cells - set(env_lookup.keys()))
    if missing_env_cells:
        raise ValueError(
            f"{len(missing_env_cells)} Landsat H3 cell(s) missing from urban_environment "
            f"join (first 5: {missing_env_cells[:5]})."
        )

    # Pre-extract per-cell static features & H3 parent groups once per unique cell.
    cell_feature_cache: dict[str, dict[str, Any]] = {}
    for cid in sorted(unique_lst_cells):
        env_feat = env_lookup[cid]
        raw_pop = extract_numeric_feature(env_feat.population_density_per_km2)
        log1p_pop = (
            math.log1p(raw_pop)
            if not math.isnan(raw_pop) and raw_pop >= 0.0
            else float("nan")
        )
        cell_feature_cache[cid] = {
            "h3_parent_r5": h3.cell_to_parent(cid, 5),
            "h3_parent_r6": h3.cell_to_parent(cid, 6),
            "tree_cover_fraction": extract_numeric_feature(env_feat.tree_cover_fraction),
            "built_up_fraction": extract_numeric_feature(env_feat.built_up_fraction),
            "cropland_fraction": extract_numeric_feature(env_feat.cropland_fraction),
            "grassland_fraction": extract_numeric_feature(env_feat.grassland_fraction),
            "shrubland_fraction": extract_numeric_feature(env_feat.shrubland_fraction),
            "bare_land_fraction": extract_numeric_feature(env_feat.bare_land_fraction),
            "water_fraction": extract_numeric_feature(env_feat.water_fraction),
            "land_cover_entropy": extract_numeric_feature(env_feat.land_cover_entropy),
            "raw_population_density_per_km2": raw_pop,
            "log1p_population_density_per_km2": log1p_pop,
            "dominant_land_cover": extract_string_feature(env_feat.dominant_land_cover),
        }

    joined_records: list[dict[str, Any]] = []
    for rec in raw_rows:
        cid = str(rec["h3_cell_id"])
        adate = str(rec["acquisition_date"])
        doy, doy_sin, doy_cos = compute_day_of_year_cyclical(adate)
        cfeat = cell_feature_cache[cid]

        joined_records.append(
            {
                # Identifiers & grouping metadata
                "scene_id": str(rec["scene_id"]),
                "h3_cell_id": cid,
                "h3_resolution": int(rec["h3_resolution"]),
                "h3_parent_r5": cfeat["h3_parent_r5"],
                "h3_parent_r6": cfeat["h3_parent_r6"],
                "acquisition_date": adate,
                "year": int(rec["year"]),
                "month": int(rec["month"]),
                "day_of_year": doy,
                "platform": str(rec["platform"]),
                "centroid_latitude": float(rec["centroid_latitude"]),
                "centroid_longitude": float(rec["centroid_longitude"]),
                "dominant_land_cover": cfeat["dominant_land_cover"],
                "is_water_heavy": bool(rec["is_water_heavy"]),
                "is_terrestrial_baseline_cell": bool(rec["is_terrestrial_baseline_cell"]),
                "valid_pixel_count": int(rec["valid_pixel_count"]),
                "total_pixel_count": int(rec["total_pixel_count"]),
                "valid_pixel_fraction": float(rec["valid_pixel_fraction"]),
                "approx_native_100m_footprint_count": float(
                    rec["approx_native_100m_footprint_count"]
                ),
                # Raw LST & scene baselines (strictly metadata; forbidden as model inputs)
                "lst_mean_c": float(rec["lst_mean_c"]),
                "lst_median_c": float(rec["lst_median_c"]),
                "lst_std_c": float(rec["lst_std_c"]),
                "scene_terrestrial_mean_baseline_c": float(
                    rec["scene_terrestrial_mean_baseline_c"]
                ),
                "scene_terrestrial_median_baseline_c": float(
                    rec["scene_terrestrial_median_baseline_c"]
                ),
                "raw_population_density_per_km2": cfeat["raw_population_density_per_km2"],
                # Targets
                PRIMARY_TARGET_COLUMN: float(rec[PRIMARY_TARGET_COLUMN]),
                SECONDARY_TARGET_COLUMN: float(rec[SECONDARY_TARGET_COLUMN]),
                # Approved core features (8) + controlled ablation features (3)
                "tree_cover_fraction": cfeat["tree_cover_fraction"],
                "built_up_fraction": cfeat["built_up_fraction"],
                "cropland_fraction": cfeat["cropland_fraction"],
                "grassland_fraction": cfeat["grassland_fraction"],
                "shrubland_fraction": cfeat["shrubland_fraction"],
                "bare_land_fraction": cfeat["bare_land_fraction"],
                "water_fraction": cfeat["water_fraction"],
                "log1p_population_density_per_km2": cfeat[
                    "log1p_population_density_per_km2"
                ],
                "land_cover_entropy": cfeat["land_cover_entropy"],
                "day_of_year_sin": doy_sin,
                "day_of_year_cos": doy_cos,
            },
        )

    df = pd.DataFrame(joined_records)
    df = df.sort_values(
        by=["acquisition_date", "scene_id", "h3_cell_id"],
        ascending=True,
        kind="mergesort",
    ).reset_index(drop=True)

    # Validate core & ablation allowlists explicitly at build time.
    validate_feature_columns(CORE_ML_FEATURES)
    validate_feature_columns(ABLATION_ENTROPY_FEATURES)
    validate_feature_columns(ABLATION_DOY_FEATURES)

    terrestrial_df, water_heavy_df = split_terrestrial_and_water_heavy(df)
    missing_by_feature = {
        col: int(df[col].isna().sum()) for col in sorted(ALL_APPROVED_FEATURE_COLUMNS)
    }

    manifest: dict[str, Any] = {
        "schema_version": "bengaluru_lst_ml_features_v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_lst_jsonl": str(source_jsonl),
        "dataset_parquet": str(ml_dataset_path(ml_cache_dir, h3_resolution)),
        "row_counts": {
            "total_rows": int(len(df)),
            "terrestrial_rows": int(len(terrestrial_df)),
            "water_heavy_rows": int(len(water_heavy_df)),
            "unique_h3_cells": int(df["h3_cell_id"].nunique()),
            "unique_terrestrial_cells": int(terrestrial_df["h3_cell_id"].nunique()),
            "unique_water_heavy_cells": int(water_heavy_df["h3_cell_id"].nunique()),
            "unique_scenes": int(df["scene_id"].nunique()),
            "unique_h3_parent_r5": int(df["h3_parent_r5"].nunique()),
            "unique_h3_parent_r6": int(df["h3_parent_r6"].nunique()),
        },
        "targets": {
            "primary": PRIMARY_TARGET_COLUMN,
            "secondary": SECONDARY_TARGET_COLUMN,
            "definition": (
                "Scene-relative daytime radiometric Land Surface Temperature anomaly (deg C) "
                "relative to the Bengaluru terrestrial median baseline. NOT 2m air temperature, "
                "NOT UTCI, and NOT a future climate forecast."
            ),
        },
        "feature_sets": {
            "core_8": list(CORE_ML_FEATURES),
            "ablation_entropy": list(ABLATION_ENTROPY_FEATURES),
            "ablation_doy": list(ABLATION_DOY_FEATURES),
        },
        "missing_values_by_feature": missing_by_feature,
        "temporal_mismatch_disclosure": (
            "Static ESA WorldCover 2021 (10m) and WorldPop 2020 (~100m) features are joined "
            "against 2021-2025 Landsat scenes. Peripheral land conversion between 2021 and 2025 "
            "is not captured in static features."
        ),
    }

    if write_cache:
        ml_cache_dir.mkdir(parents=True, exist_ok=True)
        out_parquet = ml_dataset_path(ml_cache_dir, h3_resolution)
        tmp_parquet = out_parquet.with_suffix(".parquet.tmp")
        df.to_parquet(tmp_parquet, index=False)
        os.replace(tmp_parquet, out_parquet)

        out_manifest = ml_manifest_path(ml_cache_dir, h3_resolution)
        tmp_manifest = out_manifest.with_suffix(".json.tmp")
        tmp_manifest.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        os.replace(tmp_manifest, out_manifest)

    return df, manifest


def load_bengaluru_lst_feature_dataset(
    *,
    ml_cache_dir: Path = DEFAULT_ML_CACHE_DIR,
    h3_resolution: int = 8,
) -> pd.DataFrame:
    parquet_path = ml_dataset_path(ml_cache_dir, h3_resolution)
    if not parquet_path.is_file():
        raise FileNotFoundError(
            f"Cached ML feature dataset not found at {parquet_path}. "
            "Run prepare_bengaluru_lst_features.py first."
        )
    return pd.read_parquet(parquet_path)
