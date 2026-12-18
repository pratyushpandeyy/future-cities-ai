"""Stage 5B Urban Morphology Feature Extraction for Bengaluru H3 r8 cells.

Combines two complementary ODbL-licensed open geospatial sources:
1. Building Footprints: Microsoft Global ML Building Footprints (release 2026-02-03,
   quadkeys 123303301, 123303303, 123303310, 123303312). Selected over OSM buildings
   because satellite-derived ML footprints provide spatially uniform coverage across
   both central BBMP and peri-urban Bengaluru Urban wards, avoiding OSM volunteer
   mapping bias. Building heights are unavailable (`height == -1.0` in India) and
   therefore excluded.
2. Road Network: OpenStreetMap navigable `highway` ways (tiled Overpass extraction
   deduplicated by OSM way/node IDs), providing comprehensive road classes and
   topological road intersections.

Spatial & scientific integrity:
- All areas, lengths, and intersections are computed in metric UTM Zone 43N
  (`EPSG:32643`), never in EPSG:4326 degrees.
- Buildings crossing H3 boundaries have their area apportioned via exact polygon
  intersection (zero double-counting), while building count and full-footprint area
  statistics are assigned to the single cell containing the building's representative
  point (centroid).
- Road segments crossing H3 boundaries are clipped at exact H3 polygon edges via
  `shapely.intersection` (zero length double-counting).
- Intersections are unique OSM node IDs with degree >= 3 in the deduplicated
  navigable road graph.
- Empty cells (`building_count == 0`) have `coverage = 0.0` and `count_density = 0.0`,
  while size statistics (`mean/median/iqr_building_footprint_area_m2`) remain `NaN`
  (never fabricated as 0.0). Cross-checks against WorldCover `built_up_fraction`
  explicitly flag potential mapping gaps (`building_count == 0` & `built_up > 0.15`).
- Temporal caveat: Both sources represent present-day / latest-available (2026) urban
  structure rather than annual 2021-2025 historical snapshots.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import gzip
import json
import os
from pathlib import Path
from typing import Any, Iterable, Sequence

import httpx
import numpy as np
import pandas as pd
from pyproj import Transformer
import shapely
from shapely import STRtree
from shapely.geometry import LineString, Point, Polygon, shape
from shapely.ops import transform as shapely_transform

from app.models.schemas import UrbanGridCell
from app.services.urban_grid import get_urban_grid
from app.services.urban_lst import DEFAULT_LST_CACHE_DIR
from app.services.urban_lst_optical import atomic_write_text
from app.services.urban_lst_terrain import DEFAULT_STAGE4_TERRAIN_ML_DIR

TARGET_METRIC_CRS = "EPSG:32643"

DEFAULT_MORPHOLOGY_CACHE_DIR = (
    Path(__file__).resolve().parents[2] / "data" / "cache" / "morphology" / "bengaluru"
)
DEFAULT_STAGE5B_ML_DIR = DEFAULT_LST_CACHE_DIR / "ml" / "stage5b_morphology"

MS_BUILDINGS_LINKS_URL = (
    "https://minedbuildings.z5.web.core.windows.net/global-buildings/dataset-links.csv"
)
BENGALURU_MS_QUADKEYS: tuple[str, ...] = (
    "123303301",
    "123303303",
    "123303310",
    "123303312",
)

OVERPASS_ENDPOINTS: tuple[str, ...] = (
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass-api.de/api/interpreter",
)

NAVIGABLE_ROAD_CLASSES: frozenset[str] = frozenset(
    {
        "motorway",
        "trunk",
        "primary",
        "secondary",
        "tertiary",
        "unclassified",
        "residential",
        "living_street",
        "service",
        "motorway_link",
        "trunk_link",
        "primary_link",
        "secondary_link",
        "tertiary_link",
        "road",
    },
)

MAJOR_ROAD_CLASSES: frozenset[str] = frozenset(
    {
        "motorway",
        "trunk",
        "primary",
        "secondary",
        "tertiary",
        "motorway_link",
        "trunk_link",
        "primary_link",
        "secondary_link",
        "tertiary_link",
    },
)

MORPHOLOGY_BUILDING_FEATURES: tuple[str, ...] = (
    "building_footprint_coverage_fraction",
    "building_count_density_per_km2",
    "mean_building_footprint_area_m2",
    "median_building_footprint_area_m2",
    "building_area_iqr_m2",
)

MORPHOLOGY_ROAD_FEATURES: tuple[str, ...] = (
    "road_length_density_km_per_km2",
    "major_road_length_density_km_per_km2",
    "intersection_density_per_km2",
)

MORPHOLOGY_ML_FEATURES: tuple[str, ...] = (
    *MORPHOLOGY_BUILDING_FEATURES,
    *MORPHOLOGY_ROAD_FEATURES,
)


def _wgs84_to_utm_transformer() -> Transformer:
    return Transformer.from_crs("EPSG:4326", TARGET_METRIC_CRS, always_xy=True)


def build_h3_metric_polygons(
    cells: Sequence[UrbanGridCell],
) -> tuple[list[str], list[Polygon], np.ndarray]:
    """Project H3 cell polygons from EPSG:4326 to EPSG:32643 and compute exact areas (m^2)."""
    tfm = _wgs84_to_utm_transformer()
    cell_ids: list[str] = []
    polys: list[Polygon] = []
    areas_m2: list[float] = []
    for cell in cells:
        poly_wgs = Polygon(cell.polygon)
        poly_utm = shapely_transform(tfm.transform, poly_wgs)
        if not poly_utm.is_valid:
            poly_utm = shapely.make_valid(poly_utm)
        cell_ids.append(cell.h3_cell_id)
        polys.append(poly_utm)
        areas_m2.append(float(poly_utm.area))
    return cell_ids, polys, np.asarray(areas_m2, dtype=np.float64)


def clean_and_deduplicate_polygons(
    geoms: Iterable[Polygon],
) -> tuple[list[Polygon], dict[str, int]]:
    """Repair invalid geometries, drop empties, and deduplicate exact/near-identical footprints."""
    cleaned: list[Polygon] = []
    seen_keys: set[tuple[int, int, int]] = set()
    invalid_repaired = 0
    dropped_empty = 0
    duplicates_removed = 0

    for g in geoms:
        if g is None or g.is_empty:
            dropped_empty += 1
            continue
        if not g.is_valid:
            g = shapely.make_valid(g)
            invalid_repaired += 1
        if g.is_empty:
            dropped_empty += 1
            continue
        # Extract polygonal components if make_valid returned a GeometryCollection/MultiPolygon
        if g.geom_type == "Polygon":
            parts = [g]
        elif g.geom_type in ("MultiPolygon", "GeometryCollection"):
            parts = [p for p in g.geoms if p.geom_type == "Polygon" and not p.is_empty]
        else:
            dropped_empty += 1
            continue

        for p in parts:
            area = float(p.area)
            if area <= 1.0:  # ignore degenerate <1 m^2 slivers
                dropped_empty += 1
                continue
            rp = p.representative_point()
            # Deduplicate identical footprints at 0.1 m centroid & 0.5 m^2 area tolerance
            key = (int(round(rp.x * 10)), int(round(rp.y * 10)), int(round(area * 2)))
            if key in seen_keys:
                duplicates_removed += 1
                continue
            seen_keys.add(key)
            cleaned.append(p)

    stats = {
        "valid_unique_polygons": len(cleaned),
        "invalid_repaired": invalid_repaired,
        "dropped_empty_or_sliver": dropped_empty,
        "duplicates_removed": duplicates_removed,
    }
    return cleaned, stats


def aggregate_buildings_to_h3_cells(
    cells: Sequence[UrbanGridCell],
    building_polys_utm: Sequence[Polygon],
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """Aggregate metric EPSG:32643 building polygons onto H3 r8 cells without double-counting."""
    cell_ids, h3_polys, cell_areas_m2 = build_h3_metric_polygons(cells)
    cleaned_polys, clean_stats = clean_and_deduplicate_polygons(building_polys_utm)

    tree = STRtree(h3_polys)
    n_cells = len(cell_ids)
    clipped_area_m2 = np.zeros(n_cells, dtype=np.float64)
    assigned_areas: list[list[float]] = [[] for _ in range(n_cells)]
    boundary_crossing_count = 0

    for bpoly in cleaned_polys:
        cand_idxs = tree.query(bpoly, predicate="intersects")
        if len(cand_idxs) == 0:
            continue
        full_area = float(bpoly.area)
        if len(cand_idxs) == 1:
            ci = int(cand_idxs[0])
            # Fast exact check: if fully covered, avoid intersection geometry construction
            if h3_polys[ci].covers(bpoly):
                clipped_area_m2[ci] += full_area
                assigned_areas[ci].append(full_area)
            else:
                inter_area = float(bpoly.intersection(h3_polys[ci]).area)
                if inter_area > 0.0:
                    clipped_area_m2[ci] += inter_area
                    boundary_crossing_count += 1
                    if h3_polys[ci].contains(bpoly.representative_point()):
                        assigned_areas[ci].append(full_area)
        else:
            boundary_crossing_count += 1
            rp = bpoly.representative_point()
            assigned = False
            best_ci = -1
            best_area = 0.0
            for ci_raw in cand_idxs:
                ci = int(ci_raw)
                inter_area = float(bpoly.intersection(h3_polys[ci]).area)
                if inter_area > 0.0:
                    clipped_area_m2[ci] += inter_area
                    if inter_area > best_area:
                        best_area = inter_area
                        best_ci = ci
                    if not assigned and h3_polys[ci].contains(rp):
                        assigned_areas[ci].append(full_area)
                        assigned = True
            if not assigned and best_ci >= 0:
                assigned_areas[best_ci].append(full_area)

    results: dict[str, dict[str, Any]] = {}
    for i, cid in enumerate(cell_ids):
        area_m2 = float(cell_areas_m2[i])
        area_km2 = area_m2 / 1_000_000.0
        b_areas = assigned_areas[i]
        b_cnt = len(b_areas)
        cov = min(1.0, float(clipped_area_m2[i] / area_m2)) if area_m2 > 0 else np.nan
        dens = float(b_cnt / area_km2) if area_km2 > 0 else np.nan

        if b_cnt > 0:
            arr = np.asarray(b_areas, dtype=np.float64)
            mean_a = round(float(np.mean(arr)), 3)
            med_a = round(float(np.median(arr)), 3)
            iqr_a = (
                round(float(np.percentile(arr, 75) - np.percentile(arr, 25)), 3)
                if b_cnt >= 4
                else None
            )
        else:
            mean_a = None
            med_a = None
            iqr_a = None

        results[cid] = {
            "h3_cell_area_km2": round(area_km2, 6),
            "building_count": b_cnt,
            "building_footprint_coverage_fraction": round(cov, 6),
            "building_count_density_per_km2": round(dens, 3),
            "mean_building_footprint_area_m2": mean_a,
            "median_building_footprint_area_m2": med_a,
            "building_area_iqr_m2": iqr_a,
        }

    diag = {
        **clean_stats,
        "boundary_crossing_buildings": boundary_crossing_count,
        "cells_with_buildings": sum(1 for v in results.values() if v["building_count"] > 0),
        "total_cells": n_cells,
    }
    return results, diag


def aggregate_roads_to_h3_cells(
    cells: Sequence[UrbanGridCell],
    road_segments: Sequence[tuple[LineString, str]],
    intersection_points_utm: Sequence[Point],
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """Clip metric EPSG:32643 road LineStrings and count intersections per H3 r8 cell."""
    cell_ids, h3_polys, cell_areas_m2 = build_h3_metric_polygons(cells)
    tree = STRtree(h3_polys)
    n_cells = len(cell_ids)

    total_road_m = np.zeros(n_cells, dtype=np.float64)
    major_road_m = np.zeros(n_cells, dtype=np.float64)
    road_seg_counts = np.zeros(n_cells, dtype=np.int64)
    inter_counts = np.zeros(n_cells, dtype=np.int64)
    crossing_segments = 0

    for line, hw_class in road_segments:
        if line is None or line.is_empty:
            continue
        is_major = hw_class in MAJOR_ROAD_CLASSES
        cand_idxs = tree.query(line, predicate="intersects")
        if len(cand_idxs) == 0:
            continue
        if len(cand_idxs) == 1:
            ci = int(cand_idxs[0])
            if h3_polys[ci].covers(line):
                seg_len = float(line.length)
            else:
                seg_len = float(line.intersection(h3_polys[ci]).length)
                crossing_segments += 1
            if seg_len > 0.0:
                total_road_m[ci] += seg_len
                if is_major:
                    major_road_m[ci] += seg_len
                road_seg_counts[ci] += 1
        else:
            crossing_segments += 1
            for ci_raw in cand_idxs:
                ci = int(ci_raw)
                seg_len = float(line.intersection(h3_polys[ci]).length)
                if seg_len > 0.0:
                    total_road_m[ci] += seg_len
                    if is_major:
                        major_road_m[ci] += seg_len
                    road_seg_counts[ci] += 1

    for pt in intersection_points_utm:
        if pt is None or pt.is_empty:
            continue
        cand_idxs = tree.query(pt, predicate="within")
        if len(cand_idxs) > 0:
            inter_counts[int(cand_idxs[0])] += 1

    results: dict[str, dict[str, Any]] = {}
    for i, cid in enumerate(cell_ids):
        area_km2 = float(cell_areas_m2[i]) / 1_000_000.0
        results[cid] = {
            "road_segment_count": int(road_seg_counts[i]),
            "intersection_count": int(inter_counts[i]),
            "road_length_density_km_per_km2": round(float((total_road_m[i] / 1000.0) / area_km2), 4),
            "major_road_length_density_km_per_km2": round(float((major_road_m[i] / 1000.0) / area_km2), 4),
            "intersection_density_per_km2": round(float(inter_counts[i] / area_km2), 4),
        }

    diag = {
        "input_road_segments": len(road_segments),
        "boundary_crossing_segments": crossing_segments,
        "input_intersections": len(intersection_points_utm),
        "cells_with_roads": int((total_road_m > 0).sum()),
        "cells_with_major_roads": int((major_road_m > 0).sum()),
        "cells_with_intersections": int((inter_counts > 0).sum()),
    }
    return results, diag


def discover_ms_building_links(
    quadkeys: Sequence[str] = BENGALURU_MS_QUADKEYS,
    *,
    links_url: str = MS_BUILDINGS_LINKS_URL,
) -> list[dict[str, str]]:
    """Fetch Microsoft Global ML Building Footprints download URLs for target quadkeys."""
    with httpx.Client(timeout=60.0) as client:
        resp = client.get(links_url)
        resp.raise_for_status()

    qk_set = set(quadkeys)
    found: list[dict[str, str]] = []
    for line in resp.text.splitlines()[1:]:
        parts = line.split(",")
        if len(parts) >= 5 and parts[1] in qk_set:
            found.append(
                {
                    "location": parts[0],
                    "quadkey": parts[1],
                    "url": parts[2],
                    "size": parts[3],
                    "upload_date": parts[4],
                },
            )
    found.sort(key=lambda x: x["quadkey"])
    return found


def download_and_load_ms_buildings_utm(
    bbox_wgs84: tuple[float, float, float, float],
    *,
    raw_dir: Path,
    force_download: bool = False,
) -> tuple[list[Polygon], dict[str, Any]]:
    """Download/cache Microsoft Building Footprints quadkeys, filter to bbox, project to UTM."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    min_lon, min_lat, max_lon, max_lat = bbox_wgs84
    links = discover_ms_building_links()
    if len(links) != len(BENGALURU_MS_QUADKEYS):
        raise RuntimeError(f"Expected {len(BENGALURU_MS_QUADKEYS)} MS quadkeys, found {len(links)}")

    tfm = _wgs84_to_utm_transformer()
    polys_utm: list[Polygon] = []
    total_scanned = 0
    heights_present = 0
    tile_records: list[dict[str, Any]] = []

    for item in links:
        qk = item["quadkey"]
        local_gz = raw_dir / f"ms_buildings_india_{qk}.geojsonl.gz"
        if force_download or not local_gz.exists():
            tmp_gz = local_gz.with_suffix(".gz.tmp")
            with httpx.Client(timeout=300.0, follow_redirects=True) as client:
                with client.stream("GET", item["url"]) as resp:
                    resp.raise_for_status()
                    with open(tmp_gz, "wb") as f:
                        for chunk in resp.iter_bytes(chunk_size=1024 * 1024):
                            f.write(chunk)
            os.replace(tmp_gz, local_gz)

        in_bbox_tile = 0
        scanned_tile = 0
        with gzip.open(local_gz, "rt", encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                scanned_tile += 1
                obj = json.loads(line)
                geom = obj.get("geometry")
                if not geom or geom.get("type") != "Polygon":
                    continue
                coords = geom.get("coordinates")
                if not coords or not coords[0]:
                    continue
                # Fast bounding-box pre-filter on first ring vertex before Shapely construction
                ring = coords[0]
                x0, y0 = ring[0][0], ring[0][1]
                if x0 < min_lon or x0 > max_lon or y0 < min_lat or y0 > max_lat:
                    continue
                props = obj.get("properties") or {}
                if props.get("height", -1) is not None and float(props.get("height", -1)) > 0:
                    heights_present += 1
                xs = [p[0] for p in ring]
                ys = [p[1] for p in ring]
                ux, uy = tfm.transform(xs, ys)
                polys_utm.append(Polygon(zip(ux, uy)))
                in_bbox_tile += 1

        total_scanned += scanned_tile
        tile_records.append(
            {
                "quadkey": qk,
                "size": item["size"],
                "upload_date": item["upload_date"],
                "scanned_records": scanned_tile,
                "in_bengaluru_bbox": in_bbox_tile,
            },
        )

    meta = {
        "source": "Microsoft Global ML Building Footprints",
        "license": "ODbL",
        "release_urls": [x["url"] for x in links],
        "upload_dates": sorted({x["upload_date"] for x in links}),
        "total_scanned_records": total_scanned,
        "in_bengaluru_bbox_polygons": len(polys_utm),
        "positive_height_records": heights_present,
        "tiles": tile_records,
    }
    return polys_utm, meta


def fetch_and_load_osm_roads_utm(
    bbox_wgs84: tuple[float, float, float, float],
    *,
    raw_dir: Path,
    force_download: bool = False,
) -> tuple[list[tuple[LineString, str]], list[Point], dict[str, Any]]:
    """Fetch tiled OSM navigable highways over Bengaluru via Overpass, deduplicate, project to UTM."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    min_lon, min_lat, max_lon, max_lat = bbox_wgs84
    mid_lon = (min_lon + max_lon) / 2.0
    mid_lat = (min_lat + max_lat) / 2.0
    sub_boxes = [
        ("sw", min_lat, min_lon, mid_lat, mid_lon),
        ("se", min_lat, mid_lon, mid_lat, max_lon),
        ("nw", mid_lat, min_lon, max_lat, mid_lon),
        ("ne", mid_lat, mid_lon, max_lat, max_lon),
    ]

    hw_regex = "^(" + "|".join(sorted(NAVIGABLE_ROAD_CLASSES)) + ")$"
    nodes: dict[int, tuple[float, float]] = {}
    ways: dict[int, tuple[str, list[int]]] = {}
    osm_timestamps: list[str] = []

    for label, s, w, n, e in sub_boxes:
        tile_path = raw_dir / f"osm_roads_bengaluru_{label}.json"
        if force_download or not tile_path.exists():
            query = (
                f"[out:json][timeout:180];"
                f"(way[\"highway\"~\"{hw_regex}\"]({s:.5f},{w:.5f},{n:.5f},{e:.5f}););"
                f"(._;>;);out body;"
            )
            payload = None
            last_err: Exception | None = None
            headers = {
                "User-Agent": "FutureCitiesAI/1.0 (Bengaluru urban heat research)",
                "Accept": "*/*",
            }
            for endpoint in OVERPASS_ENDPOINTS:
                try:
                    with httpx.Client(timeout=240.0, headers=headers) as client:
                        resp = client.post(endpoint, data={"data": query})
                        resp.raise_for_status()
                        payload = resp.json()
                        break
                except Exception as exc:
                    last_err = exc
                    continue
            if payload is None:
                raise RuntimeError(f"Overpass road fetch failed for tile {label}: {last_err}")
            atomic_write_text(tile_path, json.dumps(payload, separators=(",", ":")))
        else:
            payload = json.loads(tile_path.read_text(encoding="utf-8"))

        ts = payload.get("osm3s", {}).get("timestamp_osm_base")
        if ts:
            osm_timestamps.append(str(ts))

        for el in payload.get("elements", []):
            etype = el.get("type")
            if etype == "node":
                nodes[int(el["id"])] = (float(el["lon"]), float(el["lat"]))
            elif etype == "way":
                hw = str((el.get("tags") or {}).get("highway", ""))
                if hw in NAVIGABLE_ROAD_CLASSES:
                    nds = [int(nid) for nid in el.get("nodes", [])]
                    if len(nds) >= 2:
                        ways[int(el["id"])] = (hw, nds)

    # Compute exact topological node degree across deduplicated navigable road ways
    node_degree: Counter[int] = Counter()
    for _, nds in ways.values():
        for i in range(len(nds) - 1):
            u, v = nds[i], nds[i + 1]
            if u != v:
                node_degree[u] += 1
                node_degree[v] += 1

    tfm = _wgs84_to_utm_transformer()
    road_segments: list[tuple[LineString, str]] = []
    for hw, nds in ways.values():
        coords = [nodes[nid] for nid in nds if nid in nodes]
        if len(coords) < 2:
            continue
        xs = [c[0] for c in coords]
        ys = [c[1] for c in coords]
        ux, uy = tfm.transform(xs, ys)
        road_segments.append((LineString(zip(ux, uy)), hw))

    # Intersections = unique OSM nodes with topological degree >= 3
    inter_pts: list[Point] = []
    for nid, deg in node_degree.items():
        if deg >= 3 and nid in nodes:
            lon, lat = nodes[nid]
            ux, uy = tfm.transform(lon, lat)
            inter_pts.append(Point(ux, uy))

    meta = {
        "source": "OpenStreetMap via Overpass API",
        "license": "ODbL",
        "osm_timestamps": sorted(set(osm_timestamps)),
        "unique_navigable_ways": len(ways),
        "unique_road_nodes": len(nodes),
        "unique_intersections_deg_ge_3": len(inter_pts),
        "navigable_classes": sorted(NAVIGABLE_ROAD_CLASSES),
        "major_classes": sorted(MAJOR_ROAD_CLASSES),
    }
    return road_segments, inter_pts, meta


def extract_bengaluru_morphology_features(
    *,
    h3_resolution: int = 8,
    cache_dir: Path = DEFAULT_MORPHOLOGY_CACHE_DIR,
    stage4_parquet: Path = DEFAULT_STAGE4_TERRAIN_ML_DIR / "bengaluru_lst_ml_dataset_r8_terrain.parquet",
    force: bool = False,
) -> dict[str, Any]:
    """Extract and atomically cache Bengaluru H3 r8 building + road morphology features."""
    cache_dir = Path(cache_dir)
    raw_dir = cache_dir / "raw"
    cache_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = cache_dir / f"bengaluru_morphology_r{h3_resolution}.jsonl"
    manifest_path = cache_dir / f"bengaluru_morphology_r{h3_resolution}_manifest.json"

    if not force and jsonl_path.exists() and manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["skipped_cached"] = True
        return manifest

    grid = get_urban_grid("bengaluru", resolution=h3_resolution)
    cells = grid.cells
    lons = [float(p[0]) for c in cells for p in c.polygon]
    lats = [float(p[1]) for c in cells for p in c.polygon]
    bbox_wgs84 = (min(lons) - 0.01, min(lats) - 0.01, max(lons) + 0.01, max(lats) + 0.01)

    b_polys_utm, ms_meta = download_and_load_ms_buildings_utm(
        bbox_wgs84, raw_dir=raw_dir / "ms_buildings", force_download=force
    )
    b_res, b_diag = aggregate_buildings_to_h3_cells(cells, b_polys_utm)

    r_segs_utm, inter_pts_utm, osm_meta = fetch_and_load_osm_roads_utm(
        bbox_wgs84, raw_dir=raw_dir / "osm_roads", force_download=force
    )
    r_res, r_diag = aggregate_roads_to_h3_cells(cells, r_segs_utm, inter_pts_utm)

    # Cross-check completeness against WorldCover built_up_fraction when available
    wc_built_lookup: dict[str, float] = {}
    if Path(stage4_parquet).exists():
        wc_df = pd.read_parquet(stage4_parquet, columns=["h3_cell_id", "built_up_fraction"]).drop_duplicates("h3_cell_id")
        wc_built_lookup = dict(zip(wc_df["h3_cell_id"].astype(str), wc_df["built_up_fraction"].astype(float)))

    rows: list[dict[str, Any]] = []
    completeness_counts: Counter[str] = Counter()
    for cell in cells:
        cid = cell.h3_cell_id
        br = b_res[cid]
        rr = r_res[cid]
        wc_built = wc_built_lookup.get(cid)
        if br["building_count"] > 0:
            flag = "mapped_buildings_present"
        elif wc_built is not None and wc_built > 0.15:
            flag = "potential_building_gap"
        else:
            flag = "genuinely_unbuilt_or_sparse"
        completeness_counts[flag] += 1

        rows.append(
            {
                "h3_cell_id": cid,
                **br,
                **rr,
                "morphology_completeness_flag": flag,
            },
        )

    jsonl_text = "\n".join(json.dumps(r, separators=(",", ":")) for r in rows) + "\n"
    atomic_write_text(jsonl_path, jsonl_text)

    df_chk = pd.DataFrame(rows)
    feat_summary: dict[str, dict[str, Any]] = {}
    for col in MORPHOLOGY_ML_FEATURES:
        s = df_chk[col].dropna()
        feat_summary[col] = {
            "valid_cells": int(len(s)),
            "missing_cells": int(df_chk[col].isna().sum()),
            "min": round(float(s.min()), 4) if len(s) else None,
            "p05": round(float(s.quantile(0.05)), 4) if len(s) else None,
            "median": round(float(s.median()), 4) if len(s) else None,
            "mean": round(float(s.mean()), 4) if len(s) else None,
            "std": round(float(s.std()), 4) if len(s) else None,
            "p95": round(float(s.quantile(0.95)), 4) if len(s) else None,
            "max": round(float(s.max()), 4) if len(s) else None,
        }

    manifest = {
        "schema_version": "bengaluru_morphology_stage5b_v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "skipped_cached": False,
        "h3_resolution": int(h3_resolution),
        "total_h3_cells": len(rows),
        "metric_crs": TARGET_METRIC_CRS,
        "building_source": ms_meta,
        "building_aggregation": b_diag,
        "road_source": osm_meta,
        "road_aggregation": r_diag,
        "completeness_cross_check": dict(completeness_counts),
        "temporal_caveat": (
            "Building footprints (Microsoft Global ML release 2026-02-03) and OSM roads "
            "(2026 Overpass snapshot) represent present-day / latest-available urban structure, "
            "not annual 2021-2025 historical snapshots."
        ),
        "feature_summary": feat_summary,
        "morphology_jsonl": str(jsonl_path),
    }
    atomic_write_text(manifest_path, json.dumps(manifest, indent=2) + "\n")
    return manifest


def build_stage5b_dataset(
    *,
    stage4_parquet: Path = DEFAULT_STAGE4_TERRAIN_ML_DIR / "bengaluru_lst_ml_dataset_r8_terrain.parquet",
    morphology_jsonl: Path = DEFAULT_MORPHOLOGY_CACHE_DIR / "bengaluru_morphology_r8.jsonl",
    output_dir: Path = DEFAULT_STAGE5B_ML_DIR,
) -> dict[str, Any]:
    """Join static H3 r8 urban morphology features onto Stage 4 Parquet into a separate Stage 5B Parquet."""
    stage4_parquet = Path(stage4_parquet)
    morphology_jsonl = Path(morphology_jsonl)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    if not stage4_parquet.exists():
        raise FileNotFoundError(f"Stage 4 Parquet not found: {stage4_parquet}")
    if not morphology_jsonl.exists():
        raise FileNotFoundError(f"Morphology cache not found: {morphology_jsonl}")

    base_df = pd.read_parquet(stage4_parquet)
    morph_rows = [
        json.loads(line)
        for line in morphology_jsonl.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    morph_df = pd.DataFrame(morph_rows)
    if morph_df["h3_cell_id"].duplicated().any():
        raise ValueError("Duplicate h3_cell_id rows in morphology cache.")

    merged = base_df.merge(morph_df, on="h3_cell_id", how="left", validate="many_to_one")
    if len(merged) != len(base_df):
        raise AssertionError(f"Row count mismatch after Stage 5B join: {len(merged)} != {len(base_df)}")
    if merged.duplicated(subset=["scene_id", "h3_cell_id"]).any():
        raise AssertionError("Duplicate (scene_id, h3_cell_id) after Stage 5B join.")

    out_parquet = output_dir / "bengaluru_lst_ml_dataset_r8_stage5b.parquet"
    tmp_parquet = out_parquet.with_suffix(".parquet.tmp")
    merged.to_parquet(tmp_parquet, index=False)
    os.replace(tmp_parquet, out_parquet)

    missing_by_feat = {c: int(merged[c].isna().sum()) for c in MORPHOLOGY_ML_FEATURES}
    manifest = {
        "schema_version": "bengaluru_lst_ml_stage5b_morphology_v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_stage4_parquet": str(stage4_parquet),
        "source_morphology_jsonl": str(morphology_jsonl),
        "total_rows": int(len(merged)),
        "unique_h3_cells": int(merged["h3_cell_id"].nunique()),
        "unique_scenes": int(merged["scene_id"].nunique()),
        "morphology_ml_features": list(MORPHOLOGY_ML_FEATURES),
        "missing_values_by_morphology_feature": missing_by_feat,
        "dataset_parquet": str(out_parquet),
    }
    atomic_write_text(
        output_dir / "stage5b_dataset_manifest.json",
        json.dumps(manifest, indent=2) + "\n",
    )
    return manifest
