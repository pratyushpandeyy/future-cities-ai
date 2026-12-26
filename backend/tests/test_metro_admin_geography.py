"""Stage 12.4 — Focused offline unit tests for Metropolitan Administrative Geography."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.services.metro_admin_geography import (
    DEFAULT_METRO_ADMIN_DIR,
    SUPPORTED_ADMIN_LEVELS,
    _load_indexed_level_features,
    _load_manifest,
    get_admin_boundaries,
    get_admin_levels_catalog,
    parse_bbox_param,
)


class TestMetroAdminGeography(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def test_catalog_exposes_all_five_admin_levels_with_provenance(self) -> None:
        catalog = get_admin_levels_catalog()
        self.assertEqual(catalog.schema_version, "bengaluru_metro_admin_v1")
        levels = {item.level: item for item in catalog.levels}
        self.assertEqual(set(levels.keys()), set(SUPPORTED_ADMIN_LEVELS))

        self.assertEqual(levels["gba_ward"].feature_count, 369)
        self.assertEqual(levels["taluk"].feature_count, 12)
        self.assertEqual(levels["municipality"].feature_count, 13)
        self.assertEqual(levels["gram_panchayat"].feature_count, 191)
        self.assertEqual(levels["village"].feature_count, 1600)

        for key in SUPPORTED_ADMIN_LEVELS:
            self.assertTrue(levels[key].available)
            self.assertEqual(levels[key].status, "ok")
            self.assertTrue(bool(levels[key].publisher))

    def test_all_packaged_levels_have_valid_standardized_properties(self) -> None:
        required_props = {
            "admin_id",
            "name",
            "admin_level",
            "admin_level_label",
            "source_name",
            "reference_date",
        }
        for level in ("taluk", "municipality", "gram_panchayat", "village"):
            res = get_admin_boundaries(level=level)
            self.assertEqual(res.status, "ok")
            self.assertTrue(res.available)
            self.assertGreater(res.feature_count, 0)
            self.assertEqual(res.feature_count, res.total_level_features)
            first_props = res.geojson["features"][0]["properties"]
            self.assertTrue(required_props.issubset(first_props.keys()))
            # Ensure no duplicate admin_ids
            ids = [f["properties"]["admin_id"] for f in res.geojson["features"]]
            self.assertEqual(len(ids), len(set(ids)), f"Duplicate admin_id in {level}")

    def test_bbox_filtering_distinguishes_empty_result_from_unavailable(self) -> None:
        # Bbox in the Indian Ocean (valid WGS84, zero intersection, but level is available)
        empty_res = get_admin_boundaries(level="taluk", bbox=(60.0, 5.0, 61.0, 6.0))
        self.assertEqual(empty_res.status, "ok")
        self.assertTrue(empty_res.available)
        self.assertEqual(empty_res.feature_count, 0)
        self.assertEqual(empty_res.total_level_features, 12)
        self.assertEqual(empty_res.geojson["features"], [])

        # Bbox tightly around Devanahalli returns a subset of villages instead of all 1,600
        sub_res = get_admin_boundaries(
            level="village", bbox=(77.65, 13.18, 77.78, 13.28)
        )
        self.assertEqual(sub_res.status, "ok")
        self.assertGreater(sub_res.feature_count, 0)
        self.assertLess(sub_res.feature_count, sub_res.total_level_features)

    def test_unavailable_level_returns_explicit_unavailable_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            manifest = {
                "schema_version": "test_v1",
                "analytical_study_extent": {"polygon_area_km2": 3597.44},
                "levels": {
                    "taluk": {
                        "available": False,
                        "filename": None,
                        "provenance": {"publisher": "None"},
                    }
                },
            }
            (tmp_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            _load_manifest.cache_clear()
            _load_indexed_level_features.cache_clear()

            res = get_admin_boundaries(level="taluk", asset_dir=tmp_dir)
            self.assertEqual(res.status, "unavailable")
            self.assertFalse(res.available)
            self.assertIsNotNone(res.unavailable_reason)
            self.assertEqual(res.feature_count, 0)
            self.assertEqual(res.geojson["features"], [])

    def test_api_endpoints_and_error_handling(self) -> None:
        r_levels = self.client.get("/api/admin-geography/levels")
        self.assertEqual(r_levels.status_code, 200)
        body = r_levels.json()
        self.assertEqual(len(body["levels"]), 5)

        r_muni = self.client.get("/api/admin-geography/boundaries?level=municipality")
        self.assertEqual(r_muni.status_code, 200)
        muni_data = r_muni.json()
        self.assertEqual(muni_data["status"], "ok")
        self.assertEqual(muni_data["feature_count"], 13)
        # Verify erstwhile BBMP is excluded from non-GBA municipalities
        names = [f["properties"]["name"].upper() for f in muni_data["geojson"]["features"]]
        self.assertFalse(any("BRUHAT BENGALURU" in n for n in names))

        r_bad_level = self.client.get("/api/admin-geography/boundaries?level=invalid_level")
        self.assertEqual(r_bad_level.status_code, 422)

        r_bad_bbox = self.client.get("/api/admin-geography/boundaries?level=taluk&bbox=77,13,76,12")
        self.assertEqual(r_bad_bbox.status_code, 422)

    def test_parse_bbox_param(self) -> None:
        self.assertIsNone(parse_bbox_param(None))
        self.assertEqual(parse_bbox_param("77.2,12.7,77.9,13.3"), (77.2, 12.7, 77.9, 13.3))
        with self.assertRaises(ValueError):
            parse_bbox_param("77.2,12.7,77.9")

    def test_deployment_manifest_exists(self) -> None:
        self.assertTrue((DEFAULT_METRO_ADMIN_DIR / "manifest.json").exists())


if __name__ == "__main__":
    unittest.main()
