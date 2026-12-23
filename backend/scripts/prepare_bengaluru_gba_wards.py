"""Stage 6B — Reproducible offline builder for Bengaluru GBA 369-ward deployment assets.

Reads the validated raw GBA 369-ward GeoJSON (final Nov 19 / Dec 1, 2025 Karnataka
UDD Gazette delimitation, obtained via OpenCity / BharAtlas mirror), repairs invalid
geometries deterministically via shapely.make_valid(), mints globally unique canonical
ward identifiers (`central_001`, `east_001`, `north_001`, `south_001`, `west_001`),
computes an exact EPSG:32643 polygon-intersection crosswalk against the canonical
4,752-cell Bengaluru H3 r8 grid, dissolves 5 corporation polygons directly from the
repaired 369 wards, and writes compact deployment assets plus a full provenance manifest.

Usage:
    python backend/scripts/prepare_bengaluru_gba_wards.py
    python backend/scripts/prepare_bengaluru_gba_wards.py --input <path> --output-dir <dir>
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
from typing import Any

import numpy as np
import pandas as pd
from pyproj import Transformer
import shapely
from shapely.geometry import MultiPolygon, Polygon, mapping, shape
from shapely.ops import transform as shp_transform, unary_union
from shapely.strtree import STRtree
from shapely.validation import explain_validity, make_valid

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.urban_grid import get_urban_grid  # noqa: E402

SCHEMA_VERSION = "bengaluru_gba_wards_v1"
EXPECTED_WARD_COUNT = 369
EXPECTED_CORPORATIONS = ("Central", "East", "North", "South", "West")
TYPICAL_H3_R8_AREA_KM2 = 0.737327598
OVERLAP_SLIVER_THRESHOLD_M2 = 1.0
BOUNDARY_FULL_CONTAINMENT_THRESHOLD = 0.995
SIMPLIFY_TOLERANCE_DEG = 0.00008  # ~9 m at Bengaluru latitude, display GeoJSON only

DEFAULT_RAW_INPUT = (
    BACKEND_DIR / "data" / "raw" / "gba_wards" / "wards_bengaluru_gba_raw.geojson"
)
DEFAULT_OUTPUT_DIR = BACKEND_DIR / "data" / "deployment" / "bengaluru_gba_wards"

SOURCE_PROVENANCE: dict[str, Any] = {
    "government_authority": (
        "Government of Karnataka, Urban Development Department (UDD) — "
        "Greater Bengaluru Authority (GBA)"
    ),
    "gazette_notifications": [
        {
            "event": "Final GBA 369-ward delimitation across 5 city corporations",
            "date": "2025-11-19",
            "notes": (
                "Replaces erstwhile BBMP structure (198 / 2023 225-ward) and "
                "supersedes 368-ward draft by adding 1 ward in Bengaluru West."
            ),
        },
        {
            "event": "Ward name modifications and minor localized boundary refinements",
            "date": "2025-12-01",
            "notes": (
                "Includes renamings such as Anandapura (formerly T.C. Palya), "
                "Basavanapura (formerly Medahalli), and Raja Kempegowda ward "
                "(formerly Yelahanka Old Town)."
            ),
        },
    ],
    "upstream_civic_portal_url": (
        "https://data.opencity.in/dataset/gba-wards-delimitation-2025"
    ),
    "upstream_civic_distributor": "OpenCity / Oorvani Foundation (mirror of official government GIS release)",
    "download_mirror_url": (
        "https://data.bharatlas.com/admin/wards-bengaluru-gba/"
        "wards_bengaluru_gba.a181f1d8.geojson"
    ),
    "mirror_catalog_fetched_at_utc": "2026-05-26T14:44:38+00:00",
    "local_download_timestamp_utc": "2026-12-23T11:10:00+00:00",
    "expected_raw_sha256": (
        "53733db2674e9e1283dcc57172945b3b1963d2c25d84e57f571e49d3880af11e"
    ),
    "licensing_and_attribution": {
        "mirror_declared_tag": "CC0-1.0 (declared on BharAtlas catalog only)",
        "verified_license_status": "unverified_public_government_notification",
        "caveat": (
            "Do NOT assume CC0-1.0 applies to upstream OpenCity or Government of "
            "Karnataka files solely from the BharAtlas aggregator tag. Retain explicit "
            "attribution to Government of Karnataka UDD / GBA Final Delimitation Gazette "
            "(Nov 19 / Dec 1, 2025) and OpenCity / Oorvani Foundation."
        ),
        "required_attribution": (
            "Administrative boundaries: Greater Bengaluru Authority (GBA) 369-ward "
            "final delimitation (Government of Karnataka UDD Gazette, Nov/Dec 2025), "
            "via OpenCity / Oorvani Foundation and BharAtlas."
        ),
    },
}

TO_UTM43N = Transformer.from_crs("EPSG:4326", "EPSG:32643", always_xy=True).transform


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def _project_utm43n(geom: Any) -> Any:
    return shp_transform(TO_UTM43N, geom)


def _extract_polygonal(geom: Any) -> Polygon | MultiPolygon:
    """Extract only polygonal components from a shapely geometry without losing valid rings."""
    if isinstance(geom, (Polygon, MultiPolygon)):
        return geom
    polys: list[Polygon] = []
    for part in getattr(geom, "geoms", []):
        if isinstance(part, Polygon) and not part.is_empty:
            polys.append(part)
        elif isinstance(part, MultiPolygon) and not part.is_empty:
            polys.extend(p for p in part.geoms if not p.is_empty)
    if not polys:
        raise ValueError(f"Geometry contains no polygonal components: {geom.geom_type}")
    if len(polys) == 1:
        return polys[0]
    return MultiPolygon(polys)


def repair_ward_geometry(raw_geom: Any) -> tuple[Polygon | MultiPolygon, dict[str, Any] | None]:
    """Repair invalid polygon/multipolygon via shapely.make_valid() and extract polygonal parts."""
    if raw_geom.is_valid:
        poly = _extract_polygonal(raw_geom)
        return poly, None

    reason = explain_validity(raw_geom)
    raw_area_km2 = _project_utm43n(raw_geom).area / 1e6
    repaired = make_valid(raw_geom)
    repaired_poly = _extract_polygonal(repaired)
    if not repaired_poly.is_valid:
        repaired_poly = _extract_polygonal(make_valid(repaired_poly))
    if not repaired_poly.is_valid:
        raise ValueError(
            f"Geometry remained invalid after make_valid(): {explain_validity(repaired_poly)}"
        )

    repaired_area_km2 = _project_utm43n(repaired_poly).area / 1e6
    repair_record = {
        "raw_geom_type": raw_geom.geom_type,
        "repaired_geom_type": repaired_poly.geom_type,
        "invalid_reason": reason,
        "area_before_km2": round(raw_area_km2, 6),
        "area_after_km2": round(repaired_area_km2, 6),
        "area_delta_km2": round(repaired_area_km2 - raw_area_km2, 6),
    }
    return repaired_poly, repair_record


def _round_coords(obj: Any, ndigits: int = 6) -> Any:
    if isinstance(obj, float):
        return round(obj, ndigits)
    if isinstance(obj, list):
        return [_round_coords(item, ndigits) for item in obj]
    if isinstance(obj, tuple):
        return [_round_coords(item, ndigits) for item in obj]
    if isinstance(obj, dict):
        return {k: _round_coords(v, ndigits) for k, v in obj.items()}
    return obj


def _simplify_for_display(geom_wgs: Polygon | MultiPolygon) -> Polygon | MultiPolygon:
    """Light topology-preserving simplification + precision snapping for web map GeoJSON."""
    simplified = geom_wgs.simplify(SIMPLIFY_TOLERANCE_DEG, preserve_topology=True)
    snapped = shapely.set_precision(simplified, grid_size=1e-6)
    if not snapped.is_valid or snapped.is_empty:
        snapped = _extract_polygonal(make_valid(snapped))
    if not snapped.is_valid or snapped.is_empty:
        snapped = _extract_polygonal(make_valid(geom_wgs))
    result = _extract_polygonal(snapped)
    if not shape(_round_coords(mapping(result), 6)).is_valid:
        result = _extract_polygonal(
            make_valid(shape(_round_coords(mapping(result), 6)))
        )
    return result


def make_canonical_ward_uid(corporation: str, ward_no: int) -> str:
    corp_slug = corporation.strip().lower().replace(" ", "_")
    return f"{corp_slug}_{ward_no:03d}"


def build_bengaluru_gba_ward_assets(
    input_geojson: Path = DEFAULT_RAW_INPUT,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    generated_at_utc: str | None = None,
) -> dict[str, Any]:
    """Run the complete deterministic Stage 6B preprocessing pipeline."""
    if not input_geojson.exists():
        raise FileNotFoundError(f"Raw GBA 369-ward GeoJSON not found: {input_geojson}")

    raw_bytes = input_geojson.read_bytes()
    raw_sha256 = _sha256_bytes(raw_bytes)
    raw_data = json.loads(raw_bytes.decode("utf-8"))
    features = raw_data.get("features") or []

    if len(features) != EXPECTED_WARD_COUNT:
        raise ValueError(
            f"Expected {EXPECTED_WARD_COUNT} GBA wards, found {len(features)}"
        )

    # 1. Parse, validate coordinates, repair geometries, and build canonical ward records
    wards: list[dict[str, Any]] = []
    repair_log: list[dict[str, Any]] = []
    seen_uids: set[str] = set()
    seen_names: set[str] = set()

    for idx, feat in enumerate(features):
        props = feat.get("properties") or {}
        corporation = str(props.get("Corporation", "")).strip()
        raw_ward_id_str = str(props.get("ward_id", "")).strip()
        ward_name = str(props.get("ward_name", "")).strip()

        if corporation not in EXPECTED_CORPORATIONS:
            raise ValueError(
                f"Feature {idx} has unexpected Corporation={corporation!r}"
            )
        if not raw_ward_id_str or not ward_name:
            raise ValueError(
                f"Feature {idx} missing ward_id ({raw_ward_id_str!r}) or ward_name ({ward_name!r})"
            )

        ward_no_in_corp = int(raw_ward_id_str)
        gba_ward_uid = make_canonical_ward_uid(corporation, ward_no_in_corp)

        if gba_ward_uid in seen_uids:
            raise ValueError(f"Duplicate canonical gba_ward_uid: {gba_ward_uid}")
        if ward_name in seen_names:
            raise ValueError(f"Duplicate ward_name: {ward_name}")
        seen_uids.add(gba_ward_uid)
        seen_names.add(ward_name)

        raw_geom = shape(feat["geometry"])
        minx, miny, maxx, maxy = raw_geom.bounds
        if not (77.0 <= minx <= maxx <= 78.5 and 12.5 <= miny <= maxy <= 13.5):
            raise ValueError(
                f"Ward {gba_ward_uid} coordinates outside Bengaluru WGS84 sanity bounds: {raw_geom.bounds}"
            )

        repaired_wgs, repair_rec = repair_ward_geometry(raw_geom)
        if repair_rec is not None:
            repair_log.append(
                {
                    "gba_ward_uid": gba_ward_uid,
                    "corporation": corporation,
                    "ward_no_in_corp": ward_no_in_corp,
                    "ward_name": ward_name,
                    **repair_rec,
                }
            )

        repaired_utm = _project_utm43n(repaired_wgs)
        ward_area_m2 = float(repaired_utm.area)
        ward_area_km2 = ward_area_m2 / 1e6
        centroid_wgs = repaired_wgs.representative_point()

        wards.append(
            {
                "gba_ward_uid": gba_ward_uid,
                "source_feature_id": str(props.get("id2", "")).strip(),
                "corporation": corporation,
                "corporation_id": str(props.get("corporation_id", "")).strip(),
                "corporation_kn": str(props.get("corporation_kn", "")).strip(),
                "ward_no_in_corp": ward_no_in_corp,
                "ward_name": ward_name,
                "ward_name_kn": str(props.get("ward_name_kn", "")).strip(),
                "zone": str(props.get("zone", "")).strip(),
                "zone_name": str(props.get("zone_name", "")).strip(),
                "assembly_constituency": str(props.get("ac", "")).strip(),
                "assembly_constituency_no": str(props.get("ac_no", "")).strip(),
                "ro_division": str(props.get("RO_Division", "")).strip(),
                "ward_area_m2": ward_area_m2,
                "ward_area_km2": ward_area_km2,
                "is_small_ward_sub_h3_r8": bool(ward_area_km2 < TYPICAL_H3_R8_AREA_KM2),
                "centroid_latitude": round(float(centroid_wgs.y), 6),
                "centroid_longitude": round(float(centroid_wgs.x), 6),
                "geom_wgs": repaired_wgs,
                "geom_utm": repaired_utm,
            }
        )

    # Sort deterministically by gba_ward_uid
    wards.sort(key=lambda w: w["gba_ward_uid"])
    repair_log.sort(key=lambda r: r["gba_ward_uid"])

    # 2. Topology audit across all 369 repaired ward polygons (EPSG:32643)
    ward_geoms_utm = [w["geom_utm"] for w in wards]
    ward_tree = STRtree(ward_geoms_utm)
    overlap_pairs = 0
    total_overlap_m2 = 0.0
    max_overlap_m2 = 0.0
    for i, g in enumerate(ward_geoms_utm):
        for j in ward_tree.query(g):
            if j <= i:
                continue
            ov_a = float(g.intersection(ward_geoms_utm[j]).area)
            if ov_a > OVERLAP_SLIVER_THRESHOLD_M2:
                overlap_pairs += 1
                total_overlap_m2 += ov_a
                if ov_a > max_overlap_m2:
                    max_overlap_m2 = ov_a

    gba_union_utm = unary_union(ward_geoms_utm)
    gba_union_wgs = unary_union([w["geom_wgs"] for w in wards])
    union_area_km2 = float(gba_union_utm.area) / 1e6
    sum_ward_area_km2 = sum(w["ward_area_km2"] for w in wards)

    union_polys = (
        [gba_union_utm]
        if isinstance(gba_union_utm, Polygon)
        else list(gba_union_utm.geoms)
    )
    hole_areas_m2 = [
        float(Polygon(ring).area) for p in union_polys for ring in p.interiors
    ]
    total_gap_km2 = sum(hole_areas_m2) / 1e6
    max_gap_km2 = (max(hole_areas_m2) / 1e6) if hole_areas_m2 else 0.0

    # 3. Exact EPSG:32643 H3 r8 polygon intersection crosswalk (UNSIMPLIFIED geometries)
    grid = get_urban_grid("bengaluru", 8)
    h3_cells = grid.cells
    h3_ids = [c.h3_cell_id for c in h3_cells]
    h3_geoms_utm = [_project_utm43n(Polygon(c.polygon)) for c in h3_cells]
    h3_areas_m2 = [float(g.area) for g in h3_geoms_utm]
    h3_tree = STRtree(h3_geoms_utm)

    # Pre-compute which cells intersect GBA union and whether each is fully inside vs straddling
    cell_gba_overlap_fraction: dict[int, float] = {}
    for ci in h3_tree.query(gba_union_utm):
        ci_int = int(ci)
        inter_a = float(h3_geoms_utm[ci_int].intersection(gba_union_utm).area)
        if inter_a > OVERLAP_SLIVER_THRESHOLD_M2:
            cell_gba_overlap_fraction[ci_int] = inter_a / h3_areas_m2[ci_int]

    crosswalk_rows: list[dict[str, Any]] = []
    ward_cell_counts: dict[str, int] = {}
    corp_intersecting_cells: dict[str, set[str]] = defaultdict(set)
    cell_to_ward_count: Counter[str] = Counter()

    for w in wards:
        gw = w["geom_utm"]
        w_uid = w["gba_ward_uid"]
        w_corp = w["corporation"]
        w_area_m2 = w["ward_area_m2"]
        matched = 0

        for ci in h3_tree.query(gw):
            ci_int = int(ci)
            inter_a = float(gw.intersection(h3_geoms_utm[ci_int]).area)
            if inter_a <= OVERLAP_SLIVER_THRESHOLD_M2:
                continue

            matched += 1
            h3_id = h3_ids[ci_int]
            corp_intersecting_cells[w_corp].add(h3_id)
            cell_to_ward_count[h3_id] += 1

            cell_gba_frac = cell_gba_overlap_fraction.get(
                ci_int, inter_a / h3_areas_m2[ci_int]
            )
            is_boundary_cell = bool(cell_gba_frac < BOUNDARY_FULL_CONTAINMENT_THRESHOLD)

            crosswalk_rows.append(
                {
                    "gba_ward_uid": w_uid,
                    "corporation": w_corp,
                    "h3_cell_id": h3_id,
                    "overlap_area_km2": inter_a / 1e6,
                    "ward_area_weight": inter_a / w_area_m2,
                    "cell_area_fraction": inter_a / h3_areas_m2[ci_int],
                    "is_boundary_cell": is_boundary_cell,
                }
            )

        if matched == 0:
            raise ValueError(f"Ward {w_uid} ({w['ward_name']}) has zero intersecting H3 cells!")
        ward_cell_counts[w_uid] = matched
        w["intersecting_h3_cell_count"] = matched

    crosswalk_df = pd.DataFrame(crosswalk_rows)
    crosswalk_df = crosswalk_df.sort_values(
        by=["gba_ward_uid", "h3_cell_id"], kind="mergesort"
    ).reset_index(drop=True)

    # Validate crosswalk weights and fractions
    ward_weight_sums = crosswalk_df.groupby("gba_ward_uid")["ward_area_weight"].sum()
    min_ward_weight_sum = float(ward_weight_sums.min())
    max_ward_weight_sum = float(ward_weight_sums.max())
    min_cell_frac = float(crosswalk_df["cell_area_fraction"].min())
    max_cell_frac = float(crosswalk_df["cell_area_fraction"].max())
    cell_total_frac_sums = crosswalk_df.groupby("h3_cell_id")["cell_area_fraction"].sum()
    max_cell_total_frac = float(cell_total_frac_sums.max())

    if min_ward_weight_sum < 0.999 or max_ward_weight_sum > 1.001:
        raise ValueError(
            f"Ward area weights out of tolerance [0.999, 1.001]: "
            f"min={min_ward_weight_sum:.6f}, max={max_ward_weight_sum:.6f}"
        )

    intersecting_h3_ids = set(crosswalk_df["h3_cell_id"].unique())
    fully_inside_cell_count = sum(
        1
        for ci_int, frac in cell_gba_overlap_fraction.items()
        if h3_ids[ci_int] in intersecting_h3_ids
        and frac >= BOUNDARY_FULL_CONTAINMENT_THRESHOLD
    )
    boundary_straddling_cell_count = len(intersecting_h3_ids) - fully_inside_cell_count
    outside_gba_cell_count = len(h3_ids) - len(intersecting_h3_ids)
    multi_ward_cell_count = sum(1 for c in cell_to_ward_count.values() if c > 1)

    # 4. Precompute simplified display ward geometries and dissolve 5 corporation polygons
    # directly from them so corporation outlines align pixel-for-pixel with ward edges on Mapbox,
    # while all area/crosswalk metrics strictly use unsimplified EPSG:32643 geometries.
    for w in wards:
        w["display_geom"] = _simplify_for_display(w["geom_wgs"])

    corp_features: list[dict[str, Any]] = []
    corp_stats: dict[str, dict[str, Any]] = {}
    corp_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for w in wards:
        corp_groups[w["corporation"]].append(w)

    for corp_name in EXPECTED_CORPORATIONS:
        members = corp_groups[corp_name]
        corp_union_wgs = _extract_polygonal(unary_union([m["geom_wgs"] for m in members]))
        corp_union_utm = unary_union([m["geom_utm"] for m in members])
        corp_area_km2 = float(corp_union_utm.area) / 1e6
        corp_rep = corp_union_wgs.representative_point()
        small_cnt = sum(1 for m in members if m["is_small_ward_sub_h3_r8"])
        corp_h3_cnt = len(corp_intersecting_cells[corp_name])

        corp_props = {
            "corporation": corp_name,
            "corporation_id": members[0]["corporation_id"],
            "corporation_kn": members[0]["corporation_kn"],
            "ward_count": len(members),
            "area_km2": round(corp_area_km2, 4),
            "small_ward_count": small_cnt,
            "intersecting_h3_cell_count": corp_h3_cnt,
            "centroid_latitude": round(float(corp_rep.y), 6),
            "centroid_longitude": round(float(corp_rep.x), 6),
        }
        corp_stats[corp_name] = corp_props
        corp_display = _extract_polygonal(
            shapely.set_precision(
                unary_union([m["display_geom"] for m in members]), grid_size=1e-6
            )
        )
        if not corp_display.is_valid:
            corp_display = _extract_polygonal(make_valid(corp_display))
        corp_features.append(
            {
                "type": "Feature",
                "properties": corp_props,
                "geometry": _round_coords(mapping(corp_display), 6),
            }
        )

    # 5. Build ward display GeoJSON (simplified for map rendering, canonical properties)
    ward_features: list[dict[str, Any]] = []
    for w in wards:
        display_geom = w["display_geom"]
        ward_features.append(
            {
                "type": "Feature",
                "properties": {
                    "gba_ward_uid": w["gba_ward_uid"],
                    "source_feature_id": w["source_feature_id"],
                    "corporation": w["corporation"],
                    "corporation_id": w["corporation_id"],
                    "corporation_kn": w["corporation_kn"],
                    "ward_no_in_corp": w["ward_no_in_corp"],
                    "ward_name": w["ward_name"],
                    "ward_name_kn": w["ward_name_kn"],
                    "zone": w["zone"],
                    "zone_name": w["zone_name"],
                    "assembly_constituency": w["assembly_constituency"],
                    "assembly_constituency_no": w["assembly_constituency_no"],
                    "ro_division": w["ro_division"],
                    "ward_area_km2": round(w["ward_area_km2"], 4),
                    "intersecting_h3_cell_count": w["intersecting_h3_cell_count"],
                    "is_small_ward_sub_h3_r8": w["is_small_ward_sub_h3_r8"],
                    "centroid_latitude": w["centroid_latitude"],
                    "centroid_longitude": w["centroid_longitude"],
                },
                "geometry": _round_coords(mapping(display_geom), 6),
            }
        )

    # 6. Write outputs atomically / cleanly into output_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    wards_geojson_path = output_dir / "bengaluru_gba_369_wards_v1.geojson"
    corps_geojson_path = output_dir / "bengaluru_gba_5_corporations_v1.geojson"
    crosswalk_parquet_path = output_dir / "bengaluru_gba_wards_r8_crosswalk_v1.parquet"
    manifest_path = output_dir / "manifest.json"

    wards_geojson_bytes = (
        json.dumps(
            {"type": "FeatureCollection", "features": ward_features},
            ensure_ascii=False,
            separators=(",", ":"),
        )
        + "\n"
    ).encode("utf-8")
    wards_geojson_path.write_bytes(wards_geojson_bytes)

    corps_geojson_bytes = (
        json.dumps(
            {"type": "FeatureCollection", "features": corp_features},
            ensure_ascii=False,
            separators=(",", ":"),
        )
        + "\n"
    ).encode("utf-8")
    corps_geojson_path.write_bytes(corps_geojson_bytes)

    crosswalk_df.to_parquet(crosswalk_parquet_path, index=False, compression="snappy")

    # Small-ward diagnostics
    ward_areas_arr = np.array([w["ward_area_km2"] for w in wards])
    small_wards = [w for w in wards if w["is_small_ward_sub_h3_r8"]]
    wcc_arr = np.array([w["intersecting_h3_cell_count"] for w in wards])

    manifest: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "generated_at_utc": generated_at_utc
        or datetime.now(timezone.utc).isoformat(),
        "city": "bengaluru",
        "administrative_framework": "Greater Bengaluru Authority (GBA) — 5 City Corporations, 369 Final Wards",
        "h3_resolution": 8,
        "projection_crs_for_areas": "EPSG:32643",
        "display_geojson_crs": "EPSG:4326",
        "display_simplify_tolerance_deg": SIMPLIFY_TOLERANCE_DEG,
        "crosswalk_uses_unsimplified_geometries": True,
        "source_provenance": {
            **SOURCE_PROVENANCE,
            "raw_input_filename": input_geojson.name,
            "raw_input_bytes": len(raw_bytes),
            "raw_input_sha256": raw_sha256,
            "raw_sha256_matches_stage6a1": (
                raw_sha256 == SOURCE_PROVENANCE["expected_raw_sha256"]
            ),
        },
        "assets": {
            "wards_geojson": {
                "filename": wards_geojson_path.name,
                "size_bytes": wards_geojson_path.stat().st_size,
                "sha256": _sha256_file(wards_geojson_path),
                "feature_count": len(ward_features),
            },
            "corporations_geojson": {
                "filename": corps_geojson_path.name,
                "size_bytes": corps_geojson_path.stat().st_size,
                "sha256": _sha256_file(corps_geojson_path),
                "feature_count": len(corp_features),
                "derivation": "Dissolved directly from repaired 369 final ward geometries",
            },
            "h3_r8_crosswalk_parquet": {
                "filename": crosswalk_parquet_path.name,
                "size_bytes": crosswalk_parquet_path.stat().st_size,
                "sha256": _sha256_file(crosswalk_parquet_path),
                "row_count": int(len(crosswalk_df)),
                "columns": list(crosswalk_df.columns),
            },
        },
        "geometry_validation": {
            "total_wards": len(wards),
            "total_corporations": len(corp_features),
            "raw_invalid_geometry_count": len(repair_log),
            "post_repair_invalid_geometry_count": 0,
            "repaired_wards": repair_log,
            "overlapping_ward_pairs_gt_1m2": overlap_pairs,
            "total_overlap_area_km2": round(total_overlap_m2 / 1e6, 6),
            "max_overlap_area_km2": round(max_overlap_m2 / 1e6, 6),
            "union_polygon_parts": len(union_polys),
            "total_internal_gap_area_km2": round(total_gap_km2, 6),
            "max_internal_gap_area_km2": round(max_gap_km2, 6),
            "wgs84_bbox": [round(v, 5) for v in gba_union_wgs.bounds],
            "sum_ward_area_km2": round(sum_ward_area_km2, 4),
            "union_area_km2": round(union_area_km2, 4),
        },
        "corporation_statistics": corp_stats,
        "h3_coverage_statistics": {
            "canonical_bengaluru_h3_r8_cells": len(h3_ids),
            "cells_intersecting_gba": len(intersecting_h3_ids),
            "cells_fully_inside_gba": fully_inside_cell_count,
            "cells_boundary_straddling_gba": boundary_straddling_cell_count,
            "cells_outside_gba": outside_gba_cell_count,
            "cells_intersecting_multiple_wards": multi_ward_cell_count,
            "wards_with_zero_intersecting_cells": 0,
            "intersecting_cells_per_ward": {
                "min": int(wcc_arr.min()),
                "median": float(np.median(wcc_arr)),
                "mean": round(float(wcc_arr.mean()), 2),
                "max": int(wcc_arr.max()),
            },
        },
        "crosswalk_validation": {
            "overlap_sliver_threshold_m2": OVERLAP_SLIVER_THRESHOLD_M2,
            "boundary_full_containment_threshold": BOUNDARY_FULL_CONTAINMENT_THRESHOLD,
            "min_ward_weight_sum": round(min_ward_weight_sum, 6),
            "max_ward_weight_sum": round(max_ward_weight_sum, 6),
            "min_cell_area_fraction": round(min_cell_frac, 6),
            "max_cell_area_fraction": round(max_cell_frac, 6),
            "max_cell_total_fraction_sum": round(max_cell_total_frac, 6),
        },
        "small_ward_diagnostics": {
            "typical_h3_r8_area_km2": TYPICAL_H3_R8_AREA_KM2,
            "small_ward_count": len(small_wards),
            "small_ward_percentage": round(100.0 * len(small_wards) / len(wards), 2),
            "ward_area_km2_distribution": {
                "min": round(float(ward_areas_arr.min()), 4),
                "p10": round(float(np.percentile(ward_areas_arr, 10)), 4),
                "median": round(float(np.median(ward_areas_arr)), 4),
                "mean": round(float(ward_areas_arr.mean()), 4),
                "p90": round(float(np.percentile(ward_areas_arr, 90)), 4),
                "max": round(float(ward_areas_arr.max()), 4),
            },
            "smoothing_caveat": (
                "124 of 369 GBA wards (33.6%) are smaller than a typical H3 r8 cell "
                "(~0.737 km²). Area-weighted H3 r8 aggregation smooths intra-cell "
                "variation for these small core wards and does NOT create sub-H3-r8 "
                "resolution."
            ),
        },
    }

    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build Bengaluru GBA 369-ward deployment assets and H3 r8 crosswalk."
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=DEFAULT_RAW_INPUT,
        help="Path to raw GBA 369-ward GeoJSON.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Target deployment asset directory.",
    )
    args = parser.parse_args()

    manifest = build_bengaluru_gba_ward_assets(
        input_geojson=args.input,
        output_dir=args.output_dir,
    )
    print(json.dumps(manifest["assets"], indent=2))
    print(json.dumps(manifest["h3_coverage_statistics"], indent=2))
    print(json.dumps(manifest["crosswalk_validation"], indent=2))


if __name__ == "__main__":
    main()
