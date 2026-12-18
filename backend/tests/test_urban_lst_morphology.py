"""Offline unit tests for Stage 5B urban morphology extraction & H3 aggregation."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

import pandas as pd
from pyproj import Transformer
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import transform as shapely_transform

from app.models.schemas import UrbanGridCell
from app.services.urban_lst_morphology import (
    MORPHOLOGY_ML_FEATURES,
    TARGET_METRIC_CRS,
    aggregate_buildings_to_h3_cells,
    aggregate_roads_to_h3_cells,
    build_stage5b_dataset,
    clean_and_deduplicate_polygons,
)


def _utm_square_to_cell(cell_id: str, x0: float, y0: float, size: float) -> UrbanGridCell:
    inv = Transformer.from_crs(TARGET_METRIC_CRS, "EPSG:4326", always_xy=True)
    poly_utm = Polygon([(x0, y0), (x0 + size, y0), (x0 + size, y0 + size), (x0, y0 + size), (x0, y0)])
    poly_wgs = shapely_transform(inv.transform, poly_utm)
    coords = [[float(x), float(y)] for x, y in poly_wgs.exterior.coords]
    cx, cy = inv.transform(x0 + size / 2.0, y0 + size / 2.0)
    return UrbanGridCell(
        h3_cell_id=cell_id,
        parent_city="bengaluru",
        resolution=8,
        centroid_latitude=float(cy),
        centroid_longitude=float(cx),
        polygon=coords,
    )


class UrbanLstMorphologyTests(unittest.TestCase):
    def setUp(self) -> None:
        # Two adjacent 1000m x 1000m (1.0 km^2) metric cells sharing x = 776000
        self.x0 = 775000.0
        self.y0 = 1430000.0
        self.cell_a = _utm_square_to_cell("cell_a", self.x0, self.y0, 1000.0)
        self.cell_b = _utm_square_to_cell("cell_b", self.x0 + 1000.0, self.y0, 1000.0)
        self.cell_empty = _utm_square_to_cell("cell_empty", self.x0 + 2000.0, self.y0, 1000.0)

    def test_clean_deduplicate_and_repair_invalid_polygons(self) -> None:
        # Bowtie self-intersecting polygon (invalid) + exact duplicate + tiny sliver
        bowtie = Polygon([(0, 0), (10, 10), (10, 0), (0, 10), (0, 0)])
        self.assertFalse(bowtie.is_valid)
        valid_sq = Polygon([(100, 100), (110, 100), (110, 110), (100, 110), (100, 100)])
        dup_sq = Polygon([(100, 100), (110, 100), (110, 110), (100, 110), (100, 100)])
        sliver = Polygon([(200, 200), (200.5, 200), (200.5, 200.5), (200, 200.5), (200, 200)])

        cleaned, stats = clean_and_deduplicate_polygons([bowtie, valid_sq, dup_sq, sliver])
        self.assertEqual(stats["invalid_repaired"], 1)
        self.assertEqual(stats["duplicates_removed"], 1)
        self.assertGreaterEqual(stats["dropped_empty_or_sliver"], 1)
        self.assertTrue(all(p.is_valid for p in cleaned))

    def test_building_clipping_no_double_counting_and_empty_cell_nan(self) -> None:
        # 1. Building fully inside cell_a: 100m x 100m = 10,000 m^2
        b_inside = Polygon([
            (self.x0 + 100, self.y0 + 100),
            (self.x0 + 200, self.y0 + 100),
            (self.x0 + 200, self.y0 + 200),
            (self.x0 + 100, self.y0 + 200),
            (self.x0 + 100, self.y0 + 100),
        ])
        # 2. Building straddling boundary x = x0 + 1000: 100m wide (40m in A, 60m in B) x 100m tall = 10,000 m^2
        # Centroid is at x = x0 + 1010 -> strictly inside cell_b
        b_cross = Polygon([
            (self.x0 + 960, self.y0 + 100),
            (self.x0 + 1060, self.y0 + 100),
            (self.x0 + 1060, self.y0 + 200),
            (self.x0 + 960, self.y0 + 200),
            (self.x0 + 960, self.y0 + 100),
        ])

        res, diag = aggregate_buildings_to_h3_cells(
            [self.cell_a, self.cell_b, self.cell_empty],
            [b_inside, b_cross],
        )
        # Cell A area = 1,000,000 m^2; clipped building area = 10,000 + 4,000 = 14,000 m^2 -> 0.014
        self.assertAlmostEqual(res["cell_a"]["building_footprint_coverage_fraction"], 0.014, places=4)
        # Cell B clipped building area = 6,000 m^2 -> 0.006
        self.assertAlmostEqual(res["cell_b"]["building_footprint_coverage_fraction"], 0.006, places=4)
        # No double-counting of building counts: 1 in A, 1 in B, 0 in empty
        self.assertEqual(res["cell_a"]["building_count"], 1)
        self.assertEqual(res["cell_b"]["building_count"], 1)
        self.assertEqual(res["cell_empty"]["building_count"], 0)
        # Empty cell must have coverage=0.0, count_density=0.0, but mean/median/iqr = None (NaN), NEVER 0.0
        self.assertEqual(res["cell_empty"]["building_footprint_coverage_fraction"], 0.0)
        self.assertIsNone(res["cell_empty"]["mean_building_footprint_area_m2"])
        self.assertIsNone(res["cell_empty"]["median_building_footprint_area_m2"])
        self.assertIsNone(res["cell_empty"]["building_area_iqr_m2"])
        self.assertEqual(diag["boundary_crossing_buildings"], 1)

    def test_road_clipping_major_vs_local_and_intersections(self) -> None:
        # Major road crossing cell_a -> cell_b: 300m in A, 700m in B (total 1000m = 1.0 km)
        major_line = LineString([(self.x0 + 700, self.y0 + 500), (self.x0 + 1700, self.y0 + 500)])
        # Local residential road fully inside cell_a: 500m = 0.5 km
        local_line = LineString([(self.x0 + 100, self.y0 + 200), (self.x0 + 600, self.y0 + 200)])
        inter_pt = Point(self.x0 + 500, self.y0 + 500)

        res, diag = aggregate_roads_to_h3_cells(
            [self.cell_a, self.cell_b, self.cell_empty],
            [(major_line, "primary"), (local_line, "residential")],
            [inter_pt],
        )
        # Cell A: total = 0.3 + 0.5 = 0.8 km/km^2, major = 0.3 km/km^2, intersections = 1/km^2
        self.assertAlmostEqual(res["cell_a"]["road_length_density_km_per_km2"], 0.8, places=3)
        self.assertAlmostEqual(res["cell_a"]["major_road_length_density_km_per_km2"], 0.3, places=3)
        self.assertAlmostEqual(res["cell_a"]["intersection_density_per_km2"], 1.0, places=3)
        # Cell B: total = 0.7 km/km^2, major = 0.7 km/km^2, intersections = 0
        self.assertAlmostEqual(res["cell_b"]["road_length_density_km_per_km2"], 0.7, places=3)
        self.assertAlmostEqual(res["cell_b"]["major_road_length_density_km_per_km2"], 0.7, places=3)
        self.assertEqual(res["cell_b"]["intersection_count"], 0)
        self.assertEqual(diag["boundary_crossing_segments"], 1)

    def test_stage5b_join_integrity_and_determinism(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            s4 = tmp_dir / "s4.parquet"
            pd.DataFrame(
                [
                    {"scene_id": "S1", "h3_cell_id": "cell_a", "delta_lst_median_c": 1.5},
                    {"scene_id": "S2", "h3_cell_id": "cell_a", "delta_lst_median_c": 0.5},
                ],
            ).to_parquet(s4, index=False)

            m_jsonl = tmp_dir / "morph.jsonl"
            rec = {"h3_cell_id": "cell_a", **{c: 1.0 for c in MORPHOLOGY_ML_FEATURES}}
            m_jsonl.write_text(json.dumps(rec) + "\n", encoding="utf-8")

            m1 = build_stage5b_dataset(stage4_parquet=s4, morphology_jsonl=m_jsonl, output_dir=tmp_dir / "out1")
            m2 = build_stage5b_dataset(stage4_parquet=s4, morphology_jsonl=m_jsonl, output_dir=tmp_dir / "out2")
            self.assertEqual(m1["total_rows"], 2)
            df1 = pd.read_parquet(m1["dataset_parquet"])
            df2 = pd.read_parquet(m2["dataset_parquet"])
            pd.testing.assert_frame_equal(df1, df2)


if __name__ == "__main__":
    unittest.main()
