from app.models.schemas import ClimateFeatureVector, ComponentIndex
from app.services.component_indices.air_quality import air_quality_risk_index
from app.services.component_indices.flood import flood_exposure_index
from app.services.component_indices.green import green_resilience_index
from app.services.component_indices.habitability import future_habitability_score
from app.services.component_indices.thermal import thermal_stress_index
from app.services.component_indices.urban_heat import urban_heat_resilience_index
from app.services.component_indices.water import water_security_index


def build_component_indices(
    feature_vector: ClimateFeatureVector | None,
) -> dict[str, ComponentIndex]:
    """Build explainable score components from the ClimateFeatureVector.

    Each module consumes the same scientific feature vector and returns a
    ComponentIndex that records the score, label, reasoning, features used,
    fallback features, and confidence. The climate engine aggregates these
    component indices into the existing ScenarioScoreResponse fields.
    """

    thermal = thermal_stress_index(feature_vector)
    flood = flood_exposure_index(feature_vector)
    water = water_security_index(feature_vector)
    green = green_resilience_index(feature_vector)
    urban_heat = urban_heat_resilience_index(feature_vector)
    air = air_quality_risk_index(feature_vector)
    habitability = future_habitability_score(
        thermal=thermal,
        flood=flood,
        water=water,
        green=green,
        urban_heat=urban_heat,
        air=air,
    )

    return {
        "thermal_stress": thermal,
        "flood_exposure": flood,
        "water_security": water,
        "green_resilience": green,
        "urban_heat_resilience": urban_heat,
        "air_quality_risk": air,
        "future_habitability": habitability,
    }


__all__ = [
    "air_quality_risk_index",
    "build_component_indices",
    "flood_exposure_index",
    "future_habitability_score",
    "green_resilience_index",
    "thermal_stress_index",
    "urban_heat_resilience_index",
    "water_security_index",
]
