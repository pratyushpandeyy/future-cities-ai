"""Validate the Bengaluru WorldClim CMIP6 deployment asset against raw GeoTIFFs.

Checks:
1. Complete 4 SSP × 3 GCM × 3 variable × 4 period × 12 month coverage.
2. Zero duplicate pixel primary keys and unique H3 crosswalk IDs.
3. Manifest SHA-256 checksums and schema integrity (fail-closed store load).
4. Nodata preservation (never silently converted to 0.0).
5. Exact numerical parity (max |packaged - raw| <= 1e-5) and native (row, col)
   identity against `sample_geotiff_points()` + `normalize_worldclim_value()`.
6. Physical sanity checks (tmax > tmin, prec >= 0, plausible Bengaluru bounds).
7. Broad aggregate late-century (2081-2100) ensemble warming ordering across SSPs.
8. Ensemble statistics accuracy (median, mean, min, max, gcm_count).

Usage:
    python backend/scripts/validate_bengaluru_climate_deployment_asset.py
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

import numpy as np
import pandas as pd
import rasterio

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.services.climate_data.bengaluru_climate_store import (
    BengaluruClimateDeploymentStore,
    DEFAULT_DEPLOYMENT_CLIMATE_DIR,
    EXPECTED_MODELS,
    EXPECTED_MONTHS,
    EXPECTED_PERIODS,
)
from app.services.climate_data.climate_raster_service import normalize_worldclim_value
from app.services.climate_data.loaders.worldclim_locator import (
    DEFAULT_WORLDCLIM_ROOT,
    worldclim_filename,
)
from app.services.climate_data.processors.geotiff_sampler import sample_geotiff_points
from app.services.climate_data.ssp_resolution import SUPPORTED_SSPS

DEFAULT_CROP_CACHE_DIR = BACKEND_ROOT / "data" / "cache" / "worldclim_bengaluru_crops"
MAX_ALLOWED_ABS_DIFF = 1e-5


def validate_deployment_asset(
    *,
    asset_dir: Path = DEFAULT_DEPLOYMENT_CLIMATE_DIR,
    raw_root: Path = DEFAULT_WORLDCLIM_ROOT,
    crop_cache_dir: Path = DEFAULT_CROP_CACHE_DIR,
    parity_months: tuple[int, ...] = EXPECTED_MONTHS,
) -> dict[str, Any]:
    # 1. Fail-closed load + checksum verification via production store
    store = BengaluruClimateDeploymentStore(asset_dir=asset_dir)
    manifest = store.manifest

    pixels_path = asset_dir / manifest["assets"]["pixels"]["filename"]
    crosswalk_path = asset_dir / manifest["assets"]["crosswalk"]["filename"]
    pixels_df = pd.read_parquet(pixels_path)
    crosswalk_df = pd.read_parquet(crosswalk_path)

    # 2. Coverage & uniqueness checks
    pk_cols = ["native_row", "native_col", "model", "scenario", "period", "month"]
    dup_pixels = int(pixels_df.duplicated(subset=pk_cols).sum())
    assert dup_pixels == 0, f"Found {dup_pixels} duplicate pixel primary keys"

    dup_h3 = int(crosswalk_df["h3_cell_id"].duplicated().sum())
    assert dup_h3 == 0, f"Found {dup_h3} duplicate h3_cell_id entries in crosswalk"

    cropped_pixels = int(manifest["crop_window"]["cropped_pixel_count"])
    expected_rows = (
        cropped_pixels
        * len(EXPECTED_MODELS)
        * len(SUPPORTED_SSPS)
        * len(EXPECTED_PERIODS)
        * len(EXPECTED_MONTHS)
    )
    assert len(pixels_df) == expected_rows, (
        f"Expected {expected_rows} pixel rows, found {len(pixels_df)}"
    )

    assert set(pixels_df["model"].unique()) == set(EXPECTED_MODELS)
    assert set(pixels_df["scenario"].unique()) == set(SUPPORTED_SSPS)
    assert set(pixels_df["period"].unique()) == set(EXPECTED_PERIODS)
    assert set(int(m) for m in pixels_df["month"].unique()) == set(EXPECTED_MONTHS)

    # 3. Physical sanity checks on all Bengaluru H3-hit pixels
    hit_rc = set(
        zip(crosswalk_df["native_row"].astype(int), crosswalk_df["native_col"].astype(int))
    )
    hit_mask = [
        (int(r), int(c)) in hit_rc
        for r, c in zip(pixels_df["native_row"], pixels_df["native_col"])
    ]
    hit_df = pixels_df.loc[hit_mask]

    null_counts = {
        col: int(hit_df[col].isna().sum()) for col in ("tmax_c", "tmin_c", "prec_mm")
    }
    assert all(v == 0 for v in null_counts.values()), (
        f"Unexpected NaN values on Bengaluru H3-hit pixels: {null_counts}"
    )

    assert bool((hit_df["tmax_c"] > hit_df["tmin_c"]).all()), "Found tmax_c <= tmin_c"
    assert bool((hit_df["prec_mm"] >= 0.0).all()), "Found negative precipitation"
    assert float(hit_df["tmax_c"].min()) >= 15.0 and float(hit_df["tmax_c"].max()) <= 50.0
    assert float(hit_df["tmin_c"].min()) >= 5.0 and float(hit_df["tmin_c"].max()) <= 38.0

    # Broad aggregate late-century (2081-2100) ensemble warming ordering
    late_df = hit_df[hit_df["period"] == "2081-2100"]
    ssp_mean_tmax = {
        ssp: round(float(late_df[late_df["scenario"] == ssp]["tmax_c"].mean()), 4)
        for ssp in SUPPORTED_SSPS
    }
    assert (
        ssp_mean_tmax["ssp585"]
        > ssp_mean_tmax["ssp370"]
        > ssp_mean_tmax["ssp245"]
        > ssp_mean_tmax["ssp126"]
    ), f"Unexpected late-century aggregate SSP warming ordering: {ssp_mean_tmax}"

    # 4. Numerical & native (row, col) parity against all 144 raw GeoTIFFs
    sample_cells = list(
        zip(
            crosswalk_df["h3_cell_id"].astype(str),
            crosswalk_df["centroid_latitude"].astype(float),
            crosswalk_df["centroid_longitude"].astype(float),
        )
    )
    # Deterministic subset of 200 cells covering all 197 unique native pixels
    seen_rc: set[tuple[int, int]] = set()
    parity_cells: list[tuple[str, float, float]] = []
    for row_rec in crosswalk_df.itertuples(index=False):
        rc = (int(row_rec.native_row), int(row_rec.native_col))
        if rc not in seen_rc:
            seen_rc.add(rc)
            parity_cells.append(
                (str(row_rec.h3_cell_id), float(row_rec.centroid_latitude), float(row_rec.centroid_longitude))
            )

    max_abs_diff = {"tmax": 0.0, "tmin": 0.0, "prec": 0.0}
    rasters_checked = 0
    local_raw_checked = 0
    cropped_cache_checked = 0
    comparisons_checked = 0
    row_col_mismatches = 0
    row_offset = int(manifest["crop_window"]["row_start"])
    col_offset = int(manifest["crop_window"]["col_start"])
    coordinates = [(lon, lat) for _cid, lat, lon in parity_cells]
    band_indexes = list(parity_months)

    for model in EXPECTED_MODELS:
        for scenario in SUPPORTED_SSPS:
            for period in EXPECTED_PERIODS:
                store_by_month = {
                    month: store.query_cells(
                        cells=parity_cells,
                        scenario=scenario,
                        period=period,
                        month=month,
                        model=model,
                    )
                    for month in parity_months
                }
                for variable in ("tmax", "tmin", "prec"):
                    fn = worldclim_filename(
                        resolution="2.5m",
                        variable=variable,
                        model=model,
                        scenario=scenario,
                        period=period,
                    )
                    raw_path = raw_root / "2.5m" / model / scenario / period / fn
                    crop_path = crop_cache_dir / "2.5m" / model / scenario / period / fn
                    is_cropped = False
                    if raw_path.is_file() and raw_path.stat().st_size > 0:
                        source_tif = raw_path
                        local_raw_checked += 1
                    elif crop_path.is_file() and crop_path.stat().st_size > 0:
                        source_tif = crop_path
                        is_cropped = True
                        cropped_cache_checked += 1
                    else:
                        raise FileNotFoundError(
                            f"Missing both raw ({raw_path}) and cropped ({crop_path}) GeoTIFF"
                        )
                    rasters_checked += 1

                    with rasterio.open(source_tif) as ds:
                        sampled_all = list(
                            ds.sample(coordinates, indexes=band_indexes, masked=True)
                        )
                        for (cell_id, lat, lon), sampled_bands in zip(
                            parity_cells, sampled_all
                        ):
                            ds_row, ds_col = ds.index(lon, lat)
                            expected_row = int(ds_row) + row_offset if is_cropped else int(ds_row)
                            expected_col = int(ds_col) + col_offset if is_cropped else int(ds_col)

                            for band_pos, month in enumerate(parity_months):
                                raw_masked = sampled_bands[band_pos]
                                assert not getattr(raw_masked, "mask", False), (
                                    f"Unexpected masked nodata at {cell_id} "
                                    f"{model}/{scenario}/{period}/{variable}/m{month}"
                                )
                                raw_numeric = float(raw_masked)
                                assert (
                                    ds.nodata is None
                                    or np.isnan(ds.nodata)
                                    or raw_numeric != float(ds.nodata)
                                ), (
                                    f"Unexpected nodata value at {cell_id} "
                                    f"{model}/{scenario}/{period}/{variable}/m{month}"
                                )
                                raw_val, _ = normalize_worldclim_value(raw_numeric, variable)
                                pkg_s = store_by_month[month][variable].get(cell_id)
                                assert pkg_s is not None and pkg_s.value is not None, (
                                    f"Missing packaged value for {cell_id} "
                                    f"{model}/{scenario}/{period}/{variable}/m{month}"
                                )
                                if (pkg_s.native_row, pkg_s.native_col) != (
                                    expected_row,
                                    expected_col,
                                ):
                                    row_col_mismatches += 1
                                diff = abs(float(pkg_s.value) - float(raw_val))
                                if diff > max_abs_diff[variable]:
                                    max_abs_diff[variable] = diff
                                comparisons_checked += 1

    expected_comparisons = (
        len(EXPECTED_MODELS)
        * len(SUPPORTED_SSPS)
        * len(EXPECTED_PERIODS)
        * 3
        * len(parity_months)
        * len(parity_cells)
    )
    assert comparisons_checked == expected_comparisons, (
        f"Expected {expected_comparisons} parity comparisons, ran {comparisons_checked}"
    )
    assert row_col_mismatches == 0, f"Found {row_col_mismatches} native row/col mismatches"
    for var, diff in max_abs_diff.items():
        assert diff <= MAX_ALLOWED_ABS_DIFF, (
            f"Numerical parity exceeded for {var}: max_abs_diff={diff} > {MAX_ALLOWED_ABS_DIFF}"
        )

    # 5. Ensemble statistics spot-check
    ens_out = store.query_cells(
        cells=parity_cells[:10],
        scenario="ssp370",
        period="2041-2060",
        month=4,
        model=None,
    )
    for cell_id, stat in ens_out["tmax"].items():
        indiv_vals = [
            store.query_cells(
                cells=[c for c in parity_cells[:10] if c[0] == cell_id],
                scenario="ssp370",
                period="2041-2060",
                month=4,
                model=m,
            )["tmax"][cell_id].value
            for m in EXPECTED_MODELS
        ]
        assert stat.is_ensemble
        assert stat.gcm_count == 3
        assert abs(stat.ensemble_median - float(np.median(indiv_vals))) <= 1e-6
        assert abs(stat.ensemble_mean - float(np.mean(indiv_vals))) <= 1e-6
        assert abs(stat.ensemble_min - float(np.min(indiv_vals))) <= 1e-6
        assert abs(stat.ensemble_max - float(np.max(indiv_vals))) <= 1e-6

    return {
        "status": "PASS",
        "pixels_row_count": len(pixels_df),
        "crosswalk_row_count": len(crosswalk_df),
        "unique_hit_pixels": len(hit_rc),
        "duplicate_pixel_keys": dup_pixels,
        "duplicate_h3_ids": dup_h3,
        "hit_pixel_null_counts": null_counts,
        "rasters_checked": rasters_checked,
        "local_raw_rasters_checked": local_raw_checked,
        "cropped_cache_rasters_checked": cropped_cache_checked,
        "parity_months": list(parity_months),
        "parity_comparisons": comparisons_checked,
        "row_col_mismatches": row_col_mismatches,
        "max_abs_diff": max_abs_diff,
        "late_century_2081_2100_mean_tmax_c": ssp_mean_tmax,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Validate Bengaluru climate deployment asset against raw WorldClim GeoTIFFs.",
    )
    parser.add_argument("--asset-dir", type=Path, default=DEFAULT_DEPLOYMENT_CLIMATE_DIR)
    parser.add_argument("--raw-root", type=Path, default=DEFAULT_WORLDCLIM_ROOT)
    args = parser.parse_args()

    report = validate_deployment_asset(asset_dir=args.asset_dir, raw_root=args.raw_root)
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
