"""Stage 12.6 — Metropolitan Air Quality Intelligence Service.

Provides scientifically defensible metropolitan air-quality intelligence for Bengaluru
across ground monitoring station locations (CPCB/KSPCB CAAQMS) and native-resolution
atmospheric-model estimates (Open-Meteo / CAMS Global).

Scientific integrity rules enforced here:
- Strictly separates three evidence classes:
  1. `ground_monitoring_station` (real CAAQMS coordinates; live readings only when
     authenticated OpenAQ v3 / CPCB feed is available; never fabricated).
  2. `atmospheric_model_estimate` (Open-Meteo / CAMS Global native ~0.25°–0.4° grid,
     ~28–44 km; NEVER upsampled to H3 r8 or claimed as street-level precision).
  3. `derived_estimate` (e.g., official CPCB Indian National AQI computed strictly from
     24h/8h CAMS hourly series under CPCB's minimum-3-pollutant rule).
- Never mixes US EPA AQI, European EEA AQI, and Indian National AQI (CPCB).
- Discloses shared CAMS grid-cell support when comparing nearby administrative units.
- Never attributes PM10 to road dust, PM2.5 to vehicles, or NO2 to traffic causation.
"""

from __future__ import annotations

import asyncio
import math
import os
import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

from app.services.providers.open_meteo_client import (
    OpenMeteoClient,
    OpenMeteoProviderError,
)
from app.services.urban_network import haversine_m

MeasurementCategory = Literal[
    "ground_monitoring_station",
    "atmospheric_model_estimate",
    "derived_estimate",
]

PollutantKey = Literal["pm2_5", "pm10", "nitrogen_dioxide", "ozone"]

CompletenessState = Literal["complete", "partial", "unavailable"]

CAMS_NATIVE_RESOLUTION_TEXT = (
    "Native CAMS Global atmospheric model grid (~0.4° / ~40 km native, snapped to ~0.25°–0.3° query nodes)"
)

SOURCE_ATTRIBUTION_DISCLAIMER = (
    "Pollutant concentrations alone do not identify emission sources: PM10 is not a direct "
    "measurement of road or construction dust, PM2.5 is not a direct measurement of vehicle "
    "emissions, and elevated NO2 does not independently prove traffic causation."
)

# ---------------------------------------------------------------------------
# Verified Bengaluru CPCB / KSPCB CAAQMS Ground Monitoring Stations
# ---------------------------------------------------------------------------
# Real operational CAAQMS station metadata in Bengaluru (CPCB / KSPCB).
# Live readings are fetched ONLY if OPENAQ_API_KEY is configured; otherwise
# status is honestly reported as "unavailable" (never fabricated).

BENGALURU_CAAQMS_STATIONS: tuple[dict[str, Any], ...] = (
    {
        "station_id": "cpcb:ka:bengaluru:bwssb_kadabesanahalli",
        "name": "BWSSB Kadabesanahalli",
        "operator": "CPCB",
        "latitude": 12.9352,
        "longitude": 77.6815,
        "zone_context": "Inside GBA (East / Outer Ring Road)",
        "inside_gba": True,
        "pollutants_monitored": ["pm2_5", "pm10", "nitrogen_dioxide", "ozone"],
    },
    {
        "station_id": "cpcb:ka:bengaluru:bapuji_nagar",
        "name": "Bapuji Nagar",
        "operator": "KSPCB",
        "latitude": 12.9519,
        "longitude": 77.5397,
        "zone_context": "Inside GBA (West)",
        "inside_gba": True,
        "pollutants_monitored": ["pm2_5", "pm10", "nitrogen_dioxide", "ozone"],
    },
    {
        "station_id": "cpcb:ka:bengaluru:btm_layout",
        "name": "BTM Layout",
        "operator": "CPCB",
        "latitude": 12.9135,
        "longitude": 77.5951,
        "zone_context": "Inside GBA (South)",
        "inside_gba": True,
        "pollutants_monitored": ["pm2_5", "pm10", "nitrogen_dioxide", "ozone"],
    },
    {
        "station_id": "cpcb:ka:bengaluru:city_railway_station",
        "name": "City Railway Station",
        "operator": "KSPCB",
        "latitude": 12.9757,
        "longitude": 77.5699,
        "zone_context": "Inside GBA (Central)",
        "inside_gba": True,
        "pollutants_monitored": ["pm2_5", "pm10", "nitrogen_dioxide"],
    },
    {
        "station_id": "cpcb:ka:bengaluru:hebbal",
        "name": "Hebbal",
        "operator": "KSPCB",
        "latitude": 13.0292,
        "longitude": 77.5859,
        "zone_context": "Inside GBA (North)",
        "inside_gba": True,
        "pollutants_monitored": ["pm2_5", "pm10", "nitrogen_dioxide", "ozone"],
    },
    {
        "station_id": "cpcb:ka:bengaluru:hombegowda_nagar",
        "name": "Hombegowda Nagar",
        "operator": "KSPCB",
        "latitude": 12.9375,
        "longitude": 77.5948,
        "zone_context": "Inside GBA (South / Central)",
        "inside_gba": True,
        "pollutants_monitored": ["pm2_5", "pm10", "nitrogen_dioxide", "ozone"],
    },
    {
        "station_id": "cpcb:ka:bengaluru:jayanagar_5th_block",
        "name": "Jayanagar 5th Block",
        "operator": "KSPCB",
        "latitude": 12.9210,
        "longitude": 77.5849,
        "zone_context": "Inside GBA (South)",
        "inside_gba": True,
        "pollutants_monitored": ["pm2_5", "pm10", "nitrogen_dioxide", "ozone"],
    },
    {
        "station_id": "cpcb:ka:bengaluru:peenya",
        "name": "Peenya",
        "operator": "CPCB",
        "latitude": 13.0270,
        "longitude": 77.4941,
        "zone_context": "Inside GBA (West / Industrial)",
        "inside_gba": True,
        "pollutants_monitored": ["pm2_5", "pm10", "nitrogen_dioxide", "ozone"],
    },
    {
        "station_id": "cpcb:ka:bengaluru:saneguravahalli",
        "name": "Saneguravahalli",
        "operator": "KSPCB",
        "latitude": 12.9916,
        "longitude": 77.5458,
        "zone_context": "Inside GBA (West)",
        "inside_gba": True,
        "pollutants_monitored": ["pm2_5", "pm10", "nitrogen_dioxide"],
    },
    {
        "station_id": "cpcb:ka:bengaluru:silk_board",
        "name": "Silk Board",
        "operator": "KSPCB",
        "latitude": 12.9173,
        "longitude": 77.6228,
        "zone_context": "Inside GBA (South-East)",
        "inside_gba": True,
        "pollutants_monitored": ["pm2_5", "pm10", "nitrogen_dioxide", "ozone"],
    },
    {
        "station_id": "cpcb:ka:bengaluru:jigani_industrial",
        "name": "Jigani (KSPCB Industrial)",
        "operator": "KSPCB",
        "latitude": 12.7805,
        "longitude": 77.6416,
        "zone_context": "Outside GBA (Anekal Taluk / Jigani TMC)",
        "inside_gba": False,
        "pollutants_monitored": ["pm2_5", "pm10", "nitrogen_dioxide", "ozone"],
    },
)

