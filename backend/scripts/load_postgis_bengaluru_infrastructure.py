"""Stage 14.3 — Idempotent PostGIS Infrastructure Inventory Loader for Bengaluru.

Extracts a clean, deduplicated facility point inventory strictly from EXISTING local datasets
(zero new downloads):
1. Cached OpenStreetMap destination files (`backend/data/cache/accessibility/bengaluru/raw/osm_destinations/*.json`)
   using the exact Stage 3 tag filters (`PARK_LEISURE_TAGS`, `PARK_LANDUSE_TAGS`,
   `HEALTHCARE_AMENITY_TAGS`, `PRIVATE_ACCESS_VALUES`).
2. Official CPCB/KSPCB CAAQMS air-quality monitoring stations from `air_quality_intelligence.py` (11 stations).

Exports:
- Compact deployment Parquet (`backend/data/deployment/bengaluru_infrastructure/bengaluru_infrastructure_points_v1.parquet`)
  + `manifest.json` for zero-DB Python fallback.
- Idempotent upsert into PostGIS `spatial_infrastructure_points` (`Geography(POINT, 4326)` + GiST index).
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import h3
import pandas as pd
from shapely.geometry import Point, shape
from shapely.strtree import STRtree
from shapely.validation import make_valid
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert as pg_insert

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.db.models import SpatialInfrastructurePoint  # noqa: E402
from app.db.session import SessionLocal, engine, ensure_postgis_schema, is_database_configured  # noqa: E402
from app.services.air_quality_intelligence import BENGALURU_CAAQMS_STATIONS  # noqa: E402
from app.services.urban_accessibility_builder import (  # noqa: E402
    HEALTHCARE_AMENITY_TAGS,
    PARK_LANDUSE_TAGS,
    PARK_LEISURE_TAGS,
    PRIVATE_ACCESS_VALUES,
)

OSM_DEST_DIR = BACKEND_ROOT / "data" / "cache" / "accessibility" / "bengaluru" / "raw" / "osm_destinations"
CLIMATE_CROSSWALK = BACKEND_ROOT / "data" / "deployment" / "bengaluru_climate" / "bengaluru_h3_r8_worldclim_crosswalk.parquet"
GBA_WARDS_GEOJSON = BACKEND_ROOT / "data" / "deployment" / "bengaluru_gba_wards" / "bengaluru_gba_369_wards_v1.geojson"

DEPLOY_DIR = BACKEND_ROOT / "data" / "deployment" / "bengaluru_infrastructure"
PARQUET_OUT = DEPLOY_DIR / "bengaluru_infrastructure_points_v1.parquet"
MANIFEST_OUT = DEPLOY_DIR / "manifest.json"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _extract_facilities() -> list[dict[str, Any]]:
    # Canonical Bengaluru H3 r8 set & GBA ward STRtree for attaching unit context
    clim_cw = pd.read_parquet(CLIMATE_CROSSWALK)
    id_col = "h3_cell_id" if "h3_cell_id" in clim_cw.columns else "h3_index"
    valid_h3 = set(clim_cw[id_col].astype(str).tolist())

    wards_gj = json.loads(GBA_WARDS_GEOJSON.read_text(encoding="utf-8"))
    ward_geoms: list[Any] = []
    ward_uids: list[str] = []
    for feat in wards_gj.get("features", []):
        g = shape(feat["geometry"])
        if not g.is_valid:
            g = make_valid(g)
        ward_geoms.append(g)
        ward_uids.append(str(feat["properties"]["gba_ward_uid"]))
    ward_tree = STRtree(ward_geoms)

    def _resolve_ward_and_h3(lat: float, lon: float) -> tuple[str | None, str | None]:
        hid = h3.latlng_to_cell(lat, lon, 8)
        h3_out = hid if hid in valid_h3 else None
        pt = Point(lon, lat)
        hits = list(ward_tree.query(pt, predicate="covered_by"))
        ward_out = sorted(ward_uids[int(i)] for i in hits)[0] if hits else None
        return h3_out, ward_out

    facilities: dict[str, dict[str, Any]] = {}

    # 1. Existing cached OSM destinations (4 quadrants)
    node_coords: dict[int, tuple[float, float]] = {}
    quad_files = sorted(OSM_DEST_DIR.glob("osm_destinations_bengaluru_*.json"))
    raw_docs: list[dict[str, Any]] = []
    for qf in quad_files:
        doc = json.loads(qf.read_text(encoding="utf-8"))
        raw_docs.append(doc)
        for el in doc.get("elements", []):
            if el.get("type") == "node" and "lat" in el and "lon" in el:
                node_coords[int(el["id"])] = (float(el["lat"]), float(el["lon"]))

    for doc in raw_docs:
        for el in doc.get("elements", []):
            tags = el.get("tags") or {}
            if not tags:
                continue
            if str(tags.get("access", "")).strip().lower() in PRIVATE_ACCESS_VALUES:
                continue

            leis = str(tags.get("leisure", "")).strip().lower()
            lu = str(tags.get("landuse", "")).strip().lower()
            am = str(tags.get("amenity", "")).strip().lower()
            category: str | None = None
            subtype: str | None = None
            if leis in PARK_LEISURE_TAGS:
                category, subtype = "park", leis
            elif lu in PARK_LANDUSE_TAGS:
                category, subtype = "park", lu
            elif am in HEALTHCARE_AMENITY_TAGS:
                category, subtype = "healthcare", am
            if not category or not subtype:
                continue

            fid = f"osm:{el['type']}:{el['id']}"
            if fid in facilities:
                continue

            lat: float | None = None
            lon: float | None = None
            if "lat" in el and "lon" in el:
                lat, lon = float(el["lat"]), float(el["lon"])
            elif isinstance(el.get("center"), dict) and "lat" in el["center"] and "lon" in el["center"]:
                lat, lon = float(el["center"]["lat"]), float(el["center"]["lon"])
            elif el.get("type") == "way" and el.get("nodes"):
                pts = [node_coords[int(nid)] for nid in el["nodes"] if int(nid) in node_coords]
                if pts:
                    lat = sum(p[0] for p in pts) / len(pts)
                    lon = sum(p[1] for p in pts) / len(pts)

            if lat is None or lon is None or not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
                continue

            h3_idx, w_uid = _resolve_ward_and_h3(lat, lon)
            # Keep only facilities within or adjacent to Bengaluru canonical H3 grid
            if h3_idx is None and w_uid is None:
                continue

            name_val = str(tags.get("name") or tags.get("name:en") or "").strip() or None
            op_val = str(tags.get("operator") or "").strip() or None
            facilities[fid] = {
                "facility_id": fid,
                "category": category,
                "subtype": subtype,
                "name": name_val,
                "operator": op_val,
                "latitude": round(lat, 6),
                "longitude": round(lon, 6),
                "h3_r8_index": h3_idx,
                "gba_ward_uid": w_uid,
                "source": "OpenStreetMap (Stage 3 cached Bengaluru destinations)",
                "attributes_json": {
                    k: str(v)
                    for k, v in tags.items()
                    if k in {"leisure", "landuse", "amenity", "healthcare", "emergency", "opening_hours", "addr:suburb", "addr:city"}
                },
            }

    # 2. Official CPCB/KSPCB CAAQMS monitoring stations (Stage 12.6)
    for st in BENGALURU_CAAQMS_STATIONS:
        fid = str(st["station_id"])
        lat = float(st["latitude"])
        lon = float(st["longitude"])
        h3_idx, w_uid = _resolve_ward_and_h3(lat, lon)
        facilities[fid] = {
            "facility_id": fid,
            "category": "air_quality_station",
            "subtype": "caaqms_station",
            "name": str(st["name"]),
            "operator": str(st["operator"]),
            "latitude": round(lat, 6),
            "longitude": round(lon, 6),
            "h3_r8_index": h3_idx,
            "gba_ward_uid": w_uid,
            "source": "CPCB/KSPCB CAAQMS Station Registry (Stage 12.6)",
            "attributes_json": {
                "zone_context": st.get("zone_context"),
                "inside_gba": bool(st.get("inside_gba")),
                "pollutants_monitored": st.get("pollutants_monitored", []),
            },
        }

    return sorted(facilities.values(), key=lambda r: r["facility_id"])


def load_bengaluru_infrastructure(*, load_postgis: bool = True) -> dict[str, Any]:
    t0 = time.perf_counter()
    records = _extract_facilities()
    by_cat = dict(Counter(r["category"] for r in records))
    by_sub = dict(Counter(r["subtype"] for r in records))
    named_count = sum(1 for r in records if r["name"])
    inside_gba_count = sum(1 for r in records if r["gba_ward_uid"] is not None)

    # Save compact deployment Parquet for Python fallback
    DEPLOY_DIR.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame(
        [
            {
                **{k: v for k, v in r.items() if k != "attributes_json"},
                "attributes_json": json.dumps(r["attributes_json"]) if r["attributes_json"] else "{}",
            }
            for r in records
        ]
    )
    df.to_parquet(PARQUET_OUT, index=False)

    manifest = {
        "asset_version": "v1",
        "stage": "Stage 14.3 — PostGIS Proximity & Infrastructure Intelligence",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "total_facilities": len(records),
        "named_facilities": named_count,
        "inside_gba_wards": inside_gba_count,
        "counts_by_category": by_cat,
        "counts_by_subtype": by_sub,
        "distance_disclaimer": (
            "Facility points support straight-line geodesic proximity queries (PostGIS Geography / PyProj Geod). "
            "They do NOT replace Stage 3 NetworkX pedestrian walking-network accessibility."
        ),
        "files": {
            PARQUET_OUT.name: {
                "rows": len(df),
                "bytes": PARQUET_OUT.stat().st_size,
                "sha256": _sha256(PARQUET_OUT),
            }
        },
    }
    MANIFEST_OUT.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    pg_stats: dict[str, Any] = {"loaded": False}
    if load_postgis and is_database_configured() and engine is not None and SessionLocal is not None:
        ensure_postgis_schema()
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        db_rows = [
            {
                **r,
                "geog": f"SRID=4326;POINT({r['longitude']} {r['latitude']})",
                "updated_at": now,
            }
            for r in records
        ]
        with SessionLocal() as session:
            for i in range(0, len(db_rows), 500):
                batch = db_rows[i : i + 500]
                stmt = pg_insert(SpatialInfrastructurePoint).values(batch)
                stmt = stmt.on_conflict_do_update(
                    index_elements=["facility_id"],
                    set_={
                        "category": stmt.excluded.category,
                        "subtype": stmt.excluded.subtype,
                        "name": stmt.excluded.name,
                        "operator": stmt.excluded.operator,
                        "latitude": stmt.excluded.latitude,
                        "longitude": stmt.excluded.longitude,
                        "h3_r8_index": stmt.excluded.h3_r8_index,
                        "gba_ward_uid": stmt.excluded.gba_ward_uid,
                        "source": stmt.excluded.source,
                        "attributes_json": stmt.excluded.attributes_json,
                        "geog": stmt.excluded.geog,
                        "updated_at": stmt.excluded.updated_at,
                    },
                )
                session.execute(stmt)
            session.commit()

        with engine.begin() as conn:
            conn.execute(text("ANALYZE spatial_infrastructure_points"))
            db_count = int(conn.execute(text("SELECT COUNT(*) FROM spatial_infrastructure_points")).scalar() or 0)
            gists = [
                r[0]
                for r in conn.execute(
                    text(
                        "SELECT indexname FROM pg_indexes WHERE tablename = 'spatial_infrastructure_points' "
                        "AND indexdef ILIKE '%USING gist%'"
                    )
                ).fetchall()
            ]
            tbl_bytes = int(conn.execute(text("SELECT pg_total_relation_size('spatial_infrastructure_points')")).scalar() or 0)
            db_bytes = int(conn.execute(text("SELECT pg_database_size(current_database())")).scalar() or 0)

        pg_stats = {
            "loaded": True,
            "db_row_count": db_count,
            "gist_indexes": gists,
            "table_bytes": tbl_bytes,
            "table_mb": round(tbl_bytes / 1_048_576, 3),
            "total_database_mb": round(db_bytes / 1_048_576, 3),
        }

    return {
        "elapsed_seconds": round(time.perf_counter() - t0, 3),
        "total_facilities": len(records),
        "named_facilities": named_count,
        "inside_gba_wards": inside_gba_count,
        "counts_by_category": by_cat,
        "counts_by_subtype": by_sub,
        "parquet_bytes": PARQUET_OUT.stat().st_size,
        "postgis": pg_stats,
    }


if __name__ == "__main__":
    print(json.dumps(load_bengaluru_infrastructure(load_postgis=True), indent=2))
