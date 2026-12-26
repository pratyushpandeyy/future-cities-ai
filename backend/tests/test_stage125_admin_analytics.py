"""Stage 12.5 — Focused offline tests for Metropolitan Administrative Climate Intelligence."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.models.schemas import AdvisorQueryRequest
from app.services.admin_analytics_aggregation import (
    get_admin_analytics_levels,
    get_admin_level_scores,
    get_admin_unit_profile,
    get_metro_admin_analytics_store,
)
from app.services.advisor_engine import answer_advisor_query
from app.services.advisor_evidence import (
    AdvisorEvidenceRequest,
    build_advisor_evidence,
)


class TestStage125AdminAnalytics(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)
        self.store = get_metro_admin_analytics_store()

    def test_01_levels_catalog_and_air_quality_assessment(self) -> None:
        resp = self.client.get("/api/admin-analytics/levels")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["h3_resolution"], 8)
        self.assertEqual(data["projection_crs_for_areas"], "EPSG:32643")
        self.assertEqual(
            data["air_quality_assessment"]["aggregation_status"],
            "not_aggregated_live_gridded_model",
        )
        levels = {item["level"]: item for item in data["levels"]}
        self.assertEqual(
            set(levels.keys()),
            {"gba_ward", "municipality", "gram_panchayat", "village", "taluk"},
        )
        self.assertEqual(levels["gba_ward"]["analytical_engine"], "dedicated_gba_ward_pipeline")
        self.assertEqual(levels["taluk"]["total_units"], 12)
        self.assertEqual(levels["municipality"]["total_units"], 13)
        self.assertEqual(levels["gram_panchayat"]["total_units"], 191)
        self.assertEqual(levels["village"]["total_units"], 1600)

    def test_02_municipality_profile_metrics_provenance_and_scenario_response(self) -> None:
        # Pick a non-GBA municipality (e.g., Hosakote or Devanahalli)
        muni_ids = sorted(self.store.units_by_level["municipality"].keys())
        self.assertGreater(len(muni_ids), 0)
        uid = muni_ids[0]

        p_245 = get_admin_unit_profile("municipality", uid, year=2050, scenario="ssp245", month=4)
        p_585 = get_admin_unit_profile("municipality", uid, year=2090, scenario="ssp585", month=4)

        self.assertEqual(p_245.unit.admin_id, uid)
        self.assertGreater(p_245.unit.intersecting_h3_cell_count, 0)
        self.assertEqual(p_245.adaptation_priority_status, "not_available_gba_wards_only")
        self.assertIsNone(p_245.metrics.population.ward_population_total)
        self.assertEqual(
            p_245.metrics.population.population_total_status,
            "unavailable_not_invented",
        )
        # Track B ΔLST is static and MUST NOT change across SSP scenarios
        self.assertEqual(
            p_245.metrics.track_b_lst.predicted_delta_lst_c.value,
            p_585.metrics.track_b_lst.predicted_delta_lst_c.value,
        )
        # CMIP6 Tmax must increase under late-century SSP5-8.5 vs mid-century SSP2-4.5
        self.assertIsNotNone(p_245.metrics.cmip6.tmax_c.value)
        self.assertIsNotNone(p_585.metrics.cmip6.tmax_c.value)
        self.assertGreater(
            float(p_585.metrics.cmip6.tmax_c.value or 0.0),
            float(p_245.metrics.cmip6.tmax_c.value or 0.0),
        )

    def test_03_small_village_warning_and_partial_taluk_coverage(self) -> None:
        # Find a sub-H3-r8 village (<0.74 km²) and verify resolution disclosure
        sub_villages = [
            u for u in self.store.units_by_level["village"].values()
            if u.is_sub_h3_r8_unit and u.intersecting_h3_cell_count > 0
        ]
        self.assertGreater(len(sub_villages), 0)
        v_prof = get_admin_unit_profile("village", sub_villages[0].admin_id)
        self.assertTrue(v_prof.unit.is_sub_h3_r8_unit)
        self.assertIsNotNone(v_prof.underlying_resolution_warning)
        self.assertIn("Small administrative unit", v_prof.underlying_resolution_warning or "")

        # Find a partially covered outer Taluk (<95% H3 grid coverage)
        partial_taluks = [
            u for u in self.store.units_by_level["taluk"].values()
            if u.h3_coverage_fraction < 0.95
        ]
        self.assertGreater(len(partial_taluks), 0)
        t_prof = get_admin_unit_profile("taluk", partial_taluks[0].admin_id)
        self.assertEqual(t_prof.overall_completeness, "partial")
        self.assertLess(t_prof.metrics.cmip6.tmax_c.valid_area_coverage_fraction, 0.95)
        self.assertIn("Partial analytical grid coverage", t_prof.underlying_resolution_warning or "")

    def test_04_level_scores_endpoint_caching_and_gba_ward_isolation(self) -> None:
        r1 = self.client.get("/api/admin-analytics/taluk/scores?year=2050&scenario=ssp245&month=4")
        self.assertEqual(r1.status_code, 200)
        b1 = r1.json()
        self.assertEqual(b1["total_units"], 12)
        self.assertEqual(len(b1["units"]), 12)

        # Second cached call returns identical results
        r2 = self.client.get("/api/admin-analytics/taluk/scores?year=2050&scenario=ssp245&month=4&metric=heat_hazard")
        self.assertEqual(r2.status_code, 200)
        b2 = r2.json()
        self.assertEqual(b2["requested_metric"], "heat_hazard")
        self.assertEqual(b2["units"], b1["units"])

        # GBA wards must remain on /api/urban-wards (422 on metro-only endpoint)
        r_gba = self.client.get("/api/admin-analytics/gba_ward/scores")
        self.assertEqual(r_gba.status_code, 422)

        # Unknown unit returns 404
        r_404 = self.client.get("/api/admin-analytics/taluk/taluk:kgis:999999")
        self.assertEqual(r_404.status_code, 404)

    def test_05_advisor_evidence_and_grounded_query_for_gram_panchayat(self) -> None:
        gp_ids = sorted(self.store.units_by_level["gram_panchayat"].keys())
        self.assertGreaterEqual(len(gp_ids), 2)
        gp1, gp2 = gp_ids[0], gp_ids[1]

        ev = build_advisor_evidence(
            AdvisorEvidenceRequest(
                admin_level="gram_panchayat",
                admin_unit_id=gp1,
                comparison_admin_unit_id=gp2,
                requested_aggregation="admin_unit",
                scenario="ssp245",
                comparison_scenario="ssp585",
                year=2050,
                comparison_year=2090,
                month=4,
                include_live_environment=False,
            )
        )
        self.assertEqual(ev.spatial_scope.input_mode, "metro_admin_unit")
        self.assertEqual(ev.spatial_scope.spatial_aggregation_status, "supported_metro_admin_unit")
        self.assertIsNotNone(ev.metro_admin_evidence)
        assert ev.metro_admin_evidence is not None
        self.assertEqual(ev.metro_admin_evidence["unit"]["admin_id"], gp1)
        self.assertEqual(ev.metro_admin_evidence["comparison_unit"]["admin_id"], gp2)
        self.assertIsNotNone(ev.climate_projection.scenario_delta)

        # Exercise /api/advisor/query end-to-end with deterministic fallback (no external LLM call)
        with patch.dict("os.environ", {"GEMINI_API_KEY": "", "OPENAI_API_KEY": ""}):
            ans = answer_advisor_query(
                AdvisorQueryRequest(
                    query_text="What are the major heat-risk drivers in this Gram Panchayat under SSP245 vs SSP585?",
                    admin_level="gram_panchayat",
                    admin_unit_id=gp1,
                    comparison_admin_unit_id=gp2,
                    requested_aggregation="admin_unit",
                    ssp_scenario="ssp245",
                    comparison_scenario="ssp585",
                    target_year=2050,
                    comparison_year=2090,
                    month=4,
                    include_live_environment=False,
                )
            )
        self.assertIsNotNone(ans.grounded_analysis)
        self.assertIsNotNone(ans.structured_evidence)
        assert ans.grounded_analysis is not None
        self.assertIn("Metropolitan administrative profile", ans.grounded_analysis.direct_answer)
        self.assertTrue(
            any("Adaptation Priority Index" in m for m in ans.grounded_analysis.missing_information)
        )


if __name__ == "__main__":
    unittest.main()
