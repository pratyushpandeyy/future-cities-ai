"""Stage 14.3 — PostGIS Proximity & Infrastructure Intelligence Service.

Provides reusable PostGIS-backed geographic proximity and infrastructure queries over
Bengaluru's existing local infrastructure inventories (OSM parks/green spaces, OSM
healthcare facilities, and CPCB/KSPCB CAAQMS air-quality monitoring stations), with
automatic graceful fallback to an in-memory PyProj WGS84 Geod + Shapely engine when
PostgreSQL/PostGIS is unavailable.

Scientific & architectural boundary:
- Every proximity distance returned by this service is a WGS84 straight-line geodesic
  distance (PostGIS Geography / PyProj Geod).
- This service NEVER replaces Stage 3 NetworkX pedestrian walking-network accessibility
  (`/api/urban-accessibility`) and NEVER labels geodesic distance as walking distance.
"""

from __future__ import annotations

import json
import logging
import math
import time
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field
from pyproj import Geod
from shapely.geometry import Point, shape
from shapely.strtree import STRtree
from shapely.validation import make_valid
from sqlalchemy import text

from app.db.session import (
    engine,
    get_postgis_last_error,
    is_postgis_available,
)

logger = logging.getLogger("future_cities_ai.postgis_proximity")

BACKEND_ROOT = Path(__file__).resolve().parents[2]
DEPLOY_ROOT = BACKEND_ROOT / "data" / "deployment"
INFRA_PARQUET = DEPLOY_ROOT / "bengaluru_infrastructure" / "bengaluru_infrastructure_points_v1.parquet"
INFRA_MANIFEST = DEPLOY_ROOT / "bengaluru_infrastructure" / "manifest.json"
GBA_WARDS_GEOJSON = DEPLOY_ROOT / "bengaluru_gba_wards" / "bengaluru_gba_369_wards_v1.geojson"
METRO_ADMIN_DIR = DEPLOY_ROOT / "bengaluru_metro_admin"
CLIMATE_CROSSWALK_PARQUET = DEPLOY_ROOT / "bengaluru_climate" / "bengaluru_h3_r8_worldclim_crosswalk.parquet"

VALID_CATEGORIES = ("park", "healthcare", "air_quality_station")
VALID_SCOPES = ("gba_ward", "municipality", "gram_panchayat", "village", "taluk", "h3_r8_cell")
METRO_SCOPE_FILES: dict[str, Path] = {
    "municipality": METRO_ADMIN_DIR / "bengaluru_metro_municipalities_v1.geojson",
    "gram_panchayat": METRO_ADMIN_DIR / "bengaluru_metro_gram_panchayats_v1.geojson",
    "village": METRO_ADMIN_DIR / "bengaluru_metro_villages_v1.geojson",
    "taluk": METRO_ADMIN_DIR / "bengaluru_metro_taluks_v1.geojson",
}

DISTANCE_BASIS = "geodesic_straight_line_wgs84"
DISTANCE_DISCLAIMER = (
    "Distances are WGS84 straight-line geodesic distances (PostGIS Geography / PyProj Geod), "
    "not pedestrian walking-network distances. For street-network walking accessibility scores, "
    "use GET /api/urban-accessibility."
)

_WGS84_GEOD = Geod(ellps="WGS84")

_INFRA_HEALTH_COOLDOWN_SECONDS = 30.0
_infra_last_check_ts: float = 0.0
_infra_last_ok: bool | None = None
_infra_last_error: str | None = None


class InfrastructureFacilityItem(BaseModel):
    facility_id: str
    category: str
    subtype: str
    name: str | None = None
    operator: str | None = None
    latitude: float
    longitude: float
    distance_m: float | None = None
    h3_r8_index: str | None = None
    gba_ward_uid: str | None = None
    source: str
    attributes: dict[str, Any] = Field(default_factory=dict)


