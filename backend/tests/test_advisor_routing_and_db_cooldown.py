"""Focused regression tests for Advisor routing optimisation and DB unreachable cooldown."""

from __future__ import annotations

from contextlib import ExitStack
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from sqlalchemy.exc import OperationalError

from app.models.schemas import AdvisorQueryRequest
import app.services.advisor_engine as advisor_engine
import app.services.dataset_registry as dataset_registry
from app.services.urban_lst_serving import get_urban_lst_service
from tests.test_advisor_evidence import _mock_live_env_response
from tests.test_urban_intelligence import patched_urban_layers


def _isolated_advisor_stack(live_h3: str | None = None) -> ExitStack:
    stack = ExitStack()
    stack.enter_context(
        patch("app.services.dataset_registry.is_database_configured", return_value=False)
    )
    stack.enter_context(
        patch("app.services.boundaries.is_database_configured", return_value=False)
    )
    stack.enter_context(
        patch("app.services.ai_explanation.is_llm_configured", return_value=False)
    )
    stack.enter_context(
        patched_urban_layers(population_available=True, network_available=True)
    )
    if live_h3 is not None:
        stack.enter_context(
            patch(
                "app.services.advisor_evidence._run_live_env_sync",
                return_value=_mock_live_env_response(live_h3),
            )
        )
    return stack


class AdvisorRoutingRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        lst_service = get_urban_lst_service()
        cls.sample_h3 = next(
            cid
            for cid, rec in lst_service._track_b_pred_cache.items()
            if rec["status"] == "ok" and rec["predicted_delta_lst_c"] is not None
        )

    def test_structured_bengaluru_urban_query_uses_phase2_and_skips_legacy_pipelines(self) -> None:
        with (
            _isolated_advisor_stack(live_h3=self.sample_h3),
            patch(
                "app.services.advisor_engine.build_advisor_evidence",
                wraps=advisor_engine.build_advisor_evidence,
            ) as mock_build_ev,
            patch(
                "app.services.advisor_engine.build_bengaluru_h3_advisor_evidence",
                wraps=advisor_engine.build_bengaluru_h3_advisor_evidence,
            ) as mock_legacy_h3,
            patch(
                "app.services.advisor_engine.generate_recommendations",
                wraps=advisor_engine.generate_recommendations,
            ) as mock_recs,
            patch(
                "app.services.advisor_engine.explain_climate_impact",
                wraps=advisor_engine.explain_climate_impact,
            ) as mock_legacy_explain,
        ):
            resp = advisor_engine.answer_advisor_query(
                AdvisorQueryRequest(
                    query_text="Explain the Track B daytime delta LST and SSP2-4.5 projection for this cell.",
                    h3_cell_id=self.sample_h3,
                    requested_aggregation="cell",
                    ssp_scenario="ssp245",
                    target_year=2050,
                    month=4,
                    include_live_environment=True,
                )
            )

        mock_build_ev.assert_called_once()
        mock_legacy_h3.assert_not_called()
        mock_recs.assert_not_called()
        mock_legacy_explain.assert_not_called()

        self.assertIsNotNone(resp.structured_evidence)
        self.assertIsNotNone(resp.grounded_analysis)
        self.assertIsNone(resp.urban_h3_evidence)
        self.assertEqual(resp.suggested_comparison_locations, [])
        self.assertEqual(
            resp.system_audit.recommendation_model,
            "skipped_for_structured_urban_query",
        )
        self.assertIn(self.sample_h3, resp.direct_answer or "")

    def test_bengaluru_relocation_query_still_invokes_legacy_relocation_pipeline(self) -> None:
        with (
            _isolated_advisor_stack(),
            patch(
                "app.services.advisor_engine.build_bengaluru_h3_advisor_evidence",
                wraps=advisor_engine.build_bengaluru_h3_advisor_evidence,
            ) as mock_legacy_h3,
            patch(
                "app.services.advisor_engine.generate_recommendations",
                wraps=advisor_engine.generate_recommendations,
            ) as mock_recs,
        ):
            resp = advisor_engine.answer_advisor_query(
                AdvisorQueryRequest(
                    query_text="I live in Whitefield and want to relocate to a cooler city by 2050.",
                    neighbourhood="Whitefield",
                    include_live_environment=False,
                )
            )

        mock_legacy_h3.assert_called_once()
        mock_recs.assert_called_once()
        self.assertIsNotNone(resp.urban_h3_evidence)
        self.assertGreaterEqual(len(resp.suggested_comparison_locations), 1)
        self.assertNotEqual(
            resp.system_audit.recommendation_model,
            "skipped_for_structured_urban_query",
        )

    def test_cross_city_comparison_preserves_legacy_scoring_behaviour(self) -> None:
        with (
            _isolated_advisor_stack(),
            patch(
                "app.services.advisor_engine.generate_recommendations",
                wraps=advisor_engine.generate_recommendations,
            ) as mock_recs,
        ):
            resp = advisor_engine.answer_advisor_query(
                AdvisorQueryRequest(
                    query_text="I live in Whitefield. Should I consider Pune or Manchester by 2050?",
                    neighbourhood="Whitefield",
                    include_live_environment=False,
                )
            )

        mock_recs.assert_called_once()
        comparison_names = {
            loc.location_name for loc in resp.suggested_comparison_locations
        }
        self.assertIn("Pune", comparison_names)
        self.assertIn("Manchester", comparison_names)


class DatabaseCooldownRegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._orig_retry_after = dataset_registry._db_retry_after_monotonic
        dataset_registry._db_retry_after_monotonic = 0.0

    def tearDown(self) -> None:
        dataset_registry._db_retry_after_monotonic = self._orig_retry_after

    def test_unreachable_db_cooldown_suppresses_retries_until_expiry_and_recovers(self) -> None:
        fake_clock = [100.0]

        def fake_monotonic() -> float:
            return fake_clock[0]

        fake_row = SimpleNamespace(
            id=1,
            dataset_key="worldclim_cmip6",
            name="WorldClim CMIP6",
            category="climate_projection",
            provider="WorldClim",
            source_url="https://www.worldclim.org/",
            storage_uri=None,
            data_format="geotiff",
            spatial_resolution="2.5 arc-minutes",
            temporal_resolution="monthly",
            start_year=2021,
            end_year=2100,
            variables=["tmax", "tmin", "prec"],
            scenarios=["ssp126", "ssp245", "ssp370", "ssp585"],
            geographic_coverage="global",
            status="available",
            license_name="CC-BY",
            attribution="WorldClim",
        )

        # First call fails with OperationalError; subsequent calls after recovery succeed
        failing_ctx = MagicMock()
        failing_ctx.__enter__.side_effect = OperationalError(
            "SELECT 1", {}, Exception("connection refused")
        )

        success_session = MagicMock()
        success_session.query.return_value.order_by.return_value.all.return_value = [
            fake_row
        ]
        success_ctx = MagicMock()
        success_ctx.__enter__.return_value = success_session
        success_ctx.__exit__.return_value = False

        mock_session_local = MagicMock(
            side_effect=[failing_ctx, success_ctx, success_ctx]
        )

        with (
            patch.object(dataset_registry, "is_database_configured", return_value=True),
            patch.object(dataset_registry, "SessionLocal", mock_session_local),
            patch.object(dataset_registry.time, "monotonic", side_effect=fake_monotonic),
        ):
            # 1. Initial call fails and starts 30s cooldown
            r1 = dataset_registry.load_database_datasets()
            self.assertEqual(r1, [])
            self.assertEqual(mock_session_local.call_count, 1)

            # 2. Repeated calls within the 30s cooldown do NOT attempt new DB connections
            fake_clock[0] = 105.0
            r2 = dataset_registry.load_database_datasets()
            fake_clock[0] = 129.9
            r3 = dataset_registry.load_database_datasets()
            self.assertEqual(r2, [])
            self.assertEqual(r3, [])
            self.assertEqual(mock_session_local.call_count, 1)

            # 3. After cooldown expiry (100.0 + 30.0 = 130.0), retry occurs and succeeds
            fake_clock[0] = 130.5
            r4 = dataset_registry.load_database_datasets()
            self.assertEqual(mock_session_local.call_count, 2)
            self.assertEqual(len(r4), 1)
            self.assertEqual(r4[0].dataset_key, "worldclim_cmip6")
            self.assertEqual(dataset_registry._db_retry_after_monotonic, 0.0)

            # 4. Subsequent call immediately queries DB normally without cooldown
            fake_clock[0] = 131.0
            r5 = dataset_registry.load_database_datasets()
            self.assertEqual(mock_session_local.call_count, 3)
            self.assertEqual(len(r5), 1)


if __name__ == "__main__":
    unittest.main()
