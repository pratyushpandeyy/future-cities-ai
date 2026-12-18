"""Stage 6A — Model Interpretation (CatBoost TreeSHAP + Ridge Standardized Coefs)
& Residual / Error Analysis for Track A (Nowcasting) and Track B (Static Structural).

Refits the exact deterministic fixed-config Stage 2C/5A/5B CatBoost and Ridge models
on identical Buffered Spatial r5 (inductive, 2-ring buffer) and Combined 2025 splits,
verifies exact 4-decimal reproduction against saved Stage 5A and Stage 5B reports,
computes out-of-fold exact CatBoost TreeSHAP values and fold-stability diagnostics,
generates all interpretation and spatial residual plots, and writes:
  backend/data/cache/lst/bengaluru/ml/stage6a/
    - stage6a_results.json
    - stage6a_interpretation_report.md
    - track_a_shap_beeswarm.png
    - track_b_shap_beeswarm.png
    - track_a_shap_dependence.png
    - track_b_shap_dependence.png
    - track_a_residuals.png
    - track_b_residuals.png
    - track_a_spatial_residuals.png
    - track_b_spatial_residuals.png

Preserves all Stage 1-5 artefacts completely untouched.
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

# Ensure matplotlib writes its cache cleanly inside a writable temp dir
os.environ.setdefault("MPLCONFIGDIR", str(Path.cwd() / ".tmp_mpl"))

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from catboost import Pool

try:
    from app.services.urban_lst import DEFAULT_LST_CACHE_DIR
    from app.services.urban_lst_features import (
        CORE_ML_FEATURES,
        PRIMARY_TARGET_COLUMN,
        split_terrestrial_and_water_heavy,
    )
    from app.services.urban_lst_morphology import (
        DEFAULT_STAGE5B_ML_DIR,
        MORPHOLOGY_ML_FEATURES,
    )
    from app.services.urban_lst_optical import OPTICAL_ML_FEATURES, atomic_write_text
    from app.services.urban_lst_stage5a import (
        DEFAULT_STAGE5A_ML_DIR,
        SCENE_REL_OPTICAL_FEATURES,
        compute_inductive_scene_optical_anomalies,
    )
    from app.services.urban_lst_terrain import TERRAIN_ML_FEATURES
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
    )
    from scripts.tune_bengaluru_lst_models import (
        DEFAULT_CATBOOST_THREADS,
        build_catboost_from_config,
        build_ridge_from_config,
    )
except ModuleNotFoundError:
    sys.path.append(str(Path(__file__).resolve().parents[1]))
    from app.services.urban_lst import DEFAULT_LST_CACHE_DIR
    from app.services.urban_lst_features import (
        CORE_ML_FEATURES,
        PRIMARY_TARGET_COLUMN,
        split_terrestrial_and_water_heavy,
    )
    from app.services.urban_lst_morphology import (
        DEFAULT_STAGE5B_ML_DIR,
        MORPHOLOGY_ML_FEATURES,
    )
    from app.services.urban_lst_optical import OPTICAL_ML_FEATURES, atomic_write_text
    from app.services.urban_lst_stage5a import (
        DEFAULT_STAGE5A_ML_DIR,
        SCENE_REL_OPTICAL_FEATURES,
        compute_inductive_scene_optical_anomalies,
    )
    from app.services.urban_lst_terrain import TERRAIN_ML_FEATURES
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
    )
    from scripts.tune_bengaluru_lst_models import (
        DEFAULT_CATBOOST_THREADS,
        build_catboost_from_config,
        build_ridge_from_config,
    )

DEFAULT_STAGE6A_DIR = DEFAULT_LST_CACHE_DIR / "ml" / "stage6a"


def _assemble_matrix(
    df: pd.DataFrame,
    delta_df: pd.DataFrame | None,
    features: Sequence[str],
) -> pd.DataFrame:
    cols = {}
    for f in features:
        if delta_df is not None and f in delta_df.columns:
            cols[f] = delta_df[f].to_numpy(dtype=np.float64)
        else:
            cols[f] = df[f].to_numpy(dtype=np.float64)
    return pd.DataFrame(cols, index=df.index)


def _extract_ridge_coefs(pipeline, feat_names: Sequence[str]) -> dict[str, float]:
    """Extract standardized Ridge coefficients for named features (ignoring missing-indicator extras)."""
    ridge = pipeline.named_steps["ridge"]
    coefs = np.asarray(ridge.coef_, dtype=np.float64)
    return {feat: float(coefs[i]) for i, feat in enumerate(feat_names)}


def run_track_buffered_spatial_with_shap(
    terrestrial_df: pd.DataFrame,
    *,
    features: Sequence[str],
    needs_scene_rel: bool,
    thread_count: int = DEFAULT_CATBOOST_THREADS,
) -> dict[str, Any]:
    """Run 5-fold Buffered Spatial r5, returning OOF predictions, exact TreeSHAP, and Ridge coefs."""
    feat_list = list(features)
    n = len(terrestrial_df)
    n_feat = len(feat_list)
    folds = assign_balanced_group_folds(terrestrial_df, group_col="h3_parent_r5", n_splits=5)

    oof_true = np.zeros(n, dtype=np.float64)
    oof_cb = np.zeros(n, dtype=np.float64)
    oof_ridge = np.zeros(n, dtype=np.float64)
    oof_shap = np.zeros((n, n_feat), dtype=np.float64)
    oof_X = np.zeros((n, n_feat), dtype=np.float64)

    fold_mean_abs_shap: list[dict[str, float]] = []
    fold_ridge_coefs: list[dict[str, float]] = []
    fold_metrics: list[dict[str, Any]] = []
    max_shap_additivity_err = 0.0

    for f in range(5):
        val_mask = folds == f
        val_df = terrestrial_df.loc[val_mask]
        train_df_raw = terrestrial_df.loc[~val_mask]
        val_cells = set(val_df["h3_cell_id"].unique())
        buf_cells = compute_spatial_buffer_excluded_cells(list(val_cells), ring_k=2)
        train_df = train_df_raw.loc[~train_df_raw["h3_cell_id"].isin(buf_cells)]

        y_tr, y_va, _ = compute_inductive_scene_targets(train_df, val_df, raw_lst_col="lst_median_c")

        tr_delta, va_delta = (None, None)
        if needs_scene_rel:
            tr_delta, va_delta, _ = compute_inductive_scene_optical_anomalies(
                train_df, val_df, unseen_scene_mode="train_global_fallback"
            )

        X_tr = _assemble_matrix(train_df, tr_delta, feat_list)
        X_va = _assemble_matrix(val_df, va_delta, feat_list)

        ridge = build_ridge_from_config(STAGE2C_RIDGE_CONFIG)
        ridge.fit(X_tr.to_numpy(dtype=np.float64), y_tr)
        p_ridge = ridge.predict(X_va.to_numpy(dtype=np.float64))
        fold_ridge_coefs.append(_extract_ridge_coefs(ridge, feat_list))

        cb = build_catboost_from_config(
            STAGE2C_CATBOOST_CONFIG,
            iterations_override=STAGE2C_CATBOOST_SELECTED_ITERS,
            thread_count=thread_count,
        )
        cb.fit(X_tr, y_tr)
        p_cb = cb.predict(X_va)

        # Native exact CatBoost TreeSHAP on held-out validation fold
        shap_full = cb.get_feature_importance(Pool(X_va, y_va), type="ShapValues")
        shap_vals = shap_full[:, :-1]
        base_vals = shap_full[:, -1]
        add_err = float(np.max(np.abs((shap_vals.sum(axis=1) + base_vals) - p_cb)))
        max_shap_additivity_err = max(max_shap_additivity_err, add_err)

        oof_true[val_mask] = y_va
        oof_cb[val_mask] = p_cb
        oof_ridge[val_mask] = p_ridge
        oof_shap[val_mask] = shap_vals
        oof_X[val_mask] = X_va.to_numpy(dtype=np.float64)

        fold_mean_abs_shap.append(
            {feat: round(float(np.mean(np.abs(shap_vals[:, i]))), 5) for i, feat in enumerate(feat_list)}
        )
        fold_metrics.append(
            {
                "fold": f,
                "train_rows": int(len(train_df)),
                "val_rows": int(len(val_df)),
                "catboost": compute_regression_metrics(y_va, p_cb, val_df["scene_id"].to_numpy()),
                "ridge": compute_regression_metrics(y_va, p_ridge, val_df["scene_id"].to_numpy()),
            },
        )

    pooled_cb = compute_regression_metrics(oof_true, oof_cb, terrestrial_df["scene_id"].to_numpy())
    pooled_ridge = compute_regression_metrics(oof_true, oof_ridge, terrestrial_df["scene_id"].to_numpy())

    # Summarize global SHAP importance + fold stability + signed correlation with feature value
    shap_summary = []
    for i, feat in enumerate(feat_list):
        sv = oof_shap[:, i]
        xv = oof_X[:, i]
        valid = np.isfinite(xv) & np.isfinite(sv)
        corr_dir = float(np.corrcoef(xv[valid], sv[valid])[0, 1]) if valid.sum() > 2 and np.std(xv[valid]) > 1e-12 else 0.0
        per_fold_vals = [fm[feat] for fm in fold_mean_abs_shap]
        shap_summary.append(
            {
                "feature": feat,
                "mean_abs_shap_c": round(float(np.mean(np.abs(sv))), 5),
                "fold_mean_abs_shap_std_c": round(float(np.std(per_fold_vals)), 5),
                "p95_abs_shap_c": round(float(np.percentile(np.abs(sv), 95)), 5),
                "direction_corr_x_vs_shap": round(corr_dir, 4),
                "per_fold_mean_abs_shap": per_fold_vals,
            },
        )
    shap_summary.sort(key=lambda d: -d["mean_abs_shap_c"])

    # Summarize standardized Ridge coefficients across 5 folds
    ridge_summary = []
    for feat in feat_list:
        vals = [fc[feat] for fc in fold_ridge_coefs]
        ridge_summary.append(
            {
                "feature": feat,
                "mean_std_coef": round(float(np.mean(vals)), 5),
                "std_across_folds": round(float(np.std(vals)), 5),
                "min_fold_coef": round(float(np.min(vals)), 5),
                "max_fold_coef": round(float(np.max(vals)), 5),
            },
        )
    ridge_summary.sort(key=lambda d: -abs(d["mean_std_coef"]))

    # Feature collinearity pairs (|r| >= 0.70) to flag SHAP importance splitting
    X_df = pd.DataFrame(oof_X, columns=feat_list)
    corr_mat = X_df.corr().to_numpy()
    high_corr_pairs = []
    for i in range(n_feat):
        for j in range(i + 1, n_feat):
            r = float(corr_mat[i, j])
            if np.isfinite(r) and abs(r) >= 0.70:
                high_corr_pairs.append(
                    {"feature_a": feat_list[i], "feature_b": feat_list[j], "pearson_r": round(r, 4)}
                )
    high_corr_pairs.sort(key=lambda d: -abs(d["pearson_r"]))

    return {
        "features": feat_list,
        "folds": folds,
        "oof_true": oof_true,
        "oof_cb": oof_cb,
        "oof_ridge": oof_ridge,
        "oof_shap": oof_shap,
        "oof_X": oof_X,
        "max_shap_additivity_err": max_shap_additivity_err,
        "pooled_catboost": pooled_cb,
        "pooled_ridge": pooled_ridge,
        "fold_metrics": fold_metrics,
        "shap_summary": shap_summary,
        "ridge_standardized_coefs": ridge_summary,
        "high_collinearity_pairs": high_corr_pairs,
    }


def run_track_combined_2025(
    terrestrial_df: pd.DataFrame,
    *,
    features: Sequence[str],
    needs_scene_rel: bool,
    unseen_scene_mode: str = "train_global_fallback",
    thread_count: int = DEFAULT_CATBOOST_THREADS,
) -> dict[str, Any]:
    feat_list = list(features)
    folds = assign_balanced_group_folds(terrestrial_df, group_col="h3_parent_r5", n_splits=5)
    m25 = terrestrial_df["year"].to_numpy() == 2025

    ys, sids, p_cb_all, p_r_all = [], [], [], []
    fold_metrics = []
    for f in range(5):
        val_df = terrestrial_df.loc[m25 & (folds == f)]
        train_df = terrestrial_df.loc[(~m25) & (folds != f)]
        y_tr = train_df[PRIMARY_TARGET_COLUMN].to_numpy(dtype=np.float64)
        y_va = val_df[PRIMARY_TARGET_COLUMN].to_numpy(dtype=np.float64)

        tr_delta, va_delta = (None, None)
        if needs_scene_rel:
            ref_pool = terrestrial_df.loc[m25 & (folds != f)] if unseen_scene_mode == "non_val_scene_reference" else None
            tr_delta, va_delta, _ = compute_inductive_scene_optical_anomalies(
                train_df, val_df, unseen_scene_mode=unseen_scene_mode, reference_pool_df=ref_pool
            )

        X_tr = _assemble_matrix(train_df, tr_delta, feat_list)
        X_va = _assemble_matrix(val_df, va_delta, feat_list)

        ridge = build_ridge_from_config(STAGE2C_RIDGE_CONFIG)
        ridge.fit(X_tr.to_numpy(dtype=np.float64), y_tr)
        pr = ridge.predict(X_va.to_numpy(dtype=np.float64))

        cb = build_catboost_from_config(
            STAGE2C_CATBOOST_CONFIG,
            iterations_override=STAGE2C_CATBOOST_SELECTED_ITERS,
            thread_count=thread_count,
        )
        cb.fit(X_tr, y_tr)
        pc = cb.predict(X_va)

        ys.append(y_va)
        sids.append(val_df["scene_id"].to_numpy())
        p_cb_all.append(pc)
        p_r_all.append(pr)
        fold_metrics.append(
            {
                "fold": f,
                "val_rows": int(len(val_df)),
                "catboost": compute_regression_metrics(y_va, pc, val_df["scene_id"].to_numpy()),
                "ridge": compute_regression_metrics(y_va, pr, val_df["scene_id"].to_numpy()),
            },
        )

    all_y = np.concatenate(ys)
    all_s = np.concatenate(sids)
    return {
        "unseen_scene_mode": unseen_scene_mode if needs_scene_rel else None,
        "pooled_catboost": compute_regression_metrics(all_y, np.concatenate(p_cb_all), all_s),
        "pooled_ridge": compute_regression_metrics(all_y, np.concatenate(p_r_all), all_s),
        "fold_metrics": fold_metrics,
    }


def _group_error_table(df: pd.DataFrame, group_col: str, *, min_n: int = 1) -> list[dict[str, Any]]:
    rows = []
    for key, sub in df.groupby(group_col, sort=True, observed=False):
        if len(sub) < min_n:
            continue
        res = sub["residual_c"].to_numpy(dtype=np.float64)
        rows.append(
            {
                "group": str(key),
                "n": int(len(sub)),
                "rmse_c": round(float(np.sqrt(np.mean(res ** 2))), 4),
                "mae_c": round(float(np.mean(np.abs(res))), 4),
                "bias_pred_minus_true_c": round(float(np.mean(res)), 4),
                "std_residual_c": round(float(np.std(res)), 4),
                "p95_abs_err_c": round(float(np.percentile(np.abs(res), 95)), 4),
            },
        )
    return rows


def compute_residual_analysis(
    terrestrial_df: pd.DataFrame,
    y_true: np.ndarray,
    y_pred: np.ndarray,
    folds: np.ndarray,
) -> dict[str, Any]:
    """Comprehensive residual breakdown across years, scenes, folds, land cover, pop, morphology, and clusters."""
    edf = terrestrial_df[
        [
            "scene_id",
            "acquisition_date",
            "year",
            "h3_cell_id",
            "h3_parent_r5",
            "centroid_latitude",
            "centroid_longitude",
            "dominant_land_cover",
            "raw_population_density_per_km2",
            "building_footprint_coverage_fraction",
            "road_length_density_km_per_km2",
        ]
    ].copy()
    edf["y_true"] = y_true
    edf["y_pred"] = y_pred
    edf["residual_c"] = y_pred - y_true  # positive = overprediction, negative = underprediction
    edf["abs_err_c"] = np.abs(edf["residual_c"])
    edf["fold"] = folds

    res = edf["residual_c"].to_numpy(dtype=np.float64)
    abs_res = edf["abs_err_c"].to_numpy(dtype=np.float64)
    dist = {
        "n": int(len(res)),
        "mean_bias_c": round(float(np.mean(res)), 4),
        "std_c": round(float(np.std(res)), 4),
        "p01_c": round(float(np.percentile(res, 1)), 4),
        "p05_c": round(float(np.percentile(res, 5)), 4),
        "p25_c": round(float(np.percentile(res, 25)), 4),
        "p50_c": round(float(np.percentile(res, 50)), 4),
        "p75_c": round(float(np.percentile(res, 75)), 4),
        "p95_c": round(float(np.percentile(res, 95)), 4),
        "p99_c": round(float(np.percentile(res, 99)), 4),
        "pct_abs_err_gt_3c": round(100.0 * float(np.mean(abs_res > 3.0)), 2),
        "pct_abs_err_gt_5c": round(100.0 * float(np.mean(abs_res > 5.0)), 2),
        "count_abs_err_gt_5c": int(np.sum(abs_res > 5.0)),
    }

    # Bins for predicted temperature, population density, and building coverage
    edf["pred_bin"] = pd.cut(
        edf["y_pred"],
        bins=[-99.0, -3.0, -1.0, 1.0, 3.0, 99.0],
        labels=["<-3C", "-3 to -1C", "-1 to +1C", "+1 to +3C", ">+3C"],
    )
    edf["pop_bin"] = pd.cut(
        edf["raw_population_density_per_km2"].fillna(-1.0),
        bins=[-2.0, 0.0, 500.0, 2500.0, 10000.0, 1e9],
        labels=["missing/0", "1-500/km2", "500-2.5k/km2", "2.5k-10k/km2", ">10k/km2"],
    )
    edf["bldg_cov_bin"] = pd.cut(
        edf["building_footprint_coverage_fraction"],
        bins=[-0.01, 0.0, 0.02, 0.10, 0.25, 1.01],
        labels=["0% (unbuilt)", "0-2%", "2-10%", "10-25%", ">25% (dense)"],
    )

    # Spatial cluster (h3_parent_r5) summary
    r5_rows = []
    for r5_id, sub in edf.groupby("h3_parent_r5", sort=True):
        r_arr = sub["residual_c"].to_numpy(dtype=np.float64)
        dom_lc = sub["dominant_land_cover"].mode().iloc[0] if len(sub) else "unknown"
        r5_rows.append(
            {
                "h3_parent_r5": str(r5_id),
                "n_obs": int(len(sub)),
                "unique_cells": int(sub["h3_cell_id"].nunique()),
                "mean_lat": round(float(sub["centroid_latitude"].mean()), 4),
                "mean_lon": round(float(sub["centroid_longitude"].mean()), 4),
                "dominant_land_cover": str(dom_lc),
                "rmse_c": round(float(np.sqrt(np.mean(r_arr ** 2))), 4),
                "mae_c": round(float(np.mean(np.abs(r_arr))), 4),
                "bias_pred_minus_true_c": round(float(np.mean(r_arr)), 4),
            },
        )
    r5_by_bias = sorted(r5_rows, key=lambda d: d["bias_pred_minus_true_c"])
    r5_by_rmse = sorted(r5_rows, key=lambda d: -d["rmse_c"])

    return {
        "distribution": dist,
        "by_fold": _group_error_table(edf, "fold"),
        "by_year": _group_error_table(edf, "year"),
        "by_scene": _group_error_table(edf, "scene_id"),
        "by_pred_range": _group_error_table(edf, "pred_bin"),
        "by_dominant_land_cover": _group_error_table(edf, "dominant_land_cover", min_n=10),
        "by_population_density": _group_error_table(edf, "pop_bin"),
        "by_building_coverage": _group_error_table(edf, "bldg_cov_bin"),
        "spatial_r5_clusters_worst_rmse": r5_by_rmse[:5],
        "spatial_r5_clusters_most_underpredicted": r5_by_bias[:5],
        "spatial_r5_clusters_most_overpredicted": list(reversed(r5_by_bias[-5:])),
        "cell_residual_df": edf.groupby("h3_cell_id", as_index=False).agg(
            lat=("centroid_latitude", "first"),
            lon=("centroid_longitude", "first"),
            mean_res=("residual_c", "mean"),
            mae=("abs_err_c", "mean"),
            n_obs=("residual_c", "size"),
        ),
    }


def plot_shap_beeswarm(
    oof_shap: np.ndarray,
    oof_X: np.ndarray,
    features: Sequence[str],
    shap_summary: Sequence[dict[str, Any]],
    *,
    title: str,
    out_path: Path,
    max_display: int = 16,
    sample_n: int = 5000,
) -> None:
    rng = np.random.default_rng(42)
    idx = rng.choice(len(oof_shap), size=min(sample_n, len(oof_shap)), replace=False)
    feat_to_col = {f: i for i, f in enumerate(features)}
    ordered = [d["feature"] for d in shap_summary[:max_display]][::-1]

    fig, ax = plt.subplots(figsize=(10.5, max(5.5, 0.42 * len(ordered) + 1.4)))
    cmap = plt.get_cmap("coolwarm")
    for y_pos, feat in enumerate(ordered):
        ci = feat_to_col[feat]
        sv = oof_shap[idx, ci]
        xv = oof_X[idx, ci]
        valid = np.isfinite(xv)
        lo, hi = np.nanpercentile(xv[valid], [2, 98]) if valid.any() else (0.0, 1.0)
        denom = (hi - lo) if (hi - lo) > 1e-12 else 1.0
        norm_x = np.clip((xv - lo) / denom, 0.0, 1.0)
        norm_x = np.where(np.isfinite(norm_x), norm_x, 0.5)
        jitter = rng.uniform(-0.26, 0.26, size=len(sv))
        ax.scatter(
            sv,
            y_pos + jitter,
            c=norm_x,
            cmap=cmap,
            s=7,
            alpha=0.55,
            edgecolors="none",
            rasterized=True,
        )

    ax.axvline(0.0, color="#333333", linestyle="--", linewidth=1.0)
    ax.set_yticks(range(len(ordered)))
    ax.set_yticklabels(ordered, fontsize=9)
    ax.set_xlabel("SHAP value (impact on predicted daytime ΔLST, °C)", fontsize=10)
    ax.set_title(title, fontsize=11, fontweight="bold")
    sm = plt.cm.ScalarMappable(cmap=cmap, norm=plt.Normalize(0, 1))
    sm.set_array([])
    cbar = fig.colorbar(sm, ax=ax, pad=0.02, aspect=30)
    cbar.set_ticks([0.05, 0.95])
    cbar.set_ticklabels(["Low", "High"])
    cbar.set_label("Feature value (percentile)", fontsize=9)
    ax.grid(axis="x", alpha=0.25)
    fig.tight_layout()
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def plot_shap_dependence_top4(
    oof_shap: np.ndarray,
    oof_X: np.ndarray,
    features: Sequence[str],
    shap_summary: Sequence[dict[str, Any]],
    *,
    title: str,
    out_path: Path,
    sample_n: int = 6000,
) -> None:
    rng = np.random.default_rng(42)
    idx = rng.choice(len(oof_shap), size=min(sample_n, len(oof_shap)), replace=False)
    feat_to_col = {f: i for i, f in enumerate(features)}
    top4 = [d["feature"] for d in shap_summary[:4]]

    fig, axes = plt.subplots(2, 2, figsize=(11.5, 8.2))
    for ax, feat in zip(axes.ravel(), top4):
        ci = feat_to_col[feat]
        xv = oof_X[idx, ci]
        sv = oof_shap[idx, ci]
        ok = np.isfinite(xv) & np.isfinite(sv)
        x_ok, s_ok = xv[ok], sv[ok]
        ax.scatter(x_ok, s_ok, s=6, alpha=0.25, color="#2b6cb0", edgecolors="none", rasterized=True)
        # Overlay binned median trend line
        qs = np.unique(np.percentile(x_ok, np.linspace(1, 99, 18)))
        if len(qs) >= 4:
            bx, by = [], []
            for a, b in zip(qs[:-1], qs[1:]):
                m = (x_ok >= a) & (x_ok <= b)
                if m.sum() >= 20:
                    bx.append(float(np.median(x_ok[m])))
                    by.append(float(np.median(s_ok[m])))
            ax.plot(bx, by, color="#c53030", linewidth=2.0, label="Binned median")
        ax.axhline(0.0, color="#333333", linestyle="--", linewidth=0.9)
        ax.set_xlabel(feat, fontsize=9.5)
        ax.set_ylabel("SHAP value (°C)", fontsize=9.5)
        ax.set_title(f"{feat} (mean |SHAP| = {shap_summary[top4.index(feat)]['mean_abs_shap_c']:.3f}°C)", fontsize=9.5)
        ax.grid(alpha=0.25)

    fig.suptitle(title, fontsize=12, fontweight="bold")
    fig.tight_layout(rect=[0, 0, 1, 0.96])
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def plot_residuals_diagnostic(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    *,
    title: str,
    out_path: Path,
) -> None:
    res = y_pred - y_true
    rng = np.random.default_rng(42)
    idx = rng.choice(len(res), size=min(10000, len(res)), replace=False)

    fig, axes = plt.subplots(1, 3, figsize=(14.5, 4.4))
    # 1. Residual histogram
    axes[0].hist(res, bins=60, range=(-8, 8), color="#3182ce", alpha=0.8, edgecolor="white", linewidth=0.3)
    axes[0].axvline(0.0, color="#c53030", linestyle="--", linewidth=1.2)
    axes[0].set_xlabel("Residual (Predicted − Observed ΔLST, °C)")
    axes[0].set_ylabel("Count")
    axes[0].set_title(f"Residual Distribution (mean={np.mean(res):+.3f}, sd={np.std(res):.3f})")
    axes[0].grid(alpha=0.25)

    # 2. Predicted vs Observed
    axes[1].scatter(y_true[idx], y_pred[idx], s=5, alpha=0.22, color="#2b6cb0", edgecolors="none", rasterized=True)
    axes[1].plot([-8, 10], [-8, 10], color="#c53030", linestyle="--", linewidth=1.2)
    axes[1].set_xlim(-8, 10)
    axes[1].set_ylim(-8, 10)
    axes[1].set_xlabel("Observed Inductive ΔLST (°C)")
    axes[1].set_ylabel("Predicted ΔLST (°C)")
    axes[1].set_title("Predicted vs. Observed (OOF)")
    axes[1].grid(alpha=0.25)

    # 3. Residual vs Predicted
    axes[2].scatter(y_pred[idx], res[idx], s=5, alpha=0.22, color="#2f855a", edgecolors="none", rasterized=True)
    axes[2].axhline(0.0, color="#c53030", linestyle="--", linewidth=1.2)
    axes[2].set_ylim(-8, 8)
    axes[2].set_xlabel("Predicted ΔLST (°C)")
    axes[2].set_ylabel("Residual (Pred − Obs, °C)")
    axes[2].set_title("Residuals vs. Predicted")
    axes[2].grid(alpha=0.25)

    fig.suptitle(title, fontsize=11.5, fontweight="bold")
    fig.tight_layout(rect=[0, 0, 1, 0.94])
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def plot_spatial_residuals(
    cell_res_df: pd.DataFrame,
    *,
    title: str,
    out_path: Path,
) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(12.5, 5.6))

    sc1 = axes[0].scatter(
        cell_res_df["lon"],
        cell_res_df["lat"],
        c=cell_res_df["mean_res"],
        cmap="RdBu_r",
        vmin=-3.0,
        vmax=3.0,
        s=9,
        alpha=0.9,
        edgecolors="none",
        rasterized=True,
    )
    axes[0].set_title("Per-Cell Mean Signed Residual (Pred − Obs, °C)")
    axes[0].set_xlabel("Longitude (°E)")
    axes[0].set_ylabel("Latitude (°N)")
    axes[0].set_aspect("equal")
    axes[0].grid(alpha=0.25)
    cbar1 = fig.colorbar(sc1, ax=axes[0], fraction=0.046, pad=0.04)
    cbar1.set_label("Red = Overpredicted, Blue = Underpredicted (°C)", fontsize=8.5)

    sc2 = axes[1].scatter(
        cell_res_df["lon"],
        cell_res_df["lat"],
        c=cell_res_df["mae"],
        cmap="magma_r",
        vmin=0.0,
        vmax=4.0,
        s=9,
        alpha=0.9,
        edgecolors="none",
        rasterized=True,
    )
    axes[1].set_title("Per-Cell Mean Absolute Error (°C)")
    axes[1].set_xlabel("Longitude (°E)")
    axes[1].set_ylabel("Latitude (°N)")
    axes[1].set_aspect("equal")
    axes[1].grid(alpha=0.25)
    cbar2 = fig.colorbar(sc2, ax=axes[1], fraction=0.046, pad=0.04)
    cbar2.set_label("MAE (°C)", fontsize=8.5)

    fig.suptitle(title, fontsize=11.5, fontweight="bold")
    fig.tight_layout(rect=[0, 0, 1, 0.94])
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def write_stage6a_markdown_report(results: dict[str, Any], out_path: Path) -> None:
    ta = results["track_a_nowcasting"]
    tb = results["track_b_static_21"]
    tb13 = results["track_b_static_13_terrain_only"]

    lines: list[str] = [
        "# Future Cities AI — Stage 6A: Model Interpretation & Error Analysis",
        "",
        f"*Generated UTC: {results['generated_at_utc']} | Runtime: {results['runtime_s']} s*",
        "",
        "## 1. Artefact Audit & Metric Reproduction",
        "",
        "- **Saved model audit:** Only Stage 2B and Stage 2C persisted Core-8 `.cbm`/`.pkl` model files. Stages 3, 4, 5A, and 5B persisted their feature Parquets, manifests, and evaluation JSON reports, not per-fold model binaries or OOF prediction tables.",
        "- **Deterministic refit & exact reproduction:** All Track A and Track B models were deterministically refitted (`random_seed=42`, exact fixed global Stage 2C configs: CatBoost `depth=5, lr=0.08, l2=10, random_strength=1.0, min_data_in_leaf=10, iterations=130`; Ridge `alpha=0.1, scale=True, fit_intercept=True, add_indicator=True`) on identical Buffered Spatial `r5` (2-ring buffer, `2.411 km` min gap) and Combined 2025 splits.",
        "- **Note on Stage 2C nested vs Stage 3–5 fixed-config protocols:** Stage 2C nested-HPO metrics (`2.1656°C` Combined 2025 Core-8) are strictly separated from the fixed-config Stage 3–5 ablation metrics (`2.1900°C` Combined 2025 Core-8) and are never mixed.",
        "",
        "| Check | Saved Stage 5A/5B RMSE (°C) | Stage 6A Reproduced RMSE (°C) | Exact Match? |",
        "|---|---:|---:|:---:|",
    ]
    for chk in results["reproduction_checks"]:
        lines.append(
            f"| {chk['name']} | {chk['expected_rmse_c']:.4f} | {chk['reproduced_rmse_c']:.4f} | {'YES' if chk['exact_match'] else 'NO'} |"
        )

    lines += [
        "",
        "## 2. Two-Track Model Comparison",
        "",
        "| Dimension | Track A — Satellite-Backed Nowcasting (16 features) | Track B — Static Structural / Planning (21 features; 13 w/o morph) |",
        "|---|---|---|",
        f"| **Buffered Spatial `r5` (CatBoost)** | **RMSE {ta['buffered_spatial']['pooled_catboost']['rmse_c']:.4f}°C**, MAE {ta['buffered_spatial']['pooled_catboost']['mae_c']:.4f}°C, R² **{ta['buffered_spatial']['pooled_catboost']['r2']:.4f}**, ρ {ta['buffered_spatial']['pooled_catboost']['within_scene_spearman']:.4f} | RMSE {tb['buffered_spatial']['pooled_catboost']['rmse_c']:.4f}°C (13-feat: {tb13['buffered_spatial']['pooled_catboost']['rmse_c']:.4f}°C), R² {tb['buffered_spatial']['pooled_catboost']['r2']:.4f}, ρ {tb['buffered_spatial']['pooled_catboost']['within_scene_spearman']:.4f} |",
        f"| **Buffered Spatial `r5` (Ridge)** | RMSE {ta['buffered_spatial']['pooled_ridge']['rmse_c']:.4f}°C, R² {ta['buffered_spatial']['pooled_ridge']['r2']:.4f} | RMSE {tb['buffered_spatial']['pooled_ridge']['rmse_c']:.4f}°C (13-feat: {tb13['buffered_spatial']['pooled_ridge']['rmse_c']:.4f}°C), R² {tb['buffered_spatial']['pooled_ridge']['r2']:.4f} |",
        f"| **Combined 2025 — Strict Historical Ref (CatBoost)** | RMSE {ta['combined_2025_strict']['pooled_catboost']['rmse_c']:.4f}°C (MC-RMSE {ta['combined_2025_strict']['pooled_catboost']['within_scene_mean_centered_rmse_c']:.4f}°C, ρ {ta['combined_2025_strict']['pooled_catboost']['within_scene_spearman']:.4f}) | RMSE {tb['combined_2025']['pooled_catboost']['rmse_c']:.4f}°C (13-feat: {tb13['combined_2025']['pooled_catboost']['rmse_c']:.4f}°C), R² {tb['combined_2025']['pooled_catboost']['r2']:.4f}, ρ {tb['combined_2025']['pooled_catboost']['within_scene_spearman']:.4f} |",
        f"| **Combined 2025 — Deployment Overpass Ref (CatBoost)** | **RMSE {ta['combined_2025_deploy_ref']['pooled_catboost']['rmse_c']:.4f}°C**, MAE {ta['combined_2025_deploy_ref']['pooled_catboost']['mae_c']:.4f}°C, R² **{ta['combined_2025_deploy_ref']['pooled_catboost']['r2']:.4f}**, ρ {ta['combined_2025_deploy_ref']['pooled_catboost']['within_scene_spearman']:.4f} | N/A (does not use satellite optical bands) |",
        "| **Operational Data Requirement** | Requires contemporaneous Landsat/Sentinel optical bands (`SR_B2..B7`) + citywide terrestrial optical median | Static layers only (WorldCover 2021, WorldPop 2020, Copernicus DEM, optional 2026 MS Buildings + OSM Roads) |",
        "| **Intended Use Case** | High-resolution daytime `ΔLST` spatial nowcasting / gap-filling when optical imagery is available | Static baseline spatial heat-risk characterisation when optical imagery is unavailable |",
        "| **Cannot Be Used As** | Future climate predictor or causal intervention simulator | Validated future-climate forecast or causal intervention simulator |",
        "",
        "## 3. SHAP Interpretation & Ridge Standardized Coefficients",
        "",
        "> **Scientific caveat:** SHAP explains model associations, not causality. Correlated features split importance across trees. Raw Ridge standardized coefficients are reported separately and are not directly equivalent to CatBoost SHAP values.",
        "",
        "### Track A — CatBoost Exact OOF TreeSHAP (Top 10 Features, Buffered Spatial `r5`)",
        f"- Max TreeSHAP additivity error across 79,535 rows: `{ta['buffered_spatial']['max_shap_additivity_err']:.2e}`",
        "",
        "| Rank | Feature | Mean `|SHAP|` (°C) | Fold Std (°C) | P95 `|SHAP|` (°C) | Direction `r(X, SHAP)` |",
        "|---:|---|---:|---:|---:|---:|",
    ]
    for rank, d in enumerate(ta["buffered_spatial"]["shap_summary"][:10], start=1):
        lines.append(
            f"| {rank} | `{d['feature']}` | {d['mean_abs_shap_c']:.4f} | {d['fold_mean_abs_shap_std_c']:.4f} | {d['p95_abs_shap_c']:.4f} | {d['direction_corr_x_vs_shap']:+.4f} |"
        )

    lines += [
        "",
        "![Track A SHAP Beeswarm](track_a_shap_beeswarm.png)",
        "",
        "![Track A SHAP Dependence](track_a_shap_dependence.png)",
        "",
        "### Track A — Ridge Standardized Coefficients (Top 8 by `|coef|`, 5-Fold Mean ± Std)",
        "",
        "| Feature | Mean Standardized Coef | Fold Std |",
        "|---|---:|---:|",
    ]
    for d in ta["buffered_spatial"]["ridge_standardized_coefs"][:8]:
        lines.append(f"| `{d['feature']}` | {d['mean_std_coef']:+.4f} | {d['std_across_folds']:.4f} |")

    lines += [
        "",
        "### Track B — CatBoost Exact OOF TreeSHAP (Top 12 Features, 21-Feature Static Model)",
        f"- Max TreeSHAP additivity error across 79,535 rows: `{tb['buffered_spatial']['max_shap_additivity_err']:.2e}`",
        "",
        "| Rank | Feature | Mean `|SHAP|` (°C) | Fold Std (°C) | P95 `|SHAP|` (°C) | Direction `r(X, SHAP)` |",
        "|---:|---|---:|---:|---:|---:|",
    ]
    for rank, d in enumerate(tb["buffered_spatial"]["shap_summary"][:12], start=1):
        lines.append(
            f"| {rank} | `{d['feature']}` | {d['mean_abs_shap_c']:.4f} | {d['fold_mean_abs_shap_std_c']:.4f} | {d['p95_abs_shap_c']:.4f} | {d['direction_corr_x_vs_shap']:+.4f} |"
        )

    lines += [
        "",
        "![Track B SHAP Beeswarm](track_b_shap_beeswarm.png)",
        "",
        "![Track B SHAP Dependence](track_b_shap_dependence.png)",
        "",
        "### Track B — Ridge Standardized Coefficients (Top 8 by `|coef|`, 5-Fold Mean ± Std)",
        "",
        "| Feature | Mean Standardized Coef | Fold Std |",
        "|---|---:|---:|",
    ]
    for d in tb["buffered_spatial"]["ridge_standardized_coefs"][:8]:
        lines.append(f"| `{d['feature']}` | {d['mean_std_coef']:+.4f} | {d['std_across_folds']:.4f} |")

    lines += [
        "",
        "## 4. Residual & Error Analysis (Buffered Spatial `r5` OOF CatBoost)",
        "",
        "![Track A Residuals](track_a_residuals.png)",
        "![Track A Spatial Residuals](track_a_spatial_residuals.png)",
        "",
        "![Track B Residuals](track_b_residuals.png)",
        "![Track B Spatial Residuals](track_b_spatial_residuals.png)",
        "",
        "### Error by Year (Track A vs. Track B CatBoost OOF)",
        "",
        "| Year | N | Track A RMSE | Track A Bias | Track B RMSE | Track B Bias |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for ya, yb in zip(ta["residuals"]["by_year"], tb["residuals"]["by_year"]):
        lines.append(
            f"| {ya['group']} | {ya['n']} | {ya['rmse_c']:.4f} | {ya['bias_pred_minus_true_c']:+.4f} | {yb['rmse_c']:.4f} | {yb['bias_pred_minus_true_c']:+.4f} |"
        )

    lines += [
        "",
        "### Error by Dominant Land Cover (Track A vs. Track B CatBoost OOF)",
        "",
        "| Dominant Land Cover | N | Track A RMSE | Track A Bias | Track B RMSE | Track B Bias |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    tb_lc = {r["group"]: r for r in tb["residuals"]["by_dominant_land_cover"]}
    for ra in ta["residuals"]["by_dominant_land_cover"]:
        rb = tb_lc.get(ra["group"], {})
        lines.append(
            f"| `{ra['group']}` | {ra['n']} | {ra['rmse_c']:.4f} | {ra['bias_pred_minus_true_c']:+.4f} | {rb.get('rmse_c', float('nan')):.4f} | {rb.get('bias_pred_minus_true_c', float('nan')):+.4f} |"
        )

    lines += [
        "",
        "### Worst Spatial Clusters (`h3_parent_r5`) by RMSE",
        "",
        "**Track A Top 5 Highest-RMSE `r5` Clusters:**",
        "",
        "| `h3_parent_r5` | Lat, Lon | Dom. LC | N | RMSE (°C) | Bias (°C) |",
        "|---|---|---|---:|---:|---:|",
    ]
    for c in ta["residuals"]["spatial_r5_clusters_worst_rmse"]:
        lines.append(
            f"| `{c['h3_parent_r5']}` | {c['mean_lat']}, {c['mean_lon']} | `{c['dominant_land_cover']}` | {c['n_obs']} | {c['rmse_c']:.4f} | {c['bias_pred_minus_true_c']:+.4f} |"
        )

    lines += [
        "",
        "**Track B Top 5 Highest-RMSE `r5` Clusters:**",
        "",
        "| `h3_parent_r5` | Lat, Lon | Dom. LC | N | RMSE (°C) | Bias (°C) |",
        "|---|---|---|---:|---:|---:|",
    ]
    for c in tb["residuals"]["spatial_r5_clusters_worst_rmse"]:
        lines.append(
            f"| `{c['h3_parent_r5']}` | {c['mean_lat']}, {c['mean_lon']} | `{c['dominant_land_cover']}` | {c['n_obs']} | {c['rmse_c']:.4f} | {c['bias_pred_minus_true_c']:+.4f} |"
        )

    atomic_write_text(out_path, "\n".join(lines) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Stage 6A SHAP interpretation and residual error analysis.")
    parser.add_argument(
        "--dataset",
        type=Path,
        default=DEFAULT_STAGE5B_ML_DIR / "bengaluru_lst_ml_dataset_r8_stage5b.parquet",
    )
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_STAGE6A_DIR)
    parser.add_argument("--threads", type=int, default=DEFAULT_CATBOOST_THREADS)
    args = parser.parse_args()

    t0 = time.perf_counter()
    args.output_dir.mkdir(parents=True, exist_ok=True)

    df = pd.read_parquet(args.dataset)
    terrestrial_df, _ = split_terrestrial_and_water_heavy(df)

    core = list(CORE_ML_FEATURES)
    opt = list(OPTICAL_ML_FEATURES)
    srel = list(SCENE_REL_OPTICAL_FEATURES)
    terr = list(TERRAIN_ML_FEATURES)
    morph = list(MORPHOLOGY_ML_FEATURES)

    track_a_feats = core + opt + srel          # 16 features
    track_b21_feats = core + terr + morph      # 21 features
    track_b13_feats = core + terr              # 13 features

    # 1. Track A — Buffered Spatial + Combined 2025 (strict & deploy_ref)
    ta_buf = run_track_buffered_spatial_with_shap(
        terrestrial_df, features=track_a_feats, needs_scene_rel=True, thread_count=args.threads
    )
    ta_c25_strict = run_track_combined_2025(
        terrestrial_df, features=track_a_feats, needs_scene_rel=True, unseen_scene_mode="train_global_fallback", thread_count=args.threads
    )
    ta_c25_deploy = run_track_combined_2025(
        terrestrial_df, features=track_a_feats, needs_scene_rel=True, unseen_scene_mode="non_val_scene_reference", thread_count=args.threads
    )

    # 2. Track B (21-feat w/ morphology & 13-feat terrain-only)
    tb21_buf = run_track_buffered_spatial_with_shap(
        terrestrial_df, features=track_b21_feats, needs_scene_rel=False, thread_count=args.threads
    )
    tb21_c25 = run_track_combined_2025(
        terrestrial_df, features=track_b21_feats, needs_scene_rel=False, thread_count=args.threads
    )
    tb13_buf = run_track_buffered_spatial_with_shap(
        terrestrial_df, features=track_b13_feats, needs_scene_rel=False, thread_count=args.threads
    )
    tb13_c25 = run_track_combined_2025(
        terrestrial_df, features=track_b13_feats, needs_scene_rel=False, thread_count=args.threads
    )

    # 3. Verify exact 4-decimal reproduction against saved Stage 5A and Stage 5B JSON reports
    s5a = json.loads((DEFAULT_STAGE5A_ML_DIR / "stage5a_evaluation_report.json").read_text(encoding="utf-8"))
    s5b = json.loads((DEFAULT_STAGE5B_ML_DIR / "stage5b_morphology_evaluation_report.json").read_text(encoding="utf-8"))

    reproduction_checks = [
        {
            "name": "Track A Buffered Spatial r5 (CatBoost)",
            "expected_rmse_c": s5a["buffered_spatial_r5"]["stage3_plus_scene_rel_strict"]["pooled_metrics"]["catboost"]["rmse_c"],
            "reproduced_rmse_c": ta_buf["pooled_catboost"]["rmse_c"],
        },
        {
            "name": "Track A Combined 2025 Deploy-Ref (CatBoost)",
            "expected_rmse_c": s5a["combined_2025_nowcasting_deploy_ref_diagnostic"]["stage3_plus_scene_rel_deploy_ref"]["pooled_metrics"]["catboost"]["rmse_c"],
            "reproduced_rmse_c": ta_c25_deploy["pooled_catboost"]["rmse_c"],
        },
        {
            "name": "Track B (21-feat) Buffered Spatial r5 (CatBoost)",
            "expected_rmse_c": s5b["buffered_spatial_r5"]["core8_plus_terrain5_morph_all8"]["pooled_metrics"]["catboost"]["rmse_c"],
            "reproduced_rmse_c": tb21_buf["pooled_catboost"]["rmse_c"],
        },
        {
            "name": "Track B (21-feat) Combined 2025 (CatBoost)",
            "expected_rmse_c": s5b["combined_2025_spatio_temporal"]["core8_plus_terrain5_morph_all8"]["pooled_metrics"]["catboost"]["rmse_c"],
            "reproduced_rmse_c": tb21_c25["pooled_catboost"]["rmse_c"],
        },
        {
            "name": "Track B (13-feat) Buffered Spatial r5 (CatBoost)",
            "expected_rmse_c": s5b["buffered_spatial_r5"]["core8_plus_terrain5"]["pooled_metrics"]["catboost"]["rmse_c"],
            "reproduced_rmse_c": tb13_buf["pooled_catboost"]["rmse_c"],
        },
    ]
    for chk in reproduction_checks:
        chk["exact_match"] = abs(chk["expected_rmse_c"] - chk["reproduced_rmse_c"]) < 1e-4

    # 4. Residual & error analysis
    ta_res = compute_residual_analysis(terrestrial_df, ta_buf["oof_true"], ta_buf["oof_cb"], ta_buf["folds"])
    tb_res = compute_residual_analysis(terrestrial_df, tb21_buf["oof_true"], tb21_buf["oof_cb"], tb21_buf["folds"])

    # 5. Generate all visualisations
    plot_shap_beeswarm(
        ta_buf["oof_shap"], ta_buf["oof_X"], track_a_feats, ta_buf["shap_summary"],
        title="Track A (Satellite-Backed Nowcasting, 16 features) — OOF CatBoost TreeSHAP",
        out_path=args.output_dir / "track_a_shap_beeswarm.png",
    )
    plot_shap_dependence_top4(
        ta_buf["oof_shap"], ta_buf["oof_X"], track_a_feats, ta_buf["shap_summary"],
        title="Track A — Top 4 Feature SHAP Dependence Plots (OOF Buffered Spatial r5)",
        out_path=args.output_dir / "track_a_shap_dependence.png",
    )
    plot_residuals_diagnostic(
        ta_buf["oof_true"], ta_buf["oof_cb"],
        title="Track A (CatBoost OOF, Buffered Spatial r5) — Residual Diagnostics",
        out_path=args.output_dir / "track_a_residuals.png",
    )
    plot_spatial_residuals(
        ta_res["cell_residual_df"],
        title="Track A (CatBoost OOF, Buffered Spatial r5) — Spatial Residuals Across Bengaluru",
        out_path=args.output_dir / "track_a_spatial_residuals.png",
    )

    plot_shap_beeswarm(
        tb21_buf["oof_shap"], tb21_buf["oof_X"], track_b21_feats, tb21_buf["shap_summary"],
        title="Track B (Static Structural / Planning, 21 features) — OOF CatBoost TreeSHAP",
        out_path=args.output_dir / "track_b_shap_beeswarm.png",
    )
    plot_shap_dependence_top4(
        tb21_buf["oof_shap"], tb21_buf["oof_X"], track_b21_feats, tb21_buf["shap_summary"],
        title="Track B — Top 4 Feature SHAP Dependence Plots (OOF Buffered Spatial r5)",
        out_path=args.output_dir / "track_b_shap_dependence.png",
    )
    plot_residuals_diagnostic(
        tb21_buf["oof_true"], tb21_buf["oof_cb"],
        title="Track B (CatBoost OOF, Buffered Spatial r5) — Residual Diagnostics",
        out_path=args.output_dir / "track_b_residuals.png",
    )
    plot_spatial_residuals(
        tb_res["cell_residual_df"],
        title="Track B (CatBoost OOF, Buffered Spatial r5) — Spatial Residuals Across Bengaluru",
        out_path=args.output_dir / "track_b_spatial_residuals.png",
    )

    def _strip_arrays(d: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in d.items() if k not in ("folds", "oof_true", "oof_cb", "oof_ridge", "oof_shap", "oof_X", "cell_residual_df")}

    elapsed = round(time.perf_counter() - t0, 2)
    results = {
        "schema_version": "bengaluru_lst_stage6a_interpretation_v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "runtime_s": elapsed,
        "reproduction_checks": reproduction_checks,
        "track_a_nowcasting": {
            "buffered_spatial": _strip_arrays(ta_buf),
            "combined_2025_strict": ta_c25_strict,
            "combined_2025_deploy_ref": ta_c25_deploy,
            "residuals": _strip_arrays(ta_res),
        },
        "track_b_static_21": {
            "buffered_spatial": _strip_arrays(tb21_buf),
            "combined_2025": tb21_c25,
            "residuals": _strip_arrays(tb_res),
        },
        "track_b_static_13_terrain_only": {
            "buffered_spatial": _strip_arrays(tb13_buf),
            "combined_2025": tb13_c25,
        },
    }

    atomic_write_text(args.output_dir / "stage6a_results.json", json.dumps(results, indent=2) + "\n")
    write_stage6a_markdown_report(results, args.output_dir / "stage6a_interpretation_report.md")

    # Print concise stdout summary
    print(
        json.dumps(
            {
                "runtime_s": elapsed,
                "reproduction_checks": reproduction_checks,
                "track_a_top6_shap": ta_buf["shap_summary"][:6],
                "track_b21_top8_shap": tb21_buf["shap_summary"][:8],
                "track_a_collinear": ta_buf["high_collinearity_pairs"],
                "track_b21_collinear": tb21_buf["high_collinearity_pairs"],
                "track_a_residual_dist": ta_res["distribution"],
                "track_b_residual_dist": tb_res["distribution"],
            },
            indent=2,
        ),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