class RadiusProximityResponse(BaseModel):
    query_type: Literal["radius_inventory"] = "radius_inventory"
    latitude: float
    longitude: float
    radius_m: float
    category_filter: str | None = None
    subtype_filter: str | None = None
    limit: int
    total_matched: int
    returned_count: int
    counts_by_category: dict[str, int] = Field(default_factory=dict)
    resolution_backend: Literal["postgis", "python_fallback"]
    fallback_reason: str | None = None
    query_latency_ms: float
    distance_basis: Literal["geodesic_straight_line_wgs84"] = DISTANCE_BASIS
    distance_disclaimer: str = DISTANCE_DISCLAIMER
    facilities: list[InfrastructureFacilityItem] = Field(default_factory=list)


class NearestFacilityResponse(BaseModel):
    query_type: Literal["nearest_facility"] = "nearest_facility"
    latitude: float
    longitude: float
    category_filter: str | None = None
    subtype_filter: str | None = None
    max_distance_m: float | None = None
    limit: int
    returned_count: int
    resolution_backend: Literal["postgis", "python_fallback"]
    fallback_reason: str | None = None
    query_latency_ms: float
    distance_basis: Literal["geodesic_straight_line_wgs84"] = DISTANCE_BASIS
    distance_disclaimer: str = DISTANCE_DISCLAIMER
    facilities: list[InfrastructureFacilityItem] = Field(default_factory=list)


class AreaInfrastructureResponse(BaseModel):
    query_type: Literal["area_inventory"] = "area_inventory"
    scope: str
    unit_id: str
    unit_name: str | None = None
    category_filter: str | None = None
    subtype_filter: str | None = None
    limit: int
    total_matched: int
    returned_count: int
    counts_by_category: dict[str, int] = Field(default_factory=dict)
    counts_by_subtype: dict[str, int] = Field(default_factory=dict)
    resolution_backend: Literal["postgis", "python_fallback"]
    fallback_reason: str | None = None
    query_latency_ms: float
    spatial_predicate: str
    distance_disclaimer: str = DISTANCE_DISCLAIMER
    facilities: list[InfrastructureFacilityItem] = Field(default_factory=list)


def reset_postgis_infrastructure_health_cache() -> None:
    global _infra_last_check_ts, _infra_last_ok, _infra_last_error
    _infra_last_check_ts = 0.0
    _infra_last_ok = None
    _infra_last_error = None


def get_postgis_infrastructure_last_error() -> str | None:
    return _infra_last_error


def is_postgis_infrastructure_available(*, force_refresh: bool = False) -> bool:
    """Return True if PostGIS is reachable and `spatial_infrastructure_points` is populated."""
    global _infra_last_check_ts, _infra_last_ok, _infra_last_error

    if not is_postgis_available(force_check=force_refresh):
        _infra_last_ok = False
        _infra_last_error = get_postgis_last_error() or "postgis_unavailable"
        return False

    now = time.monotonic()
    if (
        not force_refresh
        and _infra_last_ok is not None
        and (now - _infra_last_check_ts) < _INFRA_HEALTH_COOLDOWN_SECONDS
    ):
        return _infra_last_ok

    _infra_last_check_ts = now
    if engine is None:
        _infra_last_ok = False
        _infra_last_error = "database_engine_not_configured"
        return False

    try:
        with engine.connect() as conn:
            tbl = conn.execute(
                text("SELECT to_regclass('public.spatial_infrastructure_points')")
            ).scalar()
            if tbl is None:
                _infra_last_ok = False
                _infra_last_error = "spatial_infrastructure_points_table_missing"
                return False
            has_row = conn.execute(
                text("SELECT 1 FROM spatial_infrastructure_points LIMIT 1")
            ).scalar()
            if has_row is None:
                _infra_last_ok = False
                _infra_last_error = "spatial_infrastructure_points_table_empty"
                return False
        _infra_last_ok = True
        _infra_last_error = None
        return True
    except Exception as exc:
        _infra_last_ok = False
        _infra_last_error = f"{type(exc).__name__}: {exc}"
        logger.warning("PostGIS infrastructure table check failed: %s", _infra_last_error)
        return False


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


