"""Stage 7 — Automated Unit, Sensitivity, API, and Advisor Tests for Adaptation Prioritisation."""

from __future__ import annotations

import unittest
from fastapi.testclient import TestClient
import numpy as np

from app.main import app
from app.services.adaptation_prioritisation import (
    DEFAULT_WEIGHTS,
    METHODOLOGY_VERSION,
    PREDEFINED_WEIGHT_SCENARIOS,
    classify_priority_category,
    classify_ranking_robustness,
    compute_adaptive_capacity_deficit,
    compute_spearman_correlation,
    compute_top_k_overlap_and_jaccard,
    compute_weighted_priority_score,
    load_persisted_sensitivity_asset,
    rank_scores_descending,
    run_dirichlet_monte_carlo,
)


class AdaptationPriorityMethodologyTests(unittest.TestCase):
    def test_baseline_formula_weights_and_no_double_counting(self) -> None:
        self.assertAlmostEqual(sum(DEFAULT_WEIGHTS.values()), 1.0, places=9)
        for key, scen in PREDEFINED_WEIGHT_SCENARIOS.items():
            self.assertAlmostEqual(
                sum(scen["weights"].values()), 1.0, places=9, msg=f"Scenario {key} weights must sum to 1"
            )
            self.assertEqual(set(scen["weights"].keys()), {"H", "E", "S", "A"})

        score, status, missing, eff = compute_weighted_priority_score(
            {"H": 60.0, "E": 80.0, "S": 70.0, "A": 50.0},
            {"H": "complete", "E": "complete", "S": "complete", "A": "complete"},
            DEFAULT_WEIGHTS,
        )
        self.assertEqual(score, 65.0)
        self.assertEqual(status, "complete")
        self.assertEqual(missing, [])
        self.assertEqual(eff, {"H": 0.25, "E": 0.25, "S": 0.25, "A": 0.25})

    def test_adaptive_capacity_deficit_inversion_and_missing_handling(self) -> None:
        # Higher cooling (80) & accessibility (90) -> low deficit (15.0)
        val, status, missing = compute_adaptive_capacity_deficit(
            green_cooling=80.0,
            green_completeness="complete",
            network_accessibility=90.0,
            accessibility_completeness="complete",
        )
        self.assertEqual(val, 15.0)
        self.assertEqual(status, "complete")
        self.assertEqual(missing, [])

        # Missing accessibility must NOT be coerced to 0.0 (which would make deficit 100)
        val_p, status_p, missing_p = compute_adaptive_capacity_deficit(
            green_cooling=70.0,
            green_completeness="complete",
            network_accessibility=None,
            accessibility_completeness="unavailable",
        )
        self.assertEqual(val_p, 30.0)
        self.assertEqual(status_p, "partial")
        self.assertEqual(missing_p, ["network_accessibility"])

        # Both missing -> None & unavailable
        val_u, status_u, missing_u = compute_adaptive_capacity_deficit(
            green_cooling=None,
            green_completeness="unavailable",
            network_accessibility=None,
            accessibility_completeness="unavailable",
        )
        self.assertIsNone(val_u)
        self.assertEqual(status_u, "unavailable")
        self.assertEqual(set(missing_u), {"green_cooling", "network_accessibility"})

    def test_priority_category_fixed_thresholds(self) -> None:
        self.assertEqual(classify_priority_category(70.0), "Very High")
        self.assertEqual(classify_priority_category(69.99), "High")
        self.assertEqual(classify_priority_category(55.0), "High")
        self.assertEqual(classify_priority_category(54.99), "Moderate")
        self.assertEqual(classify_priority_category(40.0), "Moderate")
        self.assertEqual(classify_priority_category(39.99), "Low")
        self.assertEqual(classify_priority_category(None), "Unavailable")

    def test_partial_and_unavailable_score_rules(self) -> None:
        # 3 of 4 available -> partial with transparent renormalized weights
        score, status, missing, eff = compute_weighted_priority_score(
            {"H": 60.0, "E": 90.0, "S": 60.0, "A": None},
            {"H": "complete", "E": "complete", "S": "complete", "A": "unavailable"},
            DEFAULT_WEIGHTS,
        )
        self.assertEqual(score, 70.0)
        self.assertEqual(status, "partial")
        self.assertEqual(missing, ["A"])
        self.assertAlmostEqual(sum(eff.values()), 1.0, places=5)

        # Only 2 of 4 available -> unavailable (never 0 or Low)
        score_u, status_u, missing_u, eff_u = compute_weighted_priority_score(
            {"H": 60.0, "E": None, "S": 60.0, "A": None},
            {"H": "complete", "E": "unavailable", "S": "complete", "A": "unavailable"},
            DEFAULT_WEIGHTS,
        )
        self.assertIsNone(score_u)
        self.assertEqual(status_u, "unavailable")
        self.assertEqual(classify_priority_category(score_u), "Unavailable")
        self.assertEqual(set(missing_u), {"E", "A"})
        self.assertEqual(eff_u, {})


