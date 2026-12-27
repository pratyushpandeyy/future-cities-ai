"""Stage 17 — Tests for Urban Adaptation Decision Intelligence & Advisor Integration."""

from __future__ import annotations

import unittest

from fastapi.testclient import TestClient

from app.main import app
from app.services.adaptation_decision_intelligence import (
    build_advisor_adaptation_decision_evidence,
    compare_ward_adaptation_decisions,
    get_ward_adaptation_decision,
)
from app.services.adaptation_prioritisation import get_adaptation_priority_ward_detail
from app.services.advisor_evidence import AdvisorEvidenceRequest, build_advisor_evidence
from app.services.intervention_intelligence import get_ward_interventions

client = TestClient(app)


class TestStage17AdaptationDecision(unittest.TestCase):
    def test_ward_decision_synthesis_and_stage7_stage127_formula_preservation(self) -> None:
        dec = get_ward_adaptation_decision("central_033", year=2050, scenario="ssp245", month=4)
        api_orig = get_adaptation_priority_ward_detail("central_033", year=2050, scenario="ssp245", month=4)
        iv_orig = get_ward_interventions("central_033", year=2050, scenario="ssp245", month=4)

        # Stage 7 API score and rank preserved 100% unchanged
        self.assertEqual(
            dec.adaptation_priority_summary["adaptation_priority_score"],
            api_orig.priority_score,
        )
        self.assertEqual(dec.adaptation_priority_summary["city_rank"], api_orig.baseline_rank)

        # All 10 Stage 12.7 interventions preserved with exact suitability scores & separate confidence/feasibility
        self.assertEqual(len(dec.matched_interventions), len(iv_orig.interventions))
        orig_map = {iv.intervention_id: iv for iv in iv_orig.interventions}
        for iv in dec.matched_interventions:
            src = orig_map[iv.intervention_id]
            self.assertEqual(iv.suitability_score, src.suitability_score)
            self.assertEqual(iv.suitability_category, src.suitability_category)
            self.assertEqual(iv.evidence_confidence, src.evidence_confidence)
            self.assertEqual(iv.feasibility_proxy_status, src.implementation_feasibility_status)
            self.assertGreater(len(iv.supporting_observed_attributes), 0)
            self.assertGreater(len(iv.supporting_thermal_evidence), 0)
            self.assertGreater(len(iv.cautions_and_missing_info), 0)

        # Epistemic provenance preserved across all evidence snapshots
        self.assertGreaterEqual(len(dec.climate_and_thermal_context), 5)
        self.assertGreaterEqual(len(dec.urban_characteristics), 11)
        for snap in dec.climate_and_thermal_context + dec.urban_characteristics:
            self.assertTrue(snap.source)
            self.assertTrue(snap.data_period)
            self.assertTrue(snap.native_resolution)

        # LISA cluster & infrastructure context populated
        self.assertIn(dec.spatial_cluster_context.daytime_cluster, {"HH", "LL", "HL", "LH", "NS"})
        self.assertIn(dec.spatial_cluster_context.nighttime_cluster, {"HH", "LL", "HL", "LH", "NS"})
        self.assertGreaterEqual(dec.infrastructure_context.parks_inside_ward, 0)

    def test_ward_decision_comparison_and_differences(self) -> None:
        comp = compare_ward_adaptation_decisions(
            "central_033", "east_010", year=2050, scenario="ssp245", month=4
        )
        self.assertEqual(comp.ward_a.ward_uid, "central_033")
        self.assertEqual(comp.ward_b.ward_uid, "east_010")
        self.assertEqual(len(comp.intervention_comparison), 10)
        self.assertGreater(len(comp.why_leading_options_differ), 0)
        self.assertGreater(len(comp.comparability_and_missing_data_notes), 0)

        for row in comp.intervention_comparison:
            if row.ward_a_score is not None and row.ward_b_score is not None:
                self.assertAlmostEqual(
                    row.score_diff_a_minus_b or 0.0,
                    round(row.ward_a_score - row.ward_b_score, 1),
                    places=1,
                )

    def test_advisor_evidence_and_fastapi_routes(self) -> None:
        payload = build_advisor_adaptation_decision_evidence("central_033")
        self.assertEqual(payload["evidence_stage"], "stage_17_urban_adaptation_decision_intelligence")
        self.assertGreater(len(payload["top_matched_interventions"]), 0)

        structured = build_advisor_evidence(
            AdvisorEvidenceRequest(
                ward_uid="central_033",
                requested_aggregation="ward",
                include_live_environment=False,
            )
        )
        self.assertIsNotNone(structured.adaptation_decision_intelligence)

        r1 = client.get("/api/adaptation-decision/wards/central_033")
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r1.json()["ward_uid"], "central_033")

        r404 = client.get("/api/adaptation-decision/wards/no_such_ward_999")
        self.assertEqual(r404.status_code, 404)

        r_cmp = client.get(
            "/api/adaptation-decision/compare",
            params={"ward_a": "central_033", "ward_b": "east_010"},
        )
        self.assertEqual(r_cmp.status_code, 200)
        self.assertEqual(len(r_cmp.json()["intervention_comparison"]), 10)

        r_same = client.get(
            "/api/adaptation-decision/compare",
            params={"ward_a": "central_033", "ward_b": "central_033"},
        )
        self.assertEqual(r_same.status_code, 422)

    def test_stage1517_audit_ranking_direction_worldpop_and_dossier_parity(self) -> None:
        from app.services.adaptation_prioritisation import get_adaptation_priority_wards
        from app.services.urban_attribute_intelligence import (
            compare_gba_wards,
            get_ward_attribute_profile,
        )
        from app.services.urban_ward_aggregation import get_urban_ward_detail

        # Phase A: Rank #1 has strictly higher priority score than Rank #369
        all_api = get_adaptation_priority_wards(year=2050, scenario="ssp245", month=4)
        by_rank = {w.baseline_rank: w for w in all_api.wards if w.baseline_rank is not None}
        self.assertGreater(by_rank[1].priority_score or 0.0, by_rank[369].priority_score or 0.0)

        # Phase B & D: central_033 vs east_010 WorldPop density & 23-row dossier parity
        comp = compare_gba_wards("central_033", "east_010", year=2050, scenario="ssp245", month=4)
        prof_a = get_ward_attribute_profile("central_033")
        prof_b = get_ward_attribute_profile("east_010")
        det_a = get_urban_ward_detail("central_033", year=2050, scenario="ssp245", month=4)
        det_b = get_urban_ward_detail("east_010", year=2050, scenario="ssp245", month=4)

        pop_row = next(r for r in comp.rows if r.key == "population_density_per_km2")
        self.assertAlmostEqual(
            pop_row.ward_a_value or 0.0,
            det_a.metrics.population.worldpop_density_per_km2_estimate.value or 0.0,
            places=1,
        )
        self.assertAlmostEqual(
            pop_row.ward_b_value or 0.0,
            det_b.metrics.population.worldpop_density_per_km2_estimate.value or 0.0,
            places=1,
        )
        attr_a = {
            m.key: m.value
            for grp in (prof_a.urban_form, prof_a.natural_environment, prof_a.terrain_and_population, prof_a.thermal_context)
            for m in grp
        }
        attr_b = {
            m.key: m.value
            for grp in (prof_b.urban_form, prof_b.natural_environment, prof_b.terrain_and_population, prof_b.thermal_context)
            for m in grp
        }
        for r in comp.rows:
            if r.key in attr_a and attr_a[r.key] is not None and r.ward_a_value is not None:
                self.assertAlmostEqual(r.ward_a_value, attr_a[r.key], places=1)
            if r.key in attr_b and attr_b[r.key] is not None and r.ward_b_value is not None:
                self.assertAlmostEqual(r.ward_b_value, attr_b[r.key], places=1)

    def test_stage18_three_ward_demonstration_endpoint_and_integrity(self) -> None:
        resp = client.get("/api/adaptation-decision/demonstration", params={"year": 2050, "scenario": "ssp245", "month": 4})
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual([w["ward_uid"] for w in body["wards"]], ["central_033", "west_050", "east_010"])
        self.assertGreaterEqual(len(body["evidence_matrix"]), 45)
        self.assertEqual(len(body["why_neighbourhoods_differ"]["ward_profiles"]), 3)
        self.assertEqual(len(body["adaptation_planning_summary"]), 3)
        self.assertEqual(len(body["scientific_qualifications"]), 10)
        # Verify Sadashiva Nagara LISA LL cluster and Basavanapura partial accessibility preserved
        west = next(w for w in body["wards"] if w["ward_uid"] == "west_050")
        east = next(w for w in body["wards"] if w["ward_uid"] == "east_010")
        self.assertEqual(west["lisa_day_cluster"], "LL")
        self.assertEqual(east["accessibility_completeness"], "partial")


if __name__ == "__main__":
    unittest.main()
