from __future__ import annotations

import math
import os
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import lru_cache
from typing import Iterable

from app.models.schemas import (
    UrbanEnvironmentCellFeatures,
    UrbanEnvironmentResponse,
    UrbanFeatureValue,
    UrbanGridCell,
)
from app.services.environmental_data import (
    WORLD_COVER_CLASSES,
    copernicus_dem_tile,
    copernicus_dem_url,
    worldcover_local_path,
    worldcover_tile,
    worldcover_url,
)
from app.services.urban_grid import get_urban_grid, urban_grid_cache_info
from app.services.population_data import (
    PopulationCellEstimate,
    find_worldpop_bengaluru_raster,
    sample_worldpop_population_cells,
)


WORLD_COVER_DATASET = "ESA WorldCover 2021 v200"
WORLD_COVER_PROVIDER = "esa_worldcover_2021"
LAND_COVER_SAMPLE_COUNT = 7
ELEVATION_SAMPLE_COUNT = 7


@dataclass(frozen=True)
class RasterSample:
    cell_id: str
    value: float
    row: int
    column: int
    source: str


@dataclass(frozen=True)
class LandCoverStats:
    fractions: dict[str, float]
    dominant_class: str
    entropy: float
    sample_count: int
    source: str
    fallback: bool = False


@dataclass(frozen=True)
class ElevationStats:
    mean_m: float
    min_m: float
    max_m: float
    range_m: float
    terrain_variability_index: float
    sample_count: int
    source: str
    fallback: bool = False


class UrbanPopulationProvider:
    """Adapter seam for future GHSL/WorldPop population-per-cell sampling.

    v1 intentionally does not fabricate population density from city priors. If
    a real local population raster is not configured, each cell returns explicit
    unavailable FeatureValue objects so downstream vulnerability scoring can
    distinguish missing evidence from real low population.
    """

    provider_name = "urban_population_provider_v1"

    def get_cell_population_features(
        self,
        cells: list[UrbanGridCell],
    ) -> dict[str, dict[str, UrbanFeatureValue]]:
        estimates, warnings, source = sample_worldpop_population_cells(cells)
        self._last_warnings = warnings
        self._last_source = source

        if source is None:
            return {
                cell.h3_cell_id: {
                    "population_density_per_km2": unavailable_feature(
                        unit="people_per_km2",
                        provider=self.provider_name,
                        dataset=None,
                        retrieval_mode="unavailable",
                        sampling_method="not_sampled",
                        method=(
                            "No GHSL or WorldPop population raster is configured "
                            "for Bengaluru H3 cell sampling."
                        ),
                    ),
                    "estimated_population": unavailable_feature(
                        unit="people",
                        provider=self.provider_name,
                        dataset=None,
                        retrieval_mode="unavailable",
                        sampling_method="not_sampled",
                        method=(
                            "Estimated cell population requires a real population "
                            "count or density raster."
                        ),
                    ),
                }
                for cell in cells
            }

        return {
            cell.h3_cell_id: population_features_for_cell(estimates.get(cell.h3_cell_id))
            for cell in cells
        }

    def summary(self) -> dict[str, object]:
        source = getattr(self, "_last_source", None) or find_worldpop_bengaluru_raster()
        return {
            "provider": "worldpop",
            "publisher": "WorldPop, University of Southampton",
            "dataset": source.dataset if source else "WorldPop population count raster",
            "status": "available" if source else "unavailable",
            "source": str(source.path) if source else None,
            "reference_year": source.reference_year if source else 2020,
            "native_spatial_resolution": source.native_spatial_resolution if source else "approximately 100m",
            "value_semantics": source.value_semantics if source else "population_count_per_pixel",
            "aggregation_method": "zonal_sum_population_count_pixels_all_touched" if source else None,
            "confidence": "medium" if source else "none",
            "fallback": source is None,
            "note": (
                "WorldPop baseline population is aggregated to H3 cells when a "
                "Bengaluru/India raster is cached. Values are baseline exposure, "
                "not future population projections."
                if source
                else (
                    "Population schema is ready, but no real WorldPop/GHSL raster "
                    "is currently cached for H3 cells."
                )
            ),
        }


