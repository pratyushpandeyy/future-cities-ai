"""Offline training and validation runner for Bengaluru Landsat LST anomaly (Stage 2B).

Evaluates Zero-anomaly, Ridge regression, and CatBoost regression on terrestrial
Bengaluru H3 r8 observations (delta_lst_median_c primary, delta_lst_mean_c secondary)
across:
  - Spatial CV (5-fold balanced GroupKFold by h3_parent_r5, both stored-target
    and inductive training-derived baseline, plus 2-ring H3 spatial-buffer check
    and h3_parent_r6 sensitivity check).
  - Temporal CV (Leave-One-Year-Out 2021-2025 and 2021-2024 -> 2025 forward holdout).
  - Combined spatio-temporal holdout (train 2021-2024 on other r5 folds -> test
    2025 on held-out r5 fold, zero cell or scene overlap).
  - Controlled feature ablations (core 8, core + land_cover_entropy, core + DOY sin/cos).
  - Separate water-heavy OOD stress test (never mixed with terrestrial metrics).

All artifacts are persisted strictly under backend/data/cache/lst/bengaluru/ml/experiments/.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import pickle
import sys
import time
from typing import Any, Sequence

import h3
import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import RidgeCV
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

try:
    from app.services.urban_lst_features import (
        ABLATION_DOY_FEATURES,
        ABLATION_ENTROPY_FEATURES,
        CORE_ML_FEATURES,
        DEFAULT_ML_CACHE_DIR,
        PRIMARY_TARGET_COLUMN,
        SECONDARY_TARGET_COLUMN,
        load_bengaluru_lst_feature_dataset,
        split_terrestrial_and_water_heavy,
        validate_feature_columns,
    )
except ModuleNotFoundError:
    sys.path.append(str(Path(__file__).resolve().parents[1]))
    from app.services.urban_lst_features import (
        ABLATION_DOY_FEATURES,
        ABLATION_ENTROPY_FEATURES,
        CORE_ML_FEATURES,
        DEFAULT_ML_CACHE_DIR,
        PRIMARY_TARGET_COLUMN,
        SECONDARY_TARGET_COLUMN,
        load_bengaluru_lst_feature_dataset,
        split_terrestrial_and_water_heavy,
        validate_feature_columns,
    )


DEFAULT_EXPERIMENTS_DIR = DEFAULT_ML_CACHE_DIR / "experiments"
RIDGE_ALPHAS: tuple[float, ...] = (0.1, 1.0, 10.0, 100.0, 1000.0)
CATBOOST_PARAMS: dict[str, Any] = {
    "loss_function": "RMSE",
    "iterations": 500,
    "depth": 6,
    "learning_rate": 0.05,
    "l2_leaf_reg": 5.0,
    "random_seed": 42,
    "allow_writing_files": False,
    "verbose": False,
}


def build_ridge_pipeline() -> Pipeline:
    """Fold-only median imputer (+ missing indicator) + StandardScaler + RidgeCV."""
    return Pipeline(
        steps=[
            ("imputer", SimpleImputer(strategy="median", add_indicator=True)),
            ("scaler", StandardScaler()),
            ("ridge", RidgeCV(alphas=RIDGE_ALPHAS)),
        ],
    )


def build_catboost_model(params: dict[str, Any] | None = None):
    from catboost import CatBoostRegressor

    cfg = dict(CATBOOST_PARAMS)
    if params:
        cfg.update(params)
    return CatBoostRegressor(**cfg)


def spearman_corr(y_true: np.ndarray, y_pred: np.ndarray) -> float | None:
    if y_true.size < 3:
        return None
    if float(np.std(y_true)) <= 1e-12 or float(np.std(y_pred)) <= 1e-12:
        return None
    rt = pd.Series(y_true).rank(method="average").to_numpy(dtype=np.float64, copy=True)
    rp = pd.Series(y_pred).rank(method="average").to_numpy(dtype=np.float64, copy=True)
    rt = rt - np.mean(rt)
    rp = rp - np.mean(rp)
    denom = float(np.sqrt(np.sum(rt ** 2) * np.sum(rp ** 2)))
    if denom <= 1e-12:
        return None
    return float(np.sum(rt * rp) / denom)


def compute_regression_metrics(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    scene_ids: Sequence[str] | np.ndarray,
) -> dict[str, float | int | None]:
    yt = np.asarray(y_true, dtype=np.float64)
    yp = np.asarray(y_pred, dtype=np.float64)
    if yt.size == 0:
        return {
            "n": 0,
            "mae_c": None,
            "rmse_c": None,
            "r2": None,
            "within_scene_spearman": None,
            "within_scene_mean_centered_rmse_c": None,
        }

    err = yp - yt
    mae = float(np.mean(np.abs(err)))
    rmse = float(np.sqrt(np.mean(err ** 2)))
    ss_res = float(np.sum(err ** 2))
    ss_tot = float(np.sum((yt - np.mean(yt)) ** 2))
    r2 = float(1.0 - ss_res / ss_tot) if ss_tot > 1e-12 else 0.0

    # Within-scene Spearman & within-scene mean-centered RMSE (invariant to additive scene baseline)
    sids = np.asarray(scene_ids)
    scene_spearmans: list[float] = []
    centered_sq_errors: list[np.ndarray] = []
    for sid in np.unique(sids):
        mask = sids == sid
        yt_s = yt[mask]
        yp_s = yp[mask]
        rho = spearman_corr(yt_s, yp_s)
        if rho is not None:
            scene_spearmans.append(rho)
        res_s = yp_s - yt_s
        centered_sq_errors.append((res_s - float(np.mean(res_s))) ** 2)

    centered_rmse = (
        float(np.sqrt(np.mean(np.concatenate(centered_sq_errors))))
        if centered_sq_errors
        else rmse
    )
    mean_spearman = (
        float(np.mean(scene_spearmans)) if scene_spearmans else None
    )

    return {
        "n": int(yt.size),
        "mae_c": round(mae, 4),
        "rmse_c": round(rmse, 4),
        "r2": round(r2, 4),
        "within_scene_spearman": (
            round(mean_spearman, 4) if mean_spearman is not None else None
        ),
        "within_scene_mean_centered_rmse_c": round(centered_rmse, 4),
    }


def assign_balanced_group_folds(
    df: pd.DataFrame,
    group_col: str,
    n_splits: int = 5,
) -> np.ndarray:
    """Deterministic greedy-balanced group-to-fold assignment by row count."""
    group_counts = df.groupby(group_col, sort=True).size().to_dict()
    if len(group_counts) < n_splits:
        raise ValueError(
            f"Cannot create {n_splits} folds from only {len(group_counts)} unique {group_col} groups."
        )
    ordered_groups = sorted(group_counts.items(), key=lambda kv: (-kv[1], str(kv[0])))
    fold_loads = [0] * n_splits
    group_to_fold: dict[Any, int] = {}
    for grp, cnt in ordered_groups:
        target_fold = min(range(n_splits), key=lambda f: (fold_loads[f], f))
        group_to_fold[grp] = target_fold
        fold_loads[target_fold] += int(cnt)
    return df[group_col].map(group_to_fold).to_numpy(dtype=np.int64)


def compute_inductive_scene_targets(
    train_df: pd.DataFrame,
    val_df: pd.DataFrame,
    *,
    raw_lst_col: str = "lst_median_c",
) -> tuple[np.ndarray, np.ndarray, dict[str, float]]:
    """Compute scene-relative targets using ONLY training-fold terrestrial baselines.

    Both training and validation targets are expressed relative to the exact same
    training-derived per-scene median baseline.
    """
    baselines = (
        train_df.groupby("scene_id", sort=True)[raw_lst_col].median().to_dict()
    )
    missing_val_scenes = sorted(set(val_df["scene_id"].unique()) - set(baselines.keys()))
    if missing_val_scenes:
        raise ValueError(
            f"Validation scenes missing from training fold for inductive baseline: {missing_val_scenes}"
        )
    y_train = (
        train_df[raw_lst_col].to_numpy(dtype=np.float64)
        - train_df["scene_id"].map(baselines).to_numpy(dtype=np.float64)
    )
    y_val = (
        val_df[raw_lst_col].to_numpy(dtype=np.float64)
        - val_df["scene_id"].map(baselines).to_numpy(dtype=np.float64)
    )
    return y_train, y_val, {str(k): round(float(v), 4) for k, v in baselines.items()}


def min_train_to_val_distance_km(
    train_df: pd.DataFrame,
    val_df: pd.DataFrame,
) -> dict[str, float]:
    """Compute Haversine distance (km) from each unique val cell to nearest unique train cell."""
    tr_cells = train_df[["h3_cell_id", "centroid_latitude", "centroid_longitude"]].drop_duplicates("h3_cell_id")
    va_cells = val_df[["h3_cell_id", "centroid_latitude", "centroid_longitude"]].drop_duplicates("h3_cell_id")

    tr_lat = np.radians(tr_cells["centroid_latitude"].to_numpy(dtype=np.float64))
    tr_lon = np.radians(tr_cells["centroid_longitude"].to_numpy(dtype=np.float64))
    va_lat = np.radians(va_cells["centroid_latitude"].to_numpy(dtype=np.float64))
    va_lon = np.radians(va_cells["centroid_longitude"].to_numpy(dtype=np.float64))

    dlat = va_lat[:, None] - tr_lat[None, :]
    dlon = va_lon[:, None] - tr_lon[None, :]
    a = np.sin(dlat / 2.0) ** 2 + np.cos(va_lat[:, None]) * np.cos(tr_lat[None, :]) * np.sin(dlon / 2.0) ** 2
    dist_km = 2.0 * 6371.0 * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))
    min_dists = np.min(dist_km, axis=1)
    return {
        "min_km": round(float(np.min(min_dists)), 3),
        "p05_km": round(float(np.percentile(min_dists, 5)), 3),
        "median_km": round(float(np.median(min_dists)), 3),
        "p95_km": round(float(np.percentile(min_dists, 95)), 3),
    }


def compute_spatial_buffer_excluded_cells(
    val_cell_ids: Sequence[str],
    ring_k: int = 2,
) -> set[str]:
    """Return H3 cells within k rings (~2 km for k=2 at r8) of any validation cell."""
    excluded: set[str] = set()
    for cid in val_cell_ids:
        excluded.update(h3.grid_disk(cid, ring_k))
    return excluded


def fit_and_predict_models(
    *,
    X_train: pd.DataFrame,
    y_train: np.ndarray,
    X_val: pd.DataFrame,
    catboost_params: dict[str, Any] | None = None,
) -> tuple[dict[str, np.ndarray], dict[str, Any]]:
    preds: dict[str, np.ndarray] = {
        "zero": np.zeros(len(X_val), dtype=np.float64),
    }
    diagnostics: dict[str, Any] = {}

    ridge = build_ridge_pipeline()
    ridge.fit(X_train.to_numpy(dtype=np.float64), y_train)
    preds["ridge"] = ridge.predict(X_val.to_numpy(dtype=np.float64))
    diagnostics["ridge_alpha"] = float(ridge.named_steps["ridge"].alpha_)

    cb = build_catboost_model(catboost_params)
    cb.fit(X_train, y_train)
    preds["catboost"] = cb.predict(X_val)
    return preds, diagnostics


def run_spatial_cv(
    df: pd.DataFrame,
    *,
    feature_columns: Sequence[str],
    target_col: str = PRIMARY_TARGET_COLUMN,
    raw_lst_col: str = "lst_median_c",
    group_col: str = "h3_parent_r5",
    n_splits: int = 5,
    inductive_baseline: bool = False,
    buffer_ring_k: int = 0,
    catboost_params: dict[str, Any] | None = None,
    return_oof: bool = False,
) -> dict[str, Any]:
    features = list(validate_feature_columns(feature_columns))
    folds = assign_balanced_group_folds(df, group_col=group_col, n_splits=n_splits)

    oof_true = np.zeros(len(df), dtype=np.float64)
    oof_preds: dict[str, np.ndarray] = {
        m: np.zeros(len(df), dtype=np.float64) for m in ("zero", "ridge", "catboost")
    }
    fold_reports: list[dict[str, Any]] = []

    for f in range(n_splits):
        val_mask = folds == f
        train_mask = ~val_mask

        val_df = df.loc[val_mask]
        train_df = df.loc[train_mask]

        # Hard guarantee: zero H3 cell leakage between train and validation folds.
        val_cells = set(val_df["h3_cell_id"].unique())
        train_cells_pre = set(train_df["h3_cell_id"].unique())
        if val_cells & train_cells_pre:
            raise AssertionError(f"H3 cell leakage detected in spatial fold {f}!")

        dropped_buffer_rows = 0
        if buffer_ring_k > 0:
            buffer_cells = compute_spatial_buffer_excluded_cells(list(val_cells), ring_k=buffer_ring_k)
            keep_train = ~train_df["h3_cell_id"].isin(buffer_cells)
            dropped_buffer_rows = int((~keep_train).sum())
            train_df = train_df.loc[keep_train]

        if inductive_baseline:
            y_train, y_val, _baselines = compute_inductive_scene_targets(
                train_df,
                val_df,
                raw_lst_col=raw_lst_col,
            )
        else:
            y_train = train_df[target_col].to_numpy(dtype=np.float64)
            y_val = val_df[target_col].to_numpy(dtype=np.float64)

        preds, diag = fit_and_predict_models(
            X_train=train_df[features],
            y_train=y_train,
            X_val=val_df[features],
            catboost_params=catboost_params,
        )

        oof_true[val_mask] = y_val
        for m in ("zero", "ridge", "catboost"):
            oof_preds[m][val_mask] = preds[m]

        dist_stats = min_train_to_val_distance_km(train_df, val_df)
        fold_reports.append(
            {
                "fold": f,
                "train_rows": int(len(train_df)),
                "val_rows": int(len(val_df)),
                "val_cells": int(len(val_cells)),
                "val_groups": int(val_df[group_col].nunique()),
                "dropped_buffer_rows": dropped_buffer_rows,
                "min_train_to_val_distance_km": dist_stats,
                "ridge_alpha": diag["ridge_alpha"],
                "metrics": {
                    m: compute_regression_metrics(
                        y_val,
                        preds[m],
                        val_df["scene_id"].to_numpy(),
                    )
                    for m in ("zero", "ridge", "catboost")
                },
            },
        )

    aggregate_metrics = {
        m: compute_regression_metrics(
            oof_true,
            oof_preds[m],
            df["scene_id"].to_numpy(),
        )
        for m in ("zero", "ridge", "catboost")
    }

    result: dict[str, Any] = {
        "group_col": group_col,
        "n_splits": n_splits,
        "num_groups": int(df[group_col].nunique()),
        "target_mode": "inductive_training_baseline" if inductive_baseline else "stored_citywide_baseline",
        "target_col": target_col,
        "buffer_ring_k": buffer_ring_k,
        "features": features,
        "aggregate_metrics": aggregate_metrics,
        "folds": fold_reports,
    }
    if return_oof:
        result["oof_true"] = oof_true
        result["oof_preds"] = oof_preds
    return result


def run_temporal_loyo_cv(
    df: pd.DataFrame,
    *,
    feature_columns: Sequence[str],
    target_col: str = PRIMARY_TARGET_COLUMN,
    catboost_params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    features = list(validate_feature_columns(feature_columns))
    years = sorted(int(y) for y in df["year"].unique())

    oof_true = np.zeros(len(df), dtype=np.float64)
    oof_preds: dict[str, np.ndarray] = {
        m: np.zeros(len(df), dtype=np.float64) for m in ("zero", "ridge", "catboost")
    }
    per_year: list[dict[str, Any]] = []

    for yr in years:
        val_mask = df["year"] == yr
        train_mask = ~val_mask
        train_df = df.loc[train_mask]
        val_df = df.loc[val_mask]

        y_train = train_df[target_col].to_numpy(dtype=np.float64)
        y_val = val_df[target_col].to_numpy(dtype=np.float64)

        preds, diag = fit_and_predict_models(
            X_train=train_df[features],
            y_train=y_train,
            X_val=val_df[features],
            catboost_params=catboost_params,
        )
        oof_true[val_mask] = y_val
        for m in ("zero", "ridge", "catboost"):
            oof_preds[m][val_mask] = preds[m]

        per_year.append(
            {
                "year": yr,
                "scenes": int(val_df["scene_id"].nunique()),
                "val_rows": int(len(val_df)),
                "ridge_alpha": diag["ridge_alpha"],
                "metrics": {
                    m: compute_regression_metrics(
                        y_val,
                        preds[m],
                        val_df["scene_id"].to_numpy(),
                    )
                    for m in ("zero", "ridge", "catboost")
                },
            },
        )

    macro_avg: dict[str, dict[str, float | None]] = {}
    for m in ("zero", "ridge", "catboost"):
        macro_avg[m] = {}
        for metric_key in ("mae_c", "rmse_c", "r2", "within_scene_spearman", "within_scene_mean_centered_rmse_c"):
            vals = [
                float(yr_rec["metrics"][m][metric_key])
                for yr_rec in per_year
                if yr_rec["metrics"][m][metric_key] is not None
            ]
            macro_avg[m][metric_key] = round(float(np.mean(vals)), 4) if vals else None

    obs_weighted = {
        m: compute_regression_metrics(oof_true, oof_preds[m], df["scene_id"].to_numpy())
        for m in ("zero", "ridge", "catboost")
    }
    return {
        "note": (
            "Temporal LOYO holds out complete years/scenes but reuses known Bengaluru H3 "
            "locations across years; it tests inter-annual/synoptic generalization, not unseen neighborhoods."
        ),
        "per_year": per_year,
        "macro_average_across_years": macro_avg,
        "observation_weighted_overall": obs_weighted,
    }


def run_forward_holdout(
    df: pd.DataFrame,
    *,
    feature_columns: Sequence[str],
    target_col: str = PRIMARY_TARGET_COLUMN,
    test_year: int = 2025,
    catboost_params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    features = list(validate_feature_columns(feature_columns))
    train_df = df[df["year"] < test_year]
    val_df = df[df["year"] == test_year]
    y_train = train_df[target_col].to_numpy(dtype=np.float64)
    y_val = val_df[target_col].to_numpy(dtype=np.float64)

    preds, diag = fit_and_predict_models(
        X_train=train_df[features],
        y_train=y_train,
        X_val=val_df[features],
        catboost_params=catboost_params,
    )
    return {
        "train_years": sorted(int(y) for y in train_df["year"].unique()),
        "test_year": test_year,
        "train_rows": int(len(train_df)),
        "test_rows": int(len(val_df)),
        "test_scenes": int(val_df["scene_id"].nunique()),
        "ridge_alpha": diag["ridge_alpha"],
        "metrics": {
            m: compute_regression_metrics(y_val, preds[m], val_df["scene_id"].to_numpy())
            for m in ("zero", "ridge", "catboost")
        },
    }


def run_combined_spatio_temporal_cv(
    df: pd.DataFrame,
    *,
    feature_columns: Sequence[str],
    target_col: str = PRIMARY_TARGET_COLUMN,
    group_col: str = "h3_parent_r5",
    test_year: int = 2025,
    n_splits: int = 5,
    catboost_params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Train on years < test_year & other r5 folds; evaluate on test_year & held-out r5 fold."""
    features = list(validate_feature_columns(feature_columns))
    folds = assign_balanced_group_folds(df, group_col=group_col, n_splits=n_splits)

    test_year_mask = df["year"].to_numpy() == test_year
    st_true: list[np.ndarray] = []
    st_sids: list[np.ndarray] = []
    st_preds: dict[str, list[np.ndarray]] = {m: [] for m in ("zero", "ridge", "catboost")}
    fold_details: list[dict[str, Any]] = []

    for f in range(n_splits):
        val_mask = test_year_mask & (folds == f)
        train_mask = (~test_year_mask) & (folds != f)
        train_df = df.loc[train_mask]
        val_df = df.loc[val_mask]
        if len(val_df) == 0:
            continue

        # Hard leakage guards: zero H3 cell overlap AND zero scene/year overlap!
        if set(train_df["h3_cell_id"].unique()) & set(val_df["h3_cell_id"].unique()):
            raise AssertionError("Cell leakage in combined spatio-temporal split!")
        if set(train_df["scene_id"].unique()) & set(val_df["scene_id"].unique()):
            raise AssertionError("Scene leakage in combined spatio-temporal split!")

        y_train = train_df[target_col].to_numpy(dtype=np.float64)
        y_val = val_df[target_col].to_numpy(dtype=np.float64)
        preds, diag = fit_and_predict_models(
            X_train=train_df[features],
            y_train=y_train,
            X_val=val_df[features],
            catboost_params=catboost_params,
        )

        st_true.append(y_val)
        st_sids.append(val_df["scene_id"].to_numpy())
        for m in ("zero", "ridge", "catboost"):
            st_preds[m].append(preds[m])

        fold_details.append(
            {
                "fold": f,
                "train_rows": int(len(train_df)),
                "val_rows": int(len(val_df)),
                "val_cells": int(val_df["h3_cell_id"].nunique()),
                "ridge_alpha": diag["ridge_alpha"],
                "metrics": {
                    m: compute_regression_metrics(y_val, preds[m], val_df["scene_id"].to_numpy())
                    for m in ("zero", "ridge", "catboost")
                },
            },
        )

    all_y = np.concatenate(st_true)
    all_sids = np.concatenate(st_sids)
    aggregate = {
        m: compute_regression_metrics(all_y, np.concatenate(st_preds[m]), all_sids)
        for m in ("zero", "ridge", "catboost")
    }
    return {
        "group_col": group_col,
        "test_year": test_year,
        "train_years": sorted(int(y) for y in df[df["year"] < test_year]["year"].unique()),
        "aggregate_metrics": aggregate,
        "folds": fold_details,
    }


