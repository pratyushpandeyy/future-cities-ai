"""Stage 14.3 — Tests for PostGIS Proximity & Infrastructure Intelligence."""

from __future__ import annotations

import math
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.services import postgis_proximity_service as svc

client = TestClient(app)

# Representative Bengaluru coordinates
CENTRAL_LAT, CENTRAL_LON = 12.9756, 77.6066  # MG Road / Cubbon Park vicinity
WHITEFIELD_LAT, WHITEFIELD_LON = 12.9698, 77.7500
YELAHANKA_LAT, YELAHANKA_LON = 13.1007, 77.5963
ECITY_LAT, ECITY_LON = 12.8452, 77.6602
DELHI_LAT, DELHI_LON = 28.6139, 77.2090  # Outside Bengaluru


class TestStage143PostGISProximity(unittest.TestCase):
    def test_radius_inventory_python_fallback_and_disclaimer(self) -> None:
        res = svc.find_facilities_within_radius(
            CENTRAL_LAT,
            CENTRAL_LON,
            radius_m=1500.0,
            limit=25,
            force_backend="python",
        )
        self.assertEqual(res.resolution_backend, "python_fallback")
        self.assertEqual(res.distance_basis, "geodesic_straight_line_wgs84")
        self.assertIn("not pedestrian walking-network distances", res.distance_disclaimer)
        self.assertGreater(res.total_matched, 0)
        self.assertEqual(res.returned_count, min(25, res.total_matched))
        self.assertEqual(sum(res.counts_by_category.values()), res.total_matched)
        dists = [f.distance_m for f in res.facilities]
        self.assertTrue(all(d is not None and 0.0 <= d <= 1500.0 for d in dists))
        self.assertEqual(dists, sorted(dists))

    def test_radius_category_and_subtype_filtering(self) -> None:
        parks = svc.find_facilities_within_radius(
            CENTRAL_LAT,
            CENTRAL_LON,
            radius_m=2000.0,
            category="park",
            limit=50,
            force_backend="python",
        )
        self.assertGreater(parks.total_matched, 0)
        self.assertTrue(all(f.category == "park" for f in parks.facilities))

        hospitals = svc.find_facilities_within_radius(
            CENTRAL_LAT,
            CENTRAL_LON,
            radius_m=3000.0,
            category="healthcare",
            subtype="hospital",
            limit=50,
            force_backend="python",
        )
        self.assertGreater(hospitals.total_matched, 0)
        self.assertTrue(
            all(f.category == "healthcare" and f.subtype == "hospital" for f in hospitals.facilities)
        )

        aq = svc.find_facilities_within_radius(
            CENTRAL_LAT,
            CENTRAL_LON,
            radius_m=25000.0,
            category="air_quality_station",
            limit=20,
            force_backend="python",
        )
        self.assertEqual(aq.total_matched, 11)
        self.assertTrue(all(f.category == "air_quality_station" for f in aq.facilities))

    def test_radius_boundary_and_out_of_coverage(self) -> None:
        outside = svc.find_facilities_within_radius(
            DELHI_LAT, DELHI_LON, radius_m=5000.0, force_backend="python"
        )
        self.assertEqual(outside.total_matched, 0)
        self.assertEqual(outside.returned_count, 0)
        self.assertEqual(outside.facilities, [])
        self.assertEqual(outside.counts_by_category, {})

    def test_nearest_facilities_and_max_distance_cap(self) -> None:
        nearest_hosp = svc.find_nearest_facilities(
            WHITEFIELD_LAT,
            WHITEFIELD_LON,
            category="healthcare",
            subtype="hospital",
            limit=5,
            force_backend="python",
        )
        self.assertEqual(nearest_hosp.returned_count, 5)
        dists = [f.distance_m for f in nearest_hosp.facilities]
        self.assertTrue(all(d is not None and d >= 0.0 for d in dists))
        self.assertEqual(dists, sorted(dists))
        self.assertTrue(
            all(f.category == "healthcare" and f.subtype == "hospital" for f in nearest_hosp.facilities)
        )

        capped = svc.find_nearest_facilities(
            DELHI_LAT,
            DELHI_LON,
            category="park",
            limit=5,
            max_distance_m=1000.0,
            force_backend="python",
        )
        self.assertEqual(capped.returned_count, 0)
        self.assertEqual(capped.facilities, [])

    def test_area_inventory_ward_and_h3_cell(self) -> None:
        ward_res = svc.summarize_facilities_in_area(
            scope="gba_ward",
            unit_id="central_033",
            limit=50,
            force_backend="python",
        )
        self.assertEqual(ward_res.scope, "gba_ward")
        self.assertEqual(ward_res.unit_id, "central_033")
        self.assertIsNotNone(ward_res.unit_name)
        self.assertEqual(sum(ward_res.counts_by_category.values()), ward_res.total_matched)
        self.assertEqual(sum(ward_res.counts_by_subtype.values()), ward_res.total_matched)

        nearest = svc.find_nearest_facilities(CENTRAL_LAT, CENTRAL_LON, limit=1, force_backend="python")
        h3_id = nearest.facilities[0].h3_r8_index
        self.assertIsNotNone(h3_id)

        h3_res = svc.summarize_facilities_in_area(
            scope="h3_r8_cell",
            unit_id=str(h3_id),
            limit=50,
            force_backend="python",
        )
        self.assertGreaterEqual(h3_res.total_matched, 1)
        self.assertTrue(all(f.h3_r8_index == h3_id for f in h3_res.facilities))

    def test_invalid_inputs_raise_value_or_lookup_errors(self) -> None:
        with self.assertRaises(ValueError):
            svc.find_facilities_within_radius(95.0, 77.6, radius_m=1000.0, force_backend="python")
        with self.assertRaises(ValueError):
            svc.find_facilities_within_radius(12.97, 200.0, radius_m=1000.0, force_backend="python")
        with self.assertRaises(ValueError):
            svc.find_facilities_within_radius(math.nan, 77.6, radius_m=1000.0, force_backend="python")
        with self.assertRaises(ValueError):
            svc.find_facilities_within_radius(12.97, 77.6, radius_m=0.0, force_backend="python")
        with self.assertRaises(ValueError):
            svc.find_facilities_within_radius(
                12.97, 77.6, radius_m=1000.0, category="airport", force_backend="python"
            )
        with self.assertRaises(LookupError):
            svc.summarize_facilities_in_area("gba_ward", "nonexistent_ward_999", force_backend="python")
        with self.assertRaises(LookupError):
            svc.summarize_facilities_in_area("h3_r8_cell", "000000000000000", force_backend="python")

    def test_graceful_fallback_when_postgis_unavailable(self) -> None:
        with (
            patch.object(svc, "is_postgis_infrastructure_available", return_value=False),
            patch.object(svc, "get_postgis_infrastructure_last_error", return_value="simulated_db_offline"),
        ):
            res = svc.find_nearest_facilities(
                CENTRAL_LAT, CENTRAL_LON, category="park", limit=3, force_backend="auto"
            )
            self.assertEqual(res.resolution_backend, "python_fallback")
            self.assertEqual(res.fallback_reason, "simulated_db_offline")
            self.assertEqual(res.returned_count, 3)

            resp_503 = client.get(
                "/api/spatial/proximity/nearest",
                params={"lat": CENTRAL_LAT, "lon": CENTRAL_LON, "category": "park", "backend": "postgis"},
            )
            self.assertEqual(resp_503.status_code, 503)

    def test_fastapi_proximity_endpoints_validation_and_responses(self) -> None:
        r1 = client.get(
            "/api/spatial/proximity/radius",
            params={"lat": CENTRAL_LAT, "lon": CENTRAL_LON, "radius_m": 1500, "category": "park", "backend": "python"},
        )
        self.assertEqual(r1.status_code, 200)
        body1 = r1.json()
        self.assertEqual(body1["query_type"], "radius_inventory")
        self.assertEqual(body1["distance_basis"], "geodesic_straight_line_wgs84")
        self.assertGreater(body1["total_matched"], 0)

        r2 = client.get(
            "/api/spatial/proximity/nearest",
            params={
                "lat": WHITEFIELD_LAT,
                "lon": WHITEFIELD_LON,
                "category": "air_quality_station",
                "limit": 3,
                "backend": "python",
            },
        )
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2.json()["returned_count"], 3)

        r3 = client.get(
            "/api/spatial/proximity/area",
            params={"scope": "gba_ward", "unit_id": "central_033", "backend": "python"},
        )
        self.assertEqual(r3.status_code, 200)
        self.assertEqual(r3.json()["unit_id"], "central_033")

        r_422 = client.get(
            "/api/spatial/proximity/radius",
            params={"lat": 99.0, "lon": 77.6, "radius_m": 1000, "backend": "python"},
        )
        self.assertEqual(r_422.status_code, 422)

        r_404 = client.get(
            "/api/spatial/proximity/area",
            params={"scope": "gba_ward", "unit_id": "no_such_ward", "backend": "python"},
        )
        self.assertEqual(r_404.status_code, 404)

    def test_postgis_python_parity_when_live(self) -> None:
        if not svc.is_postgis_infrastructure_available(force_refresh=True):
            self.skipTest("Live PostGIS spatial_infrastructure_points not reachable in this environment.")

        test_points = [
            (CENTRAL_LAT, CENTRAL_LON),
            (WHITEFIELD_LAT, WHITEFIELD_LON),
            (YELAHANKA_LAT, YELAHANKA_LON),
            (ECITY_LAT, ECITY_LON),
        ]

        for lat, lon in test_points:
            pg_r = svc.find_facilities_within_radius(lat, lon, radius_m=2000.0, limit=50, force_backend="postgis")
            py_r = svc.find_facilities_within_radius(lat, lon, radius_m=2000.0, limit=50, force_backend="python")
            self.assertEqual(pg_r.resolution_backend, "postgis")
            self.assertEqual(py_r.resolution_backend, "python_fallback")
            self.assertEqual(pg_r.total_matched, py_r.total_matched)
            self.assertEqual(pg_r.counts_by_category, py_r.counts_by_category)
            self.assertEqual([f.facility_id for f in pg_r.facilities], [f.facility_id for f in py_r.facilities])
            for f_pg, f_py in zip(pg_r.facilities, py_r.facilities):
                self.assertLess(abs((f_pg.distance_m or 0.0) - (f_py.distance_m or 0.0)), 0.5)

            for cat in ("park", "healthcare", "air_quality_station"):
                pg_n = svc.find_nearest_facilities(lat, lon, category=cat, limit=5, force_backend="postgis")
                py_n = svc.find_nearest_facilities(lat, lon, category=cat, limit=5, force_backend="python")
                self.assertEqual([f.facility_id for f in pg_n.facilities], [f.facility_id for f in py_n.facilities])
                for f_pg, f_py in zip(pg_n.facilities, py_n.facilities):
                    self.assertLess(abs((f_pg.distance_m or 0.0) - (f_py.distance_m or 0.0)), 0.5)

        pg_w = svc.summarize_facilities_in_area("gba_ward", "central_033", limit=200, force_backend="postgis")
        py_w = svc.summarize_facilities_in_area("gba_ward", "central_033", limit=200, force_backend="python")
        self.assertEqual(pg_w.total_matched, py_w.total_matched)
        self.assertEqual(pg_w.counts_by_category, py_w.counts_by_category)
        self.assertEqual([f.facility_id for f in pg_w.facilities], [f.facility_id for f in py_w.facilities])

        if pg_w.facilities and pg_w.facilities[0].h3_r8_index:
            h3_id = pg_w.facilities[0].h3_r8_index
            pg_h = svc.summarize_facilities_in_area("h3_r8_cell", h3_id, limit=200, force_backend="postgis")
            py_h = svc.summarize_facilities_in_area("h3_r8_cell", h3_id, limit=200, force_backend="python")
            self.assertEqual(pg_h.total_matched, py_h.total_matched)
            self.assertEqual([f.facility_id for f in pg_h.facilities], [f.facility_id for f in py_h.facilities])


if __name__ == "__main__":
    unittest.main()
