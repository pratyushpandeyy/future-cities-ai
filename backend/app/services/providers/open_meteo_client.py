"""Asynchronous Open-Meteo Weather & Air Quality API client.

Isolated external provider client with configurable endpoints and timeouts.
Contains no business logic, spatial resolution, or caching.
"""

from __future__ import annotations

import os
from typing import Any

import httpx

DEFAULT_OPEN_METEO_WEATHER_URL = "https://api.open-meteo.com/v1/forecast"
DEFAULT_OPEN_METEO_AIR_QUALITY_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
DEFAULT_OPEN_METEO_TIMEOUT_SECONDS = 8.0

WEATHER_CURRENT_VARIABLES: tuple[str, ...] = (
    "temperature_2m",
    "relative_humidity_2m",
    "apparent_temperature",
    "precipitation",
    "cloud_cover",
    "wind_speed_10m",
    "wind_direction_10m",
)

AIR_QUALITY_CURRENT_VARIABLES: tuple[str, ...] = (
    "us_aqi",
    "european_aqi",
    "pm2_5",
    "pm10",
    "nitrogen_dioxide",
    "ozone",
)


class OpenMeteoProviderError(RuntimeError):
    """Raised when an Open-Meteo HTTP request fails or returns invalid data."""


class OpenMeteoTimeoutError(OpenMeteoProviderError):
    """Raised when an Open-Meteo HTTP request exceeds its configured timeout."""


class OpenMeteoClient:
    """Async HTTP client for Open-Meteo Weather and Air Quality APIs."""

    def __init__(
        self,
        *,
        weather_url: str | None = None,
        air_quality_url: str | None = None,
        timeout_seconds: float | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.weather_url = weather_url or os.getenv(
            "OPEN_METEO_WEATHER_URL", DEFAULT_OPEN_METEO_WEATHER_URL
        )
        self.air_quality_url = air_quality_url or os.getenv(
            "OPEN_METEO_AIR_QUALITY_URL", DEFAULT_OPEN_METEO_AIR_QUALITY_URL
        )
        if timeout_seconds is not None:
            self.timeout_seconds = float(timeout_seconds)
        else:
            self.timeout_seconds = float(
                os.getenv("OPEN_METEO_TIMEOUT_SECONDS", str(DEFAULT_OPEN_METEO_TIMEOUT_SECONDS))
            )
        self._injected_client = http_client

    async def _get_json(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
        try:
            if self._injected_client is not None:
                resp = await self._injected_client.get(
                    url, params=params, timeout=self.timeout_seconds
                )
            else:
                async with httpx.AsyncClient(
                    timeout=self.timeout_seconds,
                    headers={"User-Agent": "FutureCitiesAI/1.0 (urban-climate-intelligence)"},
                ) as client:
                    resp = await client.get(url, params=params)
            resp.raise_for_status()
            payload = resp.json()
            if not isinstance(payload, dict):
                raise OpenMeteoProviderError("Unexpected non-object JSON payload from Open-Meteo.")
            if payload.get("error"):
                raise OpenMeteoProviderError(str(payload.get("reason", "Open-Meteo returned error flag.")))
            return payload
        except httpx.TimeoutException as exc:
            raise OpenMeteoTimeoutError(f"Open-Meteo request timed out after {self.timeout_seconds}s: {exc}") from exc
        except httpx.HTTPStatusError as exc:
            raise OpenMeteoProviderError(
                f"Open-Meteo HTTP {exc.response.status_code} error for {url}"
            ) from exc
        except httpx.HTTPError as exc:
            raise OpenMeteoProviderError(f"Open-Meteo transport error: {exc}") from exc
        except ValueError as exc:
            raise OpenMeteoProviderError(f"Invalid JSON returned by Open-Meteo: {exc}") from exc

    async def fetch_current_weather(self, *, latitude: float, longitude: float) -> dict[str, Any]:
        params = {
            "latitude": round(float(latitude), 5),
            "longitude": round(float(longitude), 5),
            "current": ",".join(WEATHER_CURRENT_VARIABLES),
            "wind_speed_unit": "kmh",
            "timezone": "UTC",
        }
        return await self._get_json(self.weather_url, params)

    async def fetch_current_air_quality(self, *, latitude: float, longitude: float) -> dict[str, Any]:
        params = {
            "latitude": round(float(latitude), 5),
            "longitude": round(float(longitude), 5),
            "current": ",".join(AIR_QUALITY_CURRENT_VARIABLES),
            "timezone": "UTC",
        }
        return await self._get_json(self.air_quality_url, params)

    async def fetch_historical_air_quality(
        self,
        *,
        latitude: float,
        longitude: float,
        start_date: str,
        end_date: str,
    ) -> dict[str, Any]:
        """Fetch hourly CAMS historical air-quality series (pm2_5, pm10, nitrogen_dioxide, ozone)."""
        params = {
            "latitude": round(float(latitude), 5),
            "longitude": round(float(longitude), 5),
            "hourly": "pm2_5,pm10,nitrogen_dioxide,ozone",
            "start_date": start_date,
            "end_date": end_date,
            "timezone": "UTC",
        }
        return await self._get_json(self.air_quality_url, params)