def _validate_category(category: str | None) -> str | None:
    if category is None or category.strip() == "":
        return None
    norm = category.strip().lower()
    if norm not in VALID_CATEGORIES:
        raise ValueError(
            f"Unsupported category '{category}'. Supported categories: {', '.join(VALID_CATEGORIES)}."
        )
    return norm


def _validate_subtype(subtype: str | None) -> str | None:
    if subtype is None or subtype.strip() == "":
        return None
    return subtype.strip().lower()


def _parse_attrs(val: Any) -> dict[str, Any]:
    if val is None:
        return {}
    if isinstance(val, dict):
        return val
    if isinstance(val, str):
        try:
            parsed = json.loads(val)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


@lru_cache(maxsize=1)
def _load_python_infra_cache() -> tuple[pd.DataFrame, np.ndarray, np.ndarray, STRtree]:
    """Load the compact Stage 14.3 Parquet asset into memory for Python fallback."""
    if not INFRA_PARQUET.exists():
        raise FileNotFoundError(
            f"Infrastructure deployment asset missing: {INFRA_PARQUET}. "
            "Run backend/scripts/load_postgis_bengaluru_infrastructure.py first."
        )
    df = pd.read_parquet(INFRA_PARQUET).reset_index(drop=True)
    lats = df["latitude"].to_numpy(dtype=np.float64)
    lons = df["longitude"].to_numpy(dtype=np.float64)
    pts = [Point(float(lon), float(lat)) for lon, lat in zip(lons, lats)]
    tree = STRtree(pts)
    return df, lats, lons, tree


@lru_cache(maxsize=1)
def _load_canonical_h3_set() -> set[str]:
    df = pd.read_parquet(CLIMATE_CROSSWALK_PARQUET, columns=["h3_cell_id"])
    return set(df["h3_cell_id"].astype(str).tolist())


@lru_cache(maxsize=8)
def _load_admin_polygons_for_scope(scope: str) -> dict[str, tuple[str | None, Any]]:
    """Return mapping `unit_id -> (unit_name, shapely_geom)` for Python area-filter fallback."""
    if scope == "gba_ward":
        path = GBA_WARDS_GEOJSON
    elif scope in METRO_SCOPE_FILES:
        path = METRO_SCOPE_FILES[scope]
    else:
        raise ValueError(f"Unsupported polygon scope '{scope}'.")

    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)

    out: dict[str, tuple[str | None, Any]] = {}
    for feat in data.get("features", []):
        props = feat.get("properties") or {}
        if scope == "gba_ward":
            uid = str(props.get("gba_ward_uid") or "")
            name = props.get("ward_name")
        else:
            uid = str(props.get("unit_id") or "")
            name = props.get("unit_name")
        if not uid:
            continue
        geom = shape(feat["geometry"])
        if not geom.is_valid:
            geom = make_valid(geom)
        out[uid] = (str(name) if name is not None else None, geom)
    return out


def _df_row_to_item(row: pd.Series, distance_m: float | None = None) -> InfrastructureFacilityItem:
    def _opt_str(v: Any) -> str | None:
        if v is None or (isinstance(v, float) and math.isnan(v)):
            return None
        s = str(v)
        return s if s else None

    return InfrastructureFacilityItem(
        facility_id=str(row["facility_id"]),
        category=str(row["category"]),
        subtype=str(row["subtype"]),
        name=_opt_str(row.get("name")),
        operator=_opt_str(row.get("operator")),
        latitude=float(row["latitude"]),
        longitude=float(row["longitude"]),
        distance_m=round(float(distance_m), 2) if distance_m is not None else None,
        h3_r8_index=_opt_str(row.get("h3_r8_index")),
        gba_ward_uid=_opt_str(row.get("gba_ward_uid")),
        source=str(row["source"]),
        attributes=_parse_attrs(row.get("attributes_json")),
    )


