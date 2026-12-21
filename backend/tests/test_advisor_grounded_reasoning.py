"""Phase 3 offline unit tests for grounded AI Advisor reasoning and fallback."""

from __future__ import annotations

from contextlib import ExitStack
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.models.schemas import AdvisorQueryRequest
from app.services.advisor_engine import answer_advisor_query
from app.services.advisor_evidence import AdvisorEvidenceRequest, build_advisor_evidence
from app.services.ai_explanation import synthesize_grounded_advisor_analysis
from app.services.urban_intelligence import clear_urban_intelligence_cache
from app.services.urban_lst_serving import get_urban_lst_service
from app.services.urban_vulnerability import clear_urban_vulnerability_cache
from tests.test_advisor_evidence import _mock_live_env_response
from tests.test_urban_intelligence import patched_urban_layers


def _offline_advisor_context(*, live_h3: str | None = None):
    """Isolate offline advisor unit tests from Postgres, OSMnx, geocoder, and live APIs."""
    stack = ExitStack()
    stack.enter_context(patch("app.services.dataset_registry.is_database_configured", return_value=False))
    stack.enter_context(patch("app.services.boundaries.is_database_configured", return_value=False))
    stack.enter_context(patch("app.services.ai_explanation.is_llm_configured", return_value=False))
    stack.enter_context(patched_urban_layers(population_available=True, network_available=True))
    if live_h3 is not None:
        stack.enter_context(
            patch(
                "app.services.advisor_evidence._run_live_env_sync",
                return_value=_mock_live_env_response(live_h3),
            )
        )
    return stack


class AdvisorGroundedReasoningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.lst_service = get_urban_lst_service()
        # Pick a warm built-up cell (delta_lst > +1.0 C) and a water-heavy cell
        cls.warm_h3 = next(
            cid
            for cid, rec in cls.lst_service._track_b_pred_cache.items()
            if rec["status"] == "ok"
            and rec["predicted_delta_lst_c"] is not None
            and rec["predicted_delta_lst_c"] > 1.5
        )
        cls.water_heavy_h3 = next(
            cid
            for cid, rec in cls.lst_service._track_b_pred_cache.items()
            if rec["status"] == "unavailable_water_heavy"
        )

    def setUp(self) -> None:
        clear_urban_intelligence_cache()
        clear_urban_vulnerability_cache()

    def tearDown(self) -> None:
        clear_urban_intelligence_cache()
        clear_urban_vulnerability_cache()

    def test_deterministic_fallback_produces_grounded_urban_climate_analysis(self) -> None:
        with _offline_advisor_context(live_h3=self.warm_h3):
            resp = answer_advisor_query(
                AdvisorQueryRequest(
                    query_text="Why does this H3 cell have a high predicted surface-temperature anomaly, and what interventions should we investigate?",
                    h3_cell_id=self.warm_h3,
                    ssp_scenario="ssp245",
                    target_year=2050,
                    month=4,
                )
            )

        self.assertIsNotNone(resp.structured_evidence)
        self.assertIsNotNone(resp.grounded_analysis)
        self.assertEqual(resp.grounded_analysis.reasoning_source, "deterministic_grounded")
        self.assertIn(self.warm_h3, resp.direct_answer or "")
        # Must explicitly clarify ΔLST is not absolute surface temp or 2m air temp
        self.assertIn("not absolute surface temperature", (resp.direct_answer or "").lower())
        # All 4 evidence categories present and properly classified
        categories = {item.category for item in resp.evidence_used}
        self.assertEqual(
            categories,
            {"modelled", "gridded_live_estimate", "projected", "urban_context"},
        )
        # Adaptation considerations are unquantified (never invent cooling numbers)
        self.assertGreaterEqual(len(resp.adaptation_considerations), 1)
        for item in resp.adaptation_considerations:
            self.assertEqual(item.impact_status, "unquantified_requires_local_study")
        self.assertGreaterEqual(len(resp.citations), 2)
        self.assertIn(resp.confidence_level, {"high", "medium", "low"})

    def test_ssp_comparison_auto_detected_and_accurately_interpreted(self) -> None:
        with _offline_advisor_context():
            resp = answer_advisor_query(
                AdvisorQueryRequest(
                    query_text="How could Bengaluru climate conditions differ under SSP126 and SSP585 by 2090?",
                    neighbourhood="Whitefield",
                    target_year=2090,
                    month=4,
                    include_live_environment=False,
                )
            )

        clim = resp.structured_evidence["climate_projection"]
        self.assertEqual(clim["primary"]["resolved_ssp"], "ssp126")
        self.assertEqual(clim["comparison"]["resolved_ssp"], "ssp585")
        self.assertGreater(clim["scenario_delta"]["delta_tmax_c"], 0.0)
        self.assertIn("SSP1-2.6", resp.direct_answer or "")
        self.assertIn("SSP5-8.5", resp.direct_answer or "")

    def test_unavailable_water_heavy_cell_is_acknowledged_never_fabricated(self) -> None:
        with _offline_advisor_context():
            resp = answer_advisor_query(
                AdvisorQueryRequest(
                    query_text="Explain surface heat for this cell",
                    h3_cell_id=self.water_heavy_h3,
                    include_live_environment=False,
                )
            )

        self.assertIn("unavailable", (resp.direct_answer or "").lower())
        self.assertTrue(
            any("surface_heat_model" in lim for lim in resp.limitations_and_gaps)
        )
        modelled_item = next(
            item for item in resp.evidence_used if item.category == "modelled"
        )
        self.assertEqual(modelled_item.availability, "unavailable")

    def test_llm_malformed_output_falls_back_cleanly_and_valid_output_is_accepted(self) -> None:
        ev = build_advisor_evidence(
            AdvisorEvidenceRequest(
                h3_cell_id=self.warm_h3,
                include_live_environment=False,
            )
        )

        # 1. Malformed LLM response -> deterministic fallback
        with (
            patch("app.services.ai_explanation.is_llm_configured", return_value=True),
            patch(
                "app.services.ai_explanation.generate_structured_json",
                return_value=({"direct_answer": ""}, "llm:gemini/gemini-2.5-flash"),
            ),
        ):
            fb = synthesize_grounded_advisor_analysis(
                query_text="Why is this cell warm?",
                evidence=ev,
                retrieved_knowledge=[],
            )
        self.assertEqual(fb.reasoning_source, "deterministic_grounded")

        # 2. Valid LLM response -> preserves LLM prose + verified backend evidence_used & citations
        with (
            patch("app.services.ai_explanation.is_llm_configured", return_value=True),
            patch(
                "app.services.ai_explanation.generate_structured_json",
                return_value=(
                    {
                        "direct_answer": (
                            f"H3 cell {self.warm_h3} has an elevated scene-relative daytime "
                            "Track B ΔLST relative to Bengaluru's terrestrial median."
                        ),
                        "key_findings": ["Track B ΔLST is positive relative to terrestrial median."],
                        "adaptation_considerations": [
                            {
                                "intervention": "Cool roofs",
                                "rationale": "Worth investigating in high built-up cells.",
                                "evidence_basis": "Elevated built-up fraction.",
                                "caveat": "Unquantified without building-scale modelling.",
                            }
                        ],
                        "limitations_and_gaps": ["ΔLST is not 2m air temperature."],
                        "confidence_level": "medium",
                        "confidence_rationale": "Static model + CMIP6 available; live feed disabled.",
                    },
                    "llm:gemini/gemini-2.5-flash",
                ),
            ),
        ):
            llm_out = synthesize_grounded_advisor_analysis(
                query_text="Why is this cell warm?",
                evidence=ev,
                retrieved_knowledge=[],
            )
        self.assertEqual(llm_out.reasoning_source, "llm:gemini/gemini-2.5-flash")
        self.assertEqual(len(llm_out.adaptation_considerations), 1)
        self.assertEqual(
            llm_out.adaptation_considerations[0].impact_status,
            "unquantified_requires_local_study",
        )
        self.assertGreaterEqual(len(llm_out.evidence_used), 4)

    def test_fastapi_advisor_endpoint_returns_phase3_fields(self) -> None:
        with _offline_advisor_context():
            client = TestClient(app)
            r = client.post(
                "/api/advisor/query",
                json={
                    "query_text": "What environmental characteristics are associated with Whitefield?",
                    "neighbourhood": "Whitefield",
                    "ssp_scenario": "ssp370",
                    "target_year": 2050,
                    "month": 4,
                    "include_live_environment": False,
                },
            )
        self.assertEqual(r.status_code, 200)
        body = r.json()
        for key in (
            "direct_answer",
            "key_findings",
            "evidence_used",
            "adaptation_considerations",
            "limitations_and_gaps",
            "confidence_level",
            "citations",
            "structured_evidence",
            "grounded_analysis",
        ):
            self.assertIn(key, body)


if __name__ == "__main__":
    unittest.main()
