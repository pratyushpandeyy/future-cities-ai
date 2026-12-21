"""Stage 3 — Offline Bengaluru Walking-Network Street & Amenity Accessibility Builder.

Builds a directed pedestrian walking graph from OpenStreetMap (combining Stage 5B
cached walkable street ways with freshly harvested pedestrian-only ways), harvests
curated public park and healthcare destinations with entrance/perimeter access points,
computes true directed walking-network shortest-path distances (via reversed-graph
multi-source Dijkstra), and exports a compact SHA-256-verified Parquet deployment asset
for all 4,752 canonical Bengaluru H3 r8 cells.

Never invoked at FastAPI request time; all Overpass requests happen strictly offline.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import networkx as nx
import numpy as np
import pandas as pd
from pyproj import Transformer
from scipy.spatial import cKDTree

from app.services.urban_grid import get_urban_grid, point_in_polygon
from app.services.urban_network import haversine_m, polygon_area_km2


BACKEND_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ACCESSIBILITY_CACHE_DIR = BACKEND_ROOT / "data" / "cache" / "accessibility" / "bengaluru"
DEFAULT_STAGE5B_ROADS_DIR = (
    BACKEND_ROOT / "data" / "cache" / "morphology" / "bengaluru" / "raw" / "osm_roads"
)
DEFAULT_DEPLOYMENT_DIR = BACKEND_ROOT / "data" / "deployment" / "bengaluru_accessibility"
DEPLOYMENT_PARQUET_FILENAME = "bengaluru_accessibility_r8_v1.parquet"
DEPLOYMENT_MANIFEST_FILENAME = "manifest.json"

METHODOLOGY_VERSION = "bengaluru_accessibility_v1"
DEFAULT_SNAP_THRESHOLD_M = 500.0
PARK_WALK_CAP_M = 2_000.0
HOSPITAL_WALK_CAP_M = 5_000.0

OVERPASS_ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]

# Bengaluru Urban canonical bounding box split into 4 quadrants (matching Stage 5B)
BENGALURU_QUADRANTS: dict[str, tuple[float, float, float, float]] = {
    "sw": (12.68, 77.22, 12.99, 77.58),
    "se": (12.68, 77.56, 12.99, 77.93),
    "nw": (12.97, 77.22, 13.31, 77.58),
    "ne": (12.97, 77.56, 13.31, 77.93),
}

WALKABLE_ROAD_HIGHWAYS = {
    "living_street",
    "residential",
    "service",
    "unclassified",
    "tertiary",
    "tertiary_link",
    "secondary",
    "secondary_link",
    "primary",
    "primary_link",
    "road",
}

PEDESTRIAN_ONLY_HIGHWAYS = {
    "footway",
    "path",
    "pedestrian",
    "steps",
    "track",
    "cycleway",
}

ALL_WALKABLE_HIGHWAYS = WALKABLE_ROAD_HIGHWAYS | PEDESTRIAN_ONLY_HIGHWAYS
EXCLUDED_HIGHWAYS = {"motorway", "motorway_link", "trunk", "trunk_link"}

PARK_LEISURE_TAGS = {"park", "garden", "nature_reserve", "playground"}
PARK_LANDUSE_TAGS = {"recreation_ground"}
HEALTHCARE_AMENITY_TAGS = {"hospital", "clinic"}
PRIVATE_ACCESS_VALUES = {"private", "no", "customers"}

_WGS84_TO_UTM43N = Transformer.from_crs("EPSG:4326", "EPSG:32643", always_xy=True)


@dataclass(frozen=True)
class DestinationAccessPoint:
    destination_id: str
    category: str  # "park" | "healthcare"
    subtype: str  # e.g. "park", "garden", "hospital", "clinic"
    latitude: float
    longitude: float
    access_method: str  # "explicit_entrance" | "polygon_perimeter_sample" | "geometric_centroid"


def _clamp(val: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, float(val)))


def _is_valid_lat_lon(lat: Any, lon: Any) -> bool:
    try:
        la = float(lat)
        lo = float(lon)
    except (TypeError, ValueError):
        return False
    return (
        math.isfinite(la)
        and math.isfinite(lo)
        and -90.0 <= la <= 90.0
        and -180.0 <= lo <= 180.0
    )


def _is_way_pedestrian_accessible(tags: dict[str, Any]) -> bool:
    highway = str(tags.get("highway") or "").strip().lower()
    if not highway or highway in EXCLUDED_HIGHWAYS or highway not in ALL_WALKABLE_HIGHWAYS:
        return False
    foot = str(tags.get("foot") or "").strip().lower()
    access = str(tags.get("access") or "").strip().lower()
    if foot in {"no", "private", "use_sidepath"}:
        return False
    if access in PRIVATE_ACCESS_VALUES and foot not in {"yes", "designated", "permissive"}:
        return False
    return True


def _is_public_destination(tags: dict[str, Any]) -> bool:
    access = str(tags.get("access") or "").strip().lower()
    if access in PRIVATE_ACCESS_VALUES:
        return False
    return True


# ---------------------------------------------------------------------------
# Overpass Quadrant Harvesting (Offline Only, Checkpointed)
# ---------------------------------------------------------------------------


def _query_overpass(query: str, *, timeout_s: int = 180, retries: int = 8) -> dict[str, Any]:
    body = urlencode({"data": query}).encode("utf-8")
    last_error: Exception | None = None
    for attempt in range(retries):
        endpoint = OVERPASS_ENDPOINTS[attempt % len(OVERPASS_ENDPOINTS)]
        req = Request(
            endpoint,
            data=body,
            headers={
                "User-Agent": "FutureCitiesAI-Bengaluru-Accessibility-Builder/1.0",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            method="POST",
        )
        try:
            with urlopen(req, timeout=timeout_s) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw)
        except (HTTPError, URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
            last_error = exc
            print(f"  [Overpass retry {attempt + 1}/{retries}] {endpoint} failed: {exc}", flush=True)
            time.sleep(min(12, 2 + attempt * 2))
    raise RuntimeError(f"Overpass query failed after {retries} attempts: {last_error}")


def harvest_pedestrian_ways(
    *,
    cache_dir: Path = DEFAULT_ACCESSIBILITY_CACHE_DIR,
    force: bool = False,
) -> list[Path]:
    """Harvest pedestrian-only OSM ways per Bengaluru quadrant with checkpointing."""
    raw_dir = cache_dir / "raw" / "osm_pedestrian"
    raw_dir.mkdir(parents=True, exist_ok=True)
    files: list[Path] = []

    hw_regex = "^(" + "|".join(sorted(PEDESTRIAN_ONLY_HIGHWAYS)) + ")$"
    for q_name, (south, west, north, east) in BENGALURU_QUADRANTS.items():
        out_path = raw_dir / f"osm_pedestrian_bengaluru_{q_name}.json"
        if out_path.is_file() and out_path.stat().st_size > 100 and not force:
            files.append(out_path)
            continue

        query = f"""
