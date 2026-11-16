import os
import unittest
from unittest.mock import patch

from app.models.schemas import ExplanationRequest, RAGQueryRequest
from app.services.advisor_parser import parse_advisor_query
from app.services.ai_explanation import explain_climate_impact
from app.services.llm_client import resolve_active_llm_provider
from app.services.rag_retrieval import retrieve_climate_knowledge
from app.services.urban_weather import (
    clear_urban_weather_cache,
    get_urban_weather,
)


class UrbanWeatherAndGeminiTests(unittest.TestCase):
    def setUp(self):
        clear_urban_weather_cache()

    def tearDown(self):
        clear_urban_weather_cache()

    def test_gemini_api_key_is_prioritized_by_llm_client(self):
        with patch.dict(
            os.environ,
            {
                "LLM_PROVIDER": "gemini",
                "GEMINI_API_KEY": "test-gemini-key",
                "GEMINI_EXPLANATION_MODEL": "gemini-2.5-flash",
                "OPENAI_API_KEY": "",
            },
            clear=False,
        ):
            provider, key, model = resolve_active_llm_provider()

        self.assertEqual(provider, "gemini")
        self.assertEqual(key, "test-gemini-key")
        self.assertEqual(model, "gemini-2.5-flash")

    def test_gemini_llm_explanation_synthesizes_grounded_response(self):
        fake_gemini_json = {
            "human_summary": "Whitefield H3 cell 866014417ffffff shows 58% built-up cover and 61,731 baseline residents.",
            "commute_impact": "ORR and Whitefield corridors face afternoon thermal stress; nearest hospital is 840m (geodesic).",
            "outdoor_activity_impact": "Morning and post-sunset hours are preferred.",
            "nighttime_recovery": "High impervious fraction slows nocturnal cooling per BCARP 2023.",
            "vulnerable_groups_note": "Prioritize shade and hydration for elderly residents.",
            "confidence_note": "High confidence on 10m WorldCover and 100m WorldPop; WorldClim is 2.5 arc-min.",
        }
        with patch.dict(
            os.environ,
            {"GEMINI_API_KEY": "test-gemini-key"},
            clear=False,
        ), patch(
            "app.services.llm_client.call_gemini_json",
            return_value=fake_gemini_json,
        ) as gemini_mock:
            result = explain_climate_impact(
                ExplanationRequest(
                    location="Whitefield",
                    region="Karnataka",
                    climate_region_type="highland",
                    year=2050,
                    warming_level=2.7,
                    season="Summer",
                    time_of_day="Afternoon",
                    livability_score=68,
                    heat_risk="Elevated",
                    flood_risk="Moderate",
                    outdoor_comfort="Moderate",
                    dominant_risk_driver="heat retention",
                    user_query="How exposed is Whitefield to heat in 2050?",
                ),
            )

        self.assertEqual(gemini_mock.call_count, 1)
        self.assertTrue(result.explanation_source.startswith("llm:gemini/"))
        self.assertIn("866014417ffffff", result.human_summary)

    def test_gemini_llm_query_parser_extracts_neighborhood_comparison(self):
        fake_parsed = {
            "primary_location": "Whitefield",
            "comparison_locations": ["Jayanagar"],
            "target_year": 2050,
            "warming_level": 2.4,
            "season": "Summer",
            "health_constraints": ["family or elderly sensitivity"],
            "lifestyle_constraints": ["walking commute"],
            "relocation_intent": True,
            "risk_tolerance": "low",
        }
        with patch.dict(
            os.environ,
            {"GEMINI_API_KEY": "test-gemini-key"},
            clear=False,
        ), patch(
            "app.services.llm_client.call_gemini_json",
            return_value=fake_parsed,
        ):
            extracted = parse_advisor_query(
                "My elderly parents walk daily; should we pick Whitefield or Jayanagar for 2050?",
                selected_preferences=[],
            )

        self.assertEqual(extracted.primary_location, "Whitefield")
        self.assertIn("Jayanagar", extracted.comparison_locations)
        self.assertTrue(extracted.relocation_intent)
        self.assertEqual(extracted.risk_tolerance, "low")

    def test_bengaluru_rag_retrieves_bcarp_and_iisc_knowledge(self):
        rag = retrieve_climate_knowledge(
            RAGQueryRequest(
                query="Whitefield vs Jayanagar urban heat island tree canopy BCARP Bengaluru",
                location="Bengaluru",
                climate_region_type="highland",
                season="Summer",
                hazard_types=["heat", "green cover"],
                max_chunks=4,
            ),
        )

        chunk_ids = {c.chunk_id for c in rag.chunks}
        self.assertTrue(
            bool(
                chunk_ids
                & {
                    "bengaluru-bcarp-2023-001",
                    "bengaluru-iisc-uhi-canopy-001",
                    "bengaluru-valley-hydrology-001",
                    "bengaluru-ksndmc-microclimate-001",
                }
            ),
        )

    def test_bengaluru_live_weather_nowcast_detects_localized_rain(self):
        def fake_batch(cells):
            records = []
            for idx, _cell in enumerate(cells):
                is_wet = idx == 0
                records.append(
                    {
                        "current": {
                            "time": "2026-11-16T16:45",
                            "temperature_2m": 25.4 if is_wet else 28.8,
                            "apparent_temperature": 27.1 if is_wet else 30.2,
                            "relative_humidity_2m": 84.0 if is_wet else 58.0,
                            "precipitation": 4.2 if is_wet else 0.0,
                            "rain": 1.8 if is_wet else 0.0,
                            "showers": 2.4 if is_wet else 0.0,
                            "weather_code": 81 if is_wet else 2,
                            "wind_speed_10m": 16.5 if is_wet else 9.2,
                        }
                    }
                )
            return records

        with patch(
            "app.services.urban_weather.request_open_meteo_batch",
            side_effect=fake_batch,
        ) as batch_mock:
            first = get_urban_weather(location="Whitefield", resolution=6, limit=6)
            second = get_urban_weather(location="Bengaluru", resolution=6, limit=6)

        # Cached on second call within TTL
        self.assertEqual(batch_mock.call_count, 1)
        self.assertTrue(first.supported)
        self.assertEqual(first.data_quality, "open_meteo_live_h3_nowcast_v1")
        self.assertEqual(first.summary.raining_cell_count, 1)
        self.assertEqual(first.summary.available_cells, 6)
        self.assertIn("Localized rain detected", first.summary.spatial_rain_divergence_note)
        self.assertTrue(first.cells[0].is_raining)
        self.assertFalse(first.cells[1].is_raining)
        self.assertTrue(second.cache_metadata.get("cache_hit"))

    def test_live_weather_failure_returns_honest_unavailable(self):
        with patch(
            "app.services.urban_weather.request_open_meteo_batch",
            side_effect=RuntimeError("Open-Meteo unreachable"),
        ):
            response = get_urban_weather(location="Bengaluru", resolution=6, limit=4)

        self.assertTrue(response.supported)
        self.assertEqual(response.data_quality, "live_weather_unavailable")
        self.assertEqual(response.summary.available_cells, 0)
        self.assertTrue(all(c.unavailable for c in response.cells))

    def test_unsupported_city_live_weather_returns_graceful_response(self):
        response = get_urban_weather(location="Paris", resolution=6, limit=4)
        self.assertFalse(response.supported)
        self.assertEqual(response.data_quality, "unsupported_city")


if __name__ == "__main__":
    unittest.main()
