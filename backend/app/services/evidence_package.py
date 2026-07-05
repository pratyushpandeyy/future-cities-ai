from typing import TYPE_CHECKING

from app.models.schemas import (
    ClimateFeatureVector,
    ClimateModelPrediction,
    ComponentIndex,
    EngineeredFeature,
    LocationResult,
    ScenarioInput,
    ScenarioScoreRequest,
    ScenarioScoreResponse,
)
from app.services.evidence.builder import build_evidence_summary

if TYPE_CHECKING:
    ScenarioPayload = ScenarioScoreRequest | ScenarioInput


CLIMATE_FEATURES = {
    "future_monthly_tmax_c",
    "future_monthly_tmin_c",
    "future_monthly_precipitation_mm",
    "future_monthly_relative_humidity_pct",
    "future_monthly_wind_speed_m_s",
    "future_monthly_solar_radiation_w_m2",
    "heat_stress_index",
    "precipitation_anomaly_pct",
    "relative_humidity_pct",
    "temperature_anomaly_c",
    "warming_level_c",
    "future_time_index",
}
ENVIRONMENT_FEATURES = {
    "vegetation_index",
    "water_stress_index",
    "coastal_exposure_index",
    "elevation_m",
    "land_cover_class",
    "built_up_proxy",
    "slope_index",
}
SOCIOECONOMIC_FEATURES = {
    "urban_density_index",
    "population_density_index",
    "infrastructure_proxy_index",
    "healthcare_access_index",
    "gdp_proxy_index",
}


def build_evidence_package(
    *,
    location: LocationResult,
    scenario: "ScenarioPayload",
    feature_vector: ClimateFeatureVector | None = None,
    score: ScenarioScoreResponse | None = None,
    model_prediction: ClimateModelPrediction | None = None,
) -> dict[str, object]:
    """Build the AI-facing evidence object.

    The package is deliberately JSON-friendly and number-preserving. The AI layer
    should explain these values, not create new climate metrics. If a value came
    from fallback logic, the corresponding feature and package quality say so.
    """
    features = feature_vector.features if feature_vector else {}
    metadata = feature_vector.feature_metadata if feature_vector else {}
    component_indices = score.component_indices if score else {}

    scientific_evidence = (
        build_evidence_summary(
            feature_vector=feature_vector,
            component_indices=component_indices,
        ).model_dump()
        if score
        else {}
    )

    return {
        "guardrail": (
            "Use only the numeric values in this evidence package. Do not invent, "
            "modify, interpolate, or add climate scores."
        ),
        "location_metadata": location_metadata(location),
        "scenario_inputs": scenario_inputs(scenario),
        "raw_climate_features": feature_group(features, metadata, CLIMATE_FEATURES),
        "environmental_features": feature_group(
            features,
            metadata,
            ENVIRONMENT_FEATURES,
        ),
        "socioeconomic_features": feature_group(
            features,
            metadata,
            SOCIOECONOMIC_FEATURES,
        ),
        "component_indices": component_index_group(component_indices),
        "final_scores": final_scores(score),
        "ml_adjustments": ml_adjustments(score, model_prediction),
        "fallback_flags": fallback_flags(feature_vector, component_indices),
        "confidence": evidence_quality(feature_vector, score),
        "data_sources_used": data_sources_used(feature_vector, score),
        "scientific_evidence": scientific_evidence,
    }


def location_metadata(location: LocationResult) -> dict[str, object]:
    return {
        "location_name": location.location_name,
        "region": location.region,
        "climate_zone": location.climate_zone,
        "latitude": location.latitude,
        "longitude": location.longitude,
        "locality": location.locality,
        "district": location.district,
        "city": location.city,
        "country": location.country,
        "place_type": location.place_type,
        "geocoder_provider": location.geocoder_provider,
        "known": location.known,
        "extrapolated": location.extrapolated,
        "location_id": location.location_id,
    }


def scenario_inputs(scenario: "ScenarioPayload") -> dict[str, object]:
    return {
        "location": scenario.location,
        "year": scenario.year,
        "warming_level": scenario.warmingLevel,
        "season": scenario.season,
        "time_of_day": scenario.timeOfDay,
        "overlay_types": scenario.overlayTypes,
        "climate_scenario": scenario.climateScenario,
        "climate_model": scenario.climateModel,
    }