def population_features_for_cell(
    estimate: PopulationCellEstimate | None,
) -> dict[str, UrbanFeatureValue]:
    if estimate is None:
        return {
            "population_density_per_km2": unavailable_feature(
                unit="people_per_km2",
                provider="worldpop",
                dataset="WorldPop population count raster",
                retrieval_mode="source_available_no_cell_pixels",
                sampling_method="zonal_sum",
                method=(
                    "WorldPop raster is available, but no valid population pixels "
                    "were aggregated for this H3 cell."
                ),
            ),
            "estimated_population": unavailable_feature(
                unit="people",
                provider="worldpop",
                dataset="WorldPop population count raster",
                retrieval_mode="source_available_no_cell_pixels",
                sampling_method="zonal_sum",
                method=(
                    "WorldPop raster is available, but no valid population pixels "
                    "were aggregated for this H3 cell."
                ),
            ),
        }

    source = estimate.source
    common = {
        "publisher": source.publisher,
        "dataset": source.dataset,
        "reference_year": source.reference_year,
        "native_spatial_resolution": source.native_spatial_resolution,
        "retrieval_mode": "local_cached_raster",
        "sampling_method": "h3_polygon_zonal_aggregation",
        "aggregation_method": estimate.aggregation_method,
        "confidence": "medium",
        "fallback": False,
        "unavailable": False,
        "method": (
            "WorldPop stores baseline population count per pixel. The H3 value "
            "is the zonal sum of valid pixels inside the cell; density divides "
            "that count by the H3 cell area."
        ),
    }
    return {
        "population_density_per_km2": UrbanFeatureValue(
            value=estimate.population_density_per_km2,
            unit="people_per_km2",
            provider=source.provider,
            **common,
        ),
        "estimated_population": UrbanFeatureValue(
            value=estimate.estimated_population,
            unit="people",
            provider=source.provider,
            **common,
        ),
    }


def get_urban_environment(
    location: str,
    resolution: int | None = None,
    limit: int | None = None,
) -> UrbanEnvironmentResponse:
    started = time.perf_counter()
    cached = cached_urban_environment(
        normalize_location(location),
        resolution or 8,
        limit or 0,
    )
    return cached.model_copy(
        update={
            "location": location,
            "generation_time_ms": round((time.perf_counter() - started) * 1000, 2),
        },
    )


