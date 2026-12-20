"""Phase 1 — Live Environmental Intelligence Service (Weather + Air Quality).

Integrates Open-Meteo Weather and Air Quality APIs with Future Cities AI's
H3 r8 spatial infrastructure and Bengaluru neighbourhood lookup.

Scientific honesty & spatial resolution notes:
- Open-Meteo weather and air-quality values are gridded, model-derived atmospheric
  fields (typically ~1-11 km NWP weather grids and ~10-40 km CAMS/regional air-quality
  grids), NOT direct in-situ ground sensor measurements at individual H3 r8 cells.
- This service does NOT interpolate weather or AQI across H3 cells and explicitly
  exposes source attribution, resolved coordinates, timestamps, cache freshness,
  and spatial-resolution limitations on every response.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import math
import os
import time
from typing import Any, Callable, Literal, Sequence

import h3
from pydantic import BaseModel, Field

from app.services.providers.open_meteo_client import (
    OpenMeteoClient,
    OpenMeteoProviderError,
    OpenMeteoTimeoutError,
)

DEFAULT_LIVE_ENV_CACHE_TTL_SECONDS = 600.0
MAX_BENGALURU_BATCH_CELLS = 25

SPATIAL_LIMITATION_NOTE = (
    "Weather and air-quality values are gridded, model-derived atmospheric estimates from "
    "Open-Meteo (NWP weather models ~1-11 km; CAMS/regional air-quality models ~10-40 km), "
    "NOT direct ground-sensor measurements at individual H3 r8 cells (~0.74 km^2). "
    "No spatial interpolation across H3 cells is performed."
)

# Canonical Bengaluru neighbourhood centroids for fast offline resolution
BENGALURU_NEIGHBOURHOOD_CENTROIDS: dict[str, tuple[float, float, str]] = {
    "bengaluru": (12.9716, 77.5946, "Bengaluru Central"),
    "bangalore": (12.9716, 77.5946, "Bengaluru Central"),
    "bengaluru central": (12.9716, 77.5946, "Bengaluru Central"),
    "whitefield": (12.9698, 77.7499, "Whitefield"),
    "koramangala": (12.9352, 77.6245, "Koramangala"),
    "indiranagar": (12.9784, 77.6408, "Indiranagar"),
    "jayanagar": (12.9308, 77.5838, "Jayanagar"),
    "hebbal": (13.0358, 77.5970, "Hebbal"),
    "electronic city": (12.8399, 77.6770, "Electronic City"),
    "yelahanka": (13.1007, 77.5963, "Yelahanka"),
    "malleshwaram": (13.0031, 77.5643, "Malleshwaram"),
    "hsr layout": (12.9116, 77.6389, "HSR Layout"),
    "marathahalli": (12.9591, 77.6974, "Marathahalli"),
    "jp nagar": (12.9063, 77.5857, "JP Nagar"),
    "btm layout": (12.9166, 77.6101, "BTM Layout"),
    "bellandur": (12.9259, 77.6762, "Bellandur"),
    "sarjapur": (12.9107, 77.6845, "Sarjapur Road"),
    "rajajinagar": (12.9982, 77.5530, "Rajajinagar"),
    "banashankari": (12.9255, 77.5468, "Banashankari"),
    "kengeri": (12.9077, 77.4854, "Kengeri"),
}


class InvalidLocationQueryError(ValueError):
    """Raised when coordinates, H3 index, or neighbourhood query is invalid."""


# ---------------------------------------------------------------------------
# Pydantic Response Schemas
# ---------------------------------------------------------------------------


class CurrentWeatherData(BaseModel):
    status: Literal["available", "partial", "unavailable"]
    observation_time_utc: str | None = None
    temperature_2m_c: float | None = None
    apparent_temperature_c: float | None = None
    relative_humidity_pct: float | None = None
    wind_speed_10m_kmh: float | None = None
    wind_direction_10m_deg: float | None = None
    precipitation_mm: float | None = None
    cloud_cover_pct: float | None = None
    units: dict[str, str] = Field(
        default_factory=lambda: {
            "temperature_2m_c": "°C",
            "apparent_temperature_c": "°C",
            "relative_humidity_pct": "%",
            "wind_speed_10m_kmh": "km/h",
            "wind_direction_10m_deg": "°",
            "precipitation_mm": "mm",
            "cloud_cover_pct": "%",
        }
    )
    unavailable_variables: list[str] = Field(default_factory=list)
    provider: str = "Open-Meteo Weather API"
    error: str | None = None


class CurrentAirQualityData(BaseModel):
    status: Literal["available", "partial", "unavailable"]
    observation_time_utc: str | None = None
    us_aqi: float | None = None
    european_aqi: float | None = None
    pm2_5_ug_m3: float | None = None
    pm10_ug_m3: float | None = None
    nitrogen_dioxide_ug_m3: float | None = None
    ozone_ug_m3: float | None = None
    units: dict[str, str] = Field(
        default_factory=lambda: {
            "us_aqi": "US EPA AQI (0-500 scale)",
            "european_aqi": "European EEA AQI (0-100+ scale)",
            "pm2_5_ug_m3": "µg/m³",
            "pm10_ug_m3": "µg/m³",
            "nitrogen_dioxide_ug_m3": "µg/m³",
            "ozone_ug_m3": "µg/m³",
        }
    )
    aqi_scale_note: str = (
        "US AQI (0-500 EPA scale) and European AQI (0-100+ EEA scale) use different "
        "breakpoints and are reported separately."
    )
    unavailable_variables: list[str] = Field(default_factory=list)
    provider: str = "Open-Meteo Air Quality API"
    error: str | None = None


class SpatialResolutionInfo(BaseModel):
    input_mode: Literal["coordinates", "h3_cell", "neighbourhood"]
    latitude: float
    longitude: float
    h3_index: str | None = None
    h3_resolution: int | None = None
    neighbourhood: str | None = None
    provider_grid_latitude: float | None = None
    provider_grid_longitude: float | None = None
    spatial_limitations: str = SPATIAL_LIMITATION_NOTE


class DataFreshnessInfo(BaseModel):
    retrieved_at_utc: str
    cache_hit: bool
    cache_age_seconds: float
    cache_ttl_seconds: float
    overall_status: Literal["available", "partial", "unavailable"]


class LiveEnvironmentCurrentResponse(BaseModel):
    spatial: SpatialResolutionInfo
    weather: CurrentWeatherData
    air_quality: CurrentAirQualityData
    freshness: DataFreshnessInfo
    attribution: list[str] = Field(
        default_factory=lambda: [
            "Weather data by Open-Meteo.com (https://open-meteo.com/) under CC BY 4.0.",
            "Air quality data by Open-Meteo.com / Copernicus Atmosphere Monitoring Service (CAMS).",
        ]
    )


class BengaluruH3LiveEnvironmentResponse(BaseModel):
    city: str = "bengaluru"
    h3_resolution: int = 8
    total_cells: int
    available_cells: int
    spatial_limitations: str = SPATIAL_LIMITATION_NOTE
    cells: list[LiveEnvironmentCurrentResponse]


# ---------------------------------------------------------------------------
# Helpers & Configurable In-Memory TTL Cache
# ---------------------------------------------------------------------------


def _safe_float(val: Any) -> float | None:
    if val is None:
        return None
    try:
        f = float(val)
        return None if not math.isfinite(f) else round(f, 3)
    except (TypeError, ValueError):
        return None


def _get_cache_ttl_seconds(override: float | None = None) -> float:
    if override is not None:
        return max(0.0, float(override))
    return max(
        0.0,
        float(os.getenv("LIVE_ENVIRONMENT_CACHE_TTL_SECONDS", str(DEFAULT_LIVE_ENV_CACHE_TTL_SECONDS))),
    )


def resolve_spatial_query(
    *,
    latitude: float | None = None,
    longitude: float | None = None,
    h3_index: str | None = None,
    neighbourhood: str | None = None,
) -> SpatialResolutionInfo:
    """Resolve coordinates, H3 cell centroid, or Bengaluru neighbourhood into validated lat/lon."""
    if h3_index is not None and h3_index.strip():
        cid = h3_index.strip()
        if not h3.is_valid_cell(cid):
            raise InvalidLocationQueryError(f"Invalid H3 cell identifier: '{cid}'.")
        lat, lon = h3.cell_to_latlng(cid)
        res = int(h3.get_resolution(cid))
        return SpatialResolutionInfo(
            input_mode="h3_cell",
            latitude=round(float(lat), 6),
            longitude=round(float(lon), 6),
            h3_index=cid,
            h3_resolution=res,
        )

    if latitude is not None or longitude is not None:
        if latitude is None or longitude is None:
            raise InvalidLocationQueryError("Both latitude and longitude must be provided together.")
        lat_f = float(latitude)
        lon_f = float(longitude)
        if not (math.isfinite(lat_f) and math.isfinite(lon_f)):
            raise InvalidLocationQueryError("Latitude and longitude must be finite numbers.")
        if not (-90.0 <= lat_f <= 90.0):
            raise InvalidLocationQueryError(f"Latitude out of range [-90, 90]: {lat_f}")
        if not (-180.0 <= lon_f <= 180.0):
            raise InvalidLocationQueryError(f"Longitude out of range [-180, 180]: {lon_f}")
        derived_h3 = h3.latlng_to_cell(lat_f, lon_f, 8)
        return SpatialResolutionInfo(
            input_mode="coordinates",
            latitude=round(lat_f, 6),
            longitude=round(lon_f, 6),
            h3_index=derived_h3,
            h3_resolution=8,
        )

    if neighbourhood is not None and neighbourhood.strip():
        key = neighbourhood.strip().lower()
        if key in BENGALURU_NEIGHBOURHOOD_CENTROIDS:
            lat, lon, label = BENGALURU_NEIGHBOURHOOD_CENTROIDS[key]
            derived_h3 = h3.latlng_to_cell(lat, lon, 8)
            return SpatialResolutionInfo(
                input_mode="neighbourhood",
                latitude=lat,
                longitude=lon,
                h3_index=derived_h3,
                h3_resolution=8,
                neighbourhood=label,
            )
        raise InvalidLocationQueryError(
            f"Unknown Bengaluru neighbourhood '{neighbourhood}'. Provide latitude/longitude, "
            f"a valid H3 cell index, or a supported Bengaluru neighbourhood."
        )

    raise InvalidLocationQueryError(
        "Provide latitude & longitude, an H3 cell index (h3_index), or a Bengaluru neighbourhood."
    )


def _parse_weather_payload(payload: dict[str, Any]) -> tuple[CurrentWeatherData, float | None, float | None]:
    curr = payload.get("current") if isinstance(payload.get("current"), dict) else {}
    field_map = {
        "temperature_2m_c": "temperature_2m",
        "apparent_temperature_c": "apparent_temperature",
        "relative_humidity_pct": "relative_humidity_2m",
        "wind_speed_10m_kmh": "wind_speed_10m",
        "wind_direction_10m_deg": "wind_direction_10m",
        "precipitation_mm": "precipitation",
        "cloud_cover_pct": "cloud_cover",
    }
    parsed: dict[str, float | None] = {}
    missing: list[str] = []
    for target_field, src_key in field_map.items():
        val = _safe_float(curr.get(src_key))
        parsed[target_field] = val
        if val is None:
            missing.append(target_field)

    n_ok = len(field_map) - len(missing)
    status: Literal["available", "partial", "unavailable"] = (
        "available" if len(missing) == 0 else ("partial" if n_ok > 0 else "unavailable")
    )
    obs_time = str(curr["time"]) if curr.get("time") is not None else None
    grid_lat = _safe_float(payload.get("latitude"))
    grid_lon = _safe_float(payload.get("longitude"))
    return (
        CurrentWeatherData(
            status=status,
            observation_time_utc=obs_time,
            unavailable_variables=missing,
            **parsed,
        ),
        grid_lat,
        grid_lon,
    )


def _parse_air_quality_payload(payload: dict[str, Any]) -> CurrentAirQualityData:
    curr = payload.get("current") if isinstance(payload.get("current"), dict) else {}
    field_map = {
        "us_aqi": "us_aqi",
        "european_aqi": "european_aqi",
        "pm2_5_ug_m3": "pm2_5",
        "pm10_ug_m3": "pm10",
        "nitrogen_dioxide_ug_m3": "nitrogen_dioxide",
        "ozone_ug_m3": "ozone",
    }
    parsed: dict[str, float | None] = {}
    missing: list[str] = []
    for target_field, src_key in field_map.items():
        val = _safe_float(curr.get(src_key))
        parsed[target_field] = val
        if val is None:
            missing.append(target_field)

    n_ok = len(field_map) - len(missing)
    status: Literal["available", "partial", "unavailable"] = (
        "available" if len(missing) == 0 else ("partial" if n_ok > 0 else "unavailable")
    )
    obs_time = str(curr["time"]) if curr.get("time") is not None else None
    return CurrentAirQualityData(
        status=status,
        observation_time_utc=obs_time,
        unavailable_variables=missing,
        **parsed,
    )


class LiveEnvironmentService:
    """Async service combining Open-Meteo Weather & Air Quality with TTL caching."""

    def __init__(
        self,
        *,
        client: OpenMeteoClient | None = None,
        cache_ttl_seconds: float | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.client = client or OpenMeteoClient()
        self.cache_ttl_seconds = cache_ttl_seconds
        self._clock = clock
        self._cache: dict[tuple[float, float], tuple[float, dict[str, Any]]] = {}

    def clear_cache(self) -> None:
        self._cache.clear()

    async def get_current_environment(
        self,
        *,
        latitude: float | None = None,
        longitude: float | None = None,
        h3_index: str | None = None,
        neighbourhood: str | None = None,
        force_refresh: bool = False,
    ) -> LiveEnvironmentCurrentResponse:
        spatial = resolve_spatial_query(
            latitude=latitude,
            longitude=longitude,
            h3_index=h3_index,
            neighbourhood=neighbourhood,
        )
        ttl = _get_cache_ttl_seconds(self.cache_ttl_seconds)
        # Round cache key to 3 decimal places (~110 m, much finer than Open-Meteo grid)
        cache_key = (round(spatial.latitude, 3), round(spatial.longitude, 3))
        now_mono = self._clock()

        if not force_refresh and ttl > 0 and cache_key in self._cache:
            cached_mono, entry = self._cache[cache_key]
            age = now_mono - cached_mono
            if age < ttl:
                spatial_with_grid = spatial.model_copy(
                    update={
                        "provider_grid_latitude": entry["grid_lat"],
                        "provider_grid_longitude": entry["grid_lon"],
                    }
                )
                return LiveEnvironmentCurrentResponse(
                    spatial=spatial_with_grid,
                    weather=entry["weather"],
                    air_quality=entry["air_quality"],
                    freshness=DataFreshnessInfo(
                        retrieved_at_utc=entry["retrieved_at_utc"],
                        cache_hit=True,
                        cache_age_seconds=round(age, 2),
                        cache_ttl_seconds=ttl,
                        overall_status=entry["overall_status"],
                    ),
                )

        # Fetch weather and air quality concurrently with independent graceful failure handling
        weather_res, aq_res = await asyncio.gather(
            self.client.fetch_current_weather(latitude=spatial.latitude, longitude=spatial.longitude),
            self.client.fetch_current_air_quality(latitude=spatial.latitude, longitude=spatial.longitude),
            return_exceptions=True,
        )

        grid_lat: float | None = None
        grid_lon: float | None = None

        if isinstance(weather_res, Exception):
            err_kind = "timeout" if isinstance(weather_res, OpenMeteoTimeoutError) else "provider_error"
            weather = CurrentWeatherData(
                status="unavailable",
                unavailable_variables=[
                    "temperature_2m_c",
                    "apparent_temperature_c",
                    "relative_humidity_pct",
                    "wind_speed_10m_kmh",
                    "wind_direction_10m_deg",
                    "precipitation_mm",
                    "cloud_cover_pct",
                ],
                error=f"{err_kind}: {weather_res}",
            )
        else:
            weather, grid_lat, grid_lon = _parse_weather_payload(weather_res)

        if isinstance(aq_res, Exception):
            err_kind = "timeout" if isinstance(aq_res, OpenMeteoTimeoutError) else "provider_error"
            air_quality = CurrentAirQualityData(
                status="unavailable",
                unavailable_variables=[
                    "us_aqi",
                    "european_aqi",
                    "pm2_5_ug_m3",
                    "pm10_ug_m3",
                    "nitrogen_dioxide_ug_m3",
                    "ozone_ug_m3",
                ],
                error=f"{err_kind}: {aq_res}",
            )
        else:
            air_quality = _parse_air_quality_payload(aq_res)

        if weather.status == "unavailable" and air_quality.status == "unavailable":
            overall: Literal["available", "partial", "unavailable"] = "unavailable"
        elif weather.status == "available" and air_quality.status == "available":
            overall = "available"
        else:
            overall = "partial"

        retrieved_at_utc = datetime.now(timezone.utc).isoformat()
        spatial_with_grid = spatial.model_copy(
            update={
                "provider_grid_latitude": grid_lat,
                "provider_grid_longitude": grid_lon,
            }
        )

        # Cache only when at least one provider returned data (do not cache total outages)
        if ttl > 0 and overall != "unavailable":
            self._cache[cache_key] = (
                now_mono,
                {
                    "weather": weather,
                    "air_quality": air_quality,
                    "grid_lat": grid_lat,
                    "grid_lon": grid_lon,
                    "retrieved_at_utc": retrieved_at_utc,
                    "overall_status": overall,
                },
            )

        return LiveEnvironmentCurrentResponse(
            spatial=spatial_with_grid,
            weather=weather,
            air_quality=air_quality,
            freshness=DataFreshnessInfo(
                retrieved_at_utc=retrieved_at_utc,
                cache_hit=False,
                cache_age_seconds=0.0,
                cache_ttl_seconds=ttl,
                overall_status=overall,
            ),
        )

    async def get_bengaluru_h3_environment(
        self,
        *,
        h3_indices: Sequence[str] | None = None,
        neighbourhood: str | None = None,
        force_refresh: bool = False,
    ) -> BengaluruH3LiveEnvironmentResponse:
        target_cells: list[str] = []
        if h3_indices:
            seen: set[str] = set()
            for raw_id in h3_indices:
                cid = str(raw_id).strip()
                if cid and cid not in seen:
                    if not h3.is_valid_cell(cid):
                        raise InvalidLocationQueryError(f"Invalid H3 cell identifier: '{cid}'.")
                    seen.add(cid)
                    target_cells.append(cid)
            if len(target_cells) > MAX_BENGALURU_BATCH_CELLS:
                raise InvalidLocationQueryError(
                    f"At most {MAX_BENGALURU_BATCH_CELLS} H3 cells may be queried per request."
                )
        elif neighbourhood:
            resolved = resolve_spatial_query(neighbourhood=neighbourhood)
            assert resolved.h3_index is not None
            target_cells = [resolved.h3_index]
        else:
            raise InvalidLocationQueryError(
                "Provide h3_indices or a Bengaluru neighbourhood name."
            )

        results: list[LiveEnvironmentCurrentResponse] = []
        for cid in target_cells:
            res = await self.get_current_environment(
                h3_index=cid, force_refresh=force_refresh
            )
            results.append(res)

        avail = sum(1 for r in results if r.freshness.overall_status != "unavailable")
        return BengaluruH3LiveEnvironmentResponse(
            total_cells=len(results),
            available_cells=avail,
            cells=results,
        )


_LIVE_ENV_SERVICE: LiveEnvironmentService | None = None


def get_live_environment_service() -> LiveEnvironmentService:
    global _LIVE_ENV_SERVICE
    if _LIVE_ENV_SERVICE is None:
        _LIVE_ENV_SERVICE = LiveEnvironmentService()
    return _LIVE_ENV_SERVICE


def set_live_environment_service_for_tests(service: LiveEnvironmentService | None) -> None:
    global _LIVE_ENV_SERVICE
    _LIVE_ENV_SERVICE = service
