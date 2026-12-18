"""Stage 4 Evaluation: Copernicus GLO-30 Terrain Features added to Core-8 & Stage 3 Optical-12.

Evaluates the exact fixed global Stage 2C Ridge and CatBoost configurations (no re-tuning)
on identical Buffered Spatial r5 (inductive, 2-ring buffer) and Combined 2025 Spatio-Temporal
splits across controlled terrain feature sets:
  1. baseline_core8                      (8 features)
  2. stage3_core8_optical4               (12 features)
  3. stage4_core8_optical4_elev_slope    (14 features: + elevation, slope)
  4. stage4_core8_optical4_elev_slope_tpi(15 features: + elevation, slope, TPI)
  5. stage4_core8_optical4_terrain5      (17 features: + elevation, slope, aspect N/E, TPI)
  6. core8_plus_terrain5                 (13 features: static-only terrain ablation without optical)
  7. terrain_only_5                      (5 features: terrain-only diagnostic)

Preserves all Stage 2B, Stage 2C, and Stage 3 artefacts untouched; writes outputs under:
  backend/data/cache/lst/bengaluru/ml/stage4_terrain/
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time
from typing import Any

import numpy as np
import pandas as pd

try:
    from app.services.urban_lst_features import (
        CORE_ML_FEATURES,
        PRIMARY_TARGET_COLUMN,
        split_terrestrial_and_water_heavy,
    )
    from app.services.urban_lst_optical import OPTICAL_ML_FEATURES, atomic_write_text
    from app.services.urban_lst_terrain import (
        DEFAULT_STAGE4_TERRAIN_ML_DIR,
        TERRAIN_ML_FEATURES,
    )
    from scripts.evaluate_stage3_optical_features import (
        STAGE2C_CATBOOST_CONFIG,
        STAGE2C_CATBOOST_SELECTED_ITERS,
        STAGE2C_RIDGE_CONFIG,
        evaluate_feature_set_buffered_spatial,
        evaluate_feature_set_combined_2025,
    )
    from scripts.tune_bengaluru_lst_models import DEFAULT_CATBOOST_THREADS
except ModuleNotFoundError:
    sys.path.append(str(Path(__file__).resolve().parents[1]))
    from app.services.urban_lst_features import (
        CORE_ML_FEATURES,
        PRIMARY_TARGET_COLUMN,
        split_terrestrial_and_water_heavy,
    )
    from app.services.urban_lst_optical import OPTICAL_ML_FEATURES, atomic_write_text
    from app.services.urban_lst_terrain import (
        DEFAULT_STAGE4_TERRAIN_ML_DIR,
        TERRAIN_ML_FEATURES,
    )
    from scripts.evaluate_stage3_optical_features import (
        STAGE2C_CATBOOST_CONFIG,
        STAGE2C_CATBOOST_SELECTED_ITERS,
        STAGE2C_RIDGE_CONFIG,
        evaluate_feature_set_buffered_spatial,
        evaluate_feature_set_combined_2025,
    )
    from scripts.tune_bengaluru_lst_models import DEFAULT_CATBOOST_THREADS


def compute_terrain_diagnostics(terrestrial_df: pd.DataFrame) -> dict[str, Any]:
    cols = list(TERRAIN_ML_FEATURES)
    missing = {c: int(terrestrial_df[c].isna().sum()) for c in cols}
    missing_pct = {c: round(100.0 * missing[c] / len(terrestrial_df), 3) for c in cols}

    # Unique H3 cell distributions (terrain is static across scenes)
    cell_df = terrestrial_df.drop_duplicates(subset=["h3_cell_id"])
    cell_stats: dict[str, dict[str, float | int | None]] = {}
    for c in cols:
        s = cell_df[c].dropna()
        cell_stats[c] = {
            "unique_cells_valid": int(len(s)),
            "unique_cells_missing": int(cell_df[c].isna().sum()),
            "min": round(float(s.min()), 4) if len(s) else None,
            "p05": round(float(s.quantile(0.05)), 4) if len(s) else None,
            "median": round(float(s.median()), 4) if len(s) else None,
            "mean": round(float(s.mean()), 4) if len(s) else None,
            "std": round(float(s.std()), 4) if len(s) else None,
            "p95": round(float(s.quantile(0.95)), 4) if len(s) else None,
            "max": round(float(s.max()), 4) if len(s) else None,
        }

    corrs = {
        c: round(float(terrestrial_df[c].corr(terrestrial_df[PRIMARY_TARGET_COLUMN])), 4)
        for c in cols
    }
    return {
        "terrestrial_rows": int(len(terrestrial_df)),
        "unique_terrestrial_h3_cells": int(len(cell_df)),
        "missing_counts_rows": missing,
        "missing_pct_rows": missing_pct,
        "cell_distributions": cell_stats,
        "pearson_corr_with_delta_lst_median_c": corrs,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Evaluate Stage 4 Copernicus GLO-30 terrain features against Stage 2C/Stage 3 baselines.",
    )
    parser.add_argument(
        "--dataset",
        type=Path,
        default=DEFAULT_STAGE4_TERRAIN_ML_DIR / "bengaluru_lst_ml_dataset_r8_terrain.parquet",
    )
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_STAGE4_TERRAIN_ML_DIR)
    parser.add_argument("--threads", type=int, default=DEFAULT_CATBOOST_THREADS)
    args = parser.parse_args()

    t0 = time.perf_counter()
    df = pd.read_parquet(args.dataset)
    terrestrial_df, _ = split_terrestrial_and_water_heavy(df)

    core = list(CORE_ML_FEATURES)
    opt = list(OPTICAL_ML_FEATURES)
    terr = list(TERRAIN_ML_FEATURES)

    feature_sets: dict[str, list[str]] = {
        "baseline_core8": core,
        "stage3_core8_optical4": core + opt,
        "stage4_core8_optical4_elev_slope": core + opt + ["elevation_median_m", "slope_deg_median"],
        "stage4_core8_optical4_elev_slope_tpi": core + opt + ["elevation_median_m", "slope_deg_median", "tpi_500m_median_m"],
        "stage4_core8_optical4_terrain5": core + opt + terr,
        "core8_plus_terrain5": core + terr,
        "terrain_only_5": terr,
    }

    diagnostics = compute_terrain_diagnostics(terrestrial_df)
    buffered_results: dict[str, Any] = {}
    combined_results: dict[str, Any] = {}

    for name, feats in feature_sets.items():
        buffered_results[name] = evaluate_feature_set_buffered_spatial(
            terrestrial_df,
            features=feats,
            catboost_iterations=STAGE2C_CATBOOST_SELECTED_ITERS,
            thread_count=args.threads,
        )
        combined_results[name] = evaluate_feature_set_combined_2025(
            terrestrial_df,
            features=feats,
            catboost_iterations=STAGE2C_CATBOOST_SELECTED_ITERS,
            thread_count=args.threads,
        )

    elapsed = round(time.perf_counter() - t0, 2)
    report = {
        "schema_version": "bengaluru_lst_stage4_terrain_eval_v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "runtime_s": elapsed,
        "evaluation_note": (
            "All feature sets use the identical fixed global Stage 2C selected configs "
            "(iterations=130 for CatBoost, alpha=0.1 for Ridge) without per-fold re-tuning "
            "for controlled apples-to-apples ablation."
        ),
        "fixed_stage2c_configs": {
            "ridge": STAGE2C_RIDGE_CONFIG,
            "catboost": {
                **STAGE2C_CATBOOST_CONFIG,
                "selected_iterations": STAGE2C_CATBOOST_SELECTED_ITERS,
            },
        },
        "terrain_diagnostics": diagnostics,
        "buffered_spatial_r5": buffered_results,
        "combined_2025_spatio_temporal": combined_results,
    }

    args.output_dir.mkdir(parents=True, exist_ok=True)
    out_path = args.output_dir / "stage4_terrain_evaluation_report.json"
    atomic_write_text(out_path, json.dumps(report, indent=2) + "\n")

    summary = {
        "runtime_s": elapsed,
        "terrain_diagnostics": diagnostics,
        "buffered_spatial_r5_pooled": {
            k: {m: v["pooled_metrics"][m] for m in ("ridge", "catboost")}
            for k, v in buffered_results.items()
        },
        "combined_2025_pooled": {
            k: {m: v["pooled_metrics"][m] for m in ("ridge", "catboost")}
            for k, v in combined_results.items()
        },
    }
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