def _pg_row_to_item(row: Any, *, include_distance: bool = True) -> InfrastructureFacilityItem:
    dist_val = round(float(row.distance_m), 2) if include_distance and getattr(row, "distance_m", None) is not None else None
    return InfrastructureFacilityItem(
        facility_id=str(row.facility_id),
        category=str(row.category),
        subtype=str(row.subtype),
        name=row.name,
        operator=row.operator,
        latitude=float(row.latitude),
        longitude=float(row.longitude),
        distance_m=dist_val,
        h3_r8_index=row.h3_r8_index,
        gba_ward_uid=row.gba_ward_uid,
        source=str(row.source),
        attributes=_parse_attrs(row.attributes_json),
    )


def _select_backend(force_backend: Literal["auto", "postgis", "python"]) -> tuple[Literal["postgis", "python_fallback"], str | None]:
    if force_backend == "python":
        return "python_fallback", "forced_python_backend"
    if force_backend == "postgis":
        if not is_postgis_infrastructure_available(force_refresh=True):
            raise RuntimeError(
                f"PostGIS infrastructure backend requested but unavailable: "
                f"{get_postgis_infrastructure_last_error() or 'unknown error'}"
            )
        return "postgis", None
    if is_postgis_infrastructure_available():
        return "postgis", None
    return "python_fallback", get_postgis_infrastructure_last_error() or "postgis_unavailable"


def _compute_geod_distances_m(lat: float, lon: float, lats: np.ndarray, lons: np.ndarray) -> np.ndarray:
    if len(lats) == 0:
        return np.empty(0, dtype=np.float64)
    lon_arr = np.full(len(lats), lon, dtype=np.float64)
    lat_arr = np.full(len(lats), lat, dtype=np.float64)
    _, _, dists = _WGS84_GEOD.inv(lon_arr, lat_arr, lons, lats)
    return np.asarray(dists, dtype=np.float64)


# ---------------------------------------------------------------------------
# 1. Radius Inventory Query
# ---------------------------------------------------------------------------