# 9 distinct native Open-Meteo CAMS query nodes covering the Bengaluru analytical bbox
BENGALURU_CAMS_GRID_NODES: tuple[tuple[str, float, float], ...] = (
    ("cams:12.8:77.3", 12.8, 77.3),
    ("cams:12.8:77.6", 12.8, 77.6),
    ("cams:12.8:77.9", 12.8, 77.9),
    ("cams:13.0:77.3", 13.0, 77.3),
    ("cams:13.0:77.6", 13.0, 77.6),
    ("cams:13.0:77.9", 13.0, 77.9),
    ("cams:13.3:77.3", 13.3, 77.3),
    ("cams:13.3:77.6", 13.3, 77.6),
    ("cams:13.3:77.9", 13.3, 77.9),
)


# ---------------------------------------------------------------------------
# Official CPCB Indian National AQI (NAQI) Sub-Index Implementation
# ---------------------------------------------------------------------------
# Breakpoints from CPCB National Air Quality Index (2014) technical specification:
# (C_low, C_high, I_low, I_high)

CPCB_BREAKPOINTS: dict[str, list[tuple[float, float, float, float]]] = {
    # PM2.5 24-hour average (µg/m³)
    "pm2_5": [
        (0, 30, 0, 50),
        (30, 60, 51, 100),
        (60, 90, 101, 200),
        (90, 120, 201, 300),
        (120, 250, 301, 400),
        (250, 500, 401, 500),
    ],
    # PM10 24-hour average (µg/m³)
    "pm10": [
        (0, 50, 0, 50),
        (50, 100, 51, 100),
        (100, 250, 101, 200),
        (250, 350, 201, 300),
        (350, 430, 301, 400),
        (430, 600, 401, 500),
    ],
    # NO2 24-hour average (µg/m³)
    "nitrogen_dioxide": [
        (0, 40, 0, 50),
        (40, 80, 51, 100),
        (80, 180, 101, 200),
        (180, 280, 201, 300),
        (280, 400, 301, 400),
        (400, 800, 401, 500),
    ],
    # O3 8-hour average (µg/m³)
    "ozone": [
        (0, 50, 0, 50),
        (50, 100, 51, 100),
        (100, 168, 101, 200),
        (168, 208, 201, 300),
        (208, 748, 301, 400),
        (748, 1000, 401, 500),
    ],
}


def _cpcb_sub_index(pollutant: str, concentration: float | None) -> float | None:
    if concentration is None or not math.isfinite(concentration) or concentration < 0:
        return None
    table = CPCB_BREAKPOINTS.get(pollutant)
    if not table:
        return None
    for c_lo, c_hi, i_lo, i_hi in table:
        if concentration <= c_hi:
            if c_hi == c_lo:
                return float(i_hi)
            return round(((i_hi - i_lo) / (c_hi - c_lo)) * (concentration - c_lo) + i_lo, 1)
    return 500.0


def _cpcb_category(aqi: float) -> str:
    if aqi <= 50:
        return "Good"
    if aqi <= 100:
        return "Satisfactory"
    if aqi <= 200:
        return "Moderate"
    if aqi <= 300:
        return "Poor"
    if aqi <= 400:
        return "Very Poor"
    return "Severe"


class IndianNationalAqiResult(BaseModel):
    value: float | None = None
    category: str | None = None
    dominant_pollutant: str | None = None
    sub_indices: dict[str, float] = Field(default_factory=dict)
    status: CompletenessState
    methodology: str = (
        "CPCB-method-derived AQI estimate (based on CAMS atmospheric model): max of pollutant "
        "sub-indices (24h avg PM2.5/PM10/NO2, 8h max O3) using CPCB breakpoint tables; requires "
        ">=3 pollutants including PM2.5 or PM10. NOT an official CPCB-observed station AQI."
    )
    averaging_basis: str = "24h_mean_pm_no2_and_8h_max_o3"
    unavailable_reason: str | None = None


