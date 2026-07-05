from dataclasses import dataclass, field
from math import atan

from app.models.schemas import EngineeredFeature


@dataclass(frozen=True)
class FeatureValue:
    name: str
    value: float
    unit: str
    dataset: str | None
    provider: str
    retrieval_mode: str
    confidence: str
    fallback: bool
    raw_source: str | None = None
    metadata: dict[str, object] = field(default_factory=dict)
    category: str | None = None

    def model_copy_with_name(self, name: str) -> "FeatureValue":
        return FeatureValue(
            name=name,
            value=self.value,
            unit=self.unit,
            dataset=self.dataset,
            provider=self.provider,
            retrieval_mode=self.retrieval_mode,
            confidence=self.confidence,
            fallback=self.fallback,
            raw_source=self.raw_source,
            metadata=self.metadata,
            category=self.category,
        )

    def model_copy_with_category(self, category: str) -> "FeatureValue":
        return FeatureValue(
            name=self.name,
            value=self.value,
            unit=self.unit,
            dataset=self.dataset,
            provider=self.provider,
            retrieval_mode=self.retrieval_mode,
            confidence=self.confidence,
            fallback=self.fallback,
            raw_source=self.raw_source,
            metadata=self.metadata,
            category=category,
        )

    def source_label(self) -> str:
        parts = [self.provider, self.retrieval_mode]
        if self.raw_source:
            parts.append(self.raw_source)

        return " / ".join(part for part in parts if part)

    def to_engineered_feature(self) -> EngineeredFeature:
        return EngineeredFeature(
            value=float(self.value),
            unit=self.unit,
            source=self.source_label(),
            dataset_key=self.dataset,
            is_fallback=self.fallback,
            confidence=self.confidence,
        )


@dataclass(frozen=True)
class FeaturePackage:
    climate: dict[str, FeatureValue] = field(default_factory=dict)
    environment: dict[str, FeatureValue] = field(default_factory=dict)
    socioeconomic: dict[str, FeatureValue] = field(default_factory=dict)
    derived: dict[str, FeatureValue] = field(default_factory=dict)

    def by_name(self) -> dict[str, FeatureValue]:
        merged: dict[str, FeatureValue] = {}
        merged.update(self.climate)
        merged.update(self.environment)
        merged.update(self.socioeconomic)
        merged.update(self.derived)
        return merged

    def feature_categories(self) -> dict[str, list[str]]:
        return {
            "climate": sorted(self.climate),
            "environment": sorted(self.environment),
            "socioeconomic": sorted(self.socioeconomic),
            "derived": sorted(self.derived),
        }

    def category_by_name(self) -> dict[str, str]:
        categories: dict[str, str] = {}

        for category, names in self.feature_categories().items():
            for name in names:
                categories[name] = category

        return categories


