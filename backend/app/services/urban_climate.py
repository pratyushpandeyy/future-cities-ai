from __future__ import annotations

import time
from dataclasses import dataclass
from functools import lru_cache

from app.models.schemas import (
    UrbanClimateCellFeatures,
    UrbanClimateFeatureValue,
    UrbanClimateResponse,
    UrbanGridCell,
)
from app.services.climate_data.climate_raster_service import normalize_worldclim_value
from app.services.climate_data.loaders.worldclim_locator import (
    find_worldclim_file,
    period_for_year,
)
from app.services.climate_data.processors.geotiff_sampler import (
    GeoTiffPointSample,
    sample_geotiff_points,
)
from app.services.urban_grid import get_urban_grid, urban_grid_cache_info


WORLDCLIM_DATASET = "WorldClim v2.1 CMIP6 future climate"
WORLDCLIM_PROVIDER = "worldclim"
WORLDCLIM_NATIVE_RESOLUTION = "2.5 arc-minutes"
WORLDCLIM_RESOLUTION_KEY = "2.5m"
SUPPORTED_WORLDCLIM_VARIABLES = {
    "future_tmax_c": "tmax",
    "future_tmin_c": "tmin",
    "future_precipitation_mm": "prec",
}


@dataclass(frozen=True)
class UrbanClimateRaster:
    feature_name: str
    variable: str
    model: str
    period: str
    source_path: str
    samples: dict[str, GeoTiffPointSample]


def get_urban_climate(
    *,
    location: str,
    year: int,
    scenario: str,
    model: str | None = None,
    warming_level: float | None = None,
    season: str | None = None,
    resolution: int | None = None,
    limit: int | None = None,
) -> UrbanClimateResponse:
    started = time.perf_counter()
    cached = cached_urban_climate(
        normalize_location(location),
        int(year),
        normalize_scenario(scenario),
        model or "",
        round(float(warming_level), 3) if warming_level is not None else None,
        normalize_season(season),
        resolution or 8,
        limit or 0,
    )
    return cached.model_copy(
        update={
            "location": location,
            "generation_time_ms": round((time.perf_counter() - started) * 1000, 2),
        },
    )


@lru_cache(maxsize=48)
def cached_urban_climate(
    normalized_location: str,
    year: int,
    scenario: str,
    model: str,
    warming_level: float | None,
    season: str,
    resolution: int,
    limit: int,
) -> UrbanClimateResponse:
    try:
        period = period_for_year(year)
    except ValueError as error:
        return UrbanClimateResponse(
            location=normalized_location,
            supported=False,
            year=year,
            scenario=scenario,
            model=model or None,
            season=season,
            warming_level=warming_level,
            cell_count=0,
            warnings=[str(error)],
            data_quality="unsupported_year",
            message="Urban climate exposure supports future years covered by available climate datasets.",
        )

    grid = get_urban_grid(normalized_location, resolution=resolution)
    if not grid.supported:
        return UrbanClimateResponse(
            location=normalized_location,
            supported=False,
            year=year,
            scenario=scenario,
            model=model or None,
            season=season,
            month=month_for_season(season),
            warming_level=warming_level,
            h3_resolution=grid.resolution,
            resolved_climate_period=period,
            cell_count=0,
            warnings=[
                "Bengaluru H3 climate exposure mode is currently enabled only for the Bengaluru pilot.",
            ],
            data_quality="unsupported_city",
            cache_metadata={"urban_grid_cache": urban_grid_cache_info()},
            message=grid.message,
        )

    cells = grid.cells[:limit] if limit else grid.cells
    month = month_for_season(season)
    rasters, warnings = bulk_sample_worldclim(
        cells=cells,
        year=year,
        scenario=scenario,
        model=model or None,
        month=month,
    )
    cell_features = [
        build_cell_climate_features(
            cell=cell,
            rasters=rasters,
            year=year,
            scenario=scenario,
            requested_model=model or None,
            period=period,
            month=month,
            h3_resolution=grid.resolution or resolution,
        )
        for cell in cells
    ]

    return UrbanClimateResponse(
        location=normalized_location,
        supported=True,
        year=year,
        scenario=scenario,
        model=model or inferred_model(rasters),
        season=season,
        month=month,
        warming_level=warming_level,
        h3_resolution=grid.resolution,
        climate_native_resolution=WORLDCLIM_NATIVE_RESOLUTION,
        resolved_climate_period=period,
        climate_sampling_method="h3_centroid_bulk_sample_from_native_climate_raster",
        cell_count=len(cell_features),
        climate_source_summary=climate_source_summary(rasters, period),
        cell_features=cell_features,
        warnings=warnings + spatial_honesty_warnings(),
        data_quality=data_quality(rasters),
        cache_metadata={
            "urban_grid_cache": urban_grid_cache_info(),
            "urban_climate_cache": urban_climate_cache_info(),
            "bulk_sampling": True,
        },
        message=(
            "Bengaluru H3 future climate exposure generated from native climate "
            "raster samples. H3 cells are analytical join cells, not native "
            "climate-model pixels."
        ),
    )


