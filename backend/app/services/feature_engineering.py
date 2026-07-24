import os

from app.models.schemas import (
    ClimateFeatureVector,
    ClimateRasterSample,
    EngineeredFeature,
    FeatureBuildRequest,
    SpatialResolutionResponse,
)
from app.services.climate_data.climate_data_broker import (
    sample_climate_data,
)
from app.services.dataset_registry import available_dataset_keys
from app.services.environmental_data import (
    get_environmental_context_for_features,
)
from app.services.providers.feature_provider import (
    FeatureValue,
    build_feature_package,
)
from app.services.spatial_resolution import resolve_spatial_context


FEATURE_SCHEMA_VERSION = "climate_features_v2"

REGION_DEFAULTS = {
    "tropical_humid": {
        "humidity": 78,
        "vegetation": 0.48,
        "water_stress": 0.55,
        "coastal": 0.9,
        "elevation": 40,
    },
    "mediterranean": {
        "humidity": 58,
        "vegetation": 0.42,
        "water_stress": 0.68,
        "coastal": 0.45,
        "elevation": 380,
    },
    "arid": {
        "humidity": 30,
        "vegetation": 0.14,
        "water_stress": 0.9,
        "coastal": 0.25,
        "elevation": 280,
    },
    "temperate_oceanic": {
        "humidity": 74,
        "vegetation": 0.66,
        "water_stress": 0.3,
        "coastal": 0.55,
        "elevation": 120,
    },
    "continental": {
        "humidity": 52,
        "vegetation": 0.46,
        "water_stress": 0.5,
        "coastal": 0.12,
        "elevation": 300,
    },
    "highland": {
        "humidity": 60,
        "vegetation": 0.55,
        "water_stress": 0.48,
        "coastal": 0.05,
        "elevation": 850,
    },
}