def find_facilities_within_radius(
    latitude: float,
    longitude: float,
    radius_m: float = 2000.0,
    category: str | None = None,
    subtype: str | None = None,
    limit: int = 50,
    *,
    force_backend: Literal["auto", "postgis", "python"] = "auto",
) -> RadiusProximityResponse:
    """Return infrastructure facilities within `radius_m` WGS84 geodesic metres of `(latitude, longitude)`."""
    lat, lon = _validate_coordinates(latitude, longitude)
    if not math.isfinite(radius_m) or radius_m <= 0.0 or radius_m > 50000.0:
        raise ValueError("radius_m must be > 0 and <= 50000 metres.")
    if limit < 1 or limit > 500:
        raise ValueError("limit must be between 1 and 500.")
    cat = _validate_category(category)
    sub = _validate_subtype(subtype)

    t0 = time.perf_counter()
    backend, fallback_reason = _select_backend(force_backend)

    if backend == "postgis":
        try:
            assert engine is not None
            where_clauses = ["ST_DWithin(f.geog, pt.g, :radius_m)"]
            params: dict[str, Any] = {
                "lon": lon,
                "lat": lat,
                "radius_m": float(radius_m),
                "limit": int(limit),
            }
            if cat is not None:
                where_clauses.append("f.category = :category")
                params["category"] = cat
            if sub is not None:
                where_clauses.append("f.subtype = :subtype")
                params["subtype"] = sub
            where_sql = " AND ".join(where_clauses)

            count_sql = text(
                f"""
                WITH pt AS (SELECT ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography AS g)
                SELECT f.category, COUNT(*)::int AS cnt
                FROM spatial_infrastructure_points f, pt
                WHERE {where_sql}
                GROUP BY f.category
                ORDER BY f.category
                """
            )
            rows_sql = text(
                f"""
                WITH pt AS (SELECT ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography AS g)
                SELECT
                    f.facility_id,
                    f.category,
                    f.subtype,
                    f.name,
                    f.operator,
                    f.latitude,
                    f.longitude,
                    f.h3_r8_index,
                    f.gba_ward_uid,
                    f.source,
                    f.attributes_json,
                    ST_Distance(f.geog, pt.g) AS distance_m
                FROM spatial_infrastructure_points f, pt
                WHERE {where_sql}
                ORDER BY distance_m ASC, f.facility_id ASC
                LIMIT :limit
                """
            )
            with engine.connect() as conn:
                counts_rows = conn.execute(count_sql, params).fetchall()
                facility_rows = conn.execute(rows_sql, params).fetchall()

            counts_by_cat = {str(r.category): int(r.cnt) for r in counts_rows}
            total_matched = sum(counts_by_cat.values())
            items = [_pg_row_to_item(r, include_distance=True) for r in facility_rows]
            return RadiusProximityResponse(
                latitude=lat,
                longitude=lon,
                radius_m=float(radius_m),
                category_filter=cat,
                subtype_filter=sub,
                limit=int(limit),
                total_matched=total_matched,
                returned_count=len(items),
                counts_by_category=counts_by_cat,
                resolution_backend="postgis",
                fallback_reason=None,
                query_latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                facilities=items,
            )
        except Exception as exc:
            if force_backend == "postgis":
                raise RuntimeError(f"PostGIS radius query failed: {exc}") from exc
            logger.warning("PostGIS radius query failed, falling back to Python: %s", exc)
            fallback_reason = f"postgis_query_error: {type(exc).__name__}"

    # Python fallback (PyProj WGS84 Geod)
    df, lats, lons, _ = _load_python_infra_cache()
    mask = np.ones(len(df), dtype=bool)
    if cat is not None:
        mask &= (df["category"].to_numpy() == cat)
    if sub is not None:
        mask &= (df["subtype"].to_numpy() == sub)

    sub_idx = np.flatnonzero(mask)
    dists = _compute_geod_distances_m(lat, lon, lats[sub_idx], lons[sub_idx])
    within_mask = dists <= float(radius_m)
    hit_idx = sub_idx[within_mask]
    hit_dists = dists[within_mask]

    if len(hit_idx) > 0:
        hit_df = df.iloc[hit_idx]
        counts_by_cat = {
            str(k): int(v)
            for k, v in hit_df["category"].value_counts().sort_index().items()
        }
        order = np.lexsort((hit_df["facility_id"].astype(str).to_numpy(), hit_dists))
        top_order = order[:limit]
        items = [
            _df_row_to_item(hit_df.iloc[int(i)], distance_m=float(hit_dists[int(i)]))
            for i in top_order
        ]
    else:
        counts_by_cat = {}
        items = []

    return RadiusProximityResponse(
        latitude=lat,
        longitude=lon,
        radius_m=float(radius_m),
        category_filter=cat,
        subtype_filter=sub,
        limit=int(limit),
        total_matched=int(len(hit_idx)),
        returned_count=len(items),
        counts_by_category=counts_by_cat,
        resolution_backend="python_fallback",
        fallback_reason=fallback_reason,
        query_latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        facilities=items,
    )


# ---------------------------------------------------------------------------
# 2. Nearest Facility (KNN) Query
# ---------------------------------------------------------------------------

