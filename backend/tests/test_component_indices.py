import unittest

from app.models.schemas import ClimateFeatureVector, EngineeredFeature
from app.services.component_indices import build_component_indices


class ComponentIndexTests(unittest.TestCase):
    def test_builds_all_component_indices_from_engineered_features(self) -> None:
        vector = ClimateFeatureVector(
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
                "future_monthly_tmax_c": feature(33.0, "degC", False),
                "future_monthly_tmin_c": feature(24.0, "degC", False),
                "future_monthly_precipitation_mm": feature(115.0, "mm", False),
                "heat_stress_index": feature(0.68, "normalized_0_1", False),
                "precipitation_anomaly_pct": feature(22.0, "percent", True),
                "relative_humidity_pct": feature(72.0, "percent", True),
                "vegetation_index": feature(0.35, "normalized_0_1", False),
                "water_stress_index": feature(0.64, "normalized_0_1", True),
                "urban_density_index": feature(0.86, "normalized_0_1", False),
                "coastal_exposure_index": feature(0.05, "normalized_0_1", True),
                "elevation_m": feature(880.0, "meters", True),
            },
            available_dataset_keys=["worldclim_cmip6"],
            fallback_feature_names=[
                "precipitation_anomaly_pct",
                "relative_humidity_pct",
                "water_stress_index",
                "coastal_exposure_index",
                "elevation_m",
            ],
            data_completeness=0.55,
            confidence="medium",
            feature_schema_version="climate_features_v1",
        )

        indices = build_component_indices(vector)

        self.assertEqual(
            set(indices),
            {
                "thermal_stress",
                "flood_exposure",
                "water_security",
                "green_resilience",
                "urban_heat_resilience",
                "air_quality_risk",
                "future_habitability",
            },
        )
        self.assertGreater(indices["thermal_stress"].score, 40)
        self.assertLess(indices["future_habitability"].score, 100)
        self.assertIn(
            "thermal_stress",
            indices["future_habitability"].features_used,
        )
        self.assertTrue(indices["thermal_stress"].reasoning)
        self.assertIn("wet_bulb_temperature_c", indices["thermal_stress"].features_used)
        self.assertIn(
            "flash_flood_potential_index",
            indices["flood_exposure"].features_used,
        )
        self.assertEqual(
            indices["future_habitability"].reasoning,
            indices["future_habitability"].explanation,
        )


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