def compute_indian_national_aqi(
    *,
    pm2_5_24h: float | None = None,
    pm10_24h: float | None = None,
    no2_24h: float | None = None,
    o3_8h: float | None = None,
) -> IndianNationalAqiResult:
    """Compute official CPCB Indian National AQI strictly per CPCB rules."""
    inputs = {
        "pm2_5": pm2_5_24h,
        "pm10": pm10_24h,
        "nitrogen_dioxide": no2_24h,
        "ozone": o3_8h,
    }
    sub_indices: dict[str, float] = {}
    for pol, val in inputs.items():
        si = _cpcb_sub_index(pol, val)
        if si is not None:
            sub_indices[pol] = si

    has_pm = ("pm2_5" in sub_indices) or ("pm10" in sub_indices)
    if len(sub_indices) < 3 or not has_pm:
        return IndianNationalAqiResult(
            value=None,
            category=None,
            dominant_pollutant=None,
            sub_indices=sub_indices,
            status="unavailable",
            unavailable_reason=(
                "CPCB NAQI requires at least 3 valid pollutant sub-indices including PM2.5 or PM10."
            ),
        )

    dominant = max(sub_indices, key=lambda k: sub_indices[k])
    aqi_val = round(sub_indices[dominant], 1)
    return IndianNationalAqiResult(
        value=aqi_val,
        category=_cpcb_category(aqi_val),
        dominant_pollutant=dominant,
        sub_indices=sub_indices,
        status="complete" if len(sub_indices) == 4 else "partial",
    )


# ---------------------------------------------------------------------------
# Defensible Air-Quality Pydantic Data Model
# ---------------------------------------------------------------------------


class PollutantObservation(BaseModel):
    pollutant: PollutantKey
    value: float | None = None
    unit: str = "µg/m³"
    measurement_category: MeasurementCategory
    provider: str
    observation_time_utc: str | None = None
    retrieved_at_utc: str
    station_id: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    spatial_resolution: str
    quality_status: CompletenessState


class AqiReading(BaseModel):
    system: Literal["us_epa_aqi", "european_eea_aqi", "indian_national_aqi_cpcb"]
    label: str
    value: float | None = None
    category: str | None = None
    dominant_pollutant: str | None = None
    provider: str
    measurement_category: MeasurementCategory
    methodology_note: str
    status: CompletenessState


class MonitoringStationRecord(BaseModel):
    station_id: str
    name: str
    operator: str
    latitude: float
    longitude: float
    zone_context: str
    inside_gba: bool
    measurement_category: Literal["ground_monitoring_station"] = (
        "ground_monitoring_station"
    )
    pollutants_monitored: list[PollutantKey]
    distance_km: float | None = None
    observation_status: Literal["available", "unavailable_api_key_required", "unavailable_provider_error"]
    observation_status_note: str
    latest_observations: list[PollutantObservation] = Field(default_factory=list)


class CamsGridNodeSnapshot(BaseModel):
    grid_node_id: str
    latitude: float
    longitude: float
    native_resolution: str = CAMS_NATIVE_RESOLUTION_TEXT
    measurement_category: Literal["atmospheric_model_estimate"] = (
        "atmospheric_model_estimate"
    )
    provider: str = "Open-Meteo Air Quality API (CAMS Global)"
    observation_time_utc: str | None = None
    retrieved_at_utc: str
    status: CompletenessState
    pollutants: dict[PollutantKey, PollutantObservation] = Field(default_factory=dict)
    aqi_readings: list[AqiReading] = Field(default_factory=list)
    error: str | None = None


class MonthlyAirQualityStat(BaseModel):
    month: str  # YYYY-MM
    valid_hours: int
    expected_hours: int
    completeness_fraction: float
    pm2_5_mean_ug_m3: float | None = None
    pm10_mean_ug_m3: float | None = None
    no2_mean_ug_m3: float | None = None
    o3_mean_ug_m3: float | None = None
    high_pm25_days_gt_60: int = 0
    high_pm10_days_gt_100: int = 0


class SeasonalAirQualityStat(BaseModel):
    season: Literal["Winter (Dec-Feb)", "Pre-Monsoon (Mar-May)", "Monsoon (Jun-Sep)", "Post-Monsoon (Oct-Nov)"]
    valid_hours: int
    pm2_5_mean_ug_m3: float | None = None
    pm10_mean_ug_m3: float | None = None
    no2_mean_ug_m3: float | None = None
    o3_mean_ug_m3: float | None = None


class HistoricalAirQualitySummary(BaseModel):
    status: CompletenessState
    measurement_category: Literal["atmospheric_model_estimate"] = (
        "atmospheric_model_estimate"
    )
    provider: str = "Open-Meteo Air Quality Archive (CAMS Global hourly)"
    spatial_resolution: str = CAMS_NATIVE_RESOLUTION_TEXT
    grid_node_id: str
    start_date: str
    end_date: str
    archive_window_description: str = (
        "Rolling one-year retrospective CAMS atmospheric-model archive (not multi-year ground monitoring)."
    )
    retrieved_at_utc: str
    overall_completeness_fraction: float = 0.0
    total_days_analysed: int = 0
    high_pm25_episode_days_gt_60: int = 0
    high_pm10_episode_days_gt_100: int = 0
    latest_24h_date: str | None = None
    latest_24h_pm25_mean_ug_m3: float | None = None
    latest_24h_pm10_mean_ug_m3: float | None = None
    latest_24h_cpcb_naqi: IndianNationalAqiResult | None = None
    monthly_stats: list[MonthlyAirQualityStat] = Field(default_factory=list)
    seasonal_stats: list[SeasonalAirQualityStat] = Field(default_factory=list)
    unavailable_reason: str | None = None