def build_feature_package(
    *,
    latitude: float,
    longitude: float,
    year: int,
    warming_level: float,
    scenario: str,
    season: str,
    month: int,
    model: str | None,
    climate_region_type: str,
    defaults: dict[str, float],
    place_type: str,
    city: str | None,
    year_factor: float,
    warming_factor: float,
) -> FeaturePackage:
    from app.services.providers.climate_provider import ClimateProvider
    from app.services.providers.environment_provider import EnvironmentProvider
    from app.services.providers.socioeconomic_provider import SocioeconomicProvider

    climate = ClimateProvider().get_features(
        latitude=latitude,
        longitude=longitude,
        year=year,
        scenario=scenario,
        month=month,
        model=model,
    )
    environment = EnvironmentProvider().get_features(
        latitude=latitude,
        longitude=longitude,
        climate_region_type=climate_region_type,
        defaults=defaults,
        warming_factor=warming_factor,
    )
    socioeconomic = SocioeconomicProvider().get_features(
        place_type=place_type,
        city=city,
        built_up_proxy=environment.get("built_up_proxy"),
    )
    ensure_core_climate_features(
        climate=climate,
        defaults=defaults,
        climate_region_type=climate_region_type,
        warming_level=warming_level,
        warming_factor=warming_factor,
        season=season,
        month=month,
        year=year,
        scenario=scenario,
    )
    derived = {
        "future_time_index": FeatureValue(
            name="future_time_index",
            value=round(year_factor, 4),
            unit="normalized_0_1",
            dataset=None,
            provider="scenario_input",
            retrieval_mode="user_selected_year",
            confidence="high",
            fallback=False,
            category="derived",
        ),
        "warming_level_c": FeatureValue(
            name="warming_level_c",
            value=warming_level,
            unit="degC",
            dataset=None,
            provider="scenario_input",
            retrieval_mode="user_selected_warming_level",
            confidence="high",
            fallback=False,
            category="derived",
        ),
        "water_stress_index": FeatureValue(
            name="water_stress_index",
            value=round(
                clamp(
                    defaults["water_stress"]
                    + warming_factor * 0.16
                    + (0.08 if season == "summer" else -0.05 if season == "monsoon" else 0),
                ),
                4,
            ),
            unit="normalized_0_1",
            dataset=None,
            provider="regional_climate_prior",
            retrieval_mode="deterministic_fallback",
            confidence="low",
            fallback=True,
            raw_source=f"{climate_region_type} water-stress prior",
            category="derived",
        ),
    }
    derived.update(
        build_scientific_derived_features(
            climate=climate,
            environment=environment,
            socioeconomic=socioeconomic,
            derived=derived,
            season=season,
        ),
    )

    return FeaturePackage(
        climate=climate,
        environment=environment,
        socioeconomic=socioeconomic,
        derived=derived,
    )


