"""Stage 7 — FastAPI Routes for Bengaluru GBA 369-Ward Adaptation Prioritisation Engine."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.services.adaptation_prioritisation import (
    AdaptationPriorityCorporationsResponse,
    AdaptationPriorityWardsResponse,
    WardAdaptationPriorityDetailResponse,
    WardSensitivityResponse,
    get_adaptation_priority_corporations,
    get_adaptation_priority_methodology,
    get_adaptation_priority_ward_detail,
    get_adaptation_priority_ward_sensitivity,
    get_adaptation_priority_wards,
)
from app.services.climate_data.ssp_resolution import UnsupportedScenarioError
from app.services.urban_ward_aggregation import (
    GbaWardAssetIntegrityError,
    WardNotFoundError,
)

router = APIRouter(
    prefix="/api/adaptation-priority",
    tags=["adaptation-priority"],
)


@router.get("/wards", response_model=AdaptationPriorityWardsResponse)
def list_adaptation_priority_wards_endpoint(
    year: int = Query(default=2050, ge=2021, le=2100),
    scenario: str = Query(default="ssp245"),
    model: str | None = Query(default=None),
    month: int = Query(default=4, ge=1, le=12),
    corporation: str | None = Query(default=None),
) -> AdaptationPriorityWardsResponse:
    try:
        return get_adaptation_priority_wards(
            year=year,
            scenario=scenario,
            model=model,
            month=month,
            corporation=corporation,
        )
    except UnsupportedScenarioError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except GbaWardAssetIntegrityError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/corporations", response_model=AdaptationPriorityCorporationsResponse)
def list_adaptation_priority_corporations_endpoint(
    year: int = Query(default=2050, ge=2021, le=2100),
    scenario: str = Query(default="ssp245"),
    model: str | None = Query(default=None),
    month: int = Query(default=4, ge=1, le=12),
) -> AdaptationPriorityCorporationsResponse:
    try:
        return get_adaptation_priority_corporations(
            year=year,
            scenario=scenario,
            model=model,
            month=month,
        )
    except UnsupportedScenarioError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except GbaWardAssetIntegrityError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/methodology")
def get_adaptation_priority_methodology_endpoint() -> dict[str, object]:
    return get_adaptation_priority_methodology()


@router.get("/wards/{ward_uid}", response_model=WardAdaptationPriorityDetailResponse)
def get_adaptation_priority_ward_detail_endpoint(
    ward_uid: str,
    year: int = Query(default=2050, ge=2021, le=2100),
    scenario: str = Query(default="ssp245"),
    model: str | None = Query(default=None),
    month: int = Query(default=4, ge=1, le=12),
) -> WardAdaptationPriorityDetailResponse:
    try:
        return get_adaptation_priority_ward_detail(
            ward_uid,
            year=year,
            scenario=scenario,
            model=model,
            month=month,
        )
    except WardNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"GBA ward not found: {ward_uid}") from exc
    except UnsupportedScenarioError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except GbaWardAssetIntegrityError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/wards/{ward_uid}/sensitivity", response_model=WardSensitivityResponse)
def get_adaptation_priority_ward_sensitivity_endpoint(
    ward_uid: str,
    year: int = Query(default=2050, ge=2021, le=2100),
    scenario: str = Query(default="ssp245"),
    model: str | None = Query(default=None),
    month: int = Query(default=4, ge=1, le=12),
) -> WardSensitivityResponse:
    try:
        return get_adaptation_priority_ward_sensitivity(
            ward_uid,
            year=year,
            scenario=scenario,
            model=model,
            month=month,
        )
    except WardNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"GBA ward not found: {ward_uid}") from exc
    except UnsupportedScenarioError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except GbaWardAssetIntegrityError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
