"""Stage 5A Evaluation: Scene-Relative Optical Anomalies & H3 1-Ring Neighbourhood Context.

Evaluates the exact fixed global Stage 2C/Stage 3 Ridge and CatBoost configurations
(no hyperparameter re-tuning) on identical Buffered Spatial r5 (inductive, 2-ring buffer)
and Combined 2025 Spatio-Temporal splits across controlled feature sets:

Primary leakage-strict comparisons:
  1. stage3_baseline                      (12: Core 8 + Optical 4)
  2. stage3_plus_scene_rel_strict         (16: Core 8 + Optical 4 + fold-inductive delta_optical 4)
  3. core8_plus_scene_rel_only_strict     (12: Core 8 + fold-inductive delta_optical 4, replacing raw optical)
  4. stage3_plus_nbr1_wc                  (16: Core 8 + Optical 4 + H3 1-ring WorldCover 4)
  5. stage3_plus_nbr1_opt                 (16: Core 8 + Optical 4 + H3 1-ring Optical 4)
  6. stage3_plus_nbr1_all                 (20: Core 8 + Optical 4 + H3 1-ring WC 4 + Optical 4)
  7. stage3_plus_scene_rel_and_nbr1_strict(24: Core 8 + Optical 4 + delta_optical 4 + H3 1-ring WC 4 + Opt 4)

Separate clearly-labeled nowcasting deployment diagnostics (Combined 2025 only):
  - core8_plus_scene_rel_only_deploy_ref     (12: training strictly 2021-2024; 2025 unseen scenes
                                              centered on non-validation terrestrial cells of that overpass)
  - stage3_plus_scene_rel_and_nbr1_deploy_ref(24: full set with non-validation 2025 overpass reference)

Preserves all Stage 2B, 2C, 3, and 4 artefacts untouched; writes outputs under:
  backend/data/cache/lst/bengaluru/ml/stage5a_context/
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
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
    from app.services.urban_lst_optical import OPTICAL_ML_FEATURES, atomic_write_text
    from app.services.urban_lst_stage5a import (
        DEFAULT_STAGE5A_ML_DIR,
        NBR1_OPTICAL_FEATURES,
        NBR1_WORLDCOVER_FEATURES,
        SCENE_REL_OPTICAL_FEATURES,
        compute_inductive_scene_optical_anomalies,
    )
    from scripts.evaluate_stage3_optical_features import (
        STAGE2C_CATBOOST_CONFIG,
        STAGE2C_CATBOOST_SELECTED_ITERS,
        STAGE2C_RIDGE_CONFIG,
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
    from app.services.urban_lst_optical import OPTICAL_ML_FEATURES, atomic_write_text
    from app.services.urban_lst_stage5a import (
        DEFAULT_STAGE5A_ML_DIR,
        NBR1_OPTICAL_FEATURES,
        NBR1_WORLDCOVER_FEATURES,
        SCENE_REL_OPTICAL_FEATURES,
        compute_inductive_scene_optical_anomalies,
    )
    from scripts.evaluate_stage3_optical_features import (
        STAGE2C_CATBOOST_CONFIG,
        STAGE2C_CATBOOST_SELECTED_ITERS,
        STAGE2C_RIDGE_CONFIG,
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


def _assemble_fold_matrix(
    df: pd.DataFrame,
    delta_df: pd.DataFrame | None,
    features: Sequence[str],
) -> pd.DataFrame:
    cols: dict[str, np.ndarray] = {}
    for f in features:
        if delta_df is not None and f in delta_df.columns:
            cols[f] = delta_df[f].to_numpy(dtype=np.float64)
        else:
            cols[f] = df[f].to_numpy(dtype=np.float64)
    return pd.DataFrame(cols, index=df.index)


def evaluate_stage5a_buffered_spatial(
    terrestrial_df: pd.DataFrame,
    *,
    features: Sequence[str],
    needs_scene_rel: bool = False,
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

        tr_delta, va_delta, sr_diag = (None, None, None)
        if needs_scene_rel:
            tr_delta, va_delta, sr_diag = compute_inductive_scene_optical_anomalies(
                train_df,
                val_df,
                unseen_scene_mode="train_global_fallback",
            )

        X_tr = _assemble_fold_matrix(train_df, tr_delta, feat_list)
        X_va = _assemble_fold_matrix(val_df, va_delta, feat_list)

        ridge = build_ridge_from_config(STAGE2C_RIDGE_CONFIG)
        ridge.fit(X_tr.to_numpy(dtype=np.float64), y_tr)
        p_ridge = ridge.predict(X_va.to_numpy(dtype=np.float64))

        cb = build_catboost_from_config(
            STAGE2C_CATBOOST_CONFIG,
            iterations_override=STAGE2C_CATBOOST_SELECTED_ITERS,
            thread_count=thread_count,
        )
        cb.fit(X_tr, y_tr)
        p_cb = cb.predict(X_va)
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
                "unseen_fallback_rows": sr_diag["unseen_fallback_rows"] if sr_diag else 0,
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


def evaluate_stage5a_combined_2025(
    terrestrial_df: pd.DataFrame,
    *,
    features: Sequence[str],
    needs_scene_rel: bool = False,
    unseen_scene_mode: str = "train_global_fallback",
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

        tr_delta, va_delta, sr_diag = (None, None, None)
        if needs_scene_rel:
            ref_pool = (
                terrestrial_df.loc[m25 & (folds != f)]
                if unseen_scene_mode == "non_val_scene_reference"
                else None
            )
            tr_delta, va_delta, sr_diag = compute_inductive_scene_optical_anomalies(
                train_df,
                val_df,
                unseen_scene_mode=unseen_scene_mode,
                reference_pool_df=ref_pool,
            )

        X_tr = _assemble_fold_matrix(train_df, tr_delta, feat_list)
        X_va = _assemble_fold_matrix(val_df, va_delta, feat_list)

        ridge = build_ridge_from_config(STAGE2C_RIDGE_CONFIG)
        ridge.fit(X_tr.to_numpy(dtype=np.float64), y_tr)
        p_ridge = ridge.predict(X_va.to_numpy(dtype=np.float64))

        cb = build_catboost_from_config(
            STAGE2C_CATBOOST_CONFIG,
            iterations_override=STAGE2C_CATBOOST_SELECTED_ITERS,
            thread_count=thread_count,
        )
        cb.fit(X_tr, y_tr)
        p_cb = cb.predict(X_va)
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
                "unseen_scene_mode": unseen_scene_mode if needs_scene_rel else None,
                "unseen_fallback_rows": sr_diag["unseen_fallback_rows"] if sr_diag else 0,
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
        "unseen_scene_mode": unseen_scene_mode if needs_scene_rel else None,
        "pooled_metrics": {
            m: compute_regression_metrics(all_y, np.concatenate(st_preds[m]), all_sids)
            for m in ("zero", "ridge", "catboost")
        },
        "fold_mean_std": {m: summarize_fold_metrics(fold_reports, m) for m in ("zero", "ridge", "catboost")},
        "folds": fold_reports,
    }


def compute_stage5a_diagnostics(terrestrial_df: pd.DataFrame) -> dict[str, Any]:
    nbr_cols = [*NBR1_WORLDCOVER_FEATURES, *NBR1_OPTICAL_FEATURES]
    missing = {c: int(terrestrial_df[c].isna().sum()) for c in nbr_cols}
    missing_pct = {c: round(100.0 * missing[c] / len(terrestrial_df), 3) for c in nbr_cols}
    stats = {}
    for c in nbr_cols:
        s = terrestrial_df[c].dropna()
        stats[c] = {
            "min": round(float(s.min()), 4),
            "p05": round(float(s.quantile(0.05)), 4),
            "median": round(float(s.median()), 4),
            "mean": round(float(s.mean()), 4),
            "std": round(float(s.std()), 4),
            "p95": round(float(s.quantile(0.95)), 4),
            "max": round(float(s.max()), 4),
            "pearson_corr_with_delta_lst": round(float(terrestrial_df[c].corr(terrestrial_df[PRIMARY_TARGET_COLUMN])), 4),
        }
    return {
        "terrestrial_rows": int(len(terrestrial_df)),
        "unique_terrestrial_h3_cells": int(terrestrial_df["h3_cell_id"].nunique()),
        "missing_counts": missing,
        "missing_pct": missing_pct,
        "wc_valid_neighbor_count_value_counts": {
            str(k): int(v) for k, v in terrestrial_df["nbr1_wc_valid_count"].value_counts().sort_index().items()
        },
        "opt_valid_neighbor_count_value_counts": {
            str(k): int(v) for k, v in terrestrial_df["nbr1_opt_valid_count"].value_counts().sort_index().items()
        },
        "feature_distributions": stats,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Evaluate Stage 5A scene-relative optical anomalies & H3 1-ring context.",
    )
    parser.add_argument(
        "--dataset",
        type=Path,
        default=DEFAULT_STAGE5A_ML_DIR / "bengaluru_lst_ml_dataset_r8_stage5a.parquet",
    )
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_STAGE5A_ML_DIR)
    parser.add_argument("--threads", type=int, default=DEFAULT_CATBOOST_THREADS)
    args = parser.parse_args()

    t0 = time.perf_counter()
    df = pd.read_parquet(args.dataset)
    terrestrial_df, _ = split_terrestrial_and_water_heavy(df)

    core = list(CORE_ML_FEATURES)
    opt = list(OPTICAL_ML_FEATURES)
    srel = list(SCENE_REL_OPTICAL_FEATURES)
    n_wc = list(NBR1_WORLDCOVER_FEATURES)
    n_opt = list(NBR1_OPTICAL_FEATURES)

    primary_experiments: dict[str, tuple[list[str], bool]] = {
        "stage3_baseline": (core + opt, False),
        "stage3_plus_scene_rel_strict": (core + opt + srel, True),
        "core8_plus_scene_rel_only_strict": (core + srel, True),
        "stage3_plus_nbr1_wc": (core + opt + n_wc, False),
        "stage3_plus_nbr1_opt": (core + opt + n_opt, False),
        "stage3_plus_nbr1_all": (core + opt + n_wc + n_opt, False),
        "stage3_plus_scene_rel_and_nbr1_strict": (core + opt + srel + n_wc + n_opt, True),
    }

    diagnostics = compute_stage5a_diagnostics(terrestrial_df)
    buffered_results: dict[str, Any] = {}
    combined_results: dict[str, Any] = {}

    for name, (feats, needs_sr) in primary_experiments.items():
        buffered_results[name] = evaluate_stage5a_buffered_spatial(
            terrestrial_df,
            features=feats,
            needs_scene_rel=needs_sr,
            thread_count=args.threads,
        )
        combined_results[name] = evaluate_stage5a_combined_2025(
            terrestrial_df,
            features=feats,
            needs_scene_rel=needs_sr,
            unseen_scene_mode="train_global_fallback",
            thread_count=args.threads,
        )

    # Separate clearly-labeled nowcasting deployment diagnostics on Combined 2025
    # (training strictly 2021-2024; 2025 unseen scenes centered on non-val city terrestrial cells)
    combined_deploy_diagnostics: dict[str, Any] = {}
    for name, feats in [
        ("core8_plus_scene_rel_only_deploy_ref", core + srel),
        ("stage3_plus_scene_rel_deploy_ref", core + opt + srel),
        ("stage3_plus_scene_rel_and_nbr1_deploy_ref", core + opt + srel + n_wc + n_opt),
    ]:
        combined_deploy_diagnostics[name] = evaluate_stage5a_combined_2025(
            terrestrial_df,
            features=feats,
            needs_scene_rel=True,
            unseen_scene_mode="non_val_scene_reference",
            thread_count=args.threads,
        )

    elapsed = round(time.perf_counter() - t0, 2)
    report = {
        "schema_version": "bengaluru_lst_stage5a_eval_v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "runtime_s": elapsed,
        "fixed_stage2c_configs": {
            "ridge": STAGE2C_RIDGE_CONFIG,
            "catboost": {
                **STAGE2C_CATBOOST_CONFIG,
                "selected_iterations": STAGE2C_CATBOOST_SELECTED_ITERS,
            },
        },
        "diagnostics": diagnostics,
        "buffered_spatial_r5": buffered_results,
        "combined_2025_spatio_temporal_strict": combined_results,
        "combined_2025_nowcasting_deploy_ref_diagnostic": combined_deploy_diagnostics,
    }

    args.output_dir.mkdir(parents=True, exist_ok=True)
    out_path = args.output_dir / "stage5a_evaluation_report.json"
    atomic_write_text(out_path, json.dumps(report, indent=2) + "\n")

    summary = {
        "runtime_s": elapsed,
        "buffered_spatial_r5_pooled": {
            k: {m: v["pooled_metrics"][m] for m in ("ridge", "catboost")}
            for k, v in buffered_results.items()
        },
        "combined_2025_strict_pooled": {
            k: {m: v["pooled_metrics"][m] for m in ("ridge", "catboost")}
            for k, v in combined_results.items()
        },
        "combined_2025_deploy_ref_diagnostic_pooled": {
            k: {m: v["pooled_metrics"][m] for m in ("ridge", "catboost")}
            for k, v in combined_deploy_diagnostics.items()
        },
    }
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