def bulk_sample_worldclim(
    *,
    cells: list[UrbanGridCell],
    year: int,
    scenario: str,
    model: str | None,
    month: int,
) -> tuple[dict[str, UrbanClimateRaster], list[str]]:
    rasters: dict[str, UrbanClimateRaster] = {}
    warnings: list[str] = []
    points = [
        (cell.h3_cell_id, cell.centroid_latitude, cell.centroid_longitude)
        for cell in cells
    ]

    for feature_name, variable in SUPPORTED_WORLDCLIM_VARIABLES.items():
        located = find_worldclim_file(
            year=year,
            scenario=scenario,
            variable=variable,
            model=model,
            resolution=WORLDCLIM_RESOLUTION_KEY,
        )

        if not located:
            warnings.append(
                f"WorldClim {variable} raster unavailable for {scenario}, {year}; "
                f"{feature_name} is marked unavailable.",
            )
            continue

        path, resolved_model, period = located
        samples = sample_geotiff_points(path, points, band=month)
        if not samples:
            warnings.append(
                f"WorldClim {variable} raster was found but produced no Bengaluru cell samples.",
            )
            continue

        rasters[feature_name] = UrbanClimateRaster(
            feature_name=feature_name,
            variable=variable,
            model=resolved_model,
            period=period,
            source_path=str(path),
            samples=samples,
        )

    return rasters, warnings


def build_cell_climate_features(
    *,
    cell: UrbanGridCell,
    rasters: dict[str, UrbanClimateRaster],
    year: int,
    scenario: str,
    requested_model: str | None,
    period: str,
    month: int,
    h3_resolution: int,
) -> UrbanClimateCellFeatures:
    tmax = climate_value(
        cell=cell,
        raster=rasters.get("future_tmax_c"),
        feature_name="future_tmax_c",
        year=year,
        scenario=scenario,
        requested_model=requested_model,
        period=period,
        month=month,
        h3_resolution=h3_resolution,
    )
    tmin = climate_value(
        cell=cell,
        raster=rasters.get("future_tmin_c"),
        feature_name="future_tmin_c",
        year=year,
        scenario=scenario,
        requested_model=requested_model,
        period=period,
        month=month,
        h3_resolution=h3_resolution,
    )
    precipitation = climate_value(
        cell=cell,
        raster=rasters.get("future_precipitation_mm"),
        feature_name="future_precipitation_mm",
        year=year,
        scenario=scenario,
        requested_model=requested_model,
        period=period,
        month=month,
        h3_resolution=h3_resolution,
    )

    return UrbanClimateCellFeatures(
        h3_cell_id=cell.h3_cell_id,
        centroid_latitude=cell.centroid_latitude,
        centroid_longitude=cell.centroid_longitude,
        future_tmax_c=tmax,
        future_tmin_c=tmin,
        future_precipitation_mm=precipitation,
        daytime_heat_exposure=derived_exposure(
            name="daytime_heat_exposure",
            value=normalize_range(value_or_none(tmax), 28.0, 44.0),
            unit="normalized_0_1",
            features_used=["future_tmax_c"],
            method="daytime_heat_exposure = normalize(future_tmax_c, 28C, 44C)",
            template=tmax,
        ),
        nighttime_heat_exposure=derived_exposure(
            name="nighttime_heat_exposure",
            value=normalize_range(value_or_none(tmin), 20.0, 32.0),
            unit="normalized_0_1",
            features_used=["future_tmin_c"],
            method="nighttime_heat_exposure = normalize(future_tmin_c, 20C, 32C)",
            template=tmin,
        ),
        thermal_range=derived_exposure(
            name="thermal_range",
            value=thermal_range_value(tmax, tmin),
            unit="degC",
            features_used=["future_tmax_c", "future_tmin_c"],
            method="thermal_range = future_tmax_c - future_tmin_c",
            template=tmax if not tmax.unavailable else tmin,
        ),
        precipitation_exposure=derived_exposure(
            name="precipitation_exposure",
            value=normalize_range(value_or_none(precipitation), 50.0, 420.0),
            unit="normalized_0_1",
            features_used=["future_precipitation_mm"],
            method="precipitation_exposure = normalize(future_precipitation_mm, 50mm, 420mm)",
            template=precipitation,
        ),
        precipitation_change_pct=unavailable_climate_value(
            feature_name="precipitation_change_pct",
            year=year,
            scenario=scenario,
            requested_model=requested_model,
            period=period,
            month=month,
            h3_resolution=h3_resolution,
            method=(
                "Unavailable because no historical/reference precipitation "
                "baseline was sampled for this H3 cell."
            ),
        ),
    )


