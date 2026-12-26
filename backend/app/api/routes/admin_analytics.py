"""Stage 12.5 — FastAPI routes for Metropolitan Administrative Climate Intelligence."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.services.admin_analytics_aggregation import (
    AdminAnalyticsAssetIntegrityError,
    AdminAnalyticsLevelsResponse,
    AdminLevelScoresResponse,
    AdminUnitNotFoundError,
    AdminUnitProfileResponse,
    get_admin_analytics_levels,
    get_admin_level_scores,
    get_admin_unit_profile,
)
from app.services.climate_data.ssp_resolution import UnsupportedScenarioError

router = APIRouter(prefix="/api/admin-analytics", tags=["admin-analytics"])


def _handle_error(exc: Exception) -> HTTPException:
    if isinstance(exc, AdminUnitNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, (UnsupportedScenarioError, ValueError)):
        return HTTPException(status_code=422, detail=str(exc))
    if isinstance(exc, AdminAnalyticsAssetIntegrityError):
        return HTTPException(status_code=503, detail=str(exc))
    return HTTPException(status_code=500, detail=str(exc))


@router.get("/levels", response_model=AdminAnalyticsLevelsResponse)
def admin_analytics_levels() -> AdminAnalyticsLevelsResponse:
    try:
        return get_admin_analytics_levels()
    except Exception as exc:
        raise _handle_error(exc) from exc


@router.get("/{level}/scores", response_model=AdminLevelScoresResponse)
def admin_analytics_level_scores(
    level: str,
    year: int = Query(default=2050, ge=2021, le=2100),
    scenario: str = Query(default="ssp245", min_length=3, max_length=32),
    model: str | None = Query(default=None, max_length=64),
    month: int | None = Query(default=4, ge=1, le=12),
    metric: str | None = Query(default=None, max_length=64),
) -> AdminLevelScoresResponse:
    try:
        return get_admin_level_scores(
            level=level,
            year=year,
            scenario=scenario,
            model=model,
            month=month,
            metric=metric,
        )
    except Exception as exc:
        raise _handle_error(exc) from exc


@router.get("/{level}/{unit_id}", response_model=AdminUnitProfileResponse)
def admin_analytics_unit_profile(
    level: str,
    unit_id: str,
    year: int = Query(default=2050, ge=2021, le=2100),
    scenario: str = Query(default="ssp245", min_length=3, max_length=32),
    model: str | None = Query(default=None, max_length=64),
    month: int | None = Query(default=4, ge=1, le=12),
) -> AdminUnitProfileResponse:
    try:
        return get_admin_unit_profile(
            level=level,
            unit_id=unit_id,
            year=year,
            scenario=scenario,
            model=model,
            month=month,
        )
    except Exception as exc:
        raise _handle_error(exc) from exc
