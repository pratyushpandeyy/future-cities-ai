"""Offline unit tests for Stage 4 Copernicus GLO-30 DEM terrain pipeline."""

from __future__ import annotations

import json
import math
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd
import rasterio
from rasterio.crs import CRS
from rasterio.transform import from_origin
from rasterio.warp import transform_geom

from app.models.schemas import UrbanGridCell
from app.services.urban_lst_terrain import (
    TERRAIN_ML_FEATURES,
    aggregate_terrain_to_h3_cells,
    build_stage4_terrain_ml_dataset,
    clean_elevation_array,
    compute_horn_slope_and_aspect,
    compute_tpi,
    mosaic_and_reproject_dem_to_metric,
)


def _write_geotiff(
    path: Path,
    arr: np.ndarray,
    *,
    transform,
    crs: str,
    nodata: float | None = None,
) -> None:
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=arr.shape[0],
        width=arr.shape[1],
        count=1,
        dtype="float32",
        crs=crs,
        transform=transform,
        nodata=nodata,
    ) as dst:
        dst.write(arr.astype(np.float32), 1)


class UrbanLstTerrainTests(unittest.TestCase):
    def test_elevation_cleaning_and_nodata_voids(self) -> None:
        raw = np.array([[900.0, -32768.0, np.nan], [850.5, -9999.0, 9500.0]], dtype=np.float32)
        cleaned = clean_elevation_array(raw, nodata=-32768.0)
        self.assertAlmostEqual(float(cleaned[0, 0]), 900.0, places=5)
        self.assertAlmostEqual(float(cleaned[1, 0]), 850.5, places=5)
        self.assertTrue(np.isnan(cleaned[0, 1]))
        self.assertTrue(np.isnan(cleaned[0, 2]))
        self.assertTrue(np.isnan(cleaned[1, 1]))
        self.assertTrue(np.isnan(cleaned[1, 2]))

    def test_horn_slope_and_continuous_aspect_exact_ramps(self) -> None:
        px = 30.0
        rows, cols = np.mgrid[0:7, 0:7]
        # 1. Flat surface: slope = 0, northness = 0, eastness = 0
        flat = np.full((7, 7), 900.0, dtype=np.float64)
        sl, no, ea = compute_horn_slope_and_aspect(flat, pixel_size_m=px)
        self.assertTrue(np.isnan(sl[0, 0]))  # border must be NaN
        self.assertAlmostEqual(float(sl[3, 3]), 0.0, places=6)
        self.assertAlmostEqual(float(no[3, 3]), 0.0, places=6)
        self.assertAlmostEqual(float(ea[3, 3]), 0.0, places=6)

        # 2. East-facing ramp: elevation decreases eastward (dz/dx = -0.1)
        east_ramp = 900.0 - 0.1 * (cols * px)
        sl_e, no_e, ea_e = compute_horn_slope_and_aspect(east_ramp, pixel_size_m=px)
        expected_slope = math.degrees(math.atan(0.1))
        expected_sin_slope = math.sin(math.atan(0.1))
        self.assertAlmostEqual(float(sl_e[3, 3]), expected_slope, places=5)
        self.assertAlmostEqual(float(ea_e[3, 3]), expected_sin_slope, places=5)
        self.assertAlmostEqual(float(no_e[3, 3]), 0.0, places=6)

        # 3. North-facing ramp: elevation decreases northward (higher row = south = higher elev)
        north_ramp = 900.0 + 0.1 * (rows * px)
        sl_n, no_n, ea_n = compute_horn_slope_and_aspect(north_ramp, pixel_size_m=px)
        self.assertAlmostEqual(float(sl_n[3, 3]), expected_slope, places=5)
        self.assertAlmostEqual(float(no_n[3, 3]), expected_sin_slope, places=5)
        self.assertAlmostEqual(float(ea_n[3, 3]), 0.0, places=6)

        # 4. Single NaN in 3x3 neighborhood invalidates center pixel (no zero-fill)
        east_ramp_nan = east_ramp.copy()
        east_ramp_nan[2, 2] = np.nan
        sl_nan, _, _ = compute_horn_slope_and_aspect(east_ramp_nan, pixel_size_m=px)
        self.assertTrue(np.isnan(sl_nan[3, 3]))

    def test_tpi_peak_valley_flat_and_edge_nan_handling(self) -> None:
        # Flat plane -> TPI == 0 in interior, NaN on border of width r
        r = 2
        grid = np.full((11, 11), 900.0, dtype=np.float64)
        tpi_flat = compute_tpi(grid, radius_pixels=r)
        self.assertTrue(np.isnan(tpi_flat[0, 5]))
        self.assertTrue(np.isnan(tpi_flat[1, 5]))
        self.assertAlmostEqual(float(tpi_flat[5, 5]), 0.0, places=6)

        # Peak (+25 m at center) -> TPI = 25 - (25 / 25) = +24.0
        peak = grid.copy()
        peak[5, 5] = 925.0
        tpi_peak = compute_tpi(peak, radius_pixels=r)
        self.assertAlmostEqual(float(tpi_peak[5, 5]), 24.0, places=6)

        # Valley (-25 m at center) -> TPI = -24.0
        valley = grid.copy()
        valley[5, 5] = 875.0
        tpi_valley = compute_tpi(valley, radius_pixels=r)
        self.assertAlmostEqual(float(tpi_valley[5, 5]), -24.0, places=6)

        # Heavy NaN neighborhood (< 70% valid) -> NaN
        sparse = grid.copy()
        sparse[3:6, 3:6] = np.nan  # 9 NaNs out of 25 pixels -> 64% valid < 70%
        sparse[5, 5] = 900.0  # 8 NaNs out of 25 -> 68% valid < 70%
        tpi_sparse = compute_tpi(sparse, radius_pixels=r, min_valid_fraction=0.70)
        self.assertTrue(np.isnan(tpi_sparse[5, 5]))

    def test_mosaic_reproject_h3_aggregation_and_stage4_ml_join(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            # Create two abutting synthetic EPSG:4326 tiles split at lat 13.0000
            res = 0.0003  # ~33m
            h, w = 80, 80
            # North tile: lat 13.0000 to 13.0240, lon 77.5000 to 77.5240
            north_arr = np.full((h, w), 920.0, dtype=np.float32)
            north_path = tmp_dir / "tile_north.tif"
            _write_geotiff(
                north_path,
                north_arr,
                transform=from_origin(77.5000, 13.0240, res, res),
                crs="EPSG:4326",
            )
            # South tile: lat 12.9760 to 13.0000, lon 77.5000 to 77.5240
            south_arr = np.full((h, w), 920.0, dtype=np.float32)
            south_path = tmp_dir / "tile_south.tif"
            _write_geotiff(
                south_path,
                south_arr,
                transform=from_origin(77.5000, 13.0000, res, res),
                crs="EPSG:4326",
            )

            # Cell straddling the 13.0000 seam (must have zero seam artefact!)
            seam_poly = [
                [77.508, 12.997],
                [77.516, 12.997],
                [77.516, 13.003],
                [77.508, 13.003],
                [77.508, 12.997],
            ]
            cell = UrbanGridCell(
                h3_cell_id="88618925a1fffff",
                parent_city="bengaluru",
                resolution=8,
                centroid_latitude=13.0,
                centroid_longitude=77.512,
                polygon=seam_poly,
            )

            dst_crs = CRS.from_string("EPSG:32643")
            utm_geom = transform_geom("EPSG:4326", dst_crs, {"type": "Polygon", "coordinates": [seam_poly]})
            xs = [p[0] for p in utm_geom["coordinates"][0]]
            ys = [p[1] for p in utm_geom["coordinates"][0]]
            bounds_m = (min(xs) - 300.0, min(ys) - 300.0, max(xs) + 300.0, max(ys) + 300.0)

            elev, tfm, crs, _ = mosaic_and_reproject_dem_to_metric(
                [str(north_path), str(south_path)],
                target_bounds_metric=bounds_m,
                target_crs="EPSG:32643",
                pixel_size_m=30.0,
                token_manager=None,
            )
            slope, north, east = compute_horn_slope_and_aspect(elev, pixel_size_m=30.0)
            tpi = compute_tpi(elev, radius_pixels=3)

            rows = aggregate_terrain_to_h3_cells(
                [cell],
                elevation_m=elev,
                slope_deg=slope,
                aspect_northness=north,
                aspect_eastness=east,
                tpi_500m_m=tpi,
                transform=tfm,
                crs=crs,
            )
            self.assertEqual(len(rows), 1)
            r0 = rows[0]
            self.assertAlmostEqual(r0["elevation_median_m"], 920.0, places=2)
            self.assertAlmostEqual(r0["slope_deg_median"], 0.0, places=3)
            self.assertAlmostEqual(r0["tpi_500m_median_m"], 0.0, places=3)
            self.assertGreaterEqual(r0["terrain_valid_pixel_fraction"], 0.99)

            # Verify Stage 4 ML join preserves exact row count & (scene_id, h3_cell_id) uniqueness
            s3_parquet = tmp_dir / "stage3.parquet"
            pd.DataFrame(
                [
                    {"scene_id": "S1", "h3_cell_id": "88618925a1fffff", "delta_lst_median_c": 1.2},
                    {"scene_id": "S2", "h3_cell_id": "88618925a1fffff", "delta_lst_median_c": -0.4},
                ],
            ).to_parquet(s3_parquet, index=False)

            terrain_jsonl = tmp_dir / "terrain.jsonl"
            terrain_jsonl.write_text(json.dumps(r0) + "\n", encoding="utf-8")

            manifest = build_stage4_terrain_ml_dataset(
                stage3_parquet=s3_parquet,
                terrain_jsonl=terrain_jsonl,
                output_dir=tmp_dir / "stage4_out",
            )
            self.assertEqual(manifest["total_rows"], 2)
            for col in TERRAIN_ML_FEATURES:
                self.assertEqual(manifest["missing_values_by_terrain_feature"][col], 0)
            out_df = pd.read_parquet(manifest["dataset_parquet"])
            self.assertEqual(len(out_df), 2)
            self.assertAlmostEqual(float(out_df["elevation_median_m"].iloc[0]), 920.0, places=2)


if __name__ == "__main__":
    unittest.main()
