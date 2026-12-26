"""Stage 12.4 — FastAPI routes for Metropolitan Administrative Geography."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Response

from app.services.metro_admin_geography import (
    AdminBoundariesResponse,
    AdminLevelsCatalogResponse,
    MetroAdminAssetIntegrityError,
    get_admin_boundaries,
    get_admin_levels_catalog,
    parse_bbox_param,
)

router = APIRouter(prefix="/api/admin-geography", tags=["admin-geography"])


@router.get("/levels", response_model=AdminLevelsCatalogResponse)
def admin_geography_levels(response: Response) -> AdminLevelsCatalogResponse:
    try:
        response.headers["Cache-Control"] = "public, max-age=86400"
        return get_admin_levels_catalog()
    except MetroAdminAssetIntegrityError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/boundaries", response_model=AdminBoundariesResponse)
def admin_geography_boundaries(
    response: Response,
    level: str = Query(
        ...,
        description="Administrative level: gba_ward, municipality, gram_panchayat, village, or taluk.",
    ),
    bbox: str | None = Query(
        default=None,
        description="Optional WGS84 bounding box filter: min_lon,min_lat,max_lon,max_lat.",
    ),
    outside_gba_only: bool = Query(
        default=False,
        description="If true, return only administrative units extending outside GBA limits.",
    ),
) -> AdminBoundariesResponse:
    try:
        parsed_bbox = parse_bbox_param(bbox)
        result = get_admin_boundaries(
            level=level,
            bbox=parsed_bbox,
            outside_gba_only=outside_gba_only,
        )
        response.headers["Cache-Control"] = "public, max-age=86400"
        return result
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except MetroAdminAssetIntegrityError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
