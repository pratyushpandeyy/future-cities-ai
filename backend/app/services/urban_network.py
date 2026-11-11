from __future__ import annotations

import json
import logging
import math
import os
import time
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

from app.models.schemas import UrbanGridCell, UrbanNetworkFeature, UrbanNetworkResponse
from app.services.urban_grid import (
    get_urban_grid,
    is_bengaluru_pilot_location,
    normalize_location,
    point_in_polygon,
    polygon_bbox,
    resolve_bengaluru_boundary,
)

try:
    import osmnx as ox  # type: ignore
except ImportError:  # pragma: no cover - depends on optional local install.
    ox = None

try:
    from shapely.geometry import Polygon  # type: ignore
except ImportError:  # pragma: no cover - depends on optional local install.
    Polygon = None


logger = logging.getLogger(__name__)

BACKEND_ROOT = Path(__file__).resolve().parents[2]
URBAN_NETWORK_CACHE_VERSION = "v1"
DEFAULT_URBAN_NETWORK_CACHE_DIR = BACKEND_ROOT / "data" / "cache" / "urban_network"
DEFAULT_NETWORK_GRID_LIMIT = 300
EARTH_RADIUS_M = 6_371_000


@dataclass(frozen=True)
class NetworkNode:
    node_id: str
    latitude: float
    longitude: float
    degree: int


@dataclass(frozen=True)
class NetworkEdge:
    edge_id: str
    start_node_id: str
    end_node_id: str
    length_m: float
    midpoint_latitude: float
    midpoint_longitude: float


@dataclass(frozen=True)
class UrbanPoi:
    poi_id: str
    latitude: float
    longitude: float
    poi_type: str


@dataclass(frozen=True)
class UrbanNetworkDataset:
    nodes: list[NetworkNode]
    edges: list[NetworkEdge]
    pois: list[UrbanPoi] = field(default_factory=list)
    node_bins: dict[tuple[int, int], list[NetworkNode]] = field(default_factory=dict)
    edge_bins: dict[tuple[int, int], list[NetworkEdge]] = field(default_factory=dict)
    metadata: dict[str, object] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    source: str = "openstreetmap_osmnx"


def get_urban_network(
    location: str,
    resolution: int | None = None,
    limit: int | None = None,
) -> UrbanNetworkResponse:
    """Build urban-network features for supported H3 pilot cities.

    v1 supports Bengaluru only. The OSM graph is retrieved once for the pilot
    boundary and cached; per-cell metrics are calculated from that shared graph.
    """

    started_at = time.perf_counter()
    normalized_location = normalize_location(location)

    if not is_bengaluru_pilot_location(normalized_location):
        return UrbanNetworkResponse(
            location=location,
            supported=False,
            data_quality="unsupported_city",
            warnings=[
                "Urban Network Intelligence v1 is enabled only for the Bengaluru pilot.",
            ],
            message="Global geocoding, boundary lookup, and scenario scoring remain unchanged.",
        )

    grid = get_urban_grid(location, resolution)

    if not grid.supported or not grid.cells:
        return UrbanNetworkResponse(
            location=location,
            supported=True,
            network_source=None,
            graph_metadata={},
            cell_features=[],
            data_quality="grid_unavailable",
            warnings=["Bengaluru H3 grid could not be generated."],
            generation_time_ms=elapsed_ms(started_at),
        )

    dataset = load_bengaluru_network_dataset()

    if not dataset.nodes and not dataset.edges:
        return UrbanNetworkResponse(
            location=location,
            supported=True,
            network_source=dataset.source,
            graph_metadata=dataset.metadata,
            cell_features=[],
            data_quality="network_unavailable",
            warnings=[
                *dataset.warnings,
                "No urban-network measurements were returned because OSM data was unavailable.",
            ],
            generation_time_ms=elapsed_ms(started_at),
            cache_metadata=urban_network_cache_info(),
        )

    selected_cells = grid.cells[: normalize_limit(limit)]
    cell_features = build_cell_network_features(
        cells=selected_cells,
        dataset=dataset,
    )

    return UrbanNetworkResponse(
        location=location,
        supported=True,
        network_source=dataset.source,
        graph_metadata={
            **dataset.metadata,
            "h3_resolution": grid.resolution,
            "h3_cell_count_available": grid.cell_count,
            "h3_cell_count_returned": len(cell_features),
        },
        cell_features=cell_features,
        data_quality="osm_network_features_v1",
        warnings=dataset.warnings,
        generation_time_ms=elapsed_ms(started_at),
        cache_metadata=urban_network_cache_info(),
        message=(
            "Bengaluru network features were calculated from one cached OSM walking "
            "network and reusable POI set, not one request per H3 cell."
        ),
    )