class AdaptationPrioritySensitivityTests(unittest.TestCase):
    def test_monte_carlo_determinism_and_ranking_metrics(self) -> None:
        uids = [f"w_{i:02d}" for i in range(25)]
        mat = np.array(
            [[50.0 + i, 40.0 + 1.5 * i, 45.0 + i, 35.0 + 0.8 * i] for i in range(25)],
            dtype=np.float64,
        )
        r1 = run_dirichlet_monte_carlo(ward_uids=uids, dim_matrix=mat, n_simulations=500, seed=42)
        r2 = run_dirichlet_monte_carlo(ward_uids=uids, dim_matrix=mat, n_simulations=500, seed=42)
        self.assertEqual(r1, r2)
        # Strictly highest ward w_24 should always be rank 1 with top20_frequency == 1.0
        self.assertEqual(r1["w_24"]["best_rank"], 1)
        self.assertEqual(r1["w_24"]["median_rank"], 1.0)
        self.assertEqual(r1["w_24"]["top20_frequency"], 1.0)

    def test_spearman_and_jaccard_helpers(self) -> None:
        scores_a = {f"w{i:02d}": float(100 - i) for i in range(30)}
        scores_b = {f"w{i:02d}": float(100 - i) for i in range(30)}
        ranks_a = rank_scores_descending(scores_a)
        ranks_b = rank_scores_descending(scores_b)
        self.assertEqual(compute_spearman_correlation(ranks_a, ranks_b), 1.0)
        ov, jac = compute_top_k_overlap_and_jaccard(ranks_a, ranks_b, k=20)
        self.assertEqual(ov, 20)
        self.assertEqual(jac, 1.0)

    def test_stage71_jaccard_boundary_ties_deterministic_fixed_k(self) -> None:
        # Regression test: 3-way tie at rank 20 must NOT inflate top-20 set size past 20
        scores_a = {f"w{i:02d}": float(100 - i) for i in range(30)}
        scores_b = dict(scores_a)
        # Swap w19 out and create a 3-way tie at score 81.0 across w19, w20, w21
        scores_b["w19"] = 70.0
        scores_b["w20"] = 81.0
        scores_b["w21"] = 81.0
        scores_b["w22"] = 81.0
        ranks_a = rank_scores_descending(scores_a)
        ranks_b = rank_scores_descending(scores_b)
        # Under competition ranking, w20, w21, w22 all have rank 20
        self.assertEqual(ranks_b["w20"], 20)
        self.assertEqual(ranks_b["w21"], 20)
        self.assertEqual(ranks_b["w22"], 20)
        # Deterministic top-20 slice picks w20 (alphabetically first), yielding exact 20-element sets
        ov, jac = compute_top_k_overlap_and_jaccard(ranks_a, ranks_b, k=20)
        self.assertEqual(ov, 19)
        self.assertAlmostEqual(jac, round(19 / (20 + 20 - 19), 4), places=4)
        self.assertEqual(jac, 0.9048)

    def test_stage71_sensitivity_classification_boundaries(self) -> None:
        self.assertEqual(classify_ranking_robustness(0.0), "high")
        self.assertEqual(classify_ranking_robustness(25.0), "high")
        self.assertEqual(classify_ranking_robustness(25.01), "moderate")
        self.assertEqual(classify_ranking_robustness(60.0), "moderate")
        self.assertEqual(classify_ranking_robustness(60.01), "sensitive")
        self.assertEqual(classify_ranking_robustness(None), "unavailable")

    def test_persisted_sensitivity_asset_loaded_and_valid(self) -> None:
        asset = load_persisted_sensitivity_asset()
        self.assertIsNotNone(asset)
        assert asset is not None
        self.assertEqual(asset["methodology_version"], METHODOLOGY_VERSION)
        self.assertEqual(asset["monte_carlo_uniform"]["n_simulations"], 5000)
        self.assertEqual(len(asset["monte_carlo_uniform"]["per_ward"]), 369)
        self.assertEqual(len(asset["level1_predefined_stability"]), 6)


class AdaptationPriorityApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)

    def test_wards_endpoint_all_369_and_corporation_filter(self) -> None:
        r = self.client.get("/api/adaptation-priority/wards?year=2050&scenario=ssp245&month=4")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data["ward_count"], 369)
        self.assertEqual(data["eligible_ward_count"], 369)
        self.assertEqual(data["complete_ward_count"] + data["partial_ward_count"] + data["unavailable_ward_count"], 369)

        r_c = self.client.get("/api/adaptation-priority/wards?corporation=Central")
        self.assertEqual(r_c.status_code, 200)
        self.assertEqual(r_c.json()["ward_count"], 63)

    def test_ward_detail_sensitivity_and_404(self) -> None:
        r = self.client.get("/api/adaptation-priority/wards/central_045?year=2050&scenario=ssp585&month=4")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(d["gba_ward_uid"], "central_045")
        self.assertTrue(d["is_small_ward_sub_h3_r8"])
        self.assertIsNotNone(d["underlying_resolution_warning"])
        self.assertEqual(set(d["dimensions"].keys()), {"H", "E", "S", "A"})
        self.assertEqual(len(d["weighting_scenarios"]), 6)
        self.assertEqual(len(d["climate_scenario_sensitivity"]), 4)
        self.assertIsNotNone(d["sensitivity_summary"])

        r_sens = self.client.get("/api/adaptation-priority/wards/central_045/sensitivity")
        self.assertEqual(r_sens.status_code, 200)
        self.assertEqual(r_sens.json()["monte_carlo"]["n_simulations"], 5000)

        r_404 = self.client.get("/api/adaptation-priority/wards/nonexistent_999")
        self.assertEqual(r_404.status_code, 404)

    def test_corporations_and_methodology_endpoints(self) -> None:
        r_corp = self.client.get("/api/adaptation-priority/corporations?year=2050&scenario=ssp245&month=4")
        self.assertEqual(r_corp.status_code, 200)
        corps = r_corp.json()["corporations"]
        self.assertEqual(len(corps), 5)
        self.assertTrue(all(c["priority_score"] is not None for c in corps))

        r_meth = self.client.get("/api/adaptation-priority/methodology")
        self.assertEqual(r_meth.status_code, 200)
        meth = r_meth.json()
        self.assertEqual(meth["methodology_version"], METHODOLOGY_VERSION)
        self.assertEqual(meth["baseline_weights"], {"H": 0.25, "E": 0.25, "S": 0.25, "A": 0.25})
        self.assertFalse(meth["weight_selection_policy"]["empirically_calibrated"])
        self.assertIn("correlation_interpretation_note", meth)
        self.assertEqual(
            meth["priority_thresholds"]["status"],
            "initial_operational_thresholds_not_empirically_validated",
        )
        self.assertIn("caveat", meth["dimensions"]["A"])
        self.assertIn("caveat", meth["dimensions"]["E"])
        self.assertIn("caveat", meth["dimensions"]["H"])
        mc_meta = meth["sensitivity_analysis"]["level_2_monte_carlo"]
        self.assertIn("broad uniform exploration of the weight simplex", mc_meta["uniform_role"].lower())
        self.assertIn("narrower perturbation concentrated around equal weighting", mc_meta["constrained_role"].lower())
        self.assertNotIn("level1_predefined_stability", meth["sensitivity_analysis"].get("persisted_asset_summary") or {})

        # Verify live sensitivity endpoint uses corrected fixed-k heat_focused Jaccard (0.9048, not stale 0.8261)
        r_sens = self.client.get("/api/adaptation-priority/wards/central_045/sensitivity?year=2050&scenario=ssp245&month=4")
        self.assertEqual(r_sens.status_code, 200)
        hf_stab = r_sens.json()["scenario_stability_metrics"]["heat_focused"]
        self.assertEqual(hf_stab["top20_overlap"], 19)
        self.assertEqual(hf_stab["top20_jaccard"], 0.9048)

        r_bad = self.client.get("/api/adaptation-priority/wards?scenario=ssp999")
        self.assertEqual(r_bad.status_code, 422)


if __name__ == "__main__":
    unittest.main()
