"""Stage 15 — FastAPI routes for Urban Attribute Intelligence, Ward Comparison & Heat-Attribute Analysis."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException, Query

from app.services.climate_data.ssp_resolution import UnsupportedScenarioError
from app.services.urban_attribute_intelligence import (
    HeatAttributeAnalysisResponse,
    WardAttributeProfileResponse,
    WardComparisonResponse,
    compare_gba_wards,
    get_heat_attribute_correlations,
    get_ward_attribute_profile,
)
from app.services.urban_ward_aggregation import WardNotFoundError

router = APIRouter(prefix="/api/urban-attributes", tags=["urban-attributes"])


@router.get("/wards/{ward_uid}", response_model=WardAttributeProfileResponse)
def urban_ward_attribute_profile(ward_uid: str) -> WardAttributeProfileResponse:
    try:
        return get_ward_attribute_profile(ward_uid)
    except WardNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/compare", response_model=WardComparisonResponse)
def urban_ward_comparison(
    ward_a: str = Query(..., description="Primary GBA ward UID (e.g. central_033)"),
    ward_b: str = Query(..., description="Comparison GBA ward UID (e.g. east_010)"),
    year: int = Query(default=2050, ge=2021, le=2100),
    scenario: str = Query(default="ssp245", min_length=3, max_length=32),
    model: str | None = Query(default=None, max_length=64),
    month: int | None = Query(default=4, ge=1, le=12),
) -> WardComparisonResponse:
    try:
        return compare_gba_wards(
            ward_a,
            ward_b,
            year=year,
            scenario=scenario,
            model=model,
            month=month,
        )
    except WardNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (UnsupportedScenarioError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/heat-correlations", response_model=HeatAttributeAnalysisResponse)
def urban_heat_attribute_correlations(
    scope: Literal["gba_wards", "metro_unique_viirs_pixels"] = Query(
        default="gba_wards",
        description=(
            "Spatial support scope: 'gba_wards' (369 GBA wards) or 'metro_unique_viirs_pixels' "
            "(unique native VIIRS pixels for VIIRS day/night + eligible H3 r8 cells for Track B ΔLST)"
        ),
    ),
) -> HeatAttributeAnalysisResponse:
    try:
        return get_heat_attribute_correlations(scope=scope)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
