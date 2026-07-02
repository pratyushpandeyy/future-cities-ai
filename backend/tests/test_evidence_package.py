import unittest

from app.models.schemas import (
    ClimateFeatureVector,
    ComponentIndex,
    EngineeredFeature,
    LocationResult,
    ScenarioScoreRequest,
    ScoreBreakdown,
    ScenarioScoreResponse,
    ClimateDataEvidence,
)
from app.services.evidence_package import build_evidence_package


class EvidencePackageTests(unittest.TestCase):
    def test_builds_ai_grounding_package_from_feature_vector_and_score(self) -> None:
        location = LocationResult(
            location_name="Whitefield",
            region="Karnataka",
            climate_zone="Highland urban cell",
            latitude=12.9698,
            longitude=77.7499,
            city="Bengaluru",
            country="India",
            place_type="neighborhood",
            known=True,
            extrapolated=False,
            location_id="whitefield",
        )
        scenario = ScenarioScoreRequest(
            location="Whitefield",
            year=2050,
            warmingLevel=2.7,
            season="Summer",
            timeOfDay="Afternoon",
            overlayTypes=["Heat Risk"],
        )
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
                "vegetation_index": feature(0.36, "normalized_0_1", False),
                "urban_density_index": feature(0.82, "normalized_0_1", True),
            },
            available_dataset_keys=["worldclim_cmip6"],
            fallback_feature_names=["urban_density_index"],
            data_completeness=0.67,
            confidence="medium",
            feature_schema_version="climate_features_v1",
            feature_metadata={
                "future_monthly_tmax_c": {"grid_cell_id": "worldclim:test"},
            },
        )
        score = ScenarioScoreResponse(
            location=location,
            livability_score=61,
            heat_risk="High",
            flood_risk="Moderate",
            outdoor_comfort="Low",
            air_quality_proxy="Elevated",
            green_cover="22%",
            green_cover_stress="Moderate",
            water_stress="Elevated",
            livability_stress="Elevated",
            wet_bulb_anomaly=1.9,
            climate_region_type="highland",
            score_breakdown=ScoreBreakdown(
                heat_score=78,
                flood_score=44,
                outdoor_comfort_score=34,
                air_quality_score=55,
                green_cover_stress_score=42,
                water_stress_score=58,
                livability_stress_score=62,
                warming_pressure=1.7,
                year_pressure=1.0,
                season_modifier="Summer",
                time_of_day_modifier="Afternoon",
            ),
            dominant_risk_driver="heat retention",
            data_evidence=ClimateDataEvidence(
                data_mode="local_worldclim_raster",
                source_label="Local WorldClim CMIP6 raster",
                confidence="High",
            ),
            component_indices={
                "thermal_stress": ComponentIndex(
                    score=82,
                    label="High",
                    features_used=["future_monthly_tmax_c"],
                    fallback_features=[],
                    confidence="high",
                    explanation="Thermal stress test.",
                ),
            },
            summary="Test summary.",
        )

        package = build_evidence_package(
            location=location,
            scenario=scenario,
            feature_vector=vector,
            score=score,
        )

        self.assertIn("Do not invent", package["guardrail"])
        self.assertIn("future_monthly_tmax_c", package["raw_climate_features"])
        self.assertIn("vegetation_index", package["environmental_features"])
        self.assertIn("urban_density_index", package["socioeconomic_features"])
        self.assertTrue(package["fallback_flags"]["has_fallbacks"])
        self.assertEqual(
            package["final_scores"]["livability_score"],
            61,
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

