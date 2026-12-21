"""Phase 2 offline unit tests for structured AI Advisor evidence aggregation."""

from __future__ import annotations

import unittest
from unittest.mock import patch

import h3

from app.services.advisor_evidence import (
    AdvisorEvidenceRequest,
    build_advisor_evidence,
)
from app.services.live_environment import (
    CurrentAirQualityData,
    CurrentWeatherData,
    DataFreshnessInfo,
    LiveEnvironmentCurrentResponse,
    SpatialResolutionInfo,
)
from app.services.urban_lst_inference import ModelArtifactIntegrityError
from app.services.urban_lst_serving import get_urban_lst_service


def _mock_live_env_response(h3_index: str | None = None) -> LiveEnvironmentCurrentResponse:
    return LiveEnvironmentCurrentResponse(
        spatial=SpatialResolutionInfo(
            input_mode="h3_cell" if h3_index else "coordinates",
            latitude=12.9698,
            longitude=77.7499,
            h3_index=h3_index,
            h3_resolution=8 if h3_index else None,
        ),
        weather=CurrentWeatherData(
            status="available",
            observation_time_utc="2026-12-21T10:15:00Z",
            temperature_2m_c=27.4,
            apparent_temperature_c=28.9,
            relative_humidity_pct=54.0,
            wind_speed_10m_kmh=9.6,
            precipitation_mm=0.0,
        ),
        air_quality=CurrentAirQualityData(
            status="available",
            observation_time_utc="2026-12-21T10:00:00Z",
            us_aqi=112.0,
            european_aqi=55.0,
            pm2_5_ug_m3=39.8,
            pm10_ug_m3=62.1,
        ),
        freshness=DataFreshnessInfo(
            retrieved_at_utc="2026-12-21T10:20:00Z",
            cache_hit=False,
            cache_age_seconds=0.0,
            cache_ttl_seconds=600.0,
            overall_status="available",
        ),
    )


class AdvisorEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.lst_service = get_urban_lst_service()
        # Pick one verified eligible terrestrial cell and one water-heavy cell
        cls.valid_h3 = next(
            cid
            for cid, rec in cls.lst_service._track_b_pred_cache.items()
            if rec["status"] == "ok" and rec["predicted_delta_lst_c"] is not None
        )
        cls.water_heavy_h3 = next(
            cid
            for cid, rec in cls.lst_service._track_b_pred_cache.items()
            if rec["status"] == "unavailable_water_heavy"
        )

    def test_valid_bengaluru_h3_cell_aggregates_all_four_evidence_types(self) -> None:
        with patch(
            "app.services.advisor_evidence._run_live_env_sync",
            return_value=_mock_live_env_response(self.valid_h3),
        ):
            ev = build_advisor_evidence(
                AdvisorEvidenceRequest(
                    h3_cell_id=self.valid_h3,
                    scenario="ssp370",
                    year=2050,
                    month=4,
                )
            )

        self.assertEqual(ev.spatial_scope.resolved_h3_cell_id, self.valid_h3)
        self.assertEqual(ev.spatial_scope.resolved_h3_resolution, 8)
        self.assertEqual(ev.spatial_scope.spatial_aggregation_status, "supported_single_cell")

        # 1. Modelled Track B surface heat + explicit scene-relative reference definition
        self.assertEqual(ev.surface_heat_model.evidence_type, "modelled")
        self.assertEqual(ev.surface_heat_model.availability, "available")
        self.assertIsNotNone(ev.surface_heat_model.predicted_delta_lst_c)
        self.assertEqual(ev.surface_heat_model.model_version, "track_b_static_v1")
        self.assertIsNotNone(ev.surface_heat_model.model_sha256)
        self.assertIn("scene-relative", ev.surface_heat_model.reference_definition.lower())
        self.assertIn("not an absolute surface temperature", ev.surface_heat_model.reference_definition.lower())

        # 2. Gridded live atmospheric estimate (NOT direct ground observation)
        self.assertEqual(ev.live_atmospheric.evidence_type, "gridded_live_estimate")
        self.assertFalse(ev.live_atmospheric.is_direct_observation)
        self.assertEqual(ev.live_atmospheric.availability, "available")
        self.assertEqual(ev.live_atmospheric.temperature_2m_c, 27.4)
        self.assertEqual(ev.live_atmospheric.us_aqi, 112.0)
        self.assertEqual(ev.live_atmospheric.weather_observation_time_utc, "2026-12-21T10:15:00Z")
        self.assertIn("NWP", ev.live_atmospheric.product_provenance["weather"])
        self.assertIn("CAMS", ev.live_atmospheric.product_provenance["air_quality"])

        # 3. Projected CMIP6 climate (3-GCM ensemble)
        self.assertEqual(ev.climate_projection.evidence_type, "projected")
        self.assertEqual(ev.climate_projection.availability, "available")
        self.assertEqual(ev.climate_projection.primary.resolved_ssp, "ssp370")
        self.assertEqual(ev.climate_projection.primary.resolved_period, "2041-2060")
        self.assertEqual(ev.climate_projection.primary.month, 4)
        self.assertTrue(ev.climate_projection.primary.is_ensemble)
        self.assertEqual(ev.climate_projection.primary.gcm_count, 3)
        self.assertIsNotNone(ev.climate_projection.primary.tmax_c)
        self.assertIn("2.5 arc-minutes", ev.climate_projection.primary.native_spatial_resolution)
        self.assertIn("Distinct from local Landsat surface temperature", ev.climate_projection.primary.variable_semantics)

        # 4. Urban context + per-source provenance & reference years
        self.assertEqual(ev.urban_context.evidence_type, "urban_context")
        self.assertIn("tree_cover_fraction", ev.urban_context.land_cover_fractions)
        self.assertIn("built_up_fraction", ev.urban_context.land_cover_fractions)
        self.assertIn("elevation_median_m", ev.urban_context.terrain)
        self.assertEqual(ev.urban_context.source_provenance["land_cover"]["reference_year"], "2021")
        self.assertEqual(ev.urban_context.source_provenance["population"]["reference_year"], "2020")
        self.assertEqual(ev.urban_context.source_provenance["descriptive_morphology"]["reference_year"], "2026")
        # Cross-check all used_in_track_b_ml flags directly against frozen track_b_static_v1 schema
        frozen_features = set(self.lst_service.track_b.model_features)
        self.assertTrue("tree_cover_fraction" in frozen_features)
        self.assertTrue("log1p_population_density_per_km2" in frozen_features)
        self.assertTrue("elevation_median_m" in frozen_features)
        self.assertFalse("building_footprint_coverage_fraction" in frozen_features)
        self.assertTrue(ev.urban_context.source_provenance["land_cover"]["used_in_track_b_ml"])
        self.assertTrue(ev.urban_context.source_provenance["population"]["used_in_track_b_ml"])
        self.assertTrue(ev.urban_context.source_provenance["terrain"]["used_in_track_b_ml"])
        self.assertFalse(ev.urban_context.source_provenance["descriptive_morphology"]["used_in_track_b_ml"])
        self.assertEqual(ev.unavailable_sections, [])

    def test_water_heavy_cell_marks_track_b_unavailable_without_zero_fill(self) -> None:
        ev = build_advisor_evidence(
            AdvisorEvidenceRequest(
                h3_cell_id=self.water_heavy_h3,
                include_live_environment=False,
            )
        )
        self.assertEqual(ev.surface_heat_model.availability, "unavailable")
        self.assertEqual(ev.surface_heat_model.status, "unavailable_water_heavy")
        self.assertIsNone(ev.surface_heat_model.predicted_delta_lst_c)
        self.assertIn("surface_heat_model", ev.unavailable_sections)
        self.assertIn("live_atmospheric", ev.unavailable_sections)

    def test_missing_model_output_degrades_gracefully(self) -> None:
        with patch(
            "app.services.advisor_evidence.get_urban_lst_service",
            side_effect=ModelArtifactIntegrityError("corrupt model binary"),
        ):
            ev = build_advisor_evidence(
                AdvisorEvidenceRequest(
                    h3_cell_id=self.valid_h3,
                    include_live_environment=False,
                )
            )
        self.assertEqual(ev.surface_heat_model.availability, "unavailable")
        self.assertEqual(ev.surface_heat_model.status, "model_service_unavailable")
        self.assertIsNone(ev.surface_heat_model.predicted_delta_lst_c)
        self.assertIn("corrupt model binary", ev.surface_heat_model.unavailable_reason or "")
        # Climate projection still succeeds independently
        self.assertEqual(ev.climate_projection.availability, "available")

    def test_unsupported_spatial_aggregation_and_non_r8_cell_refuse_fabrication(self) -> None:
        # 1. Requesting neighbourhood-wide aggregation must flag spatial_aggregation unavailable
        ev_agg = build_advisor_evidence(
            AdvisorEvidenceRequest(
                neighbourhood="Whitefield",
                requested_aggregation="neighbourhood",
                include_live_environment=False,
            )
        )
        self.assertEqual(ev_agg.spatial_scope.input_mode, "neighbourhood_centroid")
        self.assertEqual(ev_agg.spatial_scope.spatial_aggregation_status, "unavailable")
        self.assertIn("spatial_aggregation", ev_agg.unavailable_sections)
        self.assertIn("not an aggregated neighbourhood average", ev_agg.spatial_scope.spatial_aggregation_note)

        # 2. Providing an H3 r6 cell must NOT silently convert into r8 Track B evidence
        r6_cell = str(h3.cell_to_parent(self.valid_h3, 6))
        ev_r6 = build_advisor_evidence(
            AdvisorEvidenceRequest(
                h3_cell_id=r6_cell,
                include_live_environment=False,
            )
        )
        self.assertEqual(ev_r6.spatial_scope.resolved_h3_resolution, 6)
        self.assertEqual(ev_r6.spatial_scope.spatial_aggregation_status, "unavailable")
        self.assertEqual(ev_r6.surface_heat_model.availability, "unavailable")
        self.assertIsNone(ev_r6.surface_heat_model.predicted_delta_lst_c)
        self.assertIn("not silently converted", ev_r6.spatial_scope.spatial_aggregation_note)

    def test_cmip6_scenario_model_period_selection_and_comparison_delta(self) -> None:
        ev = build_advisor_evidence(
            AdvisorEvidenceRequest(
                h3_cell_id=self.valid_h3,
                scenario="ssp126",
                climate_model="CNRM-CM6-1",
                year=2090,
                month=4,
                comparison_scenario="ssp585",
                comparison_year=2090,
                comparison_month=4,
                include_live_environment=False,
            )
        )
        self.assertEqual(ev.climate_projection.primary.resolved_ssp, "ssp126")
        self.assertEqual(ev.climate_projection.primary.model, "CNRM-CM6-1")
        self.assertFalse(ev.climate_projection.primary.is_ensemble)
        self.assertEqual(ev.climate_projection.primary.resolved_period, "2081-2100")

        self.assertIsNotNone(ev.climate_projection.comparison)
        self.assertEqual(ev.climate_projection.comparison.resolved_ssp, "ssp585")
        self.assertIsNotNone(ev.climate_projection.scenario_delta)
        self.assertGreater(ev.climate_projection.scenario_delta["delta_tmax_c"], 0.0)

        # Ensemble primary + comparison both preserve 3-GCM spread and native 2.5 arc-min resolution
        ev_ens = build_advisor_evidence(
            AdvisorEvidenceRequest(
                h3_cell_id=self.valid_h3,
                scenario="ssp126",
                year=2090,
                month=4,
                comparison_scenario="ssp585",
                comparison_year=2090,
                comparison_month=4,
                include_live_environment=False,
            )
        )
        for item in (ev_ens.climate_projection.primary, ev_ens.climate_projection.comparison):
            self.assertIsNotNone(item)
            self.assertTrue(item.is_ensemble)
            self.assertEqual(item.gcm_count, 3)
            self.assertEqual(len(item.models_used), 3)
            self.assertIsNotNone(item.tmax_ensemble_min_c)
            self.assertIsNotNone(item.tmax_ensemble_max_c)
            self.assertLessEqual(item.tmax_ensemble_min_c, item.tmax_ensemble_max_c)
            self.assertIn("2.5 arc-minutes", item.native_spatial_resolution)

        # Invalid SSP fails explicitly without silent fallback
        ev_bad = build_advisor_evidence(
            AdvisorEvidenceRequest(
                h3_cell_id=self.valid_h3,
                scenario="ssp999",
                include_live_environment=False,
            )
        )
        self.assertEqual(ev_bad.climate_projection.availability, "unavailable")
        self.assertIn("Unsupported climate scenario", ev_bad.climate_projection.primary.unavailable_reason or "")


if __name__ == "__main__":
    unittest.main()
