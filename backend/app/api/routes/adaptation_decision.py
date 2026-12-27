"""Stage 17 — FastAPI routes for Urban Adaptation Decision Intelligence."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.services.adaptation_decision_intelligence import (
    ThreeWardDemonstrationResponse,
    WardAdaptationDecisionResponse,
    WardDecisionComparisonResponse,
    build_three_ward_demonstration,
    compare_ward_adaptation_decisions,
    get_ward_adaptation_decision,
)
from app.services.climate_data.ssp_resolution import UnsupportedScenarioError
from app.services.urban_ward_aggregation import WardNotFoundError

router = APIRouter(prefix="/api/adaptation-decision", tags=["adaptation-decision"])


@router.get("/demonstration", response_model=ThreeWardDemonstrationResponse)
def adaptation_decision_three_ward_demonstration(
    year: int = Query(default=2050, ge=2021, le=2100),
    scenario: str = Query(default="ssp245", min_length=3, max_length=32),
    model: str | None = Query(default=None, max_length=64),
    month: int | None = Query(default=4, ge=1, le=12),
) -> ThreeWardDemonstrationResponse:
    try:
        return build_three_ward_demonstration(
            year=year, scenario=scenario, model=model, month=month
        )
    except WardNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (UnsupportedScenarioError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/wards/{ward_uid}", response_model=WardAdaptationDecisionResponse)
def adaptation_decision_ward(
    ward_uid: str,
    year: int = Query(default=2050, ge=2021, le=2100),
    scenario: str = Query(default="ssp245", min_length=3, max_length=32),
    model: str | None = Query(default=None, max_length=64),
    month: int | None = Query(default=4, ge=1, le=12),
) -> WardAdaptationDecisionResponse:
    try:
        return get_ward_adaptation_decision(
            ward_uid, year=year, scenario=scenario, model=model, month=month
        )
    except WardNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (UnsupportedScenarioError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/compare", response_model=WardDecisionComparisonResponse)
def adaptation_decision_compare(
    ward_a: str = Query(..., description="Primary GBA ward UID"),
    ward_b: str = Query(..., description="Comparison GBA ward UID"),
    year: int = Query(default=2050, ge=2021, le=2100),
    scenario: str = Query(default="ssp245", min_length=3, max_length=32),
    model: str | None = Query(default=None, max_length=64),
    month: int | None = Query(default=4, ge=1, le=12),
) -> WardDecisionComparisonResponse:
    try:
        return compare_ward_adaptation_decisions(
            ward_a, ward_b, year=year, scenario=scenario, model=model, month=month
        )
    except WardNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (UnsupportedScenarioError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