@lru_cache(maxsize=24)
def cached_urban_environment(
    normalized_location: str,
    resolution: int,
    limit: int,
) -> UrbanEnvironmentResponse:
    grid = get_urban_grid(normalized_location, resolution=resolution)

    if not grid.supported:
        return UrbanEnvironmentResponse(
            location=normalized_location,
            supported=False,
            h3_resolution=grid.resolution,
            cell_count=0,
            environment_source_summary={},
            population_source_summary=UrbanPopulationProvider().summary(),
            cell_features=[],
            warnings=[
                "Bengaluru environmental H3 mode is currently enabled only for the Bengaluru pilot.",
            ],
            data_quality="unsupported_city",
            cache_metadata={"urban_grid_cache": urban_grid_cache_info()},
            message=grid.message,
        )

    cells = grid.cells[:limit] if limit else grid.cells
    land_cover_by_cell, land_cover_warnings = sample_land_cover_for_cells(cells)
    elevation_by_cell, elevation_warnings = sample_elevation_for_cells(cells)
    population_provider = UrbanPopulationProvider()
    population_by_cell = population_provider.get_cell_population_features(cells)

    cell_features = [
        build_cell_features(
            cell=cell,
            land_cover=land_cover_by_cell.get(cell.h3_cell_id),
            elevation=elevation_by_cell.get(cell.h3_cell_id),
            population=population_by_cell.get(cell.h3_cell_id, {}),
        )
        for cell in cells
    ]
    warnings = land_cover_warnings + elevation_warnings
    population_available = any(
        feature.population_density_per_km2
        and not feature.population_density_per_km2.unavailable
        and feature.population_density_per_km2.value is not None
        for feature in cell_features
    )
    if not population_available:
        warnings.append("Population data is unavailable; no per-cell population values were fabricated.")
    elif getattr(population_provider, "_last_warnings", None):
        warnings.extend(population_provider._last_warnings)

    return UrbanEnvironmentResponse(
        location=normalized_location,
        supported=True,
        h3_resolution=grid.resolution,
        cell_count=len(cell_features),
        environment_source_summary=environment_summary(land_cover_by_cell, elevation_by_cell),
        population_source_summary=population_provider.summary(),
        cell_features=cell_features,
        warnings=warnings,
        data_quality=data_quality(
            land_cover_by_cell,
            elevation_by_cell,
            population_available=population_available,
        ),
        cache_metadata={
            "urban_grid_cache": urban_grid_cache_info(),
            "urban_environment_cache": urban_environment_cache_info(),
            "sampling_strategy": "deterministic_multi_point_area_proxy",
        },
        message=(
            "Bengaluru H3 environmental and population feature package generated "
            "for the high-resolution pilot."
        ),
    )


def build_cell_features(
    *,
    cell: UrbanGridCell,
    land_cover: LandCoverStats | None,
    elevation: ElevationStats | None,
    population: dict[str, UrbanFeatureValue],
) -> UrbanEnvironmentCellFeatures:
    green = land_cover.fractions.get("green", 0.0) if land_cover else None
    built = land_cover.fractions.get("built_up", 0.0) if land_cover else None
    water = land_cover.fractions.get("water", 0.0) if land_cover else None
    bare = land_cover.fractions.get("bare_land", 0.0) if land_cover else None

    return UrbanEnvironmentCellFeatures(
        h3_cell_id=cell.h3_cell_id,
        centroid_latitude=cell.centroid_latitude,
        centroid_longitude=cell.centroid_longitude,
        green_cover_fraction=land_cover_fraction_feature("green_cover_fraction", green, land_cover),
        built_up_fraction=land_cover_fraction_feature("built_up_fraction", built, land_cover),
        water_fraction=land_cover_fraction_feature("water_fraction", water, land_cover),
        bare_land_fraction=land_cover_fraction_feature("bare_land_fraction", bare, land_cover),
        dominant_land_cover=dominant_land_cover_feature(land_cover),
        land_cover_entropy=land_cover_entropy_feature(land_cover),
        mean_elevation_m=elevation_feature("mean_elevation_m", elevation.mean_m if elevation else None, elevation),
        min_elevation_m=elevation_feature("min_elevation_m", elevation.min_m if elevation else None, elevation),
        max_elevation_m=elevation_feature("max_elevation_m", elevation.max_m if elevation else None, elevation),
        elevation_range_m=elevation_feature(
            "elevation_range_m",
            elevation.range_m if elevation else None,
            elevation,
        ),
        terrain_variability_index=elevation_feature(
            "terrain_variability_index",
            elevation.terrain_variability_index if elevation else None,
            elevation,
            unit="normalized_0_1",
        ),
        population_density_per_km2=population.get("population_density_per_km2"),
        estimated_population=population.get("estimated_population"),
        imperviousness_proxy=derived_feature(
            value=built,
            name="imperviousness_proxy",
            features_used=["built_up_fraction"],
            method="imperviousness_proxy = built_up_fraction from ESA WorldCover sample mix",
            confidence="medium" if land_cover else "low",
            fallback=land_cover is None,
        ),
        green_buffer_score=derived_feature(
            value=green,
            name="green_buffer_score",
            features_used=["green_cover_fraction"],
            method="green_buffer_score = green_cover_fraction from sampled land-cover classes",
            confidence="medium" if land_cover else "low",
            fallback=land_cover is None,
        ),
        urban_heat_retention_proxy=derived_feature(
            value=urban_heat_retention(green, built, water),
            name="urban_heat_retention_proxy",
            features_used=["built_up_fraction", "green_cover_fraction", "water_fraction"],
            method=(
                "urban_heat_retention_proxy = built_up * 0.72 + "
                "(1 - green_cover) * 0.22 - water * 0.12"
            ),
            confidence="medium" if land_cover else "low",
            fallback=land_cover is None,
        ),
    )


