"""Stage 14.1 — Idempotent PostGIS Loader for Canonical Bengaluru Geometries.

Loads existing validated deployment assets (zero downloads, zero geometry regeneration):
- 369 official GBA wards (bengaluru_gba_369_wards_v1.geojson)
- 1,816 metropolitan administrative units across 4 tiers:
  - 13 municipalities (bengaluru_metro_municipalities_v1.geojson)
  - 191 gram panchayats (bengaluru_metro_gram_panchayats_v1.geojson)
  - 1,600 revenue villages (bengaluru_metro_villages_v1.geojson)
  - 12 taluks (bengaluru_metro_taluks_v1.geojson)
- 4,752 canonical Bengaluru H3 r8 polygons

Idempotent: uses PostgreSQL ON CONFLICT DO UPDATE so reruns produce zero duplicates.
Reports exact record counts, ST_IsValid checks, SRID checks, GiST indexes, and actual DB size.
"""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import h3
import pandas as pd
from shapely.geometry import MultiPolygon, Polygon, shape
from shapely.validation import make_valid
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert as pg_insert

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.db.models import SpatialAdminUnit, SpatialH3Cell  # noqa: E402
from app.db.session import SessionLocal, engine, ensure_postgis_schema  # noqa: E402

DEPLOY_ROOT = BACKEND_ROOT / "data" / "deployment"
GBA_WARDS_GEOJSON = DEPLOY_ROOT / "bengaluru_gba_wards" / "bengaluru_gba_369_wards_v1.geojson"
GBA_CROSSWALK_PARQUET = DEPLOY_ROOT / "bengaluru_gba_wards" / "bengaluru_gba_wards_r8_crosswalk_v1.parquet"
CLIMATE_CROSSWALK_PARQUET = DEPLOY_ROOT / "bengaluru_climate" / "bengaluru_h3_r8_worldclim_crosswalk.parquet"
METRO_ADMIN_DIR = DEPLOY_ROOT / "bengaluru_metro_admin"

METRO_LEVEL_FILES: list[tuple[str, Path, str]] = [
    ("municipality", METRO_ADMIN_DIR / "bengaluru_metro_municipalities_v1.geojson", "Stage 12.4 KGIS Municipalities"),
    ("gram_panchayat", METRO_ADMIN_DIR / "bengaluru_metro_gram_panchayats_v1.geojson", "Stage 12.4 KGIS Gram Panchayats"),
    ("village", METRO_ADMIN_DIR / "bengaluru_metro_villages_v1.geojson", "Stage 12.4 KGIS Revenue Villages"),
    ("taluk", METRO_ADMIN_DIR / "bengaluru_metro_taluks_v1.geojson", "Stage 12.4 KGIS Taluks"),
]


def _to_valid_multipolygon_wkt(geom_dict: dict[str, Any]) -> tuple[str, bool]:
    g = shape(geom_dict)
    repaired = False
    if not g.is_valid:
        g = make_valid(g)
        repaired = True
    if isinstance(g, Polygon):
        mp = MultiPolygon([g])
    elif isinstance(g, MultiPolygon):
        mp = g
    else:
        polys = [p for p in getattr(g, "geoms", []) if isinstance(p, Polygon)]
        if not polys:
            raise ValueError(f"Unsupported non-polygonal geometry type: {g.geom_type}")
        mp = MultiPolygon(polys)
    return (f"SRID=4326;{mp.wkt}", repaired)


def _h3_polygon_wkt(h3_index: str) -> str:
    boundary = h3.cell_to_boundary(h3_index)
    ring = [(lon, lat) for lat, lon in boundary]
    ring.append(ring[0])
    poly = Polygon(ring)
    if not poly.is_valid:
        poly = make_valid(poly)
    return f"SRID=4326;{poly.wkt}"


