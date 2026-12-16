"""CLI to discover and harvest Bengaluru Landsat Collection 2 Level-2 LST (ST_B10).

Queries Microsoft Planetary Computer STAC for Landsat 8/9 WRS 144/051 Tier-1
scenes over Bengaluru, reads only the Bengaluru-windowed COG subsets (never
complete scenes), applies USGS quality control masks, and writes resumable
per-scene H3 observations and a JSON manifest to backend/data/cache/lst/bengaluru/.

Use --dry-run to inspect eligible scenes and estimated scope without downloading
raster data. Actual harvesting requires explicit --execute.
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import sys

try:
    from app.services.urban_grid import get_urban_grid
    from app.services.urban_lst import (
        DEFAULT_LST_CACHE_DIR,
        LandsatLstConfig,
        discover_bengaluru_landsat_scenes,
        estimate_harvest_scope,
        harvest_bengaluru_landsat_lst,
        is_scene_already_processed,
    )
except ModuleNotFoundError:
    sys.path.append(str(Path(__file__).resolve().parents[1]))
    from app.services.urban_grid import get_urban_grid
    from app.services.urban_lst import (
        DEFAULT_LST_CACHE_DIR,
        LandsatLstConfig,
        discover_bengaluru_landsat_scenes,
        estimate_harvest_scope,
        harvest_bengaluru_landsat_lst,
        is_scene_already_processed,
    )


def parse_months(raw: str) -> tuple[int, ...]:
    parts = [part.strip() for part in raw.split(",") if part.strip()]
    if not parts:
        raise argparse.ArgumentTypeError("--months must contain at least one month (1-12).")
    months: list[int] = []
    for part in parts:
        try:
            val = int(part)
        except ValueError as exc:
            raise argparse.ArgumentTypeError(f"Invalid month value: {part!r}") from exc
        if not (1 <= val <= 12):
            raise argparse.ArgumentTypeError(f"Month must be between 1 and 12, got {val}.")
        if val not in months:
            months.append(val)
    return tuple(sorted(months))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Discover and harvest Bengaluru Landsat 8/9 Collection 2 Level-2 "
            "Surface Temperature (ST_B10) aggregated to H3 cells."
        ),
    )
    parser.add_argument(
        "--start-year",
        type=int,
        default=2021,
        help="Start year (inclusive). Default: 2021 (aligned with 2021 WorldCover / 2020 WorldPop).",
    )
    parser.add_argument(
        "--end-year",
        type=int,
        default=2025,
        help="End year (inclusive). Default: 2025.",
    )
    parser.add_argument(
        "--months",
        type=parse_months,
        default=(3, 4, 5),
        help="Comma-separated month numbers (1-12). Default: 3,4,5 (pre-monsoon summer).",
    )
    parser.add_argument(
        "--max-cloud-cover",
        type=float,
        default=30.0,
        help="STAC discovery scene-level cloud cover pre-filter (%%). Default: 30.0.",
    )
    parser.add_argument(
        "--h3-resolution",
        type=int,
        default=8,
        help="Canonical Bengaluru H3 grid resolution. Default: 8.",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=DEFAULT_LST_CACHE_DIR,
        help=f"Output cache directory. Default: {DEFAULT_LST_CACHE_DIR}",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Query STAC metadata only and print eligible scenes and estimated scope without downloading rasters.",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Explicitly authorize windowed COG harvesting and cache output writes.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Reprocess scenes even if already cached on disk.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="output_json",
        help="Print structured JSON summary.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.end_year < args.start_year:
        print(
            f"Error: --end-year ({args.end_year}) must be >= --start-year ({args.start_year}).",
            file=sys.stderr,
        )
        return 2

    if not args.dry_run and not args.execute:
        print(
            "No action taken: pass --dry-run to inspect eligible scenes without downloading "
            "rasters, or pass --execute to explicitly start windowed COG harvesting.",
            file=sys.stderr,
        )
        return 2

    if args.start_year < 2021:
        print(
            "Warning: start-year < 2021 includes historical scenes outside the 2021-2025 "
            "period aligned with 2021 ESA WorldCover and 2020 WorldPop features.",
            file=sys.stderr,
        )

    config = LandsatLstConfig(
        start_year=args.start_year,
        end_year=args.end_year,
        months=args.months,
        max_cloud_cover=args.max_cloud_cover,
        h3_resolution=args.h3_resolution,
        cache_dir=args.cache_dir,
    )

    grid = get_urban_grid("Bengaluru", resolution=config.h3_resolution)
    if not grid.supported or not grid.cells:
        print("Error: Bengaluru canonical H3 grid could not be built.", file=sys.stderr)
        return 1

    if args.dry_run:
        scenes = discover_bengaluru_landsat_scenes(config)
        scope = estimate_harvest_scope(scenes, cell_count=len(grid.cells))
        by_year = Counter(scene.year for scene in scenes)
        by_platform = Counter(scene.platform for scene in scenes)
        cached_count = sum(
            1
            for scene in scenes
            if is_scene_already_processed(config.cache_dir, scene.scene_id)[0]
        )

        payload = {
            "mode": "dry_run",
            "raster_data_downloaded": False,
            "config": {
                "start_year": config.start_year,
                "end_year": config.end_year,
                "months": list(config.months),
                "max_cloud_cover": config.max_cloud_cover,
                "h3_resolution": config.h3_resolution,
                "wrs_path": config.wrs_path,
                "wrs_row": config.wrs_row,
                "collection_category": config.collection_category,
                "cache_dir": str(config.cache_dir),
                "force": args.force,
            },
            "scope_estimate": {
                **scope,
                "already_cached_scenes": cached_count,
                "scenes_pending_processing": len(scenes) if args.force else len(scenes) - cached_count,
            },
            "counts_by_year": dict(sorted(by_year.items())),
            "counts_by_platform": dict(sorted(by_platform.items())),
            "eligible_scenes": [
                {
                    "scene_id": s.scene_id,
                    "acquisition_date": s.acquisition_date,
                    "platform": s.platform,
                    "wrs": f"{s.wrs_path}/{s.wrs_row}",
                    "tier": s.collection_category,
                    "scene_cloud_cover_pct": s.scene_cloud_cover_pct,
                }
                for s in scenes
            ],
        }

        if args.output_json:
            print(json.dumps(payload, indent=2))
        else:
            print("=== Bengaluru Landsat C2 L2 LST Dry Run (No Rasters Downloaded) ===")
            print(
                f"Period: {config.start_year}-{config.end_year} | Months: {list(config.months)} | "
                f"WRS: {config.wrs_path}/{config.wrs_row} {config.collection_category} | "
                f"Max scene cloud cover: <= {config.max_cloud_cover:.1f}% | H3 r{config.h3_resolution} ({len(grid.cells)} cells)"
            )
            print(f"Eligible scenes discovered: {len(scenes)} (already cached: {cached_count})")
            print(f"By year: {dict(sorted(by_year.items()))}")
            print(f"By platform: {dict(sorted(by_platform.items()))}")
            print(
                f"Estimated windowed COG transfer: ~{scope['estimated_windowed_network_transfer_mb']} MB "
                f"(avoids ~{scope['estimated_full_scene_download_avoided_gb']} GB of full-scene downloads)"
            )
            print(
                f"Estimated accepted scenes: {scope['estimated_accepted_scenes_range'][0]}-"
                f"{scope['estimated_accepted_scenes_range'][1]} | "
                f"Estimated H3 observations: {scope['estimated_observations_range'][0]:,}-"
                f"{scope['estimated_observations_range'][1]:,} | "
                f"Estimated JSONL size: {scope['estimated_jsonl_output_mb_range'][0]}-"
                f"{scope['estimated_jsonl_output_mb_range'][1]} MB"
            )
            print("")
            print(f"{'Date':<12} {'Platform':<10} {'Cloud%':>7}  {'Scene ID'}")
            print("-" * 78)
            for s in scenes:
                cc_str = f"{s.scene_cloud_cover_pct:6.2f}%" if s.scene_cloud_cover_pct is not None else "    n/a"
                print(f"{s.acquisition_date:<12} {s.platform:<10} {cc_str:>7}  {s.scene_id}")
        return 0

    manifest = harvest_bengaluru_landsat_lst(
        config,
        force=args.force,
        cells=grid.cells,
    )
    if args.output_json:
        print(json.dumps(manifest["summary"], indent=2))
    else:
        summary = manifest["summary"]
        print("=== Bengaluru Landsat C2 L2 LST Harvest Complete ===")
        print(f"Dataset JSONL: {manifest['dataset_path']}")
        print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
