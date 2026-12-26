"""Stage 14.1 — Unified PostGIS Point-in-Polygon Resolver with Graceful Python Fallback.

Resolves any (latitude, longitude) coordinate against Bengaluru's canonical geography:
- 369 official GBA wards (`gba_ward`)
- 1,816 metropolitan administrative units (`municipality`, `gram_panchayat`, `village`, `taluk`)
- 4,752 canonical H3 resolution-8 cells

Design & scientific guarantees:
- Uses `ST_Covers` (PostGIS) and `covers()` (Shapely STRtree fallback) so points lying
  strictly on polygon boundaries are handled deterministically rather than dropped.
- Deterministic tie-breaking when multiple geometries match (boundary or overlap):
  orders candidates by `(is_strict_interior DESC, area_km2 ASC NULLS LAST, unit_id ASC)`
  and exposes all `matched_candidates` + `is_ambiguous` / `is_boundary_match` flags so
  overlaps are never silently hidden.
- Prefers PostGIS when configured and healthy; falls back immediately to in-memory
  Shapely STRtree + H3 (with 30s health cooldown) when PostgreSQL is unavailable.
"""

from __future__ import annotations

import json
import logging
import math
import time
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import h3
import pandas as pd
from pydantic import BaseModel, Field
from shapely.geometry import Point, shape
from shapely.strtree import STRtree
from shapely.validation import make_valid
from sqlalchemy import text

from app.db.session import (
    engine,
    get_postgis_last_error,
    is_postgis_available,
    reset_postgis_health_cache,
)

logger = logging.getLogger("future_cities_ai.spatial_resolver")

BACKEND_ROOT = Path(__file__).resolve().parents[2]
DEPLOY_ROOT = BACKEND_ROOT / "data" / "deployment"
GBA_WARDS_GEOJSON = DEPLOY_ROOT / "bengaluru_gba_wards" / "bengaluru_gba_369_wards_v1.geojson"
GBA_CROSSWALK_PARQUET = DEPLOY_ROOT / "bengaluru_gba_wards" / "bengaluru_gba_wards_r8_crosswalk_v1.parquet"
CLIMATE_CROSSWALK_PARQUET = DEPLOY_ROOT / "bengaluru_climate" / "bengaluru_h3_r8_worldclim_crosswalk.parquet"
METRO_ADMIN_DIR = DEPLOY_ROOT / "bengaluru_metro_admin"

ADMIN_LEVELS = ("gba_ward", "municipality", "gram_panchayat", "village", "taluk")
METRO_LEVEL_FILES: list[tuple[str, Path]] = [
    ("municipality", METRO_ADMIN_DIR / "bengaluru_metro_municipalities_v1.geojson"),
    ("gram_panchayat", METRO_ADMIN_DIR / "bengaluru_metro_gram_panchayats_v1.geojson"),
    ("village", METRO_ADMIN_DIR / "bengaluru_metro_villages_v1.geojson"),
    ("taluk", METRO_ADMIN_DIR / "bengaluru_metro_taluks_v1.geojson"),
]


class AdminMatchCandidate(BaseModel):
    admin_level: str
    unit_id: str
    unit_name: str
    corporation: str | None = None
    parent_district: str | None = None
    parent_taluk: str | None = None
    parent_block: str | None = None
    area_km2: float | None = None
    is_boundary_match: bool = False


class AdminLevelResolution(BaseModel):
    admin_level: str
    primary: AdminMatchCandidate | None = None
    matched_count: int = 0
    is_ambiguous: bool = False
    is_boundary_match: bool = False
    candidates: list[AdminMatchCandidate] = Field(default_factory=list)


class H3CellResolution(BaseModel):
    h3_index: str
    h3_resolution: int = 8
    is_inside_gba: bool = False
    is_boundary_match: bool = False
    matched_count: int = 1
    candidates: list[str] = Field(default_factory=list)


