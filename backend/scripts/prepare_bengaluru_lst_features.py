"""CLI to build and cache the deterministic Bengaluru Landsat LST ML feature dataset."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

try:
    from app.services.urban_lst import DEFAULT_LST_CACHE_DIR, combined_dataset_path
    from app.services.urban_lst_features import (
        DEFAULT_ML_CACHE_DIR,
        build_bengaluru_lst_feature_dataset,
    )
except ModuleNotFoundError:
    sys.path.append(str(Path(__file__).resolve().parents[1]))
    from app.services.urban_lst import DEFAULT_LST_CACHE_DIR, combined_dataset_path
    from app.services.urban_lst_features import (
        DEFAULT_ML_CACHE_DIR,
        build_bengaluru_lst_feature_dataset,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Join Bengaluru Landsat LST observations with Stage 1A ESA WorldCover 2021 "
            "and WorldPop 2020 features by exact h3_cell_id."
        ),
    )
    parser.add_argument(
        "--lst-jsonl",
        type=Path,
        default=None,
        help="Path to consolidated Landsat JSONL (default: backend/data/cache/lst/bengaluru/...).",
    )
    parser.add_argument(
        "--ml-cache-dir",
        type=Path,
        default=DEFAULT_ML_CACHE_DIR,
        help=f"Output ML cache directory. Default: {DEFAULT_ML_CACHE_DIR}",
    )
    parser.add_argument(
        "--h3-resolution",
        type=int,
        default=8,
        help="Canonical Bengaluru H3 resolution. Default: 8.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="output_json",
        help="Print full JSON manifest.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    source_jsonl = args.lst_jsonl or combined_dataset_path(
        DEFAULT_LST_CACHE_DIR,
        args.h3_resolution,
    )
    _df, manifest = build_bengaluru_lst_feature_dataset(
        lst_jsonl_path=source_jsonl,
        ml_cache_dir=args.ml_cache_dir,
        h3_resolution=args.h3_resolution,
        write_cache=True,
    )
    if args.output_json:
        print(json.dumps(manifest, indent=2))
    else:
        print("=== Bengaluru LST ML Feature Dataset Built ===")
        print(f"Parquet: {manifest['dataset_parquet']}")
        print(json.dumps(manifest["row_counts"], indent=2))
        print("Missing values by feature:", json.dumps(manifest["missing_values_by_feature"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
