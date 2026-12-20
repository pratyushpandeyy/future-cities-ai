# Live Environmental Intelligence (Phase 1)

Live Environmental Intelligence integrates current gridded weather and air-quality conditions from **Open-Meteo** into Future Cities AI's FastAPI backend and Bengaluru H3 (`r8`) spatial infrastructure.

## Endpoints

### 1. `GET /api/environment/current`
Returns current weather and air-quality data for a point, H3 cell, or Bengaluru neighbourhood.

**Query parameters (provide one location mode):**
- `latitude` & `longitude` (aliases `lat` & `lon`): WGS84 coordinates (`-90..90`, `-180..180`).
- `h3_index`: Valid H3 cell ID (e.g., Bengaluru `r8` cell); resolves to exact cell centroid via `h3.cell_to_latlng`.
- `neighbourhood`: Supported Bengaluru neighbourhood name (e.g., `whitefield`, `koramangala`, `indiranagar`, `jayanagar`, `hebbal`).
- `force_refresh` (optional, default `false`): Bypass TTL cache for a fresh provider fetch.

### 2. `GET /api/environment/bengaluru/cells`
Returns current weather and air-quality conditions associated with up to 25 Bengaluru H3 `r8` cells.

**Query parameters:**
- `h3_indices`: Comma-separated H3 cell IDs (max 25).
- `neighbourhood`: Optional Bengaluru neighbourhood name (resolves to its H3 `r8` cell if `h3_indices` is omitted).
- `force_refresh` (optional, default `false`).

## Data Providers, Variables & Units

| Domain | Provider | Variables | Units |
|---|---|---|---|
| **Weather** | Open-Meteo Weather API (`https://api.open-meteo.com/v1/forecast`, CC BY 4.0) | `temperature_2m_c`, `apparent_temperature_c`, `relative_humidity_pct`, `wind_speed_10m_kmh`, `wind_direction_10m_deg`, `precipitation_mm`, `cloud_cover_pct` | `°C`, `°C`, `%`, `km/h`, `°`, `mm`, `%` |
| **Air Quality** | Open-Meteo Air Quality API / CAMS (`https://air-quality-api.open-meteo.com/v1/air-quality`) | `us_aqi`, `european_aqi`, `pm2_5_ug_m3`, `pm10_ug_m3`, `nitrogen_dioxide_ug_m3`, `ozone_ug_m3` | US EPA AQI (`0-500`), European EEA AQI (`0-100+`), `µg/m³` |

- **US AQI vs. European AQI:** Both scales use different pollutant breakpoints and are reported as distinct fields (`us_aqi` and `european_aqi`), never conflated.
- **Missing variables:** Unavailable fields are returned as `null` and explicitly listed in `unavailable_variables` (never fabricated as `0.0`).

## Configuration (Environment Variables)

| Variable | Default | Purpose |
|---|---|---|
| `OPEN_METEO_WEATHER_URL` | `https://api.open-meteo.com/v1/forecast` | Weather endpoint override |
| `OPEN_METEO_AIR_QUALITY_URL` | `https://air-quality-api.open-meteo.com/v1/air-quality` | Air-quality endpoint override |
| `OPEN_METEO_TIMEOUT_SECONDS` | `8.0` | Per-request HTTP timeout (seconds) |
| `LIVE_ENVIRONMENT_CACHE_TTL_SECONDS` | `600.0` | In-memory cache TTL (seconds) |

## Caching, Freshness & Failure Handling

- Responses are cached in memory keyed by coordinates rounded to 3 decimal places (~110 m) for `LIVE_ENVIRONMENT_CACHE_TTL_SECONDS` (default 10 minutes).
- Every response includes `freshness` (`retrieved_at_utc`, `cache_hit`, `cache_age_seconds`, `cache_ttl_seconds`, `overall_status`).
- Weather and air quality are fetched concurrently with `asyncio.gather(..., return_exceptions=True)`: if one provider times out or fails, the other still returns (`overall_status = "partial"`). Total outages (`overall_status = "unavailable"`) are never cached.

## Spatial-Resolution Limitations

Open-Meteo weather and air-quality outputs are **gridded, model-derived atmospheric estimates** (~1–11 km NWP weather grids; ~10–40 km CAMS/regional air-quality grids), **not** direct in-situ ground sensor measurements at individual H3 `r8` cells (~0.74 km²). No spatial interpolation across H3 cells is performed.
