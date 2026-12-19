"""Stage 6B — Freeze Versioned Track A (12-feature) & Track B (13-feature) Models + Model Cards.

1. Verifies exact 4-decimal validation metric reproduction using serialized-and-reloaded
   CatBoost `.cbm` fold binaries (not just in-memory models) for:
     - Track A Candidate A2 (12 features: Core 8 + Scene-Relative Optical 4)
     - Track B (13 features: Core 8 + Copernicus GLO-30 Terrain 5)
2. Computes empirical OOF land-cover residual summaries (labelled strictly as empirical
   validation statistics, NOT calibrated prediction intervals).
3. Trains and freezes the final full-terrestrial (`79,535` rows, `2021-2025`, `19` scenes)
   versioned artefacts into tracked directories:
     - backend/models/bengaluru_lst/track_a_nowcasting_v1/
     - backend/models/bengaluru_lst/track_b_static_v1/
4. Writes `model.cbm`, `feature_schema.json`, `model_card.json`, and `model_card.md`
   (including SHA-256 binary checksums and mandatory scientific disclaimers).
5. Verifies both frozen artefacts via `TrackANowcastingPredictor` and `TrackBStaticPredictor`.

Preserves all Stage 1-6A experiment artefacts untouched.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import tempfile
import time
from typing import Any, Sequence

from catboost import CatBoostRegressor
import numpy as np
import pandas as pd

try:
    from app.services.urban_lst_features import (
        CORE_ML_FEATURES,
        PRIMARY_TARGET_COLUMN,
        split_terrestrial_and_water_heavy,
    )
    from app.services.urban_lst_inference import (
        DEFAULT_TRACK_A_DIR,
        DEFAULT_TRACK_B_DIR,
        OPTICAL_TO_DELTA,
        RAW_OPTICAL_INPUT_COLUMNS,
        TrackANowcastingPredictor,
        TrackBStaticPredictor,
        compute_file_sha256,
    )
    from app.services.urban_lst_optical import atomic_write_text
    from app.services.urban_lst_stage5a import (
        DEFAULT_STAGE5A_ML_DIR,
        SCENE_REL_OPTICAL_FEATURES,
        compute_inductive_scene_optical_anomalies,
    )
    from app.services.urban_lst_terrain import (
        DEFAULT_STAGE4_TERRAIN_ML_DIR,
        TERRAIN_ML_FEATURES,
    )
    from app.services.urban_lst_morphology import DEFAULT_STAGE5B_ML_DIR
    from scripts.evaluate_stage3_optical_features import (
        STAGE2C_CATBOOST_CONFIG,
        STAGE2C_CATBOOST_SELECTED_ITERS,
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
    )
except ModuleNotFoundError:
    sys.path.append(str(Path(__file__).resolve().parents[1]))
    from app.services.urban_lst_features import (
        CORE_ML_FEATURES,
        PRIMARY_TARGET_COLUMN,
        split_terrestrial_and_water_heavy,
    )
    from app.services.urban_lst_inference import (
        DEFAULT_TRACK_A_DIR,
        DEFAULT_TRACK_B_DIR,
        OPTICAL_TO_DELTA,
        RAW_OPTICAL_INPUT_COLUMNS,
        TrackANowcastingPredictor,
        TrackBStaticPredictor,
        compute_file_sha256,
    )
    from app.services.urban_lst_optical import atomic_write_text
    from app.services.urban_lst_stage5a import (
        DEFAULT_STAGE5A_ML_DIR,
        SCENE_REL_OPTICAL_FEATURES,
        compute_inductive_scene_optical_anomalies,
    )
    from app.services.urban_lst_terrain import (
        DEFAULT_STAGE4_TERRAIN_ML_DIR,
        TERRAIN_ML_FEATURES,
    )
    from app.services.urban_lst_morphology import DEFAULT_STAGE5B_ML_DIR
    from scripts.evaluate_stage3_optical_features import (
        STAGE2C_CATBOOST_CONFIG,
        STAGE2C_CATBOOST_SELECTED_ITERS,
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
    )


COMMON_DISCLAIMER = (
    "Predicts daytime Landsat land-surface temperature anomaly (ΔLST, scene-relative "
    "at ~10:30 AM local solar time, ~100 m native TIRS resolution resampled to 30 m and "
    "aggregated to H3 r8), NOT 2-metre air temperature, UTCI, or human thermal comfort."
)
TRACK_A_DISCLAIMER = (
    "Requires scene-matched satellite optical imagery (Landsat C2 L2 SR_B2..SR_B7) and "
    "incoming-scene terrestrial reference medians. Not an all-weather predictor and not "
    "a future climate scenario predictor."
)
TRACK_B_DISCLAIMER = (
    "Static structural/planning baseline trained on 2021-2025 daytime Landsat ΔLST. "
    "Not a causal intervention model and not a validated future climate forecasting model."
)


def _assemble_df(df: pd.DataFrame, delta_df: pd.DataFrame | None, features: Sequence[str]) -> pd.DataFrame:
    cols = {}
    for f in features:
        if delta_df is not None and f in delta_df.columns:
            cols[f] = delta_df[f].to_numpy(dtype=np.float64)
        else:
            cols[f] = df[f].to_numpy(dtype=np.float64)
    return pd.DataFrame(cols, index=df.index)


def _empirical_land_cover_residuals(
    terrestrial_df: pd.DataFrame,
    y_true: np.ndarray,
    y_pred: np.ndarray,
) -> list[dict[str, Any]]:
    sub_df = pd.DataFrame(
        {
            "dominant_land_cover": terrestrial_df["dominant_land_cover"].astype(str).to_numpy(),
            "residual_c": y_pred - y_true,
        },
    )
    rows = []
    for lc, grp in sub_df.groupby("dominant_land_cover", sort=True):
        if len(grp) < 10:
            continue
        r = grp["residual_c"].to_numpy(dtype=np.float64)
        rows.append(
            {
                "dominant_land_cover": str(lc),
                "n_oof_obs": int(len(r)),
                "rmse_c": round(float(np.sqrt(np.mean(r ** 2))), 4),
                "mae_c": round(float(np.mean(np.abs(r))), 4),
                "bias_pred_minus_true_c": round(float(np.mean(r)), 4),
                "empirical_p05_residual_c": round(float(np.percentile(r, 5)), 4),
                "empirical_p95_residual_c": round(float(np.percentile(r, 95)), 4),
            },
        )
    return rows


def verify_serialized_reproduction_buffered(
    terrestrial_df: pd.DataFrame,
    *,
    features: Sequence[str],
    needs_scene_rel: bool,
    thread_count: int,
) -> dict[str, Any]:
    """Fit each spatial fold, serialize to .cbm, reload from disk, and verify exact predictions."""
    feat_list = list(features)
    folds = assign_balanced_group_folds(terrestrial_df, group_col="h3_parent_r5", n_splits=5)
    oof_true = np.zeros(len(terrestrial_df), dtype=np.float64)
    oof_pred = np.zeros(len(terrestrial_df), dtype=np.float64)
    max_reload_diff = 0.0
    fold_metrics = []

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        for f in range(5):
            val_mask = folds == f
            val_df = terrestrial_df.loc[val_mask]
            train_df_raw = terrestrial_df.loc[~val_mask]
            buf_cells = compute_spatial_buffer_excluded_cells(list(val_df["h3_cell_id"].unique()), ring_k=2)
            train_df = train_df_raw.loc[~train_df_raw["h3_cell_id"].isin(buf_cells)]

            y_tr, y_va, _ = compute_inductive_scene_targets(train_df, val_df, raw_lst_col="lst_median_c")
            tr_d, va_d = (None, None)
            if needs_scene_rel:
                tr_d, va_d, _ = compute_inductive_scene_optical_anomalies(
                    train_df, val_df, unseen_scene_mode="train_global_fallback"
                )
            X_tr = _assemble_df(train_df, tr_d, feat_list)
            X_va = _assemble_df(val_df, va_d, feat_list)

            cb = build_catboost_from_config(
                STAGE2C_CATBOOST_CONFIG,
                iterations_override=STAGE2C_CATBOOST_SELECTED_ITERS,
                thread_count=thread_count,
            )
            cb.fit(X_tr, y_tr)
            p_mem = cb.predict(X_va)

            cbm_path = tmp_dir / f"fold_{f}.cbm"
            cb.save_model(str(cbm_path))
            reloaded = CatBoostRegressor()
            reloaded.load_model(str(cbm_path))
            p_disk = reloaded.predict(X_va)
            max_reload_diff = max(max_reload_diff, float(np.max(np.abs(p_mem - p_disk))))

            oof_true[val_mask] = y_va
            oof_pred[val_mask] = p_disk
            fold_metrics.append(
                {
                    "fold": f,
                    "val_rows": int(len(val_df)),
                    **compute_regression_metrics(y_va, p_disk, val_df["scene_id"].to_numpy()),
                },
            )

    return {
        "pooled": compute_regression_metrics(oof_true, oof_pred, terrestrial_df["scene_id"].to_numpy()),
        "folds": fold_metrics,
        "max_mem_vs_disk_diff": max_reload_diff,
        "empirical_land_cover_residuals": _empirical_land_cover_residuals(terrestrial_df, oof_true, oof_pred),
    }


def verify_serialized_reproduction_combined_2025(
    terrestrial_df: pd.DataFrame,
    *,
    features: Sequence[str],
    needs_scene_rel: bool,
    unseen_scene_mode: str,
    thread_count: int,
) -> dict[str, Any]:
    feat_list = list(features)
    folds = assign_balanced_group_folds(terrestrial_df, group_col="h3_parent_r5", n_splits=5)
    m25 = terrestrial_df["year"].to_numpy() == 2025
    ys, ps, sids = [], [], []
    max_reload_diff = 0.0
    fold_metrics = []

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        for f in range(5):
            val_df = terrestrial_df.loc[m25 & (folds == f)]
            train_df = terrestrial_df.loc[(~m25) & (folds != f)]
            y_tr = train_df[PRIMARY_TARGET_COLUMN].to_numpy(dtype=np.float64)
            y_va = val_df[PRIMARY_TARGET_COLUMN].to_numpy(dtype=np.float64)

            tr_d, va_d = (None, None)
            if needs_scene_rel:
                ref_pool = terrestrial_df.loc[m25 & (folds != f)] if unseen_scene_mode == "non_val_scene_reference" else None
                tr_d, va_d, _ = compute_inductive_scene_optical_anomalies(
                    train_df, val_df, unseen_scene_mode=unseen_scene_mode, reference_pool_df=ref_pool
                )
            X_tr = _assemble_df(train_df, tr_d, feat_list)
            X_va = _assemble_df(val_df, va_d, feat_list)

            cb = build_catboost_from_config(
                STAGE2C_CATBOOST_CONFIG,
                iterations_override=STAGE2C_CATBOOST_SELECTED_ITERS,
                thread_count=thread_count,
            )
            cb.fit(X_tr, y_tr)
            p_mem = cb.predict(X_va)

            cbm_path = tmp_dir / f"c25_fold_{f}.cbm"
            cb.save_model(str(cbm_path))
            reloaded = CatBoostRegressor()
            reloaded.load_model(str(cbm_path))
            p_disk = reloaded.predict(X_va)
            max_reload_diff = max(max_reload_diff, float(np.max(np.abs(p_mem - p_disk))))

            ys.append(y_va)
            ps.append(p_disk)
            sids.append(val_df["scene_id"].to_numpy())
            fold_metrics.append(
                {
                    "fold": f,
                    "val_rows": int(len(val_df)),
                    **compute_regression_metrics(y_va, p_disk, val_df["scene_id"].to_numpy()),
                },
            )

    return {
        "unseen_scene_mode": unseen_scene_mode if needs_scene_rel else None,
        "pooled": compute_regression_metrics(np.concatenate(ys), np.concatenate(ps), np.concatenate(sids)),
        "folds": fold_metrics,
        "max_mem_vs_disk_diff": max_reload_diff,
    }


def _render_model_card_md(card: dict[str, Any]) -> str:
    lines = [
        f"# Model Card — {card['model_name']} (`{card['model_version']}`)",
        "",
        f"*Created UTC: {card['created_at_utc']} | Binary SHA-256: `{card['artifact']['model_binary_sha256']}`*",
        "",
        "## Mandatory Scientific Disclaimers",
        "",
    ]
    for d in card["disclaimers"]:
        lines.append(f"- {d}")

    lines += [
        "",
        "## Intended Use & Out-of-Scope Uses",
        "",
        f"- **Intended use:** {card['intended_use']}",
        "- **Out-of-scope uses:**",
    ]
    for o in card["out_of_scope_uses"]:
        lines.append(f"  - {o}")

    lines += [
        "",
        "## Feature Selection Rationale",
        "",
        card["selection_rationale"],
        "",
        "## Frozen Feature Schema (Exact Order)",
        "",
        "| Index | Feature | Role / Source |",
        "|---:|---|---|",
    ]
    for i, f in enumerate(card["features"]["model_features"]):
        lines.append(f"| {i} | `{f}` | {card['features']['feature_descriptions'].get(f, '')} |")

    lines += [
        "",
        "## Validation Performance (Reproduced from Serialized `.cbm` Binaries)",
        "",
        "| Validation Protocol | RMSE (°C) | MAE (°C) | R² | Within-Scene Spearman ρ | Within-Scene MC-RMSE (°C) |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for proto_name, proto in card["validation_metrics"].items():
        pm = proto["pooled"]
        lines.append(
            f"| {proto_name} | {pm['rmse_c']:.4f} | {pm['mae_c']:.4f} | {pm['r2']:.4f} | {pm['within_scene_spearman']:.4f} | {pm['within_scene_mean_centered_rmse_c']:.4f} |"
        )

    lines += [
        "",
        "### Fold-Level RMSE (°C) — Buffered Spatial `r5` (Inductive, 2-Ring Buffer)",
        "",
        "| Fold | Val Rows | RMSE (°C) | MAE (°C) | R² | Spearman ρ |",
        "|---:|---:|---:|---:|---:|---:|",
    ]
    for fm in card["validation_metrics"]["buffered_spatial_r5_inductive"]["folds"]:
        lines.append(
            f"| {fm['fold']} | {fm['val_rows']} | {fm['rmse_c']:.4f} | {fm['mae_c']:.4f} | {fm['r2']:.4f} | {fm['within_scene_spearman']:.4f} |"
        )

    lines += [
        "",
        "## Empirical OOF Residual Breakdown by Dominant Land Cover",
        "",
        "> *Note: These are empirical out-of-fold validation statistics on Buffered Spatial `r5` (`n = 79,535`), NOT calibrated prediction intervals.*",
        "",
        "| Dominant Land Cover | OOF N | RMSE (°C) | MAE (°C) | Bias (°C) | Empirical P05 (°C) | Empirical P95 (°C) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for lc in card["empirical_land_cover_residuals_oof"]:
        lines.append(
            f"| `{lc['dominant_land_cover']}` | {lc['n_oof_obs']} | {lc['rmse_c']:.4f} | {lc['mae_c']:.4f} | {lc['bias_pred_minus_true_c']:+.4f} | {lc['empirical_p05_residual_c']:+.4f} | {lc['empirical_p95_residual_c']:+.4f} |"
        )

    lines += [
        "",
        "## Known Failure Modes & Scientific Limitations",
        "",
    ]
    for fm in card["known_failure_modes"]:
        lines.append(f"- {fm}")

    lines += [
        "",
        "## Provenance & Runtime Contract",
        "",
        f"- **Training rows:** `{card['training_data']['terrestrial_rows']}` terrestrial observations across `{card['training_data']['unique_terrestrial_h3_cells']}` H3 `r8` cells and `{card['training_data']['unique_scenes']}` Landsat 8/9 scenes (`2021-2025`, March–May).",
        f"- **Model binary:** `{card['artifact']['model_binary_path']}` (`{card['artifact']['model_binary_bytes']}` bytes, SHA-256 `{card['artifact']['model_binary_sha256']}`)",
        f"- **Inference helper:** `{card['runtime_requirements']['inference_helper']}`",
    ]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Freeze Stage 6B Track A (12-feat) and Track B (13-feat) models.")
    parser.add_argument(
        "--dataset",
        type=Path,
        default=DEFAULT_STAGE5B_ML_DIR / "bengaluru_lst_ml_dataset_r8_stage5b.parquet",
    )
    parser.add_argument("--track-a-dir", type=Path, default=DEFAULT_TRACK_A_DIR)
    parser.add_argument("--track-b-dir", type=Path, default=DEFAULT_TRACK_B_DIR)
    parser.add_argument("--threads", type=int, default=DEFAULT_CATBOOST_THREADS)
    args = parser.parse_args()

    t0 = time.perf_counter()
    now_utc = datetime.now(timezone.utc).isoformat()
    df = pd.read_parquet(args.dataset)
    terrestrial_df, _ = split_terrestrial_and_water_heavy(df)

    core = list(CORE_ML_FEATURES)
    srel = list(SCENE_REL_OPTICAL_FEATURES)
    terr = list(TERRAIN_ML_FEATURES)

    track_a_features = core + srel  # 12 features (Candidate A2)
    track_b_features = core + terr  # 13 features (Core 8 + Terrain 5)

    # ------------------------------------------------------------------
    # 1. Verify serialized .cbm validation reproduction for Track A (12)
    # ------------------------------------------------------------------
    ta_buf = verify_serialized_reproduction_buffered(
        terrestrial_df, features=track_a_features, needs_scene_rel=True, thread_count=args.threads
    )
    ta_c25_deploy = verify_serialized_reproduction_combined_2025(
        terrestrial_df,
        features=track_a_features,
        needs_scene_rel=True,
        unseen_scene_mode="non_val_scene_reference",
        thread_count=args.threads,
    )
    ta_c25_strict = verify_serialized_reproduction_combined_2025(
        terrestrial_df,
        features=track_a_features,
        needs_scene_rel=True,
        unseen_scene_mode="train_global_fallback",
        thread_count=args.threads,
    )

    s5a = json.loads((DEFAULT_STAGE5A_ML_DIR / "stage5a_evaluation_report.json").read_text(encoding="utf-8"))
    exp_a2_buf = s5a["buffered_spatial_r5"]["core8_plus_scene_rel_only_strict"]["pooled_metrics"]["catboost"]["rmse_c"]
    exp_a2_c25d = s5a["combined_2025_nowcasting_deploy_ref_diagnostic"]["core8_plus_scene_rel_only_deploy_ref"]["pooled_metrics"]["catboost"]["rmse_c"]
    exp_a2_c25s = s5a["combined_2025_spatio_temporal_strict"]["core8_plus_scene_rel_only_strict"]["pooled_metrics"]["catboost"]["rmse_c"]

    assert abs(ta_buf["pooled"]["rmse_c"] - exp_a2_buf) < 1e-4, f"Track A buf mismatch: {ta_buf['pooled']['rmse_c']} vs {exp_a2_buf}"
    assert abs(ta_c25_deploy["pooled"]["rmse_c"] - exp_a2_c25d) < 1e-4, f"Track A c25d mismatch: {ta_c25_deploy['pooled']['rmse_c']} vs {exp_a2_c25d}"
    assert abs(ta_c25_strict["pooled"]["rmse_c"] - exp_a2_c25s) < 1e-4, f"Track A c25s mismatch: {ta_c25_strict['pooled']['rmse_c']} vs {exp_a2_c25s}"

    # ------------------------------------------------------------------
    # 2. Verify serialized .cbm validation reproduction for Track B (13)
    # ------------------------------------------------------------------
    tb_buf = verify_serialized_reproduction_buffered(
        terrestrial_df, features=track_b_features, needs_scene_rel=False, thread_count=args.threads
    )
    tb_c25 = verify_serialized_reproduction_combined_2025(
        terrestrial_df,
        features=track_b_features,
        needs_scene_rel=False,
        unseen_scene_mode="train_global_fallback",
        thread_count=args.threads,
    )

    s4 = json.loads((DEFAULT_STAGE4_TERRAIN_ML_DIR / "stage4_terrain_evaluation_report.json").read_text(encoding="utf-8"))
    exp_b_buf = s4["buffered_spatial_r5"]["core8_plus_terrain5"]["pooled_metrics"]["catboost"]["rmse_c"]
    exp_b_c25 = s4["combined_2025_spatio_temporal"]["core8_plus_terrain5"]["pooled_metrics"]["catboost"]["rmse_c"]

    assert abs(tb_buf["pooled"]["rmse_c"] - exp_b_buf) < 1e-4, f"Track B buf mismatch: {tb_buf['pooled']['rmse_c']} vs {exp_b_buf}"
    assert abs(tb_c25["pooled"]["rmse_c"] - exp_b_c25) < 1e-4, f"Track B c25 mismatch: {tb_c25['pooled']['rmse_c']} vs {exp_b_c25}"

    # ------------------------------------------------------------------
    # 3. Fit & freeze final full-terrestrial Track A (12 features)
    # ------------------------------------------------------------------
    args.track_a_dir.mkdir(parents=True, exist_ok=True)
    # Compute per-scene terrestrial optical medians across all 19 scenes for full-dataset training
    full_delta_df = pd.DataFrame(index=terrestrial_df.index)
    for raw_col in RAW_OPTICAL_INPUT_COLUMNS:
        meds = terrestrial_df.groupby("scene_id", sort=True)[raw_col].median().to_dict()
        refs = terrestrial_df["scene_id"].map(meds).to_numpy(dtype=np.float64)
        full_delta_df[OPTICAL_TO_DELTA[raw_col]] = terrestrial_df[raw_col].to_numpy(dtype=np.float64) - refs

    X_full_a = _assemble_df(terrestrial_df, full_delta_df, track_a_features)
    y_full = terrestrial_df[PRIMARY_TARGET_COLUMN].to_numpy(dtype=np.float64)

    cb_a = build_catboost_from_config(
        STAGE2C_CATBOOST_CONFIG,
        iterations_override=STAGE2C_CATBOOST_SELECTED_ITERS,
        thread_count=args.threads,
    )
    cb_a.fit(X_full_a, y_full)
    model_a_path = args.track_a_dir / "model.cbm"
    cb_a.save_model(str(model_a_path))
    sha_a = compute_file_sha256(model_a_path)

    schema_a = {
        "schema_version": "bengaluru_lst_track_a_schema_v1",
        "model_version": "track_a_nowcasting_v1",
        "target_column": PRIMARY_TARGET_COLUMN,
        "core_features": core,
        "scene_relative_optical_features": srel,
        "required_raw_optical_columns": list(RAW_OPTICAL_INPUT_COLUMNS),
        "model_features": track_a_features,
        "nullable_features": ["log1p_population_density_per_km2"],
        "scene_reference_contract": {
            "formula": "delta_feature = cell_feature - median_terrestrial(feature | incoming_scene)",
            "terrestrial_rule": "is_terrestrial_baseline_cell == True (water_fraction < 0.20)",
            "min_terrestrial_cells": 2000,
            "min_terrestrial_coverage_fraction": 0.60,
            "min_optical_valid_pixel_fraction": 0.70,
            "silent_historical_fallback_allowed": False,
        },
    }
    atomic_write_text(args.track_a_dir / "feature_schema.json", json.dumps(schema_a, indent=2) + "\n")

    feat_desc_common = {
        "tree_cover_fraction": "ESA WorldCover 2021 10m zonal fraction (class 10)",
        "built_up_fraction": "ESA WorldCover 2021 10m zonal fraction (class 50)",
        "cropland_fraction": "ESA WorldCover 2021 10m zonal fraction (class 40)",
        "grassland_fraction": "ESA WorldCover 2021 10m zonal fraction (class 30)",
        "shrubland_fraction": "ESA WorldCover 2021 10m zonal fraction (class 20)",
        "bare_land_fraction": "ESA WorldCover 2021 10m zonal fraction (class 60)",
        "water_fraction": "ESA WorldCover 2021 10m zonal fraction (class 80)",
        "log1p_population_density_per_km2": "WorldPop 2020 constrained 100m log1p(density/km^2); native NaN preserved",
    }

    card_a = {
        "model_name": "Bengaluru Daytime ΔLST Satellite-Backed Nowcasting Model (Track A)",
        "model_version": "track_a_nowcasting_v1",
        "created_at_utc": now_utc,
        "disclaimers": [COMMON_DISCLAIMER, TRACK_A_DISCLAIMER],
        "intended_use": (
            "Spatial nowcasting and gap-filling of daytime Landsat land-surface temperature "
            "anomaly (ΔLST) across Bengaluru H3 r8 cells when a clear incoming Landsat 8/9 "
            "optical overpass (SR_B2..SR_B7) is available to compute citywide terrestrial medians."
        ),
        "out_of_scope_uses": [
            "Future-climate projection or multi-decade scenario forecasting.",
            "Causal estimation of urban cooling interventions (e.g., planting trees).",
            "Direct proxy for 2-metre air temperature, wet-bulb temperature, or UTCI.",
            "Cloud-covered or partial-coverage scenes where terrestrial reference medians cannot be reliably estimated.",
        ],
        "selection_rationale": (
            "Selected Candidate A2 (12 features: Core 8 + Scene-Relative Optical 4) over Candidate A1 "
            "(16 features: Core 8 + Raw Optical 4 + Scene-Relative Optical 4) under the parsimony principle. "
            "On Combined 2025 deployment-reference validation, A1 vs A2 RMSE is virtually tied (1.7555 vs 1.7582°C, "
            "Δ = 0.0027°C; A2 has higher Spearman 0.7118 vs 0.7110 and wins Fold 2 by 0.0274°C). "
            "On Buffered Spatial r5, A2 is within 0.0191°C (1.7554 vs 1.7363°C) while eliminating four severe "
            "collinear raw/delta pairs (r = 0.89–0.98) that caused fold-to-fold SHAP instability."
        ),
        "target_definition": {
            "column": PRIMARY_TARGET_COLUMN,
            "units": "degrees Celsius (scene-relative anomaly)",
            "formula": "cell_lst_median_c - scene_terrestrial_median_lst_c",
            "native_thermal_resolution": "~100 m TIRS resampled to 30 m and aggregated to H3 r8",
        },
        "training_data": {
            "dataset_parquet": str(args.dataset),
            "terrestrial_rows": int(len(terrestrial_df)),
            "unique_terrestrial_h3_cells": int(terrestrial_df["h3_cell_id"].nunique()),
            "unique_scenes": int(terrestrial_df["scene_id"].nunique()),
            "temporal_coverage": "2021-2025, pre-monsoon March-May",
            "water_heavy_cells_excluded": True,
        },
        "features": {
            "model_features": track_a_features,
            "feature_descriptions": {
                **feat_desc_common,
                "delta_ndvi": "Incoming-scene terrestrial-centered NDVI anomaly (SR_B5, SR_B4)",
                "delta_ndbi": "Incoming-scene terrestrial-centered NDBI anomaly (SR_B6, SR_B5)",
                "delta_mndwi": "Incoming-scene terrestrial-centered MNDWI anomaly (SR_B3, SR_B6)",
                "delta_albedo": "Incoming-scene terrestrial-centered Liang (2001) shortwave albedo anomaly",
            },
        },
        "model_configuration": {
            "algorithm": "CatBoostRegressor",
            "hyperparameters": {**STAGE2C_CATBOOST_CONFIG, "iterations": STAGE2C_CATBOOST_SELECTED_ITERS, "random_seed": 42},
            "preprocessing": "Native CatBoost NaN handling for log1p_population_density_per_km2; scene-relative centering on incoming terrestrial median.",
        },
        "validation_metrics": {
            "buffered_spatial_r5_inductive": {"pooled": ta_buf["pooled"], "folds": ta_buf["folds"], "max_mem_vs_disk_diff": ta_buf["max_mem_vs_disk_diff"]},
            "combined_2025_deployment_reference": {"pooled": ta_c25_deploy["pooled"], "folds": ta_c25_deploy["folds"], "max_mem_vs_disk_diff": ta_c25_deploy["max_mem_vs_disk_diff"]},
            "combined_2025_strict_historical_fallback_diagnostic": {"pooled": ta_c25_strict["pooled"], "folds": ta_c25_strict["folds"], "max_mem_vs_disk_diff": ta_c25_strict["max_mem_vs_disk_diff"]},
        },
        "empirical_land_cover_residuals_oof": ta_buf["empirical_land_cover_residuals"],
        "known_failure_modes": [
            "Degrades by ~0.28°C if incoming-scene terrestrial optical medians are unavailable and substituted with historical medians (blocked by inference contract).",
            "Higher residuals in peri-urban cropland/grassland/shrubland fringes (RMSE ~1.8–2.2°C) than dense urban built-up cells (RMSE ~1.2–1.35°C).",
            "Degraded accuracy in late-May partial-cloud / convective shower scenes (e.g. LC09_20240505, RMSE ~2.9°C).",
            "Temporal mismatch between static WorldCover 2021 / WorldPop 2020 and rapid 2021-2025 peri-urban construction.",
        ],
        "runtime_requirements": {
            "inference_helper": "backend/app/services/urban_lst_inference.py::TrackANowcastingPredictor",
            "requires_incoming_optical_scene": True,
            "training_script": "backend/scripts/freeze_stage6b_models.py",
        },
        "artifact": {
            "model_binary_path": "backend/models/bengaluru_lst/track_a_nowcasting_v1/model.cbm",
            "model_binary_bytes": int(model_a_path.stat().st_size),
            "model_binary_sha256": sha_a,
        },
    }
    atomic_write_text(args.track_a_dir / "model_card.json", json.dumps(card_a, indent=2) + "\n")
    atomic_write_text(args.track_a_dir / "model_card.md", _render_model_card_md(card_a))

    # ------------------------------------------------------------------
    # 4. Fit & freeze final full-terrestrial Track B (13 features)
    # ------------------------------------------------------------------
    args.track_b_dir.mkdir(parents=True, exist_ok=True)
    X_full_b = terrestrial_df[track_b_features].astype(np.float64)
    cb_b = build_catboost_from_config(
        STAGE2C_CATBOOST_CONFIG,
        iterations_override=STAGE2C_CATBOOST_SELECTED_ITERS,
        thread_count=args.threads,
    )
    cb_b.fit(X_full_b, y_full)
    model_b_path = args.track_b_dir / "model.cbm"
    cb_b.save_model(str(model_b_path))
    sha_b = compute_file_sha256(model_b_path)

    schema_b = {
        "schema_version": "bengaluru_lst_track_b_schema_v1",
        "model_version": "track_b_static_v1",
        "target_column": PRIMARY_TARGET_COLUMN,
        "core_features": core,
        "terrain_features": terr,
        "model_features": track_b_features,
        "nullable_features": ["log1p_population_density_per_km2"],
        "uses_satellite_optical_inputs": False,
        "excluded_descriptive_context_features": [
            "building_footprint_coverage_fraction",
            "building_count_density_per_km2",
            "mean_building_footprint_area_m2",
            "median_building_footprint_area_m2",
            "building_area_iqr_m2",
            "road_length_density_km_per_km2",
            "major_road_length_density_km_per_km2",
            "intersection_density_per_km2",
        ],
    }
    atomic_write_text(args.track_b_dir / "feature_schema.json", json.dumps(schema_b, indent=2) + "\n")

    card_b = {
        "model_name": "Bengaluru Daytime ΔLST Static Structural Baseline Model (Track B)",
        "model_version": "track_b_static_v1",
        "created_at_utc": now_utc,
        "disclaimers": [COMMON_DISCLAIMER, TRACK_B_DISCLAIMER],
        "intended_use": (
            "Static structural baseline estimating typical pre-monsoon daytime Landsat ΔLST "
            "patterns across Bengaluru H3 r8 cells without requiring real-time satellite optical imagery."
        ),
        "out_of_scope_uses": [
            "Validated future-climate forecasting.",
            "Causal simulation of urban planning interventions (e.g., densification, tree planting).",
            "Direct proxy for 2-metre air temperature, wet-bulb temperature, or UTCI.",
        ],
        "selection_rationale": (
            "Frozen with 13 features (Core 8 + Copernicus GLO-30 Terrain 5), excluding the 8 Stage 5B "
            "2D urban morphology features. Adding terrain to Core 8 improved CatBoost by -0.0823°C "
            "Buffered Spatial RMSE (5/5 folds) and -0.0523°C Combined 2025 RMSE with zero temporal mismatch. "
            "Adding 2026 2D morphology on top of terrain yielded negligible gain (-0.0083°C spatial, -0.0008°C "
            "Combined 2025) due to r = 0.89–0.93 collinearity with WorldCover built_up_fraction and absence of "
            "3D building heights; morphology is retained solely as descriptive neighbourhood UI context."
        ),
        "target_definition": {
            "column": PRIMARY_TARGET_COLUMN,
            "units": "degrees Celsius (scene-relative anomaly)",
            "formula": "cell_lst_median_c - scene_terrestrial_median_lst_c",
            "native_thermal_resolution": "~100 m TIRS resampled to 30 m and aggregated to H3 r8",
        },
        "training_data": {
            "dataset_parquet": str(args.dataset),
            "terrestrial_rows": int(len(terrestrial_df)),
            "unique_terrestrial_h3_cells": int(terrestrial_df["h3_cell_id"].nunique()),
            "unique_scenes": int(terrestrial_df["scene_id"].nunique()),
            "temporal_coverage": "2021-2025, pre-monsoon March-May",
            "water_heavy_cells_excluded": True,
        },
        "features": {
            "model_features": track_b_features,
            "feature_descriptions": {
                **feat_desc_common,
                "elevation_median_m": "Copernicus GLO-30 DEM (EGM2008, 30m UTM) H3 r8 median elevation (m)",
                "slope_deg_median": "Horn (1981) 3x3 terrain slope H3 r8 median (degrees)",
                "aspect_northness": "Continuous surface-normal North component cos(aspect)*sin(slope)",
                "aspect_eastness": "Continuous surface-normal East component sin(aspect)*sin(slope)",
                "tpi_500m_median_m": "510 m radius Topographic Position Index H3 r8 median (m)",
            },
        },
        "model_configuration": {
            "algorithm": "CatBoostRegressor",
            "hyperparameters": {**STAGE2C_CATBOOST_CONFIG, "iterations": STAGE2C_CATBOOST_SELECTED_ITERS, "random_seed": 42},
            "preprocessing": "Native CatBoost NaN handling for log1p_population_density_per_km2; no scaling required.",
        },
        "validation_metrics": {
            "buffered_spatial_r5_inductive": {"pooled": tb_buf["pooled"], "folds": tb_buf["folds"], "max_mem_vs_disk_diff": tb_buf["max_mem_vs_disk_diff"]},
            "combined_2025_spatio_temporal": {"pooled": tb_c25["pooled"], "folds": tb_c25["folds"], "max_mem_vs_disk_diff": tb_c25["max_mem_vs_disk_diff"]},
        },
        "empirical_land_cover_residuals_oof": tb_buf["empirical_land_cover_residuals"],
        "known_failure_modes": [
            "Moderate out-of-time/out-of-space explanatory power (Combined 2025 R² = 0.2006, RMSE = 2.1377°C) because static layers cannot observe day-specific soil/vegetation moisture.",
            "Higher errors in peri-urban cropland, grassland, and shrubland (RMSE 2.22–2.53°C) than urban built-up cells (RMSE ~1.75°C).",
            "Temporal mismatch between WorldCover 2021 / WorldPop 2020 and post-2021 peri-urban expansion.",
            "Lacks 3D building heights, sky-view factor, and roof material albedo.",
        ],
        "runtime_requirements": {
            "inference_helper": "backend/app/services/urban_lst_inference.py::TrackBStaticPredictor",
            "requires_incoming_optical_scene": False,
            "training_script": "backend/scripts/freeze_stage6b_models.py",
        },
        "artifact": {
            "model_binary_path": "backend/models/bengaluru_lst/track_b_static_v1/model.cbm",
            "model_binary_bytes": int(model_b_path.stat().st_size),
            "model_binary_sha256": sha_b,
        },
    }
    atomic_write_text(args.track_b_dir / "model_card.json", json.dumps(card_b, indent=2) + "\n")
    atomic_write_text(args.track_b_dir / "model_card.md", _render_model_card_md(card_b))

    # ------------------------------------------------------------------
    # 5. End-to-end smoke verification via standalone inference helpers
    # ------------------------------------------------------------------
    pred_a = TrackANowcastingPredictor(args.track_a_dir)
    sample_scene_id = str(terrestrial_df["scene_id"].iloc[0])
    sample_scene = df.loc[df["scene_id"] == sample_scene_id].copy()
    res_a = pred_a.predict_scene(sample_scene, scene_id=sample_scene_id)
    assert res_a.status == "ok" and res_a.predictions is not None

    pred_b = TrackBStaticPredictor(args.track_b_dir)
    sample_cells = terrestrial_df.drop_duplicates("h3_cell_id")[["h3_cell_id", *track_b_features]].copy()
    res_b = pred_b.predict(sample_cells)
    assert res_b.status == "ok" and res_b.predictions is not None

    elapsed = round(time.perf_counter() - t0, 2)
    print(
        json.dumps(
            {
                "runtime_s": elapsed,
                "track_a_nowcasting_v1": {
                    "features": len(track_a_features),
                    "sha256": sha_a,
                    "bytes": int(model_a_path.stat().st_size),
                    "buffered_spatial_rmse_c": ta_buf["pooled"]["rmse_c"],
                    "combined_2025_deploy_ref_rmse_c": ta_c25_deploy["pooled"]["rmse_c"],
                    "combined_2025_strict_rmse_c": ta_c25_strict["pooled"]["rmse_c"],
                    "max_mem_vs_disk_diff": max(ta_buf["max_mem_vs_disk_diff"], ta_c25_deploy["max_mem_vs_disk_diff"]),
                    "smoke_scene_valid_preds": res_a.metadata["n_valid_predictions"],
                },
                "track_b_static_v1": {
                    "features": len(track_b_features),
                    "sha256": sha_b,
                    "bytes": int(model_b_path.stat().st_size),
                    "buffered_spatial_rmse_c": tb_buf["pooled"]["rmse_c"],
                    "combined_2025_rmse_c": tb_c25["pooled"]["rmse_c"],
                    "max_mem_vs_disk_diff": max(tb_buf["max_mem_vs_disk_diff"], tb_c25["max_mem_vs_disk_diff"]),
                    "smoke_cells_valid_preds": res_b.metadata["n_valid_predictions"],
                },
            },
            indent=2,
        ),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
