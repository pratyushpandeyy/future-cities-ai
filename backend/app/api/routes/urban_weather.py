from fastapi import APIRouter, Query

from app.models.schemas import UrbanWeatherResponse
from app.services.urban_weather import get_urban_weather


router = APIRouter(prefix="/api", tags=["urban-weather"])


@router.get(
    "/urban-weather",
    response_model=UrbanWeatherResponse,
    response_model_exclude_none=True,
)
def urban_weather(
    location: str = Query(min_length=1, max_length=200),
    resolution: int | None = Query(default=None, ge=6, le=10),
    h3_resolution: int | None = Query(default=None, ge=6, le=10),
    limit: int | None = Query(default=None, ge=1, le=1000),
    force_refresh: bool = Query(default=False),
) -> UrbanWeatherResponse:
    requested_resolution = h3_resolution if h3_resolution is not None else resolution
    return get_urban_weather(
        location=location,
        resolution=requested_resolution,
        limit=limit,
        force_refresh=force_refresh,
    )
