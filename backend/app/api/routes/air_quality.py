"""Stage 12.6 — FastAPI routes for Metropolitan Air Quality Intelligence."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.services.admin_analytics_aggregation import AdminUnitNotFoundError
from app.services.air_quality_intelligence import (
    AdminAirQualityComparisonResponse,
    AdminUnitAirQualityProfileResponse,
    AirQualityOverviewResponse,
    compare_admin_units_air_quality,
    get_admin_unit_air_quality_profile,
    get_bengaluru_air_quality_overview,
)

router = APIRouter(prefix="/api/air-quality", tags=["air-quality"])


@router.get("/overview", response_model=AirQualityOverviewResponse)
async def air_quality_overview(
    force_refresh: bool = Query(default=False),
) -> AirQualityOverviewResponse:
    """Return Bengaluru CPCB/KSPCB CAAQMS monitoring station locations and native CAMS model grid."""
    return await get_bengaluru_air_quality_overview(force_refresh=force_refresh)


@router.get("/compare", response_model=AdminAirQualityComparisonResponse)
async def air_quality_compare_units(
    level: str = Query(..., description="municipality, gram_panchayat, village, or taluk"),
    unit_a: str = Query(..., description="Primary Stage 12.4 admin_id"),
    unit_b: str = Query(..., description="Comparison Stage 12.4 admin_id"),
    include_historical: bool = Query(default=False),
) -> AdminAirQualityComparisonResponse:
    try:
        return await compare_admin_units_air_quality(
            level=level,
            unit_a_id=unit_a,
            unit_b_id=unit_b,
            include_historical=include_historical,
        )
    except AdminUnitNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/admin/{level}/{unit_id}", response_model=AdminUnitAirQualityProfileResponse)
async def air_quality_admin_profile(
    level: str,
    unit_id: str,
    include_historical: bool = Query(default=True),
) -> AdminUnitAirQualityProfileResponse:
    try:
        return await get_admin_unit_air_quality_profile(
            level=level,
            unit_id=unit_id,
            include_historical=include_historical,
        )
    except AdminUnitNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
