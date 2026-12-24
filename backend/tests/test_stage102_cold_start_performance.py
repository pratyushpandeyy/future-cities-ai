"""Stage 10.2 tests — Single-flight coalescing, numerical parity, and latency targets."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import threading
import time
import unittest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.adaptation_prioritisation import (  # noqa: E402
    _PRIORITY_SCENARIO_CACHE,
    get_adaptation_priority_ward_detail,
    get_adaptation_priority_wards,
)
from app.services.intervention_intelligence import (  # noqa: E402
    get_ward_interventions,
)
from app.services.single_flight import SingleFlightCache  # noqa: E402
from app.services.urban_climate import get_urban_climate  # noqa: E402
from app.services.urban_grid import get_urban_grid  # noqa: E402
from app.services.urban_vulnerability import (  # noqa: E402
    _GRID_SCORES_CACHE,
    clear_urban_vulnerability_cache,
    compute_heat_hazard_index,
    get_urban_vulnerability_grid_scores,
)
from app.services.urban_ward_aggregation import (  # noqa: E402
    _SCENARIO_H3_CACHE,
    _WARD_GRID_SCORES_CACHE,
    get_urban_ward_detail,
    get_urban_ward_grid_scores,
    reset_bengaluru_gba_ward_store_cache,
)


class SingleFlightCacheTests(unittest.TestCase):
    def test_concurrent_callers_execute_leader_exactly_once(self) -> None:
        cache: SingleFlightCache[str, int] = SingleFlightCache(maxsize=8)
        calls = 0
        call_lock = threading.Lock()
        barrier = threading.Barrier(6)

        def compute() -> int:
            nonlocal calls
            with call_lock:
                calls += 1
            time.sleep(0.05)
            return 42

        def worker() -> int:
            barrier.wait()
            return cache.get_or_compute("same_key", compute)

        with ThreadPoolExecutor(max_workers=6) as ex:
            results = list(ex.map(lambda _: worker(), range(6)))

        self.assertEqual(results, [42] * 6)
        self.assertEqual(calls, 1)
        info = cache.cache_info()
        self.assertEqual(info["misses"], 1)
        self.assertEqual(info["coalesced"], 5)
        self.assertEqual(info["currsize"], 1)

    def test_exception_propagates_to_followers_and_is_not_cached(self) -> None:
        cache: SingleFlightCache[str, str] = SingleFlightCache(maxsize=4)
        attempts = 0
        barrier = threading.Barrier(4)

        def flaky() -> str:
            nonlocal attempts
            attempts += 1
            time.sleep(0.04)
            raise RuntimeError("transient boom")

        def worker() -> str:
            barrier.wait()
            return cache.get_or_compute("err_key", flaky)

        with ThreadPoolExecutor(max_workers=4) as ex:
            futs = [ex.submit(worker) for _ in range(4)]
            errors = []
            for f in futs:
                try:
                    f.result()
                except RuntimeError as exc:
                    errors.append(str(exc))

        self.assertEqual(len(errors), 4)
        self.assertTrue(all("transient boom" in e for e in errors))
        self.assertEqual(attempts, 1)
        self.assertEqual(cache.cache_info()["currsize"], 0)

        # Retry succeeds after failed flight was evicted
        val = cache.get_or_compute("err_key", lambda: "recovered")
        self.assertEqual(val, "recovered")
        self.assertEqual(cache.cache_info()["currsize"], 1)

    def test_bounded_lru_eviction(self) -> None:
        cache: SingleFlightCache[str, int] = SingleFlightCache(maxsize=2)
        self.assertEqual(cache.get_or_compute("a", lambda: 1), 1)
        self.assertEqual(cache.get_or_compute("b", lambda: 2), 2)
        # Touch 'a' so 'b' becomes LRU
        self.assertEqual(cache.get_or_compute("a", lambda: 999), 1)
        self.assertEqual(cache.get_or_compute("c", lambda: 3), 3)
        self.assertEqual(cache.cache_info()["currsize"], 2)
        # 'b' was evicted -> recomputes
        self.assertEqual(cache.get_or_compute("b", lambda: 20), 20)


class Stage102ParityAndConcurrencyTests(unittest.TestCase):
    def test_heat_hazard_scalar_parity_with_full_urban_climate(self) -> None:
        """Verify fast climate-store path matches get_urban_climate + compute_heat_hazard_index exactly."""
        clear_urban_vulnerability_cache()
        grid = get_urban_grid("bengaluru", resolution=8)
        sample_cells = grid.cells[:100]

        for scen, yr, mo, mod in (
            ("ssp126", 2050, 4, None),
            ("ssp245", 2050, 7, "MIROC6"),
            ("ssp370", 2070, 5, None),
            ("ssp585", 2070, 4, None),
        ):
            clim = get_urban_climate(
                location="bengaluru",
                year=yr,
                scenario=scen,
                model=mod,
                month=mo,
                resolution=8,
                limit=100,
            )
            clim_by_id = {c.h3_cell_id: c for c in clim.cell_features}
            fast = get_urban_vulnerability_grid_scores(
                location="bengaluru",
                year=yr,
                scenario=scen,
                model=mod,
                month=mo,
                resolution=8,
                limit=100,
            )
            fast_by_id = {c.h3_cell_id: c for c in fast.cells}

            max_diff = 0.0
            for cell in sample_cells:
                ref_haz = compute_heat_hazard_index(clim_by_id[cell.h3_cell_id])
                fast_haz = fast_by_id[cell.h3_cell_id].heat_hazard_score
                self.assertEqual(ref_haz.unavailable, fast_haz is None)
                if not ref_haz.unavailable:
                    diff = abs(float(ref_haz.score) - float(fast_haz))  # type: ignore[arg-type]
                    max_diff = max(max_diff, diff)
            self.assertLessEqual(
                max_diff,
                1e-6,
                f"Parity mismatch for {scen}/{yr}/m{mo}/{mod}: max_diff={max_diff}",
            )

    def test_multi_scenario_multi_ward_integrity_and_latency(self) -> None:
        """Verify SSP126/245/370/585, multiple wards, small-ward warnings, and latency targets."""
        for scen, yr, mo in (
            ("ssp126", 2050, 4),
            ("ssp245", 2050, 4),
            ("ssp370", 2070, 5),
            ("ssp585", 2070, 4),
        ):
            t0 = time.perf_counter()
            grid = get_urban_ward_grid_scores(year=yr, scenario=scen, month=mo)
            cold_ms = (time.perf_counter() - t0) * 1000.0
            self.assertEqual(grid.ward_count, 369)
            self.assertEqual(grid.small_ward_count, 124)
            self.assertLess(cold_ms, 3000.0, f"Cold scenario {scen} took {cold_ms:.1f}ms")

            t1 = time.perf_counter()
            grid_warm = get_urban_ward_grid_scores(year=yr, scenario=scen, month=mo)
            warm_ms = (time.perf_counter() - t1) * 1000.0
            self.assertEqual(grid_warm.ward_count, 369)
            self.assertLess(warm_ms, 500.0, f"Warm grid-scores took {warm_ms:.1f}ms")

        for uid in ("central_033", "east_001", "north_001", "south_001", "west_001"):
            t2 = time.perf_counter()
            detail = get_urban_ward_detail(uid, year=2070, scenario="ssp585", month=4)
            detail_ms = (time.perf_counter() - t2) * 1000.0
            self.assertEqual(detail.ward.gba_ward_uid, uid)
            self.assertIsNotNone(detail.metrics.cmip6.tmax_c.value)
            self.assertIsNotNone(detail.metrics.vulnerability.composite_vulnerability.value)
            self.assertLess(detail_ms, 100.0, f"Warm ward detail {uid} took {detail_ms:.1f}ms")

    def test_concurrent_cold_scenario_coalesces_across_stage6_7_8_endpoints(self) -> None:
        """Simulate simultaneous Explore scenario switch across 5 endpoints."""
        clear_urban_vulnerability_cache()
        reset_bengaluru_gba_ward_store_cache()
        _PRIORITY_SCENARIO_CACHE.clear()

        barrier = threading.Barrier(5)

        def call_grid():
            barrier.wait()
            return get_urban_ward_grid_scores(year=2070, scenario="ssp585", month=4)

        def call_detail():
            barrier.wait()
            return get_urban_ward_detail("central_033", year=2070, scenario="ssp585", month=4)

        def call_api_wards():
            barrier.wait()
            return get_adaptation_priority_wards(year=2070, scenario="ssp585", month=4)

        def call_api_detail():
            barrier.wait()
            return get_adaptation_priority_ward_detail(
                "central_033", year=2070, scenario="ssp585", month=4
            )

        def call_interventions():
            barrier.wait()
            return get_ward_interventions("central_033", year=2070, scenario="ssp585", month=4)

        t0 = time.perf_counter()
        with ThreadPoolExecutor(max_workers=5) as ex:
            f_grid = ex.submit(call_grid)
            f_det = ex.submit(call_detail)
            f_api_w = ex.submit(call_api_wards)
            f_api_d = ex.submit(call_api_detail)
            f_int = ex.submit(call_interventions)

            r_grid = f_grid.result()
            r_det = f_det.result()
            r_api_w = f_api_w.result()
            r_api_d = f_api_d.result()
            r_int = f_int.result()
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        self.assertEqual(r_grid.ward_count, 369)
        self.assertEqual(r_det.ward.gba_ward_uid, "central_033")
        self.assertEqual(r_api_w.ward_count, 369)
        self.assertEqual(r_api_d.gba_ward_uid, "central_033")
        self.assertEqual(r_int.gba_ward_uid, "central_033")

        # Single-flight guarantee: underlying scenario computations ran ONCE despite 5 concurrent callers
        self.assertEqual(_SCENARIO_H3_CACHE.cache_info()["misses"], 1)
        self.assertEqual(_GRID_SCORES_CACHE.cache_info()["misses"], 1)
        self.assertEqual(_WARD_GRID_SCORES_CACHE.cache_info()["misses"], 1)
        self.assertEqual(_PRIORITY_SCENARIO_CACHE.cache_info()["misses"], 1)
        self.assertLess(elapsed_ms, 3000.0, f"5-way concurrent cold burst took {elapsed_ms:.1f}ms")


if __name__ == "__main__":
    unittest.main()
