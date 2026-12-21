import unittest
from unittest.mock import patch

from app.models.schemas import AdvisorQueryRequest
from app.services.advisor_engine import answer_advisor_query
from app.services.urban_intelligence import clear_urban_intelligence_cache
from app.services.urban_vulnerability import clear_urban_vulnerability_cache
from tests.test_urban_intelligence import patched_urban_layers


class UrbanAdvisorIntegrationTests(unittest.TestCase):
    def setUp(self):
        clear_urban_intelligence_cache()
        clear_urban_vulnerability_cache()
        self._db_reg_patch = patch(
            "app.services.dataset_registry.is_database_configured",
            return_value=False,
        )
        self._db_bnd_patch = patch(
            "app.services.boundaries.is_database_configured",
            return_value=False,
        )
        self._llm_patch = patch(
            "app.services.ai_explanation.is_llm_configured",
            return_value=False,
        )
        self._live_env_patch = patch(
            "app.services.advisor_evidence._run_live_env_sync",
            side_effect=RuntimeError("offline unit test"),
        )
        self._db_reg_patch.start()
        self._db_bnd_patch.start()
        self._llm_patch.start()
        self._live_env_patch.start()

    def tearDown(self):
        self._live_env_patch.stop()
        self._llm_patch.stop()
        self._db_bnd_patch.stop()
        self._db_reg_patch.stop()
        clear_urban_intelligence_cache()
        clear_urban_vulnerability_cache()

    def test_bengaluru_advisor_query_attaches_h3_evidence_and_cites_focal_cell(self):
        with patched_urban_layers(population_available=True, network_available=True):
            response = answer_advisor_query(
                AdvisorQueryRequest(
                    query_text="How exposed is Whitefield to future heat in 2050?",
                    selected_preferences=["Heat sensitive", "Walking commute"],
                ),
            )

        self.assertIsNotNone(response.urban_h3_evidence)
        h3_ev = response.urban_h3_evidence
        self.assertEqual(h3_ev["pilot_city"], "Bengaluru")
        self.assertEqual(h3_ev["queried_locality"], "Whitefield")
        self.assertGreater(h3_ev["cell_count_evaluated"], 50)

        focal = h3_ev["focal_cell"]
        self.assertIn("h3_cell_id", focal)
        focal_id = focal["h3_cell_id"]
        focal_score = focal["composite_heat_vulnerability"]["score"]
        self.assertIsNotNone(focal_score)

        # Explanation and key_risks must cite the exact focal H3 cell ID and score
        self.assertIn(focal_id, response.human_explanation.human_summary)
        self.assertIn(f"{focal_score:.1f}/100", response.human_explanation.human_summary)
        self.assertTrue(any(focal_id in risk for risk in response.key_risks))
        self.assertIn("Bengaluru H3 pilot evidence", response.confidence_note)

    def test_bengaluru_neighborhoods_resolve_to_distinct_focal_h3_cells(self):
        with patched_urban_layers(population_available=True, network_available=True):
            whitefield_resp = answer_advisor_query(
                AdvisorQueryRequest(
                    query_text="Assess Whitefield heat exposure in 2050",
                    selected_preferences=[],
                ),
            )
            jayanagar_resp = answer_advisor_query(
                AdvisorQueryRequest(
                    query_text="Assess Jayanagar heat exposure in 2050",
                    selected_preferences=[],
                ),
            )

        wf_cell = whitefield_resp.urban_h3_evidence["focal_cell"]["h3_cell_id"]
        jn_cell = jayanagar_resp.urban_h3_evidence["focal_cell"]["h3_cell_id"]
        self.assertNotEqual(wf_cell, jn_cell)

    def test_advisor_exposes_lowest_and_highest_vulnerability_cells_and_caveats(self):
        with patched_urban_layers(population_available=False, network_available=True):
            response = answer_advisor_query(
                AdvisorQueryRequest(
                    query_text="Which Bengaluru neighbourhoods have lower heat exposure and better green cover?",
                    selected_preferences=["Outdoor lifestyle"],
                ),
            )

        h3_ev = response.urban_h3_evidence
        self.assertIsNotNone(h3_ev)
        self.assertEqual(len(h3_ev["lowest_vulnerability_cells"]), 3)
        self.assertEqual(len(h3_ev["highest_vulnerability_cells"]), 3)
        self.assertLessEqual(
            h3_ev["lowest_vulnerability_cells"][0]["composite_heat_vulnerability_score"],
            h3_ev["highest_vulnerability_cells"][0]["composite_heat_vulnerability_score"],
        )
        # Flood hazard caveat and WorldClim resolution caveat must be preserved
        caveats_text = " ".join(h3_ev["uncertainty_and_caveats"])
        self.assertIn("2.5-arc-minute", caveats_text)
        self.assertIn("not a hydrological flood-inundation map", caveats_text)

    def test_non_bengaluru_city_keeps_global_advisor_behavior(self):
        response = answer_advisor_query(
            AdvisorQueryRequest(
                query_text="Should I live in Madrid in 2050?",
                selected_preferences=[],
            ),
        )

        self.assertIsNone(response.urban_h3_evidence)
        self.assertEqual(response.extracted_inputs.primary_location, "Madrid")


if __name__ == "__main__":
    unittest.main()
