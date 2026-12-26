"""Stage 12.6 — Focused offline tests for Metropolitan Air Quality Intelligence."""

from __future__ import annotations

import asyncio
import unittest
from unittest.mock import patch

from app.models.schemas import AdvisorQueryRequest
from app.services.admin_analytics_aggregation import get_metro_admin_analytics_store
from app.services.advisor_engine import answer_advisor_query
from app.services.advisor_evidence import AdvisorEvidenceRequest, build_advisor_evidence
from app.services.air_quality_intelligence import (
    BENGALURU_CAAQMS_STATIONS,
    BENGALURU_CAMS_GRID_NODES,
    _hist_node_cache,
    _live_node_cache,
    aggregate_hourly_cams_archive,
    compare_admin_units_air_quality,
    compute_indian_national_aqi,
    get_admin_unit_air_quality_profile,
    get_bengaluru_air_quality_overview,
    nearest_cams_grid_node,
)


class FakeOpenMeteoClient:
    """Deterministic offline mock for OpenMeteoClient."""

    async def fetch_current_air_quality(self, *, latitude: float, longitude: float) -> dict:
        return {
            "latitude": round(latitude, 1),
            "longitude": round(longitude, 1),
            "current": {
                "time": "2026-12-26T08:00",
                "pm2_5": 42.5,
                "pm10": 78.0,
                "nitrogen_dioxide": 18.2,
                "ozone": 64.0,
                "us_aqi": 118,
                "european_aqi": 56,
            },
        }

    async def fetch_historical_air_quality(
        self,
        *,
        latitude: float,
        longitude: float,
        start_date: str,
        end_date: str,
    ) -> dict:
        # 2 full days (48 hours) across Winter (Jan) and Monsoon (Jul)
        times = [f"2025-01-15T{h:02d}:00" for h in range(24)] + [
            f"2025-07-15T{h:02d}:00" for h in range(24)
        ]
        # Jan day exceeds PM2.5 > 60 and PM10 > 100; Jul day is clean
        pm25 = [72.0] * 24 + [18.0] * 24
        pm10 = [125.0] * 24 + [34.0] * 24
        no2 = [28.0] * 24 + [12.0] * 24
        o3 = [55.0] * 24 + [40.0] * 24
        return {
            "latitude": round(latitude, 1),
            "longitude": round(longitude, 1),
            "hourly": {
                "time": times,
                "pm2_5": pm25,
                "pm10": pm10,
                "nitrogen_dioxide": no2,
                "ozone": o3,
            },
        }


