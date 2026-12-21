"""Stage 3 unit tests — directed-graph shortest-path validation, destination filtering,
score calculation, and offline deployment asset integrity.
"""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

import networkx as nx

from app.services.urban_accessibility_builder import (
    DestinationAccessPoint,
    build_directed_walking_graph,
    compute_accessibility_scores_for_cells,
    extract_destinations_from_osm,
)


def _square_polygon(lat: float, lon: float, half_deg: float = 0.002) -> list[list[float]]:
    return [
        [lon - half_deg, lat - half_deg],
        [lon + half_deg, lat - half_deg],
        [lon + half_deg, lat + half_deg],
        [lon - half_deg, lat + half_deg],
        [lon - half_deg, lat - half_deg],
    ]


class DirectedGraphAccessibilityTests(unittest.TestCase):
    def test_directed_one_way_edges_and_disconnected_components(self) -> None:
        """Mandatory validation on a synthetic directed graph:
        - Node 1 (Cell A) -> Node 2 (Park) via 300 m one-way edge (reachable A -> Park).
        - Node 2 -> Node 3 (Cell B) via 400 m one-way edge (Park -> B exists, NOT B -> Park!).
        - Node 4 (Cell C) is in a disconnected component with no destination.
        - Cell D is > 500 m away from every graph node (unmapped_network).
        - Destination E cannot snap within 500 m (ignored cleanly).
        """
        g = nx.DiGraph()
        # Base coordinates around Bengaluru (12.97, 77.59)
        g.add_node(1, y=12.9700, x=77.5900)
        g.add_node(2, y=12.9700, x=77.5927)
        g.add_node(3, y=12.9700, x=77.5963)
        g.add_node(4, y=12.9900, x=77.5900)  # disconnected island

        # One-way: 1 -> 2 (300 m) and 2 -> 3 (400 m)
        g.add_edge(1, 2, length_m=300.0, highway="footway")
        g.add_edge(2, 3, length_m=400.0, highway="footway")

        # Bidirectional hospital link on Node 1 -> Node 5 (600 m)
        g.add_node(5, y=12.9750, x=77.5900)
        g.add_edge(1, 5, length_m=600.0, highway="residential")
        g.add_edge(5, 1, length_m=600.0, highway="residential")

        cells = [
            {
                "h3_cell_id": "cell_a_reachable",
                "centroid_latitude": 12.9700,
                "centroid_longitude": 77.5900,
                "polygon": _square_polygon(12.9700, 77.5900),
            },
            {
                "h3_cell_id": "cell_b_wrong_direction",
                "centroid_latitude": 12.9700,
                "centroid_longitude": 77.5963,
                "polygon": _square_polygon(12.9700, 77.5963),
            },
            {
                "h3_cell_id": "cell_c_disconnected",
                "centroid_latitude": 12.9900,
                "centroid_longitude": 77.5900,
                "polygon": _square_polygon(12.9900, 77.5900),
            },
            {
                "h3_cell_id": "cell_d_unmapped",
                "centroid_latitude": 13.1500,
                "centroid_longitude": 77.8000,
                "polygon": _square_polygon(13.1500, 77.8000),
            },
        ]

        destinations = [
            DestinationAccessPoint(
                destination_id="way/100",
                category="park",
                subtype="park",
                latitude=12.9700,
                longitude=77.5927,
                access_method="explicit_entrance",
            ),
            DestinationAccessPoint(
                destination_id="node/200",
                category="healthcare",
                subtype="hospital",
                latitude=12.9750,
                longitude=77.5900,
                access_method="geometric_centroid",
            ),
            # Destination too far to snap (>500m) — must not crash or fabricate
            DestinationAccessPoint(
                destination_id="node/300",
                category="park",
                subtype="park",
                latitude=13.2500,
                longitude=77.8500,
                access_method="geometric_centroid",
            ),
        ]

        rows, diag = compute_accessibility_scores_for_cells(
            graph=g,
            cells=cells,
            destinations=destinations,
            snap_threshold_m=500.0,
        )
        by_id = {r["h3_cell_id"]: r for r in rows}

        # Cell A: reaches Park in 300 m (1 -> 2) and Hospital in 600 m (1 -> 5)
        a = by_id["cell_a_reachable"]
        self.assertEqual(a["status"], "ok")
        self.assertTrue(a["park_available"])
        self.assertTrue(a["hospital_available"])
        self.assertAlmostEqual(a["nearest_park_walk_m"], 300.0, places=1)
        self.assertAlmostEqual(a["nearest_hospital_walk_m"], 600.0, places=1)
        self.assertIsNotNone(a["network_accessibility_score"])

        # Cell B: Node 2 -> Node 3 is ONE-WAY, so Cell B CANNOT travel 3 -> 2 to the park!
        b = by_id["cell_b_wrong_direction"]
        self.assertEqual(b["status"], "disconnected")
        self.assertFalse(b["park_available"])
        self.assertIsNone(b["nearest_park_walk_m"])
        self.assertIsNone(b["nearest_hospital_walk_m"])
        self.assertIsNone(b["network_accessibility_score"])

        # Cell C: disconnected component
        c = by_id["cell_c_disconnected"]
        self.assertEqual(c["status"], "disconnected")
        self.assertIsNone(c["nearest_park_walk_m"])
        self.assertIsNone(c["network_accessibility_score"])

        # Cell D: cannot snap within 500 m
        d = by_id["cell_d_unmapped"]
        self.assertEqual(d["status"], "unmapped_network")
        self.assertIsNone(d["cell_snap_distance_m"])
        self.assertIsNone(d["network_connectivity_score"])
        self.assertIsNone(d["network_accessibility_score"])

        # Unsnapped destination was recorded in diagnostics
        self.assertEqual(diag["unsnapped_park_access_points"], 1)

    def test_missing_destination_dataset_keeps_status_explicit_and_never_zero(self) -> None:
        g = nx.DiGraph()
        g.add_node(1, y=12.9700, x=77.5900)
        g.add_node(2, y=12.9710, x=77.5900)
        g.add_edge(1, 2, length_m=111.0, highway="footway")
        g.add_edge(2, 1, length_m=111.0, highway="footway")

        cells = [
            {
                "h3_cell_id": "cell_a",
                "centroid_latitude": 12.9700,
                "centroid_longitude": 77.5900,
                "polygon": _square_polygon(12.9700, 77.5900),
            }
        ]
        rows, _ = compute_accessibility_scores_for_cells(
            graph=g, cells=cells, destinations=[]
        )
        self.assertEqual(rows[0]["status"], "missing_destination_data")
        self.assertIsNone(rows[0]["nearest_park_walk_m"])
        self.assertIsNone(rows[0]["nearest_hospital_walk_m"])
        self.assertIsNone(rows[0]["network_accessibility_score"])

    def test_destination_extraction_excludes_grass_private_and_invalid_coords_and_prefers_entrances(self) -> None:
        sample_osm = {
            "elements": [
                {"type": "node", "id": 1, "lat": 12.97, "lon": 77.59, "tags": {"entrance": "main"}},
                {"type": "node", "id": 2, "lat": 12.971, "lon": 77.59},
                {"type": "node", "id": 3, "lat": 12.971, "lon": 77.591},
                {"type": "node", "id": 4, "lat": 12.97, "lon": 77.591},
                # Public park with mapped entrance node 1
                {"type": "way", "id": 10, "nodes": [1, 2, 3, 4, 1], "tags": {"leisure": "park"}},
                # Generic grass (must be excluded)
                {"type": "way", "id": 11, "nodes": [1, 2, 3, 1], "tags": {"landuse": "grass"}},
                # Private hospital (must be excluded)
                {"type": "node", "id": 12, "lat": 12.975, "lon": 77.595, "tags": {"amenity": "hospital", "access": "private"}},
                # Valid clinic
                {"type": "node", "id": 13, "lat": 12.976, "lon": 77.596, "tags": {"amenity": "clinic"}},
                # Invalid coordinates
                {"type": "node", "id": 14, "lat": 999.0, "lon": 77.596, "tags": {"amenity": "hospital"}},
            ]
        }
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "dest.json"
            p.write_text(json.dumps(sample_osm), encoding="utf-8")
            pts, meta = extract_destinations_from_osm([p])

        self.assertEqual(meta["parks_total"], 1)
        self.assertEqual(meta["healthcare_total"], 1)
        self.assertEqual(meta["excluded_private_or_grass"], 2)
        self.assertEqual(meta["invalid_geometry_skipped"], 1)
        self.assertEqual(meta["access_point_methods"]["explicit_entrance"], 1)
        park_pt = next(pt for pt in pts if pt.category == "park")
        self.assertEqual(park_pt.access_method, "explicit_entrance")
        self.assertEqual(park_pt.latitude, 12.97)

    def test_directed_walking_graph_respects_oneway_foot_and_excludes_motorways(self) -> None:
        sample_osm = {
            "elements": [
                {"type": "node", "id": 1, "lat": 12.970, "lon": 77.590},
                {"type": "node", "id": 2, "lat": 12.971, "lon": 77.590},
                {"type": "node", "id": 3, "lat": 12.972, "lon": 77.590},
                {"type": "way", "id": 100, "nodes": [1, 2], "tags": {"highway": "footway", "oneway:foot": "yes"}},
                {"type": "way", "id": 101, "nodes": [2, 3], "tags": {"highway": "motorway"}},
            ]
        }
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "ways.json"
            p.write_text(json.dumps(sample_osm), encoding="utf-8")
            g, meta = build_directed_walking_graph([p])

        self.assertTrue(g.has_edge(1, 2))
        self.assertFalse(g.has_edge(2, 1))
        self.assertFalse(g.has_edge(2, 3))
        self.assertEqual(meta["oneway_foot_ways"], 1)
        self.assertEqual(meta["ways_excluded_non_pedestrian_or_private"], 1)


