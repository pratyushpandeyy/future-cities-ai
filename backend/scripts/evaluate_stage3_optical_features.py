"""Stage 3B Evaluation: Baseline Core-8 vs Scene-Matched Landsat Optical Indices.

Evaluates the exact Stage 2C selected Ridge and CatBoost configurations on identical
Buffered Spatial r5 (inductive, 2-ring buffer) and Combined 2025 Spatio-Temporal
splits across controlled optical feature ablations.

Preserves all Stage 2B and Stage 2C artefacts untouched; saves outputs under:
  backend/data/cache/lst/bengaluru/ml/stage3_optical/
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import time
from typing import Any, Sequence

import numpy as np
import pandas as pd

try:
    from app.services.urban_lst_features import (
        CORE_ML_FEATURES,
        PRIMARY_TARGET_COLUMN,
        split_terrestrial_and_water_heavy,
    )
    from app.services.urban_lst_optical import (
        DEFAULT_STAGE3_OPTICAL_ML_DIR,
        OPTICAL_ML_FEATURES,
        atomic_write_text,
    )
    from scripts.train_bengaluru_lst_model import (
        assign_balanced_group_folds,
        compute_inductive_scene_targets,
        compute_regression_metrics,
        compute_spatial_buffer_excluded_cells,
        min_train_to_val_distance_km,
    )
    from scripts.tune_bengaluru_lst_models import (
        DEFAULT_CATBOOST_THREADS,
        build_catboost_from_config,
        build_ridge_from_config,
        summarize_fold_metrics,
    )
except ModuleNotFoundError:
    sys.path.append(str(Path(__file__).resolve().parents[1]))
    from app.services.urban_lst_features import (
        CORE_ML_FEATURES,
        PRIMARY_TARGET_COLUMN,
        split_terrestrial_and_water_heavy,
    )
    from app.services.urban_lst_optical import (
        DEFAULT_STAGE3_OPTICAL_ML_DIR,
        OPTICAL_ML_FEATURES,
        atomic_write_text,
    )
    from scripts.train_bengaluru_lst_model import (
        assign_balanced_group_folds,
        compute_inductive_scene_targets,
        compute_regression_metrics,
        compute_spatial_buffer_excluded_cells,
        min_train_to_val_distance_km,
    )
    from scripts.tune_bengaluru_lst_models import (
        DEFAULT_CATBOOST_THREADS,
        build_catboost_from_config,
        build_ridge_from_config,
        summarize_fold_metrics,
    )


# Exact Stage 2C selected configurations (no re-tuning)
STAGE2C_RIDGE_CONFIG: dict[str, Any] = {
    "alpha": 0.1,
    "fit_intercept": True,
    "scale": True,
    "add_indicator": True,
}
STAGE2C_CATBOOST_CONFIG: dict[str, Any] = {
    "depth": 5,
    "learning_rate": 0.08,
    "iterations": 500,
    "l2_leaf_reg": 10.0,
    "random_strength": 1.0,
    "min_data_in_leaf": 10,
}
STAGE2C_CATBOOST_SELECTED_ITERS = 130


def evaluate_feature_set_buffered_spatial(
    terrestrial_df: pd.DataFrame,
    *,
    features: Sequence[str],
    catboost_iterations: int = STAGE2C_CATBOOST_SELECTED_ITERS,
    thread_count: int = DEFAULT_CATBOOST_THREADS,
) -> dict[str, Any]:
    feat_list = list(features)
    folds = assign_balanced_group_folds(terrestrial_df, group_col="h3_parent_r5", n_splits=5)

    oof_true = np.zeros(len(terrestrial_df), dtype=np.float64)
    oof_preds = {m: np.zeros(len(terrestrial_df), dtype=np.float64) for m in ("zero", "ridge", "catboost")}
    fold_reports: list[dict[str, Any]] = []

    for f in range(5):
        val_mask = folds == f
        val_df = terrestrial_df.loc[val_mask]
        train_df_raw = terrestrial_df.loc[~val_mask]
        val_cells = set(val_df["h3_cell_id"].unique())
        buf_cells = compute_spatial_buffer_excluded_cells(list(val_cells), ring_k=2)
        train_df = train_df_raw.loc[~train_df_raw["h3_cell_id"].isin(buf_cells)]

        y_tr, y_va, _ = compute_inductive_scene_targets(train_df, val_df, raw_lst_col="lst_median_c")

        ridge = build_ridge_from_config(STAGE2C_RIDGE_CONFIG)
        ridge.fit(train_df[feat_list].to_numpy(dtype=np.float64), y_tr)
        p_ridge = ridge.predict(val_df[feat_list].to_numpy(dtype=np.float64))

        cb = build_catboost_from_config(
            STAGE2C_CATBOOST_CONFIG,
            iterations_override=catboost_iterations,
            thread_count=thread_count,
        )
        cb.fit(train_df[feat_list], y_tr)
        p_cb = cb.predict(val_df[feat_list])
        p_zero = np.zeros(len(val_df), dtype=np.float64)

        oof_true[val_mask] = y_va
        oof_preds["zero"][val_mask] = p_zero
        oof_preds["ridge"][val_mask] = p_ridge
        oof_preds["catboost"][val_mask] = p_cb

        fold_reports.append(
            {
                "fold": f,
                "train_rows": int(len(train_df)),
                "val_rows": int(len(val_df)),
                "min_km": min_train_to_val_distance_km(train_df, val_df)["min_km"],
                "metrics": {
                    "zero": compute_regression_metrics(y_va, p_zero, val_df["scene_id"].to_numpy()),
                    "ridge": compute_regression_metrics(y_va, p_ridge, val_df["scene_id"].to_numpy()),
                    "catboost": compute_regression_metrics(y_va, p_cb, val_df["scene_id"].to_numpy()),
                },
            },
        )

    return {
        "features": feat_list,
        "pooled_metrics": {
            m: compute_regression_metrics(oof_true, oof_preds[m], terrestrial_df["scene_id"].to_numpy())
            for m in ("zero", "ridge", "catboost")
        },
        "fold_mean_std": {m: summarize_fold_metrics(fold_reports, m) for m in ("zero", "ridge", "catboost")},
        "folds": fold_reports,
    }


def evaluate_feature_set_combined_2025(
    terrestrial_df: pd.DataFrame,
    *,
    features: Sequence[str],
    catboost_iterations: int = STAGE2C_CATBOOST_SELECTED_ITERS,
    thread_count: int = DEFAULT_CATBOOST_THREADS,
) -> dict[str, Any]:
    feat_list = list(features)
    folds = assign_balanced_group_folds(terrestrial_df, group_col="h3_parent_r5", n_splits=5)
    m25 = terrestrial_df["year"].to_numpy() == 2025

    st_true, st_sids = [], []
    st_preds: dict[str, list[np.ndarray]] = {m: [] for m in ("zero", "ridge", "catboost")}
    fold_reports: list[dict[str, Any]] = []

    for f in range(5):
        val_df = terrestrial_df.loc[m25 & (folds == f)]
        train_df = terrestrial_df.loc[(~m25) & (folds != f)]
        if set(train_df["h3_cell_id"]) & set(val_df["h3_cell_id"]):
            raise AssertionError("Cell leakage in combined 2025 split!")

        y_tr = train_df[PRIMARY_TARGET_COLUMN].to_numpy(dtype=np.float64)
        y_va = val_df[PRIMARY_TARGET_COLUMN].to_numpy(dtype=np.float64)

        ridge = build_ridge_from_config(STAGE2C_RIDGE_CONFIG)
        ridge.fit(train_df[feat_list].to_numpy(dtype=np.float64), y_tr)
        p_ridge = ridge.predict(val_df[feat_list].to_numpy(dtype=np.float64))

        cb = build_catboost_from_config(
            STAGE2C_CATBOOST_CONFIG,
            iterations_override=catboost_iterations,
            thread_count=thread_count,
        )
        cb.fit(train_df[feat_list], y_tr)
        p_cb = cb.predict(val_df[feat_list])
        p_zero = np.zeros(len(val_df), dtype=np.float64)

        st_true.append(y_va)
        st_sids.append(val_df["scene_id"].to_numpy())
        st_preds["zero"].append(p_zero)
        st_preds["ridge"].append(p_ridge)
        st_preds["catboost"].append(p_cb)

        fold_reports.append(
            {
                "fold": f,
                "train_rows": int(len(train_df)),
                "val_rows": int(len(val_df)),
                "metrics": {
                    "zero": compute_regression_metrics(y_va, p_zero, val_df["scene_id"].to_numpy()),
                    "ridge": compute_regression_metrics(y_va, p_ridge, val_df["scene_id"].to_numpy()),
                    "catboost": compute_regression_metrics(y_va, p_cb, val_df["scene_id"].to_numpy()),
                },
            },
        )

    all_y = np.concatenate(st_true)
    all_sids = np.concatenate(st_sids)
    return {
        "features": feat_list,
        "pooled_metrics": {
            m: compute_regression_metrics(all_y, np.concatenate(st_preds[m]), all_sids)
            for m in ("zero", "ridge", "catboost")
        },
        "fold_mean_std": {m: summarize_fold_metrics(fold_reports, m) for m in ("zero", "ridge", "catboost")},
        "folds": fold_reports,
    }


def compute_optical_diagnostics(terrestrial_df: pd.DataFrame) -> dict[str, Any]:
    opt_cols = list(OPTICAL_ML_FEATURES)
    missing = {c: int(terrestrial_df[c].isna().sum()) for c in opt_cols}
    missing_pct = {c: round(100.0 * missing[c] / len(terrestrial_df), 3) for c in opt_cols}

    by_year: dict[str, dict[str, dict[str, float]]] = {}
    for yr, sub in terrestrial_df.groupby("year", sort=True):
        by_year[str(int(yr))] = {
            c: {
                "mean": round(float(sub[c].mean()), 4),
                "std": round(float(sub[c].std()), 4),
                "missing": int(sub[c].isna().sum()),
            }
            for c in opt_cols
        }

    # Check exact NDMI == -NDBI identity on valid rows
    valid_both = terrestrial_df[["ndbi_median", "ndmi_median"]].dropna()
    max_neg_diff = float(np.max(np.abs(valid_both["ndbi_median"] + valid_both["ndmi_median"]))) if len(valid_both) else 0.0

    # Pairwise correlations with target (diagnostic only)
    corr_with_target = {
        c: round(float(terrestrial_df[[c, PRIMARY_TARGET_COLUMN]].dropna().corr().iloc[0, 1]), 4)
        for c in opt_cols
    }
    return {
        "terrestrial_rows": int(len(terrestrial_df)),
        "missing_counts": missing,
        "missing_pct": missing_pct,
        "ndmi_plus_ndbi_max_abs_diff": round(max_neg_diff, 6),
        "pearson_corr_with_delta_lst_median_c": corr_with_target,
        "distribution_by_year": by_year,
    }


def run_stage3_optical_evaluation(
    df: pd.DataFrame,
    *,
    output_dir: Path = DEFAULT_STAGE3_OPTICAL_ML_DIR,
    thread_count: int = DEFAULT_CATBOOST_THREADS,
) -> dict[str, Any]:
    started = time.perf_counter()
    terrestrial_df, _water_df = split_terrestrial_and_water_heavy(df)

    feature_sets: dict[str, tuple[str, ...]] = {
        "baseline_core8": CORE_ML_FEATURES,
        "core8_plus_ndvi": (*CORE_ML_FEATURES, "ndvi_median"),
        "core8_plus_ndbi": (*CORE_ML_FEATURES, "ndbi_median"),
        "core8_plus_mndwi": (*CORE_ML_FEATURES, "mndwi_median"),
        "core8_plus_albedo": (*CORE_ML_FEATURES, "albedo_median"),
        "core8_plus_all_optical": (*CORE_ML_FEATURES, *OPTICAL_ML_FEATURES),
        "optical_only_4": OPTICAL_ML_FEATURES,
    }

    buffered_results: dict[str, Any] = {}
    combined_2025_results: dict[str, Any] = {}

    for name, cols in feature_sets.items():
        buffered_results[name] = evaluate_feature_set_buffered_spatial(
            terrestrial_df,
            features=cols,
            thread_count=thread_count,
        )
        combined_2025_results[name] = evaluate_feature_set_combined_2025(
            terrestrial_df,
            features=cols,
            thread_count=thread_count,
        )

    report = {
        "schema_version": "bengaluru_lst_stage3_optical_eval_v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "runtime_s": round(time.perf_counter() - started, 2),
        "fixed_stage2c_configs": {
            "ridge": STAGE2C_RIDGE_CONFIG,
            "catboost": {**STAGE2C_CATBOOST_CONFIG, "selected_iterations": STAGE2C_CATBOOST_SELECTED_ITERS},
        },
        "optical_diagnostics": compute_optical_diagnostics(terrestrial_df),
        "buffered_spatial_r5": buffered_results,
        "combined_2025_spatio_temporal": combined_2025_results,
    }

    output_dir.mkdir(parents=True, exist_ok=True)
    atomic_write_text(
        output_dir / "stage3_optical_evaluation_report.json",
        json.dumps(report, indent=2),
    )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate Stage 3 scene-matched Landsat optical features.")
    parser.add_argument("--ml-dir", type=Path, default=DEFAULT_STAGE3_OPTICAL_ML_DIR)
    parser.add_argument("--h3-resolution", type=int, default=8)
    parser.add_argument("--threads", type=int, default=DEFAULT_CATBOOST_THREADS)
    args = parser.parse_args(argv)

    parquet_path = args.ml_dir / f"bengaluru_lst_ml_dataset_r{args.h3_resolution}_optical.parquet"
    df = pd.read_parquet(parquet_path)
    report = run_stage3_optical_evaluation(df, output_dir=args.ml_dir, thread_count=args.threads)

    summary = {
        "runtime_s": report["runtime_s"],
        "optical_diagnostics": report["optical_diagnostics"],
        "buffered_spatial_r5_pooled": {
            k: {m: v["pooled_metrics"][m] for m in ("ridge", "catboost")}
            for k, v in report["buffered_spatial_r5"].items()
        },
        "combined_2025_pooled": {
            k: {m: v["pooled_metrics"][m] for m in ("ridge", "catboost")}
            for k, v in report["combined_2025_spatio_temporal"].items()
        },
    }
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
