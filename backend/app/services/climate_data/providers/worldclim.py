from app.models.schemas import ClimateRasterSample
from app.services.climate_data.providers.base import ClimateDataRequest, ClimateVariableRequest
from app.services.climate_data.providers.local_worldclim import LocalWorldClimProvider
from app.services.providers.feature_provider import FeatureValue


VARIABLE_MAP = {
    "future_monthly_tmax_c": "tmax",
    "future_monthly_tmin_c": "tmin",
    "future_monthly_precipitation_mm": "prec",
}


class WorldClimProvider:
    name = "worldclim"
    priority = 30

    def supports(self, variable: str) -> bool:
        return variable in VARIABLE_MAP

    def sample(self, request: ClimateVariableRequest) -> FeatureValue | None:
        raster_variable = VARIABLE_MAP.get(request.variable)

        if not raster_variable:
            return None

        sample = LocalWorldClimProvider().sample(
            ClimateDataRequest(
                latitude=request.latitude,
                longitude=request.longitude,
                year=request.year,
                month=request.month,
                scenario=request.scenario,
                variable=raster_variable,
                model=request.model,
                resolution=request.resolution,
            ),
        )

        if not sample:
            return None

        return sample_to_feature(request.variable, sample, self.name)

    def metadata(self) -> dict[str, object]:
        return {
            "provider": self.name,
            "dataset": "WorldClim CMIP6 downscaled monthly climatologies",
            "mode": "local_or_cloud_ready_geotiff",
            "variables": sorted(VARIABLE_MAP),
            "priority": self.priority,
        }


def sample_to_feature(
    feature_name: str,
    sample: ClimateRasterSample,
    provider_name: str,
) -> FeatureValue:
    return FeatureValue(
        name=feature_name,
        value=sample.sampled_value,
        unit=sample.unit or "unknown",
        dataset="worldclim_cmip6",
        provider=provider_name,
        retrieval_mode="local_worldclim_raster",
        confidence="high" if not sample.is_fallback else "low",
        fallback=sample.is_fallback,
        raw_source=sample.dataset_name,
        metadata={
            "grid_cell_id": sample.grid_cell_id,
            "model": sample.model,
            "scenario": sample.scenario,
            "period": sample.period,
            "month": sample.month,
            "source_path": sample.source_path,
            "dataset_resolution": sample.dataset_resolution,
            "cache_hit": sample.cache_hit,
        },
    )
