"""CLI to extract Bengaluru H3 r8 urban morphology features (Microsoft Global ML Buildings + OSM Roads)
and build the separate Stage 5B ML dataset.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

try:
    from app.services.urban_lst_morphology import (
        DEFAULT_MORPHOLOGY_CACHE_DIR,
        DEFAULT_STAGE5B_ML_DIR,
        build_stage5b_dataset,
        discover_ms_building_links,
        extract_bengaluru_morphology_features,
    )
except ModuleNotFoundError:
    sys.path.append(str(Path(__file__).resolve().parents[1]))
    from app.services.urban_lst_morphology import (
        DEFAULT_MORPHOLOGY_CACHE_DIR,
        DEFAULT_STAGE5B_ML_DIR,
        build_stage5b_dataset,
        discover_ms_building_links,
        extract_bengaluru_morphology_features,
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Extract Bengaluru H3 r8 urban morphology features and build Stage 5B dataset.",
    )
    parser.add_argument("--h3-resolution", type=int, default=8)
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_MORPHOLOGY_CACHE_DIR)
    parser.add_argument("--ml-output-dir", type=Path, default=DEFAULT_STAGE5B_ML_DIR)
    parser.add_argument("--dry-run", action="store_true", help="List Microsoft Building quadkey links without downloading.")
    parser.add_argument("--execute", action="store_true", help="Extract morphology features and build Stage 5B dataset.")
    parser.add_argument("--force", action="store_true", help="Force re-download and re-extraction.")
    parser.add_argument("--build-ml-dataset", action="store_true", help="Only build Stage 5B Parquet from cached JSONL.")
    args = parser.parse_args()

    if args.dry_run:
        links = discover_ms_building_links()
        print(json.dumps({"ms_building_quadkeys": links}, indent=2))
        return 0

    if args.execute:
        morph_manifest = extract_bengaluru_morphology_features(
            h3_resolution=args.h3_resolution,
            cache_dir=args.cache_dir,
            force=args.force,
        )
        print("=== Urban Morphology Extraction Summary ===")
        print(json.dumps(morph_manifest, indent=2))
        ml_manifest = build_stage5b_dataset(
            morphology_jsonl=Path(morph_manifest["morphology_jsonl"]),
            output_dir=args.ml_output_dir,
        )
        print("=== Stage 5B ML Dataset Built ===")
        print(json.dumps(ml_manifest, indent=2))
        return 0

    if args.build_ml_dataset:
        ml_manifest = build_stage5b_dataset(
            morphology_jsonl=args.cache_dir / f"bengaluru_morphology_r{args.h3_resolution}.jsonl",
            output_dir=args.ml_output_dir,
        )
        print("=== Stage 5B ML Dataset Built ===")
        print(json.dumps(ml_manifest, indent=2))
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