def sample_land_cover_for_cells(
    cells: list[UrbanGridCell],
) -> tuple[dict[str, LandCoverStats], list[str]]:
    points_by_tile: dict[str, list[tuple[str, float, float]]] = defaultdict(list)
    for cell in cells:
        for longitude, latitude in deterministic_cell_sample_points(cell, LAND_COVER_SAMPLE_COUNT):
            points_by_tile[worldcover_tile(latitude, longitude)].append(
                (cell.h3_cell_id, longitude, latitude),
            )

    samples_by_cell: dict[str, list[float]] = defaultdict(list)
    source_by_cell: dict[str, str] = {}
    warnings: list[str] = []

    for tile, points in points_by_tile.items():
        source = resolve_worldcover_source(tile)
        if source is None:
            warnings.append(f"ESA WorldCover tile {tile} is unavailable for local H3 sampling.")
            continue

        for sample in sample_raster_points(source, points):
            samples_by_cell[sample.cell_id].append(sample.value)
            source_by_cell[sample.cell_id] = sample.source

    return {
        cell_id: build_land_cover_stats(values, source_by_cell.get(cell_id, "unknown"))
        for cell_id, values in samples_by_cell.items()
        if values
    }, warnings


def sample_elevation_for_cells(
    cells: list[UrbanGridCell],
) -> tuple[dict[str, ElevationStats], list[str]]:
    if os.getenv("REMOTE_ENVIRONMENTAL_FEATURES_ENABLED", "false").lower() not in {
        "1",
        "true",
        "yes",
    }:
        return {}, [
            "Elevation area sampling skipped; enable REMOTE_ENVIRONMENTAL_FEATURES_ENABLED for Copernicus DEM.",
        ]

    points_by_tile: dict[str, list[tuple[str, float, float]]] = defaultdict(list)
    for cell in cells:
        for longitude, latitude in deterministic_cell_sample_points(cell, ELEVATION_SAMPLE_COUNT):
            points_by_tile[copernicus_dem_tile(latitude, longitude)].append(
                (cell.h3_cell_id, longitude, latitude),
            )

    samples_by_cell: dict[str, list[float]] = defaultdict(list)
    source_by_cell: dict[str, str] = {}
    warnings: list[str] = []

    for tile, points in points_by_tile.items():
        source = copernicus_dem_url(tile)
        for sample in sample_raster_points(source, points):
            samples_by_cell[sample.cell_id].append(sample.value)
            source_by_cell[sample.cell_id] = sample.source

    if not samples_by_cell:
        warnings.append("Copernicus DEM area sampling unavailable; no terrain metrics fabricated.")

    return {
        cell_id: build_elevation_stats(values, source_by_cell.get(cell_id, "unknown"))
        for cell_id, values in samples_by_cell.items()
        if values
    }, warnings


