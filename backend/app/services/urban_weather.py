from __future__ import annotations

import json
import math
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from app.models.schemas import (
    UrbanGridCell,
    UrbanWeatherCellNowcast,
    UrbanWeatherResponse,
    UrbanWeatherSummary,
)
from app.services.urban_grid import (
    DEFAULT_BENGALURU_H3_RESOLUTION,
    get_urban_grid,
    is_bengaluru_pilot_location,
    normalize_location,
    normalize_resolution,
)


OPEN_METEO_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
OPEN_METEO_BATCH_SIZE = 75
URBAN_WEATHER_TTL_SECONDS = 300.0
DEFAULT_WEATHER_CELL_LIMIT = 160

_WEATHER_CACHE: dict[tuple[int, int], tuple[float, UrbanWeatherResponse]] = {}

WMO_WEATHER_LABELS: dict[int, str] = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    95: "Thunderstorm",
    96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}


def get_urban_weather(
    *,
    location: str,
    resolution: int | None = None,
    limit: int | None = None,
    force_refresh: bool = False,
) -> UrbanWeatherResponse:
    """Fetch live hyper-local weather nowcast across Bengaluru H3 cells via Open-Meteo."""

    started = time.perf_counter()
    normalized_loc = normalize_location(location)

    if not is_bengaluru_pilot_location(normalized_loc):
        return UrbanWeatherResponse(
            location=location,
            supported=False,
            h3_resolution=normalize_resolution(resolution)
            if resolution is not None
            else DEFAULT_BENGALURU_H3_RESOLUTION,
            cell_count=0,
            warnings=[
                "Bengaluru H3 live weather nowcast v1 is enabled only for the Bengaluru pilot.",
            ],
            data_quality="unsupported_city",
            generation_time_ms=round((time.perf_counter() - started) * 1000, 2),
            message="Global search and scenario scoring remain unchanged.",
        )

    resolved_res = normalize_resolution(resolution if resolution is not None else 6)
    resolved_limit = max(1, min(1_000, int(limit or DEFAULT_WEATHER_CELL_LIMIT)))
    cache_key = (resolved_res, resolved_limit)

    now = time.monotonic()
    if not force_refresh and cache_key in _WEATHER_CACHE:
        cached_at, cached_resp = _WEATHER_CACHE[cache_key]
        if (now - cached_at) < URBAN_WEATHER_TTL_SECONDS:
            return cached_resp.model_copy(
                update={
                    "location": location,
                    "generation_time_ms": round((time.perf_counter() - started) * 1000, 2),
                    "cache_metadata": {
                        **cached_resp.cache_metadata,
                        "cache_hit": True,
                        "age_seconds": round(now - cached_at, 1),
                    },
                },
            )

    grid = get_urban_grid(normalized_loc, resolution=resolved_res)
    if not grid.supported or not grid.cells:
        return UrbanWeatherResponse(
            location=location,
            supported=grid.supported,
            parent_city=grid.parent_city,
            h3_resolution=resolved_res,
            cell_count=0,
            warnings=["Bengaluru H3 grid could not be generated for live weather nowcast."],
            data_quality="grid_unavailable",
            generation_time_ms=round((time.perf_counter() - started) * 1000, 2),
        )

    selected_cells = grid.cells[:resolved_limit]
    cell_nowcasts, fetch_warnings = fetch_open_meteo_for_h3_cells(selected_cells)
    summary = summarize_urban_weather(cell_nowcasts)
    has_live_data = summary.available_cells > 0

    warnings = [
        *fetch_warnings,
        "Live weather nowcast reflects current 15-minute meteorological observations/analysis, not 2050 CMIP6 climate projections.",
    ]
    response = UrbanWeatherResponse(
        location=location,
        supported=True,
        parent_city=grid.parent_city,
        h3_resolution=grid.resolution,
        cell_count=len(cell_nowcasts),
        summary=summary,
        cells=cell_nowcasts,
        warnings=warnings,
        data_quality=(
            "open_meteo_live_h3_nowcast_v1"
            if has_live_data
            else "live_weather_unavailable"
        ),
        generation_time_ms=round((time.perf_counter() - started) * 1000, 2),
        cache_metadata={
            "cache_hit": False,
            "ttl_seconds": URBAN_WEATHER_TTL_SECONDS,
            "batch_size": OPEN_METEO_BATCH_SIZE,
        },
        message=(
            "Bengaluru hyper-local live weather sampled in multi-point batches across "
            "H3 cell centroids from Open-Meteo."
        ),
    )

    if has_live_data:
        _WEATHER_CACHE[cache_key] = (now, response)

    return response