class PointResolutionResponse(BaseModel):
    latitude: float
    longitude: float
    within_supported_coverage: bool
    resolution_backend: Literal["postgis", "python_fallback"]
    fallback_reason: str | None = None
    query_latency_ms: float
    tie_break_rule: str = (
        "Deterministic ordering: strict interior before boundary match, then smallest area_km2, then unit_id ASC."
    )
    gba_ward: AdminLevelResolution
    metro_admin_units: dict[str, AdminLevelResolution]
    h3_r8_cell: H3CellResolution | None = None


def _validate_coordinates(latitude: float, longitude: float) -> tuple[float, float]:
    try:
        lat = float(latitude)
        lon = float(longitude)
    except (TypeError, ValueError) as exc:
        raise ValueError("Latitude and longitude must be valid numbers.") from exc
    if not (math.isfinite(lat) and math.isfinite(lon)):
        raise ValueError("Latitude and longitude must be finite numbers.")
    if not (-90.0 <= lat <= 90.0) or not (-180.0 <= lon <= 180.0):
        raise ValueError(
            f"Coordinates out of WGS84 bounds: lat={lat} (must be -90..90), lon={lon} (must be -180..180)."
        )
    return lat, lon


def _sort_candidates(cands: list[AdminMatchCandidate]) -> list[AdminMatchCandidate]:
    return sorted(
        cands,
        key=lambda c: (
            1 if c.is_boundary_match else 0,  # strict interior (False -> 0) before boundary (True -> 1)
            c.area_km2 if c.area_km2 is not None else float("inf"),
            c.unit_id,
        ),
    )


def _pack_level(level: str, cands: list[AdminMatchCandidate]) -> AdminLevelResolution:
    ordered = _sort_candidates(cands)
    if not ordered:
        return AdminLevelResolution(admin_level=level)
    return AdminLevelResolution(
        admin_level=level,
        primary=ordered[0],
        matched_count=len(ordered),
        is_ambiguous=len(ordered) > 1,
        is_boundary_match=ordered[0].is_boundary_match,
        candidates=ordered,
    )


def _resolve_via_postgis(lat: float, lon: float) -> tuple[dict[str, AdminLevelResolution], H3CellResolution | None]:
    assert engine is not None
    admin_sql = text(
        """
        WITH pt AS (SELECT ST_SetSRID(ST_MakePoint(:lon, :lat), 4326) AS g)
        SELECT
            u.admin_level,
            u.unit_id,
            u.unit_name,
            u.corporation,
            u.parent_district,
            u.parent_taluk,
            u.parent_block,
            u.area_km2,
            ST_Touches(u.geom, pt.g) AS is_boundary_match
        FROM spatial_admin_units u, pt
        WHERE ST_Covers(u.geom, pt.g)
        ORDER BY
            u.admin_level ASC,
            ST_Touches(u.geom, pt.g) ASC,
            u.area_km2 ASC NULLS LAST,
            u.unit_id ASC
        """
    )
    h3_sql = text(
        """
        WITH pt AS (SELECT ST_SetSRID(ST_MakePoint(:lon, :lat), 4326) AS g)
        SELECT
            c.h3_index,
            c.h3_resolution,
            c.is_inside_gba,
            ST_Touches(c.geom, pt.g) AS is_boundary_match
        FROM spatial_h3_cells c, pt
        WHERE ST_Covers(c.geom, pt.g)
        ORDER BY
            ST_Touches(c.geom, pt.g) ASC,
            c.h3_index ASC
        """
    )

    by_level: dict[str, list[AdminMatchCandidate]] = {lvl: [] for lvl in ADMIN_LEVELS}
    with engine.connect() as conn:
        for row in conn.execute(admin_sql, {"lat": lat, "lon": lon}).mappings():
            lvl = str(row["admin_level"])
            if lvl in by_level:
                by_level[lvl].append(
                    AdminMatchCandidate(
                        admin_level=lvl,
                        unit_id=str(row["unit_id"]),
                        unit_name=str(row["unit_name"]),
                        corporation=row["corporation"],
                        parent_district=row["parent_district"],
                        parent_taluk=row["parent_taluk"],
                        parent_block=row["parent_block"],
                        area_km2=float(row["area_km2"]) if row["area_km2"] is not None else None,
                        is_boundary_match=bool(row["is_boundary_match"]),
                    )
                )
        h3_rows = list(conn.execute(h3_sql, {"lat": lat, "lon": lon}).mappings())

    packed = {lvl: _pack_level(lvl, by_level[lvl]) for lvl in ADMIN_LEVELS}
    h3_res: H3CellResolution | None = None
    if h3_rows:
        first = h3_rows[0]
        h3_res = H3CellResolution(
            h3_index=str(first["h3_index"]),
            h3_resolution=int(first["h3_resolution"]),
            is_inside_gba=bool(first["is_inside_gba"]),
            is_boundary_match=bool(first["is_boundary_match"]),
            matched_count=len(h3_rows),
            candidates=[str(r["h3_index"]) for r in h3_rows],
        )
    return packed, h3_res