@lru_cache(maxsize=1)
def load_bengaluru_network_dataset() -> UrbanNetworkDataset:
    """Load the Bengaluru walking graph and POIs once, then cache in memory.

    Load precedence:
      1. In-memory @lru_cache dataset (process lifetime)
      2. Versioned persisted GraphML cache on disk
      3. Live OSMnx / Overpass graph build (persisted to GraphML on success)
      4. Graceful network_unavailable dataset
    """

    return build_bengaluru_network_dataset()


def get_urban_network_cache_dir(cache_dir: str | Path | None = None) -> Path:
    configured = cache_dir or os.getenv("URBAN_NETWORK_CACHE_DIR")
    if configured:
        return Path(configured)

    return DEFAULT_URBAN_NETWORK_CACHE_DIR


def get_bengaluru_graphml_cache_path(
    *,
    cache_dir: str | Path | None = None,
    version: str | None = None,
) -> Path:
    resolved_version = version or URBAN_NETWORK_CACHE_VERSION
    return (
        get_urban_network_cache_dir(cache_dir)
        / f"bengaluru_walk_network_{resolved_version}.graphml"
    )


def get_bengaluru_pois_cache_path(
    *,
    cache_dir: str | Path | None = None,
    version: str | None = None,
) -> Path:
    resolved_version = version or URBAN_NETWORK_CACHE_VERSION
    return (
        get_urban_network_cache_dir(cache_dir)
        / f"bengaluru_walk_network_{resolved_version}.pois.json"
    )


def clear_urban_network_cache(*, remove_persisted: bool = False) -> None:
    """Clear the in-memory network cache and optionally delete persisted GraphML files."""

    load_bengaluru_network_dataset.cache_clear()
    if remove_persisted:
        for path in (
            get_bengaluru_graphml_cache_path(),
            get_bengaluru_pois_cache_path(),
        ):
            try:
                if path.exists():
                    path.unlink()
            except OSError as exc:
                logger.warning("Could not remove persisted urban network cache %s: %s", path, exc)


