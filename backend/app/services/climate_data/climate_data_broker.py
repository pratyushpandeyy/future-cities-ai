import os

from app.models.schemas import (
    ClimateDataBrokerStatus,
    ClimateProviderStatus,
    ClimateRasterSample,
)
from app.services.climate_data.climate_raster_service import (
    sample_demo_grid,
    unavailable_raster_sample,
)
from app.services.climate_data.broker import ClimateDataBroker as CloudFirstClimateDataBroker
from app.services.climate_data.providers.base import ClimateDataRequest
from app.services.climate_data.providers.local_worldclim import (
    LocalWorldClimProvider,
)
from app.services.climate_data.providers.nasa_nex_cog import (
    NasaNexCogProvider,
)
from app.services.climate_data.sample_cache import ClimateSampleCache


PROVIDERS = {
    "local_worldclim": LocalWorldClimProvider,
    "nasa_nex_cog": NasaNexCogProvider,
}
DEFAULT_PROVIDER_ORDER = ("local_worldclim", "nasa_nex_cog")


class ClimateDataBroker:
    def __init__(
        self,
        *,
        provider_order: tuple[str, ...] | None = None,
        cache: ClimateSampleCache | None = None,
    ) -> None:
        self.provider_order = provider_order or configured_provider_order()
        self.cache = cache or ClimateSampleCache()

    def sample(
        self,
        request: ClimateDataRequest,
        *,
        allow_demo_fallback: bool = False,
    ) -> ClimateRasterSample | None:
        cache_scope = ",".join(self.provider_order)
        cached = self.cache.get(request, scope=cache_scope)

        if cached:
            return cached

        for provider_name in self.provider_order:
            provider_class = PROVIDERS.get(provider_name)

            if not provider_class:
                continue

            sample = provider_class().sample(request)

            if sample:
                enriched = sample.model_copy(
                    update={
                        "provider": provider_name,
                        "cache_hit": False,
                    },
                )
                self.cache.put(
                    request,
                    enriched,
                    scope=cache_scope,
                )
                return enriched

        if not allow_demo_fallback:
            return unavailable_raster_sample(
                layer_type=request.variable,
                variable=request.variable,
                scenario=request.scenario,
                model=request.model,
                year=request.year,
                month=request.month,
                resolution=request.resolution,
                reason=(
                    f"No configured climate provider ({', '.join(self.provider_order)}) "
                    f"returned real data for scenario='{request.scenario}', "
                    f"variable='{request.variable}', model='{request.model or 'auto'}', "
                    f"year={request.year}, month={request.month}. "
                    "Synthetic demo fallback is disabled unless explicitly requested."
                ),
            )

        fallback = sample_demo_grid(
            request.latitude,
            request.longitude,
            "heat_stress",
        )

        if not fallback:
            return None

        return fallback.model_copy(
            update={
                "provider": "demo_grid",
                "is_synthetic_demo": True,
                "cache_hit": False,
            },
        )


def configured_provider_order() -> tuple[str, ...]:
    configured = os.getenv(
        "CLIMATE_DATA_PROVIDER_ORDER",
        ",".join(DEFAULT_PROVIDER_ORDER),
    )
    return tuple(
        provider.strip()
        for provider in configured.split(",")
        if provider.strip()
    )


def sample_climate_data(
    *,
    latitude: float,
    longitude: float,
    year: int,
    month: int,
    scenario: str,
    variable: str,
    model: str | None = None,
    resolution: str = "2.5m",
    allow_demo_fallback: bool = False,
) -> ClimateRasterSample | None:
    return ClimateDataBroker().sample(
        ClimateDataRequest(
            latitude=latitude,
            longitude=longitude,
            year=year,
            month=month,
            scenario=scenario,
            variable=variable,
            model=model,
            resolution=resolution,
        ),
        allow_demo_fallback=allow_demo_fallback,
    )


def climate_data_broker_status() -> ClimateDataBrokerStatus:
    broker = ClimateDataBroker()
    cloud_broker = CloudFirstClimateDataBroker()
    cache_directory = broker.cache.cache_dir
    cache_entry_count = (
        sum(1 for _ in cache_directory.glob("*.json"))
        if cache_directory.exists()
        else 0
    )

    return ClimateDataBrokerStatus(
        provider_order=list(broker.provider_order),
        cache_directory=str(cache_directory),
        cache_entry_count=cache_entry_count,
        providers=[
            ClimateProviderStatus(
                name="local_worldclim",
                kind="local_geotiff",
                enabled="local_worldclim" in broker.provider_order,
                description=(
                    "Downloaded WorldClim CMIP6 20-year monthly climatologies"
                ),
            ),
            ClimateProviderStatus(
                name="nasa_nex_cog",
                kind="remote_cloud_optimized_geotiff",
                enabled="nasa_nex_cog" in broker.provider_order,
                description=(
                    "Public NASA NEX-GDDP-CMIP6 monthly ensemble median COGs"
                ),
            ),
            *[
                ClimateProviderStatus(
                    name=str(provider_metadata["provider"]),
                    kind=str(provider_metadata["mode"]),
                    enabled=True,
                    description=str(provider_metadata["dataset"]),
                )
                for provider_metadata in cloud_broker.metadata()["providers"]
            ],
        ],
    )