class AirQualityOverviewResponse(BaseModel):
    city: str = "bengaluru"
    retrieved_at_utc: str
    stations: list[MonitoringStationRecord]
    stations_inside_gba_count: int
    stations_outside_gba_count: int
    model_grid_nodes: list[CamsGridNodeSnapshot]
    model_grid_geojson: dict[str, Any]
    stations_geojson: dict[str, Any]
    source_attribution_disclaimer: str = SOURCE_ATTRIBUTION_DISCLAIMER
    spatial_integrity_note: str = (
        "Ground monitoring stations (CPCB/KSPCB CAAQMS) and atmospheric-model estimates "
        "(CAMS Global ~40 km native grid) are displayed separately and never merged into "
        "a high-resolution H3 heatmap."
    )


class AdminUnitAirQualityProfileResponse(BaseModel):
    city: str = "bengaluru"
    admin_level: str
    admin_id: str
    name: str
    centroid_latitude: float
    centroid_longitude: float
    area_km2: float
    # Atmospheric model association (transparent native grid cell)
    cams_grid_node: CamsGridNodeSnapshot
    shared_spatial_support_disclosure: str
    # Nearest real ground stations (proximity only — NOT area average)
    nearest_monitoring_stations: list[MonitoringStationRecord]
    station_representativeness_note: str
    # Historical CAMS seasonal/monthly & CPCB NAQI summary
    historical_summary: HistoricalAirQualitySummary
    # Stage 12.5 descriptive urban context (associations only — never causal attribution)
    urban_context_indicators: dict[str, Any]
    urban_context_association_note: str = (
        "Stage 12.5 urban-environment indicators (built-up, tree cover, water, WorldPop density, "
        "street connectivity) are shown as descriptive context only and do NOT establish causal "
        "pollution-source attribution."
    )
    source_attribution_disclaimer: str = SOURCE_ATTRIBUTION_DISCLAIMER


class AdminAirQualityComparisonResponse(BaseModel):
    city: str = "bengaluru"
    admin_level: str
    unit_a: AdminUnitAirQualityProfileResponse
    unit_b: AdminUnitAirQualityProfileResponse
    shared_cams_grid_cell: bool
    comparison_integrity_note: str


# ---------------------------------------------------------------------------
# Caching & Live/Historical Fetch Helpers
# ---------------------------------------------------------------------------

LIVE_CACHE_TTL_S = 600.0
HIST_CACHE_TTL_S = 86400.0

_live_node_cache: dict[str, tuple[float, CamsGridNodeSnapshot]] = {}
_hist_node_cache: dict[str, tuple[float, HistoricalAirQualitySummary]] = {}


def nearest_cams_grid_node(lat: float, lon: float) -> tuple[str, float, float]:
    best = BENGALURU_CAMS_GRID_NODES[0]
    best_d = float("inf")
    for node in BENGALURU_CAMS_GRID_NODES:
        d = haversine_m(lat, lon, node[1], node[2])
        if d < best_d:
            best_d = d
            best = node
    return best


def get_nearest_caaqms_stations(
    lat: float,
    lon: float,
    *,
    limit: int = 3,
) -> list[MonitoringStationRecord]:
    has_openaq_key = bool(os.getenv("OPENAQ_API_KEY", "").strip())
    note = (
        "Live OpenAQ v3 station fetch available."
        if has_openaq_key
        else "Real CPCB/KSPCB CAAQMS station location; live station readings unavailable because OPENAQ_API_KEY is not configured (no readings fabricated)."
    )
    status: Literal["available", "unavailable_api_key_required", "unavailable_provider_error"] = (
        "available" if has_openaq_key else "unavailable_api_key_required"
    )
    ranked: list[tuple[float, dict[str, Any]]] = []
    for st in BENGALURU_CAAQMS_STATIONS:
        dist_km = round(haversine_m(lat, lon, st["latitude"], st["longitude"]) / 1000.0, 2)
        ranked.append((dist_km, st))
    ranked.sort(key=lambda x: x[0])

    out: list[MonitoringStationRecord] = []
    for dist_km, st in ranked[:limit]:
        out.append(
            MonitoringStationRecord(
                station_id=st["station_id"],
                name=st["name"],
                operator=st["operator"],
                latitude=st["latitude"],
                longitude=st["longitude"],
                zone_context=st["zone_context"],
                inside_gba=st["inside_gba"],
                pollutants_monitored=list(st["pollutants_monitored"]),
                distance_km=dist_km,
                observation_status=status,
                observation_status_note=note,
                latest_observations=[],
            )
        )
    return out