[out:json][timeout:180];
way["highway"~"{hw_regex}"]({south},{west},{north},{east});
out body;
>;
out skel qt;
"""
        data = _query_overpass(query)
        tmp_path = out_path.with_suffix(".json.tmp")
        tmp_path.write_text(json.dumps(data), encoding="utf-8")
        tmp_path.replace(out_path)
        print(f"[HARVEST] {out_path.name}: {len(data.get('elements', []))} elements", flush=True)
        files.append(out_path)
        time.sleep(3.0)

    return files


def harvest_destinations(
    *,
    cache_dir: Path = DEFAULT_ACCESSIBILITY_CACHE_DIR,
    force: bool = False,
) -> list[Path]:
    """Harvest curated public parks, healthcare facilities, and entrance nodes per quadrant."""
    raw_dir = cache_dir / "raw" / "osm_destinations"
    raw_dir.mkdir(parents=True, exist_ok=True)
    files: list[Path] = []

    for q_name, (south, west, north, east) in BENGALURU_QUADRANTS.items():
        out_path = raw_dir / f"osm_destinations_bengaluru_{q_name}.json"
        if out_path.is_file() and out_path.stat().st_size > 100 and not force:
            files.append(out_path)
            continue

        query = f"""
[out:json][timeout:180];
(
  node["leisure"~"^(park|garden|nature_reserve|playground)$"]({south},{west},{north},{east});
  way["leisure"~"^(park|garden|nature_reserve|playground)$"]({south},{west},{north},{east});
  relation["leisure"~"^(park|garden|nature_reserve|playground)$"]({south},{west},{north},{east});
  way["landuse"="recreation_ground"]({south},{west},{north},{east});
  relation["landuse"="recreation_ground"]({south},{west},{north},{east});
  node["amenity"~"^(hospital|clinic)$"]({south},{west},{north},{east});
  way["amenity"~"^(hospital|clinic)$"]({south},{west},{north},{east});
  relation["amenity"~"^(hospital|clinic)$"]({south},{west},{north},{east});
);
(._;>;);
out body;
"""
        data = _query_overpass(query)
        tmp_path = out_path.with_suffix(".json.tmp")
        tmp_path.write_text(json.dumps(data), encoding="utf-8")
        tmp_path.replace(out_path)
        print(f"[HARVEST] {out_path.name}: {len(data.get('elements', []))} elements", flush=True)
        files.append(out_path)
        time.sleep(3.0)

    return files


# ---------------------------------------------------------------------------
# Directed Walking Graph Construction
# ---------------------------------------------------------------------------


def build_directed_walking_graph(
    osm_files: list[Path],
) -> tuple[nx.DiGraph, dict[str, Any]]:
    """Build a deduplicated directed pedestrian graph from OSM Overpass JSON files.

    Normal walkable ways add both (u -> v) and (v -> u). Ways with explicit
    pedestrian one-way tags (`oneway:foot=yes` / `-1`) add only the permitted
    direction of travel.
    """
    nodes_coords: dict[int, tuple[float, float]] = {}
    seen_ways: set[int] = set()
    ways_by_highway: dict[str, int] = {}
    excluded_ways = 0
    oneway_foot_ways = 0
    osm_timestamps: list[str] = []

    graph = nx.DiGraph()

    # Pass 1: collect all valid node coordinates across files
    parsed_ways: list[dict[str, Any]] = []
    for path in osm_files:
        payload = json.loads(path.read_text(encoding="utf-8"))
        ts = payload.get("osm3s", {}).get("timestamp_osm_base")
        if ts:
            osm_timestamps.append(str(ts))
        for el in payload.get("elements", []):
            etype = el.get("type")
            if etype == "node":
                nid = el.get("id")
                lat = el.get("lat")
                lon = el.get("lon")
                if nid is not None and _is_valid_lat_lon(lat, lon):
                    nodes_coords[int(nid)] = (float(lat), float(lon))
            elif etype == "way":
                wid = el.get("id")
                if wid is None or int(wid) in seen_ways:
                    continue
                seen_ways.add(int(wid))
                parsed_ways.append(el)

    # Pass 2: add directed edges for pedestrian-accessible ways
    for way in parsed_ways:
        tags = way.get("tags") or {}
        if not _is_way_pedestrian_accessible(tags):
            excluded_ways += 1
            continue

        hw = str(tags.get("highway", "")).strip().lower()
        ways_by_highway[hw] = ways_by_highway.get(hw, 0) + 1

        oneway_foot = str(tags.get("oneway:foot") or "").strip().lower()
        forward_only = oneway_foot in {"yes", "1", "true"}
        reverse_only = oneway_foot == "-1"
        if forward_only or reverse_only:
            oneway_foot_ways += 1

        node_ids = way.get("nodes") or []
        for idx in range(len(node_ids) - 1):
            u = int(node_ids[idx])
            v = int(node_ids[idx + 1])
            if u == v or u not in nodes_coords or v not in nodes_coords:
                continue
            lat_u, lon_u = nodes_coords[u]
            lat_v, lon_v = nodes_coords[v]
            length_m = haversine_m(lat_u, lon_u, lat_v, lon_v)
            if not math.isfinite(length_m) or length_m <= 0.0:
                continue

            if u not in graph:
                graph.add_node(u, y=lat_u, x=lon_u)
            if v not in graph:
                graph.add_node(v, y=lat_v, x=lon_v)

            if not reverse_only:
                if not graph.has_edge(u, v) or length_m < graph[u][v]["length_m"]:
                    graph.add_edge(u, v, length_m=length_m, highway=hw)
            if not forward_only:
                if not graph.has_edge(v, u) or length_m < graph[v][u]["length_m"]:
                    graph.add_edge(v, u, length_m=length_m, highway=hw)

    meta = {
        "unique_ways_included": sum(ways_by_highway.values()),
        "ways_excluded_non_pedestrian_or_private": excluded_ways,
        "oneway_foot_ways": oneway_foot_ways,
        "ways_by_highway": ways_by_highway,
        "graph_node_count": graph.number_of_nodes(),
        "graph_directed_edge_count": graph.number_of_edges(),
        "osm_timestamps": sorted(set(osm_timestamps)),
    }
    return graph, meta


# ---------------------------------------------------------------------------
# Destination Extraction & Access-Point Resolution
# ---------------------------------------------------------------------------


def extract_destinations_from_osm(
    osm_files: list[Path],
) -> tuple[list[DestinationAccessPoint], dict[str, Any]]:
    """Extract curated public park and healthcare access points from OSM JSON files.

    Access-point precedence for polygon destinations:
      1. Explicit mapped `entrance=*` or public `barrier=gate` nodes on the way.
      2. For large park polygons (diagonal > 150 m, >= 4 vertices), up to 8 evenly
         spaced perimeter vertices (multiple boundary access points).
      3. Geometric centroid for point nodes or small polygons without mapped entrances.
    """
    node_coords: dict[int, tuple[float, float]] = {}
    node_tags: dict[int, dict[str, Any]] = {}
    seen_features: set[tuple[str, int]] = set()
    raw_elements: list[dict[str, Any]] = []
    osm_timestamps: list[str] = []

    for path in osm_files:
        payload = json.loads(path.read_text(encoding="utf-8"))
        ts = payload.get("osm3s", {}).get("timestamp_osm_base")
        if ts:
            osm_timestamps.append(str(ts))
        for el in payload.get("elements", []):
            etype = el.get("type")
            eid = el.get("id")
            if etype == "node" and eid is not None:
                lat, lon = el.get("lat"), el.get("lon")
                if _is_valid_lat_lon(lat, lon):
                    node_coords[int(eid)] = (float(lat), float(lon))
                    if el.get("tags"):
                        node_tags[int(eid)] = el["tags"]
            if etype in {"node", "way"} and eid is not None and el.get("tags"):
                key = (etype, int(eid))
                if key not in seen_features:
                    seen_features.add(key)
                    raw_elements.append(el)

    access_points: list[DestinationAccessPoint] = []
    counts = {
        "parks_total": 0,
        "parks_by_subtype": {},
        "healthcare_total": 0,
        "healthcare_by_subtype": {},
        "excluded_private_or_grass": 0,
        "invalid_geometry_skipped": 0,
        "access_point_methods": {
            "explicit_entrance": 0,
            "polygon_perimeter_sample": 0,
            "geometric_centroid": 0,
        },
        "total_access_points": 0,
        "osm_timestamps": sorted(set(osm_timestamps)),
    }

    for el in raw_elements:
        tags = el.get("tags") or {}
        leisure = str(tags.get("leisure") or "").strip().lower()
        landuse = str(tags.get("landuse") or "").strip().lower()
        amenity = str(tags.get("amenity") or "").strip().lower()

        category: str | None = None
        subtype: str | None = None

        if amenity in HEALTHCARE_AMENITY_TAGS:
            category = "healthcare"
            subtype = amenity
        elif leisure in PARK_LEISURE_TAGS:
            category = "park"
            subtype = leisure
        elif landuse in PARK_LANDUSE_TAGS:
            category = "park"
            subtype = landuse
        elif landuse == "grass":
            counts["excluded_private_or_grass"] += 1
            continue
        else:
            continue

        if not _is_public_destination(tags):
            counts["excluded_private_or_grass"] += 1
            continue

        dest_id = f"{el['type']}/{el['id']}"
        pts: list[tuple[float, float, str]] = []

        if el["type"] == "node":
            lat, lon = el.get("lat"), el.get("lon")
            if not _is_valid_lat_lon(lat, lon):
                counts["invalid_geometry_skipped"] += 1
                continue
            pts.append((float(lat), float(lon), "geometric_centroid"))
        else:
            way_nodes = [int(n) for n in (el.get("nodes") or []) if int(n) in node_coords]
            if not way_nodes:
                counts["invalid_geometry_skipped"] += 1
                continue

            # 1. Explicit mapped entrances on polygon boundary (deduplicated across closing vertex)
            entrances = []
            for nid in dict.fromkeys(way_nodes):
                ntags = node_tags.get(nid, {})
                if (
                    ntags.get("entrance")
                    or str(ntags.get("barrier") or "").lower() == "gate"
                ) and _is_public_destination(ntags):
                    entrances.append(node_coords[nid])

            if entrances:
                for lat, lon in entrances:
                    pts.append((lat, lon, "explicit_entrance"))
            else:
                coords = [node_coords[nid] for nid in way_nodes]
                lats = [c[0] for c in coords]
                lons = [c[1] for c in coords]
                diag_m = haversine_m(min(lats), min(lons), max(lats), max(lons))

                # 2. Multiple boundary access points for large parks (>150 m across)
                if category == "park" and len(coords) >= 4 and diag_m > 150.0:
                    sample_count = min(8, len(coords))
                    step = max(1, len(coords) // sample_count)
                    sampled = coords[::step][:8]
                    for lat, lon in sampled:
                        pts.append((lat, lon, "polygon_perimeter_sample"))
                else:
                    # 3. Documented centroid fallback for small polygons
                    pts.append(
                        (
                            sum(lats) / len(lats),
                            sum(lons) / len(lons),
                            "geometric_centroid",
                        )
                    )

        if category == "park":
            counts["parks_total"] += 1
            counts["parks_by_subtype"][subtype] = (
                counts["parks_by_subtype"].get(subtype, 0) + 1
            )
        else:
            counts["healthcare_total"] += 1
            counts["healthcare_by_subtype"][subtype] = (
                counts["healthcare_by_subtype"].get(subtype, 0) + 1
            )

        for lat, lon, method in pts:
            access_points.append(
                DestinationAccessPoint(
                    destination_id=dest_id,
                    category=category,
                    subtype=subtype,
                    latitude=lat,
                    longitude=lon,
                    access_method=method,
                )
            )
            counts["access_point_methods"][method] += 1

    counts["total_access_points"] = len(access_points)
    return access_points, counts


# ---------------------------------------------------------------------------
# Directed Shortest-Path Calculation & Scoring (Testable on Synthetic Graphs)
# ---------------------------------------------------------------------------


def _project_lat_lon_to_meters(
    lats: np.ndarray,
    lons: np.ndarray,
) -> np.ndarray:
    xs, ys = _WGS84_TO_UTM43N.transform(lons, lats)
    return np.column_stack([xs, ys])


def compute_connectivity_score(
    *,
    walk_length_m: float,
    cell_area_km2: float,
    node_count: int,
    intersection_count: int,
    dead_end_count: int,
    avg_undirected_degree: float | None,
) -> float | None:
    """Compute 0–100 pedestrian street connectivity score.

    Returns `None` when `node_count == 0` (never treats unmapped cells as 0).
    """
    if node_count <= 0 or cell_area_km2 <= 0.0:
        return None
    walk_density_km_per_km2 = (walk_length_m / 1000.0) / cell_area_km2
    inter_density = intersection_count / cell_area_km2
    dead_end_ratio = dead_end_count / max(1, node_count)

    density_pts = 40.0 * _clamp(walk_density_km_per_km2 / 25.0)
    inter_pts = 35.0 * _clamp(inter_density / 150.0)
    degree_pts = 25.0 * _clamp((avg_undirected_degree or 0.0) / 4.0)
    dead_end_penalty = 15.0 * _clamp(dead_end_ratio)

    return round(_clamp((density_pts + inter_pts + degree_pts - dead_end_penalty) / 100.0) * 100.0, 2)


def compute_accessibility_scores_for_cells(
    *,
    graph: nx.DiGraph,
    cells: list[dict[str, Any]],
    destinations: list[DestinationAccessPoint],
    snap_threshold_m: float = DEFAULT_SNAP_THRESHOLD_M,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Compute exact directed walking-network accessibility for all provided H3 cells.

    Each entry in `cells` must have:
      `h3_cell_id`, `centroid_latitude`, `centroid_longitude`, `polygon` (list of [lon, lat]).

    Directionality guarantee:
      Multi-source Dijkstra runs on `graph.reverse(copy=False)` starting from destination
      nodes so distances represent travel FROM each cell TO the nearest reachable destination.
    """
    if graph.number_of_nodes() == 0:
        rows = [
            {
                "h3_cell_id": c["h3_cell_id"],
                "network_accessibility_score": None,
                "network_connectivity_score": None,
                "nearest_park_walk_m": None,
                "nearest_hospital_walk_m": None,
                "cell_snap_distance_m": None,
                "park_snap_distance_m": None,
                "hospital_snap_distance_m": None,
                "walk_node_count": 0,
                "walk_edge_length_m": 0.0,
                "park_available": False,
                "hospital_available": False,
                "status": "unmapped_network",
                "score_completeness": "unavailable",
            }
            for c in cells
        ]
        return rows, {"snapped_cells": 0, "snapped_park_points": 0, "snapped_hospital_points": 0}

    # Build KDTree over graph nodes in UTM meters
    node_ids = list(graph.nodes())
    node_lats = np.array([float(graph.nodes[n]["y"]) for n in node_ids], dtype=np.float64)
    node_lons = np.array([float(graph.nodes[n]["x"]) for n in node_ids], dtype=np.float64)
    node_xy = _project_lat_lon_to_meters(node_lats, node_lons)
    kdtree = cKDTree(node_xy)

    # Undirected view for street connectivity degree/intersection metrics
    undirected = graph.to_undirected(as_view=False)
    undirected_deg = dict(undirected.degree())

    # Spatial bin nodes & edges for fast per-cell connectivity
    bin_deg = 0.01
    node_bins: dict[tuple[int, int], list[tuple[Any, float, float, int]]] = {}
    for nid, lat, lon in zip(node_ids, node_lats, node_lons):
        key = (math.floor(lon / bin_deg), math.floor(lat / bin_deg))
        node_bins.setdefault(key, []).append((nid, float(lat), float(lon), int(undirected_deg[nid])))

    edge_bins: dict[tuple[int, int], list[tuple[float, float, float]]] = {}
    for u, v, data in undirected.edges(data=True):
        mid_lat = (float(graph.nodes[u]["y"]) + float(graph.nodes[v]["y"])) / 2.0
        mid_lon = (float(graph.nodes[u]["x"]) + float(graph.nodes[v]["x"])) / 2.0
        key = (math.floor(mid_lon / bin_deg), math.floor(mid_lat / bin_deg))
        edge_bins.setdefault(key, []).append((mid_lat, mid_lon, float(data.get("length_m", 0.0))))

    # Snap destination access points to graph nodes (keeping min snap distance per node)
    park_node_snap: dict[Any, float] = {}
    hosp_node_snap: dict[Any, float] = {}
    unsnapped_parks = 0
    unsnapped_hospitals = 0

    if destinations:
        d_lats = np.array([d.latitude for d in destinations], dtype=np.float64)
        d_lons = np.array([d.longitude for d in destinations], dtype=np.float64)
        d_xy = _project_lat_lon_to_meters(d_lats, d_lons)
        d_dists, d_idxs = kdtree.query(d_xy, k=1)

        for dest, dist_m, n_idx in zip(destinations, d_dists, d_idxs):
            if not math.isfinite(dist_m) or float(dist_m) > snap_threshold_m:
                if dest.category == "park":
                    unsnapped_parks += 1
                else:
                    unsnapped_hospitals += 1
                continue
            target_node = node_ids[int(n_idx)]
            d_val = round(float(dist_m), 2)
            if dest.category == "park":
                if target_node not in park_node_snap or d_val < park_node_snap[target_node]:
                    park_node_snap[target_node] = d_val
            elif dest.category == "healthcare":
                if target_node not in hosp_node_snap or d_val < hosp_node_snap[target_node]:
                    hosp_node_snap[target_node] = d_val

    # Multi-source Dijkstra on REVERSED directed graph (cell -> destination direction!)
    reversed_graph = graph.reverse(copy=False)

    park_dist_from_node: dict[Any, float] = {}
    park_target_snap_for_node: dict[Any, float] = {}
    if park_node_snap:
        # Add a virtual super-sink connected with edge weight = dest snap_distance_m
        # on reversed graph so total cost = graph_walk_m + dest_snap_m naturally!
        rev_with_park = reversed_graph.copy()
        super_park = "__SUPER_PARK__"
        for p_node, snap_m in park_node_snap.items():
            rev_with_park.add_edge(super_park, p_node, length_m=snap_m)
        raw_park_dists, raw_park_paths = nx.single_source_dijkstra(
            rev_with_park, super_park, weight="length_m"
        )
        for nid, total_from_dest in raw_park_dists.items():
            if nid == super_park:
                continue
            path = raw_park_paths[nid]
            first_real_node = path[1] if len(path) > 1 else nid
            park_dist_from_node[nid] = float(total_from_dest)
            park_target_snap_for_node[nid] = park_node_snap.get(first_real_node, 0.0)

    hosp_dist_from_node: dict[Any, float] = {}
    hosp_target_snap_for_node: dict[Any, float] = {}
    if hosp_node_snap:
        rev_with_hosp = reversed_graph.copy()
        super_hosp = "__SUPER_HOSPITAL__"
        for h_node, snap_m in hosp_node_snap.items():
            rev_with_hosp.add_edge(super_hosp, h_node, length_m=snap_m)
        raw_hosp_dists, raw_hosp_paths = nx.single_source_dijkstra(
            rev_with_hosp, super_hosp, weight="length_m"
        )
        for nid, total_from_dest in raw_hosp_dists.items():
            if nid == super_hosp:
                continue
            path = raw_hosp_paths[nid]
            first_real_node = path[1] if len(path) > 1 else nid
            hosp_dist_from_node[nid] = float(total_from_dest)
            hosp_target_snap_for_node[nid] = hosp_node_snap.get(first_real_node, 0.0)

    # Snap H3 cell centroids
    c_lats = np.array([float(c["centroid_latitude"]) for c in cells], dtype=np.float64)
    c_lons = np.array([float(c["centroid_longitude"]) for c in cells], dtype=np.float64)
    c_xy = _project_lat_lon_to_meters(c_lats, c_lons)
    c_dists, c_idxs = kdtree.query(c_xy, k=1)

    has_any_dest = bool(park_node_snap or hosp_node_snap)
    rows: list[dict[str, Any]] = []
    status_counts: dict[str, int] = {}

    for cell, c_snap_m, c_nidx in zip(cells, c_dists, c_idxs):
        poly = cell["polygon"]
        lons_p = [p[0] for p in poly]
        lats_p = [p[1] for p in poly]
        w_bin, e_bin = math.floor(min(lons_p) / bin_deg), math.floor(max(lons_p) / bin_deg)
        s_bin, n_bin = math.floor(min(lats_p) / bin_deg), math.floor(max(lats_p) / bin_deg)

        in_nodes = []
        for lb in range(w_bin, e_bin + 1):
            for ab in range(s_bin, n_bin + 1):
                for nid, la, lo, deg in node_bins.get((lb, ab), ()):
                    if point_in_polygon(longitude=lo, latitude=la, polygon=poly):
                        in_nodes.append(deg)

        walk_len_m = 0.0
        for lb in range(w_bin, e_bin + 1):
            for ab in range(s_bin, n_bin + 1):
                for mla, mlo, elen in edge_bins.get((lb, ab), ()):
                    if point_in_polygon(longitude=mlo, latitude=mla, polygon=poly):
                        walk_len_m += elen

        node_cnt = len(in_nodes)
        inter_cnt = sum(1 for d in in_nodes if d >= 3)
        dead_cnt = sum(1 for d in in_nodes if d <= 1)
        avg_deg = (sum(in_nodes) / node_cnt) if node_cnt > 0 else None
        area_km2 = max(0.001, polygon_area_km2(poly))

        conn_score = compute_connectivity_score(
            walk_length_m=walk_len_m,
            cell_area_km2=area_km2,
            node_count=node_cnt,
            intersection_count=inter_cnt,
            dead_end_count=dead_cnt,
            avg_undirected_degree=avg_deg,
        )

        if not math.isfinite(c_snap_m) or float(c_snap_m) > snap_threshold_m:
            status = "unmapped_network"
            status_counts[status] = status_counts.get(status, 0) + 1
            rows.append(
                {
                    "h3_cell_id": cell["h3_cell_id"],
                    "network_accessibility_score": None,
                    "network_connectivity_score": conn_score,
                    "nearest_park_walk_m": None,
                    "nearest_hospital_walk_m": None,
                    "cell_snap_distance_m": None,
                    "park_snap_distance_m": None,
                    "hospital_snap_distance_m": None,
                    "walk_node_count": node_cnt,
                    "walk_edge_length_m": round(walk_len_m, 1),
                    "park_available": False,
                    "hospital_available": False,
                    "status": status,
                    "score_completeness": "unavailable",
                }
            )
            continue

        snapped_node = node_ids[int(c_nidx)]
        cell_snap = round(float(c_snap_m), 2)

        park_walk_m = (
            round(cell_snap + park_dist_from_node[snapped_node], 1)
            if snapped_node in park_dist_from_node
            else None
        )
        park_snap = (
            round(park_target_snap_for_node[snapped_node], 2)
            if snapped_node in park_target_snap_for_node
            else None
        )

        hosp_walk_m = (
            round(cell_snap + hosp_dist_from_node[snapped_node], 1)
            if snapped_node in hosp_dist_from_node
            else None
        )
        hosp_snap = (
            round(hosp_target_snap_for_node[snapped_node], 2)
            if snapped_node in hosp_target_snap_for_node
            else None
        )

        park_avail = park_walk_m is not None
        hosp_avail = hosp_walk_m is not None

        if not has_any_dest:
            status = "missing_destination_data"
        elif not park_avail and not hosp_avail:
            status = "disconnected"
        else:
            status = "ok"

        # Compute 0-100 accessibility score over available components (never invent missing!)
        w_sum = 0.0
        w_tot = 0.0
        if status == "ok":
            if conn_score is not None:
                w_sum += 0.45 * (conn_score / 100.0)
                w_tot += 0.45
            if hosp_walk_m is not None:
                hosp_prox = 1.0 - _clamp(hosp_walk_m / HOSPITAL_WALK_CAP_M)
                w_sum += 0.35 * hosp_prox
                w_tot += 0.35
            if park_walk_m is not None:
                park_prox = 1.0 - _clamp(park_walk_m / PARK_WALK_CAP_M)
                w_sum += 0.20 * park_prox
                w_tot += 0.20

        acc_score = round(_clamp(w_sum / w_tot) * 100.0, 2) if w_tot > 0.0 else None

        available_component_count = (
            (1 if conn_score is not None else 0)
            + (1 if park_avail else 0)
            + (1 if hosp_avail else 0)
        )
        if status == "ok" and acc_score is not None:
            score_completeness = (
                "complete" if available_component_count == 3 else "partial"
            )
        else:
            score_completeness = "unavailable"

        status_counts[status] = status_counts.get(status, 0) + 1
        rows.append(
            {
                "h3_cell_id": cell["h3_cell_id"],
                "network_accessibility_score": acc_score,
                "network_connectivity_score": conn_score,
                "nearest_park_walk_m": park_walk_m,
                "nearest_hospital_walk_m": hosp_walk_m,
                "cell_snap_distance_m": cell_snap,
                "park_snap_distance_m": park_snap,
                "hospital_snap_distance_m": hosp_snap,
                "walk_node_count": node_cnt,
                "walk_edge_length_m": round(walk_len_m, 1),
                "park_available": park_avail,
                "hospital_available": hosp_avail,
                "status": status,
                "score_completeness": score_completeness,
            }
        )

    completeness_counts = {
        "complete": sum(1 for r in rows if r["score_completeness"] == "complete"),
        "partial": sum(1 for r in rows if r["score_completeness"] == "partial"),
        "unavailable": sum(1 for r in rows if r["score_completeness"] == "unavailable"),
    }
    diagnostics = {
        "snap_threshold_m": snap_threshold_m,
        "snapped_park_nodes": len(park_node_snap),
        "snapped_hospital_nodes": len(hosp_node_snap),
        "unsnapped_park_access_points": unsnapped_parks,
        "unsnapped_hospital_access_points": unsnapped_hospitals,
        "status_counts": status_counts,
        "score_completeness_counts": completeness_counts,
        "valid_accessibility_cells": sum(
            1 for r in rows if r["network_accessibility_score"] is not None
        ),
        "valid_connectivity_cells": sum(
            1 for r in rows if r["network_connectivity_score"] is not None
        ),
        "valid_park_walk_cells": sum(1 for r in rows if r["park_available"]),
        "valid_hospital_walk_cells": sum(1 for r in rows if r["hospital_available"]),
    }
    return rows, diagnostics


