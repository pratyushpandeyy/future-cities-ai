"""CLI to harvest Copernicus GLO-30 DEM terrain features for Bengaluru H3 r8 cells
and build the separate Stage 4 ML dataset (Core 8 + Optical 4 + Terrain 5).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

try:
    from app.services.urban_grid import get_urban_grid
    from app.services.urban_lst_terrain import (
        DEFAULT_STAGE4_TERRAIN_ML_DIR,
        DEFAULT_TERRAIN_CACHE_DIR,
        build_stage4_terrain_ml_dataset,
        discover_cop_dem_tiles,
        extract_bengaluru_terrain_features,
    )
except ModuleNotFoundError:
    sys.path.append(str(Path(__file__).resolve().parents[1]))
    from app.services.urban_grid import get_urban_grid
    from app.services.urban_lst_terrain import (
        DEFAULT_STAGE4_TERRAIN_ML_DIR,
        DEFAULT_TERRAIN_CACHE_DIR,
        build_stage4_terrain_ml_dataset,
        discover_cop_dem_tiles,
        extract_bengaluru_terrain_features,
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Extract Copernicus GLO-30 DEM terrain features for Bengaluru H3 r8 cells.",
    )
    parser.add_argument("--h3-resolution", type=int, default=8)
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_TERRAIN_CACHE_DIR)
    parser.add_argument("--ml-output-dir", type=Path, default=DEFAULT_STAGE4_TERRAIN_ML_DIR)
    parser.add_argument("--dry-run", action="store_true", help="Discover DEM tiles without reading rasters.")
    parser.add_argument("--execute", action="store_true", help="Run terrain extraction and build Stage 4 dataset.")
    parser.add_argument("--force", action="store_true", help="Force re-extraction even if cached.")
    parser.add_argument("--build-ml-dataset", action="store_true", help="Only build Stage 4 Parquet from cached terrain.")
    args = parser.parse_args()

    if args.dry_run:
        grid = get_urban_grid("bengaluru", resolution=args.h3_resolution)
        lons = [float(p[0]) for c in grid.cells for p in c.polygon]
        lats = [float(p[1]) for c in grid.cells for p in c.polygon]
        bbox = (min(lons) - 0.05, min(lats) - 0.05, max(lons) + 0.05, max(lats) + 0.05)
        tiles = discover_cop_dem_tiles(bbox)
        print(
            json.dumps(
                {
                    "h3_resolution": args.h3_resolution,
                    "h3_cells": len(grid.cells),
                    "query_bbox_wgs84": [round(x, 4) for x in bbox],
                    "tiles_found": [{"tile_id": t.tile_id, "bbox": list(t.bbox)} for t in tiles],
                },
                indent=2,
            ),
        )
        return 0

    if args.execute:
        terrain_manifest = extract_bengaluru_terrain_features(
            h3_resolution=args.h3_resolution,
            cache_dir=args.cache_dir,
            force=args.force,
        )
        print("=== Terrain Extraction Summary ===")
        print(json.dumps(terrain_manifest, indent=2))
        ml_manifest = build_stage4_terrain_ml_dataset(
            terrain_jsonl=Path(terrain_manifest["terrain_jsonl"]),
            output_dir=args.ml_output_dir,
        )
        print("=== Stage 4 Terrain ML Dataset Built ===")
        print(json.dumps(ml_manifest, indent=2))
        return 0

    if args.build_ml_dataset:
        ml_manifest = build_stage4_terrain_ml_dataset(
            terrain_jsonl=args.cache_dir / f"bengaluru_terrain_r{args.h3_resolution}.jsonl",
            output_dir=args.ml_output_dir,
        )
        print("=== Stage 4 Terrain ML Dataset Built ===")
        print(json.dumps(ml_manifest, indent=2))
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
