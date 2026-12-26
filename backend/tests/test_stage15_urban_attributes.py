"""Stage 15 — Tests for Urban Attribute Intelligence, Ward Comparison & Heat-Attribute Analysis."""

from __future__ import annotations

import unittest

from fastapi.testclient import TestClient

from app.main import app
from app.services.urban_attribute_intelligence import (
    _compute_diff,
    compare_gba_wards,
    get_heat_attribute_correlations,
    get_ward_attribute_profile,
)
from app.services.urban_ward_aggregation import WardNotFoundError

client = TestClient(app)


class TestStage15UrbanAttributes(unittest.TestCase):
    def test_ward_attribute_profile_sections_units_and_separation(self) -> None:
        profile = get_ward_attribute_profile("central_033")
        self.assertEqual(profile.ward_uid, "central_033")
        self.assertGreater(profile.ward_area_km2, 0.0)
        self.assertGreater(profile.intersecting_h3_cell_count, 0)

        self.assertEqual(
            [m.key for m in profile.urban_form],
            [
                "building_footprint_coverage_pct",
                "built_up_pct",
                "road_length_density_km_per_km2",
                "intersection_density_per_km2",
            ],
        )
        self.assertEqual(
            [m.key for m in profile.natural_environment],
            ["tree_cover_pct", "water_cover_pct", "bare_land_pct", "cropland_pct"],
        )
        self.assertEqual(
            [m.key for m in profile.terrain_and_population],
            ["elevation_m", "slope_deg", "population_density_per_km2"],
        )
        self.assertEqual(
            [m.key for m in profile.thermal_context],
            [
                "landsat_track_b_delta_lst_c",
                "viirs_day_lst_median_c",
                "viirs_night_lst_median_c",
                "viirs_day_night_diff_c",
            ],
        )

        # Verify distinctness of building footprint coverage vs ESA built-up fraction
        bf = next(m for m in profile.urban_form if m.key == "building_footprint_coverage_pct")
        bu = next(m for m in profile.urban_form if m.key == "built_up_pct")
        self.assertIsNotNone(bf.value)
        self.assertIsNotNone(bu.value)
        self.assertNotEqual(bf.source, bu.source)
        self.assertIn("distinct from", bf.limitation_note.lower())

        # Verify linear WorldPop density (never log1p)
        pop = next(m for m in profile.terrain_and_population if m.key == "population_density_per_km2")
        self.assertEqual(pop.unit, "people/km²")
        self.assertIsNotNone(pop.value)
        self.assertGreater(pop.value or 0.0, 100.0)
        self.assertIn("never summed from log1p", pop.aggregation_method.lower())

        # Unknown ward raises WardNotFoundError
        with self.assertRaises(WardNotFoundError):
            get_ward_attribute_profile("no_such_ward_999")

    def test_missing_value_diff_never_coerced_to_zero(self) -> None:
        self.assertEqual(_compute_diff(None, 10.0), (None, None))
        self.assertEqual(_compute_diff(10.0, None), (None, None))
        self.assertEqual(_compute_diff(float("nan"), 10.0), (None, None))

        # Interval °C disables relative % difference
        ad, rd = _compute_diff(37.5, 36.0, allow_relative=False)
        self.assertEqual(ad, 1.5)
        self.assertIsNone(rd)

        # Ratio-scale positive difference computes both absolute and relative %
        ad2, rd2 = _compute_diff(60.0, 40.0, allow_relative=True)
        self.assertEqual(ad2, 20.0)
        self.assertEqual(rd2, 50.0)

    def test_ward_to_ward_comparison_contract_and_validation(self) -> None:
        comp = compare_gba_wards("central_033", "east_010", year=2050, scenario="ssp245", month=4)
        self.assertEqual(comp.ward_a.ward_uid, "central_033")
        self.assertEqual(comp.ward_b.ward_uid, "east_010")
        self.assertGreaterEqual(len(comp.rows), 20)
        self.assertGreater(len(comp.key_differences), 0)

        # Thermal °C rows must never produce relative_diff_pct
        thermal_rows = [r for r in comp.rows if r.group == "thermal_context"]
        self.assertEqual(len(thermal_rows), 4)
        for r in thermal_rows:
            self.assertIsNone(r.relative_diff_pct)
            if r.comparable and r.ward_a_value is not None and r.ward_b_value is not None:
                self.assertAlmostEqual(r.absolute_diff or 0.0, r.ward_a_value - r.ward_b_value, places=2)

        # Same ward comparison rejected
        with self.assertRaises(ValueError):
            compare_gba_wards("central_033", "central_033")

    def test_heat_attribute_correlations_spatial_support_and_non_causal_framing(self) -> None:
        gba = get_heat_attribute_correlations("gba_wards")
        self.assertEqual(gba.scope, "gba_wards")
        self.assertEqual(len(gba.correlations), 18)  # 6 attributes × 3 thermal targets
        self.assertIn("not causal", gba.observational_disclaimer.lower())
        for c in gba.correlations:
            self.assertEqual(c.spatial_unit, "gba_ward")
            self.assertEqual(c.sample_size, 369)
            self.assertIsNotNone(c.pearson_r)
            self.assertIsNotNone(c.spearman_rho)
            self.assertLessEqual(abs(c.pearson_r or 0.0), 1.0)
            self.assertLessEqual(abs(c.spearman_rho or 0.0), 1.0)

        # Metropolitan scope MUST collapse H3 cells to unique native VIIRS pixels (not 4,752 H3 cells!)
        metro = get_heat_attribute_correlations("metro_unique_viirs_pixels")
        self.assertEqual(metro.scope, "metro_unique_viirs_pixels")
        viirs_items = [c for c in metro.correlations if c.thermal_key.startswith("viirs_")]
        self.assertEqual(len(viirs_items), 12)
        for c in viirs_items:
            self.assertEqual(c.spatial_unit, "unique_viirs_native_pixel")
            self.assertLess(c.sample_size, 4500)  # Strictly collapsed below 4,752 H3 cells (<= 4,217)
            self.assertGreater(c.sample_size, 4000)

        tb_items = [c for c in metro.correlations if c.thermal_key == "landsat_track_b_delta_lst_c"]
        self.assertEqual(len(tb_items), 6)
        for c in tb_items:
            self.assertEqual(c.spatial_unit, "h3_r8_eligible_cell")
            self.assertGreaterEqual(c.sample_size, 4700)

    def test_fastapi_urban_attributes_endpoints(self) -> None:
        r_prof = client.get("/api/urban-attributes/wards/central_033")
        self.assertEqual(r_prof.status_code, 200)
        self.assertEqual(r_prof.json()["ward_uid"], "central_033")

        r_404 = client.get("/api/urban-attributes/wards/nonexistent_ward")
        self.assertEqual(r_404.status_code, 404)

        r_comp = client.get(
            "/api/urban-attributes/compare",
            params={"ward_a": "central_033", "ward_b": "east_010", "year": 2050, "scenario": "ssp245", "month": 4},
        )
        self.assertEqual(r_comp.status_code, 200)
        self.assertEqual(r_comp.json()["ward_a"]["ward_uid"], "central_033")

        r_same = client.get(
            "/api/urban-attributes/compare",
            params={"ward_a": "central_033", "ward_b": "central_033"},
        )
        self.assertEqual(r_same.status_code, 422)

        r_corr = client.get("/api/urban-attributes/heat-correlations", params={"scope": "gba_wards"})
        self.assertEqual(r_corr.status_code, 200)
        self.assertEqual(len(r_corr.json()["correlations"]), 18)


if __name__ == "__main__":
    unittest.main()
