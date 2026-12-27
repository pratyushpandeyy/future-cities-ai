from fastapi import APIRouter, HTTPException, Query

from app.models.schemas import UrbanAccessibilityGridScoresResponse
from app.services.urban_accessibility_store import (
    AccessibilityAssetIntegrityError,
    get_urban_accessibility_grid_scores,
)


router = APIRouter(prefix="/api", tags=["urban-accessibility"])


@router.get(
    "/urban-accessibility/grid-scores",
    response_model=UrbanAccessibilityGridScoresResponse,
)
def urban_accessibility_grid_scores(
    location: str = Query(default="bengaluru", min_length=1, max_length=200),
    h3_resolution: int = Query(default=8, ge=6, le=10),
    limit: int = Query(default=5000, ge=1, le=5000),
    h3_index: str | None = Query(default=None, min_length=5, max_length=32),
) -> UrbanAccessibilityGridScoresResponse:
    try:
        return get_urban_accessibility_grid_scores(
            location=location,
            h3_resolution=h3_resolution,
            limit=limit,
            h3_index=h3_index,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except AccessibilityAssetIntegrityError as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Bengaluru accessibility deployment asset unavailable or invalid: {exc}",
        ) from exc