def build_climate_feature_vector(
    payload: FeatureBuildRequest,
    spatial: SpatialResolutionResponse | None = None,
) -> ClimateFeatureVector:
    spatial = spatial or resolve_spatial_context(payload.query)
    climate_region = spatial.climate_region_type or infer_climate_region(
        spatial.resolved_location.climate_zone,
    )
    defaults = REGION_DEFAULTS.get(climate_region, REGION_DEFAULTS["continental"])
    year_factor = max(0.0, payload.year - 2025) / 75
    warming_factor = max(0.0, payload.warming_level - 1.0) / 3
    season = payload.season.strip().lower()
    place_type = (spatial.resolved_location.place_type or "").lower()
    month = representative_month(payload.season, spatial.resolved_location.latitude)

    feature_package = build_feature_package(
        latitude=spatial.resolved_location.latitude,
        longitude=spatial.resolved_location.longitude,
        year=payload.year,
        warming_level=payload.warming_level,
        scenario=payload.climate_scenario,
        season=season,
        month=month,
        model=payload.climate_model,
        climate_region_type=climate_region,
        defaults=defaults,
        place_type=place_type,
        city=spatial.resolved_location.city,
        year_factor=year_factor,
        warming_factor=warming_factor,
    )
    provider_features = feature_package.by_name()
    feature_categories = feature_package.feature_categories()
    category_by_name = feature_package.category_by_name()
    future_tmax = provider_features.get("future_monthly_tmax_c")
    future_tmin = provider_features.get("future_monthly_tmin_c")
    future_precipitation = provider_features.get("future_monthly_precipitation_mm")
    future_humidity = provider_features.get("future_monthly_relative_humidity_pct")
    future_wind = provider_features.get("future_monthly_wind_speed_m_s")
    future_solar = provider_features.get("future_monthly_solar_radiation_w_m2")
    vegetation = provider_features["vegetation_index"]
    water_stress = provider_features["water_stress_index"]
    urban_density = provider_features["urban_density_index"]
    coastal_exposure = provider_features["coastal_exposure_index"]
    elevation = provider_features["elevation_m"]
    heat_sample = (
        normalize_temperature_heat(future_tmax.value)
        if future_tmax
        else spatial.climate_sampled_value
    )

    heat_stress = (
        clamp(heat_sample)
        if heat_sample is not None
        else clamp(0.42 + warming_factor * 0.36 + year_factor * 0.12)
    )
    precipitation_anomaly = (
        18 * warming_factor
        + (24 if season == "monsoon" else -8 if season == "summer" else 4)
    )

    features = {
        "temperature_anomaly_c": fallback_feature(
            round(payload.warming_level * (0.82 + heat_stress * 0.28), 3),
            "degC",
            "scenario-derived temperature anomaly proxy",
        ),
        "heat_stress_index": EngineeredFeature(
            value=round(heat_stress, 4),
            unit="normalized_0_1",
            source=(
                future_tmax.source_label()
                if future_tmax
                else spatial.climate_sample_source or "deterministic heat fallback"
            ),
            dataset_key=(
                future_tmax.dataset
                if future_tmax
                else "demo_heat_stress_grid_v0"
                if spatial.climate_sampled_value is not None
                else None
            ),
            is_fallback=future_tmax is None,
            confidence=(
                future_tmax.confidence
                if future_tmax
                else "medium"
                if spatial.climate_sampled_value is not None
                else "low"
            ),
        ),
        "precipitation_anomaly_pct": fallback_feature(
            round(precipitation_anomaly, 3),
            "percent",
            "season and warming precipitation proxy",
        ),
        "relative_humidity_pct": fallback_feature(
            round(
                future_humidity.value
                if future_humidity
                else defaults["humidity"] + warming_factor * 3,
                3,
            ),
            "percent",
            (
                "NASA NEX-GDDP-CMIP6 monthly relative humidity"
                if future_humidity
                else f"{climate_region} regional humidity prior"
            ),
        ),
        "vegetation_index": vegetation.to_engineered_feature(),
        "water_stress_index": water_stress.to_engineered_feature(),
        "urban_density_index": urban_density.to_engineered_feature(),
        "coastal_exposure_index": coastal_exposure.to_engineered_feature(),
        "elevation_m": elevation.to_engineered_feature(),
        "future_time_index": provider_features[
            "future_time_index"
        ].to_engineered_feature(),
        "warming_level_c": provider_features["warming_level_c"].to_engineered_feature(),
    }
    add_feature_value(
        features,
        "future_monthly_tmax_c",
        future_tmax,
    )
    add_feature_value(
        features,
        "future_monthly_tmin_c",
        future_tmin,
    )
    add_feature_value(
        features,
        "future_monthly_precipitation_mm",
        future_precipitation,
    )
    add_feature_value(
        features,
        "future_monthly_relative_humidity_pct",
        future_humidity,
    )
    add_feature_value(
        features,
        "future_monthly_wind_speed_m_s",
        future_wind,
    )
    add_feature_value(
        features,
        "future_monthly_solar_radiation_w_m2",
        future_solar,
    )
    if future_humidity:
        features["relative_humidity_pct"] = future_humidity.to_engineered_feature()

    for name, feature in provider_features.items():
        if name not in features:
            features[name] = feature.to_engineered_feature()

    fallback_feature_names = [
        name for name, feature in features.items() if feature.is_fallback
    ]
    completeness = round(
        (len(features) - len(fallback_feature_names)) / len(features),
        3,
    )

    return ClimateFeatureVector(
        input_query=payload.query.strip(),
        place_id=spatial.place_id,
        resolved_name=spatial.resolved_location.location_name,
        latitude=spatial.resolved_location.latitude,
        longitude=spatial.resolved_location.longitude,
        resolution_level=spatial.resolution_level,
        year=payload.year,
        warming_level=payload.warming_level,
        season=payload.season,
        time_of_day=payload.time_of_day,
        climate_region_type=climate_region,
        features=features,
        available_dataset_keys=available_dataset_keys(),
        fallback_feature_names=fallback_feature_names,
        data_completeness=completeness,
        confidence=feature_confidence(completeness, spatial.confidence),
        feature_schema_version=FEATURE_SCHEMA_VERSION,
        feature_metadata=build_feature_metadata(provider_features, category_by_name),
        feature_categories=feature_categories,
    )


def fallback_feature(value: float, unit: str, source: str) -> EngineeredFeature:
    return EngineeredFeature(
        value=float(value),
        unit=unit,
        source=source,
        is_fallback=True,
        confidence="low",
    )


