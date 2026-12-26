"""Stage 13 — FastAPI routes for Historical Day/Night Urban Heat Intelligence (NASA VIIRS VNP21A2.002)."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException, Query

from app.services.historical_heat_intelligence import (
    HistoricalHeatAssetUnavailableError,
    HistoricalHeatComparisonResponse,
    HistoricalHeatGridScoresResponse,
    HistoricalHeatNotFoundError,
    HistoricalHeatOverviewResponse,
    HistoricalHeatUnitDetailResponse,
    HistoricalHeatWardScoresResponse,
    compare_historical_heat_units,
    get_historical_heat_grid_cell_detail,
    get_historical_heat_grid_scores,
    get_historical_heat_overview,
    get_historical_heat_ward_detail,
    get_historical_heat_ward_scores,
)

router = APIRouter(prefix="/api/historical-heat", tags=["historical-heat"])


def _handle_err(exc: Exception) -> HTTPException:
    if isinstance(exc, HistoricalHeatNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, ValueError):
        return HTTPException(status_code=422, detail=str(exc))
    if isinstance(exc, HistoricalHeatAssetUnavailableError):
        return HTTPException(status_code=503, detail=str(exc))
    return HTTPException(status_code=500, detail=str(exc))


@router.get("/overview", response_model=HistoricalHeatOverviewResponse)
def historical_heat_overview() -> HistoricalHeatOverviewResponse:
    try:
        return get_historical_heat_overview()
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/grid-scores", response_model=HistoricalHeatGridScoresResponse)
def historical_heat_grid_scores(
    season: str = Query(default="all", description="all, winter, pre_monsoon, monsoon, or post_monsoon"),
    year: int | None = Query(default=None, ge=2021, le=2025),
) -> HistoricalHeatGridScoresResponse:
    try:
        return get_historical_heat_grid_scores(season=season, year=year)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/ward-scores", response_model=HistoricalHeatWardScoresResponse)
def historical_heat_ward_scores(
    season: str = Query(default="all", description="all, winter, pre_monsoon, monsoon, or post_monsoon"),
    year: int | None = Query(default=None, ge=2021, le=2025),
    corporation: str | None = Query(default=None, max_length=64),
) -> HistoricalHeatWardScoresResponse:
    try:
        return get_historical_heat_ward_scores(season=season, year=year, corporation=corporation)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/ward/{ward_uid}", response_model=HistoricalHeatUnitDetailResponse)
def historical_heat_ward_detail(ward_uid: str) -> HistoricalHeatUnitDetailResponse:
    try:
        return get_historical_heat_ward_detail(ward_uid)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/grid/{h3_index}", response_model=HistoricalHeatUnitDetailResponse)
def historical_heat_grid_detail(h3_index: str) -> HistoricalHeatUnitDetailResponse:
    try:
        return get_historical_heat_grid_cell_detail(h3_index)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/compare", response_model=HistoricalHeatComparisonResponse)
def historical_heat_compare(
    scope: Literal["gba_ward", "h3_r8_cell"] = Query(...),
    unit_a: str = Query(...),
    unit_b: str = Query(...),
) -> HistoricalHeatComparisonResponse:
    try:
        return compare_historical_heat_units(scope=scope, unit_a_id=unit_a, unit_b_id=unit_b)
    except Exception as exc:
        raise _handle_err(exc) from exc