def find_nearest_facilities(
    latitude: float,
    longitude: float,
    category: str | None = None,
    subtype: str | None = None,
    limit: int = 5,
    max_distance_m: float | None = None,
    *,
    force_backend: Literal["auto", "postgis", "python"] = "auto",
) -> NearestFacilityResponse:
    """Return the `limit` nearest infrastructure facilities by WGS84 geodesic distance."""
    lat, lon = _validate_coordinates(latitude, longitude)
    if limit < 1 or limit > 100:
        raise ValueError("limit must be between 1 and 100.")
    if max_distance_m is not None and (not math.isfinite(max_distance_m) or max_distance_m <= 0.0 or max_distance_m > 100000.0):
        raise ValueError("max_distance_m must be > 0 and <= 100000 metres.")
    cat = _validate_category(category)
    sub = _validate_subtype(subtype)

    t0 = time.perf_counter()
    backend, fallback_reason = _select_backend(force_backend)

    if backend == "postgis":
        try:
            assert engine is not None
            where_clauses: list[str] = []
            params: dict[str, Any] = {
                "lon": lon,
                "lat": lat,
                "limit": int(limit),
                "knn_pool": max(int(limit) * 10, 50),
            }
            if cat is not None:
                where_clauses.append("f.category = :category")
                params["category"] = cat
            if sub is not None:
                where_clauses.append("f.subtype = :subtype")
                params["subtype"] = sub
            if max_distance_m is not None:
                where_clauses.append("ST_DWithin(f.geog, pt.g, :max_distance_m)")
                params["max_distance_m"] = float(max_distance_m)

            where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

            # Two-stage GiST KNN: fast `<->` index scan for candidate pool, then exact WGS84 ST_Distance order.
            knn_sql = text(
                f"""
                WITH pt AS (SELECT ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography AS g),
                candidates AS (
                    SELECT
                        f.facility_id,
                        f.category,
                        f.subtype,
                        f.name,
                        f.operator,
                        f.latitude,
                        f.longitude,
                        f.h3_r8_index,
                        f.gba_ward_uid,
                        f.source,
                        f.attributes_json,
                        ST_Distance(f.geog, pt.g) AS distance_m
                    FROM spatial_infrastructure_points f, pt
                    {where_sql}
                    ORDER BY f.geog <-> pt.g
                    LIMIT :knn_pool
                )
                SELECT *
                FROM candidates
                ORDER BY distance_m ASC, facility_id ASC
                LIMIT :limit
                """
            )
            with engine.connect() as conn:
                facility_rows = conn.execute(knn_sql, params).fetchall()

            items = [_pg_row_to_item(r, include_distance=True) for r in facility_rows]
            return NearestFacilityResponse(
                latitude=lat,
                longitude=lon,
                category_filter=cat,
                subtype_filter=sub,
                max_distance_m=float(max_distance_m) if max_distance_m is not None else None,
                limit=int(limit),
                returned_count=len(items),
                resolution_backend="postgis",
                fallback_reason=None,
                query_latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                facilities=items,
            )
        except Exception as exc:
            if force_backend == "postgis":
                raise RuntimeError(f"PostGIS nearest query failed: {exc}") from exc
            logger.warning("PostGIS nearest query failed, falling back to Python: %s", exc)
            fallback_reason = f"postgis_query_error: {type(exc).__name__}"

    # Python fallback
    df, lats, lons, _ = _load_python_infra_cache()
    mask = np.ones(len(df), dtype=bool)
    if cat is not None:
        mask &= (df["category"].to_numpy() == cat)
    if sub is not None:
        mask &= (df["subtype"].to_numpy() == sub)

    sub_idx = np.flatnonzero(mask)
    dists = _compute_geod_distances_m(lat, lon, lats[sub_idx], lons[sub_idx])
    if max_distance_m is not None:
        keep = dists <= float(max_distance_m)
        sub_idx = sub_idx[keep]
        dists = dists[keep]

    if len(sub_idx) > 0:
        sub_df = df.iloc[sub_idx]
        order = np.lexsort((sub_df["facility_id"].astype(str).to_numpy(), dists))[:limit]
        items = [
            _df_row_to_item(sub_df.iloc[int(i)], distance_m=float(dists[int(i)]))
            for i in order
        ]
    else:
        items = []

    return NearestFacilityResponse(
        latitude=lat,
        longitude=lon,
        category_filter=cat,
        subtype_filter=sub,
        max_distance_m=float(max_distance_m) if max_distance_m is not None else None,
        limit=int(limit),
        returned_count=len(items),
        resolution_backend="python_fallback",
        fallback_reason=fallback_reason,
        query_latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        facilities=items,
    )


# ---------------------------------------------------------------------------
# 3. Administrative Unit / H3 Cell Infrastructure Inventory
# ---------------------------------------------------------------------------