def fetch_open_meteo_for_h3_cells(
    cells: list[UrbanGridCell],
) -> tuple[list[UrbanWeatherCellNowcast], list[str]]:
    nowcasts: list[UrbanWeatherCellNowcast] = []
    warnings: list[str] = []

    for start_idx in range(0, len(cells), OPEN_METEO_BATCH_SIZE):
        batch = cells[start_idx : start_idx + OPEN_METEO_BATCH_SIZE]
        try:
            records = request_open_meteo_batch(batch)
        except Exception as exc:
            warnings.append(f"Open-Meteo live weather batch request failed: {exc}")
            for cell in batch:
                nowcasts.append(
                    UrbanWeatherCellNowcast(
                        h3_cell_id=cell.h3_cell_id,
                        centroid_latitude=cell.centroid_latitude,
                        centroid_longitude=cell.centroid_longitude,
                        unavailable=True,
                    ),
                )
            continue

        for idx, cell in enumerate(batch):
            record = records[idx] if idx < len(records) else None
            nowcasts.append(parse_cell_nowcast(cell, record))

    return nowcasts, warnings


def request_open_meteo_batch(cells: list[UrbanGridCell]) -> list[dict[str, Any]]:
    latitudes = ",".join(f"{c.centroid_latitude:.4f}" for c in cells)
    longitudes = ",".join(f"{c.centroid_longitude:.4f}" for c in cells)
    params = urllib.parse.urlencode(
        {
            "latitude": latitudes,
            "longitude": longitudes,
            "current": (
                "temperature_2m,relative_humidity_2m,apparent_temperature,"
                "precipitation,rain,showers,weather_code,wind_speed_10m"
            ),
            "timezone": "Asia/Kolkata",
        },
    )
    url = f"{OPEN_METEO_FORECAST_URL}?{params}"
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "FutureCitiesAI-BengaluruNowcast/1.0"},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        payload = json.loads(response.read().decode("utf-8"))

    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        return [payload]
    return []


def parse_cell_nowcast(
    cell: UrbanGridCell,
    record: dict[str, Any] | None,
) -> UrbanWeatherCellNowcast:
    current = (record or {}).get("current") if isinstance(record, dict) else None
    if not isinstance(current, dict):
        return UrbanWeatherCellNowcast(
            h3_cell_id=cell.h3_cell_id,
            centroid_latitude=cell.centroid_latitude,
            centroid_longitude=cell.centroid_longitude,
            unavailable=True,
        )

    temp_c = optional_float(current.get("temperature_2m"))
    app_temp_c = optional_float(current.get("apparent_temperature"))
    humidity = optional_float(current.get("relative_humidity_pct") or current.get("relative_humidity_2m"))
    precip_mm = optional_float(current.get("precipitation"))
    rain_mm = optional_float(current.get("rain"))
    showers_mm = optional_float(current.get("showers"))
    wind_kmh = optional_float(current.get("wind_speed_10m"))
    code_raw = current.get("weather_code")
    code = int(code_raw) if isinstance(code_raw, (int, float)) else None

    if temp_c is None and precip_mm is None:
        return UrbanWeatherCellNowcast(
            h3_cell_id=cell.h3_cell_id,
            centroid_latitude=cell.centroid_latitude,
            centroid_longitude=cell.centroid_longitude,
            unavailable=True,
        )

    effective_precip = max(
        0.0,
        precip_mm or 0.0,
        (rain_mm or 0.0) + (showers_mm or 0.0),
    )
    raining = effective_precip >= 0.1 or (code in {51, 53, 55, 61, 63, 65, 80, 81, 82, 95, 96, 99})
    rain_score = compute_rain_intensity_score(effective_precip, code)
    heat_score = (
        round(max(0.0, min(100.0, ((temp_c - 16.0) / (40.0 - 16.0)) * 100.0)), 2)
        if temp_c is not None
        else None
    )

    return UrbanWeatherCellNowcast(
        h3_cell_id=cell.h3_cell_id,
        centroid_latitude=cell.centroid_latitude,
        centroid_longitude=cell.centroid_longitude,
        observed_at_iso=str(current.get("time")) if current.get("time") else None,
        temperature_2m_c=temp_c,
        apparent_temperature_c=app_temp_c,
        relative_humidity_pct=humidity,
        precipitation_mm=round(effective_precip, 2) if precip_mm is not None else None,
        rain_mm=rain_mm,
        showers_mm=showers_mm,
        wind_speed_10m_kmh=wind_kmh,
        weather_code=code,
        weather_label=WMO_WEATHER_LABELS.get(code, "Variable conditions") if code is not None else None,
        is_raining=raining,
        rain_intensity_score=rain_score,
        live_heat_score=heat_score,
        unavailable=False,
    )


