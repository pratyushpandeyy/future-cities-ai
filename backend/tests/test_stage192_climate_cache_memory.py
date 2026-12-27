"""Stage 19.2 — Climate Cache Memory Optimisation Verification Tests.

Verifies:
1. Bit-for-bit 4-SSP (+ single-GCM MIROC6) compact vs. legacy numerical & provenance parity across all 4,752 cells.
2. Direct single-cell h3_index sampling parity with zero full-grid cache population.
3. Canonical cache key deduplication (limit, period-equivalent year, explicit-month season) and strict separation of distinct SSPs/periods/months/models.
4. Legacy full-grid responses are built on demand without retaining 129 MB graphs in LRU cache.
5. Frozen UrbanClimateCompactCell and mutation isolation across returned responses.
"""

from __future__ import annotations

import os
import unittest

os.environ["SKIP_STARTUP_WARMUP"] = "1"

from pydantic import ValidationError

from app.services.urban_climate import (
    _COMPACT_METRIC_KEYS,
    UnknownH3CellError,
    _cached_compact_urban_climate,
    cached_urban_climate,
    get_urban_climate,
)
from app.services.urban_grid import get_urban_grid


class TestStage192ClimateCacheMemory(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        grid = get_urban_grid("bengaluru", resolution=8)
        assert grid.supported and len(grid.cells) == 4752
        cls.sample_h3 = grid.cells[100].h3_cell_id

    def setUp(self) -> None:
        _cached_compact_urban_climate.cache_clear()
        cached_urban_climate.cache_clear()

    def test_01_four_ssp_and_single_gcm_compact_vs_legacy_full_4752_parity(self) -> None:
        """All 4 SSPs (+ MIROC6) must match legacy full-grid across all 4,752 cells & all 8 metrics."""
        cases = [
            ("ssp126", None),
            ("ssp245", None),
            ("ssp370", None),
            ("ssp585", None),
            ("ssp245", "MIROC6"),
        ]
        for ssp, model in cases:
            legacy = get_urban_climate(
                location="bengaluru",
                year=2050,
                scenario=ssp,
                model=model,
                month=4,
                resolution=8,
                limit=5000,
                compact=False,
            )
            # Legacy full-grid must NOT be retained in small legacy LRU cache
            self.assertEqual(cached_urban_climate.cache_info().currsize, 0)

            compact = get_urban_climate(
                location="bengaluru",
                year=2050,
                scenario=ssp,
                model=model,
                month=4,
                resolution=8,
                limit=5000,
                compact=True,
            )

            self.assertTrue(compact.compact)
            self.assertEqual(compact.cell_count, 4752)
            self.assertEqual(legacy.cell_count, 4752)
            self.assertEqual(len(compact.compact_cells or []), 4752)
            self.assertEqual(compact.cell_features, [])
            self.assertEqual(compact.resolved_ssp, legacy.resolved_ssp)
            self.assertEqual(compact.model, legacy.model)
            self.assertEqual(compact.resolved_climate_period, legacy.resolved_climate_period)
            self.assertEqual(compact.climate_source_summary, legacy.climate_source_summary)

            # All 8 provenance blocks preserved
            prov = compact.metric_provenance or {}
            for key in _COMPACT_METRIC_KEYS:
                self.assertIn(key, prov, f"Missing provenance for {key} ({ssp}, {model})")
                self.assertEqual(prov[key].get("requested_year"), 2050)

            # Bit-for-bit numerical & ensemble spread parity across all 4,752 cells
            for leg_c, cmp_c in zip(legacy.cell_features, compact.compact_cells or []):
                self.assertEqual(leg_c.h3_cell_id, cmp_c.h3_cell_id)
                for key in _COMPACT_METRIC_KEYS:
                    feat = getattr(leg_c, key)
                    expected = None if (feat is None or feat.unavailable) else feat.value
                    self.assertEqual(getattr(cmp_c, key), expected)
                self.assertEqual(cmp_c.tmax_ensemble_min, leg_c.future_tmax_c.ensemble_min)
                self.assertEqual(cmp_c.tmax_ensemble_max, leg_c.future_tmax_c.ensemble_max)
                self.assertEqual(cmp_c.tmin_ensemble_min, leg_c.future_tmin_c.ensemble_min)
                self.assertEqual(cmp_c.tmin_ensemble_max, leg_c.future_tmin_c.ensemble_max)
                self.assertEqual(cmp_c.prec_ensemble_min, leg_c.future_precipitation_mm.ensemble_min)
                self.assertEqual(cmp_c.prec_ensemble_max, leg_c.future_precipitation_mm.ensemble_max)

    def test_02_direct_single_cell_parity_and_zero_full_grid_cache_growth(self) -> None:
        """Single-cell h3_index sampling must match full-grid cell and add 0 full-grid cache entries."""
        for ssp in ("ssp126", "ssp245", "ssp370", "ssp585"):
            single = get_urban_climate(
                location="bengaluru",
                year=2050,
                scenario=ssp,
                month=4,
                resolution=8,
                h3_index=self.sample_h3,
            )
            self.assertEqual(single.cell_count, 1)
            self.assertEqual(len(single.cell_features), 1)
            self.assertEqual(_cached_compact_urban_climate.cache_info().currsize, 0)
            self.assertEqual(cached_urban_climate.cache_info().currsize, 0)

            full_leg = get_urban_climate(
                location="bengaluru",
                year=2050,
                scenario=ssp,
                month=4,
                resolution=8,
                limit=5000,
                compact=False,
            )
            expected_cell = next(c for c in full_leg.cell_features if c.h3_cell_id == self.sample_h3)
            self.assertEqual(single.cell_features[0], expected_cell)

        with self.assertRaises(UnknownH3CellError):
            get_urban_climate(
                location="bengaluru",
                year=2050,
                scenario="ssp245",
                month=4,
                resolution=8,
                h3_index="invalid_h3_cell_id",
            )

    def test_03_canonical_cache_key_deduplication_and_scientific_separation(self) -> None:
        """Equivalent limit/season/period-year requests share 1 entry; distinct scenarios stay separate."""
        self.assertEqual(_cached_compact_urban_climate.cache_info().maxsize, 16)

        r_5000 = get_urban_climate(
            location="bengaluru", year=2050, scenario="ssp245", month=4, season="summer", resolution=8, limit=5000, compact=True
        )
        r_5 = get_urban_climate(
            location="bengaluru", year=2050, scenario="ssp245", month=4, season="summer", resolution=8, limit=5, compact=True
        )
        r_1 = get_urban_climate(
            location="bengaluru", year=2050, scenario="ssp245", month=4, season="spring", resolution=8, limit=1, compact=True
        )
        r_2055 = get_urban_climate(
            location="bengaluru", year=2055, scenario="ssp245", month=4, season="summer", resolution=8, limit=5, compact=True
        )

        ci = _cached_compact_urban_climate.cache_info()
        self.assertEqual(ci.currsize, 1)
        self.assertEqual(ci.misses, 1)
        self.assertEqual(ci.hits, 3)

        # Slicing & requested_year metadata preserved accurately
        self.assertEqual(r_5000.cell_count, 4752)
        self.assertEqual(r_5.cell_count, 5)
        self.assertEqual(r_1.cell_count, 1)
        self.assertEqual(r_2055.year, 2055)
        self.assertEqual((r_2055.metric_provenance or {})["future_tmax_c"]["requested_year"], 2055)
        self.assertEqual((r_5.metric_provenance or {})["future_tmax_c"]["requested_year"], 2050)

        # Distinct SSP, period, month, and model MUST remain separate cache keys
        get_urban_climate(location="bengaluru", year=2050, scenario="ssp585", month=4, resolution=8, limit=5, compact=True)
        get_urban_climate(location="bengaluru", year=2090, scenario="ssp245", month=4, resolution=8, limit=5, compact=True)
        get_urban_climate(location="bengaluru", year=2050, scenario="ssp245", month=7, resolution=8, limit=5, compact=True)
        get_urban_climate(location="bengaluru", year=2050, scenario="ssp245", model="MIROC6", month=4, resolution=8, limit=5, compact=True)

        ci2 = _cached_compact_urban_climate.cache_info()
        self.assertEqual(ci2.currsize, 5)
        self.assertEqual(ci2.misses, 5)

    def test_04_frozen_compact_cell_and_mutation_isolation(self) -> None:
        """Mutating returned lists/dicts must not corrupt cached entries; compact cells are frozen."""
        r1 = get_urban_climate(
            location="bengaluru", year=2050, scenario="ssp245", month=4, resolution=8, limit=5, compact=True
        )
        orig_warnings_len = len(r1.warnings)
        orig_provider = (r1.metric_provenance or {})["future_tmax_c"]["provider"]

        # Frozen compact cell rejects mutation
        with self.assertRaises(ValidationError):
            r1.compact_cells[0].future_tmax_c = 999.0  # type: ignore[misc]

        # Mutate returned containers
        r1.warnings.append("MUTATED")
        r1.compact_cells.clear()
        (r1.metric_provenance or {})["future_tmax_c"]["provider"] = "TAMPERED"

        # Next call must be completely unaffected
        r2 = get_urban_climate(
            location="bengaluru", year=2050, scenario="ssp245", month=4, resolution=8, limit=5, compact=True
        )
        self.assertEqual(len(r2.warnings), orig_warnings_len)
        self.assertNotIn("MUTATED", r2.warnings)
        self.assertEqual(len(r2.compact_cells or []), 5)
        self.assertEqual((r2.metric_provenance or {})["future_tmax_c"]["provider"], orig_provider)

        # Small legacy cache (limit=1) is also mutation-isolated via deep copy
        leg1 = get_urban_climate(
            location="bengaluru", year=2090, scenario="ssp126", month=4, resolution=8, limit=1, compact=False
        )
        leg1.warnings.append("LEGACY_MUTATED")
        leg1.cell_features[0].future_tmax_c.value = -999.0
        leg2 = get_urban_climate(
            location="bengaluru", year=2090, scenario="ssp126", month=4, resolution=8, limit=1, compact=False
        )
        self.assertNotIn("LEGACY_MUTATED", leg2.warnings)
        self.assertNotEqual(leg2.cell_features[0].future_tmax_c.value, -999.0)


if __name__ == "__main__":
    unittest.main()