def sample_raster_points(
    source: str,
    points: list[tuple[str, float, float]],
) -> list[RasterSample]:
    try:
        import rasterio
    except ImportError:
        return []

    env_options = {}
    if source.startswith(("http://", "https://")):
        env_options = {
            "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
            "GDAL_HTTP_CONNECTTIMEOUT": "10",
            "GDAL_HTTP_TIMEOUT": "60",
            "GDAL_HTTP_MAX_RETRY": "2",
            "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif",
        }

    try:
        with rasterio.Env(**env_options):
            with rasterio.open(source) as dataset:
                coordinates = [(longitude, latitude) for _, longitude, latitude in points]
                values = dataset.sample(coordinates, indexes=1, masked=True)
                samples = []
                for (cell_id, _longitude, _latitude), value in zip(points, values):
                    numeric_value = float(value[0])
                    if math.isnan(numeric_value):
                        continue
                    row, column = dataset.index(_longitude, _latitude)
                    samples.append(
                        RasterSample(
                            cell_id=cell_id,
                            value=numeric_value,
                            row=row,
                            column=column,
                            source=source,
                        ),
                    )
                return samples
    except (OSError, RuntimeError, ValueError):
        return []


def resolve_worldcover_source(tile: str) -> str | None:
    local_path = worldcover_local_path(tile)
    if local_path.exists():
        return str(local_path)

    if os.getenv("REMOTE_ENVIRONMENTAL_FEATURES_ENABLED", "false").lower() in {
        "1",
        "true",
        "yes",
    }:
        return worldcover_url(tile)

    return None


def build_land_cover_stats(values: list[float], source: str) -> LandCoverStats:
    class_names = [
        WORLD_COVER_CLASSES.get(int(round(value)), "unknown")
        for value in values
    ]
    counts = Counter(class_names)
    total = sum(counts.values()) or 1
    fractions = {
        "green": round(sum(counts[name] for name in green_classes()) / total, 4),
        "built_up": round(counts["built_up"] / total, 4),
        "water": round(sum(counts[name] for name in water_classes()) / total, 4),
        "bare_land": round(sum(counts[name] for name in bare_classes()) / total, 4),
    }

    return LandCoverStats(
        fractions=fractions,
        dominant_class=counts.most_common(1)[0][0],
        entropy=round(normalized_entropy(counts.values()), 4),
        sample_count=total,
        source=source,
    )


def build_elevation_stats(values: list[float], source: str) -> ElevationStats:
    mean = sum(values) / len(values)
    minimum = min(values)
    maximum = max(values)
    elevation_range = maximum - minimum

    return ElevationStats(
        mean_m=round(mean, 2),
        min_m=round(minimum, 2),
        max_m=round(maximum, 2),
        range_m=round(elevation_range, 2),
        terrain_variability_index=round(min(1.0, elevation_range / 120.0), 4),
        sample_count=len(values),
        source=source,
    )


