"""Thin FastAPI routes for Bengaluru frozen LST ΔLST prediction models (Track A & Track B)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.services.urban_lst_inference import (
    InvalidInferenceInputError,
    ModelArtifactIntegrityError,
)
from app.services.urban_lst_serving import (
    DeploymentAssetIntegrityError,
    IncomingScenePredictionRequest,
    ModelTrackLiteral,
    UrbanLstModelsMetadataResponse,
    UrbanLstPredictionResponse,
    get_urban_lst_service,
)

router = APIRouter(prefix="/api/urban-lst", tags=["urban-lst"])


@router.get(
    "/models",
    response_model=UrbanLstModelsMetadataResponse,
)
def get_urban_lst_models() -> UrbanLstModelsMetadataResponse:
    """Return frozen Track A & Track B availability, versions, checksums, and schemas."""
    try:
        service = get_urban_lst_service()
        return service.get_models_metadata()
    except (ModelArtifactIntegrityError, DeploymentAssetIntegrityError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get(
    "/predictions",
    response_model=UrbanLstPredictionResponse,
)
def get_urban_lst_predictions(
    location: str = Query(default="bengaluru", min_length=1, max_length=100),
    track: ModelTrackLiteral = Query(default="auto"),
    scene_id: str | None = Query(default=None, max_length=128),
    h3_indices: str | None = Query(
        default=None,
        description="Optional comma-separated H3 r8 cell indices.",
    ),
    min_lon: float | None = Query(default=None, ge=-180.0, le=180.0),
    min_lat: float | None = Query(default=None, ge=-90.0, le=90.0),
    max_lon: float | None = Query(default=None, ge=-180.0, le=180.0),
    max_lat: float | None = Query(default=None, ge=-90.0, le=90.0),
    limit: int | None = Query(default=500, ge=1, le=5000),
    include_descriptive_morphology: bool = Query(default=False),
    allow_fallback: bool = Query(default=True),
) -> UrbanLstPredictionResponse:
    """Retrieve Bengaluru H3 r8 daytime Landsat ΔLST predictions with explicit track routing."""
    bbox_vals = (min_lon, min_lat, max_lon, max_lat)
    if any(v is not None for v in bbox_vals) and not all(v is not None for v in bbox_vals):
        raise HTTPException(
            status_code=400,
            detail="All four bbox parameters (min_lon, min_lat, max_lon, max_lat) must be provided together.",
        )
    bbox = (
        (float(min_lon), float(min_lat), float(max_lon), float(max_lat))
        if all(v is not None for v in bbox_vals)
        else None
    )
    parsed_h3 = (
        [s.strip() for s in h3_indices.split(",") if s.strip()]
        if h3_indices is not None
        else None
    )

    try:
        service = get_urban_lst_service()
        return service.get_predictions(
            location=location,
            requested_track=track,
            scene_id=scene_id,
            h3_indices=parsed_h3,
            bbox=bbox,
            limit=limit,
            include_descriptive_morphology=include_descriptive_morphology,
            allow_fallback=allow_fallback,
        )
    except InvalidInferenceInputError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (ModelArtifactIntegrityError, DeploymentAssetIntegrityError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post(
    "/predict-scene",
    response_model=UrbanLstPredictionResponse,
)
def predict_incoming_scene(
    payload: IncomingScenePredictionRequest,
) -> UrbanLstPredictionResponse:
    """Run Track A nowcasting on an incoming optical scene (with explicit Track B fallback if enabled)."""
    try:
        service = get_urban_lst_service()
        return service.predict_incoming_scene(payload)
    except InvalidInferenceInputError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (ModelArtifactIntegrityError, DeploymentAssetIntegrityError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
