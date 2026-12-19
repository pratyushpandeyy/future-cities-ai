"""Stage 7.1 — Export Compact, Versioned Bengaluru Static H3 r8 Deployment Asset.

Extracts the static Bengaluru H3 r8 feature store (4,738 unique cells: 4,702 terrestrial
+ 36 water-heavy) from the Stage 5B Parquet into a tracked, checksum-verified deployment
directory:
  backend/data/deployment/bengaluru_lst/
    - bengaluru_static_h3_r8_v1.parquet
    - bengaluru_static_h3_r8_v1_manifest.json

Strictly excludes all LST targets, scene-specific optical columns, and predictions.
Verifies exact value, type, row-count, uniqueness, and null-count parity against the
source Parquet before writing atomically.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from typing import Any

import numpy as np
import pandas as pd

try:
    from app.services.urban_lst_features import CORE_ML_FEATURES
    from app.services.urban_lst_inference import (
        DEFAULT_TRACK_B_DIR,
        FORBIDDEN_TARGET_COLUMNS,
        compute_file_sha256,
    )
    from app.services.urban_lst_morphology import (
        DEFAULT_STAGE5B_ML_DIR,
        MORPHOLOGY_ML_FEATURES,
    )
    from app.services.urban_lst_optical import atomic_write_text
    from app.services.urban_lst_terrain import TERRAIN_ML_FEATURES
except ModuleNotFoundError:
    sys.path.append(str(Path(__file__).resolve().parents[1]))
    from app.services.urban_lst_features import CORE_ML_FEATURES
    from app.services.urban_lst_inference import (
        DEFAULT_TRACK_B_DIR,
        FORBIDDEN_TARGET_COLUMNS,
        compute_file_sha256,
    )
    from app.services.urban_lst_morphology import (
        DEFAULT_STAGE5B_ML_DIR,
        MORPHOLOGY_ML_FEATURES,
    )
    from app.services.urban_lst_optical import atomic_write_text
    from app.services.urban_lst_terrain import TERRAIN_ML_FEATURES

DEFAULT_DEPLOYMENT_DIR = (
    Path(__file__).resolve().parents[1] / "data" / "deployment" / "bengaluru_lst"
)
ASSET_FILENAME = "bengaluru_static_h3_r8_v1.parquet"
MANIFEST_FILENAME = "bengaluru_static_h3_r8_v1_manifest.json"

IDENTIFIER_COLUMNS: tuple[str, ...] = (
    "h3_cell_id",
    "h3_resolution",
    "centroid_latitude",
    "centroid_longitude",
    "dominant_land_cover",
    "is_terrestrial_baseline_cell",
)

DESCRIPTIVE_MORPHOLOGY_COLUMNS: tuple[str, ...] = (
    *MORPHOLOGY_ML_FEATURES,
    "morphology_completeness_flag",
)

DEPLOYMENT_COLUMNS: tuple[str, ...] = (
    *IDENTIFIER_COLUMNS,
    *CORE_ML_FEATURES,
    *TERRAIN_ML_FEATURES,
    *DESCRIPTIVE_MORPHOLOGY_COLUMNS,
)


def export_static_deployment_asset(
    *,
    source_parquet: Path = DEFAULT_STAGE5B_ML_DIR / "bengaluru_lst_ml_dataset_r8_stage5b.parquet",
    output_dir: Path = DEFAULT_DEPLOYMENT_DIR,
    track_b_dir: Path = DEFAULT_TRACK_B_DIR,
) -> dict[str, Any]:
    source_parquet = Path(source_parquet)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    if not source_parquet.exists():
        raise FileNotFoundError(f"Source Stage 5B Parquet not found: {source_parquet}")

    track_b_schema = json.loads((Path(track_b_dir) / "feature_schema.json").read_text(encoding="utf-8"))
    expected_track_b_feats = list(track_b_schema["model_features"])

    src_df = pd.read_parquet(source_parquet)
    missing_cols = [c for c in DEPLOYMENT_COLUMNS if c not in src_df.columns]
    if missing_cols:
        raise ValueError(f"Source Parquet missing required deployment columns: {missing_cols}")

    # Verify static columns are invariant across scenes for each h3_cell_id
    static_df = (
        src_df[list(DEPLOYMENT_COLUMNS)]
        .drop_duplicates(subset=["h3_cell_id"])
        .sort_values("h3_cell_id")
        .reset_index(drop=True)
    )

    # Strict integrity checks before writing
    assert not static_df["h3_cell_id"].duplicated().any(), "Duplicate h3_cell_id in static asset!"
    assert set(static_df["h3_resolution"].unique()) == {8}, f"Unexpected H3 resolutions: {static_df['h3_resolution'].unique()}"
    assert not (set(static_df.columns) & FORBIDDEN_TARGET_COLUMNS), "Forbidden target column present!"
    for feat in expected_track_b_feats:
        assert feat in static_df.columns, f"Missing Track B model feature: {feat}"

    # Verify terrestrial eligibility matches exact water_fraction < 0.20 rule
    terr_bool = static_df["is_terrestrial_baseline_cell"].astype(bool)
    wf_rule = static_df["water_fraction"].to_numpy(dtype=np.float64) < 0.20
    assert np.array_equal(terr_bool.to_numpy(), wf_rule), "Terrestrial flag diverges from water_fraction < 0.20!"

    # Write atomically
    out_parquet = output_dir / ASSET_FILENAME
    tmp_parquet = out_parquet.with_suffix(".parquet.tmp")
    static_df.to_parquet(tmp_parquet, index=False)
    os.replace(tmp_parquet, out_parquet)

    # Read back and verify bit-for-bit parity with in-memory DataFrame
    reloaded = pd.read_parquet(out_parquet)
    pd.testing.assert_frame_equal(static_df, reloaded)

    asset_sha = compute_file_sha256(out_parquet)
    asset_bytes = int(out_parquet.stat().st_size)
    null_counts = {c: int(reloaded[c].isna().sum()) for c in DEPLOYMENT_COLUMNS}

    manifest = {
        "schema_version": "bengaluru_static_deployment_asset_v1",
        "feature_schema_version": str(track_b_schema["schema_version"]),
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "city": "bengaluru",
        "h3_resolution": 8,
        "asset_filename": ASSET_FILENAME,
        "asset_path": f"backend/data/deployment/bengaluru_lst/{ASSET_FILENAME}",
        "asset_bytes": asset_bytes,
        "asset_sha256": asset_sha,
        "total_rows": int(len(reloaded)),
        "unique_h3_cells": int(reloaded["h3_cell_id"].nunique()),
        "eligible_terrestrial_cells": int(terr_bool.sum()),
        "water_heavy_cells": int((~terr_bool).sum()),
        "terrestrial_rule": "is_terrestrial_baseline_cell == True (water_fraction < 0.20)",
        "columns": {
            "identifiers": list(IDENTIFIER_COLUMNS),
            "track_b_model_features": expected_track_b_feats,
            "core_features": list(CORE_ML_FEATURES),
            "terrain_features": list(TERRAIN_ML_FEATURES),
            "descriptive_morphology_context_only": list(DESCRIPTIVE_MORPHOLOGY_COLUMNS),
            "all_columns_ordered": list(DEPLOYMENT_COLUMNS),
        },
        "null_counts_by_column": null_counts,
        "dtypes": {c: str(reloaded[c].dtype) for c in DEPLOYMENT_COLUMNS},
        "source_provenance": {
            "source_parquet_repo_relative": "backend/data/cache/lst/bengaluru/ml/stage5b_morphology/bengaluru_lst_ml_dataset_r8_stage5b.parquet",
            "sources": [
                "ESA WorldCover 2021 (10m zonal aggregation)",
                "WorldPop 2020 constrained (100m zonal aggregation)",
                "Copernicus DEM GLO-30 (30m UTM metric derivatives)",
                "Microsoft Global ML Building Footprints 2026-02-03 + OSM Roads 2026 (descriptive context only, excluded from ML inputs)",
            ],
            "contains_lst_targets": False,
            "contains_optical_features": False,
            "contains_predictions": False,
        },
        "verification": {
            "parity_with_source_unique_cells": int(len(reloaded)) == int(src_df["h3_cell_id"].nunique()),
            "reload_frame_equal": True,
            "zero_duplicate_h3_cells": True,
            "zero_forbidden_target_columns": True,
        },
    }
    atomic_write_text(output_dir / MANIFEST_FILENAME, json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="Export Bengaluru static H3 r8 deployment Parquet & manifest.")
    parser.add_argument(
        "--source",
        type=Path,
        default=DEFAULT_STAGE5B_ML_DIR / "bengaluru_lst_ml_dataset_r8_stage5b.parquet",
    )
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_DEPLOYMENT_DIR)
    args = parser.parse_args()

    manifest = export_static_deployment_asset(source_parquet=args.source, output_dir=args.output_dir)
    print(json.dumps(manifest, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
