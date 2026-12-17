"""Stage 2C — Systematic Nested Hyperparameter Optimisation: Ridge vs CatBoost.

Evaluates Ridge and CatBoost on identical terrestrial Bengaluru Landsat LST
observations (8 core features, target delta_lst_median_c) using strict nested
spatial cross-validation:

1. Buffered Spatial r5 Evaluation (5 outer folds, 2-ring H3 buffer, inductive
   training-only scene baselines):
   - Inner 3-fold spatially grouped (h3_parent_r5) CV selects hyperparameters
     independently inside each outer buffered training fold.
   - Outer buffered fold evaluates the selected model strictly out-of-sample.

2. Combined 2025 Spatio-Temporal Evaluation (5 outer folds):
   - Outer training data strictly excludes all 2025 rows AND held-out r5 groups.
   - Inner 3-fold spatially grouped CV selects hyperparameters strictly within
     each fold's 2021-2024 training data (zero 2025 observations ever touch
     tuning or early stopping).
   - Outer fold evaluates on held-out 2025 rows in the held-out r5 groups.

All Stage 2B artefacts in backend/data/cache/lst/bengaluru/ml/experiments/ are
preserved untouched. All Stage 2C outputs are written under:
  backend/data/cache/lst/bengaluru/ml/stage2c_hpo/
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import pickle
import sys
import time
from typing import Any, Sequence

import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

try:
    from app.services.urban_lst_features import (
        CORE_ML_FEATURES,
        DEFAULT_ML_CACHE_DIR,
        PRIMARY_TARGET_COLUMN,
        load_bengaluru_lst_feature_dataset,
        split_terrestrial_and_water_heavy,
        validate_feature_columns,
    )
    from scripts.train_bengaluru_lst_model import (
        DEFAULT_EXPERIMENTS_DIR,
        assign_balanced_group_folds,
        compute_inductive_scene_targets,
        compute_regression_metrics,
        compute_spatial_buffer_excluded_cells,
        min_train_to_val_distance_km,
    )
except ModuleNotFoundError:
    sys.path.append(str(Path(__file__).resolve().parents[1]))
    from app.services.urban_lst_features import (
        CORE_ML_FEATURES,
        DEFAULT_ML_CACHE_DIR,
        PRIMARY_TARGET_COLUMN,
        load_bengaluru_lst_feature_dataset,
        split_terrestrial_and_water_heavy,
        validate_feature_columns,
    )
    from scripts.train_bengaluru_lst_model import (
        DEFAULT_EXPERIMENTS_DIR,
        assign_balanced_group_folds,
        compute_inductive_scene_targets,
        compute_regression_metrics,
        compute_spatial_buffer_excluded_cells,
        min_train_to_val_distance_km,
    )


DEFAULT_STAGE2C_DIR = DEFAULT_ML_CACHE_DIR / "stage2c_hpo"
DEFAULT_SEED = 42
DEFAULT_CATBOOST_THREADS = min(8, max(1, (os.cpu_count() or 4) // 2))
EARLY_STOPPING_ROUNDS = 50

# Ridge search space: 17 log-spaced alphas [1e-4, 1e4] x 8 preprocessing variants = 136 configs
RIDGE_ALPHA_GRID: tuple[float, ...] = tuple(
    float(f"{val:.6g}") for val in np.geomspace(1e-4, 1e4, 17)
)
RIDGE_PREPROC_VARIANTS: tuple[dict[str, bool], ...] = (
    {"fit_intercept": True, "scale": True, "add_indicator": True},
    {"fit_intercept": True, "scale": True, "add_indicator": False},
    {"fit_intercept": True, "scale": False, "add_indicator": True},
    {"fit_intercept": True, "scale": False, "add_indicator": False},
    {"fit_intercept": False, "scale": True, "add_indicator": True},
    {"fit_intercept": False, "scale": True, "add_indicator": False},
    {"fit_intercept": False, "scale": False, "add_indicator": True},
    {"fit_intercept": False, "scale": False, "add_indicator": False},
)

# CatBoost search space (Part 3)
CATBOOST_SEARCH_SPACE: dict[str, list[Any]] = {
    "depth": [3, 4, 5, 6, 8, 10],
    "learning_rate": [0.01, 0.03, 0.05, 0.08, 0.10],
    "iterations": [300, 500, 800, 1200],
    "l2_leaf_reg": [1.0, 3.0, 5.0, 10.0, 20.0],
    "random_strength": [0.0, 0.5, 1.0, 2.0],
    "min_data_in_leaf": [5, 10, 20, 50],
}


def generate_ridge_candidates(
    alphas: Sequence[float] = RIDGE_ALPHA_GRID,
    variants: Sequence[dict[str, bool]] = RIDGE_PREPROC_VARIANTS,
) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    for var in variants:
        for alpha in alphas:
            candidates.append(
                {
                    "alpha": float(alpha),
                    "fit_intercept": bool(var["fit_intercept"]),
                    "scale": bool(var["scale"]),
                    "add_indicator": bool(var["add_indicator"]),
                },
            )
    return candidates


def generate_catboost_random_candidates(
    n_candidates: int = 30,
    seed: int = DEFAULT_SEED,
    space: dict[str, list[Any]] | None = None,
) -> list[dict[str, Any]]:
    """Deterministic seeded random search without duplicates across the full CatBoost space."""
    grid = space or CATBOOST_SEARCH_SPACE
    rng = np.random.default_rng(seed)
    seen: set[tuple[Any, ...]] = set()
    candidates: list[dict[str, Any]] = []
    keys = ["depth", "learning_rate", "iterations", "l2_leaf_reg", "random_strength", "min_data_in_leaf"]

    max_attempts = max(1000, n_candidates * 50)
    attempts = 0
    while len(candidates) < n_candidates and attempts < max_attempts:
        attempts += 1
        choice = {k: grid[k][int(rng.integers(0, len(grid[k])))] for k in keys}
        sig = tuple(choice[k] for k in keys)
        if sig in seen:
            continue
        seen.add(sig)
        candidates.append(choice)
    return candidates


def generate_catboost_refined_candidates(
    top_configs: Sequence[dict[str, Any]],
    *,
    n_candidates: int = 10,
    seed: int = DEFAULT_SEED + 100,
    already_evaluated: Sequence[dict[str, Any]] = (),
) -> list[dict[str, Any]]:
    """Generate a narrower second-stage search around the top Round-1 CatBoost configs."""
    keys = ["depth", "learning_rate", "iterations", "l2_leaf_reg", "random_strength", "min_data_in_leaf"]
    seen = {tuple(cfg[k] for k in keys) for cfg in already_evaluated}

    # Build narrowed neighbor pools from top 3 configs
    narrow_space: dict[str, list[Any]] = {}
    for k in keys:
        full_vals = CATBOOST_SEARCH_SPACE[k]
        selected_indices = sorted(
            {full_vals.index(cfg[k]) for cfg in top_configs[:3] if cfg[k] in full_vals}
        )
        neighbor_indices: set[int] = set()
        for idx in selected_indices:
            for offset in (-1, 0, 1):
                j = idx + offset
                if 0 <= j < len(full_vals):
                    neighbor_indices.add(j)
        narrow_space[k] = [full_vals[j] for j in sorted(neighbor_indices)] or list(full_vals)

    rng = np.random.default_rng(seed)
    refined: list[dict[str, Any]] = []
    attempts = 0
    while len(refined) < n_candidates and attempts < 1000:
        attempts += 1
        choice = {k: narrow_space[k][int(rng.integers(0, len(narrow_space[k])))] for k in keys}
        sig = tuple(choice[k] for k in keys)
        if sig in seen:
            continue
        seen.add(sig)
        refined.append(choice)
    return refined


def build_ridge_from_config(cfg: dict[str, Any]) -> Pipeline:
    steps: list[tuple[str, Any]] = [
        ("imputer", SimpleImputer(strategy="median", add_indicator=bool(cfg["add_indicator"]))),
    ]
    if bool(cfg["scale"]):
        steps.append(("scaler", StandardScaler()))
    steps.append(
        (
            "ridge",
            Ridge(
                alpha=float(cfg["alpha"]),
                fit_intercept=bool(cfg["fit_intercept"]),
                random_state=DEFAULT_SEED,
            ),
        ),
    )
    return Pipeline(steps=steps)


def build_catboost_from_config(
    cfg: dict[str, Any],
    *,
    iterations_override: int | None = None,
    thread_count: int = DEFAULT_CATBOOST_THREADS,
):
    from catboost import CatBoostRegressor

    return CatBoostRegressor(
        loss_function="RMSE",
        iterations=int(iterations_override if iterations_override is not None else cfg["iterations"]),
        depth=int(cfg["depth"]),
        learning_rate=float(cfg["learning_rate"]),
        l2_leaf_reg=float(cfg["l2_leaf_reg"]),
        random_strength=float(cfg["random_strength"]),
        min_data_in_leaf=int(cfg["min_data_in_leaf"]),
        random_seed=DEFAULT_SEED,
        thread_count=int(thread_count),
        allow_writing_files=False,
        verbose=False,
    )


def prepare_inner_spatial_splits(
    train_df: pd.DataFrame,
    *,
    group_col: str = "h3_parent_r5",
    n_inner_splits: int = 3,
    inductive_baseline: bool = True,
    raw_lst_col: str = "lst_median_c",
    target_col: str = PRIMARY_TARGET_COLUMN,
) -> list[dict[str, Any]]:
    """Precompute identical inner spatially grouped splits shared by Ridge and CatBoost."""
    inner_folds = assign_balanced_group_folds(train_df, group_col=group_col, n_splits=n_inner_splits)
    splits: list[dict[str, Any]] = []
    for k in range(n_inner_splits):
        val_mask = inner_folds == k
        tr_mask = ~val_mask
        in_tr = train_df.loc[tr_mask]
        in_va = train_df.loc[val_mask]

        # Enforce zero spatial group or H3 cell overlap in inner CV
        if set(in_tr[group_col].unique()) & set(in_va[group_col].unique()):
            raise AssertionError(f"Inner spatial group leakage on fold {k}!")
        if set(in_tr["h3_cell_id"].unique()) & set(in_va["h3_cell_id"].unique()):
            raise AssertionError(f"Inner H3 cell leakage on fold {k}!")

        if inductive_baseline:
            y_tr, y_va, _ = compute_inductive_scene_targets(
                in_tr,
                in_va,
                raw_lst_col=raw_lst_col,
            )
        else:
            y_tr = in_tr[target_col].to_numpy(dtype=np.float64)
            y_va = in_va[target_col].to_numpy(dtype=np.float64)

        splits.append(
            {
                "inner_fold": k,
                "train_df": in_tr,
                "val_df": in_va,
                "y_train": y_tr,
                "y_val": y_va,
                "val_scene_ids": in_va["scene_id"].to_numpy(),
            },
        )
    return splits


def evaluate_ridge_candidates_on_inner_splits(
    splits: list[dict[str, Any]],
    *,
    features: list[str],
    candidates: list[dict[str, Any]],
) -> tuple[dict[str, Any], list[dict[str, Any]], bool]:
    """Evaluate all Ridge candidates on identical inner splits; expand alpha if on boundary."""
    all_y_val = np.concatenate([s["y_val"] for s in splits])
    all_sids = np.concatenate([s["val_scene_ids"] for s in splits])

    # Pre-extract arrays once per inner split for speed
    split_arrays = [
        (
            s["train_df"][features].to_numpy(dtype=np.float64),
            s["y_train"],
            s["val_df"][features].to_numpy(dtype=np.float64),
        )
        for s in splits
    ]

    def eval_list(cand_list: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for cfg in cand_list:
            preds_list = []
            for X_tr, y_tr, X_va in split_arrays:
                model = build_ridge_from_config(cfg)
                model.fit(X_tr, y_tr)
                preds_list.append(model.predict(X_va))
            pooled_preds = np.concatenate(preds_list)
            metrics = compute_regression_metrics(all_y_val, pooled_preds, all_sids)
            out.append({"config": cfg, "inner_metrics": metrics})
        return out

    results = eval_list(candidates)
    results.sort(key=lambda item: float(item["inner_metrics"]["rmse_c"]))
    best = results[0]

    # Boundary-expansion check on alpha
    alphas_seen = sorted({c["alpha"] for c in candidates})
    min_a, max_a = alphas_seen[0], alphas_seen[-1]
    expanded = False
    best_alpha = best["config"]["alpha"]
    if math.isclose(best_alpha, min_a, rel_tol=1e-6) or math.isclose(best_alpha, max_a, rel_tol=1e-6):
        expanded = True
        extra_alphas = (
            [1e-6, 3.16e-6, 1e-5, 3.16e-5]
            if math.isclose(best_alpha, min_a, rel_tol=1e-6)
            else [3.16e4, 1e5, 3.16e5, 1e6]
        )
        extra_cands = [
            {**best["config"], "alpha": float(a)} for a in extra_alphas
        ]
        extra_results = eval_list(extra_cands)
        results.extend(extra_results)
        results.sort(key=lambda item: float(item["inner_metrics"]["rmse_c"]))
        best = results[0]

    return best, results, expanded


def evaluate_catboost_candidates_on_inner_splits(
    splits: list[dict[str, Any]],
    *,
    features: list[str],
    candidates: list[dict[str, Any]],
    early_stopping_rounds: int = EARLY_STOPPING_ROUNDS,
    thread_count: int = DEFAULT_CATBOOST_THREADS,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Evaluate CatBoost candidates on identical inner splits with inner-only early stopping."""
    all_y_val = np.concatenate([s["y_val"] for s in splits])
    all_sids = np.concatenate([s["val_scene_ids"] for s in splits])

    split_dfs = [
        (s["train_df"][features], s["y_train"], s["val_df"][features], s["y_val"])
        for s in splits
    ]

    results: list[dict[str, Any]] = []
    for cfg in candidates:
        preds_list = []
        best_iters: list[int] = []
        for X_tr, y_tr, X_va, y_va in split_dfs:
            model = build_catboost_from_config(cfg, thread_count=thread_count)
            model.fit(
                X_tr,
                y_tr,
                eval_set=(X_va, y_va),
                early_stopping_rounds=early_stopping_rounds,
                use_best_model=True,
                verbose=False,
            )
            best_iter = model.get_best_iteration()
            selected_iter = int(best_iter + 1) if best_iter is not None and best_iter >= 0 else int(cfg["iterations"])
            best_iters.append(selected_iter)
            preds_list.append(model.predict(X_va))

        pooled_preds = np.concatenate(preds_list)
        metrics = compute_regression_metrics(all_y_val, pooled_preds, all_sids)
        median_best_iter = max(10, int(round(float(np.median(best_iters)))))
        results.append(
            {
                "config": cfg,
                "inner_best_iterations": best_iters,
                "selected_iterations": median_best_iter,
                "inner_metrics": metrics,
            },
        )

    results.sort(key=lambda item: float(item["inner_metrics"]["rmse_c"]))
    return results[0], results


