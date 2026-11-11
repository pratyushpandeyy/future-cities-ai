import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.services.urban_grid import get_urban_grid
from app.services.urban_network import (
    NetworkEdge,
    NetworkNode,
    URBAN_NETWORK_CACHE_VERSION,
    UrbanNetworkDataset,
    UrbanPoi,
    clear_urban_network_cache,
    get_bengaluru_graphml_cache_path,
    get_bengaluru_pois_cache_path,
    get_urban_network,
    load_bengaluru_network_dataset,
)


class UrbanNetworkTests(unittest.TestCase):
    def setUp(self):
        load_bengaluru_network_dataset.cache_clear()

    def tearDown(self):
        load_bengaluru_network_dataset.cache_clear()

    def test_bengaluru_is_supported_with_mock_network_metrics(self):
        with patch(
            "app.services.urban_network.build_bengaluru_network_dataset",
            return_value=fake_network_dataset(),
        ):
            response = get_urban_network("Whitefield, Bengaluru", resolution=6, limit=8)

        self.assertTrue(response.supported)
        self.assertEqual(response.network_source, "mock_osm")
        self.assertEqual(response.data_quality, "osm_network_features_v1")
        self.assertGreaterEqual(len(response.cell_features), 2)
        self.assertTrue(
            any(feature.road_length_m and feature.road_length_m > 0 for feature in response.cell_features),
        )

    def test_unsupported_city_returns_graceful_response(self):
        response = get_urban_network("Paris", resolution=6, limit=5)

        self.assertFalse(response.supported)
        self.assertEqual(response.cell_features, [])
        self.assertEqual(response.data_quality, "unsupported_city")

    def test_returned_h3_ids_match_urban_grid_ids(self):
        with patch(
            "app.services.urban_network.build_bengaluru_network_dataset",
            return_value=fake_network_dataset(),
        ):
            response = get_urban_network("Bengaluru", resolution=6, limit=6)

        grid = get_urban_grid("Bengaluru", resolution=6)
        expected_ids = [cell.h3_cell_id for cell in grid.cells[:6]]
        returned_ids = [feature.h3_cell_id for feature in response.cell_features]

        self.assertEqual(returned_ids, expected_ids)

    def test_metrics_are_non_negative(self):
        with patch(
            "app.services.urban_network.build_bengaluru_network_dataset",
            return_value=fake_network_dataset(),
        ):
            response = get_urban_network("Koramangala", resolution=6, limit=8)

        for feature in response.cell_features:
            numeric_values = [
                feature.road_length_m,
                feature.road_density,
                feature.node_count,
                feature.edge_count,
                feature.intersection_count,
                feature.intersection_density,
                feature.average_node_degree,
                feature.dead_end_count,
                feature.network_connectivity_score,
                feature.nearest_hospital_distance_m,
                feature.nearest_park_distance_m,
            ]
            self.assertTrue(
                all(value is None or value >= 0 for value in numeric_values),
            )

    def test_network_loader_is_cached_not_called_per_cell(self):
        with patch(
            "app.services.urban_network.build_bengaluru_network_dataset",
            return_value=fake_network_dataset(),
        ) as builder:
            get_urban_network("Bengaluru", resolution=6, limit=4)
            get_urban_network("Whitefield", resolution=6, limit=12)

        self.assertEqual(builder.call_count, 1)

    def test_accessibility_distance_method_is_labelled_geodesic(self):
        with patch(
            "app.services.urban_network.build_bengaluru_network_dataset",
            return_value=fake_network_dataset(),
        ):
            response = get_urban_network("Bengaluru", resolution=6, limit=6)

        self.assertTrue(
            all(feature.distance_method == "geodesic" for feature in response.cell_features),
        )

    def test_api_endpoint_returns_network_response(self):
        with patch(
            "app.services.urban_network.build_bengaluru_network_dataset",
            return_value=fake_network_dataset(),
        ):
            client = TestClient(app)
            response = client.get(
                "/api/urban-network",
                params={"location": "Bengaluru", "h3_resolution": 6, "limit": 5},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["supported"])
        self.assertEqual(len(payload["cell_features"]), 5)
        self.assertEqual(payload["cell_features"][0]["distance_method"], "geodesic")

    def test_first_graph_build_persists_graphml_and_pois_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"URBAN_NETWORK_CACHE_DIR": directory}):
                with patched_osmnx_persistence() as mocks:
                    response = get_urban_network("Bengaluru", resolution=6, limit=4)
                    graphml_path = get_bengaluru_graphml_cache_path()
                    pois_path = get_bengaluru_pois_cache_path()
                    leftover_tmps = list(Path(directory).glob("*.tmp"))

                self.assertTrue(response.supported)
                self.assertEqual(mocks["graph_from_polygon"].call_count, 1)
                self.assertEqual(mocks["save_graphml"].call_count, 1)
                self.assertEqual(mocks["load_graphml"].call_count, 0)
                self.assertTrue(graphml_path.is_file())
                self.assertGreater(graphml_path.stat().st_size, 0)
                self.assertTrue(pois_path.is_file())
                self.assertGreater(pois_path.stat().st_size, 0)
                self.assertEqual(leftover_tmps, [])
                self.assertEqual(
                    response.graph_metadata.get("cache_source"),
                    "overpass_build_persisted",
                )
                self.assertEqual(
                    response.graph_metadata.get("cache_version"),
                    URBAN_NETWORK_CACHE_VERSION,
                )
                self.assertTrue(response.cache_metadata.get("persisted_graph_exists"))

    def test_subsequent_process_restart_loads_persisted_graphml_without_overpass(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"URBAN_NETWORK_CACHE_DIR": directory}):
                with patched_osmnx_persistence() as mocks:
                    first = get_urban_network("Bengaluru", resolution=6, limit=4)
                    self.assertEqual(mocks["graph_from_polygon"].call_count, 1)
                    self.assertEqual(mocks["load_graphml"].call_count, 0)

                    # Simulate backend process restart by clearing in-memory @lru_cache
                    clear_urban_network_cache(remove_persisted=False)

                    second = get_urban_network("Whitefield", resolution=6, limit=4)
                    self.assertEqual(mocks["graph_from_polygon"].call_count, 1)
                    self.assertEqual(mocks["fetch_pois"].call_count, 1)
                    self.assertEqual(mocks["load_graphml"].call_count, 1)

                self.assertEqual(
                    second.graph_metadata.get("cache_source"),
                    "persisted_graphml",
                )
                self.assertEqual(
                    [f.road_length_m for f in first.cell_features],
                    [f.road_length_m for f in second.cell_features],
                )
                self.assertEqual(
                    [f.nearest_hospital_distance_m for f in first.cell_features],
                    [f.nearest_hospital_distance_m for f in second.cell_features],
                )
                self.assertIsNotNone(second.cell_features[0].nearest_hospital_distance_m)
                self.assertIsNotNone(second.cell_features[0].nearest_park_distance_m)

    def test_corrupt_graphml_triggers_rebuild_and_recovers(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"URBAN_NETWORK_CACHE_DIR": directory}):
                graphml_path = get_bengaluru_graphml_cache_path()
                graphml_path.parent.mkdir(parents=True, exist_ok=True)
                graphml_path.write_text("<<<corrupt-graphml-content>>>", encoding="utf-8")

                with patched_osmnx_persistence() as mocks:
                    response = get_urban_network("Bengaluru", resolution=6, limit=4)

                self.assertTrue(response.supported)
                self.assertEqual(response.data_quality, "osm_network_features_v1")
                self.assertEqual(mocks["load_graphml"].call_count, 1)
                self.assertEqual(mocks["graph_from_polygon"].call_count, 1)
                self.assertEqual(mocks["save_graphml"].call_count, 1)
                self.assertTrue(
                    any("Persisted Bengaluru GraphML cache could not be loaded" in w for w in response.warnings),
                )
                self.assertEqual(
                    response.graph_metadata.get("cache_source"),
                    "overpass_build_persisted",
                )

    def test_corrupt_graphml_with_overpass_failure_returns_network_unavailable(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"URBAN_NETWORK_CACHE_DIR": directory}):
                graphml_path = get_bengaluru_graphml_cache_path()
                graphml_path.parent.mkdir(parents=True, exist_ok=True)
                graphml_path.write_text("<<<corrupt-graphml-content>>>", encoding="utf-8")

                with patched_osmnx_persistence(
                    overpass_error=RuntimeError("Overpass gateway timeout"),
                ) as mocks:
                    response = get_urban_network("Bengaluru", resolution=6, limit=4)

                self.assertTrue(response.supported)
                self.assertEqual(response.data_quality, "network_unavailable")
                self.assertEqual(response.cell_features, [])
                self.assertEqual(mocks["load_graphml"].call_count, 1)
                self.assertEqual(mocks["graph_from_polygon"].call_count, 1)
                self.assertTrue(
                    any("Persisted Bengaluru GraphML cache could not be loaded" in w for w in response.warnings),
                )
                self.assertTrue(
                    any("Overpass gateway timeout" in w for w in response.warnings),
                )

    def test_cache_version_invalidates_old_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"URBAN_NETWORK_CACHE_DIR": directory}):
                with patched_osmnx_persistence() as mocks:
                    get_urban_network("Bengaluru", resolution=6, limit=4)
                    v1_path = get_bengaluru_graphml_cache_path(version="v1")
                    self.assertTrue(v1_path.is_file())
                    self.assertEqual(mocks["graph_from_polygon"].call_count, 1)

                    clear_urban_network_cache(remove_persisted=False)

                    with patch("app.services.urban_network.URBAN_NETWORK_CACHE_VERSION", "v2"):
                        response_v2 = get_urban_network("Bengaluru", resolution=6, limit=4)
                        v2_path = get_bengaluru_graphml_cache_path(version="v2")
                        self.assertTrue(v2_path.is_file())

                    self.assertEqual(mocks["graph_from_polygon"].call_count, 2)
                    self.assertEqual(response_v2.graph_metadata.get("cache_version"), "v2")

    def test_failed_graph_build_does_not_create_bogus_graph_file(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"URBAN_NETWORK_CACHE_DIR": directory}):
                with patched_osmnx_persistence(
                    overpass_error=RuntimeError("Overpass unavailable"),
                ) as mocks:
                    response = get_urban_network("Bengaluru", resolution=6, limit=4)
                    graphml_path = get_bengaluru_graphml_cache_path()
                    all_files = list(Path(directory).glob("*"))

                self.assertEqual(response.data_quality, "network_unavailable")
                self.assertEqual(mocks["save_graphml"].call_count, 0)
                self.assertFalse(graphml_path.exists())
                self.assertEqual(all_files, [])