# ---------------------------------------------------------------------------
# End-to-End Packaging & SHA-256 Manifest Export
# ---------------------------------------------------------------------------


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def build_and_package_bengaluru_accessibility(
    *,
    cache_dir: Path = DEFAULT_ACCESSIBILITY_CACHE_DIR,
    stage5b_roads_dir: Path = DEFAULT_STAGE5B_ROADS_DIR,
    output_dir: Path = DEFAULT_DEPLOYMENT_DIR,
    snap_threshold_m: float = DEFAULT_SNAP_THRESHOLD_M,
    force_harvest: bool = False,
) -> dict[str, Any]:
    """Run the complete offline harvest, directed-graph calculation, and Parquet export."""
    road_files = sorted(stage5b_roads_dir.glob("osm_roads_bengaluru_*.json"))
    if len(road_files) < 4:
        raise FileNotFoundError(
            f"Expected 4 cached Stage 5B OSM road quadrant files in {stage5b_roads_dir}, "
            f"found {len(road_files)}."
        )

    ped_files = harvest_pedestrian_ways(cache_dir=cache_dir, force=force_harvest)
    dest_files = harvest_destinations(cache_dir=cache_dir, force=force_harvest)

    graph, graph_meta = build_directed_walking_graph([*road_files, *ped_files])
    if graph.number_of_nodes() == 0 or graph.number_of_edges() == 0:
        raise RuntimeError("Constructed Bengaluru walking graph is empty.")

    destinations, dest_meta = extract_destinations_from_osm(dest_files)

    grid = get_urban_grid("bengaluru", resolution=8)
    if not grid.supported or len(grid.cells) != 4752:
        raise RuntimeError(
            f"Expected 4,752 canonical Bengaluru H3 r8 cells, got {len(grid.cells)}."
        )

    cell_dicts = [
        {
            "h3_cell_id": c.h3_cell_id,
            "centroid_latitude": c.centroid_latitude,
            "centroid_longitude": c.centroid_longitude,
            "polygon": c.polygon,
        }
        for c in grid.cells
    ]

    rows, calc_diag = compute_accessibility_scores_for_cells(
        graph=graph,
        cells=cell_dicts,
        destinations=destinations,
        snap_threshold_m=snap_threshold_m,
    )

    df = pd.DataFrame(rows)
    if len(df) != 4752 or df["h3_cell_id"].nunique() != 4752:
        raise RuntimeError(
            f"Integrity failure: expected 4,752 unique H3 r8 rows, got {len(df)} "
            f"({df['h3_cell_id'].nunique()} unique)."
        )

    output_dir.mkdir(parents=True, exist_ok=True)
    parquet_path = output_dir / DEPLOYMENT_PARQUET_FILENAME
    manifest_path = output_dir / DEPLOYMENT_MANIFEST_FILENAME

    tmp_parquet = parquet_path.with_suffix(".parquet.tmp")
    df.to_parquet(tmp_parquet, index=False, compression="snappy")
    tmp_parquet.replace(parquet_path)

    sha256_hex = _sha256_file(parquet_path)
    file_size_bytes = parquet_path.stat().st_size

    manifest: dict[str, Any] = {
        "schema_version": METHODOLOGY_VERSION,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "city": "bengaluru",
        "h3_resolution": 8,
        "expected_cell_count": 4752,
        "actual_cell_count": int(len(df)),
        "distance_method": "walking_network_shortest_path",
        "geographic_provenance": {
            "extraction_bbox": {
                "south_lat": 12.68,
                "north_lat": 13.31,
                "west_lon": 77.22,
                "east_lon": 77.93,
            },
            "extraction_quadrants": {
                k: {
                    "south_lat": v[0],
                    "west_lon": v[1],
                    "north_lat": v[2],
                    "east_lon": v[3],
                }
                for k, v in BENGALURU_QUADRANTS.items()
            },
            "canonical_boundary_reference": "bangalore_urban.geojson",
            "coverage_distinction": (
                "Overpass extraction bounds form a buffered rectangular envelope "
                "(lat 12.68–13.31, lon 77.22–77.93) around Bengaluru Urban so "
                "boundary-crossing walking ways and destinations are captured; final "
                "analytical outputs cover strictly the 4,752 canonical H3 r8 cells "
                "within bangalore_urban.geojson."
            ),
        },
        "asset": {
            "filename": DEPLOYMENT_PARQUET_FILENAME,
            "sha256": sha256_hex,
            "size_bytes": file_size_bytes,
            "columns": list(df.columns),
        },
        "methodology": {
            "version": METHODOLOGY_VERSION,
            "snap_threshold_m": snap_threshold_m,
            "park_walk_cap_m": PARK_WALK_CAP_M,
            "hospital_walk_cap_m": HOSPITAL_WALK_CAP_M,
            "weights": {
                "network_connectivity": 0.45,
                "hospital_walk_proximity": 0.35,
                "park_walk_proximity": 0.20,
            },
            "connectivity_formula": (
                "clamp(40*clamp(walk_km_per_km2/25) + 35*clamp(intersections_per_km2/150) "
                "+ 25*clamp(avg_degree/4) - 15*clamp(dead_end_ratio), 0, 100); None if walk_node_count==0"
            ),
            "accessibility_formula": (
                "100 * weighted_mean over available {0.45*connectivity/100, "
                "0.35*(1-clamp(nearest_hospital_walk_m/5000)), "
                "0.20*(1-clamp(nearest_park_walk_m/2000))}; None if unmapped or disconnected"
            ),
            "directed_routing": (
                "Multi-source Dijkstra on reversed directed walking graph from snapped destination "
                "access points, computing exact travel distance FROM each cell TO nearest destination."
            ),
        },
        "walking_network_provenance": {
            "source": "OpenStreetMap (Stage 5B walkable roads + quadrant-harvested pedestrian ways)",
            "license": "ODbL",
            **graph_meta,
        },
        "destination_provenance": {
            "source": "OpenStreetMap via Overpass API",
            "license": "ODbL",
            "park_tags": sorted(PARK_LEISURE_TAGS | PARK_LANDUSE_TAGS),
            "excluded_park_tags": ["landuse=grass", "access=private", "access=no"],
            "healthcare_tags": sorted(HEALTHCARE_AMENITY_TAGS),
            **dest_meta,
        },
        "coverage_diagnostics": calc_diag,
        "limitations": [
            "OpenStreetMap coverage of informal footpaths, small parks, and private vs. public healthcare facilities is uneven across Bengaluru.",
            "Walking-network proximity does not measure healthcare affordability, bed capacity, emergency readiness, or park quality/safety.",
            "Represents a single 2026 OSM snapshot rather than historical 2021-2025 conditions.",
            "Cells whose centroid cannot snap within 500 m of the mapped walking graph are marked unmapped_network (unavailable), never zero.",
        ],
    }

    tmp_manifest = manifest_path.with_suffix(".json.tmp")
    tmp_manifest.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    tmp_manifest.replace(manifest_path)

    return manifest