def summarize_fold_metrics(fold_reports: list[dict[str, Any]], model_key: str) -> dict[str, dict[str, float | None]]:
    summary: dict[str, dict[str, float | None]] = {}
    for metric_key in ("mae_c", "rmse_c", "r2", "within_scene_spearman", "within_scene_mean_centered_rmse_c"):
        vals = [
            float(f["metrics"][model_key][metric_key])
            for f in fold_reports
            if f["metrics"][model_key][metric_key] is not None
        ]
        if vals:
            summary[metric_key] = {
                "mean": round(float(np.mean(vals)), 4),
                "std": round(float(np.std(vals, ddof=1)) if len(vals) > 1 else 0.0, 4),
            }
        else:
            summary[metric_key] = {"mean": None, "std": None}
    return summary


def run_nested_buffered_spatial_hpo(
    terrestrial_df: pd.DataFrame,
    *,
    features: list[str],
    ridge_candidates: list[dict[str, Any]],
    catboost_candidates: list[dict[str, Any]],
    n_outer_splits: int = 5,
    n_inner_splits: int = 3,
    buffer_ring_k: int = 2,
    early_stopping_rounds: int = EARLY_STOPPING_ROUNDS,
    thread_count: int = DEFAULT_CATBOOST_THREADS,
) -> dict[str, Any]:
    """Strict nested 5-fold buffered spatial r5 CV (inductive training-only baselines)."""
    started = time.perf_counter()
    outer_folds = assign_balanced_group_folds(
        terrestrial_df,
        group_col="h3_parent_r5",
        n_splits=n_outer_splits,
    )

    oof_true = np.zeros(len(terrestrial_df), dtype=np.float64)
    oof_preds: dict[str, np.ndarray] = {
        m: np.zeros(len(terrestrial_df), dtype=np.float64)
        for m in ("zero", "ridge", "catboost")
    }
    fold_reports: list[dict[str, Any]] = []
    ridge_fold_configs: list[dict[str, Any]] = []
    cb_fold_configs: list[dict[str, Any]] = []
    ridge_inner_logs: list[dict[str, Any]] = []
    cb_inner_logs: list[dict[str, Any]] = []

    for f in range(n_outer_splits):
        val_mask = outer_folds == f
        train_mask = ~val_mask
        val_df = terrestrial_df.loc[val_mask]
        train_df_raw = terrestrial_df.loc[train_mask]

        val_cells = set(val_df["h3_cell_id"].unique())
        if val_cells & set(train_df_raw["h3_cell_id"].unique()):
            raise AssertionError(f"Outer cell leakage in buffered spatial fold {f}!")

        buffer_cells = compute_spatial_buffer_excluded_cells(list(val_cells), ring_k=buffer_ring_k)
        keep_train = ~train_df_raw["h3_cell_id"].isin(buffer_cells)
        dropped_buffer_rows = int((~keep_train).sum())
        train_df = train_df_raw.loc[keep_train]

        # Outer inductive targets (computed strictly from outer buffered train_df only!)
        y_outer_train, y_outer_val, _ = compute_inductive_scene_targets(
            train_df,
            val_df,
            raw_lst_col="lst_median_c",
        )

        # Identical 3-fold inner spatial splits for Ridge and CatBoost
        inner_splits = prepare_inner_spatial_splits(
            train_df,
            group_col="h3_parent_r5",
            n_inner_splits=n_inner_splits,
            inductive_baseline=True,
            raw_lst_col="lst_median_c",
        )

        best_ridge, ridge_res, ridge_expanded = evaluate_ridge_candidates_on_inner_splits(
            inner_splits,
            features=features,
            candidates=ridge_candidates,
        )
        best_cb, cb_res = evaluate_catboost_candidates_on_inner_splits(
            inner_splits,
            features=features,
            candidates=catboost_candidates,
            early_stopping_rounds=early_stopping_rounds,
            thread_count=thread_count,
        )

        ridge_fold_configs.append(best_ridge["config"])
        cb_fold_configs.append({**best_cb["config"], "selected_iterations": best_cb["selected_iterations"]})
        ridge_inner_logs.append(
            {
                "outer_fold": f,
                "alpha_boundary_expanded": ridge_expanded,
                "best": best_ridge,
                "top_5": ridge_res[:5],
            },
        )
        cb_inner_logs.append(
            {
                "outer_fold": f,
                "best": best_cb,
                "top_5": cb_res[:5],
            },
        )

        # Refit selected configs on the full outer buffered training fold
        ridge_model = build_ridge_from_config(best_ridge["config"])
        ridge_model.fit(train_df[features].to_numpy(dtype=np.float64), y_outer_train)
        pred_ridge = ridge_model.predict(val_df[features].to_numpy(dtype=np.float64))

        cb_model = build_catboost_from_config(
            best_cb["config"],
            iterations_override=best_cb["selected_iterations"],
            thread_count=thread_count,
        )
        cb_model.fit(train_df[features], y_outer_train)
        pred_cb = cb_model.predict(val_df[features])

        pred_zero = np.zeros(len(val_df), dtype=np.float64)
        oof_true[val_mask] = y_outer_val
        oof_preds["zero"][val_mask] = pred_zero
        oof_preds["ridge"][val_mask] = pred_ridge
        oof_preds["catboost"][val_mask] = pred_cb

        dist_stats = min_train_to_val_distance_km(train_df, val_df)
        fold_reports.append(
            {
                "fold": f,
                "train_rows": int(len(train_df)),
                "val_rows": int(len(val_df)),
                "train_cells": int(train_df["h3_cell_id"].nunique()),
                "val_cells": int(len(val_cells)),
                "val_r5_groups": int(val_df["h3_parent_r5"].nunique()),
                "dropped_buffer_rows": dropped_buffer_rows,
                "min_train_to_val_distance_km": dist_stats,
                "selected_ridge_config": best_ridge["config"],
                "ridge_inner_rmse_c": best_ridge["inner_metrics"]["rmse_c"],
                "selected_catboost_config": best_cb["config"],
                "catboost_selected_iterations": best_cb["selected_iterations"],
                "catboost_inner_best_iterations": best_cb["inner_best_iterations"],
                "catboost_inner_rmse_c": best_cb["inner_metrics"]["rmse_c"],
                "metrics": {
                    "zero": compute_regression_metrics(y_outer_val, pred_zero, val_df["scene_id"].to_numpy()),
                    "ridge": compute_regression_metrics(y_outer_val, pred_ridge, val_df["scene_id"].to_numpy()),
                    "catboost": compute_regression_metrics(y_outer_val, pred_cb, val_df["scene_id"].to_numpy()),
                },
            },
        )

    pooled_metrics = {
        m: compute_regression_metrics(oof_true, oof_preds[m], terrestrial_df["scene_id"].to_numpy())
        for m in ("zero", "ridge", "catboost")
    }
    fold_mean_std = {
        m: summarize_fold_metrics(fold_reports, m)
        for m in ("zero", "ridge", "catboost")
    }
    return {
        "runtime_s": round(time.perf_counter() - started, 2),
        "n_outer_splits": n_outer_splits,
        "n_inner_splits": n_inner_splits,
        "buffer_ring_k": buffer_ring_k,
        "target_mode": "inductive_training_baseline",
        "pooled_metrics": pooled_metrics,
        "fold_mean_std": fold_mean_std,
        "folds": fold_reports,
        "ridge_selected_per_fold": ridge_fold_configs,
        "catboost_selected_per_fold": cb_fold_configs,
        "ridge_inner_search_logs": ridge_inner_logs,
        "catboost_inner_search_logs": cb_inner_logs,
    }


