from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.services.llm_client import is_llm_configured

router = APIRouter(tags=["health"])

BACKEND_ROOT = Path(__file__).resolve().parents[3]
REQUIRED_ASSETS: dict[str, Path] = {
    "gba_wards_manifest": BACKEND_ROOT / "data" / "deployment" / "bengaluru_gba_wards" / "manifest.json",
    "climate_manifest": BACKEND_ROOT / "data" / "deployment" / "bengaluru_climate" / "manifest.json",
    "lst_static_manifest": BACKEND_ROOT / "data" / "deployment" / "bengaluru_lst" / "bengaluru_static_h3_r8_v1_manifest.json",
    "accessibility_manifest": BACKEND_ROOT / "data" / "deployment" / "bengaluru_accessibility" / "manifest.json",
    "static_env_vulnerability_manifest": BACKEND_ROOT / "data" / "deployment" / "bengaluru_vulnerability" / "manifest.json",
    "adaptation_sensitivity_manifest": BACKEND_ROOT / "data" / "deployment" / "bengaluru_adaptation_priority" / "manifest.json",
    "track_a_model": BACKEND_ROOT / "models" / "bengaluru_lst" / "track_a_nowcasting_v1" / "model.cbm",
    "track_b_model": BACKEND_ROOT / "models" / "bengaluru_lst" / "track_b_static_v1" / "model.cbm",
}


@router.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
def readiness_check() -> JSONResponse:
    checks: dict[str, bool] = {
        name: path.is_file() for name, path in REQUIRED_ASSETS.items()
    }
    all_ready = all(checks.values())
    payload: dict[str, Any] = {
        "status": "ready" if all_ready else "degraded",
        "app_env": os.getenv("APP_ENV", "development"),
        "assets": checks,
        "llm_configured": is_llm_configured(),
        "llm_provider": os.getenv("LLM_PROVIDER", "gemini") if is_llm_configured() else "deterministic_fallback",
    }
    return JSONResponse(status_code=200 if all_ready else 503, content=payload)
