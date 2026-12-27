from contextlib import asynccontextmanager
import json
import logging
import os
import threading
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse

from app.api.routes.adaptation_decision import (
    router as adaptation_decision_router,
)
from app.api.routes.adaptation_prioritisation import (
    router as adaptation_prioritisation_router,
)
from app.api.routes.admin import router as admin_router
from app.api.routes.advisor import router as advisor_router
from app.api.routes.climate import router as climate_router
from app.api.routes.data_pipeline import router as data_pipeline_router
from app.api.routes.explain import router as explain_router
from app.api.routes.environment import router as environment_router
from app.api.routes.health import router as health_router
from app.api.routes.intervention_intelligence import (
    router as intervention_intelligence_router,
)
from app.api.routes.admin_analytics import (
    router as admin_analytics_router,
)
from app.api.routes.air_quality import router as air_quality_router
from app.api.routes.multi_hazard import router as multi_hazard_router
from app.api.routes.historical_heat import router as historical_heat_router
from app.api.routes.metro_admin_geography import (
    router as metro_admin_geography_router,
)
from app.api.routes.rag import router as rag_router
from app.api.routes.region import router as region_router
from app.api.routes.recommendations import router as recommendations_router
from app.api.routes.saved_scenarios import router as saved_scenarios_router
from app.api.routes.scenario import router as scenario_router
from app.api.routes.search import router as search_router
from app.api.routes.spatial import router as spatial_router
from app.api.routes.spatial_heat import router as spatial_heat_router
from app.api.routes.urban_accessibility import router as urban_accessibility_router
from app.api.routes.urban_attributes import router as urban_attributes_router
from app.api.routes.urban_grid import router as urban_grid_router
from app.api.routes.urban_climate import router as urban_climate_router
from app.api.routes.urban_environment import router as urban_environment_router
from app.api.routes.urban_intelligence import router as urban_intelligence_router
from app.api.routes.urban_lst import router as urban_lst_router
from app.api.routes.urban_network import router as urban_network_router
from app.api.routes.urban_vulnerability import router as urban_vulnerability_router
from app.api.routes.urban_wards import router as urban_wards_router
from app.api.routes.urban_weather import router as urban_weather_router

logger = logging.getLogger("future_cities_ai.api")
if not logger.handlers:
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper())


def _resolve_allowed_origins() -> list[str]:
    raw = os.getenv("ALLOWED_ORIGINS") or os.getenv("FRONTEND_ORIGIN") or ""
    parsed = [o.strip() for o in raw.split(",") if o.strip()]
    defaults = ["http://localhost:3000", "http://127.0.0.1:3000"]
    for d in defaults:
        if d not in parsed:
            parsed.append(d)
    return parsed


def _warm_static_deployment_stores() -> None:
    """Pre-load lightweight, checksum-verified Bengaluru static deployment stores once at startup."""
    if os.getenv("SKIP_STARTUP_WARMUP", "").strip().lower() in {"1", "true", "yes"}:
        return
    started = time.perf_counter()
    try:
        from app.services.climate_data.bengaluru_climate_store import (
            get_bengaluru_climate_store,
        )
        from app.services.urban_accessibility_store import (
            get_urban_accessibility_grid_scores,
        )
        from app.services.urban_grid import get_urban_grid
        from app.services.urban_lst_serving import get_urban_lst_service
        from app.services.urban_vulnerability import _get_static_env_r8_store
        from app.services.urban_ward_aggregation import (
            _cached_static_h3_maps,
            get_bengaluru_gba_ward_store,
        )

        get_urban_grid("bengaluru", 8)
        get_bengaluru_gba_ward_store()
        get_urban_lst_service()
        get_urban_accessibility_grid_scores(location="bengaluru", h3_resolution=8, limit=5000)
        _cached_static_h3_maps()
        get_bengaluru_climate_store()
        _get_static_env_r8_store()
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
        logger.info(
            json.dumps(
                {
                    "event": "startup_static_stores_warmed",
                    "latency_ms": elapsed_ms,
                }
            )
        )
    except Exception:
        logger.warning(
            "Startup static store warm-up skipped or partially failed; stores will lazy-load on demand.",
            exc_info=True,
        )