def run_error_analysis(
    df: pd.DataFrame,
    y_true: np.ndarray,
    y_pred: np.ndarray,
) -> dict[str, Any]:
    work = pd.DataFrame(
        {
            "year": df["year"].to_numpy(),
            "dominant_land_cover": df["dominant_land_cover"].to_numpy(),
            "y_true": y_true,
            "y_pred": y_pred,
            "err": y_pred - y_true,
        },
    )

    def summarize(group_col: str) -> list[dict[str, Any]]:
        rows = []
        for grp, sub in work.groupby(group_col, sort=True):
            e = sub["err"].to_numpy(dtype=np.float64)
            rows.append(
                {
                    group_col: int(grp) if group_col == "year" else str(grp),
                    "n": int(len(sub)),
                    "mean_true_c": round(float(sub["y_true"].mean()), 3),
                    "mean_pred_c": round(float(sub["y_pred"].mean()), 3),
                    "bias_c": round(float(np.mean(e)), 3),
                    "mae_c": round(float(np.mean(np.abs(e))), 3),
                    "rmse_c": round(float(np.sqrt(np.mean(e ** 2))), 3),
                },
            )
        return rows

    return {
        "by_year": summarize("year"),
        "by_dominant_land_cover": summarize("dominant_land_cover"),
    }