class DeploymentAssetAndApiTests(unittest.TestCase):
    def test_deployment_asset_api_returns_4752_cells_and_measures_latency(self) -> None:
        import time
        from fastapi.testclient import TestClient
        from app.main import app
        from app.services.urban_accessibility_store import (
            clear_bengaluru_accessibility_store_cache,
        )

        clear_bengaluru_accessibility_store_cache()
        client = TestClient(app)

        t0 = time.perf_counter()
        r_cold = client.get(
            "/api/urban-accessibility/grid-scores?location=bengaluru&h3_resolution=8&limit=5000"
        )
        cold_ms = (time.perf_counter() - t0) * 1000

        t1 = time.perf_counter()
        r_warm = client.get(
            "/api/urban-accessibility/grid-scores?location=bengaluru&h3_resolution=8&limit=5000"
        )
        warm_ms = (time.perf_counter() - t1) * 1000

        self.assertEqual(r_cold.status_code, 200)
        self.assertEqual(r_warm.status_code, 200)
        data = r_cold.json()
        self.assertTrue(data["supported"])
        self.assertEqual(data["cell_count"], 4752)
        self.assertEqual(len(data["cells"]), 4752)
        self.assertEqual(data["distance_method"], "walking_network_shortest_path")
        self.assertEqual(data["data_quality"], "deployment_parquet_verified")
        self.assertTrue(data["asset_sha256"])

        statuses = {c["status"] for c in data["cells"]}
        self.assertIn("ok", statuses)
        comp_counts = {"complete": 0, "partial": 0, "unavailable": 0}
        # Disconnected / unmapped cells must have null accessibility score (never 0)
        for c in data["cells"]:
            comp_counts[c["score_completeness"]] += 1
            if c["status"] != "ok":
                self.assertIsNone(c["network_accessibility_score"])
                self.assertEqual(c["score_completeness"], "unavailable")
        self.assertEqual(comp_counts, {"complete": 4473, "partial": 34, "unavailable": 245})
        self.assertEqual(
            data["coverage_diagnostics"]["score_completeness_counts"],
            {"complete": 4473, "partial": 34, "unavailable": 245},
        )

        print(
            f"[PERF] accessibility grid-scores 4752 cells: cold={cold_ms:.1f}ms "
            f"warm={warm_ms:.1f}ms payload={len(r_cold.content)/1024:.1f}KB"
        )

    def test_missing_or_corrupt_deployment_asset_fails_closed(self) -> None:
        import shutil
        from app.services.urban_accessibility_store import (
            AccessibilityAssetIntegrityError,
            BengaluruAccessibilityStore,
            DEFAULT_DEPLOYMENT_DIR,
            DEPLOYMENT_PARQUET_FILENAME,
        )

        # 1. Missing directory / manifest -> fail closed
        with tempfile.TemporaryDirectory() as empty_dir:
            with self.assertRaises(AccessibilityAssetIntegrityError):
                BengaluruAccessibilityStore(Path(empty_dir))

        # 2. Tampered Parquet -> SHA-256 mismatch -> fail closed
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            shutil.copytree(DEFAULT_DEPLOYMENT_DIR, tmp_path / "acc")
            tampered = tmp_path / "acc" / DEPLOYMENT_PARQUET_FILENAME
            tampered.write_bytes(tampered.read_bytes() + b"CORRUPT")
            with self.assertRaises(AccessibilityAssetIntegrityError) as ctx:
                BengaluruAccessibilityStore(tmp_path / "acc")
            self.assertIn("SHA-256 mismatch", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