def clamp(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def ensure_core_climate_features(
    *,
    climate: dict[str, FeatureValue],
    defaults: dict[str, float],
    climate_region_type: str,
    warming_level: float,
    warming_factor: float,
    season: str,
    month: int,
    year: int,
    scenario: str,
) -> None:
    """Fill core scientific climate features when upstream providers are sparse.

    These are explicitly marked as fallback/provider-prior values. They keep the
    ML and scoring contract complete while real provider values take precedence
    whenever WorldClim/NASA/ERA5/Copernicus can supply them.
    """

    seasonal_heat = 2.8 if season == "summer" else 1.2 if season == "monsoon" else -2.0
    base_tmax = {
        "tropical_humid": 31.5,
        "mediterranean": 30.0,
        "arid": 36.0,
        "temperate_oceanic": 22.0,
        "continental": 27.0,
        "highland": 26.5,
    }.get(climate_region_type, 27.0)
    future_tmax = base_tmax + seasonal_heat + warming_level * 0.65
    future_tmin = future_tmax - (
        7.5 if climate_region_type in {"arid", "continental"} else 5.2
    )
    precipitation = {
        "tropical_humid": 190.0,
        "mediterranean": 42.0,
        "arid": 18.0,
        "temperate_oceanic": 86.0,
        "continental": 64.0,
        "highland": 118.0,
    }.get(climate_region_type, 70.0)
    precipitation *= 1.35 if season == "monsoon" else 0.55 if season == "summer" else 0.8
    humidity = defaults["humidity"] + (5 if season == "monsoon" else -4 if season == "summer" else 0)

    add_prior_feature(
        climate,
        "future_monthly_tmax_c",
        future_tmax,
        "degC",
        "temperature",
        climate_region_type,
        year,
        scenario,
        month,
    )
    add_prior_feature(
        climate,
        "future_monthly_tmin_c",
        future_tmin,
        "degC",
        "temperature",
        climate_region_type,
        year,
        scenario,
        month,
    )
    add_prior_feature(
        climate,
        "future_monthly_precipitation_mm",
        precipitation * (1 + warming_factor * 0.18),
        "mm_per_month",
        "precipitation",
        climate_region_type,
        year,
        scenario,
        month,
    )
    add_prior_feature(
        climate,
        "relative_humidity_pct",
        max(18.0, min(96.0, humidity + warming_factor * 2)),
        "percent",
        "humidity",
        climate_region_type,
        year,
        scenario,
        month,
    )

    alias_feature(climate, "relative_humidity_pct", "future_monthly_relative_humidity_pct")
    alias_feature(climate, "wind_speed", "future_monthly_wind_speed_m_s")
    alias_feature(climate, "solar_radiation", "future_monthly_solar_radiation_w_m2")


def add_prior_feature(
    features: dict[str, FeatureValue],
    name: str,
    value: float,
    unit: str,
    subcategory: str,
    climate_region_type: str,
    year: int,
    scenario: str,
    month: int,
) -> None:
    if name in features:
        return

    features[name] = FeatureValue(
        name=name,
        value=round(value, 4),
        unit=unit,
        dataset=None,
        provider="regional_climate_prior",
        retrieval_mode="deterministic_scientific_fallback",
        confidence="low",
        fallback=True,
        raw_source=f"{climate_region_type} {subcategory} prior",
        metadata={
            "subcategory": subcategory,
            "year": year,
            "scenario": scenario,
            "month": month,
        },
        category="climate",
    )


def alias_feature(
    features: dict[str, FeatureValue],
    source_name: str,
    alias_name: str,
) -> None:
    if source_name in features and alias_name not in features:
        features[alias_name] = features[source_name].model_copy_with_name(alias_name)


def build_scientific_derived_features(
    *,
    climate: dict[str, FeatureValue],
    environment: dict[str, FeatureValue],
    socioeconomic: dict[str, FeatureValue],
    derived: dict[str, FeatureValue],
    season: str,
) -> dict[str, FeatureValue]:
    tmax = value_of(climate, "future_monthly_tmax_c", 30.0)
    tmin = value_of(climate, "future_monthly_tmin_c", 24.0)
    precipitation = value_of(climate, "future_monthly_precipitation_mm", 80.0)
    humidity = value_of(climate, "relative_humidity_pct", 60.0)
    wind_speed = value_of(climate, "wind_speed", value_of(climate, "future_monthly_wind_speed_m_s", 2.5))
    heatwave_days = value_of(climate, "heatwave_days", max(0.0, (tmax - 32) * 1.8))
    dry_spell = value_of(climate, "dry_spell_length", max(2.0, 15.0 - precipitation / 18.0))
    heavy_precip_days = value_of(climate, "heavy_precipitation_days", max(0.0, precipitation / 55.0))
    vegetation = value_of(environment, "vegetation_index", 0.45)
    built_up = value_of(environment, "built_up_proxy", 0.0)
    slope = value_of(environment, "slope_index", 0.1)
    coastal = value_of(environment, "coastal_exposure_index", 0.3)
    elevation = value_of(environment, "elevation_m", 100.0)
    urban_density = value_of(socioeconomic, "urban_density_index", 0.55)
    water_stress = value_of(derived, "water_stress_index", 0.5)

    wet_bulb = approximate_wet_bulb_c((tmax + tmin) / 2, humidity)
    cooling_degree_days = max(0.0, ((tmax + tmin) / 2) - 18.0) * 30
    heating_degree_days = max(0.0, 18.0 - ((tmax + tmin) / 2)) * 30
    drought = clamp((dry_spell / 30) * 0.45 + water_stress * 0.35 + max(0.0, 80 - precipitation) / 240)
    flash_flood = clamp((heavy_precip_days / 12) * 0.42 + coastal * 0.25 + slope * 0.16 + urban_density * 0.17)
    uhi = clamp(urban_density * 0.38 + built_up * 0.28 + (1 - vegetation) * 0.22 + max(0.0, tmin - 24) / 40)
    green_resilience = clamp(vegetation * 0.55 + (1 - built_up) * 0.2 + max(0.0, 1 - water_stress) * 0.25)
    coastal_distance_km = max(0.5, (1 - coastal) * 350)

    return {
        "wet_bulb_temperature_c": derived_feature(
            "wet_bulb_temperature_c",
            wet_bulb,
            "degC",
            "temperature + humidity approximation",
            ["future_monthly_tmax_c", "future_monthly_tmin_c", "relative_humidity_pct"],
        ),
        "cooling_degree_days": derived_feature(
            "cooling_degree_days",
            cooling_degree_days,
            "degree_days_per_month",
            "mean temperature above 18C",
            ["future_monthly_tmax_c", "future_monthly_tmin_c"],
        ),
        "heating_degree_days": derived_feature(
            "heating_degree_days",
            heating_degree_days,
            "degree_days_per_month",
            "mean temperature below 18C",
            ["future_monthly_tmax_c", "future_monthly_tmin_c"],
        ),
        "drought_severity_index": derived_feature(
            "drought_severity_index",
            drought,
            "normalized_0_1",
            "dry spell, precipitation, and water stress composition",
            ["dry_spell_length", "future_monthly_precipitation_mm", "water_stress_index"],
        ),
        "flash_flood_potential_index": derived_feature(
            "flash_flood_potential_index",
            flash_flood,
            "normalized_0_1",
            "heavy precipitation, coast, slope, and urban density composition",
            [
                "heavy_precipitation_days",
                "coastal_exposure_index",
                "slope_index",
                "urban_density_index",
            ],
        ),
        "urban_heat_island_index": derived_feature(
            "urban_heat_island_index",
            uhi,
            "normalized_0_1",
            "built-up area, nighttime heat, low vegetation, and density composition",
            [
                "urban_density_index",
                "built_up_proxy",
                "vegetation_index",
                "future_monthly_tmin_c",
            ],
        ),
        "green_resilience_index": derived_feature(
            "green_resilience_index",
            green_resilience,
            "normalized_0_1",
            "vegetation and water-stress buffering composition",
            ["vegetation_index", "built_up_proxy", "water_stress_index"],
        ),
        "coastal_distance_km": derived_feature(
            "coastal_distance_km",
            coastal_distance_km,
            "km",
            "inverse transform of coastal exposure prior",
            ["coastal_exposure_index"],
        ),
        "nighttime_heat_retention_index": derived_feature(
            "nighttime_heat_retention_index",
            clamp(max(0.0, tmin - 22) / 15 + urban_density * 0.22 + humidity / 500),
            "normalized_0_1",
            "nighttime minimum temperature, density, and humidity composition",
            ["future_monthly_tmin_c", "urban_density_index", "relative_humidity_pct"],
        ),
        "evaporative_cooling_potential_index": derived_feature(
            "evaporative_cooling_potential_index",
            clamp(vegetation * 0.45 + wind_speed / 20 + (100 - humidity) / 240),
            "normalized_0_1",
            "vegetation, wind, and dryness cooling proxy",
            ["vegetation_index", "wind_speed", "relative_humidity_pct"],
        ),
        "monthly_heatwave_exposure_index": derived_feature(
            "monthly_heatwave_exposure_index",
            clamp(heatwave_days / 30),
            "normalized_0_1",
            "heatwave days normalized over month",
            ["heatwave_days"],
        ),
    }


def value_of(
    features: dict[str, FeatureValue],
    name: str,
    fallback: float,
) -> float:
    feature = features.get(name)
    return float(feature.value) if feature else fallback


def derived_feature(
    name: str,
    value: float,
    unit: str,
    source: str,
    features_used: list[str],
) -> FeatureValue:
    return FeatureValue(
        name=name,
        value=round(float(value), 4),
        unit=unit,
        dataset=None,
        provider="derived_feature_engine",
        retrieval_mode="computed_from_feature_package",
        confidence="medium",
        fallback=False,
        raw_source=source,
        metadata={"features_used": features_used},
        category="derived",
    )


def approximate_wet_bulb_c(temperature_c: float, relative_humidity_pct: float) -> float:
    humidity = max(1.0, min(99.0, relative_humidity_pct))
    # Stull approximation. Good enough for explainable prototype screening.
    return (
        temperature_c * atan(0.151977 * (humidity + 8.313659) ** 0.5)
        + atan(temperature_c + humidity)
        - atan(humidity - 1.676331)
        + 0.00391838 * humidity**1.5 * atan(0.023101 * humidity)
        - 4.686035
    )
