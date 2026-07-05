import unittest

from app.models.schemas import ClimateFeatureVector, ComponentIndex, EngineeredFeature
from app.services.evidence.builder import build_evidence_summary


class ScientificEvidenceEngineTests(unittest.TestCase):
    def test_builds_scientific_evidence_summary_from_feature_metadata(self) -> None:
        vector = ClimateFeatureVector(
            input_query="Mumbai",
            resolved_name="Mumbai",
            latitude=19.076,
            longitude=72.8777,
            resolution_level="city",
            year=2050,
            warming_level=2.7,
            season="Summer",
            time_of_day="Afternoon",
            climate_region_type="tropical_humid",
            features={
                "future_monthly_tmax_c": feature(34.2, "degC", False),
                "relative_humidity_pct": feature(78.0, "percent", True),
                "vegetation_index": feature(0.32, "normalized_0_1", False),
            },
            available_dataset_keys=["worldclim_cmip6", "esa_worldcover"],
            fallback_feature_names=["relative_humidity_pct"],
            data_completeness=0.66,
            confidence="medium",
            feature_schema_version="climate_features_v2",
            feature_metadata={
                "future_monthly_tmax_c": {
                    "provider": "worldclim",
                    "dataset": "worldclim_cmip6",
                    "retrieval_mode": "local_worldclim_raster",
                    "period": "2041-2060",
                    "month": 7,
                    "dataset_resolution": "2.5m",
                    "fallback": False,
                },
                "relative_humidity_pct": {
                    "provider": "era5",
                    "dataset": "era5_land_reanalysis_proxy",
                    "retrieval_mode": "cloud_provider_proxy",
                    "year": 2050,
                    "month": 7,
                    "fallback": True,
                },
            },
        )
        components = {
            "thermal_stress": ComponentIndex(
                score=81,
                label="High",
                reasoning="test",
                features_used=["future_monthly_tmax_c"],
                fallback_features=["relative_humidity_pct"],
                confidence="medium",
                explanation="test",
            ),
        }

        summary = build_evidence_summary(
            feature_vector=vector,
            component_indices=components,
        )

        self.assertIn("future_monthly_tmax_c", summary.variables_used)
        self.assertIn("worldclim", summary.provider_names)
        self.assertIn("worldclim_cmip6", summary.dataset_names)
        self.assertGreater(summary.evidence_quality_score, 0)
        self.assertTrue(summary.scientific_sources)
        self.assertIn("fallback", summary.fallback_explanation.lower())
        self.assertTrue(summary.confidence_notes)


def feature(value: float, unit: str, fallback: bool) -> EngineeredFeature:
    return EngineeredFeature(
        value=value,
        unit=unit,
        source="test",
        dataset_key=None if fallback else "test_dataset",
        is_fallback=fallback,
        confidence="low" if fallback else "high",
    )


if __name__ == "__main__":
    unittest.main()