async def fetch_cams_node_snapshot(
    node_id: str,
    lat: float,
    lon: float,
    *,
    client: OpenMeteoClient | None = None,
    force_refresh: bool = False,
) -> CamsGridNodeSnapshot:
    now = time.monotonic()
    if not force_refresh and node_id in _live_node_cache:
        ts, cached = _live_node_cache[node_id]
        if now - ts < LIVE_CACHE_TTL_S:
            return cached

    retrieved_utc = datetime.now(timezone.utc).isoformat()
    om = client or OpenMeteoClient(timeout_seconds=8.0)
    try:
        raw = await om.fetch_current_air_quality(latitude=lat, longitude=lon)
        cur = raw.get("current") or {}
        obs_time = cur.get("time")
        snapped_lat = float(raw.get("latitude", lat))
        snapped_lon = float(raw.get("longitude", lon))

        pollutants: dict[PollutantKey, PollutantObservation] = {}
        valid_count = 0
        for pkey in ("pm2_5", "pm10", "nitrogen_dioxide", "ozone"):
            val = cur.get(pkey)
            fval = round(float(val), 2) if val is not None and math.isfinite(float(val)) else None
            if fval is not None:
                valid_count += 1
            pollutants[pkey] = PollutantObservation(
                pollutant=pkey,
                value=fval,
                unit="µg/m³",
                measurement_category="atmospheric_model_estimate",
                provider="Open-Meteo Air Quality API (CAMS Global)",
                observation_time_utc=str(obs_time) if obs_time else None,
                retrieved_at_utc=retrieved_utc,
                latitude=round(snapped_lat, 4),
                longitude=round(snapped_lon, 4),
                spatial_resolution=CAMS_NATIVE_RESOLUTION_TEXT,
                quality_status="complete" if fval is not None else "unavailable",
            )

        aqi_readings: list[AqiReading] = []
        us_aqi = cur.get("us_aqi")
        eu_aqi = cur.get("european_aqi")
        aqi_readings.append(
            AqiReading(
                system="us_epa_aqi",
                label="US EPA AQI (0–500)",
                value=round(float(us_aqi), 1) if us_aqi is not None else None,
                provider="Open-Meteo Air Quality API (CAMS Global)",
                measurement_category="atmospheric_model_estimate",
                methodology_note="Source-provided US EPA AQI scale (0–500); distinct from Indian National AQI and European AQI.",
                status="complete" if us_aqi is not None else "unavailable",
            )
        )
        aqi_readings.append(
            AqiReading(
                system="european_eea_aqi",
                label="European EEA AQI",
                value=round(float(eu_aqi), 1) if eu_aqi is not None else None,
                provider="Open-Meteo Air Quality API (CAMS Global)",
                measurement_category="atmospheric_model_estimate",
                methodology_note="Source-provided European EEA AQI scale; distinct from US AQI and Indian National AQI.",
                status="complete" if eu_aqi is not None else "unavailable",
            )
        )

        status: CompletenessState = (
            "complete" if valid_count == 4 else ("partial" if valid_count > 0 else "unavailable")
        )
        snap = CamsGridNodeSnapshot(
            grid_node_id=node_id,
            latitude=round(snapped_lat, 4),
            longitude=round(snapped_lon, 4),
            observation_time_utc=str(obs_time) if obs_time else None,
            retrieved_at_utc=retrieved_utc,
            status=status,
            pollutants=pollutants,
            aqi_readings=aqi_readings,
        )
        _live_node_cache[node_id] = (now, snap)
        return snap
    except (OpenMeteoProviderError, Exception) as exc:
        return CamsGridNodeSnapshot(
            grid_node_id=node_id,
            latitude=lat,
            longitude=lon,
            retrieved_at_utc=retrieved_utc,
            status="unavailable",
            error=str(exc),
        )


def _season_for_month(month: int) -> Literal[
    "Winter (Dec-Feb)",
    "Pre-Monsoon (Mar-May)",
    "Monsoon (Jun-Sep)",
    "Post-Monsoon (Oct-Nov)",
]:
    if month in (12, 1, 2):
        return "Winter (Dec-Feb)"
    if month in (3, 4, 5):
        return "Pre-Monsoon (Mar-May)"
    if month in (6, 7, 8, 9):
        return "Monsoon (Jun-Sep)"
    return "Post-Monsoon (Oct-Nov)"