def build_bengaluru_network_dataset() -> UrbanNetworkDataset:
    if ox is None or Polygon is None:
        return UrbanNetworkDataset(
            nodes=[],
            edges=[],
            metadata={"osmnx_available": False},
            warnings=[
                "OSMnx/Shapely is not installed. Run pip install -r requirements.txt to enable OSM network retrieval.",
            ],
        )

    persisted_dataset, persistence_warnings = load_persisted_bengaluru_network_dataset()
    if persisted_dataset is not None:
        return persisted_dataset

    boundary = resolve_bengaluru_boundary()
    polygon = Polygon(boundary.polygon)
    ox.settings.use_cache = True
    ox.settings.log_console = False
    ox.settings.timeout = 180

    try:
        graph = ox.graph_from_polygon(
            polygon,
            network_type="walk",
            simplify=True,
            retain_all=False,
        )
        pois = fetch_bengaluru_pois(polygon)
    except Exception as exc:  # pragma: no cover - live Overpass/network path.
        return UrbanNetworkDataset(
            nodes=[],
            edges=[],
            metadata={
                "osmnx_available": True,
                "boundary_name": boundary.boundary_name,
                "boundary_source": boundary.boundary_source,
                "cache_version": URBAN_NETWORK_CACHE_VERSION,
                "cache_source": "unavailable",
            },
            warnings=[
                *persistence_warnings,
                f"OSM/Overpass network retrieval failed: {exc}",
            ],
        )

    nodes = nodes_from_graph(graph)
    edges = edges_from_graph(graph, nodes)

    if not nodes or not edges:
        return UrbanNetworkDataset(
            nodes=[],
            edges=[],
            metadata={
                "osmnx_available": True,
                "boundary_name": boundary.boundary_name,
                "boundary_source": boundary.boundary_source,
                "cache_version": URBAN_NETWORK_CACHE_VERSION,
                "cache_source": "unavailable",
            },
            warnings=[
                *persistence_warnings,
                "OSM/Overpass returned an empty walking network; persisted GraphML cache was not written.",
            ],
        )

    persisted_ok, save_warnings = persist_bengaluru_network_cache(
        graph=graph,
        pois=pois,
        boundary_name=boundary.boundary_name,
        boundary_source=boundary.boundary_source,
    )
    graphml_path = get_bengaluru_graphml_cache_path()

    return UrbanNetworkDataset(
        nodes=nodes,
        edges=edges,
        pois=pois,
        node_bins=build_point_bins(nodes),
        edge_bins=build_edge_bins(edges),
        metadata={
            "osmnx_available": True,
            "boundary_name": boundary.boundary_name,
            "boundary_source": boundary.boundary_source,
            "raw_graph_node_count": graph.number_of_nodes(),
            "raw_graph_edge_count": graph.number_of_edges(),
            "network_type": "walk",
            "poi_count": len(pois),
            "distance_method": "geodesic",
            "cache_scope": "process_memory_and_persisted_graphml"
            if persisted_ok
            else "process_memory_single_bengaluru_graph",
            "cache_source": "overpass_build_persisted"
            if persisted_ok
            else "overpass_build_unpersisted",
            "cache_version": URBAN_NETWORK_CACHE_VERSION,
            "persisted_graph_path": str(graphml_path),
            "persisted_graph_saved": persisted_ok,
        },
        warnings=[
            *persistence_warnings,
            *save_warnings,
            "Accessibility distances use straight-line geodesic distance in v1, not walking-network distance.",
        ],
    )


def load_persisted_bengaluru_network_dataset(
    *,
    cache_dir: str | Path | None = None,
    version: str | None = None,
) -> tuple[UrbanNetworkDataset | None, list[str]]:
    if ox is None:
        return None, []

    resolved_version = version or URBAN_NETWORK_CACHE_VERSION
    graphml_path = get_bengaluru_graphml_cache_path(
        cache_dir=cache_dir,
        version=resolved_version,
    )
    pois_path = get_bengaluru_pois_cache_path(
        cache_dir=cache_dir,
        version=resolved_version,
    )

    if not graphml_path.exists():
        return None, []

    try:
        if not graphml_path.is_file() or graphml_path.stat().st_size <= 0:
            raise ValueError("Persisted GraphML cache file is empty.")

        graph = ox.load_graphml(filepath=graphml_path)
        graph_meta = getattr(graph, "graph", None)
        if not isinstance(graph_meta, dict):
            graph_meta = {}

        cached_version = graph_meta.get("urban_network_cache_version")
        if cached_version is not None and str(cached_version) != str(resolved_version):
            raise ValueError(
                f"Persisted GraphML cache version '{cached_version}' does not match expected '{resolved_version}'."
            )

        nodes = nodes_from_graph(graph)
        edges = edges_from_graph(graph, nodes)
        if not nodes or not edges:
            raise ValueError("Persisted GraphML cache contained no usable street nodes or edges.")

        pois, poi_warnings = load_persisted_pois(
            pois_path=pois_path,
            graph_meta=graph_meta,
            expected_version=str(resolved_version),
        )
        boundary_name = str(graph_meta.get("boundary_name") or "Bengaluru Urban")
        boundary_source = str(graph_meta.get("boundary_source") or "real_geojson")

        return (
            UrbanNetworkDataset(
                nodes=nodes,
                edges=edges,
                pois=pois,
                node_bins=build_point_bins(nodes),
                edge_bins=build_edge_bins(edges),
                metadata={
                    "osmnx_available": True,
                    "boundary_name": boundary_name,
                    "boundary_source": boundary_source,
                    "raw_graph_node_count": graph.number_of_nodes(),
                    "raw_graph_edge_count": graph.number_of_edges(),
                    "network_type": "walk",
                    "poi_count": len(pois),
                    "distance_method": "geodesic",
                    "cache_scope": "process_memory_and_persisted_graphml",
                    "cache_source": "persisted_graphml",
                    "cache_version": str(resolved_version),
                    "persisted_graph_path": str(graphml_path),
                },
                warnings=[
                    *poi_warnings,
                    "Accessibility distances use straight-line geodesic distance in v1, not walking-network distance.",
                ],
            ),
            [],
        )
    except Exception as exc:
        logger.warning(
            "Ignoring invalid or corrupt Bengaluru GraphML cache at %s: %s",
            graphml_path,
            exc,
        )
        return (
            None,
            [
                f"Persisted Bengaluru GraphML cache could not be loaded ({exc}); attempting fresh OSMnx build.",
            ],
        )


