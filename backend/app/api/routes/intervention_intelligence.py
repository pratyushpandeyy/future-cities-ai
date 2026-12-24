"""Stage 8 — FastAPI Routes for Evidence-Backed Intervention Intelligence."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.services.climate_data.ssp_resolution import UnsupportedScenarioError
from app.services.intervention_intelligence import (
    CrossWardInterventionComparisonResponse,
    InterventionDefinition,
    InterventionsListResponse,
    WardInterventionRationaleResponse,
    WardInterventionsResponse,
    compare_intervention_across_wards,
    get_intervention_definition,
    get_ward_intervention_rationale,
    get_ward_interventions,
    list_interventions,
)
from app.services.urban_ward_aggregation import (
    GbaWardAssetIntegrityError,
    WardNotFoundError,
)

router = APIRouter(
    prefix="/api/interventions",
    tags=["intervention-intelligence"],
)


@router.get("", response_model=InterventionsListResponse)
def list_interventions_endpoint(
    category: str | None = Query(default=None),
    time_horizon: str | None = Query(default=None),
) -> InterventionsListResponse:
    return list_interventions(category=category, time_horizon=time_horizon)


@router.get("/compare", response_model=CrossWardInterventionComparisonResponse)
def compare_intervention_across_wards_endpoint(
    intervention_id: str = Query(..., description="Stable intervention_id to compare across wards"),
    year: int = Query(default=2050, ge=2021, le=2100),
    scenario: str = Query(default="ssp245"),
    model: str | None = Query(default=None),
    month: int = Query(default=4, ge=1, le=12),
    corporation: str | None = Query(default=None),
    ward_uids: str | None = Query(default=None, description="Optional comma-separated GBA ward UIDs"),
) -> CrossWardInterventionComparisonResponse:
    try:
        parsed_uids = [u.strip() for u in ward_uids.split(",") if u.strip()] if ward_uids else None
        return compare_intervention_across_wards(
            intervention_id,
            year=year,
            scenario=scenario,
            model=model,
            month=month,
            corporation=corporation,
            ward_uids=parsed_uids,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except UnsupportedScenarioError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except GbaWardAssetIntegrityError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/wards/{ward_uid}", response_model=WardInterventionsResponse)
def get_ward_interventions_endpoint(
    ward_uid: str,
    year: int = Query(default=2050, ge=2021, le=2100),
    scenario: str = Query(default="ssp245"),
    model: str | None = Query(default=None),
    month: int = Query(default=4, ge=1, le=12),
) -> WardInterventionsResponse:
    try:
        return get_ward_interventions(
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


@router.get(
    "/wards/{ward_uid}/{intervention_id}/rationale",
    response_model=WardInterventionRationaleResponse,
)
def get_ward_intervention_rationale_endpoint(
    ward_uid: str,
    intervention_id: str,
    year: int = Query(default=2050, ge=2021, le=2100),
    scenario: str = Query(default="ssp245"),
    model: str | None = Query(default=None),
    month: int = Query(default=4, ge=1, le=12),
) -> WardInterventionRationaleResponse:
    try:
        return get_ward_intervention_rationale(
            ward_uid,
            intervention_id,
            year=year,
            scenario=scenario,
            model=model,
            month=month,
        )
    except WardNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"GBA ward not found: {ward_uid}") from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except UnsupportedScenarioError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except GbaWardAssetIntegrityError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/{intervention_id}", response_model=InterventionDefinition)
def get_intervention_detail_endpoint(intervention_id: str) -> InterventionDefinition:
    try:
        return get_intervention_definition(intervention_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
