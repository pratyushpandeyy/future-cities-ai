"""CLI to harvest scene-matched Landsat C2 L2 optical indices for accepted Stage 1C scenes."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

try:
    from app.services.urban_lst_optical import (
        DEFAULT_OPTICAL_CACHE_DIR,
        DEFAULT_STAGE3_OPTICAL_ML_DIR,
        build_expanded_optical_ml_dataset,
        discover_optical_assets_for_scenes,
        harvest_bengaluru_optical_indices,
        is_optical_scene_cached,
        load_accepted_lst_scene_ids,
    )
except ModuleNotFoundError:
    sys.path.append(str(Path(__file__).resolve().parents[1]))
    from app.services.urban_lst_optical import (
        DEFAULT_OPTICAL_CACHE_DIR,
        DEFAULT_STAGE3_OPTICAL_ML_DIR,
        build_expanded_optical_ml_dataset,
        discover_optical_assets_for_scenes,
        harvest_bengaluru_optical_indices,
        is_optical_scene_cached,
        load_accepted_lst_scene_ids,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Harvest scene-matched Landsat C2 L2 optical spectral indices (NDVI, NDBI, MNDWI, Albedo) for Bengaluru H3 r8.",
    )
    parser.add_argument("--h3-resolution", type=int, default=8)
    parser.add_argument("--optical-cache-dir", type=Path, default=DEFAULT_OPTICAL_CACHE_DIR)
    parser.add_argument("--ml-output-dir", type=Path, default=DEFAULT_STAGE3_OPTICAL_ML_DIR)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--build-ml-dataset", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not args.dry_run and not args.execute and not args.build_ml_dataset:
        print(
            "Pass --dry-run to inspect accepted optical scenes, --execute to harvest, "
            "or --build-ml-dataset to join cached optical indices to the ML Parquet.",
            file=sys.stderr,
        )
        return 2

    if args.dry_run:
        accepted_ids = load_accepted_lst_scene_ids(h3_resolution=args.h3_resolution)
        scenes = discover_optical_assets_for_scenes(accepted_ids)
        cached = sum(1 for s in scenes if is_optical_scene_cached(args.optical_cache_dir, s.scene_id)[0])
        print(
            json.dumps(
                {
                    "mode": "dry_run",
                    "accepted_lst_scenes": len(accepted_ids),
                    "optical_scenes_ready": len(scenes),
                    "already_cached": cached,
                    "scene_ids": [s.scene_id for s in scenes],
                },
                indent=2,
            ),
        )
        return 0

    if args.execute:
        manifest = harvest_bengaluru_optical_indices(
            optical_cache_dir=args.optical_cache_dir,
            h3_resolution=args.h3_resolution,
            force=args.force,
        )
        print("=== Optical Harvest Summary ===")
        print(json.dumps(manifest["summary"], indent=2))

    if args.build_ml_dataset or args.execute:
        _df, ml_manifest = build_expanded_optical_ml_dataset(
            optical_cache_dir=args.optical_cache_dir,
            output_dir=args.ml_output_dir,
            h3_resolution=args.h3_resolution,
            write_cache=True,
        )
        print("=== Expanded Optical ML Dataset Built ===")
        print(json.dumps(ml_manifest, indent=2))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