def feature_group(
    features: dict[str, EngineeredFeature],
    metadata: dict[str, dict[str, object]],
    names: set[str],
) -> dict[str, object]:
    return {
        name: feature_payload(name, feature, metadata.get(name, {}))
        for name, feature in features.items()
        if name in names
    }


def feature_payload(
    name: str,
    feature: EngineeredFeature,
    metadata: dict[str, object],
) -> dict[str, object]:
    return {
        "value": feature.value,
        "unit": feature.unit,
        "source": feature.source,
        "dataset_key": feature.dataset_key,
        "is_fallback": feature.is_fallback,
        "confidence": feature.confidence,
        "metadata": metadata,
    }


def component_index_group(
    component_indices: dict[str, ComponentIndex],
) -> dict[str, object]:
    return {
        name: component.model_dump()
        for name, component in component_indices.items()
    }


def final_scores(score: ScenarioScoreResponse | None) -> dict[str, object]:
    if not score:
        return {}

    return {
        "livability_score": score.livability_score,
        "heat_risk": score.heat_risk,
        "flood_risk": score.flood_risk,
        "outdoor_comfort": score.outdoor_comfort,
        "air_quality_proxy": score.air_quality_proxy,
        "green_cover": score.green_cover,
        "green_cover_stress": score.green_cover_stress,
        "water_stress": score.water_stress,
        "livability_stress": score.livability_stress,
        "wet_bulb_anomaly": score.wet_bulb_anomaly,
        "dominant_risk_driver": score.dominant_risk_driver,
        "score_breakdown": score.score_breakdown.model_dump(),
    }


def ml_adjustments(
    score: ScenarioScoreResponse | None,
    model_prediction: ClimateModelPrediction | None,
) -> dict[str, object]:
    if model_prediction:
        return model_prediction.model_dump()

    if not score:
        return {"available": False}

    return {
        "available": score.model_version is not None,
        "model_version": score.model_version,
        "model_confidence": score.model_confidence,
        "scoring_source": score.scoring_source,
        "inputs_used": score.model_inputs_used,
    }


def fallback_flags(
    feature_vector: ClimateFeatureVector | None,
    component_indices: dict[str, ComponentIndex],
) -> dict[str, object]:
    feature_fallbacks = (
        feature_vector.fallback_feature_names
        if feature_vector
        else []
    )
    component_fallbacks = {
        name: component.fallback_features
        for name, component in component_indices.items()
        if component.fallback_features
    }

    return {
        "feature_fallbacks": feature_fallbacks,
        "component_fallbacks": component_fallbacks,
        "has_fallbacks": bool(feature_fallbacks or component_fallbacks),
    }


def evidence_quality(
    feature_vector: ClimateFeatureVector | None,
    score: ScenarioScoreResponse | None,
) -> dict[str, object]:
    return {
        "feature_vector_confidence": (
            feature_vector.confidence if feature_vector else None
        ),
        "data_completeness": (
            feature_vector.data_completeness if feature_vector else None
        ),
        "score_data_evidence_confidence": (
            score.data_evidence.confidence if score else None
        ),
        "feature_schema_version": (
            feature_vector.feature_schema_version
            if feature_vector
            else score.feature_schema_version
            if score
            else None
        ),
    }


def data_sources_used(
    feature_vector: ClimateFeatureVector | None,
    score: ScenarioScoreResponse | None,
) -> list[dict[str, object]]:
    sources: dict[str, dict[str, object]] = {}

    if feature_vector:
        for name, feature in feature_vector.features.items():
            key = feature.dataset_key or feature.source
            sources[key] = {
                "dataset_key": feature.dataset_key,
                "source": feature.source,
                "feature_names": [
                    *sources.get(key, {}).get("feature_names", []),
                    name,
                ],
            }

    if score:
        evidence_key = score.data_evidence.source_label
        sources[evidence_key] = {
            "dataset_key": None,
            "source": score.data_evidence.source_label,
            "feature_names": [
                *sources.get(evidence_key, {}).get("feature_names", []),
                score.data_evidence.sampled_variable,
            ],
        }

    return list(sources.values())
