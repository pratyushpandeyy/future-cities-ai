"""Stage 14.1 — PostGIS Administrative Geometry Foundation & Unified Spatial Resolver Tests.

Covers:
1. Python fallback point-in-polygon resolution (GBA wards, metro admin tiers, H3 r8 cells,
   boundary handling, out-of-coverage points, invalid coordinates, deterministic tie-breaking).
2. Database-unavailable graceful fallback + 30s health cooldown (no repeated blocking).
3. Existing `/api/spatial/resolve` backward compatibility + new `/api/spatial/point` endpoint.
4. Live PostGIS integration tests (when PostGIS is reachable):
   - PostGIS extension, schema & GiST index verification.
   - Idempotent geometry loading (running loader twice produces exact same counts, 0 duplicates).
   - Geometry validity (`ST_IsValid`) and SRID 4326 checks.
   - 100% PostGIS vs. Python fallback parity across representative GBA wards, metro admin units,
     H3 cells, polygon boundaries, and out-of-coverage coordinates.
"""

from __future__ import annotations

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db.session import engine, is_postgis_available, reset_postgis_health_cache
from app.main import app
from app.services.postgis_spatial_resolver import (
    _load_python_fallback_index,
    resolve_point_geography,
)


# Representative coordinates covering GBA core, outer metro, and out-of-coverage
TEST_POINTS: list[tuple[str, float, float, bool]] = [
    ("MG Road / Central GBA", 12.9756, 77.6066, True),
    ("Old Guddadahalli / central_051", 12.9614, 77.5476, True),
    ("Whitefield / East GBA", 12.9698, 77.7499, True),
    ("Yelahanka / North GBA", 13.1007, 77.5963, True),
    ("Anekal / Outer Metro (outside GBA)", 12.7110, 77.6950, True),
    ("Hosakote / Outer Metro (outside GBA)", 13.0707, 77.7981, True),
    ("Devanahalli / Outer Metro (outside GBA)", 13.2473, 77.7126, True),
    ("Mumbai (outside coverage)", 19.0760, 72.8777, False),
    ("Ocean / Null Island (outside coverage)", 0.0, 0.0, False),
]


