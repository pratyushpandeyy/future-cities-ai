"""Stage 9 — Targeted Tests for Integrated AI Decision Support (Stages 6 + 7 + 8 + Advisor)."""

from __future__ import annotations

import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient

from app.main import app
from app.models.schemas import AdvisorQueryRequest
from app.services.advisor_engine import answer_advisor_query
from app.services.advisor_evidence import AdvisorEvidenceRequest, build_advisor_evidence
from app.services.ai_explanation import deterministic_grounded_analysis


class Stage9IntegratedAdvisorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)

    def test_unified_stage6_7_8_evidence_and_provenance(self) -> None:
        ev = build_advisor_evidence(
            AdvisorEvidenceRequest(
                ward_uid="central_004",
                requested_aggregation="ward",
                scenario="ssp245",
                year=2050,
                month=4,
                include_live_environment=False,
            )
        )
        self.assertIsNotNone(ev.ward_evidence)
        assert ev.ward_evidence is not None
        self.assertIsNotNone(ev.ward_evidence.adaptation_priority)
        self.assertIsNotNone(ev.ward_evidence.intervention_intelligence)
        ii = ev.ward_evidence.intervention_intelligence
        assert ii is not None
        self.assertEqual(len(ii["interventions"]), 10)

        analysis = deterministic_grounded_analysis(
            query_text="Which interventions are most suitable for Sampangirama Nagar, and what information is missing?",
            evidence=ev,
            retrieved_knowledge=[],
        )
        self.assertTrue(
            any(e.category == "deterministic_screening" for e in analysis.evidence_used)
        )
        self.assertTrue(any(c.url and c.url.startswith("https://") for c in analysis.citations))
        self.assertTrue(len(analysis.missing_information) > 0)
        self.assertTrue(len(analysis.suggested_next_investigations) > 0)
        self.assertIsNotNone(analysis.evidence_epistemic_note)

    def test_intervention_comparison_and_no_definitive_winner(self) -> None:
        ev = build_advisor_evidence(
            AdvisorEvidenceRequest(
                ward_uid="east_021",
                requested_aggregation="ward",
                scenario="ssp245",
                year=2050,
                month=4,
                include_live_environment=False,
            )
        )
        analysis = deterministic_grounded_analysis(
            query_text="Compare cool roofs and urban tree planting for Uday Nagar.",
            evidence=ev,
            retrieved_knowledge=[],
        )
        self.assertIn("cool_roofs", analysis.direct_answer)
        self.assertIn("urban_tree_planting", analysis.direct_answer)
        self.assertIn("Neither is declared a definitive winner", analysis.direct_answer)

    def test_cross_ward_comparison_and_scenario_reasoning(self) -> None:
        ev = build_advisor_evidence(
            AdvisorEvidenceRequest(
                ward_uid="central_004",
                comparison_ward_uid="east_021",
                requested_aggregation="ward",
                scenario="ssp585",
                year=2050,
                month=4,
                include_live_environment=False,
            )
        )
        assert ev.ward_evidence is not None
        self.assertIsNotNone(ev.ward_evidence.comparison_ward)
        analysis = deterministic_grounded_analysis(
            query_text="Compare Sampangirama Nagar with Uday Nagar on priority, robustness, urban greening, and SSP5-8.5 scenario sensitivity.",
            evidence=ev,
            retrieved_knowledge=[],
        )
        self.assertIn("Cross-ward comparison", analysis.direct_answer)
        self.assertIn("Uday Nagar", analysis.direct_answer)
        self.assertTrue(any("Scenario scope note" in f for f in analysis.key_findings))

    def test_unsupported_quantitative_claims_and_small_ward_caveats(self) -> None:
        ev = build_advisor_evidence(
            AdvisorEvidenceRequest(
                ward_uid="central_045",
                requested_aggregation="ward",
                scenario="ssp245",
                year=2050,
                month=4,
                include_live_environment=False,
            )
        )
        analysis = deterministic_grounded_analysis(
            query_text="How many degrees cooler will K.R Market get and how much will it cost?",
            evidence=ev,
            retrieved_knowledge=[],
        )
        self.assertIn("cannot estimate exact cooling", analysis.direct_answer)
        self.assertIn("smaller than a typical H3 resolution-8 cell", analysis.direct_answer)

    def test_advisor_endpoint_followup_and_auto_cross_ward_detection(self) -> None:
        with patch("app.services.ai_explanation.is_llm_configured", return_value=False):
            r = self.client.post(
                "/api/advisor/query",
                json={
                    "query_text": "Compare this ward with east_021 for urban greening and intervention suitability.",
                    "ward_uid": "central_004",
                    "requested_aggregation": "ward",
                    "ssp_scenario": "ssp245",
                    "target_year": 2050,
                    "month": 4,
                    "include_live_environment": False,
                },
            )
        self.assertEqual(r.status_code, 200)
        body = r.json()
        ga = body["grounded_analysis"]
        self.assertIn("Cross-ward comparison", ga["direct_answer"])
        self.assertIn("east_021", ga["direct_answer"])
        self.assertTrue(len(ga["missing_information"]) > 0)
        self.assertTrue(len(ga["citations"]) >= 3)


if __name__ == "__main__":
    unittest.main()