def build_feature_metadata(
    provider_features: dict[str, FeatureValue],
    category_by_name: dict[str, str] | None = None,
) -> dict[str, dict[str, object]]:
    category_by_name = category_by_name or {}
    return {
        name: {
            "category": feature.category or category_by_name.get(name),
            "provider": feature.provider,
            "retrieval_mode": feature.retrieval_mode,
            "dataset": feature.dataset,
            "raw_source": feature.raw_source,
            "confidence": feature.confidence,
            "fallback": feature.fallback,
            **feature.metadata,
        }
        for name, feature in provider_features.items()
    }


def infer_climate_region(climate_zone: str) -> str:
    normalized = climate_zone.lower()

    if "tropical" in normalized or "humid" in normalized:
        return "tropical_humid"
    if "mediterranean" in normalized:
        return "mediterranean"
    if "arid" in normalized or "desert" in normalized:
        return "arid"
    if "maritime" in normalized or "oceanic" in normalized:
        return "temperate_oceanic"
    if "plateau" in normalized or "highland" in normalized:
        return "highland"

    return "continental"


def infer_urban_density(place_type: str, city: str | None) -> float:
    if place_type in {"neighborhood", "locality", "address", "poi"}:
        return 0.78
    if place_type in {"place", "city", "district", "borough"}:
        return 0.68
    if city:
        return 0.62

    return 0.42


def feature_confidence(completeness: float, spatial_confidence: str) -> str:
    if completeness >= 0.7 and spatial_confidence == "high":
        return "high"
    if completeness >= 0.35 and spatial_confidence in {"high", "medium"}:
        return "medium"

    return "low"


def clamp(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def representative_month(season: str, latitude: float) -> int:
    normalized = season.strip().lower()
    northern_months = {
        "winter": 1,
        "spring": 4,
        "summer": 7,
        "monsoon": 8,
        "autumn": 10,
        "fall": 10,
    }
    month = northern_months.get(normalized, 7)

    if latitude < 0 and normalized in {"winter", "summer"}:
        return 7 if normalized == "winter" else 1

    return month


def load_climate_features(
    *,
    latitude: float,
    longitude: float,
    year: int,
    scenario: str,
    month: int,
    model: str | None,
) -> dict[str, ClimateRasterSample]:
    samples: dict[str, ClimateRasterSample] = {}

    variables = ["tmax", "tmin", "prec"]

    if os.getenv("EXTENDED_CLIMATE_FEATURES_ENABLED", "false").lower() in {
        "1",
        "true",
        "yes",
    }:
        variables.extend(
            ["humidity", "wind_speed", "solar_radiation"],
        )

    for variable in variables:
        sample = sample_climate_data(
            latitude=latitude,
            longitude=longitude,
            year=year,
            scenario=scenario,
            variable=variable,
            month=month,
            model=model,
            allow_demo_fallback=False,
        )

        if sample:
            samples[variable] = sample

    return samples


def normalize_temperature_heat(temperature_c: float) -> float:
    return clamp((temperature_c - 15) / 30)


def add_climate_sample_feature(
    features: dict[str, EngineeredFeature],
    name: str,
    sample: ClimateRasterSample | None,
) -> None:
    if sample is None:
        return

    features[name] = EngineeredFeature(
        value=sample.sampled_value,
        unit=sample.unit or "unknown",
        source=(
            f"{sample.provider or sample.raster_source}; {sample.model}; "
            f"{sample.scenario}; {sample.period}; month {sample.month}"
        ),
        dataset_key=(
            "worldclim_cmip6"
            if sample.provider == "local_worldclim"
            else "nex_gddp_cmip6"
        ),
        is_fallback=False,
        confidence="high",
    )


def add_feature_value(
    features: dict[str, EngineeredFeature],
    name: str,
    value: FeatureValue | None,
) -> None:
    if value is None:
        return

    features[name] = value.to_engineered_feature()


def mark_environmental_feature_real(
    features: dict[str, EngineeredFeature],
    name: str,
    available: bool,
    dataset_key: str,
) -> None:
    if not available:
        return

    features[name] = features[name].model_copy(
        update={
            "dataset_key": dataset_key,
            "is_fallback": False,
            "confidence": "medium",
        },
    )
