"""Stage 16 — Tests for Spatially Robust Urban Heat Analysis & Advisor Integration."""

from __future__ import annotations

import unittest

from fastapi.testclient import TestClient

from app.main import app
from app.services.advisor_evidence import AdvisorEvidenceRequest, build_advisor_evidence
from app.services.spatial_heat_analysis import (
    _bh_fdr,
    build_advisor_spatial_heat_evidence,
    get_robust_heat_relationships,
    get_spatial_autocorrelation_summary,
    get_urban_peri_urban_analysis,
)

client = TestClient(app)


class TestStage16SpatialHeatAnalysis(unittest.TestCase):
    def test_bh_fdr_adjustment_monotonicity_and_none_handling(self) -> None:
        qs = _bh_fdr([0.001, None, 0.04, 0.20])
        self.assertIsNone(qs[1])
        self.assertIsNotNone(qs[0])
        self.assertLessEqual(qs[0] or 1.0, qs[2] or 0.0)
        self.assertLessEqual(qs[2] or 1.0, qs[3] or 0.0)

    def test_global_moran_and_lisa_gba_wards(self) -> None:
        res = get_spatial_autocorrelation_summary("gba_wards")
        self.assertEqual(res.scope, "gba_wards")
        self.assertEqual(res.island_count, 0)
        self.assertGreaterEqual(res.median_neighbors, 4.0)
        self.assertEqual(len(res.global_moran), 6)

        for item in res.global_moran:
            self.assertEqual(item.sample_size, 369)
            self.assertEqual(item.missing_count, 0)
            self.assertIsNotNone(item.morans_i)
            self.assertGreater(item.morans_i or 0.0, 0.40)
            self.assertIsNotNone(item.permutation_p_value)
            self.assertLess(item.permutation_p_value or 1.0, 0.05)

        self.assertIsNotNone(res.local_lisa_gba_day)
        self.assertIsNotNone(res.local_lisa_gba_night)
        assert res.local_lisa_gba_day is not None
        assert res.local_lisa_gba_night is not None
        self.assertEqual(sum(res.local_lisa_gba_day.counts_by_cluster.values()), 369)
        self.assertEqual(sum(res.local_lisa_gba_night.counts_by_cluster.values()), 369)
        self.assertGreater(res.local_lisa_gba_day.counts_by_cluster["HH"], 20)
        self.assertGreater(res.local_lisa_gba_night.counts_by_cluster["HH"], 20)

    def test_global_moran_metro_unique_viirs_pixels_no_pseudoreplication(self) -> None:
        res = get_spatial_autocorrelation_summary("metro_unique_viirs_pixels")
        self.assertEqual(res.scope, "metro_unique_viirs_pixels")
        self.assertEqual(res.island_count, 0)
        self.assertEqual(res.median_neighbors, 8.0)
        for item in res.global_moran:
            # Must use unique native VIIRS pixels (<= 4,217), NOT 4,752 H3 cells
            self.assertLessEqual(item.sample_size, 4217)
            self.assertGreater(item.sample_size, 4000)
            self.assertGreater(item.morans_i or 0.0, 0.40)

    def test_urban_vs_peri_urban_reversal_analysis(self) -> None:
        upu = get_urban_peri_urban_analysis()
        self.assertEqual(upu.spatial_unit, "unique_viirs_native_pixel")
        self.assertEqual(upu.total_unique_pixels, 4217)
        self.assertEqual(len(upu.admin_strata), 2)
        self.assertEqual(len(upu.landcover_strata), 3)
        self.assertEqual(sum(s.n_unique_pixels for s in upu.admin_strata), 4217)
        self.assertEqual(sum(s.n_unique_pixels for s in upu.landcover_strata), 4217)

        inside_gba = upu.admin_strata[0]
        outside_gba = upu.admin_strata[1]
        # Empirical verification: outer cropland-dominated metro is warmer in daytime, cooler at night
        self.assertGreater(outside_gba.day_lst_median_c, inside_gba.day_lst_median_c)
        self.assertGreater(inside_gba.night_lst_median_c, outside_gba.night_lst_median_c)
        self.assertGreater(len(upu.classification_limitations), 0)

    def test_robust_relationships_spatial_block_bootstrap_and_fdr(self) -> None:
        rob = get_robust_heat_relationships("gba_wards")
        self.assertEqual(len(rob.relationships), 12)
        for r in rob.relationships:
            self.assertEqual(r.sample_size, 369)
            self.assertGreaterEqual(r.spatial_block_count, 15)
            self.assertIsNotNone(r.bootstrap_ci_low)
            self.assertIsNotNone(r.bootstrap_ci_high)
            self.assertLessEqual(r.bootstrap_ci_low or 0.0, r.bootstrap_ci_high or 0.0)
            self.assertIsNotNone(r.fdr_q_value)

        # Headline nighttime built-up relationship must persist under spatial block bootstrap
        bu_night = next(
            r for r in rob.relationships if r.attribute_key == "built_up_pct" and r.thermal_key == "viirs_night_lst_median_c"
        )
        self.assertTrue(bu_night.persists_under_spatial_bootstrap)
        self.assertEqual(bu_night.effect_size_tier, "strong")
        self.assertGreater(bu_night.bootstrap_ci_low or 0.0, 0.5)

    def test_advisor_spatial_heat_evidence_and_fastapi_routes(self) -> None:
        ev_payload = build_advisor_spatial_heat_evidence(ward_uid="central_033")
        self.assertEqual(ev_payload["evidence_stage"], "stage_16_spatially_robust_urban_heat_analysis")
        self.assertIsNotNone(ev_payload["ward_lisa_context"])
        self.assertIn("do not establish causal", ev_payload["epistemic_guardrail"].lower())

        structured = build_advisor_evidence(
            AdvisorEvidenceRequest(
                ward_uid="central_033",
                requested_aggregation="ward",
                include_live_environment=False,
            )
        )
        self.assertIsNotNone(structured.spatial_heat_analysis)

        r1 = client.get("/api/spatial-heat/autocorrelation", params={"scope": "gba_wards"})
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(len(r1.json()["global_moran"]), 6)

        r2 = client.get("/api/spatial-heat/urban-peri-urban")
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2.json()["total_unique_pixels"], 4217)

        r3 = client.get("/api/spatial-heat/robust-relationships", params={"scope": "gba_wards"})
        self.assertEqual(r3.status_code, 200)
        self.assertEqual(len(r3.json()["relationships"]), 12)


if __name__ == "__main__":
    unittest.main()