def load_all_bengaluru_geometries() -> dict[str, Any]:
    t0 = time.perf_counter()
    ensure_postgis_schema()
    assert SessionLocal is not None and engine is not None

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    admin_records: list[dict[str, Any]] = []
    repaired_count = 0

    # 1. GBA 369 wards
    wards_gj = json.loads(GBA_WARDS_GEOJSON.read_text(encoding="utf-8"))
    for feat in wards_gj.get("features", []):
        props = feat.get("properties") or {}
        uid = str(props["gba_ward_uid"])
        wkt, was_repaired = _to_valid_multipolygon_wkt(feat["geometry"])
        if was_repaired:
            repaired_count += 1
        admin_records.append(
            {
                "admin_level": "gba_ward",
                "unit_id": uid,
                "unit_name": str(props.get("ward_name") or uid),
                "corporation": str(props.get("corporation") or "") or None,
                "parent_district": "Bengaluru Urban",
                "parent_taluk": None,
                "parent_block": None,
                "area_km2": float(props["ward_area_km2"]) if props.get("ward_area_km2") is not None else None,
                "source": "Stage 6B OpenCity/BharAtlas GBA 2025 369-Ward Delimitation",
                "properties_json": props,
                "geom": wkt,
                "updated_at": now,
            }
        )

    # 2. Metropolitan administrative units (4 tiers: 1,816 units)
    for level_key, gj_path, source_label in METRO_LEVEL_FILES:
        gj = json.loads(gj_path.read_text(encoding="utf-8"))
        for feat in gj.get("features", []):
            props = feat.get("properties") or {}
            uid = str(props["admin_id"])
            wkt, was_repaired = _to_valid_multipolygon_wkt(feat["geometry"])
            if was_repaired:
                repaired_count += 1
            admin_records.append(
                {
                    "admin_level": level_key,
                    "unit_id": uid,
                    "unit_name": str(props.get("name") or uid),
                    "corporation": None,
                    "parent_district": props.get("parent_district"),
                    "parent_taluk": props.get("parent_taluk"),
                    "parent_block": props.get("parent_block"),
                    "area_km2": float(props["area_km2"]) if props.get("area_km2") is not None else None,
                    "source": source_label,
                    "properties_json": props,
                    "geom": wkt,
                    "updated_at": now,
                }
            )

    # 3. Canonical 4,752 H3 r8 cells
    clim_cw = pd.read_parquet(CLIMATE_CROSSWALK_PARQUET)
    gba_cw = pd.read_parquet(GBA_CROSSWALK_PARQUET)
    id_col = "h3_cell_id" if "h3_cell_id" in clim_cw.columns else "h3_index"
    h3_ids = sorted(clim_cw[id_col].astype(str).unique().tolist())
    gba_h3_set = set(gba_cw["h3_cell_id"].astype(str).unique().tolist())

    h3_records: list[dict[str, Any]] = []
    for hid in h3_ids:
        lat, lon = h3.cell_to_latlng(hid)
        h3_records.append(
            {
                "h3_index": hid,
                "h3_resolution": 8,
                "centroid_latitude": round(float(lat), 6),
                "centroid_longitude": round(float(lon), 6),
                "area_km2": round(float(h3.cell_area(hid, unit="km^2")), 6),
                "is_inside_gba": hid in gba_h3_set,
                "source": "Canonical Bengaluru H3 Resolution-8 Grid (4,752 cells)",
                "geom": _h3_polygon_wkt(hid),
                "updated_at": now,
            }
        )

    # Upsert in batches (idempotent on rerun)
    batch_size = 500
    with SessionLocal() as session:
        for i in range(0, len(admin_records), batch_size):
            batch = admin_records[i : i + batch_size]
            stmt = pg_insert(SpatialAdminUnit).values(batch)
            stmt = stmt.on_conflict_do_update(
                constraint="uq_spatial_admin_level_unit_id",
                set_={
                    "unit_name": stmt.excluded.unit_name,
                    "corporation": stmt.excluded.corporation,
                    "parent_district": stmt.excluded.parent_district,
                    "parent_taluk": stmt.excluded.parent_taluk,
                    "parent_block": stmt.excluded.parent_block,
                    "area_km2": stmt.excluded.area_km2,
                    "source": stmt.excluded.source,
                    "properties_json": stmt.excluded.properties_json,
                    "geom": stmt.excluded.geom,
                    "updated_at": stmt.excluded.updated_at,
                },
            )
            session.execute(stmt)

        for i in range(0, len(h3_records), batch_size):
            batch = h3_records[i : i + batch_size]
            stmt = pg_insert(SpatialH3Cell).values(batch)
            stmt = stmt.on_conflict_do_update(
                index_elements=["h3_index"],
                set_={
                    "centroid_latitude": stmt.excluded.centroid_latitude,
                    "centroid_longitude": stmt.excluded.centroid_longitude,
                    "area_km2": stmt.excluded.area_km2,
                    "is_inside_gba": stmt.excluded.is_inside_gba,
                    "source": stmt.excluded.source,
                    "geom": stmt.excluded.geom,
                    "updated_at": stmt.excluded.updated_at,
                },
            )
            session.execute(stmt)

        session.commit()

    # Run ANALYZE and gather PostGIS verification diagnostics
    with engine.begin() as conn:
        conn.execute(text("ANALYZE spatial_admin_units"))
        conn.execute(text("ANALYZE spatial_h3_cells"))

        level_counts = dict(
            conn.execute(
                text("SELECT admin_level, COUNT(*) FROM spatial_admin_units GROUP BY admin_level ORDER BY admin_level")
            ).fetchall()
        )
        h3_count = int(conn.execute(text("SELECT COUNT(*) FROM spatial_h3_cells")).scalar() or 0)
        h3_gba_count = int(conn.execute(text("SELECT COUNT(*) FROM spatial_h3_cells WHERE is_inside_gba = TRUE")).scalar() or 0)
        invalid_admin = int(conn.execute(text("SELECT COUNT(*) FROM spatial_admin_units WHERE NOT ST_IsValid(geom)")).scalar() or 0)
        invalid_h3 = int(conn.execute(text("SELECT COUNT(*) FROM spatial_h3_cells WHERE NOT ST_IsValid(geom)")).scalar() or 0)
        admin_srids = [r[0] for r in conn.execute(text("SELECT DISTINCT ST_SRID(geom) FROM spatial_admin_units")).fetchall()]
        h3_srids = [r[0] for r in conn.execute(text("SELECT DISTINCT ST_SRID(geom) FROM spatial_h3_cells")).fetchall()]
        gist_indexes = [
            r[0]
            for r in conn.execute(
                text(
                    "SELECT indexname FROM pg_indexes WHERE tablename IN ('spatial_admin_units', 'spatial_h3_cells') "
                    "AND indexdef ILIKE '%USING gist%'"
                )
            ).fetchall()
        ]
        admin_bytes = int(conn.execute(text("SELECT pg_total_relation_size('spatial_admin_units')")).scalar() or 0)
        h3_bytes = int(conn.execute(text("SELECT pg_total_relation_size('spatial_h3_cells')")).scalar() or 0)
        db_bytes = int(conn.execute(text("SELECT pg_database_size(current_database())")).scalar() or 0)

    elapsed = round(time.perf_counter() - t0, 3)
    return {
        "elapsed_seconds": elapsed,
        "repaired_input_geometries": repaired_count,
        "admin_counts_by_level": level_counts,
        "admin_total": sum(level_counts.values()),
        "h3_total": h3_count,
        "h3_inside_gba": h3_gba_count,
        "invalid_admin_geometries": invalid_admin,
        "invalid_h3_geometries": invalid_h3,
        "admin_srids": admin_srids,
        "h3_srids": h3_srids,
        "gist_indexes": gist_indexes,
        "spatial_admin_units_bytes": admin_bytes,
        "spatial_h3_cells_bytes": h3_bytes,
        "total_database_bytes": db_bytes,
        "total_database_mb": round(db_bytes / 1_048_576, 3),
    }


if __name__ == "__main__":
    summary = load_all_bengaluru_geometries()
    print(json.dumps(summary, indent=2))
