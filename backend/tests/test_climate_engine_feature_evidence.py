import unittest

from app.models.schemas import (
    ClimateFeatureVector,
    EngineeredFeature,
    LocationResult,
    ScenarioScoreRequest,
)
from app.services.climate_engine import compute_scenario_score


class ClimateEngineFeatureEvidenceTests(unittest.TestCase):
    def test_scenario_score_uses_feature_vector_raster_evidence(self) -> None:
        location = LocationResult(
            location_name="Whitefield",
            region="Karnataka",
            climate_zone="Geocoded regional climate cell",
            latitude=12.9698,
            longitude=77.7499,
            city="Bengaluru",
            country="India",
            place_type="neighborhood",
            known=True,
            extrapolated=False,
            location_id="whitefield",
        )
        feature_vector = ClimateFeatureVector(
            input_query="Whitefield",
            resolved_name="Whitefield",
            latitude=12.9698,
            longitude=77.7499,
            resolution_level="locality",
            year=2050,
            warming_level=2.7,
            season="Summer",
            time_of_day="Afternoon",
            climate_region_type="highland",
            features={
                "future_monthly_tmax_c": EngineeredFeature(
                    value=31.2,
                    unit="degC",
                    source="local_worldclim / local_raster",
                    dataset_key="worldclim_cmip6",
                    is_fallback=False,
                    confidence="high",
                ),
                "urban_density_index": EngineeredFeature(
                    value=0.86,
                    unit="normalized_0_1",
                    source="provider",
                    dataset_key="esa_worldcover",
                    is_fallback=False,
                    confidence="medium",
                ),
                "coastal_exposure_index": EngineeredFeature(
                    value=0.05,
                    unit="normalized_0_1",
                    source="provider",
                    dataset_key=None,
                    is_fallback=True,
                    confidence="low",
                ),
            },
            available_dataset_keys=["worldclim_cmip6"],
            fallback_feature_names=["coastal_exposure_index"],
            data_completeness=0.67,
            confidence="medium",
            feature_schema_version="climate_features_v1",
            feature_metadata={
                "future_monthly_tmax_c": {
                    "provider": "local_worldclim",
                    "retrieval_mode": "local_raster",
                    "grid_cell_id": "worldclim:test-cell",
                    "dataset_name": "WorldClim CMIP6",
                    "dataset_resolution": "2.5m",
                    "model": "MPI-ESM1-2-HR",
                    "scenario": "ssp245",
                    "period": "2041-2060",
                    "month": 7,
                    "cache_hit": True,
                },
            },
        )

        score = compute_scenario_score(
            ScenarioScoreRequest(
                location="Whitefield",
                year=2050,
                warmingLevel=2.7,
                season="Summer",
                timeOfDay="Afternoon",
                overlayTypes=["heat risk"],
            ),
            location,
            feature_vector=feature_vector,
        )

        self.assertIsNotNone(score.raster_sample)
        self.assertEqual(score.raster_sample.grid_cell_id, "worldclim:test-cell")
        self.assertEqual(score.data_evidence.data_mode, "local_worldclim_raster")
        self.assertEqual(score.feature_schema_version, "climate_features_v1")
        self.assertIn("thermal_stress", score.component_indices)
        self.assertIn("future_habitability", score.component_indices)
        self.assertEqual(
            score.livability_score,
            score.component_indices["future_habitability"].score,
        )


if __name__ == "__main__":
    unittest.main()
