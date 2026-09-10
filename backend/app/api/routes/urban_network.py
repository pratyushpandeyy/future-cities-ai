from fastapi import APIRouter, Query

from app.models.schemas import UrbanNetworkResponse
from app.services.urban_network import get_urban_network


router = APIRouter(prefix="/api", tags=["urban-network"])


@router.get(
    "/urban-network",
    response_model=UrbanNetworkResponse,
    response_model_exclude_none=True,
)
def urban_network(
    location: str = Query(min_length=1, max_length=200),
    resolution: int | None = Query(default=None, ge=6, le=10),
    h3_resolution: int | None = Query(default=None, ge=6, le=10),
    limit: int | None = Query(default=None, ge=1, le=2000),
) -> UrbanNetworkResponse:
    requested_resolution = h3_resolution if h3_resolution is not None else resolution
    return get_urban_network(
        location=location,
        resolution=requested_resolution,
        limit=limit,
    )