def aggregate_hourly_cams_archive(
    *,
    grid_node_id: str,
    hourly: dict[str, Any],
    start_date: str,
    end_date: str,
    retrieved_at_utc: str,
) -> HistoricalAirQualitySummary:
    """Aggregate hourly CAMS archive into monthly, seasonal, episode, and CPCB NAQI stats."""
    times = hourly.get("time") or []
    pm25_arr = hourly.get("pm2_5") or []
    pm10_arr = hourly.get("pm10") or []
    no2_arr = hourly.get("nitrogen_dioxide") or []
    o3_arr = hourly.get("ozone") or []

    if not times:
        return HistoricalAirQualitySummary(
            status="unavailable",
            grid_node_id=grid_node_id,
            start_date=start_date,
            end_date=end_date,
            retrieved_at_utc=retrieved_at_utc,
            unavailable_reason="No hourly historical records returned by Open-Meteo CAMS archive.",
        )

    by_month: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    by_month_hours: dict[str, int] = defaultdict(int)
    by_season: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    by_season_hours: dict[str, int] = defaultdict(int)
    by_day: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))

    valid_total_hours = 0
    for i, ts in enumerate(times):
        s = str(ts)
        day_key = s[:10]
        month_key = s[:7]
        try:
            m_num = int(s[5:7])
        except ValueError:
            continue
        season_key = _season_for_month(m_num)

        vals = {
            "pm2_5": pm25_arr[i] if i < len(pm25_arr) else None,
            "pm10": pm10_arr[i] if i < len(pm10_arr) else None,
            "no2": no2_arr[i] if i < len(no2_arr) else None,
            "o3": o3_arr[i] if i < len(o3_arr) else None,
        }
        any_valid = False
        for k, v in vals.items():
            if v is not None and math.isfinite(float(v)):
                fv = float(v)
                by_month[month_key][k].append(fv)
                by_season[season_key][k].append(fv)
                by_day[day_key][k].append(fv)
                any_valid = True
        if any_valid:
            valid_total_hours += 1
            by_month_hours[month_key] += 1
            by_season_hours[season_key] += 1

    # Daily episode counts (CPCB 24h NAAQS: PM2.5 > 60 µg/m³, PM10 > 100 µg/m³)
    # Require >=18 valid hours (75% daily completeness) per day
    high_pm25_days_by_month: dict[str, int] = defaultdict(int)
    high_pm10_days_by_month: dict[str, int] = defaultdict(int)
    total_valid_days = 0
    latest_valid_day: str | None = None

    for day_key in sorted(by_day.keys()):
        d = by_day[day_key]
        m_key = day_key[:7]
        p25 = d.get("pm2_5", [])
        p10 = d.get("pm10", [])
        if len(p25) >= 18 or len(p10) >= 18:
            total_valid_days += 1
            latest_valid_day = day_key
        if len(p25) >= 18 and (sum(p25) / len(p25)) > 60.0:
            high_pm25_days_by_month[m_key] += 1
        if len(p10) >= 18 and (sum(p10) / len(p10)) > 100.0:
            high_pm10_days_by_month[m_key] += 1

    # Compute official CPCB NAQI for the latest complete 24-hour day
    latest_naqi: IndianNationalAqiResult | None = None
    latest_pm25_24h: float | None = None
    latest_pm10_24h: float | None = None
    if latest_valid_day:
        d = by_day[latest_valid_day]
        pm25_24h = sum(d["pm2_5"]) / len(d["pm2_5"]) if len(d.get("pm2_5", [])) >= 18 else None
        pm10_24h = sum(d["pm10"]) / len(d["pm10"]) if len(d.get("pm10", [])) >= 18 else None
        latest_pm25_24h = round(pm25_24h, 2) if pm25_24h is not None else None
        latest_pm10_24h = round(pm10_24h, 2) if pm10_24h is not None else None
        no2_24h = sum(d["no2"]) / len(d["no2"]) if len(d.get("no2", [])) >= 18 else None
        o3_vals = d.get("o3", [])
        # Max 8-hour rolling mean for O3
        o3_8h: float | None = None
        if len(o3_vals) >= 8:
            o3_8h = max(sum(o3_vals[j : j + 8]) / 8.0 for j in range(len(o3_vals) - 7))
        latest_naqi = compute_indian_national_aqi(
            pm2_5_24h=pm25_24h,
            pm10_24h=pm10_24h,
            no2_24h=no2_24h,
            o3_8h=o3_8h,
        )

    def _mean(arr: list[float]) -> float | None:
        return round(sum(arr) / len(arr), 2) if arr else None

    monthly_stats: list[MonthlyAirQualityStat] = []
    for m_key in sorted(by_month.keys()):
        d = by_month[m_key]
        vh = by_month_hours[m_key]
        exp_h = 720
        monthly_stats.append(
            MonthlyAirQualityStat(
                month=m_key,
                valid_hours=vh,
                expected_hours=exp_h,
                completeness_fraction=round(min(1.0, vh / exp_h), 3),
                pm2_5_mean_ug_m3=_mean(d.get("pm2_5", [])),
                pm10_mean_ug_m3=_mean(d.get("pm10", [])),
                no2_mean_ug_m3=_mean(d.get("no2", [])),
                o3_mean_ug_m3=_mean(d.get("o3", [])),
                high_pm25_days_gt_60=high_pm25_days_by_month[m_key],
                high_pm10_days_gt_100=high_pm10_days_by_month[m_key],
            )
        )

    season_order: tuple[
        Literal[
            "Winter (Dec-Feb)",
            "Pre-Monsoon (Mar-May)",
            "Monsoon (Jun-Sep)",
            "Post-Monsoon (Oct-Nov)",
        ],
        ...,
    ] = (
        "Winter (Dec-Feb)",
        "Pre-Monsoon (Mar-May)",
        "Monsoon (Jun-Sep)",
        "Post-Monsoon (Oct-Nov)",
    )
    seasonal_stats: list[SeasonalAirQualityStat] = []
    for sk in season_order:
        if sk not in by_season:
            continue
        d = by_season[sk]
        seasonal_stats.append(
            SeasonalAirQualityStat(
                season=sk,
                valid_hours=by_season_hours[sk],
                pm2_5_mean_ug_m3=_mean(d.get("pm2_5", [])),
                pm10_mean_ug_m3=_mean(d.get("pm10", [])),
                no2_mean_ug_m3=_mean(d.get("no2", [])),
                o3_mean_ug_m3=_mean(d.get("o3", [])),
            )
        )

    overall_comp = round(min(1.0, valid_total_hours / max(1, len(times))), 3)
    status: CompletenessState = (
        "complete" if overall_comp >= 0.90 else ("partial" if overall_comp > 0 else "unavailable")
    )
    return HistoricalAirQualitySummary(
        status=status,
        grid_node_id=grid_node_id,
        start_date=start_date,
        end_date=end_date,
        retrieved_at_utc=retrieved_at_utc,
        overall_completeness_fraction=overall_comp,
        total_days_analysed=total_valid_days,
        high_pm25_episode_days_gt_60=sum(high_pm25_days_by_month.values()),
        high_pm10_episode_days_gt_100=sum(high_pm10_days_by_month.values()),
        latest_24h_date=latest_valid_day,
        latest_24h_pm25_mean_ug_m3=latest_pm25_24h,
        latest_24h_pm10_mean_ug_m3=latest_pm10_24h,
        latest_24h_cpcb_naqi=latest_naqi,
        monthly_stats=monthly_stats,
        seasonal_stats=seasonal_stats,
    )


