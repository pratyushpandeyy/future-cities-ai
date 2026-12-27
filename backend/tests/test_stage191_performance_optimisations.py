"""Stage 19.1 — Numerical Parity, GZip Compression & Compact Mode Verification Tests."""

from __future__ import annotations

import os
import unittest

os.environ["SKIP_STARTUP_WARMUP"] = "1"

from fastapi.testclient import TestClient

from app.main import app
from app.services.urban_climate import get_urban_climate


class TestStage191PerformanceOptimisations(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)
        # Pick a canonical Bengaluru H3 r8 cell from the grid
        grid_resp = cls.client.get("/api/urban-grid?location=bengaluru&resolution=8")
        assert grid_resp.status_code == 200
        cls.sample_h3 = grid_resp.json()["cells"][100]["h3_cell_id"]

    def test_phase_a_single_cell_parity_all_ssps_and_404(self) -> None:
        """Filtered single-cell responses must match full-grid cell values bit-for-bit."""
        for ssp in ("ssp126", "ssp245", "ssp370", "ssp585"):
            full_obj = get_urban_climate(
                location="bengaluru",
                year=2050,
                scenario=ssp,
                month=4,
                resolution=8,
                limit=5000,
            )
            full_cell = next(
                c for c in full_obj.cell_features if c.h3_cell_id == self.sample_h3
            ).model_dump(exclude_none=True)

            single = self.client.get(
                f"/api/urban-climate?location=bengaluru&year=2050&scenario={ssp}&month=4&h3_resolution=8&h3_index={self.sample_h3}"
            )
            self.assertEqual(single.status_code, 200)
            single_body = single.json()
            self.assertEqual(single_body["cell_count"], 1)
            self.assertEqual(len(single_body["cell_features"]), 1)
            self.assertEqual(single_body["cell_features"][0], full_cell)

        # Vulnerability single-cell parity
        v_full = self.client.get(
            "/api/urban-vulnerability/grid-scores?location=bengaluru&year=2050&scenario=ssp245&month=4&h3_resolution=8&limit=5000"
        ).json()
        v_cell = next(c for c in v_full["cells"] if c["h3_cell_id"] == self.sample_h3)
        v_single = self.client.get(
            f"/api/urban-vulnerability/grid-scores?location=bengaluru&year=2050&scenario=ssp245&month=4&h3_resolution=8&h3_index={self.sample_h3}"
        )
        self.assertEqual(v_single.status_code, 200)
        self.assertEqual(v_single.json()["cell_count"], 1)
        self.assertEqual(v_single.json()["cells"][0], v_cell)

        # Accessibility single-cell parity
        a_full = self.client.get(
            "/api/urban-accessibility/grid-scores?location=bengaluru&h3_resolution=8&limit=5000"
        ).json()
        a_cell = next(c for c in a_full["cells"] if c["h3_cell_id"] == self.sample_h3)
        a_single = self.client.get(
            f"/api/urban-accessibility/grid-scores?location=bengaluru&h3_resolution=8&h3_index={self.sample_h3}"
        )
        self.assertEqual(a_single.status_code, 200)
        self.assertEqual(a_single.json()["cell_count"], 1)
        self.assertEqual(a_single.json()["cells"][0], a_cell)

        # Unknown H3 index returns 404 on all three endpoints
        for url in (
            "/api/urban-climate?location=bengaluru&year=2050&scenario=ssp245&month=4&h3_index=invalid_h3_cell",
            "/api/urban-vulnerability/grid-scores?location=bengaluru&year=2050&scenario=ssp245&month=4&h3_index=invalid_h3_cell",
            "/api/urban-accessibility/grid-scores?location=bengaluru&h3_resolution=8&h3_index=invalid_h3_cell",
        ):
            r = self.client.get(url)
            self.assertEqual(r.status_code, 404, f"Expected 404 for {url}")

    def test_phase_b_gzip_compression_and_transparency(self) -> None:
        """GZipMiddleware compresses large JSON responses cleanly without altering payload."""
        endpoints = [
            "/api/urban-grid?location=bengaluru&resolution=8",
            "/api/urban-wards/boundaries",
            "/api/urban-lst/predictions?location=bengaluru&resolution=8&limit=5000",
            "/api/urban-vulnerability/grid-scores?location=bengaluru&year=2050&scenario=ssp245&month=4&h3_resolution=8&limit=5000",
            "/api/urban-accessibility/grid-scores?location=bengaluru&h3_resolution=8&limit=5000",
            "/api/urban-climate?location=bengaluru&year=2050&scenario=ssp245&month=4&h3_resolution=8&limit=5000&compact=true",
        ]
        for url in endpoints:
            r_gz = self.client.get(url, headers={"Accept-Encoding": "gzip"})
            self.assertEqual(r_gz.status_code, 200, url)
            self.assertEqual(r_gz.headers.get("content-encoding"), "gzip", url)
            r_plain = self.client.get(url, headers={"Accept-Encoding": "identity"})
            self.assertEqual(r_plain.status_code, 200, url)
            self.assertIsNone(r_plain.headers.get("content-encoding"), url)
            # Ignore per-request timing/timestamp/cache-hit-counter fields when checking exact equality
            j_gz = r_gz.json()
            j_plain = r_plain.json()
            for k in list(j_gz.keys()):
                if k in {"generation_time_ms", "cache_metadata"} or k.endswith("_utc") or k.endswith("_at"):
                    j_gz.pop(k, None)
                    j_plain.pop(k, None)
            self.assertEqual(j_gz, j_plain, f"Decompressed JSON mismatch on {url}")

    def test_phase_c_compact_climate_numerical_and_provenance_parity(self) -> None:
        """Compact mode preserves all 4,752 cell values, ensemble spreads, and shared provenance."""
        legacy = get_urban_climate(
            location="bengaluru",
            year=2050,
            scenario="ssp245",
            month=4,
            resolution=8,
            limit=5000,
            compact=False,
        )
        compact = self.client.get(
            "/api/urban-climate?location=bengaluru&year=2050&scenario=ssp245&month=4&h3_resolution=8&limit=5000&compact=true"
        ).json()

        self.assertTrue(compact["compact"])
        self.assertEqual(compact["cell_count"], legacy.cell_count)
        self.assertEqual(len(compact["compact_cells"]), len(legacy.cell_features))
        self.assertEqual(compact["cell_features"], [])

        # All 8 metric provenance blocks preserved once at response level
        expected_metrics = (
            "future_tmax_c",
            "future_tmin_c",
            "future_precipitation_mm",
            "daytime_heat_exposure",
            "nighttime_heat_exposure",
            "thermal_range",
            "precipitation_exposure",
            "precipitation_change_pct",
        )
        for m in expected_metrics:
            self.assertIn(m, compact["metric_provenance"])
            self.assertIn("provider", compact["metric_provenance"][m])

        # Every single cell's numerical values & ensemble spread match bit-for-bit
        for leg_c, cmp_c in zip(legacy.cell_features, compact["compact_cells"]):
            self.assertEqual(leg_c.h3_cell_id, cmp_c["h3_cell_id"])
            for m in expected_metrics:
                f = getattr(leg_c, m)
                expected_val = None if (f is None or f.unavailable) else f.value
                self.assertEqual(cmp_c.get(m), expected_val)
            self.assertEqual(cmp_c.get("tmax_ensemble_min"), leg_c.future_tmax_c.ensemble_min)
            self.assertEqual(cmp_c.get("tmax_ensemble_max"), leg_c.future_tmax_c.ensemble_max)
            self.assertEqual(cmp_c.get("tmin_ensemble_min"), leg_c.future_tmin_c.ensemble_min)
            self.assertEqual(cmp_c.get("tmin_ensemble_max"), leg_c.future_tmin_c.ensemble_max)


if __name__ == "__main__":
    unittest.main()
