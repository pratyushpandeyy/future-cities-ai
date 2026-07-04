import os

from app.services.climate_data.providers.base import ClimateVariableRequest, CloudClimateProvider
from app.services.climate_data.providers.copernicus import CopernicusProvider
from app.services.climate_data.providers.era5 import ERA5Provider
from app.services.climate_data.providers.nasa_earth_exchange import (
    NASAEarthExchangeProvider,
)
from app.services.climate_data.providers.worldclim import WorldClimProvider
from app.services.providers.feature_provider import FeatureValue


SUPPORTED_VARIABLES = (
    "future_monthly_tmax_c",
    "future_monthly_tmin_c",
    "future_monthly_precipitation_mm",
    "relative_humidity_pct",
    "heatwave_days",
    "dry_spell_length",
    "heavy_precipitation_days",
    "solar_radiation",
    "wind_speed",
    "vapor_pressure",
    "surface_pressure",
)

LEGACY_FEATURE_ALIASES = {
    "relative_humidity_pct": "future_monthly_relative_humidity_pct",
    "wind_speed": "future_monthly_wind_speed_m_s",
    "solar_radiation": "future_monthly_solar_radiation_w_m2",
}

PROVIDER_CLASSES = {
    "nasa_earth_exchange": NASAEarthExchangeProvider,
    "worldclim": WorldClimProvider,
    "era5": ERA5Provider,
    "copernicus": CopernicusProvider,
}
DEFAULT_PROVIDER_ORDER = (
    "nasa_earth_exchange",
    "worldclim",
    "era5",
    "copernicus",
)


class ClimateDataBroker:
    """Cloud-first broker that returns standardized climate FeatureValue objects."""

    def __init__(
        self,
        provider_order: tuple[str, ...] | None = None,
    ) -> None:
        self.provider_order = provider_order or configured_provider_order()
        self.providers = self.load_providers()

    def sample_features(
        self,
        *,
        latitude: float,
        longitude: float,
        year: int,
        scenario: str,
        month: int,
        model: str | None = None,
        resolution: str = "2.5m",
        variables: tuple[str, ...] = SUPPORTED_VARIABLES,
    ) -> dict[str, FeatureValue]:
        features: dict[str, FeatureValue] = {}

        for variable in variables:
            feature = self.sample_variable(
                ClimateVariableRequest(
                    latitude=latitude,
                    longitude=longitude,
                    year=year,
                    month=month,
                    scenario=scenario,
                    variable=variable,
                    model=model,
                    resolution=resolution,
                ),
            )

            if feature is None:
                continue

            features[feature.name] = feature

        return self.with_legacy_aliases(features)

    def sample_variable(
        self,
        request: ClimateVariableRequest,
    ) -> FeatureValue | None:
        duplicate_candidates = []

        for provider in self.providers:
            if not provider.supports(request.variable):
                continue

            sample = provider.sample(request)

            if sample is None:
                continue

            duplicate_candidates.append(sample)

            if confidence_rank(sample.confidence) >= 2 and not sample.fallback:
                break

        if not duplicate_candidates:
            return None

        return choose_best_feature(duplicate_candidates)

    def metadata(self) -> dict[str, object]:
        return {
            "broker": "cloud_first_climate_data_broker",
            "provider_order": list(self.provider_order),
            "supported_variables": list(SUPPORTED_VARIABLES),
            "providers": [provider.metadata() for provider in self.providers],
        }

    def load_providers(self) -> list[CloudClimateProvider]:
        providers: list[CloudClimateProvider] = []

        for provider_name in self.provider_order:
            provider_class = PROVIDER_CLASSES.get(provider_name)

            if provider_class:
                providers.append(provider_class())

        return sorted(providers, key=lambda provider: provider.priority)

    def with_legacy_aliases(
        self,
        features: dict[str, FeatureValue],
    ) -> dict[str, FeatureValue]:
        merged = dict(features)

        for source_name, alias_name in LEGACY_FEATURE_ALIASES.items():
            feature = features.get(source_name)

            if feature and alias_name not in merged:
                merged[alias_name] = feature.model_copy_with_name(alias_name)

        return merged


def configured_provider_order() -> tuple[str, ...]:
    configured = os.getenv(
        "CLIMATE_FEATURE_PROVIDER_ORDER",
        ",".join(DEFAULT_PROVIDER_ORDER),
    )
    return tuple(
        provider.strip()
        for provider in configured.split(",")
        if provider.strip()
    )


def choose_best_feature(features: list[FeatureValue]) -> FeatureValue:
    return sorted(
        features,
        key=lambda feature: (
            feature.fallback,
            -confidence_rank(feature.confidence),
            feature.provider,
        ),
    )[0]


def confidence_rank(confidence: str) -> int:
    normalized = confidence.lower()

    if normalized in {"high", "medium-high"}:
        return 3
    if normalized == "medium":
        return 2
    if normalized == "low":
        return 1

    return 0