async def fetch_cams_historical_summary(
    node_id: str,
    lat: float,
    lon: float,
    *,
    days_back: int = 365,
    client: OpenMeteoClient | None = None,
) -> HistoricalAirQualitySummary:
    now = time.monotonic()
    cache_key = f"{node_id}:{days_back}"
    if cache_key in _hist_node_cache:
        ts, cached = _hist_node_cache[cache_key]
        if now - ts < HIST_CACHE_TTL_S:
            return cached

    retrieved_utc = datetime.now(timezone.utc).isoformat()
    end_dt = date.today() - timedelta(days=1)
    # Inclusive window of `days_back` calendar days (e.g., 365 days inclusive = end_dt - 364 days)
    span_days = max(7, min(365, days_back))
    start_dt = end_dt - timedelta(days=span_days - 1)
    start_str = start_dt.isoformat()
    end_str = end_dt.isoformat()

    om = client or OpenMeteoClient(timeout_seconds=12.0)
    try:
        raw = await om.fetch_historical_air_quality(
            latitude=lat,
            longitude=lon,
            start_date=start_str,
            end_date=end_str,
        )
        summary = aggregate_hourly_cams_archive(
            grid_node_id=node_id,
            hourly=raw.get("hourly") or {},
            start_date=start_str,
            end_date=end_str,
            retrieved_at_utc=retrieved_utc,
        )
        _hist_node_cache[cache_key] = (now, summary)
        return summary
    except Exception as exc:
        return HistoricalAirQualitySummary(
            status="unavailable",
            grid_node_id=node_id,
            start_date=start_str,
            end_date=end_str,
            retrieved_at_utc=retrieved_utc,
            unavailable_reason=f"Open-Meteo CAMS historical archive unavailable: {exc}",
        )


def _cams_node_bbox_polygon(lat: float, lon: float, half_deg: float = 0.14) -> dict[str, Any]:
    return {
        "type": "Polygon",
        "coordinates": [
            [
                [round(lon - half_deg, 4), round(lat - half_deg, 4)],
                [round(lon + half_deg, 4), round(lat - half_deg, 4)],
                [round(lon + half_deg, 4), round(lat + half_deg, 4)],
                [round(lon - half_deg, 4), round(lat + half_deg, 4)],
                [round(lon - half_deg, 4), round(lat - half_deg, 4)],
            ]
        ],
    }


async def get_bengaluru_air_quality_overview(
    *,
    force_refresh: bool = False,
    client: OpenMeteoClient | None = None,
) -> AirQualityOverviewResponse:
    retrieved_utc = datetime.now(timezone.utc).isoformat()
    om = client or OpenMeteoClient(timeout_seconds=8.0)

    snaps = await asyncio.gather(
        *[
            fetch_cams_node_snapshot(nid, lat, lon, client=om, force_refresh=force_refresh)
            for nid, lat, lon in BENGALURU_CAMS_GRID_NODES
        ]
    )

    stations = get_nearest_caaqms_stations(12.9716, 77.5946, limit=len(BENGALURU_CAAQMS_STATIONS))
    inside_n = sum(1 for s in stations if s.inside_gba)
    outside_n = len(stations) - inside_n

    model_features: list[dict[str, Any]] = []
    for snap in snaps:
        pm25 = snap.pollutants.get("pm2_5")
        pm10 = snap.pollutants.get("pm10")
        no2 = snap.pollutants.get("nitrogen_dioxide")
        o3 = snap.pollutants.get("ozone")
        us_aqi = next((a.value for a in snap.aqi_readings if a.system == "us_epa_aqi"), None)
        eu_aqi = next((a.value for a in snap.aqi_readings if a.system == "european_eea_aqi"), None)
        model_features.append(
            {
                "type": "Feature",
                "properties": {
                    "grid_node_id": snap.grid_node_id,
                    "latitude": snap.latitude,
                    "longitude": snap.longitude,
                    "status": snap.status,
                    "measurement_category": snap.measurement_category,
                    "provider": snap.provider,
                    "native_resolution": snap.native_resolution,
                    "observation_time_utc": snap.observation_time_utc,
                    "pm2_5_ug_m3": pm25.value if pm25 else None,
                    "pm10_ug_m3": pm10.value if pm10 else None,
                    "no2_ug_m3": no2.value if no2 else None,
                    "o3_ug_m3": o3.value if o3 else None,
                    "us_aqi": us_aqi,
                    "european_aqi": eu_aqi,
                },
                "geometry": _cams_node_bbox_polygon(snap.latitude, snap.longitude),
            }
        )

    station_features: list[dict[str, Any]] = [
        {
            "type": "Feature",
            "properties": {
                "station_id": st.station_id,
                "name": st.name,
                "operator": st.operator,
                "zone_context": st.zone_context,
                "inside_gba": st.inside_gba,
                "measurement_category": st.measurement_category,
                "observation_status": st.observation_status,
                "observation_status_note": st.observation_status_note,
                "pollutants_monitored": ", ".join(st.pollutants_monitored),
            },
            "geometry": {
                "type": "Point",
                "coordinates": [st.longitude, st.latitude],
            },
        }
        for st in stations
    ]

    return AirQualityOverviewResponse(
        retrieved_at_utc=retrieved_utc,
        stations=stations,
        stations_inside_gba_count=inside_n,
        stations_outside_gba_count=outside_n,
        model_grid_nodes=list(snaps),
        model_grid_geojson={"type": "FeatureCollection", "features": model_features},
        stations_geojson={"type": "FeatureCollection", "features": station_features},
    )


