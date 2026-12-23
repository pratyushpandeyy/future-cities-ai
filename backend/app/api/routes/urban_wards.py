"""Stage 6C — FastAPI routes for Bengaluru GBA 369-ward intelligence."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Response

from app.services.climate_data.ssp_resolution import UnsupportedScenarioError
from app.services.urban_accessibility_store import AccessibilityAssetIntegrityError
from app.services.urban_lst_serving import DeploymentAssetIntegrityError
from app.services.urban_ward_aggregation import (
    GbaWardAssetIntegrityError,
    UrbanWardCorporationsResponse,
    UrbanWardDetailResponse,
    UrbanWardGridScoresResponse,
    UrbanWardMetricsResponse,
    UrbanWardsListResponse,
    WardNotFoundError,
    get_urban_ward_boundaries,
    get_urban_ward_detail,
    get_urban_ward_grid_scores,
    get_urban_ward_metrics,
    list_urban_ward_corporations,
    list_urban_wards,
)

router = APIRouter(prefix="/api", tags=["urban-wards"])


def _handle_ward_error(exc: Exception) -> HTTPException:
    if isinstance(exc, WardNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, (UnsupportedScenarioError, ValueError)):
        return HTTPException(status_code=422, detail=str(exc))
    if isinstance(
        exc,
        (
            GbaWardAssetIntegrityError,
            AccessibilityAssetIntegrityError,
            DeploymentAssetIntegrityError,
        ),
    ):
        return HTTPException(
            status_code=503,
            detail=f"Bengaluru GBA ward deployment asset unavailable or invalid: {exc}",
        )
    return HTTPException(status_code=500, detail=str(exc))


@router.get("/urban-wards", response_model=UrbanWardsListResponse)
def urban_wards_list(
    corporation: str | None = Query(
        default=None,
        description="Filter by GBA city corporation (Central, East, North, South, West).",
    ),
    search: str | None = Query(
        default=None,
        max_length=120,
        description="Case-insensitive substring filter on ward name, UID, or constituency.",
    ),
) -> UrbanWardsListResponse:
    try:
        return list_urban_wards(corporation=corporation, search=search)
    except Exception as exc:
        raise _handle_ward_error(exc) from exc


@router.get("/urban-wards/boundaries")
def urban_ward_boundaries(response: Response) -> dict:
    try:
        response.headers["Cache-Control"] = "public, max-age=86400"
        return get_urban_ward_boundaries()
    except Exception as exc:
        raise _handle_ward_error(exc) from exc


@router.get(
    "/urban-wards/corporations", response_model=UrbanWardCorporationsResponse
)
def urban_ward_corporations(
    year: int = Query(default=2050, ge=2021, le=2100),
    scenario: str = Query(default="ssp245", min_length=3, max_length=32),
    model: str | None = Query(default=None, max_length=64),
    month: int | None = Query(default=4, ge=1, le=12),
) -> UrbanWardCorporationsResponse:
    try:
        return list_urban_ward_corporations(
            year=year, scenario=scenario, model=model, month=month
        )
    except Exception as exc:
        raise _handle_ward_error(exc) from exc


@router.get(
    "/urban-wards/grid-scores", response_model=UrbanWardGridScoresResponse
)
def urban_ward_grid_scores(
    year: int = Query(default=2050, ge=2021, le=2100),
    scenario: str = Query(default="ssp245", min_length=3, max_length=32),
    model: str | None = Query(default=None, max_length=64),
    month: int | None = Query(default=4, ge=1, le=12),
    corporation: str | None = Query(default=None, max_length=40),
) -> UrbanWardGridScoresResponse:
    try:
        return get_urban_ward_grid_scores(
            year=year,
            scenario=scenario,
            model=model,
            month=month,
            corporation=corporation,
        )
    except Exception as exc:
        raise _handle_ward_error(exc) from exc


@router.get("/urban-wards/{ward_uid}", response_model=UrbanWardDetailResponse)
def urban_ward_detail(
    ward_uid: str,
    year: int = Query(default=2050, ge=2021, le=2100),
    scenario: str = Query(default="ssp245", min_length=3, max_length=32),
    model: str | None = Query(default=None, max_length=64),
    month: int | None = Query(default=4, ge=1, le=12),
) -> UrbanWardDetailResponse:
    try:
        return get_urban_ward_detail(
            ward_uid=ward_uid, year=year, scenario=scenario, model=model, month=month
        )
    except Exception as exc:
        raise _handle_ward_error(exc) from exc


@router.get(
    "/urban-wards/{ward_uid}/metrics", response_model=UrbanWardMetricsResponse
)
def urban_ward_metrics(
    ward_uid: str,
    year: int = Query(default=2050, ge=2021, le=2100),
    scenario: str = Query(default="ssp245", min_length=3, max_length=32),
    model: str | None = Query(default=None, max_length=64),
    month: int | None = Query(default=4, ge=1, le=12),
) -> UrbanWardMetricsResponse:
    try:
        return get_urban_ward_metrics(
            ward_uid=ward_uid, year=year, scenario=scenario, model=model, month=month
        )
    except Exception as exc:
        raise _handle_ward_error(exc) from exc