@lru_cache(maxsize=1)
def _load_python_fallback_index() -> tuple[
    STRtree,
    list[Any],
    list[dict[str, Any]],
    STRtree,
    list[Any],
    list[tuple[str, bool]],
]:
    """Build in-memory Shapely STRtree indexes directly from canonical deployment assets."""
    admin_geoms: list[Any] = []
    admin_meta: list[dict[str, Any]] = []

    wards_gj = json.loads(GBA_WARDS_GEOJSON.read_text(encoding="utf-8"))
    for feat in wards_gj.get("features", []):
        props = feat.get("properties") or {}
        g = shape(feat["geometry"])
        if not g.is_valid:
            g = make_valid(g)
        admin_geoms.append(g)
        admin_meta.append(
            {
                "admin_level": "gba_ward",
                "unit_id": str(props["gba_ward_uid"]),
                "unit_name": str(props.get("ward_name") or props["gba_ward_uid"]),
                "corporation": str(props.get("corporation") or "") or None,
                "parent_district": "Bengaluru Urban",
                "parent_taluk": None,
                "parent_block": None,
                "area_km2": float(props["ward_area_km2"]) if props.get("ward_area_km2") is not None else None,
            }
        )

    for lvl_key, gj_path in METRO_LEVEL_FILES:
        gj = json.loads(gj_path.read_text(encoding="utf-8"))
        for feat in gj.get("features", []):
            props = feat.get("properties") or {}
            g = shape(feat["geometry"])
            if not g.is_valid:
                g = make_valid(g)
            admin_geoms.append(g)
            admin_meta.append(
                {
                    "admin_level": lvl_key,
                    "unit_id": str(props["admin_id"]),
                    "unit_name": str(props.get("name") or props["admin_id"]),
                    "corporation": None,
                    "parent_district": props.get("parent_district"),
                    "parent_taluk": props.get("parent_taluk"),
                    "parent_block": props.get("parent_block"),
                    "area_km2": float(props["area_km2"]) if props.get("area_km2") is not None else None,
                }
            )

    clim_cw = pd.read_parquet(CLIMATE_CROSSWALK_PARQUET)
    gba_cw = pd.read_parquet(GBA_CROSSWALK_PARQUET)
    id_col = "h3_cell_id" if "h3_cell_id" in clim_cw.columns else "h3_index"
    h3_ids = sorted(clim_cw[id_col].astype(str).unique().tolist())
    gba_h3_set = set(gba_cw["h3_cell_id"].astype(str).unique().tolist())

    from shapely.geometry import Polygon

    h3_geoms: list[Any] = []
    h3_meta: list[tuple[str, bool]] = []
    for hid in h3_ids:
        boundary = h3.cell_to_boundary(hid)
        ring = [(lon, lat) for lat, lon in boundary]
        ring.append(ring[0])
        h3_geoms.append(Polygon(ring))
        h3_meta.append((hid, hid in gba_h3_set))

    return (
        STRtree(admin_geoms),
        admin_geoms,
        admin_meta,
        STRtree(h3_geoms),
        h3_geoms,
        h3_meta,
    )