def persist_bengaluru_network_cache(
    *,
    graph: Any,
    pois: list[UrbanPoi],
    boundary_name: str | None = None,
    boundary_source: str | None = None,
    cache_dir: str | Path | None = None,
    version: str | None = None,
) -> tuple[bool, list[str]]:
    if ox is None:
        return False, ["OSMnx is unavailable; GraphML cache could not be persisted."]

    resolved_version = version or URBAN_NETWORK_CACHE_VERSION
    graphml_path = get_bengaluru_graphml_cache_path(
        cache_dir=cache_dir,
        version=resolved_version,
    )
    pois_path = get_bengaluru_pois_cache_path(
        cache_dir=cache_dir,
        version=resolved_version,
    )
    unique_suffix = f"{os.getpid()}.{time.time_ns()}.tmp"
    tmp_graphml_path = graphml_path.with_name(f".{graphml_path.name}.{unique_suffix}")
    tmp_pois_path = pois_path.with_name(f".{pois_path.name}.{unique_suffix}")

    try:
        graphml_path.parent.mkdir(parents=True, exist_ok=True)
        serialized_pois = serialize_pois(pois, version=str(resolved_version))

        graph_meta = getattr(graph, "graph", None)
        if isinstance(graph_meta, dict):
            graph_meta["urban_network_cache_version"] = str(resolved_version)
            if boundary_name:
                graph_meta["boundary_name"] = boundary_name
            if boundary_source:
                graph_meta["boundary_source"] = boundary_source
            graph_meta["bengaluru_pois_json"] = json.dumps(serialized_pois)

        ox.save_graphml(graph, filepath=tmp_graphml_path)
        if not tmp_graphml_path.is_file() or tmp_graphml_path.stat().st_size <= 0:
            raise OSError("Temporary GraphML file was not created or was empty.")

        tmp_pois_path.write_text(json.dumps(serialized_pois, indent=2), encoding="utf-8")
        os.replace(tmp_graphml_path, graphml_path)
        os.replace(tmp_pois_path, pois_path)
        return True, []
    except Exception as exc:
        logger.warning(
            "Failed to persist Bengaluru GraphML cache to %s: %s",
            graphml_path,
            exc,
        )
        return (
            False,
            [f"Bengaluru GraphML cache could not be persisted ({exc})."],
        )
    finally:
        for temp_path in (tmp_graphml_path, tmp_pois_path):
            try:
                if temp_path.exists():
                    temp_path.unlink()
            except OSError:
                pass


def serialize_pois(pois: list[UrbanPoi], *, version: str) -> dict[str, object]:
    return {
        "cache_version": version,
        "pois": [asdict(poi) for poi in pois],
    }


def load_persisted_pois(
    *,
    pois_path: Path,
    graph_meta: dict[str, Any],
    expected_version: str,
) -> tuple[list[UrbanPoi], list[str]]:
    if pois_path.is_file() and pois_path.stat().st_size > 0:
        try:
            payload = json.loads(pois_path.read_text(encoding="utf-8"))
            return parse_pois_payload(payload, expected_version=expected_version), []
        except Exception as exc:
            logger.warning("Ignoring corrupt Bengaluru POI cache at %s: %s", pois_path, exc)

    embedded_json = graph_meta.get("bengaluru_pois_json")
    if isinstance(embedded_json, str) and embedded_json.strip():
        try:
            payload = json.loads(embedded_json)
            return parse_pois_payload(payload, expected_version=expected_version), []
        except Exception as exc:
            logger.warning("Ignoring corrupt embedded GraphML POI metadata: %s", exc)

    return [], []


