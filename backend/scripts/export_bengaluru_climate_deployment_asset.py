"""Package Bengaluru WorldClim v2.1 CMIP6 2.5m rasters into a compact deployment asset.

Produces a normalized two-table deployment store under:
    backend/data/deployment/bengaluru_climate/
        - bengaluru_worldclim_cmip6_pixels_v1.parquet
        - bengaluru_h3_r8_worldclim_crosswalk.parquet
        - manifest.json

Covers all 4 SSPs (ssp126, ssp245, ssp370, ssp585), 3 GCMs (MPI-ESM1-2-HR,
MIROC6, CNRM-CM6-1), 3 variables (tmax, tmin, prec), 4 projection periods
(2021-2040, 2041-2060, 2061-2080, 2081-2100), and all 12 months.

Supports two source modes:
1. Local raw GeoTIFFs under `backend/data/raw/worldclim/cmip6/2.5m/...`.
2. `--allow-remote-windowed`: for any raster not yet present locally, performs
   a GDAL `/vsicurl/` HTTP range-merged windowed read of only the Bengaluru
   raster strips (~18 rows = ~1.1 MB instead of 255 MB per global file) from
   the official UC Davis WorldClim URL and caches the cropped Bengaluru GeoTIFF
   under `backend/data/cache/worldclim_bengaluru_crops/` for resumability and
   offline validation.

Usage:
    python backend/scripts/export_bengaluru_climate_deployment_asset.py --allow-remote-windowed
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time
from typing import Any
from urllib.request import Request, urlopen

import numpy as np
import pandas as pd
import rasterio
from rasterio.windows import Window, transform as window_transform

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.services.climate_data.climate_raster_service import normalize_worldclim_value
from app.services.climate_data.loaders.worldclim_locator import (
    DEFAULT_WORLDCLIM_ROOT,
    PREFERRED_MODELS,
    SUPPORTED_PERIODS,
    worldclim_filename,
)
from app.services.climate_data.ssp_resolution import SUPPORTED_SSPS
from app.services.urban_grid import get_urban_grid

SCHEMA_VERSION = "bengaluru_worldclim_cmip6_v1"
EXTRACTION_VERSION = "1.1.0"
WORLDCLIM_BASE_URL = "https://geodata.ucdavis.edu/cmip6"
RESOLUTION_KEY = "2.5m"
NATIVE_RESOLUTION_LABEL = "2.5 arc-minutes"
VARIABLES = ("tmax", "tmin", "prec")
MONTHS = tuple(range(1, 13))
PERIOD_LABELS = tuple(period for _, _, period in SUPPORTED_PERIODS)

DEFAULT_OUTPUT_DIR = BACKEND_ROOT / "data" / "deployment" / "bengaluru_climate"
DEFAULT_CROP_CACHE_DIR = BACKEND_ROOT / "data" / "cache" / "worldclim_bengaluru_crops"
PIXELS_FILENAME = "bengaluru_worldclim_cmip6_pixels_v1.parquet"
CROSSWALK_FILENAME = "bengaluru_h3_r8_worldclim_crosswalk.parquet"
MANIFEST_FILENAME = "manifest.json"
USER_AGENT = "FutureCitiesAI-WorldClim-Packager/1.1"


def compute_file_sha256(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def resolve_raw_raster_path(
    *,
    raw_root: Path,
    model: str,
    scenario: str,
    period: str,
    variable: str,
) -> Path:
    filename = worldclim_filename(
        resolution=RESOLUTION_KEY,
        variable=variable,
        model=model,
        scenario=scenario,
        period=period,
    )
    return raw_root / RESOLUTION_KEY / model / scenario / period / filename


def resolve_crop_cache_path(
    *,
    crop_cache_dir: Path,
    model: str,
    scenario: str,
    period: str,
    variable: str,
) -> Path:
    filename = worldclim_filename(
        resolution=RESOLUTION_KEY,
        variable=variable,
        model=model,
        scenario=scenario,
        period=period,
    )
    return crop_cache_dir / RESOLUTION_KEY / model / scenario / period / filename


def official_worldclim_url(
    *,
    model: str,
    scenario: str,
    period: str,
    variable: str,
) -> str:
    filename = worldclim_filename(
        resolution=RESOLUTION_KEY,
        variable=variable,
        model=model,
        scenario=scenario,
        period=period,
    )
    return f"{WORLDCLIM_BASE_URL}/{RESOLUTION_KEY}/{model}/{scenario}/{filename}"


def head_remote_metadata(url: str, timeout: int = 30) -> dict[str, Any]:
    req = Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
    with urlopen(req, timeout=timeout) as resp:
        return {
            "http_status": int(resp.status),
            "content_length": int(resp.headers.get("Content-Length", 0)),
            "etag": resp.headers.get("ETag"),
            "last_modified": resp.headers.get("Last-Modified"),
        }


def _extract_single_raster(
    *,
    model: str,
    scenario: str,
    period: str,
    variable: str,
    raw_path: Path,
    crop_path: Path,
    url: str,
    window: Window,
    ref_height: int,
    ref_width: int,
    ref_transform: Any,
    ref_crs: str,
    pixel_count: int,
    allow_remote_windowed: bool,
    retries: int = 4,
) -> tuple[tuple[str, str, str, str], np.ndarray, dict[str, Any]]:
    local_exists = raw_path.is_file() and raw_path.stat().st_size > 0
    crop_exists = crop_path.is_file() and crop_path.stat().st_size > 0

    if local_exists:
        source_mode = "local_raw_geotiff"
        sha256 = compute_file_sha256(raw_path)
        size_bytes = raw_path.stat().st_size
        with rasterio.open(raw_path) as ds:
            if ds.count != 12:
                raise ValueError(f"Expected 12 monthly bands in {raw_path}, found {ds.count}")
            if (ds.height, ds.width) != (ref_height, ref_width):
                raise ValueError(f"Raster shape mismatch in {raw_path}")
            if ds.transform != ref_transform:
                raise ValueError(f"Raster transform mismatch in {raw_path}")
            masked = ds.read(indexes=list(MONTHS), window=window, masked=True)
            dtype_str = str(ds.dtypes[0])
            nodata_raw = ds.nodata
        extra_meta: dict[str, Any] = {
            "sha256": sha256,
            "size_bytes": size_bytes,
            "source_access_mode": source_mode,
        }
    elif crop_exists:
        source_mode = "cached_bengaluru_crop_geotiff"
        crop_sha = compute_file_sha256(crop_path)
        with rasterio.open(crop_path) as ds:
            masked = ds.read(indexes=list(MONTHS), masked=True)
            dtype_str = str(ds.dtypes[0])
            nodata_raw = ds.nodata
            tags = ds.tags()
        extra_meta = {
            "sha256": crop_sha,
            "sha256_scope": "cropped_bengaluru_geotiff",
            "size_bytes": int(tags.get("SOURCE_CONTENT_LENGTH", crop_path.stat().st_size)),
            "cropped_size_bytes": crop_path.stat().st_size,
            "etag": tags.get("SOURCE_ETAG"),
            "last_modified": tags.get("SOURCE_LAST_MODIFIED"),
            "source_access_mode": source_mode,
        }
    else:
        if not allow_remote_windowed:
            raise FileNotFoundError(
                f"Missing local raster {raw_path} (re-run with --allow-remote-windowed "
                "or download raw GeoTIFFs first)."
            )
        source_mode = "remote_vsicurl_windowed_geotiff"
        last_err: Exception | None = None
        masked = None
        dtype_str = ""
        nodata_raw = None
        remote_head: dict[str, Any] = {}

        for attempt in range(retries + 1):
            try:
                remote_head = head_remote_metadata(url)
                if remote_head.get("http_status") != 200:
                    raise RuntimeError(f"Unexpected HTTP status {remote_head.get('http_status')} for {url}")
                vsicurl_url = f"/vsicurl/{url}"
                with rasterio.Env(
                    GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
                    CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif",
                    GDAL_HTTP_MERGE_CONSECUTIVE_RANGES="YES",
                    GDAL_HTTP_MAX_RETRY="3",
                    GDAL_HTTP_RETRY_DELAY="2",
                    GDAL_HTTP_USERAGENT=USER_AGENT,
                ):
                    with rasterio.open(vsicurl_url) as ds:
                        if ds.count != 12:
                            raise ValueError(f"Expected 12 bands in {url}, found {ds.count}")
                        if (ds.height, ds.width) != (ref_height, ref_width):
                            raise ValueError(f"Remote raster shape mismatch in {url}")
                        if ds.transform != ref_transform:
                            raise ValueError(f"Remote raster transform mismatch in {url}")
                        masked = ds.read(indexes=list(MONTHS), window=window, masked=True)
                        raw_data = ds.read(indexes=list(MONTHS), window=window)
                        dtype_str = str(ds.dtypes[0])
                        nodata_raw = ds.nodata
                        crop_profile = ds.profile.copy()
                # Persist cropped GeoTIFF atomically for resumability & offline validation
                crop_path.parent.mkdir(parents=True, exist_ok=True)
                crop_profile.update(
                    height=int(window.height),
                    width=int(window.width),
                    transform=window_transform(window, ref_transform),
                    compress="lzw",
                    tiled=False,
                )
                tmp_crop = crop_path.with_suffix(".tif.tmp")
                with rasterio.open(tmp_crop, "w", **crop_profile) as dst:
                    dst.write(raw_data)
                    dst.update_tags(
                        SOURCE_URL=url,
                        SOURCE_CONTENT_LENGTH=str(remote_head.get("content_length", 0)),
                        SOURCE_ETAG=str(remote_head.get("etag") or ""),
                        SOURCE_LAST_MODIFIED=str(remote_head.get("last_modified") or ""),
                        GLOBAL_ROW_OFFSET=str(int(window.row_off)),
                        GLOBAL_COL_OFFSET=str(int(window.col_off)),
                    )
                tmp_crop.replace(crop_path)
                break
            except Exception as exc:
                last_err = exc
                if attempt < retries:
                    time.sleep(min(2 ** attempt, 10))
        if masked is None:
            raise RuntimeError(
                f"Failed remote windowed read for {model}/{scenario}/{period}/{variable}: {last_err}"
            ) from last_err

        extra_meta = {
            "sha256": compute_file_sha256(crop_path),
            "sha256_scope": "cropped_bengaluru_geotiff",
            "size_bytes": int(remote_head.get("content_length", 0)),
            "cropped_size_bytes": crop_path.stat().st_size,
            "etag": remote_head.get("etag"),
            "last_modified": remote_head.get("last_modified"),
            "source_access_mode": source_mode,
        }

    out_arr = np.full((12, pixel_count), np.nan, dtype=np.float32)
    for band_idx in range(12):
        band_masked = masked[band_idx].reshape(pixel_count)
        mask = np.ma.getmaskarray(band_masked)
        raw_vals = np.asarray(band_masked.data, dtype=np.float64)
        if nodata_raw is not None and not np.isnan(nodata_raw):
            mask = mask | (raw_vals == float(nodata_raw))
        mask = mask | ~np.isfinite(raw_vals)

        valid_indices = np.flatnonzero(~mask)
        if valid_indices.size > 0:
            normalized_vals = np.array(
                [
                    normalize_worldclim_value(float(raw_vals[idx]), variable)[0]
                    for idx in valid_indices
                ],
                dtype=np.float32,
            )
            out_arr[band_idx, valid_indices] = normalized_vals

    nodata_serialized = (
        None
        if nodata_raw is None
        else ("NaN" if np.isnan(nodata_raw) else float(nodata_raw))
    )
    manifest_entry: dict[str, Any] = {
        "model": model,
        "scenario": scenario,
        "period": period,
        "variable": variable,
        "filename": raw_path.name,
        "official_url": url,
        "dtype": dtype_str,
        "nodata": nodata_serialized,
        **extra_meta,
    }
    return (model, scenario, period, variable), out_arr, manifest_entry


def build_bengaluru_climate_deployment_asset(
    *,
    raw_root: Path = DEFAULT_WORLDCLIM_ROOT,
    crop_cache_dir: Path = DEFAULT_CROP_CACHE_DIR,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    halo_pixels: int = 1,
    h3_resolution: int = 8,
    models: tuple[str, ...] = PREFERRED_MODELS,
    scenarios: tuple[str, ...] = SUPPORTED_SSPS,
    periods: tuple[str, ...] = PERIOD_LABELS,
    variables: tuple[str, ...] = VARIABLES,
    allow_remote_windowed: bool = False,
    workers: int = 4,
) -> dict[str, Any]:
    grid = get_urban_grid("bengaluru", resolution=h3_resolution)
    if not grid.supported or not grid.cells:
        raise RuntimeError("Canonical Bengaluru H3 grid could not be loaded.")

    # Use an existing local raster as the reference grid geometry
    reference_path = None
    for model in models:
        for scenario in scenarios:
            for period in periods:
                for variable in variables:
                    candidate = resolve_raw_raster_path(
                        raw_root=raw_root,
                        model=model,
                        scenario=scenario,
                        period=period,
                        variable=variable,
                    )
                    if candidate.is_file() and candidate.stat().st_size > 0:
                        reference_path = candidate
                        break
                if reference_path:
                    break
            if reference_path:
                break
        if reference_path:
            break

    if reference_path is None:
        raise FileNotFoundError(
            f"At least one local WorldClim reference raster is required under {raw_root}."
        )

    with rasterio.open(reference_path) as ref_ds:
        ref_crs = ref_ds.crs.to_string() if ref_ds.crs else "EPSG:4326"
        ref_transform = ref_ds.transform
        ref_height = int(ref_ds.height)
        ref_width = int(ref_ds.width)
        ref_res = (float(ref_ds.res[0]), float(ref_ds.res[1]))
        ref_tags = dict(ref_ds.tags())

        crosswalk_rows: list[dict[str, Any]] = []
        hit_pixels: set[tuple[int, int]] = set()
        for cell in grid.cells:
            row, col = ref_ds.index(cell.centroid_longitude, cell.centroid_latitude)
            row_i, col_i = int(row), int(col)
            px_lon, px_lat = ref_ds.xy(row_i, col_i, offset="center")
            hit_pixels.add((row_i, col_i))
            crosswalk_rows.append(
                {
                    "h3_cell_id": cell.h3_cell_id,
                    "centroid_latitude": float(cell.centroid_latitude),
                    "centroid_longitude": float(cell.centroid_longitude),
                    "native_row": row_i,
                    "native_col": col_i,
                    "pixel_center_latitude": float(px_lat),
                    "pixel_center_longitude": float(px_lon),
                }
            )

    min_hit_row = min(r for r, _ in hit_pixels)
    max_hit_row = max(r for r, _ in hit_pixels)
    min_hit_col = min(c for _, c in hit_pixels)
    max_hit_col = max(c for _, c in hit_pixels)

    row_start = max(0, min_hit_row - halo_pixels)
    row_end = min(ref_height - 1, max_hit_row + halo_pixels)
    col_start = max(0, min_hit_col - halo_pixels)
    col_end = min(ref_width - 1, max_hit_col + halo_pixels)
    row_count = row_end - row_start + 1
    col_count = col_end - col_start + 1
    window = Window(
        col_off=col_start,
        row_off=row_start,
        width=col_count,
        height=row_count,
    )

    crosswalk_df = pd.DataFrame(crosswalk_rows)
    crosswalk_df["native_row"] = crosswalk_df["native_row"].astype("int32")
    crosswalk_df["native_col"] = crosswalk_df["native_col"].astype("int32")

    native_rows_grid, native_cols_grid = np.meshgrid(
        np.arange(row_start, row_end + 1, dtype=np.int32),
        np.arange(col_start, col_end + 1, dtype=np.int32),
        indexing="ij",
    )
    flat_rows = native_rows_grid.ravel()
    flat_cols = native_cols_grid.ravel()
    pixel_count = int(flat_rows.size)

    jobs: list[dict[str, Any]] = []
    for model in models:
        for scenario in scenarios:
            for period in periods:
                for variable in variables:
                    jobs.append(
                        {
                            "model": model,
                            "scenario": scenario,
                            "period": period,
                            "variable": variable,
                            "raw_path": resolve_raw_raster_path(
                                raw_root=raw_root,
                                model=model,
                                scenario=scenario,
                                period=period,
                                variable=variable,
                            ),
                            "crop_path": resolve_crop_cache_path(
                                crop_cache_dir=crop_cache_dir,
                                model=model,
                                scenario=scenario,
                                period=period,
                                variable=variable,
                            ),
                            "url": official_worldclim_url(
                                model=model,
                                scenario=scenario,
                                period=period,
                                variable=variable,
                            ),
                        }
                    )

    grouped_arrays: dict[tuple[str, str, str], dict[str, np.ndarray]] = {}
    manifest_entries_by_key: dict[tuple[str, str, str, str], dict[str, Any]] = {}

    completed = 0
    total = len(jobs)
    with ThreadPoolExecutor(max_workers=max(1, workers)) as executor:
        futures = [
            executor.submit(
                _extract_single_raster,
                model=job["model"],
                scenario=job["scenario"],
                period=job["period"],
                variable=job["variable"],
                raw_path=job["raw_path"],
                crop_path=job["crop_path"],
                url=job["url"],
                window=window,
                ref_height=ref_height,
                ref_width=ref_width,
                ref_transform=ref_transform,
                ref_crs=ref_crs,
                pixel_count=pixel_count,
                allow_remote_windowed=allow_remote_windowed,
            )
            for job in jobs
        ]
        for fut in as_completed(futures):
            key, arr, entry = fut.result()
            model, scenario, period, variable = key
            grouped_arrays.setdefault((model, scenario, period), {})[variable] = arr
            manifest_entries_by_key[key] = entry
            completed += 1
            if completed % 12 == 0 or completed == total:
                print(
                    f"[{completed}/{total}] extracted {model}/{scenario}/{period}/{variable} "
                    f"({entry['source_access_mode']})",
                    flush=True,
                )

    source_manifest_entries = [
        manifest_entries_by_key[(m, s, p, v)]
        for m in models
        for s in scenarios
        for p in periods
        for v in variables
    ]

    row_frames: list[pd.DataFrame] = []
    for model in models:
        for scenario in scenarios:
            for period in periods:
                var_map = grouped_arrays[(model, scenario, period)]
                for month_idx, month in enumerate(MONTHS):
                    row_frames.append(
                        pd.DataFrame(
                            {
                                "native_row": flat_rows,
                                "native_col": flat_cols,
                                "model": model,
                                "scenario": scenario,
                                "period": period,
                                "month": np.full(pixel_count, month, dtype=np.int8),
                                "tmax_c": var_map["tmax"][month_idx],
                                "tmin_c": var_map["tmin"][month_idx],
                                "prec_mm": var_map["prec"][month_idx],
                            }
                        )
                    )

    pixels_df = pd.concat(row_frames, ignore_index=True)

    output_dir.mkdir(parents=True, exist_ok=True)
    pixels_path = output_dir / PIXELS_FILENAME
    crosswalk_path = output_dir / CROSSWALK_FILENAME
    manifest_path = output_dir / MANIFEST_FILENAME

    pixels_df.to_parquet(pixels_path, index=False, compression="zstd")
    crosswalk_df.to_parquet(crosswalk_path, index=False, compression="zstd")

    pixels_sha = compute_file_sha256(pixels_path)
    crosswalk_sha = compute_file_sha256(crosswalk_path)

    access_mode_counts: dict[str, int] = {}
    for entry in source_manifest_entries:
        mode = str(entry["source_access_mode"])
        access_mode_counts[mode] = access_mode_counts.get(mode, 0) + 1

    manifest: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "extraction_script": "backend/scripts/export_bengaluru_climate_deployment_asset.py",
        "extraction_version": EXTRACTION_VERSION,
        "packaged_at_utc": datetime.now(timezone.utc).isoformat(),
        "dataset": {
            "provider": "worldclim",
            "name": "WorldClim v2.1 CMIP6 future climate",
            "official_base_url": f"{WORLDCLIM_BASE_URL}/{RESOLUTION_KEY}",
            "resolution_key": RESOLUTION_KEY,
            "native_spatial_resolution": NATIVE_RESOLUTION_LABEL,
            "native_resolution_deg": list(ref_res),
            "crs": ref_crs,
            "global_shape": [ref_height, ref_width],
            "global_transform": [
                float(ref_transform.a),
                float(ref_transform.b),
                float(ref_transform.c),
                float(ref_transform.d),
                float(ref_transform.e),
                float(ref_transform.f),
            ],
            "raster_tags": ref_tags,
        },
        "coverage": {
            "models": list(models),
            "scenarios": list(scenarios),
            "periods": list(periods),
            "variables": list(variables),
            "months": list(MONTHS),
            "expected_source_raster_count": len(source_manifest_entries),
            "source_access_mode_counts": access_mode_counts,
            "ensemble_note": (
                "Three-GCM WorldClim CMIP6 subset ensemble (MPI-ESM1-2-HR, MIROC6, "
                "CNRM-CM6-1), not the complete CMIP6 multi-model ensemble."
            ),
        },
        "crop_window": {
            "halo_pixels": halo_pixels,
            "row_start": row_start,
            "row_end": row_end,
            "col_start": col_start,
            "col_end": col_end,
            "row_count": row_count,
            "col_count": col_count,
            "cropped_pixel_count": pixel_count,
            "h3_bbox_row_range": [min_hit_row, max_hit_row],
            "h3_bbox_col_range": [min_hit_col, max_hit_col],
            "h3_bbox_pixel_count": (max_hit_row - min_hit_row + 1) * (max_hit_col - min_hit_col + 1),
            "h3_hit_pixel_count": len(hit_pixels),
        },
        "h3_grid": {
            "city": "bengaluru",
            "h3_resolution": h3_resolution,
            "cell_count": len(crosswalk_df),
            "sampling_method": "h3_centroid_nearest_native_pixel",
            "spatial_honesty_note": (
                "WorldClim 2.5 arc-minutes (~4.5 km at Bengaluru's latitude) is coarser "
                "than H3 r8 (~0.74 km²). Mapping native pixels onto H3 r8 cells provides "
                "an analytical join grid and does not create independent 800 m climate information."
            ),
        },
        "nodata_and_normalization": {
            "tmax_c": {
                "source_variable": "tmax",
                "unit": "degC",
                "source_dtype": "float32",
                "source_nodata": "NaN",
                "normalization": "normalize_worldclim_value (value / 10 if |value| > 100 else value)",
            },
            "tmin_c": {
                "source_variable": "tmin",
                "unit": "degC",
                "source_dtype": "float32",
                "source_nodata": "NaN",
                "normalization": "normalize_worldclim_value (value / 10 if |value| > 100 else value)",
            },
            "prec_mm": {
                "source_variable": "prec",
                "unit": "mm_per_month",
                "source_dtype": "int16",
                "source_nodata": -32768,
                "normalization": "raw monthly total in mm; nodata preserved as NaN (never 0.0)",
            },
        },
        "assets": {
            "pixels": {
                "filename": PIXELS_FILENAME,
                "size_bytes": pixels_path.stat().st_size,
                "sha256": pixels_sha,
                "row_count": len(pixels_df),
                "columns": list(pixels_df.columns),
            },
            "crosswalk": {
                "filename": CROSSWALK_FILENAME,
                "size_bytes": crosswalk_path.stat().st_size,
                "sha256": crosswalk_sha,
                "row_count": len(crosswalk_df),
                "columns": list(crosswalk_df.columns),
            },
        },
        "source_rasters": source_manifest_entries,
    }

    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Export Bengaluru WorldClim CMIP6 deployment Parquet assets and manifest.",
    )
    parser.add_argument("--raw-root", type=Path, default=DEFAULT_WORLDCLIM_ROOT)
    parser.add_argument("--crop-cache-dir", type=Path, default=DEFAULT_CROP_CACHE_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--halo-pixels", type=int, default=1)
    parser.add_argument("--h3-resolution", type=int, default=8)
    parser.add_argument(
        "--allow-remote-windowed",
        action="store_true",
        help="Read Bengaluru raster windows via GDAL /vsicurl/ for rasters not present locally.",
    )
    parser.add_argument("--workers", type=int, default=4)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    manifest = build_bengaluru_climate_deployment_asset(
        raw_root=args.raw_root,
        crop_cache_dir=args.crop_cache_dir,
        output_dir=args.output_dir,
        halo_pixels=args.halo_pixels,
        h3_resolution=args.h3_resolution,
        allow_remote_windowed=args.allow_remote_windowed,
        workers=args.workers,
    )
    print(f"Packaged Bengaluru climate deployment asset -> {args.output_dir}")
    print(
        f"  pixels: {manifest['assets']['pixels']['row_count']} rows, "
        f"{manifest['assets']['pixels']['size_bytes']:,} bytes"
    )
    print(
        f"  crosswalk: {manifest['assets']['crosswalk']['row_count']} rows, "
        f"{manifest['assets']['crosswalk']['size_bytes']:,} bytes"
    )
    print(f"  source rasters verified: {len(manifest['source_rasters'])}")
    print(f"  access modes: {manifest['coverage']['source_access_mode_counts']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