def deterministic_cell_sample_points(
    cell: UrbanGridCell,
    sample_count: int,
) -> list[tuple[float, float]]:
    centroid = (cell.centroid_longitude, cell.centroid_latitude)
    open_polygon = cell.polygon[:-1] if cell.polygon and cell.polygon[0] == cell.polygon[-1] else cell.polygon
    points = [centroid]

    if not open_polygon:
        return points

    step = max(1, len(open_polygon) // max(1, sample_count - 1))
    for vertex in open_polygon[::step]:
        longitude = centroid[0] + (float(vertex[0]) - centroid[0]) * 0.58
        latitude = centroid[1] + (float(vertex[1]) - centroid[1]) * 0.58
        points.append((round(longitude, 7), round(latitude, 7)))
        if len(points) >= sample_count:
            break

    return points[:sample_count]


def land_cover_fraction_feature(
    name: str,
    value: float | None,
    stats: LandCoverStats | None,
) -> UrbanFeatureValue:
    if stats is None or value is None:
        return unavailable_feature(
            unit="fraction_0_1",
            provider=WORLD_COVER_PROVIDER,
            dataset=WORLD_COVER_DATASET,
            retrieval_mode="local_or_remote_raster_unavailable",
            sampling_method="deterministic_multi_point_area_proxy",
            method=f"{name} requires ESA WorldCover samples inside the H3 cell.",
        )

    return UrbanFeatureValue(
        value=round(value, 4),
        unit="fraction_0_1",
        provider=WORLD_COVER_PROVIDER,
        dataset=WORLD_COVER_DATASET,
        retrieval_mode="local_raster" if not stats.source.startswith("http") else "remote_cog",
        sampling_method=f"{stats.sample_count}_point_deterministic_h3_area_sample",
        confidence="medium",
        fallback=False,
        unavailable=False,
        method="Fraction of sampled points classified into this land-cover group.",
    )


def dominant_land_cover_feature(stats: LandCoverStats | None) -> UrbanFeatureValue:
    if stats is None:
        return unavailable_feature(
            unit="class_label",
            provider=WORLD_COVER_PROVIDER,
            dataset=WORLD_COVER_DATASET,
            retrieval_mode="local_or_remote_raster_unavailable",
            sampling_method="deterministic_multi_point_area_proxy",
            method="Dominant land cover requires ESA WorldCover samples.",
        )

    return UrbanFeatureValue(
        value=stats.dominant_class,
        unit="class_label",
        provider=WORLD_COVER_PROVIDER,
        dataset=WORLD_COVER_DATASET,
        retrieval_mode="local_raster" if not stats.source.startswith("http") else "remote_cog",
        sampling_method=f"{stats.sample_count}_point_deterministic_h3_area_sample",
        confidence="medium",
        fallback=False,
        unavailable=False,
        method="Most frequent ESA WorldCover class among deterministic H3 sample points.",
    )


def land_cover_entropy_feature(stats: LandCoverStats | None) -> UrbanFeatureValue:
    if stats is None:
        return unavailable_feature(
            unit="normalized_0_1",
            provider=WORLD_COVER_PROVIDER,
            dataset=WORLD_COVER_DATASET,
            retrieval_mode="local_or_remote_raster_unavailable",
            sampling_method="deterministic_multi_point_area_proxy",
            method="Land-cover entropy requires more than one land-cover sample.",
        )

    return UrbanFeatureValue(
        value=stats.entropy,
        unit="normalized_0_1",
        provider=WORLD_COVER_PROVIDER,
        dataset=WORLD_COVER_DATASET,
        retrieval_mode="local_raster" if not stats.source.startswith("http") else "remote_cog",
        sampling_method=f"{stats.sample_count}_point_deterministic_h3_area_sample",
        confidence="medium",
        fallback=False,
        unavailable=False,
        method="Normalized Shannon entropy of sampled ESA WorldCover class labels.",
    )


def elevation_feature(
    name: str,
    value: float | None,
    stats: ElevationStats | None,
    *,
    unit: str = "meters",
) -> UrbanFeatureValue:
    if stats is None or value is None:
        return unavailable_feature(
            unit=unit,
            provider="copernicus_dem_30m",
            dataset="Copernicus DEM GLO-30",
            retrieval_mode="remote_cog_unavailable",
            sampling_method="not_sampled",
            method=f"{name} requires Copernicus DEM sampling.",
        )

    return UrbanFeatureValue(
        value=round(value, 4),
        unit=unit,
        provider="copernicus_dem_30m",
        dataset="Copernicus DEM GLO-30",
        retrieval_mode="remote_cog",
        sampling_method=f"{stats.sample_count}_point_deterministic_h3_area_sample",
        confidence="medium",
        fallback=False,
        unavailable=False,
        method="Computed from multiple Copernicus DEM samples inside the H3 cell.",
    )


def derived_feature(
    *,
    value: float | None,
    name: str,
    features_used: list[str],
    method: str,
    confidence: str,
    fallback: bool,
) -> UrbanFeatureValue:
    if value is None:
        return unavailable_feature(
            unit="normalized_0_1",
            provider="future_cities_derived_urban_environment",
            dataset=None,
            retrieval_mode="derived_feature_unavailable",
            sampling_method="not_computed",
            features_used=features_used,
            method=f"{name} cannot be computed because source features are missing.",
        )

    return UrbanFeatureValue(
        value=round(clamp(value), 4),
        unit="normalized_0_1",
        provider="future_cities_derived_urban_environment",
        dataset=None,
        retrieval_mode="derived_from_environment_features",
        sampling_method="deterministic_formula",
        confidence=confidence,
        fallback=fallback,
        unavailable=False,
        features_used=features_used,
        method=method,
    )


def unavailable_feature(
    *,
    unit: str | None,
    provider: str,
    dataset: str | None,
    retrieval_mode: str,
    sampling_method: str,
    method: str,
    features_used: list[str] | None = None,
) -> UrbanFeatureValue:
    return UrbanFeatureValue(
        value=None,
        unit=unit,
        provider=provider,
        dataset=dataset,
        retrieval_mode=retrieval_mode,
        sampling_method=sampling_method,
        confidence="none",
        fallback=True,
        unavailable=True,
        features_used=features_used or [],
        method=method,
    )


def urban_heat_retention(
    green: float | None,
    built: float | None,
    water: float | None,
) -> float | None:
    if green is None or built is None or water is None:
        return None

    return clamp((built * 0.72) + ((1 - green) * 0.22) - (water * 0.12))


def environment_summary(
    land_cover_by_cell: dict[str, LandCoverStats],
    elevation_by_cell: dict[str, ElevationStats],
) -> dict[str, object]:
    return {
        "land_cover_provider": WORLD_COVER_PROVIDER,
        "land_cover_dataset": WORLD_COVER_DATASET,
        "land_cover_cells_sampled": len(land_cover_by_cell),
        "land_cover_sampling_method": "deterministic_multi_point_h3_area_proxy",
        "elevation_provider": "copernicus_dem_30m",
        "elevation_dataset": "Copernicus DEM GLO-30",
        "elevation_cells_sampled": len(elevation_by_cell),
        "elevation_sampling_method": (
            "deterministic_multi_point_h3_area_proxy"
            if elevation_by_cell
            else "unavailable_or_disabled"
        ),
    }


def data_quality(
    land_cover_by_cell: dict[str, LandCoverStats],
    elevation_by_cell: dict[str, ElevationStats],
    *,
    population_available: bool = False,
) -> str:
    pop_suffix = (
        "worldpop_2020_sampled"
        if population_available
        else "population_unavailable"
    )
    if land_cover_by_cell and elevation_by_cell:
        return f"land_cover_and_elevation_sampled_{pop_suffix}"
    if land_cover_by_cell:
        return f"land_cover_sampled_{pop_suffix}"
    return f"environment_unavailable_{pop_suffix}"


def green_classes() -> set[str]:
    return {
        "tree_cover",
        "shrubland",
        "grassland",
        "cropland",
        "herbaceous_wetland",
        "mangroves",
        "moss_lichen",
    }


def water_classes() -> set[str]:
    return {"permanent_water", "herbaceous_wetland", "mangroves"}


def bare_classes() -> set[str]:
    return {"bare_sparse_vegetation", "snow_ice"}


def normalized_entropy(counts: Iterable[int]) -> float:
    values = [count for count in counts if count > 0]
    total = sum(values)
    if total <= 0 or len(values) <= 1:
        return 0.0

    entropy = -sum((count / total) * math.log(count / total) for count in values)
    return entropy / math.log(len(values))


def clamp(value: float, minimum: float = 0.0, maximum: float = 1.0) -> float:
    return max(minimum, min(maximum, value))


def normalize_location(location: str) -> str:
    return " ".join(location.strip().lower().replace(",", " ").split())


def urban_environment_cache_info() -> dict[str, object]:
    cache_info = cached_urban_environment.cache_info()
    return {
        "hits": cache_info.hits,
        "misses": cache_info.misses,
        "maxsize": cache_info.maxsize,
        "currsize": cache_info.currsize,
    }