def parse_pois_payload(payload: Any, *, expected_version: str) -> list[UrbanPoi]:
    if isinstance(payload, dict):
        cached_version = payload.get("cache_version")
        if cached_version is not None and str(cached_version) != expected_version:
            raise ValueError(
                f"POI cache version '{cached_version}' does not match '{expected_version}'."
            )
        items = payload.get("pois", [])
    elif isinstance(payload, list):
        items = payload
    else:
        raise ValueError("Invalid POI cache structure.")

    pois: list[UrbanPoi] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        pois.append(
            UrbanPoi(
                poi_id=str(item["poi_id"]),
                latitude=float(item["latitude"]),
                longitude=float(item["longitude"]),
                poi_type=str(item["poi_type"]),
            ),
        )
    return pois


def fetch_bengaluru_pois(polygon: Any) -> list[UrbanPoi]:
    if ox is None:
        return []

    pois = []

    for poi_type, tags in [
        ("hospital", {"amenity": ["hospital", "clinic"]}),
        ("park", {"leisure": ["park"], "landuse": ["grass", "recreation_ground"]}),
    ]:
        try:
            features = ox.features_from_polygon(polygon, tags)
        except Exception:
            continue

        for index, (_, feature) in enumerate(features.iterrows()):
            latitude, longitude = feature_centroid(feature)

            if latitude is None or longitude is None:
                continue

            pois.append(
                UrbanPoi(
                    poi_id=f"{poi_type}-{index}",
                    latitude=latitude,
                    longitude=longitude,
                    poi_type=poi_type,
                ),
            )

    return pois


def feature_centroid(feature: Any) -> tuple[float | None, float | None]:
    geometry = getattr(feature, "geometry", None)

    if geometry is None or getattr(geometry, "is_empty", False):
        return None, None

    centroid = geometry.centroid
    return float(centroid.y), float(centroid.x)


def nodes_from_graph(graph: Any) -> list[NetworkNode]:
    nodes = []
    degrees = dict(graph.degree())

    for node_id, data in graph.nodes(data=True):
        latitude = data.get("y")
        longitude = data.get("x")

        if latitude is None or longitude is None:
            continue

        nodes.append(
            NetworkNode(
                node_id=str(node_id),
                latitude=float(latitude),
                longitude=float(longitude),
                degree=int(degrees.get(node_id, 0)),
            ),
        )

    return nodes


def edges_from_graph(graph: Any, nodes: list[NetworkNode]) -> list[NetworkEdge]:
    nodes_by_id = {node.node_id: node for node in nodes}
    edges = []
    seen_edges = set()

    for edge_index, edge in enumerate(iter_graph_edges(graph)):
        start_node_id, end_node_id, key, data = edge
        unique_key = tuple(sorted([str(start_node_id), str(end_node_id)]) + [str(key)])

        if unique_key in seen_edges:
            continue

        seen_edges.add(unique_key)
        start_node = nodes_by_id.get(str(start_node_id))
        end_node = nodes_by_id.get(str(end_node_id))

        if not start_node or not end_node:
            continue

        length_m = data.get("length")

        if length_m is None:
            length_m = haversine_m(
                start_node.latitude,
                start_node.longitude,
                end_node.latitude,
                end_node.longitude,
            )

        edges.append(
            NetworkEdge(
                edge_id=f"edge-{edge_index}",
                start_node_id=str(start_node_id),
                end_node_id=str(end_node_id),
                length_m=max(0.0, float(length_m)),
                midpoint_latitude=(start_node.latitude + end_node.latitude) / 2,
                midpoint_longitude=(start_node.longitude + end_node.longitude) / 2,
            ),
        )

    return edges


def iter_graph_edges(graph: Any) -> Iterable[tuple[object, object, object, dict[str, Any]]]:
    try:
        yield from graph.edges(keys=True, data=True)
        return
    except TypeError:
        pass

    for index, (start_node_id, end_node_id, data) in enumerate(graph.edges(data=True)):
        yield start_node_id, end_node_id, index, data


