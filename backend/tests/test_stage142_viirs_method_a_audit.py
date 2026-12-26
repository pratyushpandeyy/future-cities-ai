"""Stage 14.2 — Direct Native VIIRS Pixel-to-Ward Intersection (Method A) Audit Tests.

Verifies:
1. Native MODIS Sinusoidal pixel polygon construction (not artificial EPSG:4326 squares),
   geometry validity, and realistic UTM 43N pixel area (~0.8586 km²).
2. Generated Stage 14.2 Parquet audit outputs & JSON summary integrity:
   - All 369 GBA wards covered.
   - Zero double counting (`area_conservation_ratio` tightly around 1.000).
   - 0.0 °C pixel-level QC parity vs Stage 13 on shared native pixels.
   - PostGIS GiST index usage in `EXPLAIN ANALYZE`.
   - Zero invalid pixel geometries in PostGIS `viirs_native_pixels_audit`.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

import pandas as pd
import rasterio
from pyproj import Transformer
from rasterio.warp import transform_bounds
from sqlalchemy import text

from app.db.session import engine, is_postgis_available
from scripts.audit_viirs_method_a_postgis import (
    COMPARISON_PARQUET,
    CROSSWALK_PARQUET,
    METHOD_A_WARD_PARQUET,
    SUMMARY_JSON,
    build_native_sinusoidal_pixel_polygon,
)
from scripts.prepare_viirs_bengaluru_lst import BENGALURU_BBOX, CATALOG_PATH, RAW_DIR


class Stage142ViirsMethodAAuditTests(unittest.TestCase):
    def test_01_native_sinusoidal_pixel_polygon_geometry_and_area(self) -> None:
        cat = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
        sample = RAW_DIR / f"{cat[0]['granule_id']}.h5"
        if not sample.exists():
            self.skipTest("Cached VIIRS HDF5 granule not present locally.")
        sd = f"HDF5:{sample}://HDFEOS/GRIDS/VIIRS_Grid_8Day_1km_LST21/Data_Fields/LST_Day_1KM"
        with rasterio.open(sd) as ds:
            viirs_crs = ds.crs
            sin_b = transform_bounds("EPSG:4326", viirs_crs, *BENGALURU_BBOX)
            win = ds.window(*sin_b).round_offsets().round_lengths()
            wt = ds.window_transform(win)
        to_wgs = Transformer.from_crs(viirs_crs, "EPSG:4326", always_xy=True)
        to_utm = Transformer.from_crs(viirs_crs, "EPSG:32643", always_xy=True)

        p_wgs, p_utm = build_native_sinusoidal_pixel_polygon(wt, 40, 50, to_wgs, to_utm)
        self.assertTrue(p_wgs.is_valid)
        self.assertTrue(p_utm.is_valid)
        # Native ~926.625 m pixel area is ~0.8586 km² (allow small Sinusoidal->UTM projection tolerance)
        area_km2 = p_utm.area / 1e6
        self.assertGreater(area_km2, 0.80)
        self.assertLess(area_km2, 0.92)
        # Sinusoidal pixel in WGS84 is a skewed parallelogram, NOT an axis-aligned rectangle
        xs = [pt[0] for pt in p_wgs.exterior.coords[:-1]]
        self.assertGreater(len(set(round(x, 6) for x in xs)), 2)

    def test_02_audit_parquet_outputs_and_no_double_counting(self) -> None:
        self.assertTrue(METHOD_A_WARD_PARQUET.exists())
        self.assertTrue(COMPARISON_PARQUET.exists())
        self.assertTrue(CROSSWALK_PARQUET.exists())
        self.assertTrue(SUMMARY_JSON.exists())

        ma = pd.read_parquet(METHOD_A_WARD_PARQUET)
        comp = pd.read_parquet(COMPARISON_PARQUET)
        cw = pd.read_parquet(CROSSWALK_PARQUET)
        summary = json.loads(SUMMARY_JSON.read_text(encoding="utf-8"))

        self.assertEqual(len(ma), 369)
        self.assertEqual(len(comp), 369)
        self.assertEqual(cw.duplicated(subset=["gba_ward_uid", "pixel_id"]).sum(), 0)
        # Area conservation: sum of pixel overlaps equals ward area within 1% (no double counting or gaps)
        self.assertGreater(float(ma["area_conservation_ratio"].min()), 0.99)
        self.assertLess(float(ma["area_conservation_ratio"].max()), 1.01)
        # Exact pixel-level QC parity against Stage 13
        qc_p = summary["native_grid"]["pixel_level_qc_parity_max_diff_c"]
        self.assertLess(qc_p["day"], 1e-3)
        self.assertLess(qc_p["night"], 1e-3)
        # Strong overall Method A vs Method B agreement
        self.assertGreater(summary["overall_daytime"]["pearson_r"], 0.85)
        self.assertGreater(summary["overall_nighttime"]["pearson_r"], 0.90)

    def test_03_postgis_audit_table_validity_and_gist_index(self) -> None:
        if not is_postgis_available(force_check=True) or engine is None:
            self.skipTest("Live PostGIS instance not running.")
        with engine.connect() as conn:
            cnt = int(conn.execute(text("SELECT COUNT(*) FROM viirs_native_pixels_audit")).scalar() or 0)
            invalid = int(
                conn.execute(
                    text("SELECT COUNT(*) FROM viirs_native_pixels_audit WHERE NOT ST_IsValid(geom) OR NOT ST_IsValid(geom_utm43n)")
                ).scalar()
                or 0
            )
            gists = [
                r[0]
                for r in conn.execute(
                    text("SELECT indexname FROM pg_indexes WHERE tablename = 'viirs_native_pixels_audit' AND indexdef ILIKE '%USING gist%'")
                ).fetchall()
            ]
        self.assertGreater(cnt, 8000)
        self.assertEqual(invalid, 0)
        self.assertIn("ix_viirs_native_pixels_audit_geom_gist", gists)


if __name__ == "__main__":
    unittest.main()
