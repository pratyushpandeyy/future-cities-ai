"""Offline unit and FastAPI ASGI tests for Phase 1 Live Environmental Intelligence."""

from __future__ import annotations

import asyncio
import unittest

import h3
import httpx

from app.main import app
from app.services.live_environment import (
    InvalidLocationQueryError,
    LiveEnvironmentService,
    set_live_environment_service_for_tests,
)
from app.services.providers.open_meteo_client import OpenMeteoClient


SAMPLE_WEATHER_PAYLOAD = {
    "latitude": 12.97,
    "longitude": 77.59,
    "current": {
        "time": "2026-12-20T12:30",
        "temperature_2m": 28.4,
        "apparent_temperature": 30.1,
        "relative_humidity_2m": 54,
        "wind_speed_10m": 11.2,
        "wind_direction_10m": 115,
        "precipitation": 0.0,
        "cloud_cover": 22,
    },
}

SAMPLE_AQ_PAYLOAD = {
    "latitude": 12.97,
    "longitude": 77.59,
    "current": {
        "time": "2026-12-20T12:00",
        "us_aqi": 92,
        "european_aqi": 48,
        "pm2_5": 31.6,
        "pm10": 58.2,
        "nitrogen_dioxide": 19.4,
        "ozone": 64.0,
    },
}


def _mock_client(handler) -> OpenMeteoClient:
    transport = httpx.MockTransport(handler)
    async_client = httpx.AsyncClient(transport=transport)
    return OpenMeteoClient(http_client=async_client, timeout_seconds=2.0)


async def _asgi_get(url: str, params: dict | None = None) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        return await client.get(url, params=params)