def summarize_facilities_in_area(
    scope: str,
    unit_id: str,
    category: str | None = None,
    subtype: str | None = None,
    limit: int = 100,
    *,
    force_backend: Literal["auto", "postgis", "python"] = "auto",
) -> AreaInfrastructureResponse:
    """List and summarize infrastructure facilities inside a GBA ward, metro admin unit, or H3 r8 cell."""
    norm_scope = scope.strip().lower()
    if norm_scope not in VALID_SCOPES:
        raise ValueError(
            f"Unsupported scope '{scope}'. Supported scopes: {', '.join(VALID_SCOPES)}."
        )
    uid = unit_id.strip()
    if not uid:
        raise ValueError("unit_id must be a non-empty string.")
    if limit < 1 or limit > 500:
        raise ValueError("limit must be between 1 and 500.")
    cat = _validate_category(category)
    sub = _validate_subtype(subtype)

    t0 = time.perf_counter()
    backend, fallback_reason = _select_backend(force_backend)

    if backend == "postgis":
        try:
            assert engine is not None
            extra_clauses: list[str] = []
            params: dict[str, Any] = {"unit_id": uid, "limit": int(limit)}
            if cat is not None:
                extra_clauses.append("f.category = :category")
                params["category"] = cat
            if sub is not None:
                extra_clauses.append("f.subtype = :subtype")
                params["subtype"] = sub
            extra_sql = (" AND " + " AND ".join(extra_clauses)) if extra_clauses else ""

            if norm_scope == "h3_r8_cell":
                with engine.connect() as conn:
                    exists = conn.execute(
                        text("SELECT h3_index FROM spatial_h3_cells WHERE h3_index = :unit_id"),
                        {"unit_id": uid},
                    ).scalar()
                    if exists is None:
                        raise LookupError(f"H3 resolution-8 cell '{uid}' not found in Bengaluru canonical grid.")
                    counts_rows = conn.execute(
                        text(
                            f"""
                            SELECT f.category, f.subtype, COUNT(*)::int AS cnt
                            FROM spatial_infrastructure_points f
                            WHERE f.h3_r8_index = :unit_id {extra_sql}
                            GROUP BY f.category, f.subtype
                            ORDER BY f.category, f.subtype
                            """
                        ),
                        params,
                    ).fetchall()
                    facility_rows = conn.execute(
                        text(
                            f"""
                            SELECT
                                f.facility_id, f.category, f.subtype, f.name, f.operator,
                                f.latitude, f.longitude, f.h3_r8_index, f.gba_ward_uid,
                                f.source, f.attributes_json
                            FROM spatial_infrastructure_points f
                            WHERE f.h3_r8_index = :unit_id {extra_sql}
                            ORDER BY f.category ASC, f.subtype ASC, f.facility_id ASC
                            LIMIT :limit
                            """
                        ),
                        params,
                    ).fetchall()
                unit_name = uid
                predicate = "h3_r8_index_exact_match"
            else:
                params["admin_level"] = norm_scope
                with engine.connect() as conn:
                    unit_row = conn.execute(
                        text(
                            """
                            SELECT unit_name
                            FROM spatial_admin_units
                            WHERE admin_level = :admin_level AND unit_id = :unit_id
                            """
                        ),
                        {"admin_level": norm_scope, "unit_id": uid},
                    ).fetchone()
                    if unit_row is None:
                        raise LookupError(f"Administrative unit '{uid}' not found for scope '{norm_scope}'.")
                    unit_name = str(unit_row.unit_name) if unit_row.unit_name is not None else None

                    counts_rows = conn.execute(
                        text(
                            f"""
                            SELECT f.category, f.subtype, COUNT(*)::int AS cnt
                            FROM spatial_admin_units u
                            JOIN spatial_infrastructure_points f
                              ON ST_Covers(u.geom, f.geog::geometry)
                            WHERE u.admin_level = :admin_level
                              AND u.unit_id = :unit_id
                              {extra_sql}
                            GROUP BY f.category, f.subtype
                            ORDER BY f.category, f.subtype
                            """
                        ),
                        params,
                    ).fetchall()
                    facility_rows = conn.execute(
                        text(
                            f"""
                            SELECT
                                f.facility_id, f.category, f.subtype, f.name, f.operator,
                                f.latitude, f.longitude, f.h3_r8_index, f.gba_ward_uid,
                                f.source, f.attributes_json
                            FROM spatial_admin_units u
                            JOIN spatial_infrastructure_points f
                              ON ST_Covers(u.geom, f.geog::geometry)
                            WHERE u.admin_level = :admin_level
                              AND u.unit_id = :unit_id
                              {extra_sql}
                            ORDER BY f.category ASC, f.subtype ASC, f.facility_id ASC
                            LIMIT :limit
                            """
                        ),
                        params,
                    ).fetchall()
                predicate = "postgis_st_covers_polygon_point"

            counts_by_cat: dict[str, int] = {}
            counts_by_sub: dict[str, int] = {}
            for r in counts_rows:
                c_key = str(r.category)
                s_key = str(r.subtype)
                cnt = int(r.cnt)
                counts_by_cat[c_key] = counts_by_cat.get(c_key, 0) + cnt
                counts_by_sub[s_key] = counts_by_sub.get(s_key, 0) + cnt

            items = [_pg_row_to_item(r, include_distance=False) for r in facility_rows]
            return AreaInfrastructureResponse(
                scope=norm_scope,
                unit_id=uid,
                unit_name=unit_name,
                category_filter=cat,
                subtype_filter=sub,
                limit=int(limit),
                total_matched=sum(counts_by_cat.values()),
                returned_count=len(items),
                counts_by_category=counts_by_cat,
                counts_by_subtype=counts_by_sub,
                resolution_backend="postgis",
                fallback_reason=None,
                query_latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                spatial_predicate=predicate,
                facilities=items,
            )
        except LookupError:
            raise
        except Exception as exc:
            if force_backend == "postgis":
                raise RuntimeError(f"PostGIS area inventory query failed: {exc}") from exc
            logger.warning("PostGIS area inventory query failed, falling back to Python: %s", exc)
            fallback_reason = f"postgis_query_error: {type(exc).__name__}"

    # Python fallback
    df, _, _, tree = _load_python_infra_cache()
    if norm_scope == "h3_r8_cell":
        if uid not in _load_canonical_h3_set():
            raise LookupError(f"H3 resolution-8 cell '{uid}' not found in Bengaluru canonical grid.")
        hit_df = df[df["h3_r8_index"] == uid]
        unit_name = uid
        predicate = "h3_r8_index_exact_match"
    else:
        polys = _load_admin_polygons_for_scope(norm_scope)
        if uid not in polys:
            raise LookupError(f"Administrative unit '{uid}' not found for scope '{norm_scope}'.")
        unit_name, poly = polys[uid]
        hit_idx = tree.query(poly, predicate="covers")
        hit_df = df.iloc[hit_idx]
        predicate = "shapely_strtree_covers_polygon_point"

    if cat is not None:
        hit_df = hit_df[hit_df["category"] == cat]
    if sub is not None:
        hit_df = hit_df[hit_df["subtype"] == sub]

    if len(hit_df) > 0:
        hit_df = hit_df.sort_values(["category", "subtype", "facility_id"], ascending=True)
        counts_by_cat = {
            str(k): int(v) for k, v in hit_df["category"].value_counts().sort_index().items()
        }
        counts_by_sub = {
            str(k): int(v) for k, v in hit_df["subtype"].value_counts().sort_index().items()
        }
        items = [_df_row_to_item(hit_df.iloc[i], distance_m=None) for i in range(min(limit, len(hit_df)))]
    else:
        counts_by_cat = {}
        counts_by_sub = {}
        items = []

    return AreaInfrastructureResponse(
        scope=norm_scope,
        unit_id=uid,
        unit_name=unit_name,
        category_filter=cat,
        subtype_filter=sub,
        limit=int(limit),
        total_matched=int(len(hit_df)),
        returned_count=len(items),
        counts_by_category=counts_by_cat,
        counts_by_subtype=counts_by_sub,
        resolution_backend="python_fallback",
        fallback_reason=fallback_reason,
        query_latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        spatial_predicate=predicate,
        facilities=items,
    )