def _warm_secondary_analytical_stores_background() -> None:
    """Warm deterministic local analytical caches (Stages 13, 15, 16) in a daemon thread.

    Never pre-fetches live upstream weather/air-quality feeds so live freshness
    semantics and error handling remain untouched.
    """
    started = time.perf_counter()
    try:
        from app.services.historical_heat_intelligence import get_historical_heat_overview
        from app.services.spatial_heat_analysis import (
            get_robust_heat_relationships,
            get_spatial_autocorrelation_summary,
            get_urban_peri_urban_analysis,
        )
        from app.services.urban_attribute_intelligence import (
            get_heat_attribute_correlations,
        )

        get_historical_heat_overview()
        get_heat_attribute_correlations(scope="gba_wards")
        get_spatial_autocorrelation_summary(scope="gba_wards")
        get_urban_peri_urban_analysis()
        get_robust_heat_relationships(scope="gba_wards")
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
        logger.info(
            json.dumps(
                {
                    "event": "background_analytical_stores_warmed",
                    "latency_ms": elapsed_ms,
                }
            )
        )
    except Exception:
        logger.warning(
            "Background analytical store warm-up partially failed; caches will lazy-load on demand.",
            exc_info=True,
        )


@asynccontextmanager
async def _app_lifespan(_app: FastAPI):
    _warm_static_deployment_stores()
    if os.getenv("SKIP_STARTUP_WARMUP", "").strip().lower() not in {"1", "true", "yes"}:
        threading.Thread(
            target=_warm_secondary_analytical_stores_background,
            name="stage19-analytical-warmup",
            daemon=True,
        ).start()
    yield


app = FastAPI(title="Future Cities AI API", lifespan=_app_lifespan)

app.add_middleware(
    GZipMiddleware,
    minimum_size=1024,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_resolve_allowed_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def structured_request_logging_middleware(request: Request, call_next):
    req_id = uuid.uuid4().hex[:8]
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
        logger.exception(
            json.dumps(
                {
                    "event": "api_unhandled_error",
                    "request_id": req_id,
                    "method": request.method,
                    "path": request.url.path,
                    "latency_ms": elapsed_ms,
                }
            )
        )
        return JSONResponse(
            status_code=500,
            content={
                "detail": "Internal server error. Reference server logs with request_id.",
                "request_id": req_id,
            },
        )
    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
    response.headers["X-Request-ID"] = req_id
    response.headers["X-Process-Time-Ms"] = str(elapsed_ms)
    if request.url.path != "/health":
        logger.info(
            json.dumps(
                {
                    "event": "api_request",
                    "request_id": req_id,
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": response.status_code,
                    "latency_ms": elapsed_ms,
                }
            )
        )
    return response

app.include_router(health_router)
app.include_router(advisor_router)
app.include_router(search_router)
app.include_router(spatial_router)
app.include_router(spatial_heat_router)
app.include_router(urban_accessibility_router)
app.include_router(urban_attributes_router)
app.include_router(urban_grid_router)
app.include_router(urban_climate_router)
app.include_router(urban_environment_router)
app.include_router(urban_intelligence_router)
app.include_router(urban_lst_router)
app.include_router(urban_network_router)
app.include_router(urban_vulnerability_router)
app.include_router(urban_wards_router)
app.include_router(metro_admin_geography_router)
app.include_router(admin_analytics_router)
app.include_router(air_quality_router)
app.include_router(multi_hazard_router)
app.include_router(historical_heat_router)
app.include_router(adaptation_decision_router)
app.include_router(adaptation_prioritisation_router)
app.include_router(intervention_intelligence_router)
app.include_router(urban_weather_router)
app.include_router(scenario_router)
app.include_router(region_router)
app.include_router(admin_router)
app.include_router(climate_router)
app.include_router(data_pipeline_router)
app.include_router(environment_router)
app.include_router(explain_router)
app.include_router(recommendations_router)
app.include_router(saved_scenarios_router)
app.include_router(rag_router)