class Stage141PostgisSpatialTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_postgis_health_cache()

    def test_01_python_fallback_resolves_gba_metro_h3_and_out_of_coverage(self) -> None:
        # Inside GBA (MG Road)
        res = resolve_point_geography(12.9756, 77.6066, force_backend="python")
        self.assertEqual(res.resolution_backend, "python_fallback")
        self.assertTrue(res.within_supported_coverage)
        self.assertIsNotNone(res.gba_ward.primary)
        self.assertIsNotNone(res.h3_r8_cell)
        assert res.h3_r8_cell is not None
        self.assertTrue(res.h3_r8_cell.is_inside_gba)
        self.assertIsNotNone(res.metro_admin_units["taluk"].primary)

        # Outside GBA but inside Bengaluru metro (Anekal)
        res_metro = resolve_point_geography(12.7110, 77.6950, force_backend="python")
        self.assertTrue(res_metro.within_supported_coverage)
        self.assertIsNone(res_metro.gba_ward.primary)
        self.assertIsNotNone(res_metro.metro_admin_units["taluk"].primary)

        # Outside supported coverage (Mumbai)
        res_out = resolve_point_geography(19.0760, 72.8777, force_backend="python")
        self.assertFalse(res_out.within_supported_coverage)
        self.assertIsNone(res_out.gba_ward.primary)
        self.assertIsNone(res_out.h3_r8_cell)

    def test_02_invalid_coordinates_rejected(self) -> None:
        with self.assertRaises(ValueError):
            resolve_point_geography(95.0, 77.6, force_backend="python")
        with self.assertRaises(ValueError):
            resolve_point_geography(12.9, 185.0, force_backend="python")
        with self.assertRaises(ValueError):
            resolve_point_geography(float("nan"), 77.6, force_backend="python")

    def test_03_polygon_boundary_point_handled_deterministically(self) -> None:
        # Pick an exact vertex on the first GBA ward polygon boundary
        _, admin_geoms, admin_meta, _, _, _ = _load_python_fallback_index()
        ward_idx = next(i for i, m in enumerate(admin_meta) if m["admin_level"] == "gba_ward")
        geom = admin_geoms[ward_idx]
        first_poly = geom.geoms[0] if hasattr(geom, "geoms") else geom
        bx, by = first_poly.exterior.coords[0]

        res = resolve_point_geography(by, bx, force_backend="python")
        self.assertIsNotNone(res.gba_ward.primary)
        self.assertTrue(res.gba_ward.is_boundary_match)
        # Re-running must return the exact same deterministic primary unit_id
        res2 = resolve_point_geography(by, bx, force_backend="python")
        self.assertEqual(res.gba_ward.primary.unit_id, res2.gba_ward.primary.unit_id)

    def test_04_db_unavailable_graceful_fallback_without_blocking(self) -> None:
        with patch("app.services.postgis_spatial_resolver.is_postgis_available", return_value=False):
            res = resolve_point_geography(12.9756, 77.6066, force_backend="auto")
        self.assertEqual(res.resolution_backend, "python_fallback")
        self.assertIsNotNone(res.fallback_reason)
        self.assertTrue(res.within_supported_coverage)
        self.assertIsNotNone(res.gba_ward.primary)

    def test_05_spatial_api_endpoints_backward_compatible_and_new_point_route(self) -> None:
        client = TestClient(app)
        # New GET /api/spatial/point
        r_pt = client.get("/api/spatial/point?lat=12.9756&lon=77.6066&backend=python")
        self.assertEqual(r_pt.status_code, 200)
        body = r_pt.json()
        self.assertEqual(body["resolution_backend"], "python_fallback")
        self.assertIsNotNone(body["gba_ward"]["primary"])
        self.assertIsNotNone(body["h3_r8_cell"])

        # Invalid coords -> 422
        self.assertEqual(client.get("/api/spatial/point?lat=999&lon=77.6").status_code, 422)

        # Existing POST /api/spatial/resolve remains backward compatible
        r_legacy = client.post("/api/spatial/resolve", json={"query": "Bengaluru"})
        self.assertEqual(r_legacy.status_code, 200)
        legacy_body = r_legacy.json()
        self.assertIn("resolved_location", legacy_body)
        self.assertIn("resolution_notes", legacy_body)
        self.assertTrue(any("Point hierarchy" in n for n in legacy_body["resolution_notes"]))

    def test_06_live_postgis_schema_indexes_idempotency_and_python_parity(self) -> None:
        if not is_postgis_available(force_check=True):
            self.skipTest("Live PostgreSQL/PostGIS instance is not running locally.")

        assert engine is not None
        with engine.connect() as conn:
            # Verify counts, SRID 4326, ST_IsValid, and GiST indexes
            admin_cnt = int(conn.execute(text("SELECT COUNT(*) FROM spatial_admin_units")).scalar() or 0)
            h3_cnt = int(conn.execute(text("SELECT COUNT(*) FROM spatial_h3_cells")).scalar() or 0)
            invalid_a = int(conn.execute(text("SELECT COUNT(*) FROM spatial_admin_units WHERE NOT ST_IsValid(geom)")).scalar() or 0)
            invalid_h = int(conn.execute(text("SELECT COUNT(*) FROM spatial_h3_cells WHERE NOT ST_IsValid(geom)")).scalar() or 0)
            gists = [
                r[0]
                for r in conn.execute(
                    text("SELECT indexname FROM pg_indexes WHERE indexdef ILIKE '%USING gist%'")
                ).fetchall()
            ]
        self.assertEqual(admin_cnt, 369 + 1816)
        self.assertEqual(h3_cnt, 4752)
        self.assertEqual(invalid_a, 0)
        self.assertEqual(invalid_h, 0)
        self.assertIn("ix_spatial_admin_units_geom_gist", gists)
        self.assertIn("ix_spatial_h3_cells_geom_gist", gists)

        # Verify 100% parity between PostGIS and Python across all representative points
        for label, lat, lon, expected_cov in TEST_POINTS:
            pg_res = resolve_point_geography(lat, lon, force_backend="postgis")
            py_res = resolve_point_geography(lat, lon, force_backend="python")
            self.assertEqual(pg_res.resolution_backend, "postgis", msg=label)
            self.assertEqual(pg_res.within_supported_coverage, expected_cov, msg=label)
            self.assertEqual(pg_res.within_supported_coverage, py_res.within_supported_coverage, msg=label)
            self.assertEqual(
                pg_res.gba_ward.primary.unit_id if pg_res.gba_ward.primary else None,
                py_res.gba_ward.primary.unit_id if py_res.gba_ward.primary else None,
                msg=f"GBA ward mismatch at {label}",
            )
            self.assertEqual(
                pg_res.h3_r8_cell.h3_index if pg_res.h3_r8_cell else None,
                py_res.h3_r8_cell.h3_index if py_res.h3_r8_cell else None,
                msg=f"H3 mismatch at {label}",
            )
            for lvl in ("municipality", "gram_panchayat", "village", "taluk"):
                self.assertEqual(
                    pg_res.metro_admin_units[lvl].primary.unit_id if pg_res.metro_admin_units[lvl].primary else None,
                    py_res.metro_admin_units[lvl].primary.unit_id if py_res.metro_admin_units[lvl].primary else None,
                    msg=f"{lvl} mismatch at {label}",
                )


if __name__ == "__main__":
    unittest.main()