def climate_value(
    *,
    cell: UrbanGridCell,
    raster: UrbanClimateRaster | None,
    feature_name: str,
    year: int,
    scenario: str,
    requested_model: str | None,
    period: str,
    month: int,
    h3_resolution: int,
) -> UrbanClimateFeatureValue:
    if raster is None:
        return unavailable_climate_value(
            feature_name=feature_name,
            year=year,
            scenario=scenario,
            requested_model=requested_model,
            period=period,
            month=month,
            h3_resolution=h3_resolution,
            method=f"{feature_name} requires a matching WorldClim future raster.",
        )

    sample = raster.samples.get(cell.h3_cell_id)
    if sample is None:
        return unavailable_climate_value(
            feature_name=feature_name,
            year=year,
            scenario=scenario,
            requested_model=requested_model or raster.model,
            period=raster.period,
            month=month,
            h3_resolution=h3_resolution,
            method=f"No raster value was returned at this H3 centroid for {feature_name}.",
        )

    value, unit = normalize_worldclim_value(sample.value, raster.variable)

    return UrbanClimateFeatureValue(
        value=round(value, 3),
        unit=unit,
        provider=WORLDCLIM_PROVIDER,
        dataset=WORLDCLIM_DATASET,
        variable=raster.variable,
        scenario=scenario,
        model=raster.model,
        requested_year=year,
        resolved_climate_period=raster.period,
        climatological_period=raster.period,
        month=month,
        native_spatial_resolution=WORLDCLIM_NATIVE_RESOLUTION,
        h3_resolution=h3_resolution,
        grid_cell_id=(
            f"worldclim:{WORLDCLIM_RESOLUTION_KEY}:{raster.model}:{scenario}:"
            f"{raster.period}:{raster.variable}:m{month}:r{sample.row}:c{sample.column}"
        ),
        source_path=raster.source_path,
        retrieval_mode="local_worldclim_raster",
        sampling_method="bulk_h3_centroid_sample",
        confidence="high",
        fallback=False,
        unavailable=False,
        method=(
            "Value sampled from the native WorldClim CMIP6 climatology raster at "
            "the H3 cell centroid. H3 does not increase climate data resolution."
        ),
    )


def derived_exposure(
    *,
    name: str,
    value: float | None,
    unit: str,
    features_used: list[str],
    method: str,
    template: UrbanClimateFeatureValue,
) -> UrbanClimateFeatureValue:
    if value is None or template.unavailable:
        return unavailable_climate_value(
            feature_name=name,
            year=template.requested_year,
            scenario=template.scenario or "unknown",
            requested_model=template.model,
            period=template.resolved_climate_period,
            month=template.month,
            h3_resolution=template.h3_resolution,
            features_used=features_used,
            method=f"{name} cannot be derived because required source features are unavailable.",
        )

    return UrbanClimateFeatureValue(
        value=round(value, 4),
        unit=unit,
        provider="future_cities_derived_climate_exposure",
        dataset=template.dataset,
        variable=name,
        scenario=template.scenario,
        model=template.model,
        requested_year=template.requested_year,
        resolved_climate_period=template.resolved_climate_period,
        climatological_period=template.climatological_period,
        month=template.month,
        native_spatial_resolution=template.native_spatial_resolution,
        h3_resolution=template.h3_resolution,
        grid_cell_id=template.grid_cell_id,
        source_path=template.source_path,
        retrieval_mode="derived_from_provider_backed_climate_features",
        sampling_method="deterministic_formula",
        confidence=template.confidence,
        fallback=template.fallback,
        unavailable=False,
        features_used=features_used,
        method=method,
    )


