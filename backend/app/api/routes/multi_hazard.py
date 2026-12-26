"""Stage 12.8 — FastAPI routes for Integrated Heat & Air-Quality Intelligence."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.services.admin_analytics_aggregation import AdminUnitNotFoundError
from app.services.climate_data.ssp_resolution import UnsupportedScenarioError
from app.services.multi_hazard_intelligence import (
    MultiHazardComparisonResponse,
    MultiHazardProfileResponse,
    compare_multi_hazard_units,
    get_admin_unit_multi_hazard_profile,
    get_ward_multi_hazard_profile,
)
from app.services.urban_ward_aggregation import WardNotFoundError

router = APIRouter(prefix="/api/multi-hazard", tags=["multi-hazard"])


def _handle_err(exc: Exception) -> HTTPException:
    if isinstance(exc, (WardNotFoundError, AdminUnitNotFoundError)):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, (UnsupportedScenarioError, ValueError)):
        return HTTPException(status_code=422, detail=str(exc))
    return HTTPException(status_code=500, detail=str(exc))


@router.get("/ward/{ward_uid}", response_model=MultiHazardProfileResponse)
async def multi_hazard_ward_profile(
    ward_uid: str,
    year: int = Query(default=2050, ge=2021, le=2100),
    scenario: str = Query(default="ssp245", min_length=3, max_length=32),
    model: str | None = Query(default=None, max_length=64),
    month: int = Query(default=4, ge=1, le=12),
    include_historical: bool = Query(default=True),
) -> MultiHazardProfileResponse:
    try:
        return await get_ward_multi_hazard_profile(
            ward_uid=ward_uid,
            year=year,
            scenario=scenario,
            model=model,
            month=month,
            include_historical=include_historical,
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/admin/{level}/{unit_id}", response_model=MultiHazardProfileResponse)
async def multi_hazard_admin_profile(
    level: str,
    unit_id: str,
    year: int = Query(default=2050, ge=2021, le=2100),
    scenario: str = Query(default="ssp245", min_length=3, max_length=32),
    model: str | None = Query(default=None, max_length=64),
    month: int = Query(default=4, ge=1, le=12),
    include_historical: bool = Query(default=True),
) -> MultiHazardProfileResponse:
    try:
        return await get_admin_unit_multi_hazard_profile(
            level=level,
            unit_id=unit_id,
            year=year,
            scenario=scenario,
            model=model,
            month=month,
            include_historical=include_historical,
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/compare", response_model=MultiHazardComparisonResponse)
async def multi_hazard_compare(
    scope: str = Query(..., description="gba_ward, municipality, gram_panchayat, village, or taluk"),
    unit_a: str = Query(..., description="Primary ward UID or Stage 12.4 admin_id"),
    unit_b: str = Query(..., description="Comparison ward UID or Stage 12.4 admin_id"),
    year: int = Query(default=2050, ge=2021, le=2100),
    scenario: str = Query(default="ssp245", min_length=3, max_length=32),
    model: str | None = Query(default=None, max_length=64),
    month: int = Query(default=4, ge=1, le=12),
    include_historical: bool = Query(default=False),
) -> MultiHazardComparisonResponse:
    try:
        return await compare_multi_hazard_units(
            scope=scope,
            unit_a_id=unit_a,
            unit_b_id=unit_b,
            year=year,
            scenario=scenario,
            model=model,
            month=month,
            include_historical=include_historical,
        )
    except Exception as exc:
        raise _handle_err(exc) from exc
