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
from app.services.climate_data.bengaluru_climate_store import (
    ENSEMBLE_DESCRIPTION,
    ENSEMBLE_MODEL_ALIASES,
    PixelClimateStat,
    get_bengaluru_climate_store,
)
from app.services.climate_data.loaders.worldclim_locator import period_for_year
from app.services.climate_data.ssp_resolution import (
    UnsupportedScenarioError,
    resolve_ssp_scenario,
)
from app.services.urban_grid import get_urban_grid, urban_grid_cache_info


WORLDCLIM_DATASET = "WorldClim v2.1 CMIP6 future climate"
WORLDCLIM_PROVIDER = "worldclim"
WORLDCLIM_NATIVE_RESOLUTION = "2.5 arc-minutes"
WORLDCLIM_RESOLUTION_KEY = "2.5m"
SUPPORTED_WORLDCLIM_VARIABLES = {
    "future_tmax_c": ("tmax", "degC"),
    "future_tmin_c": ("tmin", "degC"),
    "future_precipitation_mm": ("prec", "mm_per_month"),
}


@dataclass(frozen=True)
class UrbanClimateVariableLayer:
    feature_name: str
    variable: str
    unit: str
    model: str
    period: str
    is_ensemble: bool
    models_used: tuple[str, ...]
    source_path: str
    samples: dict[str, PixelClimateStat]


def get_urban_climate(
    *,
    location: str,
    year: int,
    scenario: str = "ssp245",
    model: str | None = None,
    warming_level: float | None = None,
    season: str | None = None,
    month: int | None = None,
    resolution: int | None = None,
    limit: int | None = None,
) -> UrbanClimateResponse:
    started = time.perf_counter()
    cached = cached_urban_climate(
        normalize_location(location),
        int(year),
        (scenario or "").strip(),
        (model or "").strip(),
        round(float(warming_level), 3) if warming_level is not None else None,
        normalize_season(season),
        int(month) if month is not None else None,
        resolution or 8,
        limit or 0,
    )
    return cached.model_copy(
        update={
            "location": location,
            "generation_time_ms": round((time.perf_counter() - started) * 1000, 2),
        },
    )


