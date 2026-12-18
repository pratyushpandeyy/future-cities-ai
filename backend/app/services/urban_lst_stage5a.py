"""Stage 5A feature engineering: scene-relative optical anomalies & H3 1-ring context.

Provides:
1. Fold-safe inductive scene-relative optical anomaly computation:
     delta_X = X - ref_median(X | scene_id)
   where `ref_median` is computed strictly from training-fold terrestrial cells
   (`is_terrestrial_baseline_cell == True`), matching the inductive ΔLST target
   construction. Never uses validation-fold feature values or any LST targets.
   Unseen validation scenes (e.g., 2025 in Combined 2025 spatio-temporal validation)
   are handled explicitly via:
     - `train_global_fallback` (strict default: falls back to training-fold pooled
       terrestrial median; zero 2025 information used anywhere).
     - `non_val_scene_reference` (clearly labeled nowcasting-deployment diagnostic:
       training still uses strictly 2021-2024 training-fold medians, while unseen
       validation scenes use the optical median of non-validation terrestrial cells
       from that overpass, enforced to have zero H3 cell overlap with validation).

2. Exact H3 r8 1-ring neighbourhood context (`h3.grid_ring(cell, 1)` by default,
   excluding the focal cell; optional `include_focal=True` via `h3.grid_disk`):
   - WorldCover 1-ring means: tree cover, built-up, water, green cover
     (`tree + grassland + shrubland + cropland`).
   - Optical 1-ring means: NDVI, NDBI, MNDWI, Albedo — strictly grouped by `scene_id`
     so observations from different acquisition dates are never mixed.
   - Missing or out-of-boundary neighbours are excluded (never treated as 0.0), and
     valid neighbour counts (`nbr1_wc_valid_count`, `nbr1_opt_valid_count`) are tracked.
   - Zero LST targets ever enter any neighbourhood feature.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any, Sequence

import h3
import numpy as np
import pandas as pd

from app.services.urban_lst import DEFAULT_LST_CACHE_DIR
from app.services.urban_lst_optical import (
    DEFAULT_STAGE3_OPTICAL_ML_DIR,
    OPTICAL_ML_FEATURES,
    atomic_write_text,
)

DEFAULT_STAGE5A_ML_DIR = DEFAULT_LST_CACHE_DIR / "ml" / "stage5a_context"

SCENE_REL_OPTICAL_FEATURES: tuple[str, ...] = (
    "delta_ndvi",
    "delta_ndbi",
    "delta_mndwi",
    "delta_albedo",
)

SCENE_REF_OPTICAL_COLUMNS: tuple[str, ...] = (
    "scene_ref_ndvi",
    "scene_ref_ndbi",
    "scene_ref_mndwi",
    "scene_ref_albedo",
)

OPTICAL_TO_DELTA_NAME: dict[str, str] = {
    "ndvi_median": "delta_ndvi",
    "ndbi_median": "delta_ndbi",
    "mndwi_median": "delta_mndwi",
    "albedo_median": "delta_albedo",
}

OPTICAL_TO_REF_NAME: dict[str, str] = {
    "ndvi_median": "scene_ref_ndvi",
    "ndbi_median": "scene_ref_ndbi",
    "mndwi_median": "scene_ref_mndwi",
    "albedo_median": "scene_ref_albedo",
}

NBR1_WORLDCOVER_FEATURES: tuple[str, ...] = (
    "nbr1_tree_cover_fraction",
    "nbr1_built_up_fraction",
    "nbr1_water_fraction",
    "nbr1_green_cover_fraction",
)

NBR1_OPTICAL_FEATURES: tuple[str, ...] = (
    "nbr1_ndvi_median",
    "nbr1_ndbi_median",
    "nbr1_mndwi_median",
    "nbr1_albedo_median",
)


def _get_h3_neighbors(cell_id: str, *, include_focal: bool = False) -> list[str]:
    if include_focal:
        return list(h3.grid_disk(cell_id, 1))
    return list(h3.grid_ring(cell_id, 1))


def compute_h3_worldcover_neighborhood_features(
    df: pd.DataFrame,
    *,
    include_focal: bool = False,
) -> pd.DataFrame:
    """Compute static H3 r8 1-ring WorldCover neighbourhood averages per unique h3_cell_id.

    Missing or out-of-boundary neighbours are omitted (never zero-filled).
    Returns a DataFrame indexed by unique `h3_cell_id`.
    """
    required = [
        "h3_cell_id",
        "tree_cover_fraction",
        "built_up_fraction",
        "water_fraction",
        "grassland_fraction",
        "shrubland_fraction",
        "cropland_fraction",
    ]
    missing_cols = [c for c in required if c not in df.columns]
    if missing_cols:
        raise ValueError(f"Missing required WorldCover columns: {missing_cols}")

    cell_df = df[required].drop_duplicates(subset=["h3_cell_id"]).copy()
    # Match Stage 1A green_cover_fraction = tree + grassland + shrubland + cropland
    cell_df["green_cover_sum"] = (
        cell_df["tree_cover_fraction"]
        + cell_df["grassland_fraction"]
        + cell_df["shrubland_fraction"]
        + cell_df["cropland_fraction"]
    )

    lookup: dict[str, tuple[float, float, float, float]] = {}
    for row in cell_df.itertuples(index=False):
        lookup[str(row.h3_cell_id)] = (
            float(row.tree_cover_fraction),
            float(row.built_up_fraction),
            float(row.water_fraction),
            float(row.green_cover_sum),
        )

    out_rows: list[dict[str, Any]] = []
    for cid in cell_df["h3_cell_id"].astype(str).tolist():
        nbrs = _get_h3_neighbors(cid, include_focal=include_focal)
        vals = [lookup[n] for n in nbrs if n in lookup]
        if not vals:
            out_rows.append(
                {
                    "h3_cell_id": cid,
                    "nbr1_tree_cover_fraction": np.nan,
                    "nbr1_built_up_fraction": np.nan,
                    "nbr1_water_fraction": np.nan,
                    "nbr1_green_cover_fraction": np.nan,
                    "nbr1_wc_valid_count": 0,
                },
            )
            continue
        arr = np.asarray(vals, dtype=np.float64)
        valid_rows = np.all(np.isfinite(arr), axis=1)
        arr_valid = arr[valid_rows]
        cnt = int(len(arr_valid))
        if cnt == 0:
            out_rows.append(
                {
                    "h3_cell_id": cid,
                    "nbr1_tree_cover_fraction": np.nan,
                    "nbr1_built_up_fraction": np.nan,
                    "nbr1_water_fraction": np.nan,
                    "nbr1_green_cover_fraction": np.nan,
                    "nbr1_wc_valid_count": 0,
                },
            )
        else:
            means = np.mean(arr_valid, axis=0)
            out_rows.append(
                {
                    "h3_cell_id": cid,
                    "nbr1_tree_cover_fraction": round(float(means[0]), 6),
                    "nbr1_built_up_fraction": round(float(means[1]), 6),
                    "nbr1_water_fraction": round(float(means[2]), 6),
                    "nbr1_green_cover_fraction": round(float(means[3]), 6),
                    "nbr1_wc_valid_count": cnt,
                },
            )

    return pd.DataFrame(out_rows)


def compute_h3_optical_neighborhood_features(
    df: pd.DataFrame,
    *,
    optical_cols: Sequence[str] = OPTICAL_ML_FEATURES,
    include_focal: bool = False,
) -> pd.DataFrame:
    """Compute scene-specific H3 r8 1-ring optical neighbourhood averages.

    Strictly grouped by `scene_id` so observations from different acquisition dates
    are never mixed. Missing or out-of-boundary neighbours are omitted (never zero-filled).
    Returns a DataFrame keyed by (`scene_id`, `h3_cell_id`).
    """
    opt_list = list(optical_cols)
    required = ["scene_id", "h3_cell_id", *opt_list]
    missing_cols = [c for c in required if c not in df.columns]
    if missing_cols:
        raise ValueError(f"Missing required optical columns: {missing_cols}")

    # Pre-compute H3 1-ring adjacency once across all unique cells
    unique_cells = df["h3_cell_id"].astype(str).unique().tolist()
    nbr_map: dict[str, list[str]] = {
        cid: _get_h3_neighbors(cid, include_focal=include_focal) for cid in unique_cells
    }

    out_rows: list[dict[str, Any]] = []
    for scene_id, sub in df[required].groupby("scene_id", sort=True):
        cids = sub["h3_cell_id"].astype(str).tolist()
        mat = sub[opt_list].to_numpy(dtype=np.float64)
        scene_lookup: dict[str, np.ndarray] = {
            cid: mat[i] for i, cid in enumerate(cids)
        }

        for cid in cids:
            nbr_vals = [
                scene_lookup[n]
                for n in nbr_map[cid]
                if n in scene_lookup and np.all(np.isfinite(scene_lookup[n]))
            ]
            cnt = len(nbr_vals)
            rec: dict[str, Any] = {
                "scene_id": str(scene_id),
                "h3_cell_id": cid,
                "nbr1_opt_valid_count": cnt,
            }
            if cnt == 0:
                for c in opt_list:
                    rec[f"nbr1_{c}"] = np.nan
            else:
                means = np.mean(np.vstack(nbr_vals), axis=0)
                for c, val in zip(opt_list, means):
                    rec[f"nbr1_{c}"] = round(float(val), 6)
            out_rows.append(rec)

    return pd.DataFrame(out_rows)


def compute_inductive_scene_optical_anomalies(
    train_df: pd.DataFrame,
    val_df: pd.DataFrame,
    *,
    optical_cols: Sequence[str] = OPTICAL_ML_FEATURES,
    unseen_scene_mode: str = "train_global_fallback",
    reference_pool_df: pd.DataFrame | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    """Compute fold-safe scene-relative optical deviations (`delta_*`) and references (`scene_ref_*`).

    Reference population:
    - Strictly terrestrial rows (`is_terrestrial_baseline_cell == True`, if present)
      from `train_df` ONLY. Never uses `val_df` or any LST target.
    - For `train_df`, each row subtracts its scene's training-fold terrestrial median.
    - For `val_df`:
      - Seen `scene_id` (present in `train_df`): subtracts the exact same training-derived
        per-scene median (`ref_train[scene_id]`).
      - Unseen `scene_id` (e.g., 2025 scenes in Combined 2025):
        * `unseen_scene_mode == "train_global_fallback"` (strict default):
          Falls back to the pooled training-fold terrestrial median across all training
          scenes (zero 2025 data used anywhere).
        * `unseen_scene_mode == "non_val_scene_reference"` (deployment nowcasting diagnostic):
          Uses per-scene terrestrial medians from `reference_pool_df` for unseen validation
          scenes ONLY, enforcing zero H3 cell overlap between `reference_pool_df` and `val_df`.
          Training rows still strictly use `train_df` medians only.
    """
    if unseen_scene_mode not in ("train_global_fallback", "non_val_scene_reference"):
        raise ValueError(f"Unsupported unseen_scene_mode: {unseen_scene_mode}")

    opt_list = list(optical_cols)
    if "is_terrestrial_baseline_cell" in train_df.columns:
        tr_ref_src = train_df.loc[train_df["is_terrestrial_baseline_cell"].astype(bool)]
    else:
        tr_ref_src = train_df
    if len(tr_ref_src) == 0:
        raise ValueError("Training fold contains zero terrestrial reference rows.")

    # Optional non-validation reference pool for deployment nowcasting diagnostic
    deploy_ref_by_col: dict[str, dict[str, float]] = {}
    if unseen_scene_mode == "non_val_scene_reference":
        if reference_pool_df is None:
            raise ValueError("reference_pool_df is required when unseen_scene_mode='non_val_scene_reference'.")
        overlap = set(reference_pool_df["h3_cell_id"].astype(str)) & set(val_df["h3_cell_id"].astype(str))
        if overlap:
            raise AssertionError(
                f"Leakage guard violated: reference_pool_df overlaps {len(overlap)} validation H3 cells."
            )
        if "is_terrestrial_baseline_cell" in reference_pool_df.columns:
            pool_terr = reference_pool_df.loc[reference_pool_df["is_terrestrial_baseline_cell"].astype(bool)]
        else:
            pool_terr = reference_pool_df
        for col in opt_list:
            deploy_ref_by_col[col] = (
                pool_terr.groupby("scene_id", sort=True)[col].median().to_dict()
            )

    tr_out = pd.DataFrame(index=train_df.index)
    va_out = pd.DataFrame(index=val_df.index)
    diagnostics: dict[str, Any] = {
        "unseen_scene_mode": unseen_scene_mode,
        "train_scene_count": int(tr_ref_src["scene_id"].nunique()),
        "val_scene_count": int(val_df["scene_id"].nunique()),
        "unseen_val_scenes": sorted(set(val_df["scene_id"].astype(str)) - set(tr_ref_src["scene_id"].astype(str))),
        "global_train_fallback_medians": {},
        "unseen_fallback_rows": 0,
    }

    tr_sids = train_df["scene_id"].astype(str)
    va_sids = val_df["scene_id"].astype(str)

    for col in opt_list:
        delta_col = OPTICAL_TO_DELTA_NAME.get(col, f"delta_{col}")
        ref_col = OPTICAL_TO_REF_NAME.get(col, f"scene_ref_{col}")

        scene_medians = {
            str(k): float(v)
            for k, v in tr_ref_src.groupby("scene_id", sort=True)[col].median().items()
            if pd.notna(v)
        }
        global_median = float(tr_ref_src[col].median())
        diagnostics["global_train_fallback_medians"][col] = round(global_median, 6)

        tr_refs = tr_sids.map(scene_medians).to_numpy(dtype=np.float64)
        tr_missing = ~np.isfinite(tr_refs)
        if tr_missing.any():
            tr_refs = np.where(tr_missing, global_median, tr_refs)

        if unseen_scene_mode == "train_global_fallback":
            va_refs = va_sids.map(scene_medians).to_numpy(dtype=np.float64)
            va_missing = ~np.isfinite(va_refs)
            diagnostics["unseen_fallback_rows"] = int(va_missing.sum())
            va_refs = np.where(va_missing, global_median, va_refs)
        else:
            combined_map = dict(deploy_ref_by_col[col])
            combined_map.update(scene_medians)  # train_df medians always take precedence for seen scenes
            va_refs = va_sids.map(combined_map).to_numpy(dtype=np.float64)
            va_missing = ~np.isfinite(va_refs)
            diagnostics["unseen_fallback_rows"] = int(va_missing.sum())
            va_refs = np.where(va_missing, global_median, va_refs)

        tr_vals = train_df[col].to_numpy(dtype=np.float64)
        va_vals = val_df[col].to_numpy(dtype=np.float64)

        tr_out[ref_col] = tr_refs
        tr_out[delta_col] = tr_vals - tr_refs
        va_out[ref_col] = va_refs
        va_out[delta_col] = va_vals - va_refs

    return tr_out, va_out, diagnostics


def build_stage5a_dataset(
    *,
    stage3_parquet: Path = DEFAULT_STAGE3_OPTICAL_ML_DIR / "bengaluru_lst_ml_dataset_r8_optical.parquet",
    output_dir: Path = DEFAULT_STAGE5A_ML_DIR,
    include_focal: bool = False,
) -> dict[str, Any]:
    """Build separate Stage 5A Parquet with H3 1-ring WorldCover & Optical context features.

    Note: Scene-relative optical anomalies (`delta_*`) are intentionally NOT precomputed
    globally in this file so they are always fit strictly inside each validation fold.
    """
    stage3_parquet = Path(stage3_parquet)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    if not stage3_parquet.exists():
        raise FileNotFoundError(f"Stage 3 optical Parquet not found: {stage3_parquet}")

    base_df = pd.read_parquet(stage3_parquet)
    wc_nbr = compute_h3_worldcover_neighborhood_features(base_df, include_focal=include_focal)
    opt_nbr = compute_h3_optical_neighborhood_features(base_df, include_focal=include_focal)

    merged = base_df.merge(wc_nbr, on="h3_cell_id", how="left", validate="many_to_one")
    merged = merged.merge(opt_nbr, on=["scene_id", "h3_cell_id"], how="left", validate="one_to_one")

    if len(merged) != len(base_df):
        raise AssertionError(f"Row count mismatch after Stage 5A join: {len(merged)} != {len(base_df)}")
    if merged.duplicated(subset=["scene_id", "h3_cell_id"]).any():
        raise AssertionError("Duplicate (scene_id, h3_cell_id) detected after Stage 5A join.")

    suffix = "_incl_focal" if include_focal else ""
    out_parquet = output_dir / f"bengaluru_lst_ml_dataset_r8_stage5a{suffix}.parquet"
    tmp_parquet = out_parquet.with_suffix(".parquet.tmp")
    merged.to_parquet(tmp_parquet, index=False)
    os.replace(tmp_parquet, out_parquet)

    all_nbr_cols = [*NBR1_WORLDCOVER_FEATURES, *NBR1_OPTICAL_FEATURES]
    missing_counts = {c: int(merged[c].isna().sum()) for c in all_nbr_cols}
    boundary_wc = int((merged["nbr1_wc_valid_count"] < (7 if include_focal else 6)).sum())
    boundary_opt = int((merged["nbr1_opt_valid_count"] < (7 if include_focal else 6)).sum())

    manifest = {
        "schema_version": "bengaluru_lst_ml_stage5a_context_v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_stage3_parquet": str(stage3_parquet),
        "include_focal": bool(include_focal),
        "total_rows": int(len(merged)),
        "unique_h3_cells": int(merged["h3_cell_id"].nunique()),
        "unique_scenes": int(merged["scene_id"].nunique()),
        "nbr1_worldcover_features": list(NBR1_WORLDCOVER_FEATURES),
        "nbr1_optical_features": list(NBR1_OPTICAL_FEATURES),
        "missing_values_by_feature": missing_counts,
        "rows_with_partial_wc_ring": boundary_wc,
        "rows_with_partial_opt_ring": boundary_opt,
        "wc_valid_neighbor_count_min_max": [
            int(merged["nbr1_wc_valid_count"].min()),
            int(merged["nbr1_wc_valid_count"].max()),
        ],
        "opt_valid_neighbor_count_min_max": [
            int(merged["nbr1_opt_valid_count"].min()),
            int(merged["nbr1_opt_valid_count"].max()),
        ],
        "scene_relative_note": (
            "Scene-relative optical anomalies (delta_ndvi, delta_ndbi, delta_mndwi, delta_albedo) "
            "are intentionally computed strictly inside each training/validation fold rather than "
            "precomputed globally, preventing any validation-fold leakage."
        ),
        "dataset_parquet": str(out_parquet),
    }
    atomic_write_text(
        output_dir / f"stage5a_dataset_manifest{suffix}.json",
        json.dumps(manifest, indent=2) + "\n",
    )
    return manifest
