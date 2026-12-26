"""Stage 13 — Historical Day/Night Urban Heat Intelligence (NASA VIIRS VNP21A2.002) Tests.

Covers:
1. Official VNP21A2.002 QC bit-flag filtering (`apply_vnp21a2_qc_filter`): mandatory QA, cloud bits,
   LST accuracy bits, raw fill value 0 -> NaN (never 0.0), physical plausibility guard.
2. Deployment asset integrity & independent data-quality checks (4,752 H3 cells, 369 GBA wards,
   no upsampling, day > night physical consistency, small-ward <0.86 km² warnings, valid fractions).
3. Seasonal & annual temporal filtering via service functions.
4. FastAPI routes `/api/historical-heat/overview`, `/grid-scores`, `/ward-scores`,
   `/ward/{ward_uid}`, `/grid/{h3_index}`, `/compare`, plus 404/422 error handling.
5. Stage 9 Advisor integration (`historical_viirs_heat` populated & deterministic fallback cites
   NASA VIIRS VNP21A2.002 with non-air-temperature guardrails).
"""

from __future__ import annotations

import unittest
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

from app.main import app
from app.services.advisor_engine import AdvisorQueryRequest, answer_advisor_query
from app.services.advisor_evidence import AdvisorEvidenceRequest, build_advisor_evidence
from app.services.historical_heat_intelligence import (
    compare_historical_heat_units,
    get_historical_heat_grid_cell_detail,
    get_historical_heat_grid_scores,
    get_historical_heat_overview,
    get_historical_heat_ward_detail,
    get_historical_heat_ward_scores,
)
from scripts.prepare_viirs_bengaluru_lst import apply_vnp21a2_qc_filter