def build_cell_network_features(
    *,
    cells: list[UrbanGridCell],
    dataset: UrbanNetworkDataset,
) -> list[UrbanNetworkFeature]:
    features = []
    node_bins = dataset.node_bins or build_point_bins(dataset.nodes)
    edge_bins = dataset.edge_bins or build_edge_bins(dataset.edges)
    hospitals = [poi for poi in dataset.pois if poi.poi_type == "hospital"]
    parks = [poi for poi in dataset.pois if poi.poi_type == "park"]

    for cell in cells:
        nodes = nodes_in_cell(candidate_nodes_for_cell(node_bins, cell), cell)
        edges = edges_in_cell(candidate_edges_for_cell(edge_bins, cell), cell)
        cell_area_km2 = max(0.001, polygon_area_km2(cell.polygon))
        road_length_m = sum(edge.length_m for edge in edges)
        intersection_count = sum(1 for node in nodes if node.degree >= 3)
        dead_end_count = sum(1 for node in nodes if node.degree <= 1)
        average_node_degree = (
            sum(node.degree for node in nodes) / len(nodes)
            if nodes
            else None
        )

        features.append(
            UrbanNetworkFeature(
                h3_cell_id=cell.h3_cell_id,
                road_length_m=round(road_length_m, 2),
                road_density=round(road_length_m / cell_area_km2, 2),
                node_count=len(nodes),
                edge_count=len(edges),
                intersection_count=intersection_count,
                intersection_density=round(intersection_count / cell_area_km2, 2),
                average_node_degree=round(average_node_degree, 2)
                if average_node_degree is not None
                else None,
                dead_end_count=dead_end_count,
                network_connectivity_score=network_connectivity_score(
                    road_length_m=road_length_m,
                    cell_area_km2=cell_area_km2,
                    intersection_count=intersection_count,
                    dead_end_count=dead_end_count,
                    average_node_degree=average_node_degree,
                ),
                nearest_hospital_distance_m=nearest_poi_distance_m(cell, hospitals),
                nearest_park_distance_m=nearest_poi_distance_m(cell, parks),
                distance_method="geodesic",
            ),
        )

    return features


def nodes_in_cell(nodes: list[NetworkNode], cell: UrbanGridCell) -> list[NetworkNode]:
    return [
        node
        for node in nodes
        if point_in_polygon(
            longitude=node.longitude,
            latitude=node.latitude,
            polygon=cell.polygon,
        )
    ]


def edges_in_cell(edges: list[NetworkEdge], cell: UrbanGridCell) -> list[NetworkEdge]:
    return [
        edge
        for edge in edges
        if point_in_polygon(
            longitude=edge.midpoint_longitude,
            latitude=edge.midpoint_latitude,
            polygon=cell.polygon,
        )
    ]


def build_point_bins(
    nodes: list[NetworkNode],
    bin_size_degrees: float = 0.01,
) -> dict[tuple[int, int], list[NetworkNode]]:
    bins: dict[tuple[int, int], list[NetworkNode]] = {}

    for node in nodes:
        key = spatial_bin_key(
            longitude=node.longitude,
            latitude=node.latitude,
            bin_size_degrees=bin_size_degrees,
        )
        bins.setdefault(key, []).append(node)

    return bins


def build_edge_bins(
    edges: list[NetworkEdge],
    bin_size_degrees: float = 0.01,
) -> dict[tuple[int, int], list[NetworkEdge]]:
    bins: dict[tuple[int, int], list[NetworkEdge]] = {}

    for edge in edges:
        key = spatial_bin_key(
            longitude=edge.midpoint_longitude,
            latitude=edge.midpoint_latitude,
            bin_size_degrees=bin_size_degrees,
        )
        bins.setdefault(key, []).append(edge)

    return bins


def candidate_nodes_for_cell(
    bins: dict[tuple[int, int], list[NetworkNode]],
    cell: UrbanGridCell,
) -> list[NetworkNode]:
    candidates: list[NetworkNode] = []

    for key in bin_keys_for_polygon(cell.polygon):
        candidates.extend(bins.get(key, []))

    return candidates


def candidate_edges_for_cell(
    bins: dict[tuple[int, int], list[NetworkEdge]],
    cell: UrbanGridCell,
) -> list[NetworkEdge]:
    candidates: list[NetworkEdge] = []

    for key in bin_keys_for_polygon(cell.polygon):
        candidates.extend(bins.get(key, []))

    return candidates