def unavailable_climate_value(
    *,
    feature_name: str,
    year: int,
    scenario: str,
    requested_model: str | None,
    period: str | None,
    month: int | None,
    h3_resolution: int,
    method: str,
    features_used: list[str] | None = None,
) -> UrbanClimateFeatureValue:
    return UrbanClimateFeatureValue(
        value=None,
        unit=None,
        provider="climate_provider",
        dataset=None,
        variable=feature_name,
        scenario=scenario,
        model=requested_model,
        requested_year=year,
        resolved_climate_period=period,
        climatological_period=period,
        month=month,
        native_spatial_resolution=None,
        h3_resolution=h3_resolution,
        retrieval_mode="unavailable",
        sampling_method="not_sampled",
        confidence="none",
        fallback=True,
        unavailable=True,
        features_used=features_used or [],
        method=method,
    )


def value_or_none(feature: UrbanClimateFeatureValue | None) -> float | None:
    if feature is None or feature.unavailable or feature.value is None:
        return None
    return float(feature.value)


def thermal_range_value(
    tmax: UrbanClimateFeatureValue,
    tmin: UrbanClimateFeatureValue,
) -> float | None:
    maximum = value_or_none(tmax)
    minimum = value_or_none(tmin)
    if maximum is None or minimum is None:
        return None
    return round(maximum - minimum, 3)


def normalize_range(value: float | None, low: float, high: float) -> float | None:
    if value is None:
        return None
    return max(0.0, min(1.0, (float(value) - low) / (high - low)))


def climate_source_summary(
    rasters: dict[str, UrbanClimateRaster],
    period: str,
) -> dict[str, object]:
    return {
        "provider": WORLDCLIM_PROVIDER if rasters else None,
        "dataset": WORLDCLIM_DATASET if rasters else None,
        "variables_sampled": sorted(raster.variable for raster in rasters.values()),
        "features_sampled": sorted(rasters),
        "models_used": sorted({raster.model for raster in rasters.values()}),
        "resolved_climate_period": period,
        "native_spatial_resolution": WORLDCLIM_NATIVE_RESOLUTION if rasters else None,
        "sampling_method": "bulk_h3_centroid_sample" if rasters else "unavailable",
    }


def data_quality(rasters: dict[str, UrbanClimateRaster]) -> str:
    if len(rasters) == len(SUPPORTED_WORLDCLIM_VARIABLES):
        return "worldclim_future_climate_sampled"
    if rasters:
        return "partial_worldclim_future_climate_sampled"
    return "climate_unavailable"


def inferred_model(rasters: dict[str, UrbanClimateRaster]) -> str | None:
    models = sorted({raster.model for raster in rasters.values()})
    return models[0] if len(models) == 1 else None


def month_for_season(season: str | None) -> int:
    normalized = normalize_season(season)
    return {
        "spring": 4,
        "summer": 7,
        "monsoon": 8,
        "winter": 1,
    }.get(normalized, 7)


def normalize_scenario(scenario: str) -> str:
    normalized = scenario.strip().lower().replace("-", "")
    if normalized in {"ssp126", "ssp245", "ssp370", "ssp585"}:
        return normalized
    return "ssp245"


def normalize_season(season: str | None) -> str:
    return (season or "summer").strip().lower()


def normalize_location(location: str) -> str:
    return " ".join(location.strip().lower().replace(",", " ").split())


def spatial_honesty_warnings() -> list[str]:
    return [
        (
            "H3 cells are analytical join cells. Climate values are sampled from "
            "coarser native climate rasters and may repeat across nearby H3 cells."
        ),
        (
            "WorldClim future data is a 20-year climatology; requested years are "
            "mapped to periods such as 2041-2060, not exact annual measurements."
        ),
    ]


def urban_climate_cache_info() -> dict[str, object]:
    cache_info = cached_urban_climate.cache_info()
    return {
        "hits": cache_info.hits,
        "misses": cache_info.misses,
        "maxsize": cache_info.maxsize,
        "currsize": cache_info.currsize,
    }