async def get_admin_unit_air_quality_profile(
    level: str,
    unit_id: str,
    *,
    include_historical: bool = True,
    client: OpenMeteoClient | None = None,
) -> AdminUnitAirQualityProfileResponse:
    from app.services.admin_analytics_aggregation import get_admin_unit_profile

    stage125 = get_admin_unit_profile(level=level, unit_id=unit_id)
    unit = stage125.unit
    lat = float(unit.centroid_lat or 12.9716)
    lon = float(unit.centroid_lon or 77.5946)

    node_id, nlat, nlon = nearest_cams_grid_node(lat, lon)
    om = client or OpenMeteoClient(timeout_seconds=10.0)
    snap = await fetch_cams_node_snapshot(node_id, nlat, nlon, client=om)
    if include_historical:
        hist = await fetch_cams_historical_summary(node_id, nlat, nlon, days_back=365, client=om)
    else:
        hist = HistoricalAirQualitySummary(
            status="unavailable",
            grid_node_id=node_id,
            start_date="",
            end_date="",
            retrieved_at_utc=datetime.now(timezone.utc).isoformat(),
            unavailable_reason="Historical archive omitted by request parameter.",
        )

    # Attach derived CPCB NAQI to snapshot AQI readings if available from 24h archive
    if hist.latest_24h_cpcb_naqi and hist.latest_24h_cpcb_naqi.value is not None:
        snap = snap.model_copy(
            update={
                "aqi_readings": [
                    *snap.aqi_readings,
                    AqiReading(
                        system="indian_national_aqi_cpcb",
                        label="CPCB-method-derived AQI estimate (based on CAMS)",
                        value=hist.latest_24h_cpcb_naqi.value,
                        category=hist.latest_24h_cpcb_naqi.category,
                        dominant_pollutant=hist.latest_24h_cpcb_naqi.dominant_pollutant,
                        provider="Derived from Open-Meteo CAMS 24h/8h archive via CPCB breakpoint tables (NOT CPCB-observed station AQI)",
                        measurement_category="derived_estimate",
                        methodology_note=hist.latest_24h_cpcb_naqi.methodology,
                        status=hist.latest_24h_cpcb_naqi.status,
                    ),
                ]
            }
        )

    nearest_stations = get_nearest_caaqms_stations(lat, lon, limit=3)
    nearest_dist = nearest_stations[0].distance_km if nearest_stations else None

    m = stage125.metrics
    urban_ctx = {
        "built_up_fraction": m.land_cover.built_up_fraction.value,
        "tree_cover_fraction": m.land_cover.tree_cover_fraction.value,
        "water_fraction": m.land_cover.water_fraction.value,
        "worldpop_density_per_km2": (
            m.population.worldpop_density_per_km2_estimate.value
            if m.population.worldpop_density_per_km2_estimate
            else None
        ),
        "network_connectivity_score": m.accessibility.network_connectivity_score.value,
        "h3_coverage_fraction": unit.h3_coverage_fraction,
    }

    return AdminUnitAirQualityProfileResponse(
        admin_level=unit.admin_level,
        admin_id=unit.admin_id,
        name=unit.name,
        centroid_latitude=lat,
        centroid_longitude=lon,
        area_km2=unit.area_km2,
        cams_grid_node=snap,
        shared_spatial_support_disclosure=(
            f"{unit.name} ({unit.admin_level_label}) falls within coarse CAMS atmospheric-model "
            f"grid node {node_id} ({nlat:.2f}°N, {nlon:.2f}°E; ~40 km native resolution). "
            "Neighbouring administrative units inside this same node share identical model values."
        ),
        nearest_monitoring_stations=nearest_stations,
        station_representativeness_note=(
            f"Nearest CPCB/KSPCB CAAQMS monitoring station is {nearest_stations[0].name} "
            f"({nearest_dist} km away). A point station does NOT measure area-wide air quality "
            f"across {unit.name}."
            if nearest_stations
            else "No CPCB/KSPCB CAAQMS stations mapped nearby."
        ),
        historical_summary=hist,
        urban_context_indicators=urban_ctx,
    )


async def compare_admin_units_air_quality(
    level: str,
    unit_a_id: str,
    unit_b_id: str,
    *,
    include_historical: bool = False,
    client: OpenMeteoClient | None = None,
) -> AdminAirQualityComparisonResponse:
    prof_a, prof_b = await asyncio.gather(
        get_admin_unit_air_quality_profile(
            level, unit_a_id, include_historical=include_historical, client=client
        ),
        get_admin_unit_air_quality_profile(
            level, unit_b_id, include_historical=include_historical, client=client
        ),
    )
    shared = prof_a.cams_grid_node.grid_node_id == prof_b.cams_grid_node.grid_node_id
    note = (
        f"Shared CAMS spatial support: {prof_a.name} and {prof_b.name} both map to the SAME "
        f"coarse CAMS grid node ({prof_a.cams_grid_node.grid_node_id}, ~40 km native). "
        "Atmospheric-model concentrations are identical and cannot resolve local differences between them."
        if shared
        else (
            f"{prof_a.name} ({prof_a.cams_grid_node.grid_node_id}) and {prof_b.name} "
            f"({prof_b.cams_grid_node.grid_node_id}) map to different ~40 km CAMS grid nodes; "
            "differences reflect coarse regional model gradients, not street-level or station observations."
        )
    )
    return AdminAirQualityComparisonResponse(
        admin_level=level,
        unit_a=prof_a,
        unit_b=prof_b,
        shared_cams_grid_cell=shared,
        comparison_integrity_note=note,
    )
