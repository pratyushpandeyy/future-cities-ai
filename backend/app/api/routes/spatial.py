from typing import Literal

from fastapi import APIRouter, HTTPException, Query

from app.models.schemas import SpatialResolveRequest, SpatialResolutionResponse
from app.services.postgis_proximity_service import (
    AreaInfrastructureResponse,
    NearestFacilityResponse,
    RadiusProximityResponse,
    find_facilities_within_radius,
    find_nearest_facilities,
    summarize_facilities_in_area,
)
from app.services.postgis_spatial_resolver import (
    PointResolutionResponse,
    resolve_point_geography,
)
from app.services.spatial_resolution import resolve_spatial_context


router = APIRouter(prefix="/api/spatial", tags=["spatial"])


@router.post("/resolve", response_model=SpatialResolutionResponse)
def resolve_spatial_location(
    payload: SpatialResolveRequest,
) -> SpatialResolutionResponse:
    return resolve_spatial_context(payload.query)


@router.get("/point", response_model=PointResolutionResponse)
def resolve_spatial_point(
    lat: float = Query(..., description="WGS84 latitude (-90 to 90)"),
    lon: float = Query(..., description="WGS84 longitude (-180 to 180)"),
    backend: Literal["auto", "postgis", "python"] = Query(
        default="auto",
        description="Spatial resolution backend preference: auto (PostGIS with Python fallback), postgis, or python",
    ),
) -> PointResolutionResponse:
    try:
        return resolve_point_geography(lat, lon, force_backend=backend)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/proximity/radius", response_model=RadiusProximityResponse)
def get_infrastructure_within_radius(
    lat: float = Query(..., description="WGS84 latitude (-90 to 90)"),
    lon: float = Query(..., description="WGS84 longitude (-180 to 180)"),
    radius_m: float = Query(
        default=2000.0,
        description="Straight-line WGS84 geodesic search radius in metres (> 0 and <= 50000)",
    ),
    category: str | None = Query(
        default=None,
        description="Optional category filter: park, healthcare, or air_quality_station",
    ),
    subtype: str | None = Query(
        default=None,
        description="Optional subtype filter (e.g., hospital, clinic, park, garden, playground, caaqms_station)",
    ),
    limit: int = Query(default=50, description="Maximum facilities returned (1..500)"),
    backend: Literal["auto", "postgis", "python"] = Query(
        default="auto",
        description="Spatial backend preference: auto (PostGIS with Python fallback), postgis, or python",
    ),
) -> RadiusProximityResponse:
    try:
        return find_facilities_within_radius(
            latitude=lat,
            longitude=lon,
            radius_m=radius_m,
            category=category,
            subtype=subtype,
            limit=limit,
            force_backend=backend,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/proximity/nearest", response_model=NearestFacilityResponse)
def get_nearest_infrastructure(
    lat: float = Query(..., description="WGS84 latitude (-90 to 90)"),
    lon: float = Query(..., description="WGS84 longitude (-180 to 180)"),
    category: str | None = Query(
        default=None,
        description="Optional category filter: park, healthcare, or air_quality_station",
    ),
    subtype: str | None = Query(
        default=None,
        description="Optional subtype filter (e.g., hospital, clinic, park, caaqms_station)",
    ),
    limit: int = Query(default=5, description="Number of nearest facilities to return (1..100)"),
    max_distance_m: float | None = Query(
        default=None,
        description="Optional maximum WGS84 geodesic distance cap in metres (> 0 and <= 100000)",
    ),
    backend: Literal["auto", "postgis", "python"] = Query(
        default="auto",
        description="Spatial backend preference: auto (PostGIS with Python fallback), postgis, or python",
    ),
) -> NearestFacilityResponse:
    try:
        return find_nearest_facilities(
            latitude=lat,
            longitude=lon,
            category=category,
            subtype=subtype,
            limit=limit,
            max_distance_m=max_distance_m,
            force_backend=backend,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/proximity/area", response_model=AreaInfrastructureResponse)
def get_infrastructure_in_area(
    scope: Literal["gba_ward", "municipality", "gram_panchayat", "village", "taluk", "h3_r8_cell"] = Query(
        ...,
        description="Administrative or H3 unit scope",
    ),
    unit_id: str = Query(..., description="Canonical unit_id (e.g. central_033) or H3 r8 index"),
    category: str | None = Query(
        default=None,
        description="Optional category filter: park, healthcare, or air_quality_station",
    ),
    subtype: str | None = Query(
        default=None,
        description="Optional subtype filter",
    ),
    limit: int = Query(default=100, description="Maximum facilities returned (1..500)"),
    backend: Literal["auto", "postgis", "python"] = Query(
        default="auto",
        description="Spatial backend preference: auto (PostGIS with Python fallback), postgis, or python",
    ),
) -> AreaInfrastructureResponse:
    try:
        return summarize_facilities_in_area(
            scope=scope,
            unit_id=unit_id,
            category=category,
            subtype=subtype,
            limit=limit,
            force_backend=backend,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
