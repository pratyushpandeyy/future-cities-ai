from fastapi import APIRouter, HTTPException, Query

from app.models.schemas import UrbanClimateResponse
from app.services.climate_data.bengaluru_climate_store import (
    ClimateDeploymentAssetIntegrityError,
)
from app.services.urban_climate import UnknownH3CellError, get_urban_climate


router = APIRouter(prefix="/api", tags=["urban-climate"])


@router.get(
    "/urban-climate",
    response_model=UrbanClimateResponse,
    response_model_exclude_none=True,
)
def urban_climate(
    location: str = Query(min_length=1, max_length=200),
    year: int = Query(ge=2021, le=2100),
    scenario: str = Query(default="ssp245", min_length=3, max_length=20),
    model: str | None = Query(default=None, max_length=100),
    warming_level: float | None = Query(default=None, ge=1.0, le=4.0),
    season: str | None = Query(default="summer", max_length=40),
    month: int | None = Query(default=None, ge=1, le=12),
    resolution: int | None = Query(default=None, ge=6, le=10),
    h3_resolution: int | None = Query(default=None, ge=6, le=10),
    limit: int | None = Query(default=None, ge=1, le=5000),
    h3_index: str | None = Query(default=None, min_length=5, max_length=32),
    compact: bool = Query(default=False),
) -> UrbanClimateResponse:
    requested_resolution = h3_resolution if h3_resolution is not None else resolution
    try:
        return get_urban_climate(
            location=location,
            year=year,
            scenario=scenario,
            model=model,
            warming_level=warming_level,
            season=season,
            month=month,
            resolution=requested_resolution,
            limit=limit,
            h3_index=h3_index,
            compact=compact,
        )
    except UnknownH3CellError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ClimateDeploymentAssetIntegrityError as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Bengaluru climate deployment asset unavailable or invalid: {exc}",
        ) from exc
