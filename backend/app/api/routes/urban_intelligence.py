from fastapi import APIRouter, Query

from app.models.schemas import UrbanIntelligenceResponse
from app.services.urban_intelligence import get_urban_intelligence


router = APIRouter(prefix="/api", tags=["urban-intelligence"])


@router.get(
    "/urban-intelligence",
    response_model=UrbanIntelligenceResponse,
    response_model_exclude_none=True,
)
def urban_intelligence(
    location: str = Query(min_length=1, max_length=200),
    year: int = Query(default=2050, ge=2025, le=2100),
    scenario: str = Query(default="ssp245", min_length=3, max_length=20),
    model: str | None = Query(default=None, max_length=100),
    warming_level: float | None = Query(default=None, ge=1.0, le=4.0),
    season: str | None = Query(default="summer", max_length=40),
    resolution: int | None = Query(default=None, ge=6, le=10),
    h3_resolution: int | None = Query(default=None, ge=6, le=10),
    limit: int | None = Query(default=None, ge=1, le=2000),
) -> UrbanIntelligenceResponse:
    requested_resolution = h3_resolution if h3_resolution is not None else resolution
    return get_urban_intelligence(
        location=location,
        year=year,
        scenario=scenario,
        model=model,
        warming_level=warming_level,
        season=season,
        resolution=requested_resolution,
        limit=limit,
    )