class FakeOsmGraph:
    def __init__(self, nodes_data=None, edges_data=None, graph_meta=None):
        self._nodes = nodes_data or []
        self._edges = edges_data or []
        self.graph = dict(graph_meta or {})

    def nodes(self, data=False):
        if data:
            return [(node_id, attrs) for node_id, attrs, _deg in self._nodes]
        return [node_id for node_id, _attrs, _deg in self._nodes]

    def degree(self):
        return [(node_id, deg) for node_id, _attrs, deg in self._nodes]

    def edges(self, keys=False, data=False):
        if keys and data:
            return list(self._edges)
        if data:
            return [(u, v, attrs) for u, v, _k, attrs in self._edges]
        return [(u, v) for u, v, _k, _attrs in self._edges]

    def number_of_nodes(self):
        return len(self._nodes)

    def number_of_edges(self):
        return len(self._edges)


def build_fake_osm_graph() -> FakeOsmGraph:
    grid = get_urban_grid("Bengaluru", resolution=6)
    first_cell = grid.cells[0]
    second_cell = grid.cells[1]
    nodes_data = [
        (
            "n1",
            {"y": first_cell.centroid_latitude, "x": first_cell.centroid_longitude},
            4,
        ),
        (
            "n2",
            {
                "y": first_cell.centroid_latitude + 0.001,
                "x": first_cell.centroid_longitude + 0.001,
            },
            3,
        ),
        (
            "n3",
            {"y": second_cell.centroid_latitude, "x": second_cell.centroid_longitude},
            1,
        ),
    ]
    edges_data = [
        ("n1", "n2", 0, {"length": 160.0}),
        ("n2", "n3", 0, {"length": 240.0}),
    ]
    return FakeOsmGraph(nodes_data=nodes_data, edges_data=edges_data)