class Stage13HistoricalHeatTests(unittest.TestCase):
    def test_01_vnp21a2_qc_bit_filtering_and_missing_value_preservation(self) -> None:
        # Raw uint16 Kelvin values (scale 0.02 K): 15200 -> 304.0 K -> 30.85 °C
        raw = np.array([15200, 15200, 15200, 15200, 15200, 0], dtype=np.uint16)
        # QC bit patterns:
        # [0]: mandatory=0 (good) -> ACCEPT
        # [1]: mandatory=1, cloud=0, acc=1 (1-1.5K) -> ACCEPT
        # [2]: mandatory=1, cloud=2 (probably cloudy), acc=0 -> REJECT
        # [3]: mandatory=1, cloud=0, acc=3 (>2K poor) -> REJECT
        # [4]: mandatory=2 (not produced due to cloud) -> REJECT & cloud_masked=True
        # [5]: raw=0 (fill value), mandatory=0 -> REJECT (must remain NaN, NEVER 0.0)
        qc = np.array(
            [
                0b00_00_00_00,
                0b01_00_00_01,
                0b00_10_00_01,
                0b11_00_00_01,
                0b00_00_00_10,
                0b00_00_00_00,
            ],
            dtype=np.uint8,
        )
        lst_c, valid, cloud = apply_vnp21a2_qc_filter(raw, qc)
        self.assertTrue(bool(valid[0]))
        self.assertTrue(bool(valid[1]))
        self.assertFalse(bool(valid[2]))
        self.assertFalse(bool(valid[3]))
        self.assertFalse(bool(valid[4]))
        self.assertTrue(bool(cloud[4]))
        self.assertFalse(bool(valid[5]))
        # Verify exact Celsius conversion and NaN preservation
        self.assertAlmostEqual(float(lst_c[0]), 30.85, places=2)
        self.assertTrue(np.isnan(lst_c[2]))
        self.assertTrue(np.isnan(lst_c[4]))
        self.assertTrue(np.isnan(lst_c[5]))

    def test_02_deployment_assets_integrity_and_independent_quality_checks(self) -> None:
        ov = get_historical_heat_overview()
        self.assertEqual(ov.product["short_name"], "VNP21A2")
        self.assertEqual(ov.product["version"], "002")
        self.assertIn("10.5067/VIIRS/VNP21A2.002", ov.product["doi"])
        self.assertGreaterEqual(ov.temporal_coverage["granules_processed"], 220)
        self.assertEqual(ov.metro_summary["h3_cell_count"], 4752)
        self.assertLess(
            ov.metro_summary["unique_native_viirs_pixels"],
            ov.metro_summary["h3_cell_count"],
        )
        self.assertEqual(ov.gba_ward_summary["ward_count"], 369)
        self.assertGreater(ov.gba_ward_summary["small_wards_sub_viirs_1km_count"], 100)
        # Physical sanity: Bengaluru daytime LST > nighttime LST, positive day-night contrast
        self.assertGreater(
            ov.metro_summary["day_lst_median_c"],
            ov.metro_summary["night_lst_median_c"] + 5.0,
        )
        self.assertEqual(len(ov.seasonal_summary), 4)
        self.assertEqual(len(ov.temporal_capability_table), 4)
        self.assertIn("track_b_delta_lst_c", ov.descriptive_correlations_h3_r8["day_lst_median_c"])
        self.assertIn("cmip6_heat_hazard", ov.descriptive_correlations_h3_r8["day_lst_median_c"])

    def test_03_seasonal_and_annual_grid_and_ward_scores(self) -> None:
        all_grid = get_historical_heat_grid_scores(season="all")
        pre_grid = get_historical_heat_grid_scores(season="pre_monsoon")
        yr_grid = get_historical_heat_grid_scores(year=2024)
        self.assertEqual(all_grid.cell_count, 4752)
        self.assertEqual(pre_grid.cell_count, 4752)
        self.assertEqual(yr_grid.year, 2024)
        # Pre-monsoon (Mar-May) daytime median should exceed winter daytime median
        win_grid = get_historical_heat_grid_scores(season="winter")
        pre_vals = [c.day_lst_c for c in pre_grid.cells if c.day_lst_c is not None]
        win_vals = [c.day_lst_c for c in win_grid.cells if c.day_lst_c is not None]
        self.assertGreater(float(np.median(pre_vals)), float(np.median(win_vals)))

        all_wards = get_historical_heat_ward_scores(season="all")
        central_wards = get_historical_heat_ward_scores(season="all", corporation="Central")
        self.assertEqual(all_wards.ward_count, 369)
        self.assertEqual(central_wards.ward_count, 63)

    def test_04_small_ward_warning_and_unit_comparison(self) -> None:
        # central_051 (Old Guddadahalli, 0.21 km²) is smaller than a single ~0.86 km² VIIRS pixel
        w_small = get_historical_heat_ward_detail("central_051")
        self.assertTrue(w_small.is_small_ward_sub_viirs_1km)
        self.assertIsNotNone(w_small.resolution_warning)
        self.assertEqual(len(w_small.seasonal_profiles), 4)
        self.assertEqual(len(w_small.annual_profiles), 5)
        self.assertIsNotNone(w_small.day_lst_median_c)
        self.assertIsNotNone(w_small.night_lst_median_c)
        self.assertAlmostEqual(
            (w_small.day_lst_median_c or 0.0) - (w_small.night_lst_median_c or 0.0),
            w_small.day_night_diff_c or 0.0,
            places=2,
        )

        cmp_w = compare_historical_heat_units("gba_ward", "central_051", "east_001")
        self.assertIsNotNone(cmp_w.day_lst_diff_a_minus_b_c)
        self.assertIsNotNone(cmp_w.night_lst_diff_a_minus_b_c)

        first_h3 = get_historical_heat_grid_scores(season="all").cells[0].h3_index
        c_det = get_historical_heat_grid_cell_detail(first_h3)
        self.assertIsNotNone(c_det.viirs_pixel_id)
        self.assertEqual(len(c_det.seasonal_profiles), 4)

    def test_05_historical_heat_api_endpoints(self) -> None:
        client = TestClient(app)
        self.assertEqual(client.get("/api/historical-heat/overview").status_code, 200)
        self.assertEqual(client.get("/api/historical-heat/grid-scores?season=pre_monsoon").status_code, 200)
        self.assertEqual(client.get("/api/historical-heat/ward-scores?season=winter").status_code, 200)
        self.assertEqual(client.get("/api/historical-heat/ward/central_051").status_code, 200)
        self.assertEqual(
            client.get("/api/historical-heat/compare?scope=gba_ward&unit_a=central_051&unit_b=central_033").status_code,
            200,
        )
        # Error handling
        self.assertEqual(client.get("/api/historical-heat/ward/nonexistent_ward_999").status_code, 404)
        self.assertEqual(client.get("/api/historical-heat/grid-scores?season=invalid_season").status_code, 422)

    def test_06_advisor_integrates_viirs_day_night_evidence_and_guardrails(self) -> None:
        ev = build_advisor_evidence(
            AdvisorEvidenceRequest(
                ward_uid="central_051",
                comparison_ward_uid="central_033",
                scenario="ssp245",
                year=2050,
                month=4,
                include_live_environment=False,
            )
        )
        self.assertIsNotNone(ev.historical_viirs_heat)
        vh = ev.historical_viirs_heat
        assert vh is not None
        self.assertIsNotNone(vh["day_lst_median_c"])
        self.assertIsNotNone(vh["night_lst_median_c"])
        self.assertIn("comparison", vh)

        with patch.dict("os.environ", {"GEMINI_API_KEY": "", "OPENAI_API_KEY": ""}):
            ans = answer_advisor_query(
                AdvisorQueryRequest(
                    query_text="How does historical nighttime VIIRS heat compare with daytime heat and future CMIP6 projections?",
                    ward_uid="central_051",
                    requested_aggregation="ward",
                    ssp_scenario="ssp245",
                    target_year=2050,
                    month=4,
                    include_live_environment=False,
                )
            )
        assert ans.grounded_analysis is not None
        txt = " ".join([*ans.grounded_analysis.key_findings, *ans.grounded_analysis.limitations_and_gaps])
        self.assertIn("VIIRS VNP21A2.002", txt)
        self.assertIn("NOT 2m air temperature", txt)


if __name__ == "__main__":
    unittest.main()
