"""Stage 5B Evaluation: Urban Morphology Features on Track 2 (Static Planning Model)
and Secondary Check on Track 1 (Stage 3 Optical Model).

Evaluates the exact fixed global Stage 2C Ridge and CatBoost configurations (no re-tuning)
on identical Buffered Spatial r5 (inductive, 2-ring buffer) and Combined 2025 Spatio-Temporal
splits across:

Primary Track 2 (Static Structural / Urban Planning Model):
  1. core8_baseline                    (8: WorldCover 7 + log1p WorldPop)
  2. core8_plus_terrain5               (13: Core 8 + Copernicus GLO-30 Terrain 5)
  3. core8_plus_morph_buildings5       (13: Core 8 + Microsoft Building Morphology 5)
  4. core8_plus_morph_roads3           (11: Core 8 + OSM Road Morphology 3)
  5. core8_plus_morph_all8             (16: Core 8 + All Morphology 8)
  6. core8_plus_terrain5_morph_all8    (21: Core 8 + Terrain 5 + All Morphology 8)

Secondary Track 1 Check (Satellite-Backed Optical Model):
  7. stage3_core8_optical4             (12: Core 8 + Optical 4)
  8. stage3_plus_morph_all8            (20: Core 8 + Optical 4 + All Morphology 8)

Preserves all Stage 2B, 2C, 3, 4, and 5A artefacts untouched; writes outputs under:
  backend/data/cache/lst/bengaluru/ml/stage5b_morphology/
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time
from typing import Any

import pandas as pd

try:
    from app.services.urban_lst_features import (
        CORE_ML_FEATURES,
        PRIMARY_TARGET_COLUMN,
        split_terrestrial_and_water_heavy,
    )
    from app.services.urban_lst_morphology import (
        DEFAULT_STAGE5B_ML_DIR,
        MORPHOLOGY_BUILDING_FEATURES,
        MORPHOLOGY_ML_FEATURES,
        MORPHOLOGY_ROAD_FEATURES,
    )
    from app.services.urban_lst_optical import OPTICAL_ML_FEATURES, atomic_write_text
    from app.services.urban_lst_terrain import TERRAIN_ML_FEATURES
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
    from app.services.urban_lst_morphology import (
        DEFAULT_STAGE5B_ML_DIR,
        MORPHOLOGY_BUILDING_FEATURES,
        MORPHOLOGY_ML_FEATURES,
        MORPHOLOGY_ROAD_FEATURES,
    )
    from app.services.urban_lst_optical import OPTICAL_ML_FEATURES, atomic_write_text
    from app.services.urban_lst_terrain import TERRAIN_ML_FEATURES
    from scripts.evaluate_stage3_optical_features import (
        STAGE2C_CATBOOST_CONFIG,
        STAGE2C_CATBOOST_SELECTED_ITERS,
        STAGE2C_RIDGE_CONFIG,
        evaluate_feature_set_buffered_spatial,
        evaluate_feature_set_combined_2025,
    )
    from scripts.tune_bengaluru_lst_models import DEFAULT_CATBOOST_THREADS


def compute_morphology_diagnostics(terrestrial_df: pd.DataFrame) -> dict[str, Any]:
    cols = list(MORPHOLOGY_ML_FEATURES)
    cell_df = terrestrial_df.drop_duplicates(subset=["h3_cell_id"])
    missing_rows = {c: int(terrestrial_df[c].isna().sum()) for c in cols}
    missing_pct = {c: round(100.0 * missing_rows[c] / len(terrestrial_df), 3) for c in cols}

    cell_stats: dict[str, dict[str, Any]] = {}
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
    completeness_flags = (
        {str(k): int(v) for k, v in cell_df["morphology_completeness_flag"].value_counts().items()}
        if "morphology_completeness_flag" in cell_df.columns
        else {}
    )
    return {
        "terrestrial_rows": int(len(terrestrial_df)),
        "unique_terrestrial_h3_cells": int(len(cell_df)),
        "missing_counts_rows": missing_rows,
        "missing_pct_rows": missing_pct,
        "completeness_flags_terrestrial_cells": completeness_flags,
        "cell_distributions": cell_stats,
        "pearson_corr_with_delta_lst_median_c": corrs,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Evaluate Stage 5B urban morphology features on Track 2 (static) and Track 1 (optical).",
    )
    parser.add_argument(
        "--dataset",
        type=Path,
        default=DEFAULT_STAGE5B_ML_DIR / "bengaluru_lst_ml_dataset_r8_stage5b.parquet",
    )
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_STAGE5B_ML_DIR)
    parser.add_argument("--threads", type=int, default=DEFAULT_CATBOOST_THREADS)
    args = parser.parse_args()

    t0 = time.perf_counter()
    df = pd.read_parquet(args.dataset)
    terrestrial_df, _ = split_terrestrial_and_water_heavy(df)

    core = list(CORE_ML_FEATURES)
    terr = list(TERRAIN_ML_FEATURES)
    opt = list(OPTICAL_ML_FEATURES)
    mb = list(MORPHOLOGY_BUILDING_FEATURES)
    mr = list(MORPHOLOGY_ROAD_FEATURES)
    mall = list(MORPHOLOGY_ML_FEATURES)

    feature_sets: dict[str, list[str]] = {
        # Primary Track 2 (Static Structural)
        "core8_baseline": core,
        "core8_plus_terrain5": core + terr,
        "core8_plus_morph_buildings5": core + mb,
        "core8_plus_morph_roads3": core + mr,
        "core8_plus_morph_all8": core + mall,
        "core8_plus_terrain5_morph_all8": core + terr + mall,
        # Secondary Track 1 Check (Optical)
        "stage3_core8_optical4": core + opt,
        "stage3_plus_morph_all8": core + opt + mall,
    }

    diagnostics = compute_morphology_diagnostics(terrestrial_df)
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
        "schema_version": "bengaluru_lst_stage5b_morphology_eval_v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "runtime_s": elapsed,
        "fixed_stage2c_configs": {
            "ridge": STAGE2C_RIDGE_CONFIG,
            "catboost": {
                **STAGE2C_CATBOOST_CONFIG,
                "selected_iterations": STAGE2C_CATBOOST_SELECTED_ITERS,
            },
        },
        "morphology_diagnostics": diagnostics,
        "buffered_spatial_r5": buffered_results,
        "combined_2025_spatio_temporal": combined_results,
    }

    args.output_dir.mkdir(parents=True, exist_ok=True)
    out_path = args.output_dir / "stage5b_morphology_evaluation_report.json"
    atomic_write_text(out_path, json.dumps(report, indent=2) + "\n")

    summary = {
        "runtime_s": elapsed,
        "morphology_diagnostics": diagnostics,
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