def fake_save_graphml(graph: FakeOsmGraph, filepath=None, **_kwargs) -> None:
    target = Path(filepath)
    payload = {
        "format": "mock_graphml_v1",
        "graph": graph.graph,
        "nodes": graph._nodes,
        "edges": graph._edges,
    }
    target.write_text(json.dumps(payload), encoding="utf-8")


def fake_load_graphml(filepath=None, **_kwargs) -> FakeOsmGraph:
    source = Path(filepath)
    raw = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or raw.get("format") != "mock_graphml_v1":
        raise ValueError("Invalid GraphML payload")
    return FakeOsmGraph(
        nodes_data=[tuple(item) for item in raw["nodes"]],
        edges_data=[tuple(item) for item in raw["edges"]],
        graph_meta=raw.get("graph") or {},
    )


class patched_osmnx_persistence:
    def __init__(self, *, overpass_error: Exception | None = None):
        self.overpass_error = overpass_error
        self._patches = []
        self.mocks = {}

    def __enter__(self):
        dataset = fake_network_dataset()

        def graph_builder(*_args, **_kwargs):
            if self.overpass_error is not None:
                raise self.overpass_error
            return build_fake_osm_graph()

        p_graph = patch(
            "app.services.urban_network.ox.graph_from_polygon",
            side_effect=graph_builder,
        )
        p_save = patch(
            "app.services.urban_network.ox.save_graphml",
            side_effect=fake_save_graphml,
        )
        p_load = patch(
            "app.services.urban_network.ox.load_graphml",
            side_effect=fake_load_graphml,
        )
        p_pois = patch(
            "app.services.urban_network.fetch_bengaluru_pois",
            return_value=dataset.pois,
        )
        self._patches = [p_graph, p_save, p_load, p_pois]
        self.mocks = {
            "graph_from_polygon": p_graph.start(),
            "save_graphml": p_save.start(),
            "load_graphml": p_load.start(),
            "fetch_pois": p_pois.start(),
        }
        return self.mocks

    def __exit__(self, exc_type, exc, tb):
        for active_patch in reversed(self._patches):
            active_patch.stop()