def _resolve_via_python(lat: float, lon: float) -> tuple[dict[str, AdminLevelResolution], H3CellResolution | None]:
    admin_tree, admin_geoms, admin_meta, h3_tree, h3_geoms, h3_meta = _load_python_fallback_index()
    pt = Point(lon, lat)

    by_level: dict[str, list[AdminMatchCandidate]] = {lvl: [] for lvl in ADMIN_LEVELS}
    for idx in admin_tree.query(pt, predicate="covered_by"):
        i = int(idx)
        meta = admin_meta[i]
        g = admin_geoms[i]
        by_level[meta["admin_level"]].append(
            AdminMatchCandidate(
                admin_level=meta["admin_level"],
                unit_id=meta["unit_id"],
                unit_name=meta["unit_name"],
                corporation=meta["corporation"],
                parent_district=meta["parent_district"],
                parent_taluk=meta["parent_taluk"],
                parent_block=meta["parent_block"],
                area_km2=meta["area_km2"],
                is_boundary_match=bool(g.touches(pt)),
            )
        )

    h3_matches: list[tuple[bool, str, bool]] = []
    for idx in h3_tree.query(pt, predicate="covered_by"):
        i = int(idx)
        hid, in_gba = h3_meta[i]
        g = h3_geoms[i]
        h3_matches.append((bool(g.touches(pt)), hid, in_gba))
    h3_matches.sort(key=lambda t: (1 if t[0] else 0, t[1]))

    packed = {lvl: _pack_level(lvl, by_level[lvl]) for lvl in ADMIN_LEVELS}
    h3_res: H3CellResolution | None = None
    if h3_matches:
        is_b, hid, in_gba = h3_matches[0]
        h3_res = H3CellResolution(
            h3_index=hid,
            h3_resolution=8,
            is_inside_gba=in_gba,
            is_boundary_match=is_b,
            matched_count=len(h3_matches),
            candidates=[t[1] for t in h3_matches],
        )
    return packed, h3_res


def resolve_point_geography(
    latitude: float,
    longitude: float,
    *,
    force_backend: Literal["auto", "postgis", "python"] = "auto",
) -> PointResolutionResponse:
    """Resolve (lat, lon) against GBA wards, metro admin tiers, and canonical H3 r8 cells."""
    lat, lon = _validate_coordinates(latitude, longitude)
    t0 = time.perf_counter()

    backend_used: Literal["postgis", "python_fallback"] = "python_fallback"
    fallback_reason: str | None = None
    packed: dict[str, AdminLevelResolution]
    h3_res: H3CellResolution | None

    if force_backend == "python":
        packed, h3_res = _resolve_via_python(lat, lon)
        fallback_reason = "Python fallback explicitly requested."
    elif force_backend == "postgis":
        if not is_postgis_available(force_check=True):
            raise RuntimeError(f"PostGIS requested explicitly but unavailable: {get_postgis_last_error()}")
        packed, h3_res = _resolve_via_postgis(lat, lon)
        backend_used = "postgis"
    else:
        if is_postgis_available():
            try:
                packed, h3_res = _resolve_via_postgis(lat, lon)
                backend_used = "postgis"
            except Exception as exc:
                reset_postgis_health_cache()
                fallback_reason = f"PostGIS query failed ({type(exc).__name__}); fell back to Python STRtree."
                logger.warning("PostGIS point resolution failed; falling back to Python: %s", exc)
                packed, h3_res = _resolve_via_python(lat, lon)
        else:
            fallback_reason = get_postgis_last_error() or "PostGIS unavailable; using Python STRtree fallback."
            packed, h3_res = _resolve_via_python(lat, lon)

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    gba_ward = packed["gba_ward"]
    metro_units = {k: packed[k] for k in ("municipality", "gram_panchayat", "village", "taluk")}
    within_cov = bool(
        h3_res is not None
        or gba_ward.primary is not None
        or any(v.primary is not None for v in metro_units.values())
    )

    return PointResolutionResponse(
        latitude=lat,
        longitude=lon,
        within_supported_coverage=within_cov,
        resolution_backend=backend_used,
        fallback_reason=fallback_reason,
        query_latency_ms=elapsed_ms,
        gba_ward=gba_ward,
        metro_admin_units=metro_units,
        h3_r8_cell=h3_res,
    )