@lru_cache(maxsize=64)
def cached_urban_climate(
    normalized_location: str,
    year: int,
    requested_scenario: str,
    requested_model: str,
    warming_level: float | None,
    season: str,
    explicit_month: int | None,
    resolution: int,
    limit: int,
) -> UrbanClimateResponse:
    resolved_month = explicit_month if explicit_month is not None else month_for_season(season)
    if not 1 <= resolved_month <= 12:
        return UrbanClimateResponse(
            location=normalized_location,
            supported=False,
            year=year,
            scenario=requested_scenario or None,
            model=requested_model or None,
            season=season,
            month=resolved_month,
            warming_level=warming_level,
            cell_count=0,
            warnings=[f"Requested month {resolved_month} is outside the valid 1-12 range."],
            data_quality="unsupported_month",
            message="Month must be between 1 and 12.",
        )

    try:
        ssp = resolve_ssp_scenario(
            requested_scenario=requested_scenario or None,
            warming_level=warming_level,
        )
    except UnsupportedScenarioError as error:
        return UrbanClimateResponse(
            location=normalized_location,
            supported=False,
            year=year,
            scenario=requested_scenario,
            model=requested_model or None,
            season=season,
            month=resolved_month,
            warming_level=warming_level,
            cell_count=0,
            warnings=[str(error)],
            data_quality="unsupported_scenario",
            message=str(error),
        )

    try:
        period = period_for_year(year)
    except ValueError as error:
        return UrbanClimateResponse(
            location=normalized_location,
            supported=False,
            year=year,
            scenario=ssp.scenario,
            resolved_ssp=ssp.scenario,
            ssp_label=ssp.label,
            ssp_resolution_source=ssp.resolution_source,
            model=requested_model or None,
            season=season,
            month=resolved_month,
            warming_level=warming_level,
            cell_count=0,
            warnings=[str(error)],
            data_quality="unsupported_year",
            message="Urban climate exposure supports future years covered by available climate datasets (2021-2100).",
        )

    grid = get_urban_grid(normalized_location, resolution=resolution)
    if not grid.supported:
        return UrbanClimateResponse(
            location=normalized_location,
            supported=False,
            year=year,
            scenario=ssp.scenario,
            resolved_ssp=ssp.scenario,
            ssp_label=ssp.label,
            ssp_resolution_source=ssp.resolution_source,
            model=requested_model or None,
            season=season,
            month=resolved_month,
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
    layers, warnings, store_meta = sample_bengaluru_deployment_climate(
        cells=cells,
        scenario=ssp.scenario,
        period=period,
        month=resolved_month,
        model=requested_model or None,
    )

    cell_features = [
        build_cell_climate_features(
            cell=cell,
            layers=layers,
            year=year,
            scenario=ssp.scenario,
            requested_model=requested_model or None,
            period=period,
            month=resolved_month,
            h3_resolution=grid.resolution or resolution,
        )
        for cell in cells
    ]

    effective_model = requested_model or inferred_model(layers) or "ensemble_median"
    return UrbanClimateResponse(
        location=normalized_location,
        supported=True,
        year=year,
        scenario=ssp.scenario,
        resolved_ssp=ssp.scenario,
        ssp_label=ssp.label,
        ssp_resolution_source=ssp.resolution_source,
        model=effective_model,
        season=season,
        month=resolved_month,
        warming_level=warming_level,
        h3_resolution=grid.resolution,
        climate_native_resolution=WORLDCLIM_NATIVE_RESOLUTION,
        resolved_climate_period=period,
        climate_sampling_method="h3_centroid_nearest_native_pixel_from_deployment_asset",
        cell_count=len(cell_features),
        climate_source_summary=climate_source_summary(
            layers=layers,
            period=period,
            scenario=ssp.scenario,
            ssp_label=ssp.label,
            store_meta=store_meta,
        ),
        cell_features=cell_features,
        warnings=warnings + spatial_honesty_warnings(),
        data_quality=data_quality(layers),
        cache_metadata={
            "urban_grid_cache": urban_grid_cache_info(),
            "urban_climate_cache": urban_climate_cache_info(),
            "deployment_asset_backed": True,
            "bulk_sampling": True,
        },
        message=(
            "Bengaluru H3 future climate exposure served from the verified "
            "WorldClim v2.1 CMIP6 deployment asset. H3 cells are analytical "
            "join cells, not native climate-model pixels."
        ),
    )


def sample_bengaluru_deployment_climate(
    *,
    cells: list[UrbanGridCell],
    scenario: str,
    period: str,
    month: int,
    model: str | None,
) -> tuple[dict[str, UrbanClimateVariableLayer], list[str], dict[str, object]]:
    """Sample all climate variables from the verified Bengaluru deployment store.

    Fails closed (`ClimateDeploymentAssetIntegrityError`) if the deployment
    asset is missing or corrupt. Never falls back to raw rasters or demo grids.
    """
    store = get_bengaluru_climate_store()
    manifest = store.manifest
    asset_rel_path = (
        f"backend/data/deployment/bengaluru_climate/"
        f"{manifest.get('assets', {}).get('pixels', {}).get('filename', 'bengaluru_worldclim_cmip6_pixels_v1.parquet')}"
    )
    store_meta: dict[str, object] = {
        "schema_version": manifest.get("schema_version"),
        "deployment_asset_path": asset_rel_path,
        "available_models": list(store.available_models),
        "available_scenarios": list(store.available_scenarios),
        "available_periods": list(store.available_periods),
        "packaged_at_utc": manifest.get("packaged_at_utc"),
    }

    normalized_model = (model or "").strip()
    is_ensemble = normalized_model.lower() in ENSEMBLE_MODEL_ALIASES
    warnings: list[str] = []

    if not is_ensemble and normalized_model not in store.available_models:
        warnings.append(
            f"Requested climate model '{normalized_model}' is unavailable in the "
            f"Bengaluru deployment asset (available GCMs: {', '.join(store.available_models)}, "
            f"or 'ensemble_median'). Features are marked unavailable."
        )
        return {}, warnings, store_meta

    points = [
        (cell.h3_cell_id, cell.centroid_latitude, cell.centroid_longitude)
        for cell in cells
    ]
    raw_by_var = store.query_cells(
        cells=points,
        scenario=scenario,
        period=period,
        month=month,
        model=None if is_ensemble else normalized_model,
    )

    layers: dict[str, UrbanClimateVariableLayer] = {}
    for feature_name, (variable, unit) in SUPPORTED_WORLDCLIM_VARIABLES.items():
        samples = raw_by_var.get(variable, {})
        if not samples:
            warnings.append(
                f"WorldClim {variable} projection unavailable for {scenario}, "
                f"{period}, month {month}; {feature_name} is marked unavailable."
            )
            continue

        sample_any = next(iter(samples.values()))
        layers[feature_name] = UrbanClimateVariableLayer(
            feature_name=feature_name,
            variable=variable,
            unit=unit,
            model=sample_any.model,
            period=period,
            is_ensemble=sample_any.is_ensemble,
            models_used=sample_any.models_used,
            source_path=asset_rel_path,
            samples=samples,
        )

    return layers, warnings, store_meta


def build_cell_climate_features(
    *,
    cell: UrbanGridCell,
    layers: dict[str, UrbanClimateVariableLayer],
    year: int,
    scenario: str,
    requested_model: str | None,
    period: str,
    month: int,
    h3_resolution: int,
) -> UrbanClimateCellFeatures:
    tmax = climate_value(
        cell=cell,
        layer=layers.get("future_tmax_c"),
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
        layer=layers.get("future_tmin_c"),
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
        layer=layers.get("future_precipitation_mm"),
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
    layer: UrbanClimateVariableLayer | None,
    feature_name: str,
    year: int,
    scenario: str,
    requested_model: str | None,
    period: str,
    month: int,
    h3_resolution: int,
) -> UrbanClimateFeatureValue:
    if layer is None:
        return unavailable_climate_value(
            feature_name=feature_name,
            year=year,
            scenario=scenario,
            requested_model=requested_model,
            period=period,
            month=month,
            h3_resolution=h3_resolution,
            method=f"{feature_name} is unavailable for the requested scenario/model/period.",
        )

    sample = layer.samples.get(cell.h3_cell_id)
    if sample is None or sample.value is None:
        return unavailable_climate_value(
            feature_name=feature_name,
            year=year,
            scenario=scenario,
            requested_model=requested_model or layer.model,
            period=layer.period,
            month=month,
            h3_resolution=h3_resolution,
            method=f"No valid WorldClim pixel value at this H3 centroid for {feature_name}.",
        )

    grid_model_tag = sample.model
    return UrbanClimateFeatureValue(
        value=round(sample.value, 3),
        unit=layer.unit,
        provider=WORLDCLIM_PROVIDER,
        dataset=WORLDCLIM_DATASET,
        variable=layer.variable,
        scenario=scenario,
        model=sample.model,
        requested_year=year,
        resolved_climate_period=layer.period,
        climatological_period=layer.period,
        month=month,
        native_spatial_resolution=WORLDCLIM_NATIVE_RESOLUTION,
        h3_resolution=h3_resolution,
        grid_cell_id=(
            f"worldclim:{WORLDCLIM_RESOLUTION_KEY}:{grid_model_tag}:{scenario}:"
            f"{layer.period}:{layer.variable}:m{month}:r{sample.native_row}:c{sample.native_col}"
        ),
        source_path=layer.source_path,
        retrieval_mode="bengaluru_climate_deployment_asset",
        sampling_method="bulk_h3_centroid_sample",
        confidence="high",
        fallback=False,
        unavailable=False,
        is_ensemble=sample.is_ensemble,
        ensemble_median=round(sample.ensemble_median, 3) if sample.ensemble_median is not None else None,
        ensemble_mean=round(sample.ensemble_mean, 3) if sample.ensemble_mean is not None else None,
        ensemble_min=round(sample.ensemble_min, 3) if sample.ensemble_min is not None else None,
        ensemble_max=round(sample.ensemble_max, 3) if sample.ensemble_max is not None else None,
        gcm_count=sample.gcm_count,
        models_used=list(sample.models_used),
        ensemble_label=ENSEMBLE_DESCRIPTION if sample.is_ensemble else None,
        method=(
            "Three-GCM WorldClim CMIP6 subset ensemble median sampled at the H3 cell "
            "centroid from native 2.5 arc-minute pixels. H3 does not increase climate resolution."
            if sample.is_ensemble
            else "Value sampled from the native WorldClim CMIP6 climatology pixel at "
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
        is_ensemble=template.is_ensemble,
        gcm_count=template.gcm_count,
        models_used=list(template.models_used),
        ensemble_label=template.ensemble_label,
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
    *,
    layers: dict[str, UrbanClimateVariableLayer],
    period: str,
    scenario: str,
    ssp_label: str,
    store_meta: dict[str, object],
) -> dict[str, object]:
    is_ensemble = any(layer.is_ensemble for layer in layers.values())
    models_used = sorted(
        {m for layer in layers.values() for m in layer.models_used}
    )
    summary: dict[str, object] = {
        "provider": WORLDCLIM_PROVIDER if layers else None,
        "dataset": WORLDCLIM_DATASET if layers else None,
        "resolved_ssp": scenario,
        "ssp_label": ssp_label,
        "variables_sampled": sorted(layer.variable for layer in layers.values()),
        "features_sampled": sorted(layers),
        "models_used": models_used,
        "is_ensemble": is_ensemble,
        "gcm_count": len(models_used),
        "resolved_climate_period": period,
        "native_spatial_resolution": WORLDCLIM_NATIVE_RESOLUTION if layers else None,
        "sampling_method": "bulk_h3_centroid_sample" if layers else "unavailable",
        "deployment_asset": store_meta,
    }
    if is_ensemble:
        summary["ensemble_statistic"] = "median"
        summary["ensemble_note"] = ENSEMBLE_DESCRIPTION
    return summary


def data_quality(layers: dict[str, UrbanClimateVariableLayer]) -> str:
    if len(layers) == len(SUPPORTED_WORLDCLIM_VARIABLES):
        return "worldclim_future_climate_sampled"
    if layers:
        return "partial_worldclim_future_climate_sampled"
    return "climate_unavailable"


def inferred_model(layers: dict[str, UrbanClimateVariableLayer]) -> str | None:
    models = sorted({layer.model for layer in layers.values()})
    return models[0] if len(models) == 1 else None


def month_for_season(season: str | None) -> int:
    normalized = normalize_season(season)
    return {
        "spring": 4,
        "summer": 7,
        "monsoon": 8,
        "winter": 1,
    }.get(normalized, 7)


def normalize_season(season: str | None) -> str:
    return (season or "summer").strip().lower()


def normalize_location(location: str) -> str:
    return " ".join(location.strip().lower().replace(",", " ").split())


def spatial_honesty_warnings() -> list[str]:
    return [
        (
            "H3 cells are analytical join cells. Climate values are sampled from "
            "coarser native WorldClim 2.5 arc-minute (~4.5 km) rasters and repeat "
            "across nearby H3 r8 cells (~800 m)."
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
