"""Stage 6B automated validation tests for Bengaluru GBA 369-ward deployment assets."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

import pandas as pd
from pyproj import Transformer
from shapely.geometry import shape
from shapely.ops import transform as shp_transform, unary_union

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.urban_grid import get_urban_grid  # noqa: E402
from scripts.prepare_bengaluru_gba_wards import (  # noqa: E402
    DEFAULT_OUTPUT_DIR,
    DEFAULT_RAW_INPUT,
    EXPECTED_CORPORATIONS,
    EXPECTED_WARD_COUNT,
    TYPICAL_H3_R8_AREA_KM2,
    build_bengaluru_gba_ward_assets,
)

TO_UTM43N = Transformer.from_crs("EPSG:4326", "EPSG:32643", always_xy=True).transform


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class BengaluruGbaWardsDeploymentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.deploy_dir = DEFAULT_OUTPUT_DIR
        cls.manifest_path = cls.deploy_dir / "manifest.json"
        cls.wards_path = cls.deploy_dir / "bengaluru_gba_369_wards_v1.geojson"
        cls.corps_path = cls.deploy_dir / "bengaluru_gba_5_corporations_v1.geojson"
        cls.crosswalk_path = (
            cls.deploy_dir / "bengaluru_gba_wards_r8_crosswalk_v1.parquet"
        )

        cls.manifest = json.loads(cls.manifest_path.read_text(encoding="utf-8"))
        cls.wards_geo = json.loads(cls.wards_path.read_text(encoding="utf-8"))
        cls.corps_geo = json.loads(cls.corps_path.read_text(encoding="utf-8"))
        cls.crosswalk_df = pd.read_parquet(cls.crosswalk_path)

    def test_01_manifest_checksums_and_provenance_caveat(self) -> None:
        assets = self.manifest["assets"]
        self.assertEqual(
            _sha256(self.wards_path), assets["wards_geojson"]["sha256"]
        )
        self.assertEqual(
            _sha256(self.corps_path), assets["corporations_geojson"]["sha256"]
        )
        self.assertEqual(
            _sha256(self.crosswalk_path),
            assets["h3_r8_crosswalk_parquet"]["sha256"],
        )

        prov = self.manifest["source_provenance"]
        self.assertTrue(prov["raw_sha256_matches_stage6a1"])
        self.assertEqual(
            prov["licensing_and_attribution"]["verified_license_status"],
            "unverified_public_government_notification",
        )
        self.assertIn(
            "Do NOT assume CC0-1.0",
            prov["licensing_and_attribution"]["caveat"],
        )

    def test_02_exact_369_unique_wards_and_5_corporations(self) -> None:
        features = self.wards_geo["features"]
        self.assertEqual(len(features), EXPECTED_WARD_COUNT)

        uids = [f["properties"]["gba_ward_uid"] for f in features]
        names = [f["properties"]["ward_name"] for f in features]
        corps = [f["properties"]["corporation"] for f in features]

        self.assertEqual(len(set(uids)), EXPECTED_WARD_COUNT)
        self.assertEqual(len(set(names)), EXPECTED_WARD_COUNT)
        self.assertEqual(set(corps), set(EXPECTED_CORPORATIONS))

        expected_corp_counts = {
            "Central": 63,
            "East": 50,
            "North": 72,
            "South": 72,
            "West": 112,
        }
        actual_corp_counts = {
            c: sum(1 for x in corps if x == c) for c in EXPECTED_CORPORATIONS
        }
        self.assertEqual(actual_corp_counts, expected_corp_counts)

        # Verify canonical prefix format (e.g. central_001, west_112)
        self.assertIn("central_001", uids)
        self.assertIn("east_001", uids)
        self.assertIn("north_001", uids)
        self.assertIn("south_001", uids)
        self.assertIn("west_001", uids)

    def test_03_all_original_ward_names_and_identifiers_preserved(self) -> None:
        if not DEFAULT_RAW_INPUT.exists():
            self.skipTest("Raw GBA GeoJSON not present in local gitignored raw dir")

        raw = json.loads(DEFAULT_RAW_INPUT.read_text(encoding="utf-8"))
        raw_pairs = {
            (
                str(f["properties"]["Corporation"]).strip(),
                int(str(f["properties"]["ward_id"]).strip()),
                str(f["properties"]["ward_name"]).strip(),
                str(f["properties"]["id2"]).strip(),
            )
            for f in raw["features"]
        }
        packaged_pairs = {
            (
                f["properties"]["corporation"],
                int(f["properties"]["ward_no_in_corp"]),
                f["properties"]["ward_name"],
                f["properties"]["source_feature_id"],
            )
            for f in self.wards_geo["features"]
        }
        self.assertEqual(packaged_pairs, raw_pairs)

    def test_04_all_geometries_valid_and_no_material_overlaps_or_gaps(self) -> None:
        for f in self.wards_geo["features"]:
            g = shape(f["geometry"])
            self.assertTrue(
                g.is_valid,
                f"Ward {f['properties']['gba_ward_uid']} display geometry invalid",
            )
            self.assertFalse(g.is_empty)

        for f in self.corps_geo["features"]:
            g = shape(f["geometry"])
            self.assertTrue(
                g.is_valid,
                f"Corporation {f['properties']['corporation']} geometry invalid",
            )
            self.assertFalse(g.is_empty)

        gv = self.manifest["geometry_validation"]
        self.assertEqual(gv["raw_invalid_geometry_count"], 8)
        self.assertEqual(gv["post_repair_invalid_geometry_count"], 0)
        self.assertEqual(gv["overlapping_ward_pairs_gt_1m2"], 0)
        self.assertLess(gv["total_overlap_area_km2"], 1e-4)
        self.assertLess(gv["total_internal_gap_area_km2"], 1e-4)

    def test_05_dissolved_corporations_match_ward_union(self) -> None:
        self.assertEqual(len(self.corps_geo["features"]), 5)
        corp_union_utm = unary_union(
            [shp_transform(TO_UTM43N, shape(f["geometry"])) for f in self.corps_geo["features"]]
        )
        ward_union_utm = unary_union(
            [shp_transform(TO_UTM43N, shape(f["geometry"])) for f in self.wards_geo["features"]]
        )
        sym_diff_km2 = corp_union_utm.symmetric_difference(ward_union_utm).area / 1e6
        # Both are simplified at ~9 m for display; symmetric difference should be tiny
        self.assertLess(sym_diff_km2, 0.25)

        corp_area_sum = sum(
            f["properties"]["area_km2"] for f in self.corps_geo["features"]
        )
        self.assertAlmostEqual(
            corp_area_sum,
            self.manifest["geometry_validation"]["union_area_km2"],
            places=2,
        )

    def test_06_crosswalk_weights_fractions_and_multi_ward_cells(self) -> None:
        df = self.crosswalk_df
        expected_cols = [
            "gba_ward_uid",
            "corporation",
            "h3_cell_id",
            "overlap_area_km2",
            "ward_area_weight",
            "cell_area_fraction",
            "is_boundary_cell",
        ]
        self.assertEqual(list(df.columns), expected_cols)
        self.assertEqual(df["gba_ward_uid"].nunique(), EXPECTED_WARD_COUNT)

        # Every ward's area weights sum to ~1.0
        ward_weight_sums = df.groupby("gba_ward_uid")["ward_area_weight"].sum()
        self.assertGreaterEqual(float(ward_weight_sums.min()), 0.9999)
        self.assertLessEqual(float(ward_weight_sums.max()), 1.0001)

        # Cell area fractions strictly in (0, 1] and per-cell totals <= 1.0001
        self.assertGreater(float(df["cell_area_fraction"].min()), 0.0)
        self.assertLessEqual(float(df["cell_area_fraction"].max()), 1.0001)
        cell_totals = df.groupby("h3_cell_id")["cell_area_fraction"].sum()
        self.assertLessEqual(float(cell_totals.max()), 1.0001)

        # Multi-ward cells and boundary-straddling cells preserved
        wards_per_cell = df.groupby("h3_cell_id")["gba_ward_uid"].nunique()
        self.assertGreater(int((wards_per_cell > 1).sum()), 500)
        self.assertGreater(int(df["is_boundary_cell"].sum()), 0)

    def test_07_h3_coverage_and_outside_gba_cells_excluded(self) -> None:
        grid = get_urban_grid("bengaluru", 8)
        all_h3_ids = {c.h3_cell_id for c in grid.cells}
        crosswalk_h3_ids = set(self.crosswalk_df["h3_cell_id"].unique())

        self.assertEqual(len(all_h3_ids), 4752)
        self.assertTrue(crosswalk_h3_ids.issubset(all_h3_ids))
        self.assertEqual(len(crosswalk_h3_ids), 1043)
        self.assertEqual(len(all_h3_ids - crosswalk_h3_ids), 3709)

        cov = self.manifest["h3_coverage_statistics"]
        self.assertEqual(cov["cells_intersecting_gba"], 1043)
        self.assertEqual(cov["cells_fully_inside_gba"], 864)
        self.assertEqual(cov["cells_boundary_straddling_gba"], 179)
        self.assertEqual(cov["cells_outside_gba"], 3709)
        self.assertEqual(cov["wards_with_zero_intersecting_cells"], 0)

    def test_08_small_ward_metadata_and_diagnostics(self) -> None:
        small_from_geo = [
            f["properties"]["gba_ward_uid"]
            for f in self.wards_geo["features"]
            if f["properties"]["is_small_ward_sub_h3_r8"]
        ]
        self.assertEqual(len(small_from_geo), 124)
        self.assertEqual(
            self.manifest["small_ward_diagnostics"]["small_ward_count"], 124
        )
        for f in self.wards_geo["features"]:
            props = f["properties"]
            self.assertEqual(
                props["is_small_ward_sub_h3_r8"],
                props["ward_area_km2"] < TYPICAL_H3_R8_AREA_KM2,
            )
            self.assertGreaterEqual(props["intersecting_h3_cell_count"], 1)

    def test_09_deterministic_output_across_repeated_builds(self) -> None:
        if not DEFAULT_RAW_INPUT.exists():
            self.skipTest("Raw GBA GeoJSON not present in local gitignored raw dir")

        fixed_ts = "2026-12-23T00:00:00+00:00"
        with tempfile.TemporaryDirectory() as d1, tempfile.TemporaryDirectory() as d2:
            p1, p2 = Path(d1), Path(d2)
            build_bengaluru_gba_ward_assets(
                input_geojson=DEFAULT_RAW_INPUT,
                output_dir=p1,
                generated_at_utc=fixed_ts,
            )
            build_bengaluru_gba_ward_assets(
                input_geojson=DEFAULT_RAW_INPUT,
                output_dir=p2,
                generated_at_utc=fixed_ts,
            )

            for fname in (
                "bengaluru_gba_369_wards_v1.geojson",
                "bengaluru_gba_5_corporations_v1.geojson",
                "bengaluru_gba_wards_r8_crosswalk_v1.parquet",
                "manifest.json",
            ):
                self.assertEqual(
                    _sha256(p1 / fname),
                    _sha256(p2 / fname),
                    f"Non-deterministic build detected for {fname}",
                )


if __name__ == "__main__":
    unittest.main()
