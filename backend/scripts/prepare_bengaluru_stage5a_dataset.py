"""CLI to build the separate Stage 5A Parquet dataset (Stage 3 + H3 1-ring context)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

try:
    from app.services.urban_lst_stage5a import (
        DEFAULT_STAGE5A_ML_DIR,
        build_stage5a_dataset,
    )
except ModuleNotFoundError:
    sys.path.append(str(Path(__file__).resolve().parents[1]))
    from app.services.urban_lst_stage5a import (
        DEFAULT_STAGE5A_ML_DIR,
        build_stage5a_dataset,
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build separate Stage 5A dataset with H3 1-ring WorldCover and optical context.",
    )
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_STAGE5A_ML_DIR)
    parser.add_argument(
        "--include-focal",
        action="store_true",
        help="Include focal cell in 1-ring average (default: exclude focal cell).",
    )
    args = parser.parse_args()

    manifest = build_stage5a_dataset(
        output_dir=args.output_dir,
        include_focal=args.include_focal,
    )
    print(json.dumps(manifest, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
