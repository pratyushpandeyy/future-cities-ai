"""Offline CLI to harvest Bengaluru pedestrian network + curated destinations
and build the versioned H3 r8 accessibility Parquet deployment asset.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

try:
    from app.services.urban_accessibility_builder import (
        DEFAULT_ACCESSIBILITY_CACHE_DIR,
        DEFAULT_DEPLOYMENT_DIR,
        DEFAULT_SNAP_THRESHOLD_M,
        DEFAULT_STAGE5B_ROADS_DIR,
        build_and_package_bengaluru_accessibility,
    )
except ModuleNotFoundError:
    sys.path.append(str(Path(__file__).resolve().parents[1]))
    from app.services.urban_accessibility_builder import (
        DEFAULT_ACCESSIBILITY_CACHE_DIR,
        DEFAULT_DEPLOYMENT_DIR,
        DEFAULT_SNAP_THRESHOLD_M,
        DEFAULT_STAGE5B_ROADS_DIR,
        build_and_package_bengaluru_accessibility,
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build Bengaluru offline H3 r8 walking-network accessibility deployment asset.",
    )
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_ACCESSIBILITY_CACHE_DIR)
    parser.add_argument("--roads-dir", type=Path, default=DEFAULT_STAGE5B_ROADS_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_DEPLOYMENT_DIR)
    parser.add_argument("--snap-threshold-m", type=float, default=DEFAULT_SNAP_THRESHOLD_M)
    parser.add_argument("--force", action="store_true", help="Force re-download from Overpass.")
    parser.add_argument("--execute", action="store_true", help="Execute offline harvest and packaging.")
    args = parser.parse_args()

    if not args.execute:
        parser.print_help()
        return 0

    manifest = build_and_package_bengaluru_accessibility(
        cache_dir=args.cache_dir,
        stage5b_roads_dir=args.roads_dir,
        output_dir=args.output_dir,
        snap_threshold_m=args.snap_threshold_m,
        force_harvest=args.force,
    )
    print(json.dumps(manifest, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
