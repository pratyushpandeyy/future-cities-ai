"""Stage 16 — FastAPI routes for Spatially Robust Urban Heat Analysis."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException, Query

from app.services.spatial_heat_analysis import (
    RobustRelationshipsResponse,
    SpatialAutocorrelationResponse,
    SpatialHeatOverviewResponse,
    UrbanPeriUrbanResponse,
    get_robust_heat_relationships,
    get_spatial_autocorrelation_summary,
    get_spatial_heat_overview,
    get_urban_peri_urban_analysis,
)

router = APIRouter(prefix="/api/spatial-heat", tags=["spatial-heat"])


@router.get("/autocorrelation", response_model=SpatialAutocorrelationResponse)
def spatial_heat_autocorrelation(
    scope: Literal["gba_wards", "metro_unique_viirs_pixels"] = Query(
        default="gba_wards",
        description="Spatial scope: 'gba_wards' (369 wards) or 'metro_unique_viirs_pixels' (4,217 unique native pixels)",
    ),
) -> SpatialAutocorrelationResponse:
    try:
        return get_spatial_autocorrelation_summary(scope=scope)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/urban-peri-urban", response_model=UrbanPeriUrbanResponse)
def spatial_heat_urban_peri_urban() -> UrbanPeriUrbanResponse:
    return get_urban_peri_urban_analysis()


@router.get("/robust-relationships", response_model=RobustRelationshipsResponse)
def spatial_heat_robust_relationships(
    scope: Literal["gba_wards", "metro_unique_viirs_pixels"] = Query(
        default="gba_wards",
        description="Spatial scope for spatially block-bootstrapped & stratified correlations",
    ),
) -> RobustRelationshipsResponse:
    try:
        return get_robust_heat_relationships(scope=scope)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/overview", response_model=SpatialHeatOverviewResponse)
def spatial_heat_overview() -> SpatialHeatOverviewResponse:
    return get_spatial_heat_overview()
