from fastapi import APIRouter, Query

from app.models.schemas import UrbanEnvironmentResponse
from app.services.urban_environment import get_urban_environment


router = APIRouter(prefix="/api", tags=["urban-environment"])


@router.get(
    "/urban-environment",
    response_model=UrbanEnvironmentResponse,
    response_model_exclude_none=True,
)
def urban_environment(
    location: str = Query(min_length=1, max_length=200),
    resolution: int | None = Query(default=None, ge=6, le=10),
    h3_resolution: int | None = Query(default=None, ge=6, le=10),
    limit: int | None = Query(default=None, ge=1, le=2000),
) -> UrbanEnvironmentResponse:
    requested_resolution = h3_resolution if h3_resolution is not None else resolution
    return get_urban_environment(
        location=location,
        resolution=requested_resolution,
        limit=limit,
    )
