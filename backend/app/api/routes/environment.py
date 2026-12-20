from fastapi import APIRouter, HTTPException, Query

from app.models.schemas import EnvironmentalContext, OvertureUrbanContext
from app.services.environmental_data import get_environmental_context
from app.services.live_environment import (
    BengaluruH3LiveEnvironmentResponse,
    InvalidLocationQueryError,
    LiveEnvironmentCurrentResponse,
    get_live_environment_service,
)
from app.services.overture_context import get_overture_urban_context


router = APIRouter(prefix="/api/environment", tags=["environment"])


@router.get("/current", response_model=LiveEnvironmentCurrentResponse)
async def current_environment(
    latitude: float | None = Query(default=None),
    longitude: float | None = Query(default=None),
    lat: float | None = Query(default=None),
    lon: float | None = Query(default=None),
    h3_index: str | None = Query(default=None, max_length=32),
    neighbourhood: str | None = Query(default=None, max_length=120),
    force_refresh: bool = Query(default=False),
) -> LiveEnvironmentCurrentResponse:
    """Return current gridded weather and air-quality conditions from Open-Meteo."""
    resolved_lat = latitude if latitude is not None else lat
    resolved_lon = longitude if longitude is not None else lon
    try:
        service = get_live_environment_service()
        return await service.get_current_environment(
            latitude=resolved_lat,
            longitude=resolved_lon,
            h3_index=h3_index,
            neighbourhood=neighbourhood,
            force_refresh=force_refresh,
        )
    except InvalidLocationQueryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/bengaluru/cells", response_model=BengaluruH3LiveEnvironmentResponse)
async def bengaluru_cells_live_environment(
    h3_indices: str | None = Query(
        default=None,
        description="Comma-separated H3 r8 cell IDs (up to 25).",
    ),
    neighbourhood: str | None = Query(default=None, max_length=120),
    force_refresh: bool = Query(default=False),
) -> BengaluruH3LiveEnvironmentResponse:
    """Return current weather and air-quality conditions associated with Bengaluru H3 cells."""
    parsed = (
        [s.strip() for s in h3_indices.split(",") if s.strip()]
        if h3_indices is not None
        else None
    )
    try:
        service = get_live_environment_service()
        return await service.get_bengaluru_h3_environment(
            h3_indices=parsed,
            neighbourhood=neighbourhood,
            force_refresh=force_refresh,
        )
    except InvalidLocationQueryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/context", response_model=EnvironmentalContext)
def environmental_context(
    lat: float = Query(ge=-90, le=90),
    lon: float = Query(ge=-180, le=180),
) -> EnvironmentalContext:
    return get_environmental_context(latitude=lat, longitude=lon)


@router.get("/urban-context", response_model=OvertureUrbanContext)
def urban_context(
    lat: float = Query(ge=-90, le=90),
    lon: float = Query(ge=-180, le=180),
    radius_degrees: float = Query(default=0.01, gt=0, le=0.1),
) -> OvertureUrbanContext:
    return get_overture_urban_context(
        latitude=lat,
        longitude=lon,
        radius_degrees=radius_degrees,
    )
