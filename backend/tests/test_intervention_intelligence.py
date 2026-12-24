"""Stage 8 — Automated Tests for Evidence-Backed Intervention Intelligence."""

from __future__ import annotations

import unittest
from fastapi.testclient import TestClient

from app.main import app
from app.services.intervention_intelligence import (
    INTERVENTION_BY_ID,
    INTERVENTION_LIBRARY,
    INTERVENTION_LIBRARY_VERSION,
    _build_indicator_snapshot_from_ward,
    evaluate_intervention_for_indicators,
)


class InterventionLibraryAndRulesTests(unittest.TestCase):
    def test_library_schema_provenance_and_guardrails(self) -> None:
        self.assertGreaterEqual(len(INTERVENTION_LIBRARY), 8)
        self.assertLessEqual(len(INTERVENTION_LIBRARY), 12)
        seen_ids = set()
        for item in INTERVENTION_LIBRARY:
            self.assertNotIn(item.intervention_id, seen_ids)
            seen_ids.add(item.intervention_id)
            self.assertTrue(len(item.evidence_sources) >= 2)
            self.assertTrue(len(item.data_required_for_feasibility) >= 2)
            self.assertTrue(len(item.important_limitations) >= 1)
            for src in item.evidence_sources:
                self.assertTrue(src.title.strip())
                self.assertTrue(src.publisher_or_authors.strip())
                self.assertGreaterEqual(src.publication_year, 2000)
                self.assertTrue(src.url_or_doi.startswith("https://"))

    def test_suitability_rules_dense_hot_ward_vs_green_low_density_ward(self) -> None:
        dense_hot = _build_indicator_snapshot_from_ward(
            built_up_fraction=0.82,
            tree_cover_fraction=0.09,
            water_fraction=0.005,
            predicted_delta_lst_c=1.9,
            heat_hazard_score=60.0,
            population_exposure_score=92.0,
            heat_sensitivity_score=78.0,
            green_cooling_score=14.0,
            network_accessibility_score=76.0,
            network_connectivity_score=80.0,
            nearest_park_walk_m=950.0,
            nearest_hospital_walk_m=1200.0,
        )
        green_low = _build_indicator_snapshot_from_ward(
            built_up_fraction=0.22,
            tree_cover_fraction=0.48,
            water_fraction=0.04,
            predicted_delta_lst_c=-1.8,
            heat_hazard_score=52.0,
            population_exposure_score=28.0,
            heat_sensitivity_score=32.0,
            green_cooling_score=68.0,
            network_accessibility_score=45.0,
            network_connectivity_score=32.0,
            nearest_park_walk_m=300.0,
            nearest_hospital_walk_m=700.0,
        )

        # Cool roofs: strong in dense hot, limited in green low-built-up
        cr_hot = evaluate_intervention_for_indicators(INTERVENTION_BY_ID["cool_roofs"], dense_hot)
        cr_low = evaluate_intervention_for_indicators(INTERVENTION_BY_ID["cool_roofs"], green_low)
        self.assertEqual(cr_hot.suitability_category, "Strong candidate")
        self.assertEqual(cr_low.suitability_category, "Limited suitability")

        # Tree planting: strong where canopy low, limited where canopy already 48%
        tp_hot = evaluate_intervention_for_indicators(INTERVENTION_BY_ID["urban_tree_planting"], dense_hot)
        tp_low = evaluate_intervention_for_indicators(INTERVENTION_BY_ID["urban_tree_planting"], green_low)
        self.assertEqual(tp_hot.suitability_category, "Strong candidate")
        self.assertEqual(tp_low.suitability_category, "Limited suitability")

        # Cool pavements: ALWAYS capped at Potential candidate (never Strong) due to canyon glare trade-off
        cp_hot = evaluate_intervention_for_indicators(INTERVENTION_BY_ID["cool_pavements_targeted"], dense_hot)
        self.assertEqual(cp_hot.suitability_category, "Potential candidate")
        self.assertTrue(any("canyon" in r.lower() for r in cp_hot.reasons_against_suitability))

        # Blue-green lake restoration: strong where water_fraction >= 1.5%
        bg_lake = evaluate_intervention_for_indicators(
            INTERVENTION_BY_ID["blue_green_corridors_lake_restoration"], green_low
        )
        self.assertEqual(bg_lake.suitability_category, "Strong candidate")

        # Deterministic output check
        cr_hot_2 = evaluate_intervention_for_indicators(INTERVENTION_BY_ID["cool_roofs"], dense_hot)
        self.assertEqual(cr_hot.model_dump(), cr_hot_2.model_dump())

    def test_missing_data_yields_insufficient_data_never_zero_and_caveats_propagate(self) -> None:
        empty_snap = _build_indicator_snapshot_from_ward(
            built_up_fraction=None,
            tree_cover_fraction=None,
            water_fraction=None,
            predicted_delta_lst_c=None,
            heat_hazard_score=None,
            population_exposure_score=None,
            heat_sensitivity_score=None,
            green_cooling_score=None,
            network_accessibility_score=None,
            network_connectivity_score=None,
            nearest_park_walk_m=None,
            nearest_hospital_walk_m=None,
        )
        for defn in INTERVENTION_LIBRARY:
            res = evaluate_intervention_for_indicators(
                defn, empty_snap, is_small_ward=True, ward_completeness="partial"
            )
            self.assertEqual(
                res.suitability_category,
                "Insufficient data",
                msg=f"{defn.intervention_id} must return Insufficient data when inputs are None",
            )
            self.assertTrue(any("Small-ward caveat" in r for r in res.reasons_against_suitability))
            self.assertTrue(any("Partial ward coverage" in r for r in res.reasons_against_suitability))


class InterventionApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)

    def test_list_and_detail_endpoints(self) -> None:
        r = self.client.get("/api/interventions")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data["library_version"], INTERVENTION_LIBRARY_VERSION)
        self.assertEqual(data["total_interventions"], len(INTERVENTION_LIBRARY))
        self.assertGreaterEqual(len(data["scientific_guardrails"]), 4)

        r_one = self.client.get("/api/interventions/cool_roofs")
        self.assertEqual(r_one.status_code, 200)
        self.assertEqual(r_one.json()["intervention_id"], "cool_roofs")

        r_404 = self.client.get("/api/interventions/does_not_exist")
        self.assertEqual(r_404.status_code, 404)

    def test_ward_interventions_rationale_and_error_handling(self) -> None:
        r = self.client.get("/api/interventions/wards/central_045?year=2050&scenario=ssp245&month=4")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(d["gba_ward_uid"], "central_045")
        self.assertTrue(d["is_small_ward_sub_h3_r8"])
        self.assertEqual(len(d["interventions"]), len(INTERVENTION_LIBRARY))
        self.assertIn("suitability_counts", d)

        r_rat = self.client.get("/api/interventions/wards/central_045/cool_roofs/rationale")
        self.assertEqual(r_rat.status_code, 200)
        self.assertEqual(r_rat.json()["definition"]["intervention_id"], "cool_roofs")
        self.assertEqual(r_rat.json()["assessment"]["intervention_id"], "cool_roofs")

        self.assertEqual(self.client.get("/api/interventions/wards/unknown_999").status_code, 404)
        self.assertEqual(
            self.client.get("/api/interventions/wards/central_045?scenario=ssp999").status_code,
            422,
        )

    def test_cross_ward_comparison_endpoint(self) -> None:
        r = self.client.get(
            "/api/interventions/compare?intervention_id=cool_roofs&corporation=Central&year=2050&scenario=ssp245&month=4"
        )
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(d["ward_count"], 63)
        self.assertEqual(d["intervention_id"], "cool_roofs")
        self.assertEqual(sum(d["suitability_counts"].values()), 63)


if __name__ == "__main__":
    unittest.main()
