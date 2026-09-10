from fastapi import APIRouter, Query

from app.models.schemas import UrbanGridResponse
from app.services.urban_grid import get_urban_grid


router = APIRouter(prefix="/api", tags=["urban-grid"])


@router.get("/urban-grid", response_model=UrbanGridResponse)
def urban_grid(
    location: str = Query(min_length=1, max_length=200),
    resolution: int | None = Query(default=None, ge=6, le=10),
) -> UrbanGridResponse:
    return get_urban_grid(location=location, resolution=resolution)