def compute_rain_intensity_score(precip_mm: float, weather_code: int | None) -> float:
    if precip_mm <= 0.0:
        if weather_code in {51, 61, 80}:
            return 22.0
        if weather_code in {53, 63, 81, 95}:
            return 48.0
        return 0.0

    # Logarithmic scaling so 0.2mm (light drizzle) -> ~25, 2.0mm -> ~62, >=10mm -> 100
    scaled = (math.log10(1.0 + precip_mm * 4.0) / math.log10(1.0 + 40.0)) * 100.0
    return round(max(0.0, min(100.0, scaled)), 2)


def summarize_urban_weather(
    cells: list[UrbanWeatherCellNowcast],
) -> UrbanWeatherSummary:
    total = len(cells)
    available = [c for c in cells if not c.unavailable]
    raining = [c for c in available if c.is_raining]
    temps = [c.temperature_2m_c for c in available if c.temperature_2m_c is not None]
    precips = [
        (c.precipitation_mm or 0.0, c.h3_cell_id)
        for c in available
        if c.precipitation_mm is not None
    ]

    wettest_val = None
    wettest_id = None
    if precips:
        wettest_val, wettest_id = max(precips, key=lambda item: item[0])

    raining_ratio = round(len(raining) / len(available), 4) if available else 0.0
    if not available:
        note = "Live weather observations are currently unavailable."
    elif len(raining) == 0:
        note = "Dry across all sampled Bengaluru H3 cells right now."
    elif len(raining) < len(available):
        note = (
            f"Localized rain detected in {len(raining)}/{len(available)} H3 cells "
            f"(peak {wettest_val:.1f} mm in {wettest_id}) while other Bengaluru wards remain dry."
        )
    else:
        note = f"Widespread rain across Bengaluru ({len(raining)}/{len(available)} H3 cells, peak {wettest_val:.1f} mm)."

    return UrbanWeatherSummary(
        total_cells=total,
        available_cells=len(available),
        raining_cell_count=len(raining),
        raining_fraction=raining_ratio,
        max_precipitation_mm=round(wettest_val, 2) if wettest_val is not None else None,
        wettest_cell_id=wettest_id,
        min_temperature_c=round(min(temps), 2) if temps else None,
        max_temperature_c=round(max(temps), 2) if temps else None,
        mean_temperature_c=round(sum(temps) / len(temps), 2) if temps else None,
        spatial_rain_divergence_note=note,
    )


def optional_float(value: Any) -> float | None:
    if isinstance(value, (int, float)):
        return round(float(value), 2)
    return None


def clear_urban_weather_cache() -> None:
    _WEATHER_CACHE.clear()