class LiveEnvironmentTests(unittest.TestCase):
    def tearDown(self) -> None:
        set_live_environment_service_for_tests(None)

    def test_successful_weather_and_air_quality_units_and_structure(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if "air-quality" in str(request.url):
                return httpx.Response(200, json=SAMPLE_AQ_PAYLOAD)
            return httpx.Response(200, json=SAMPLE_WEATHER_PAYLOAD)

        svc = LiveEnvironmentService(client=_mock_client(handler), cache_ttl_seconds=300.0)
        res = asyncio.run(svc.get_current_environment(latitude=12.9716, longitude=77.5946))

        self.assertEqual(res.freshness.overall_status, "available")
        self.assertFalse(res.freshness.cache_hit)
        self.assertEqual(res.weather.status, "available")
        self.assertEqual(res.air_quality.status, "available")
        self.assertAlmostEqual(res.weather.temperature_2m_c, 28.4)
        self.assertAlmostEqual(res.weather.apparent_temperature_c, 30.1)
        self.assertAlmostEqual(res.weather.relative_humidity_pct, 54.0)
        self.assertAlmostEqual(res.weather.wind_speed_10m_kmh, 11.2)
        self.assertAlmostEqual(res.weather.wind_direction_10m_deg, 115.0)
        self.assertAlmostEqual(res.weather.precipitation_mm, 0.0)
        self.assertAlmostEqual(res.weather.cloud_cover_pct, 22.0)
        self.assertEqual(res.weather.units["temperature_2m_c"], "°C")
        self.assertEqual(res.weather.units["wind_speed_10m_kmh"], "km/h")

        # US AQI and European AQI clearly distinguished
        self.assertAlmostEqual(res.air_quality.us_aqi, 92.0)
        self.assertAlmostEqual(res.air_quality.european_aqi, 48.0)
        self.assertAlmostEqual(res.air_quality.pm2_5_ug_m3, 31.6)
        self.assertAlmostEqual(res.air_quality.pm10_ug_m3, 58.2)
        self.assertAlmostEqual(res.air_quality.nitrogen_dioxide_ug_m3, 19.4)
        self.assertAlmostEqual(res.air_quality.ozone_ug_m3, 64.0)
        self.assertEqual(res.air_quality.units["pm2_5_ug_m3"], "µg/m³")
        self.assertIn("NOT direct ground-sensor measurements", res.spatial.spatial_limitations)

    def test_missing_variables_preserved_as_none_not_zero(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if "air-quality" in str(request.url):
                return httpx.Response(
                    200,
                    json={
                        "current": {
                            "time": "2026-12-20T12:00",
                            "us_aqi": 80,
                            "european_aqi": None,
                            "pm2_5": 25.0,
                            # pm10, nitrogen_dioxide, ozone omitted
                        }
                    },
                )
            return httpx.Response(
                200,
                json={
                    "current": {
                        "time": "2026-12-20T12:30",
                        "temperature_2m": 27.0,
                        # other fields missing
                    }
                },
            )

        svc = LiveEnvironmentService(client=_mock_client(handler), cache_ttl_seconds=300.0)
        res = asyncio.run(svc.get_current_environment(latitude=12.97, longitude=77.59))

        self.assertEqual(res.weather.status, "partial")
        self.assertEqual(res.air_quality.status, "partial")
        self.assertEqual(res.freshness.overall_status, "partial")
        self.assertIsNone(res.weather.precipitation_mm)
        self.assertIn("precipitation_mm", res.weather.unavailable_variables)
        self.assertIsNone(res.air_quality.european_aqi)
        self.assertIsNone(res.air_quality.nitrogen_dioxide_ug_m3)
        self.assertIn("nitrogen_dioxide_ug_m3", res.air_quality.unavailable_variables)

    def test_external_api_timeout_and_failure_graceful_degradation(self) -> None:
        # 1. Partial failure: air-quality times out, weather succeeds
        def partial_timeout_handler(request: httpx.Request) -> httpx.Response:
            if "air-quality" in str(request.url):
                raise httpx.ReadTimeout("simulated AQ timeout")
            return httpx.Response(200, json=SAMPLE_WEATHER_PAYLOAD)

        svc_partial = LiveEnvironmentService(client=_mock_client(partial_timeout_handler))
        res_p = asyncio.run(svc_partial.get_current_environment(latitude=12.97, longitude=77.59))
        self.assertEqual(res_p.weather.status, "available")
        self.assertEqual(res_p.air_quality.status, "unavailable")
        self.assertIn("timeout", res_p.air_quality.error or "")
        self.assertEqual(res_p.freshness.overall_status, "partial")

        # 2. Total failure: both providers return HTTP 503
        def fail_both_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(503, text="Service Unavailable")

        svc_fail = LiveEnvironmentService(client=_mock_client(fail_both_handler))
        res_f = asyncio.run(svc_fail.get_current_environment(latitude=12.97, longitude=77.59))
        self.assertEqual(res_f.weather.status, "unavailable")
        self.assertEqual(res_f.air_quality.status, "unavailable")
        self.assertEqual(res_f.freshness.overall_status, "unavailable")
        self.assertIn("503", res_f.weather.error or "")

    def test_cache_hit_and_ttl_expiry(self) -> None:
        calls = {"count": 0}
        fake_now = {"t": 1000.0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["count"] += 1
            if "air-quality" in str(request.url):
                return httpx.Response(200, json=SAMPLE_AQ_PAYLOAD)
            return httpx.Response(200, json=SAMPLE_WEATHER_PAYLOAD)

        svc = LiveEnvironmentService(
            client=_mock_client(handler),
            cache_ttl_seconds=60.0,
            clock=lambda: fake_now["t"],
        )

        # First call -> miss (2 HTTP calls: weather + AQ)
        r1 = asyncio.run(svc.get_current_environment(latitude=12.9716, longitude=77.5946))
        self.assertFalse(r1.freshness.cache_hit)
        self.assertEqual(calls["count"], 2)

        # 30s later -> cache hit (0 additional HTTP calls)
        fake_now["t"] = 1030.0
        r2 = asyncio.run(svc.get_current_environment(latitude=12.9716, longitude=77.5946))
        self.assertTrue(r2.freshness.cache_hit)
        self.assertAlmostEqual(r2.freshness.cache_age_seconds, 30.0)
        self.assertEqual(calls["count"], 2)

        # 65s after initial call -> expired -> fresh fetch (+2 HTTP calls)
        fake_now["t"] = 1065.0
        r3 = asyncio.run(svc.get_current_environment(latitude=12.9716, longitude=77.5946))
        self.assertFalse(r3.freshness.cache_hit)
        self.assertEqual(calls["count"], 4)

    def test_h3_resolution_invalid_coordinates_and_fastapi_routes(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if "air-quality" in str(request.url):
                return httpx.Response(200, json=SAMPLE_AQ_PAYLOAD)
            return httpx.Response(200, json=SAMPLE_WEATHER_PAYLOAD)

        svc = LiveEnvironmentService(client=_mock_client(handler), cache_ttl_seconds=300.0)
        set_live_environment_service_for_tests(svc)

        # 1. Valid H3 r8 cell resolves exact centroid via h3.cell_to_latlng
        cell_id = h3.latlng_to_cell(12.9698, 77.7499, 8)
        exp_lat, exp_lon = h3.cell_to_latlng(cell_id)
        r_h3 = asyncio.run(_asgi_get("/api/environment/current", params={"h3_index": cell_id}))
        self.assertEqual(r_h3.status_code, 200)
        body = r_h3.json()
        self.assertEqual(body["spatial"]["input_mode"], "h3_cell")
        self.assertEqual(body["spatial"]["h3_index"], cell_id)
        self.assertEqual(body["spatial"]["h3_resolution"], 8)
        self.assertAlmostEqual(body["spatial"]["latitude"], round(exp_lat, 6), places=5)
        self.assertAlmostEqual(body["spatial"]["longitude"], round(exp_lon, 6), places=5)

        # 2. Bengaluru neighbourhood lookup works
        r_nb = asyncio.run(_asgi_get("/api/environment/current", params={"neighbourhood": "whitefield"}))
        self.assertEqual(r_nb.status_code, 200)
        self.assertEqual(r_nb.json()["spatial"]["neighbourhood"], "Whitefield")

        # 3. Bengaluru multi-cell H3 endpoint works
        cell_id_2 = h3.latlng_to_cell(12.9352, 77.6245, 8)
        r_batch = asyncio.run(
            _asgi_get("/api/environment/bengaluru/cells", params={"h3_indices": f"{cell_id},{cell_id_2}"})
        )
        self.assertEqual(r_batch.status_code, 200)
        b_json = r_batch.json()
        self.assertEqual(b_json["total_cells"], 2)
        self.assertEqual(b_json["available_cells"], 2)

        # 4. Invalid coordinates & invalid H3 cell rejected with HTTP 400
        self.assertEqual(
            asyncio.run(_asgi_get("/api/environment/current", params={"latitude": 95.0, "longitude": 77.5})).status_code,
            400,
        )
        self.assertEqual(
            asyncio.run(_asgi_get("/api/environment/current", params={"latitude": 12.9, "longitude": 200.0})).status_code,
            400,
        )
        self.assertEqual(
            asyncio.run(_asgi_get("/api/environment/current", params={"h3_index": "not_an_h3_cell"})).status_code,
            400,
        )
        self.assertEqual(
            asyncio.run(_asgi_get("/api/environment/current")).status_code,
            400,
        )


if __name__ == "__main__":
    unittest.main()