def fake_network_dataset() -> UrbanNetworkDataset:
    grid = get_urban_grid("Bengaluru", resolution=6)
    first_cell = grid.cells[0]
    second_cell = grid.cells[1]

    nodes = [
        NetworkNode(
            node_id="n1",
            latitude=first_cell.centroid_latitude,
            longitude=first_cell.centroid_longitude,
            degree=4,
        ),
        NetworkNode(
            node_id="n2",
            latitude=first_cell.centroid_latitude + 0.001,
            longitude=first_cell.centroid_longitude + 0.001,
            degree=3,
        ),
        NetworkNode(
            node_id="n3",
            latitude=second_cell.centroid_latitude,
            longitude=second_cell.centroid_longitude,
            degree=1,
        ),
    ]
    edges = [
        NetworkEdge(
            edge_id="e1",
            start_node_id="n1",
            end_node_id="n2",
            length_m=160.0,
            midpoint_latitude=(nodes[0].latitude + nodes[1].latitude) / 2,
            midpoint_longitude=(nodes[0].longitude + nodes[1].longitude) / 2,
        ),
        NetworkEdge(
            edge_id="e2",
            start_node_id="n2",
            end_node_id="n3",
            length_m=240.0,
            midpoint_latitude=(nodes[1].latitude + nodes[2].latitude) / 2,
            midpoint_longitude=(nodes[1].longitude + nodes[2].longitude) / 2,
        ),
    ]
    pois = [
        UrbanPoi(
            poi_id="hospital-1",
            latitude=first_cell.centroid_latitude + 0.004,
            longitude=first_cell.centroid_longitude + 0.004,
            poi_type="hospital",
        ),
        UrbanPoi(
            poi_id="park-1",
            latitude=first_cell.centroid_latitude + 0.002,
            longitude=first_cell.centroid_longitude + 0.002,
            poi_type="park",
        ),
    ]

    return UrbanNetworkDataset(
        nodes=nodes,
        edges=edges,
        pois=pois,
        metadata={
            "raw_graph_node_count": len(nodes),
            "raw_graph_edge_count": len(edges),
            "network_type": "walk",
            "distance_method": "geodesic",
        },
        warnings=["mocked OSM network fixture"],
        source="mock_osm",
    )


if __name__ == "__main__":
    unittest.main()
