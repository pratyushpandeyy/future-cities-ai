"""Stage 6C automated tests for Bengaluru GBA 369-ward aggregation service & APIs."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.main import app  # noqa: E402
from app.services.urban_grid import get_urban_grid  # noqa: E402
from app.services.urban_ward_aggregation import (  # noqa: E402
    BengaluruGbaWardStore,
    DEFAULT_GBA_WARDS_DIR,
    GbaWardAssetIntegrityError,
    SMALL_WARD_RESOLUTION_WARNING,
    WardNotFoundError,
    aggregate_accessibility_rows,
    aggregate_area_weighted_metric,
    get_bengaluru_gba_ward_store,
    get_urban_ward_detail,
    get_urban_ward_grid_scores,
    get_urban_ward_metrics,
    list_urban_ward_corporations,
    list_urban_wards,
)


class SyntheticAggregationUnitTests(unittest.TestCase):
    def test_hand_calculated_area_weighted_mean_and_missing_coverage(self) -> None:
        rows = [
            {"h3_cell_id": "c1", "overlap_area_km2": 0.25},
            {"h3_cell_id": "c2", "overlap_area_km2": 0.75},
        ]
        # Complete: (2.0 * 0.25 + 6.0 * 0.75) / 1.0 = 5.0
        res_full = aggregate_area_weighted_metric(
            rows, {"c1": 2.0, "c2": 6.0}, unit="degC_delta_lst", digits=3
        )
        self.assertEqual(res_full.value, 5.0)
        self.assertEqual(res_full.valid_area_coverage_fraction, 1.0)
        self.assertEqual(res_full.contributing_cell_count, 2)
        self.assertEqual(res_full.missing_cell_count, 0)
        self.assertEqual(res_full.completeness_status, "complete")

        # Partial (c2 missing): excludes c2 from denominator, coverage=0.25, status=partial
        res_partial = aggregate_area_weighted_metric(
            rows, {"c1": 2.0, "c2": None}, unit="degC_delta_lst", digits=3
        )
        self.assertEqual(res_partial.value, 2.0)
        self.assertEqual(res_partial.valid_area_coverage_fraction, 0.25)
        self.assertEqual(res_partial.contributing_cell_count, 1)
        self.assertEqual(res_partial.missing_cell_count, 1)
        self.assertEqual(res_partial.completeness_status, "partial")

        # Unavailable (all missing): value=None, never 0.0
        res_unavail = aggregate_area_weighted_metric(
            rows, {"c1": None, "c2": float("nan")}, unit="degC_delta_lst", digits=3
        )
        self.assertIsNone(res_unavail.value)
        self.assertEqual(res_unavail.valid_area_coverage_fraction, 0.0)
        self.assertEqual(res_unavail.contributing_cell_count, 0)
        self.assertEqual(res_unavail.missing_cell_count, 2)
        self.assertEqual(res_unavail.completeness_status, "unavailable")

    def test_accessibility_complete_partial_unavailable_never_zero(self) -> None:
        rows = [
            {"h3_cell_id": "c1", "overlap_area_km2": 0.40},
            {"h3_cell_id": "c2", "overlap_area_km2": 0.60},
        ]
        complete_rec = SimpleNamespace(
            status="ok",
            score_completeness="complete",
            network_accessibility_score=80.0,
            network_connectivity_score=70.0,
            park_available=True,
            nearest_park_walk_m=300.0,
            hospital_available=True,
            nearest_hospital_walk_m=600.0,
        )
        partial_rec = SimpleNamespace(
            status="ok",
            score_completeness="partial",
            network_accessibility_score=50.0,
            network_connectivity_score=60.0,
            park_available=False,
            nearest_park_walk_m=None,
            hospital_available=True,
            nearest_hospital_walk_m=900.0,
        )
        unmapped_rec = SimpleNamespace(
            status="unmapped_network",
            score_completeness="unavailable",
            network_accessibility_score=None,
            network_connectivity_score=None,
            park_available=False,
            nearest_park_walk_m=None,
            hospital_available=False,
            nearest_hospital_walk_m=None,
        )

        # Complete + partial => partial ward accessibility
        acc_partial = aggregate_accessibility_rows(
            rows, {"c1": complete_rec, "c2": partial_rec}
        )
        self.assertEqual(acc_partial.accessibility_completeness_status, "partial")
        self.assertEqual(acc_partial.complete_cell_count, 1)
        self.assertEqual(acc_partial.partial_cell_count, 1)
        self.assertEqual(acc_partial.unavailable_cell_count, 0)
        # (80*0.4 + 50*0.6) / 1.0 = 62.0
        self.assertEqual(acc_partial.network_accessibility_score.value, 62.0)
        self.assertEqual(
            acc_partial.network_accessibility_score.completeness_status, "partial"
        )
        # Park only valid on c1 => value=300.0 (not diluted by 0 for c2), coverage=0.4
        self.assertEqual(acc_partial.nearest_park_walk_m.value, 300.0)
        self.assertEqual(acc_partial.nearest_park_walk_m.valid_area_coverage_fraction, 0.4)

        # All unmapped => unavailable, value=None (never 0.0)
        acc_unavail = aggregate_accessibility_rows(
            rows, {"c1": unmapped_rec, "c2": unmapped_rec}
        )
        self.assertEqual(acc_unavail.accessibility_completeness_status, "unavailable")
        self.assertIsNone(acc_unavail.network_accessibility_score.value)
        self.assertEqual(acc_unavail.unavailable_cell_count, 2)

    def test_check_a_direct_corporation_aggregation_vs_ward_average(self) -> None:
        # Synthetic corporation with 2 unequal wards:
        # Ward 1: 1.0 km2 (c1=1.0 km2, value=10.0) -> ward avg = 10.0
        # Ward 2: 9.0 km2 (c2=9.0 km2, value=20.0) -> ward avg = 20.0
        # Unweighted average of ward averages would be (10 + 20) / 2 = 15.0 (WRONG).
        # Direct area-weighted corporation aggregation must be (10*1 + 20*9) / 10 = 19.0.
        corp_rows = [
            {"h3_cell_id": "c1", "overlap_area_km2": 1.0},
            {"h3_cell_id": "c2", "overlap_area_km2": 9.0},
        ]
        direct = aggregate_area_weighted_metric(
            corp_rows,
            {"c1": 10.0, "c2": 20.0},
            unit="0-100_index",
            digits=2,
            total_area_km2=10.0,
        )
        self.assertEqual(direct.value, 19.0)
        self.assertNotEqual(direct.value, 15.0)
        self.assertEqual(direct.valid_area_coverage_fraction, 1.0)
        self.assertEqual(direct.completeness_status, "complete")

    def test_check_b_sixty_percent_valid_ward_area_reports_060_and_partial(self) -> None:
        # Synthetic 10.0 km2 ward where only 6.0 km2 (60%) has valid observations
        rows = [
            {"h3_cell_id": "c1", "overlap_area_km2": 6.0},
            {"h3_cell_id": "c2", "overlap_area_km2": 4.0},
        ]
        res = aggregate_area_weighted_metric(
            rows,
            {"c1": 3.5, "c2": None},
            unit="degC_delta_lst",
            digits=2,
            total_area_km2=10.0,
        )
        self.assertEqual(res.value, 3.5)
        self.assertAlmostEqual(res.valid_area_coverage_fraction, 0.60, places=4)
        self.assertEqual(res.completeness_status, "partial")

        # Even if crosswalk rows omit the missing 4.0 km2 entirely, denominator is full ward_area (10.0 km2)
        res_omitted = aggregate_area_weighted_metric(
            [{"h3_cell_id": "c1", "overlap_area_km2": 6.0}],
            {"c1": 3.5},
            unit="degC_delta_lst",
            digits=2,
            total_area_km2=10.0,
        )
        self.assertAlmostEqual(res_omitted.valid_area_coverage_fraction, 0.60, places=4)
        self.assertEqual(res_omitted.completeness_status, "partial")


class GbaWardStoreAndApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)
        cls.store = get_bengaluru_gba_ward_store()

    def test_01_store_checksum_verification_and_fail_closed(self) -> None:
        self.assertEqual(len(self.store.wards_ordered), 369)
        self.assertEqual(len(self.store.corporations_meta), 5)

        # Tamper a copied crosswalk file and verify fail-closed SHA-256 check
        with tempfile.TemporaryDirectory() as tmpdir:
            copy_dir = Path(tmpdir) / "wards"
            shutil.copytree(DEFAULT_GBA_WARDS_DIR, copy_dir)
            xwalk = copy_dir / "bengaluru_gba_wards_r8_crosswalk_v1.parquet"
            xwalk.write_bytes(xwalk.read_bytes() + b"corrupt")
            with self.assertRaises(GbaWardAssetIntegrityError):
                BengaluruGbaWardStore(deployment_dir=copy_dir)

    def test_02_boundary_cells_and_outside_gba_cells_never_assigned(self) -> None:
        grid = get_urban_grid("bengaluru", 8)
        all_h3_ids = {c.h3_cell_id for c in grid.cells}
        gba_h3_ids = set(self.store.gba_h3_ids)

        self.assertEqual(len(gba_h3_ids), 1043)
        outside = all_h3_ids - gba_h3_ids
        self.assertEqual(len(outside), 3709)

        # Confirm boundary cells legitimately appear in multiple wards
        wards_per_cell = self.store.crosswalk_df.groupby("h3_cell_id")[
            "gba_ward_uid"
        ].nunique()
        self.assertEqual(int((wards_per_cell > 1).sum()), 834)

    def test_03_list_wards_and_filters_via_api(self) -> None:
        resp = self.client.get("/api/urban-wards")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["total_wards"], 369)
        self.assertEqual(body["returned_wards"], 369)
        self.assertEqual(len(body["wards"]), 369)

        resp_west = self.client.get("/api/urban-wards?corporation=West")
        self.assertEqual(resp_west.status_code, 200)
        self.assertEqual(resp_west.json()["returned_wards"], 112)

        resp_search = self.client.get("/api/urban-wards?search=Whitefield")
        self.assertEqual(resp_search.status_code, 200)
        self.assertGreaterEqual(resp_search.json()["returned_wards"], 1)

    def test_04_corporations_endpoint_returns_5_corporations(self) -> None:
        resp = self.client.get(
            "/api/urban-wards/corporations?year=2050&scenario=ssp245&month=4"
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["corporation_count"], 5)
        self.assertEqual(body["total_wards"], 369)
        self.assertEqual(
            sum(c["ward_count"] for c in body["corporations"]), 369
        )

    def test_05_ward_detail_metrics_small_ward_warning_and_invalid_uid_404(self) -> None:
        # Small ward (< 0.737 km2): west_088 (Sangolli Rayanna Ward, 0.197 km2)
        small_resp = self.client.get("/api/urban-wards/west_088")
        self.assertEqual(small_resp.status_code, 200)
        small = small_resp.json()
        self.assertTrue(small["ward"]["is_small_ward_sub_h3_r8"])
        self.assertEqual(
            small["underlying_resolution_warning"], SMALL_WARD_RESOLUTION_WARNING
        )

        # Large ward (> 0.737 km2): west_020 (Kengeri Kote ward, 15.23 km2)
        large_resp = self.client.get("/api/urban-wards/west_020/metrics")
        self.assertEqual(large_resp.status_code, 200)
        large = large_resp.json()
        self.assertFalse(large["is_small_ward_sub_h3_r8"])
        self.assertIsNone(large["underlying_resolution_warning"])

        # Population honesty: never invents ward population total or sums log1p density
        pop = large["metrics"]["population"]
        self.assertIsNone(pop["ward_population_total"])
        self.assertEqual(pop["population_total_status"], "unavailable_not_invented")
        self.assertEqual(
            pop["worldpop_density_per_km2_estimate"]["unit"], "people_per_km2"
        )
        self.assertEqual(
            pop["worldpop_density_per_km2_estimate"]["aggregation_method"],
            "area_weighted_mean",
        )

        # Invalid ward UID -> 404
        bad = self.client.get("/api/urban-wards/nonexistent_999")
        self.assertEqual(bad.status_code, 404)
        with self.assertRaises(WardNotFoundError):
            get_urban_ward_detail("nonexistent_999")

    def test_06_cmip6_scenario_and_single_gcm_handling(self) -> None:
        r_ens = self.client.get(
            "/api/urban-wards/east_001/metrics?year=2090&scenario=ssp585&month=4"
        )
        self.assertEqual(r_ens.status_code, 200)
        c_ens = r_ens.json()["metrics"]["cmip6"]
        self.assertEqual(c_ens["resolved_ssp"], "ssp585")
        self.assertTrue(c_ens["is_ensemble"])
        self.assertIsNotNone(c_ens["tmax_c"]["value"])
        self.assertIsNotNone(c_ens["tmax_c"]["ensemble_min"])
        self.assertIsNotNone(c_ens["tmax_c"]["ensemble_max"])

        r_gcm = self.client.get(
            "/api/urban-wards/east_001/metrics?year=2050&scenario=ssp126&model=MIROC6&month=4"
        )
        self.assertEqual(r_gcm.status_code, 200)
        c_gcm = r_gcm.json()["metrics"]["cmip6"]
        self.assertEqual(c_gcm["resolved_ssp"], "ssp126")
        self.assertEqual(c_gcm["model"], "MIROC6")
        self.assertFalse(c_gcm["is_ensemble"])
        self.assertIsNotNone(c_gcm["tmax_c"]["value"])
        # Single GCM must not fabricate ensemble spread
        self.assertIsNone(c_gcm["tmax_c"]["ensemble_min"])
        self.assertIsNone(c_gcm["tmax_c"]["ensemble_max"])
        # SSP5-8.5 2090 should be warmer than SSP1-2.6 2050
        self.assertGreater(c_ens["tmax_c"]["value"], c_gcm["tmax_c"]["value"])

    def test_07_grid_scores_compact_deterministic_and_fast(self) -> None:
        t0 = time.perf_counter()
        r1 = self.client.get(
            "/api/urban-wards/grid-scores?year=2050&scenario=ssp245&month=4"
        )
        t_first_ms = (time.perf_counter() - t0) * 1000.0
        self.assertEqual(r1.status_code, 200)
        b1 = r1.json()
        self.assertEqual(b1["ward_count"], 369)
        self.assertEqual(b1["small_ward_count"], 124)
        # Ensure compact choropleth omits polygon geometry
        self.assertNotIn("geometry", b1["wards"][0])
        self.assertNotIn("polygon", b1["wards"][0])

        t1 = time.perf_counter()
        r2 = self.client.get(
            "/api/urban-wards/grid-scores?year=2050&scenario=ssp245&month=4"
        )
        t_warm_ms = (time.perf_counter() - t1) * 1000.0
        self.assertEqual(r2.status_code, 200)
        b2 = r2.json()
        self.assertEqual(b1["wards"], b2["wards"])

        payload_kb = len(r1.content) / 1024.0
        print(
            f"\n[PERF] /api/urban-wards/grid-scores (369 wards): "
            f"first={t_first_ms:.1f}ms warm={t_warm_ms:.1f}ms payload={payload_kb:.1f}KB"
        )


if __name__ == "__main__":
    unittest.main()