def run_nested_combined_spatio_temporal_hpo(
    terrestrial_df: pd.DataFrame,
    *,
    features: list[str],
    ridge_candidates: list[dict[str, Any]],
    catboost_candidates: list[dict[str, Any]],
    test_year: int = 2025,
    n_outer_splits: int = 5,
    n_inner_splits: int = 3,
    early_stopping_rounds: int = EARLY_STOPPING_ROUNDS,
    thread_count: int = DEFAULT_CATBOOST_THREADS,
) -> dict[str, Any]:
    """Strict nested 5-fold combined spatio-temporal CV (zero 2025 data in tuning/early stopping)."""
    started = time.perf_counter()
    outer_folds = assign_balanced_group_folds(
        terrestrial_df,
        group_col="h3_parent_r5",
        n_splits=n_outer_splits,
    )
    test_year_mask = terrestrial_df["year"].to_numpy() == test_year

    st_true: list[np.ndarray] = []
    st_sids: list[np.ndarray] = []
    st_preds: dict[str, list[np.ndarray]] = {m: [] for m in ("zero", "ridge", "catboost")}
    fold_reports: list[dict[str, Any]] = []
    ridge_fold_configs: list[dict[str, Any]] = []
    cb_fold_configs: list[dict[str, Any]] = []

    for f in range(n_outer_splits):
        val_mask = test_year_mask & (outer_folds == f)
        train_mask = (~test_year_mask) & (outer_folds != f)
        train_df = terrestrial_df.loc[train_mask]
        val_df = terrestrial_df.loc[val_mask]
        if len(val_df) == 0:
            continue

        # Hard leakage guards: zero 2025 in train, zero cell/r5/scene overlap
        if (train_df["year"] == test_year).any():
            raise AssertionError("2025 observation leaked into spatio-temporal training set!")
        if set(train_df["h3_cell_id"].unique()) & set(val_df["h3_cell_id"].unique()):
            raise AssertionError("H3 cell leakage in combined spatio-temporal split!")
        if set(train_df["h3_parent_r5"].unique()) & set(val_df["h3_parent_r5"].unique()):
            raise AssertionError("H3 r5 group leakage in combined spatio-temporal split!")

        # Inner 3-fold spatial CV strictly within 2021-2024 train_df (inductive training-only baselines)
        inner_splits = prepare_inner_spatial_splits(
            train_df,
            group_col="h3_parent_r5",
            n_inner_splits=n_inner_splits,
            inductive_baseline=True,
            raw_lst_col="lst_median_c",
        )

        best_ridge, _ridge_res, ridge_expanded = evaluate_ridge_candidates_on_inner_splits(
            inner_splits,
            features=features,
            candidates=ridge_candidates,
        )
        best_cb, _cb_res = evaluate_catboost_candidates_on_inner_splits(
            inner_splits,
            features=features,
            candidates=catboost_candidates,
            early_stopping_rounds=early_stopping_rounds,
            thread_count=thread_count,
        )
        ridge_fold_configs.append(best_ridge["config"])
        cb_fold_configs.append({**best_cb["config"], "selected_iterations": best_cb["selected_iterations"]})

        # Fit selected configs on full 2021-2024 fold training set (stored delta_lst_median_c)
        # and evaluate on held-out 2025 fold (2025 scenes are absent from 2021-2024 train_df).
        y_outer_train = train_df[PRIMARY_TARGET_COLUMN].to_numpy(dtype=np.float64)
        y_outer_val = val_df[PRIMARY_TARGET_COLUMN].to_numpy(dtype=np.float64)

        ridge_model = build_ridge_from_config(best_ridge["config"])
        ridge_model.fit(train_df[features].to_numpy(dtype=np.float64), y_outer_train)
        pred_ridge = ridge_model.predict(val_df[features].to_numpy(dtype=np.float64))

        cb_model = build_catboost_from_config(
            best_cb["config"],
            iterations_override=best_cb["selected_iterations"],
            thread_count=thread_count,
        )
        cb_model.fit(train_df[features], y_outer_train)
        pred_cb = cb_model.predict(val_df[features])
        pred_zero = np.zeros(len(val_df), dtype=np.float64)

        st_true.append(y_outer_val)
        st_sids.append(val_df["scene_id"].to_numpy())
        st_preds["zero"].append(pred_zero)
        st_preds["ridge"].append(pred_ridge)
        st_preds["catboost"].append(pred_cb)

        fold_reports.append(
            {
                "fold": f,
                "train_rows": int(len(train_df)),
                "val_rows": int(len(val_df)),
                "train_cells": int(train_df["h3_cell_id"].nunique()),
                "val_cells": int(val_df["h3_cell_id"].nunique()),
                "val_r5_groups": int(val_df["h3_parent_r5"].nunique()),
                "ridge_alpha_boundary_expanded": ridge_expanded,
                "selected_ridge_config": best_ridge["config"],
                "ridge_inner_rmse_c": best_ridge["inner_metrics"]["rmse_c"],
                "selected_catboost_config": best_cb["config"],
                "catboost_selected_iterations": best_cb["selected_iterations"],
                "catboost_inner_best_iterations": best_cb["inner_best_iterations"],
                "catboost_inner_rmse_c": best_cb["inner_metrics"]["rmse_c"],
                "metrics": {
                    "zero": compute_regression_metrics(y_outer_val, pred_zero, val_df["scene_id"].to_numpy()),
                    "ridge": compute_regression_metrics(y_outer_val, pred_ridge, val_df["scene_id"].to_numpy()),
                    "catboost": compute_regression_metrics(y_outer_val, pred_cb, val_df["scene_id"].to_numpy()),
                },
            },
        )

    pooled_true = np.concatenate(st_true)
    pooled_sids = np.concatenate(st_sids)
    pooled_metrics = {
        m: compute_regression_metrics(pooled_true, np.concatenate(st_preds[m]), pooled_sids)
        for m in ("zero", "ridge", "catboost")
    }
    fold_mean_std = {
        m: summarize_fold_metrics(fold_reports, m)
        for m in ("zero", "ridge", "catboost")
    }
    return {
        "runtime_s": round(time.perf_counter() - started, 2),
        "test_year": test_year,
        "train_years": sorted(int(y) for y in terrestrial_df[terrestrial_df["year"] < test_year]["year"].unique()),
        "n_outer_splits": n_outer_splits,
        "n_inner_splits": n_inner_splits,
        "pooled_metrics": pooled_metrics,
        "fold_mean_std": fold_mean_std,
        "folds": fold_reports,
        "ridge_selected_per_fold": ridge_fold_configs,
        "catboost_selected_per_fold": cb_fold_configs,
    }


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def build_stage2c_markdown_summary(report: dict[str, Any]) -> str:
    cmp = report["stage2b_vs_stage2c_comparison"]
    buf_pool = report["buffered_spatial_nested_r5"]["pooled_metrics"]
    st_pool = report["combined_spatio_temporal_nested_2025"]["pooled_metrics"]
    r_cfg = report["final_selected_configs"]["ridge"]
    cb_cfg = report["final_selected_configs"]["catboost"]

    lines = [
        "# Stage 2C — Systematic Hyperparameter Optimisation Summary",
        "",
        f"- Generated UTC: `{report['generated_at_utc']}`",
        f"- Total runtime: `{report['runtime_s']} s` (`thread_count={report['compute']['catboost_thread_count']}`)",
        f"- Terrestrial rows: `{report['dataset']['terrestrial_rows']}` (`{report['dataset']['unique_terrestrial_cells']}` unique H3 r8 cells)",
        f"- Candidates evaluated: Ridge `{report['search_spaces']['ridge']['n_candidates']}`, CatBoost Round 1 `{report['search_spaces']['catboost']['round1_candidates']}` + Round 2 refinement `{report['search_spaces']['catboost']['round2_refined_candidates']}`",
        "",
        "## Stage 2B vs Stage 2C Comparison",
        "",
        "| Evaluation | Model | Stage 2B RMSE | Stage 2C RMSE | ΔRMSE (°C) | ΔRMSE (%) | Stage 2B R² | Stage 2C R² |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for row in cmp:
        lines.append(
            f"| {row['evaluation']} | {row['model']} | {row['stage2b_rmse_c']:.4f} | "
            f"{row['stage2c_rmse_c']:.4f} | {row['delta_rmse_c']:+.4f} | {row['delta_rmse_pct']:+.2f}% | "
            f"{row['stage2b_r2']:.4f} | {row['stage2c_r2']:.4f} |"
        )
    lines.extend(
        [
            "",
            "## Pooled Stage 2C Metrics",
            "",
            f"- **Buffered Spatial r5 (inductive):** Zero RMSE `{buf_pool['zero']['rmse_c']}`, Ridge RMSE `{buf_pool['ridge']['rmse_c']}` (`R²={buf_pool['ridge']['r2']}`, `ρ={buf_pool['ridge']['within_scene_spearman']}`), CatBoost RMSE `{buf_pool['catboost']['rmse_c']}` (`R²={buf_pool['catboost']['r2']}`, `ρ={buf_pool['catboost']['within_scene_spearman']}`)",
            f"- **Combined 2025 Spatio-Temporal:** Zero RMSE `{st_pool['zero']['rmse_c']}`, Ridge RMSE `{st_pool['ridge']['rmse_c']}` (`R²={st_pool['ridge']['r2']}`, `ρ={st_pool['ridge']['within_scene_spearman']}`), CatBoost RMSE `{st_pool['catboost']['rmse_c']}` (`R²={st_pool['catboost']['r2']}`, `ρ={st_pool['catboost']['within_scene_spearman']}`)",
            "",
            "## Final Selected Configurations (from 2021-2024 Inner Spatial CV)",
            "",
            f"- **Ridge:** `{json.dumps(r_cfg)}`",
            f"- **CatBoost:** `{json.dumps(cb_cfg)}`",
        ],
    )
    return "\n".join(lines) + "\n"


def run_stage2c_hpo(
    df: pd.DataFrame,
    *,
    output_dir: Path = DEFAULT_STAGE2C_DIR,
    stage2b_report_path: Path | None = None,
    n_catboost_round1: int = 30,
    n_catboost_round2: int = 10,
    catboost_space: dict[str, list[Any]] | None = None,
    ridge_alphas: Sequence[float] = RIDGE_ALPHA_GRID,
    ridge_variants: Sequence[dict[str, bool]] = RIDGE_PREPROC_VARIANTS,
    early_stopping_rounds: int = EARLY_STOPPING_ROUNDS,
    thread_count: int = DEFAULT_CATBOOST_THREADS,
    seed: int = DEFAULT_SEED,
    save_artifacts: bool = True,
) -> dict[str, Any]:
    started = time.perf_counter()
    features = list(validate_feature_columns(CORE_ML_FEATURES))
    terrestrial_df, water_heavy_df = split_terrestrial_and_water_heavy(df)

    ridge_candidates = generate_ridge_candidates(alphas=ridge_alphas, variants=ridge_variants)
    cb_round1_candidates = generate_catboost_random_candidates(
        n_candidates=n_catboost_round1,
        seed=seed,
        space=catboost_space,
    )

    # 1. Global 2021-2024 inner 3-fold spatial search (zero 2025 data!) to inspect search landscape
    #    and run a focused Round 2 CatBoost refinement around the top Round-1 region.
    dev_2021_2024 = terrestrial_df[terrestrial_df["year"] < 2025].reset_index(drop=True)
    dev_inner_splits = prepare_inner_spatial_splits(
        dev_2021_2024,
        group_col="h3_parent_r5",
        n_inner_splits=3,
        inductive_baseline=True,
        raw_lst_col="lst_median_c",
    )
    t_dev0 = time.perf_counter()
    dev_best_ridge, dev_ridge_results, dev_ridge_expanded = evaluate_ridge_candidates_on_inner_splits(
        dev_inner_splits,
        features=features,
        candidates=ridge_candidates,
    )
    dev_best_cb_r1, dev_cb_r1_results = evaluate_catboost_candidates_on_inner_splits(
        dev_inner_splits,
        features=features,
        candidates=cb_round1_candidates,
        early_stopping_rounds=early_stopping_rounds,
        thread_count=thread_count,
    )
    cb_round2_candidates = (
        generate_catboost_refined_candidates(
            [item["config"] for item in dev_cb_r1_results[:3]],
            n_candidates=n_catboost_round2,
            seed=seed + 100,
            already_evaluated=cb_round1_candidates,
        )
        if n_catboost_round2 > 0
        else []
    )
    if cb_round2_candidates:
        _dev_best_cb_r2, dev_cb_r2_results = evaluate_catboost_candidates_on_inner_splits(
            dev_inner_splits,
            features=features,
            candidates=cb_round2_candidates,
            early_stopping_rounds=early_stopping_rounds,
            thread_count=thread_count,
        )
    else:
        dev_cb_r2_results = []

    dev_cb_all = sorted(
        dev_cb_r1_results + dev_cb_r2_results,
        key=lambda item: float(item["inner_metrics"]["rmse_c"]),
    )
    dev_best_cb = dev_cb_all[0]
    dev_search_runtime_s = round(time.perf_counter() - t_dev0, 2)

    # 2. Strict Nested Buffered Spatial r5 CV (5 outer folds x 3 inner folds, inductive baselines)
    buffered_nested = run_nested_buffered_spatial_hpo(
        terrestrial_df,
        features=features,
        ridge_candidates=ridge_candidates,
        catboost_candidates=cb_round1_candidates,
        n_outer_splits=5,
        n_inner_splits=3,
        buffer_ring_k=2,
        early_stopping_rounds=early_stopping_rounds,
        thread_count=thread_count,
    )

    # 3. Strict Nested Combined 2025 Spatio-Temporal CV (5 outer folds x 3 inner folds on 2021-2024 only!)
    combined_nested = run_nested_combined_spatio_temporal_hpo(
        terrestrial_df,
        features=features,
        ridge_candidates=ridge_candidates,
        catboost_candidates=cb_round1_candidates,
        test_year=2025,
        n_outer_splits=5,
        n_inner_splits=3,
        early_stopping_rounds=early_stopping_rounds,
        thread_count=thread_count,
    )

    # 4. Load Stage 2B baseline report (read-only!) for direct comparison
    s2b_path = stage2b_report_path or (DEFAULT_EXPERIMENTS_DIR / "stage2b_experiment_report.json")
    s2b = json.loads(s2b_path.read_text(encoding="utf-8")) if s2b_path.is_file() else {}
    s2b_buf = (s2b.get("spatial_cv_r5_buffered_2ring_inductive") or {}).get("aggregate_metrics") or {}
    s2b_st = (s2b.get("combined_spatio_temporal_2025") or {}).get("aggregate_metrics") or {}

    comparison_rows: list[dict[str, Any]] = []
    for eval_label, s2b_src, s2c_src in (
        ("Buffered spatial r5", s2b_buf, buffered_nested["pooled_metrics"]),
        ("Combined 2025 spatio-temporal", s2b_st, combined_nested["pooled_metrics"]),
    ):
        for model_key, model_label in (("ridge", "Ridge"), ("catboost", "CatBoost")):
            b_m = s2b_src.get(model_key) or {}
            c_m = s2c_src.get(model_key) or {}
            b_rmse = b_m.get("rmse_c")
            c_rmse = c_m.get("rmse_c")
            d_rmse = round(float(c_rmse) - float(b_rmse), 4) if b_rmse is not None and c_rmse is not None else None
            d_pct = round(100.0 * d_rmse / float(b_rmse), 2) if d_rmse is not None and b_rmse else None
            comparison_rows.append(
                {
                    "evaluation": eval_label,
                    "model": model_label,
                    "stage2b_rmse_c": b_rmse,
                    "stage2c_rmse_c": c_rmse,
                    "delta_rmse_c": d_rmse,
                    "delta_rmse_pct": d_pct,
                    "stage2b_r2": b_m.get("r2"),
                    "stage2c_r2": c_m.get("r2"),
                    "stage2b_spearman": b_m.get("within_scene_spearman"),
                    "stage2c_spearman": c_m.get("within_scene_spearman"),
                },
            )

    # 5. Fit final reference artefacts on all terrestrial rows using the 2021-2024 inner-selected configs
    final_ridge_cfg = dev_best_ridge["config"]
    final_cb_cfg = {
        **dev_best_cb["config"],
        "selected_iterations": dev_best_cb["selected_iterations"],
    }
    final_ridge = build_ridge_from_config(final_ridge_cfg)
    final_ridge.fit(
        terrestrial_df[features].to_numpy(dtype=np.float64),
        terrestrial_df[PRIMARY_TARGET_COLUMN].to_numpy(dtype=np.float64),
    )
    final_cb = build_catboost_from_config(
        dev_best_cb["config"],
        iterations_override=dev_best_cb["selected_iterations"],
        thread_count=thread_count,
    )
    final_cb.fit(
        terrestrial_df[features],
        terrestrial_df[PRIMARY_TARGET_COLUMN].to_numpy(dtype=np.float64),
    )

    report: dict[str, Any] = {
        "schema_version": "bengaluru_lst_stage2c_hpo_v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "runtime_s": round(time.perf_counter() - started, 2),
        "compute": {
            "cpu_count": os.cpu_count(),
            "catboost_thread_count": thread_count,
            "seed": seed,
            "early_stopping_rounds": early_stopping_rounds,
        },
        "dataset": {
            "total_rows": int(len(df)),
            "terrestrial_rows": int(len(terrestrial_df)),
            "water_heavy_rows_excluded": int(len(water_heavy_df)),
            "unique_terrestrial_cells": int(terrestrial_df["h3_cell_id"].nunique()),
            "unique_scenes": int(df["scene_id"].nunique()),
            "features": features,
            "target": PRIMARY_TARGET_COLUMN,
        },
        "search_spaces": {
            "ridge": {
                "alphas": list(ridge_alphas),
                "preprocessing_variants": list(ridge_variants),
                "n_candidates": len(ridge_candidates),
                "dev_2021_2024_alpha_boundary_expanded": dev_ridge_expanded,
            },
            "catboost": {
                "space": CATBOOST_SEARCH_SPACE,
                "round1_candidates": len(cb_round1_candidates),
                "round2_refined_candidates": len(cb_round2_candidates),
                "total_dev_candidates": len(dev_cb_all),
            },
        },
        "dev_2021_2024_inner_search": {
            "runtime_s": dev_search_runtime_s,
            "dev_rows": int(len(dev_2021_2024)),
            "ridge_best": dev_best_ridge,
            "ridge_top_5": dev_ridge_results[:5],
            "catboost_round1_best": dev_best_cb_r1,
            "catboost_overall_best": dev_best_cb,
            "catboost_top_5": dev_cb_all[:5],
        },
        "final_selected_configs": {
            "ridge": final_ridge_cfg,
            "catboost": final_cb_cfg,
        },
        "buffered_spatial_nested_r5": buffered_nested,
        "combined_spatio_temporal_nested_2025": combined_nested,
        "stage2b_vs_stage2c_comparison": comparison_rows,
    }

    if save_artifacts:
        output_dir.mkdir(parents=True, exist_ok=True)
        ridge_pkl = output_dir / "ridge_stage2c_terrestrial.pkl"
        with ridge_pkl.open("wb") as fh:
            pickle.dump(final_ridge, fh)

        cb_cbm = output_dir / "catboost_stage2c_terrestrial.cbm"
        final_cb.save_model(str(cb_cbm))

        atomic_write_text(
            output_dir / "ridge_selected_config.json",
            json.dumps(
                {
                    "dev_2021_2024_selected": final_ridge_cfg,
                    "buffered_spatial_per_fold": buffered_nested["ridge_selected_per_fold"],
                    "combined_2025_per_fold": combined_nested["ridge_selected_per_fold"],
                },
                indent=2,
            ),
        )
        atomic_write_text(
            output_dir / "catboost_selected_config.json",
            json.dumps(
                {
                    "dev_2021_2024_selected": final_cb_cfg,
                    "buffered_spatial_per_fold": buffered_nested["catboost_selected_per_fold"],
                    "combined_2025_per_fold": combined_nested["catboost_selected_per_fold"],
                },
                indent=2,
            ),
        )
        atomic_write_text(
            output_dir / "candidate_search_results.json",
            json.dumps(
                {
                    "dev_2021_2024_ridge_all": dev_ridge_results,
                    "dev_2021_2024_catboost_round1": dev_cb_r1_results,
                    "dev_2021_2024_catboost_round2": dev_cb_r2_results,
                },
                indent=2,
            ),
        )
        manifest = {
            "schema_version": "bengaluru_lst_stage2c_manifest_v1",
            "generated_at_utc": report["generated_at_utc"],
            "seed": seed,
            "features": features,
            "target": PRIMARY_TARGET_COLUMN,
            "stage2b_report_preserved": str(s2b_path),
            "artifacts": {
                "report_json": str(output_dir / "stage2c_experiment_report.json"),
                "summary_md": str(output_dir / "stage2c_summary.md"),
                "ridge_config": str(output_dir / "ridge_selected_config.json"),
                "catboost_config": str(output_dir / "catboost_selected_config.json"),
                "candidate_results": str(output_dir / "candidate_search_results.json"),
                "ridge_model": str(ridge_pkl),
                "catboost_model": str(cb_cbm),
            },
        }
        report["artifacts"] = manifest["artifacts"]
        atomic_write_text(
            output_dir / "stage2c_manifest.json",
            json.dumps(manifest, indent=2),
        )
        atomic_write_text(
            output_dir / "stage2c_experiment_report.json",
            json.dumps(report, indent=2),
        )
        atomic_write_text(
            output_dir / "stage2c_summary.md",
            build_stage2c_markdown_summary(report),
        )

    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run Stage 2C strict nested HPO for Ridge and CatBoost on Bengaluru Landsat LST.",
    )
    parser.add_argument("--ml-cache-dir", type=Path, default=DEFAULT_ML_CACHE_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_STAGE2C_DIR)
    parser.add_argument("--h3-resolution", type=int, default=8)
    parser.add_argument("--catboost-round1", type=int, default=30)
    parser.add_argument("--catboost-round2", type=int, default=10)
    parser.add_argument("--threads", type=int, default=DEFAULT_CATBOOST_THREADS)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    df = load_bengaluru_lst_feature_dataset(
        ml_cache_dir=args.ml_cache_dir,
        h3_resolution=args.h3_resolution,
    )
    report = run_stage2c_hpo(
        df,
        output_dir=args.output_dir,
        n_catboost_round1=args.catboost_round1,
        n_catboost_round2=args.catboost_round2,
        thread_count=args.threads,
        seed=args.seed,
        save_artifacts=True,
    )
    print(
        json.dumps(
            {
                "runtime_s": report["runtime_s"],
                "final_selected_configs": report["final_selected_configs"],
                "buffered_spatial_pooled": report["buffered_spatial_nested_r5"]["pooled_metrics"],
                "buffered_spatial_fold_mean_std": report["buffered_spatial_nested_r5"]["fold_mean_std"],
                "combined_2025_pooled": report["combined_spatio_temporal_nested_2025"]["pooled_metrics"],
                "combined_2025_fold_mean_std": report["combined_spatio_temporal_nested_2025"]["fold_mean_std"],
                "stage2b_vs_stage2c": report["stage2b_vs_stage2c_comparison"],
                "artifacts": report.get("artifacts"),
            },
            indent=2,
        ),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