def run_full_stage2b_experiment(
    df: pd.DataFrame,
    *,
    experiments_dir: Path = DEFAULT_EXPERIMENTS_DIR,
    catboost_params: dict[str, Any] | None = None,
    save_artifacts: bool = True,
) -> dict[str, Any]:
    started = time.perf_counter()
    terrestrial_df, water_heavy_df = split_terrestrial_and_water_heavy(df)

    # 1. Primary spatial CV (h3_parent_r5, core 8 features): stored target & inductive target
    r5_stored = run_spatial_cv(
        terrestrial_df,
        feature_columns=CORE_ML_FEATURES,
        target_col=PRIMARY_TARGET_COLUMN,
        raw_lst_col="lst_median_c",
        group_col="h3_parent_r5",
        n_splits=5,
        inductive_baseline=False,
        catboost_params=catboost_params,
        return_oof=True,
    )
    r5_inductive = run_spatial_cv(
        terrestrial_df,
        feature_columns=CORE_ML_FEATURES,
        target_col=PRIMARY_TARGET_COLUMN,
        raw_lst_col="lst_median_c",
        group_col="h3_parent_r5",
        n_splits=5,
        inductive_baseline=True,
        catboost_params=catboost_params,
    )
    # 2. Spatial-buffer sensitivity check (exclude 2-ring ~2km H3 r8 border cells from training)
    r5_buffered = run_spatial_cv(
        terrestrial_df,
        feature_columns=CORE_ML_FEATURES,
        target_col=PRIMARY_TARGET_COLUMN,
        raw_lst_col="lst_median_c",
        group_col="h3_parent_r5",
        n_splits=5,
        inductive_baseline=True,
        buffer_ring_k=2,
        catboost_params=catboost_params,
    )
    # 3. Secondary spatial grouping sensitivity check (h3_parent_r6)
    r6_stored = run_spatial_cv(
        terrestrial_df,
        feature_columns=CORE_ML_FEATURES,
        target_col=PRIMARY_TARGET_COLUMN,
        raw_lst_col="lst_median_c",
        group_col="h3_parent_r6",
        n_splits=5,
        inductive_baseline=False,
        catboost_params=catboost_params,
    )
    # 4. Secondary target check (delta_lst_mean_c under r5 spatial CV)
    r5_mean_target_stored = run_spatial_cv(
        terrestrial_df,
        feature_columns=CORE_ML_FEATURES,
        target_col=SECONDARY_TARGET_COLUMN,
        raw_lst_col="lst_mean_c",
        group_col="h3_parent_r5",
        n_splits=5,
        inductive_baseline=False,
        catboost_params=catboost_params,
    )
    # 5. Temporal validation (LOYO + 2025 forward holdout) & combined spatio-temporal check
    temporal_loyo = run_temporal_loyo_cv(
        terrestrial_df,
        feature_columns=CORE_ML_FEATURES,
        target_col=PRIMARY_TARGET_COLUMN,
        catboost_params=catboost_params,
    )
    forward_2025 = run_forward_holdout(
        terrestrial_df,
        feature_columns=CORE_ML_FEATURES,
        target_col=PRIMARY_TARGET_COLUMN,
        test_year=2025,
        catboost_params=catboost_params,
    )
    spatio_temporal_2025 = run_combined_spatio_temporal_cv(
        terrestrial_df,
        feature_columns=CORE_ML_FEATURES,
        target_col=PRIMARY_TARGET_COLUMN,
        group_col="h3_parent_r5",
        test_year=2025,
        n_splits=5,
        catboost_params=catboost_params,
    )
    # 6. Controlled feature ablations (under primary r5 spatial CV: stored & inductive)
    ablation_entropy_stored = run_spatial_cv(
        terrestrial_df,
        feature_columns=ABLATION_ENTROPY_FEATURES,
        target_col=PRIMARY_TARGET_COLUMN,
        group_col="h3_parent_r5",
        n_splits=5,
        inductive_baseline=False,
        catboost_params=catboost_params,
    )
    ablation_entropy_inductive = run_spatial_cv(
        terrestrial_df,
        feature_columns=ABLATION_ENTROPY_FEATURES,
        target_col=PRIMARY_TARGET_COLUMN,
        group_col="h3_parent_r5",
        n_splits=5,
        inductive_baseline=True,
        catboost_params=catboost_params,
    )
    ablation_doy_stored = run_spatial_cv(
        terrestrial_df,
        feature_columns=ABLATION_DOY_FEATURES,
        target_col=PRIMARY_TARGET_COLUMN,
        group_col="h3_parent_r5",
        n_splits=5,
        inductive_baseline=False,
        catboost_params=catboost_params,
    )
    ablation_doy_inductive = run_spatial_cv(
        terrestrial_df,
        feature_columns=ABLATION_DOY_FEATURES,
        target_col=PRIMARY_TARGET_COLUMN,
        group_col="h3_parent_r5",
        n_splits=5,
        inductive_baseline=True,
        catboost_params=catboost_params,
    )

    # 7. Error analysis from primary r5 spatial OOF CatBoost predictions
    error_analysis = run_error_analysis(
        terrestrial_df,
        r5_stored.pop("oof_true"),
        r5_stored.pop("oof_preds")["catboost"],
    )

    # 8. Fit full terrestrial reference models & evaluate water-heavy OOD stress test
    core_cols = list(CORE_ML_FEATURES)
    X_terr = terrestrial_df[core_cols]
    y_terr = terrestrial_df[PRIMARY_TARGET_COLUMN].to_numpy(dtype=np.float64)

    ridge_full = build_ridge_pipeline()
    ridge_full.fit(X_terr.to_numpy(dtype=np.float64), y_terr)

    cb_full = build_catboost_model(catboost_params)
    cb_full.fit(X_terr, y_terr)

    water_ood_report: dict[str, Any] = {"n": int(len(water_heavy_df))}
    if len(water_heavy_df) > 0:
        X_wat = water_heavy_df[core_cols]
        y_wat = water_heavy_df[PRIMARY_TARGET_COLUMN].to_numpy(dtype=np.float64)
        sids_wat = water_heavy_df["scene_id"].to_numpy()
        water_ood_report["metrics"] = {
            "zero": compute_regression_metrics(y_wat, np.zeros(len(y_wat)), sids_wat),
            "ridge": compute_regression_metrics(
                y_wat,
                ridge_full.predict(X_wat.to_numpy(dtype=np.float64)),
                sids_wat,
            ),
            "catboost": compute_regression_metrics(y_wat, cb_full.predict(X_wat), sids_wat),
        }

    report: dict[str, Any] = {
        "schema_version": "bengaluru_lst_stage2b_experiment_v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "runtime_s": round(time.perf_counter() - started, 2),
        "dataset": {
            "total_rows": int(len(df)),
            "terrestrial_rows": int(len(terrestrial_df)),
            "water_heavy_rows": int(len(water_heavy_df)),
            "unique_terrestrial_cells": int(terrestrial_df["h3_cell_id"].nunique()),
            "unique_water_heavy_cells": int(water_heavy_df["h3_cell_id"].nunique()),
            "unique_scenes": int(df["scene_id"].nunique()),
            "missing_by_core_feature_terrestrial": {
                col: int(terrestrial_df[col].isna().sum()) for col in core_cols
            },
        },
        "hyperparameters": {
            "ridge": {
                "imputer": "SimpleImputer(strategy='median', add_indicator=True) [fit inside train fold only]",
                "scaler": "StandardScaler() [fit inside train fold only]",
                "alphas": list(RIDGE_ALPHAS),
                "full_terrestrial_selected_alpha": float(ridge_full.named_steps["ridge"].alpha_),
            },
            "catboost": {**CATBOOST_PARAMS, **(catboost_params or {})},
        },
        "spatial_cv_r5_stored": r5_stored,
        "spatial_cv_r5_inductive": r5_inductive,
        "spatial_cv_r5_buffered_2ring_inductive": r5_buffered,
        "spatial_cv_r6_stored": r6_stored,
        "spatial_cv_r5_secondary_target_mean_stored": r5_mean_target_stored,
        "temporal_loyo_cv": temporal_loyo,
        "temporal_forward_2025": forward_2025,
        "combined_spatio_temporal_2025": spatio_temporal_2025,
        "ablations_r5": {
            "core_8_stored": r5_stored["aggregate_metrics"],
            "core_8_inductive": r5_inductive["aggregate_metrics"],
            "core_plus_entropy_stored": ablation_entropy_stored["aggregate_metrics"],
            "core_plus_entropy_inductive": ablation_entropy_inductive["aggregate_metrics"],
            "core_plus_doy_stored": ablation_doy_stored["aggregate_metrics"],
            "core_plus_doy_inductive": ablation_doy_inductive["aggregate_metrics"],
        },
        "water_heavy_ood_stress_test": water_ood_report,
        "error_analysis_catboost_r5_oof": error_analysis,
        "ridge_full_coefficients": {
            col: round(float(coef), 4)
            for col, coef in zip(
                core_cols,
                ridge_full.named_steps["ridge"].coef_[: len(core_cols)],
            )
        },
    }

    if save_artifacts:
        experiments_dir.mkdir(parents=True, exist_ok=True)
        cb_path = experiments_dir / "catboost_core8_terrestrial.cbm"
        cb_full.save_model(str(cb_path))

        ridge_path = experiments_dir / "ridge_core8_terrestrial.pkl"
        with ridge_path.open("wb") as fh:
            pickle.dump(ridge_full, fh)

        report["artifacts"] = {
            "catboost_model": str(cb_path),
            "ridge_model": str(ridge_path),
            "report_json": str(experiments_dir / "stage2b_experiment_report.json"),
        }
        report_path = experiments_dir / "stage2b_experiment_report.json"
        tmp_path = report_path.with_suffix(".json.tmp")
        tmp_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        os.replace(tmp_path, report_path)

    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run Stage 2B Bengaluru Landsat LST offline training and validation experiments.",
    )
    parser.add_argument("--ml-cache-dir", type=Path, default=DEFAULT_ML_CACHE_DIR)
    parser.add_argument("--experiments-dir", type=Path, default=DEFAULT_EXPERIMENTS_DIR)
    parser.add_argument("--h3-resolution", type=int, default=8)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    df = load_bengaluru_lst_feature_dataset(
        ml_cache_dir=args.ml_cache_dir,
        h3_resolution=args.h3_resolution,
    )
    report = run_full_stage2b_experiment(
        df,
        experiments_dir=args.experiments_dir,
        save_artifacts=True,
    )
    print(json.dumps(
        {
            "runtime_s": report["runtime_s"],
            "dataset": report["dataset"],
            "spatial_r5_stored": report["spatial_cv_r5_stored"]["aggregate_metrics"],
            "spatial_r5_inductive": report["spatial_cv_r5_inductive"]["aggregate_metrics"],
            "spatial_r5_buffered_2ring": report["spatial_cv_r5_buffered_2ring_inductive"]["aggregate_metrics"],
            "spatial_r6_stored": report["spatial_cv_r6_stored"]["aggregate_metrics"],
            "temporal_loyo_macro": report["temporal_loyo_cv"]["macro_average_across_years"],
            "temporal_forward_2025": report["temporal_forward_2025"]["metrics"],
            "combined_spatio_temporal_2025": report["combined_spatio_temporal_2025"]["aggregate_metrics"],
            "ablations_r5": report["ablations_r5"],
            "water_heavy_ood": report["water_heavy_ood_stress_test"],
            "artifacts": report.get("artifacts"),
        },
        indent=2,
    ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