def bin_keys_for_polygon(
    polygon: list[list[float]],
    bin_size_degrees: float = 0.01,
) -> list[tuple[int, int]]:
    west, south, east, north = polygon_bbox(polygon)
    west_bin, south_bin = spatial_bin_key(
        longitude=west,
        latitude=south,
        bin_size_degrees=bin_size_degrees,
    )
    east_bin, north_bin = spatial_bin_key(
        longitude=east,
        latitude=north,
        bin_size_degrees=bin_size_degrees,
    )

    return [
        (lon_bin, lat_bin)
        for lon_bin in range(west_bin, east_bin + 1)
        for lat_bin in range(south_bin, north_bin + 1)
    ]


def spatial_bin_key(
    *,
    longitude: float,
    latitude: float,
    bin_size_degrees: float,
) -> tuple[int, int]:
    return (
        math.floor(longitude / bin_size_degrees),
        math.floor(latitude / bin_size_degrees),
    )


def nearest_poi_distance_m(cell: UrbanGridCell, pois: list[UrbanPoi]) -> float | None:
    if not pois:
        return None

    nearest = min(
        haversine_m(
            cell.centroid_latitude,
            cell.centroid_longitude,
            poi.latitude,
            poi.longitude,
        )
        for poi in pois
    )
    return round(nearest, 2)


def network_connectivity_score(
    *,
    road_length_m: float,
    cell_area_km2: float,
    intersection_count: int,
    dead_end_count: int,
    average_node_degree: float | None,
) -> int:
    road_density_component = min(38.0, (road_length_m / cell_area_km2) / 180)
    intersection_component = min(36.0, (intersection_count / cell_area_km2) * 1.8)
    degree_component = min(22.0, (average_node_degree or 0.0) * 6.0)
    dead_end_penalty = min(18.0, dead_end_count * 1.6)
    score = road_density_component + intersection_component + degree_component - dead_end_penalty
    return max(0, min(100, round(score)))


def polygon_area_km2(polygon: list[list[float]]) -> float:
    if len(polygon) < 4:
        return 0.0

    centroid_latitude = sum(point[1] for point in polygon) / len(polygon)
    meters_per_degree_lat = 111_320
    meters_per_degree_lon = 111_320 * math.cos(math.radians(centroid_latitude))
    projected = [
        (point[0] * meters_per_degree_lon, point[1] * meters_per_degree_lat)
        for point in polygon
    ]
    area_m2 = 0.0

    for index, (x1, y1) in enumerate(projected):
        x2, y2 = projected[(index + 1) % len(projected)]
        area_m2 += (x1 * y2) - (x2 * y1)

    return abs(area_m2) / 2 / 1_000_000


def haversine_m(
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
) -> float:
    lat1_rad = math.radians(lat1)
    lat2_rad = math.radians(lat2)
    delta_lat = math.radians(lat2 - lat1)
    delta_lon = math.radians(lon2 - lon1)
    a = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(lat1_rad) * math.cos(lat2_rad) * math.sin(delta_lon / 2) ** 2
    )
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return EARTH_RADIUS_M * c


def normalize_limit(limit: int | None) -> int:
    if limit is None:
        return DEFAULT_NETWORK_GRID_LIMIT

    return max(1, min(2_000, int(limit)))


def elapsed_ms(started_at: float) -> float:
    return round((time.perf_counter() - started_at) * 1000, 2)


def urban_network_cache_info() -> dict[str, object]:
    graph_cache = load_bengaluru_network_dataset.cache_info()
    grid_cache = get_urban_grid("Bengaluru").cache_key
    graphml_path = get_bengaluru_graphml_cache_path()
    pois_path = get_bengaluru_pois_cache_path()
    return {
        "cache_version": URBAN_NETWORK_CACHE_VERSION,
        "serialization_format": "graphml",
        "persisted_graph_path": str(graphml_path),
        "persisted_graph_exists": graphml_path.is_file() and graphml_path.stat().st_size > 0,
        "persisted_pois_path": str(pois_path),
        "persisted_pois_exists": pois_path.is_file() and pois_path.stat().st_size > 0,
        "network_cache_hits": graph_cache.hits,
        "network_cache_misses": graph_cache.misses,
        "network_cache_maxsize": graph_cache.maxsize,
        "network_cache_currsize": graph_cache.currsize,
        "grid_cache_key": grid_cache,
    }