class TestStage126AirQuality(unittest.TestCase):
    def setUp(self) -> None:
        _live_node_cache.clear()
        _hist_node_cache.clear()
        self.mock_client = FakeOpenMeteoClient()

    def test_01_cpcb_indian_national_aqi_methodology_and_minimum_rule(self) -> None:
        # Valid 4-pollutant input: PM2.5=75 (Moderate ~150.5), PM10=90 (Satisfactory ~90.2), NO2=30 (Good 37.5), O3=80 (Satisfactory 80.4)
        res = compute_indian_national_aqi(
            pm2_5_24h=75.0, pm10_24h=90.0, no2_24h=30.0, o3_8h=80.0
        )
        self.assertEqual(res.status, "complete")
        self.assertEqual(res.dominant_pollutant, "pm2_5")
        self.assertEqual(res.category, "Moderate")
        self.assertIsNotNone(res.value)
        assert res.value is not None
        self.assertGreater(res.value, 100.0)
        self.assertLessEqual(res.value, 200.0)

        # Fewer than 3 pollutants -> strictly unavailable (never fabricated)
        incomplete = compute_indian_national_aqi(pm2_5_24h=45.0, pm10_24h=80.0)
        self.assertEqual(incomplete.status, "unavailable")
        self.assertIsNone(incomplete.value)
        self.assertIn("at least 3", incomplete.unavailable_reason or "")

        # 3 pollutants missing both PM2.5 and PM10 -> unavailable per CPCB rule
        no_pm = compute_indian_national_aqi(no2_24h=35.0, o3_8h=60.0)
        self.assertEqual(no_pm.status, "unavailable")
        self.assertIsNone(no_pm.value)

    def test_02_historical_aggregation_seasons_episodes_and_completeness(self) -> None:
        hourly = asyncio.run(
            self.mock_client.fetch_historical_air_quality(
                latitude=13.0, longitude=77.6, start_date="2025-01-01", end_date="2025-12-31"
            )
        )["hourly"]
        hist = aggregate_hourly_cams_archive(
            grid_node_id="cams:13.0:77.6",
            hourly=hourly,
            start_date="2025-01-01",
            end_date="2025-12-31",
            retrieved_at_utc="2026-12-26T08:00:00+00:00",
        )
        self.assertEqual(hist.status, "complete")
        self.assertEqual(hist.total_days_analysed, 2)
        self.assertEqual(hist.high_pm25_episode_days_gt_60, 1)
        self.assertEqual(hist.high_pm10_episode_days_gt_100, 1)
        seasons = {s.season: s for s in hist.seasonal_stats}
        self.assertIn("Winter (Dec-Feb)", seasons)
        self.assertIn("Monsoon (Jun-Sep)", seasons)
        self.assertGreater(
            float(seasons["Winter (Dec-Feb)"].pm2_5_mean_ug_m3 or 0.0),
            float(seasons["Monsoon (Jun-Sep)"].pm2_5_mean_ug_m3 or 0.0),
        )
        self.assertIsNotNone(hist.latest_24h_cpcb_naqi)
        assert hist.latest_24h_cpcb_naqi is not None
        self.assertEqual(hist.latest_24h_cpcb_naqi.status, "complete")

    def test_03_overview_separates_stations_and_native_cams_grid(self) -> None:
        with patch.dict("os.environ", {"OPENAQ_API_KEY": ""}):
            ov = asyncio.run(
                get_bengaluru_air_quality_overview(client=self.mock_client)  # type: ignore[arg-type]
            )
        self.assertEqual(len(ov.stations), len(BENGALURU_CAAQMS_STATIONS))
        self.assertEqual(len(ov.model_grid_nodes), len(BENGALURU_CAMS_GRID_NODES))
        self.assertGreater(ov.stations_inside_gba_count, ov.stations_outside_gba_count)
        for st in ov.stations:
            self.assertEqual(st.measurement_category, "ground_monitoring_station")
            self.assertEqual(st.observation_status, "unavailable_api_key_required")
            self.assertEqual(st.latest_observations, [])
        for node in ov.model_grid_nodes:
            self.assertEqual(node.measurement_category, "atmospheric_model_estimate")
            self.assertEqual(node.pollutants["pm2_5"].unit, "µg/m³")
            self.assertEqual(node.pollutants["pm10"].unit, "µg/m³")
            systems = {a.system for a in node.aqi_readings}
            self.assertEqual(systems, {"us_epa_aqi", "european_eea_aqi"})

    def test_04_admin_aq_profile_and_shared_cams_cell_comparison(self) -> None:
        store = get_metro_admin_analytics_store()
        taluk_ids = sorted(store.units_by_level["taluk"].keys())
        self.assertGreaterEqual(len(taluk_ids), 2)

        prof = asyncio.run(
            get_admin_unit_air_quality_profile(
                "taluk",
                taluk_ids[0],
                include_historical=True,
                client=self.mock_client,  # type: ignore[arg-type]
            )
        )
        self.assertEqual(prof.cams_grid_node.measurement_category, "atmospheric_model_estimate")
        aqi_systems = {a.system for a in prof.cams_grid_node.aqi_readings}
        # All 3 AQI systems are kept strictly separate
        self.assertEqual(
            aqi_systems,
            {"us_epa_aqi", "european_eea_aqi", "indian_national_aqi_cpcb"},
        )
        self.assertGreater(len(prof.nearest_monitoring_stations), 0)
        self.assertIn("does NOT measure area-wide", prof.station_representativeness_note)
        self.assertIn("built_up_fraction", prof.urban_context_indicators)

        # Find two municipalities/GPs sharing the same CAMS node to test disclosure
        gp_by_node: dict[str, list[str]] = {}
        for uid, meta in store.units_by_level["gram_panchayat"].items():
            nid, _, _ = nearest_cams_grid_node(
                float(meta.centroid_lat or 12.97), float(meta.centroid_lon or 77.59)
            )
            gp_by_node.setdefault(nid, []).append(uid)
        shared_pair = next(ids[:2] for ids in gp_by_node.values() if len(ids) >= 2)

        comp = asyncio.run(
            compare_admin_units_air_quality(
                "gram_panchayat",
                shared_pair[0],
                shared_pair[1],
                include_historical=False,
                client=self.mock_client,  # type: ignore[arg-type]
            )
        )
        self.assertTrue(comp.shared_cams_grid_cell)
        self.assertIn("SAME coarse CAMS grid node", comp.comparison_integrity_note)

    def test_05_advisor_grounding_includes_aq_intelligence_and_guardrails(self) -> None:
        store = get_metro_admin_analytics_store()
        gp_ids = sorted(store.units_by_level["gram_panchayat"].keys())
        ev = build_advisor_evidence(
            AdvisorEvidenceRequest(
                admin_level="gram_panchayat",
                admin_unit_id=gp_ids[0],
                requested_aggregation="admin_unit",
                scenario="ssp245",
                year=2050,
                month=4,
                include_live_environment=False,
            )
        )
        assert ev.metro_admin_evidence is not None
        aq_intel = ev.metro_admin_evidence.get("air_quality_intelligence")
        self.assertIsNotNone(aq_intel)
        self.assertIn("cams_grid_node_id", aq_intel)
        self.assertGreater(len(aq_intel["nearest_caaqms_stations"]), 0)

        with patch.dict("os.environ", {"GEMINI_API_KEY": "", "OPENAI_API_KEY": ""}):
            ans = answer_advisor_query(
                AdvisorQueryRequest(
                    query_text="What is the spatial resolution of air quality estimates and which monitoring stations are relevant?",
                    admin_level="gram_panchayat",
                    admin_unit_id=gp_ids[0],
                    requested_aggregation="admin_unit",
                    ssp_scenario="ssp245",
                    target_year=2050,
                    month=4,
                    include_live_environment=False,
                )
            )
        assert ans.grounded_analysis is not None
        self.assertTrue(
            any("CAMS Global" in f for f in ans.grounded_analysis.key_findings)
        )
        self.assertTrue(
            any("road-dust" in f for f in ans.grounded_analysis.key_findings)
        )


if __name__ == "__main__":
    unittest.main()
