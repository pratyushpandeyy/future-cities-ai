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
WORLD_COVER_PUBLISHER = "European Space Agency (ESA)"
WORLD_COVER_REFERENCE_YEAR = 2021
WORLD_COVER_NATIVE_RESOLUTION = "10m"
WORLD_COVER_NODATA_VALUE = 0
MIN_LAND_COVER_VALID_PIXEL_FRACTION = 0.50
ZONAL_STRIP_HEIGHT_PX = 1024
LAND_COVER_SAMPLE_COUNT = 7
ELEVATION_SAMPLE_COUNT = 7

PRIMARY_LAND_COVER_KEYS: tuple[str, ...] = (
    "tree_cover",
    "built_up",
    "cropland",
    "grassland",
    "bare_land",
    "water",
    "other_land_cover",
)

# Official ESA WorldCover 2021 v200 class-code -> primary 7-category mapping.
# Known non-primary ESA classes (20 shrubland, 70 snow_ice, 90 herbaceous_wetland,
# 95 mangroves, 100 moss_lichen) map to "other_land_cover" (never called "unknown")
# while also remaining preserved in worldcover_class_fractions and shrubland_fraction.
WORLD_COVER_TO_PRIMARY_KEY: dict[int, str] = {
    10: "tree_cover",
    20: "other_land_cover",
    30: "grassland",
    40: "cropland",
    50: "built_up",
    60: "bare_land",
    70: "other_land_cover",
    80: "water",
    90: "other_land_cover",
    95: "other_land_cover",
    100: "other_land_cover",
}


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
    unavailable: bool = False
    class_fractions: dict[str, float] | None = None
    total_pixel_count: int | None = None
    valid_pixel_count: int | None = None
    valid_pixel_fraction: float | None = None
    sampling_method: str = "h3_polygon_zonal_pixel_aggregation"
    aggregation_method: str = "h3_polygon_zonal_pixel_histogram"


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
            "sampling_strategy": "h3_polygon_zonal_pixel_aggregation",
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
    lc_available = land_cover is not None and not land_cover.unavailable
    fracs = land_cover.fractions if lc_available and land_cover else {}

    tree = fracs.get("tree_cover") if lc_available else None
    built = fracs.get("built_up") if lc_available else None
    crop = fracs.get("cropland") if lc_available else None
    grass = fracs.get("grassland") if lc_available else None
    bare = fracs.get("bare_land") if lc_available else None
    water = fracs.get("water") if lc_available else None
    other_lc = fracs.get("other_land_cover") if lc_available else None
    shrub = fracs.get("shrubland") if lc_available else None
    green = fracs.get("green") if lc_available else None

    canopy_cooling_veg, veg_features_used, veg_method = resolve_canopy_cooling_fraction(fracs) if lc_available else (None, ["tree_cover_fraction"], "tree_cover_fraction unavailable")
    lc_confidence = land_cover_confidence(land_cover) if lc_available else "low"

    return UrbanEnvironmentCellFeatures(
        h3_cell_id=cell.h3_cell_id,
        centroid_latitude=cell.centroid_latitude,
        centroid_longitude=cell.centroid_longitude,
        tree_cover_fraction=land_cover_fraction_feature("tree_cover_fraction", tree, land_cover),
        built_up_fraction=land_cover_fraction_feature("built_up_fraction", built, land_cover),
        cropland_fraction=land_cover_fraction_feature("cropland_fraction", crop, land_cover),
        grassland_fraction=land_cover_fraction_feature("grassland_fraction", grass, land_cover),
        bare_land_fraction=land_cover_fraction_feature("bare_land_fraction", bare, land_cover),
        water_fraction=land_cover_fraction_feature("water_fraction", water, land_cover),
        other_land_cover_fraction=land_cover_fraction_feature(
            "other_land_cover_fraction",
            other_lc,
            land_cover,
        ),
        shrubland_fraction=land_cover_fraction_feature("shrubland_fraction", shrub, land_cover),
        green_cover_fraction=land_cover_fraction_feature("green_cover_fraction", green, land_cover),
        worldcover_class_fractions=(
            dict(land_cover.class_fractions)
            if lc_available and land_cover and land_cover.class_fractions is not None
            else None
        ),
        land_cover_total_pixel_count=land_cover.total_pixel_count if land_cover else None,
        land_cover_valid_pixel_count=land_cover.valid_pixel_count if land_cover else None,
        land_cover_valid_pixel_fraction=land_cover.valid_pixel_fraction if land_cover else None,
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
            method="imperviousness_proxy = built_up_fraction from zonal ESA WorldCover pixel histogram",
            confidence=lc_confidence,
            fallback=not lc_available,
        ),
        green_buffer_score=derived_feature(
            value=canopy_cooling_veg,
            name="green_buffer_score",
            features_used=veg_features_used,
            method=f"green_buffer_score = {veg_method}",
            confidence=lc_confidence,
            fallback=not lc_available,
        ),
        urban_heat_retention_proxy=derived_feature(
            value=urban_heat_retention(canopy_cooling_veg, built, water),
            name="urban_heat_retention_proxy",
            features_used=["built_up_fraction", *veg_features_used, "water_fraction"],
            method=(
                f"urban_heat_retention_proxy = built_up * 0.72 + "
                f"(1 - ({veg_method})) * 0.22 - water * 0.12"
            ),
            confidence=lc_confidence,
            fallback=not lc_available,
        ),
    )


def resolve_canopy_cooling_fraction(
    fractions: dict[str, float],
) -> tuple[float | None, list[str], str]:
    tree = fractions.get("tree_cover")
    if tree is not None:
        grass = fractions.get("grassland", 0.0)
        shrub = fractions.get("shrubland", 0.0)
        crop = fractions.get("cropland", 0.0)
        effective = clamp(tree + 0.30 * grass + 0.25 * shrub + 0.15 * crop)
        return (
            effective,
            [
                "tree_cover_fraction",
                "grassland_fraction",
                "shrubland_fraction",
                "cropland_fraction",
            ],
            "clamp(tree_cover + 0.30*grassland + 0.25*shrubland + 0.15*cropland)",
        )

    green = fractions.get("green")
    return green, ["green_cover_fraction"], "green_cover_fraction"


def land_cover_confidence(stats: LandCoverStats | None) -> str:
    if stats is None or stats.unavailable:
        return "none"
    if stats.valid_pixel_fraction is not None and stats.valid_pixel_fraction >= 0.95 and not stats.source.startswith("http"):
        return "high"
    return "medium"


def sample_land_cover_for_cells(
    cells: list[UrbanGridCell],
) -> tuple[dict[str, LandCoverStats], list[str]]:
    if not cells:
        return {}, []

    configured_override = (os.getenv("WORLDCOVER_BENGALURU_RASTER_PATH") or "").strip()
    if configured_override:
        if not os.path.isfile(configured_override):
            return {}, [
                f"Configured WORLDCOVER_BENGALURU_RASTER_PATH {configured_override} does not exist.",
            ]
        return aggregate_worldcover_sources_for_cells(
            cells=cells,
            cells_by_source={configured_override: list(cells)},
            warnings=[],
        )

    cells_by_tile: dict[str, list[UrbanGridCell]] = defaultdict(list)
    for cell in cells:
        for tile in worldcover_tiles_for_cell(cell):
            cells_by_tile[tile].append(cell)

    cells_by_source: dict[str, list[UrbanGridCell]] = defaultdict(list)
    warnings: list[str] = []
    for tile, tile_cells in sorted(cells_by_tile.items()):
        source = resolve_worldcover_source(tile)
        if source is None:
            warnings.append(f"ESA WorldCover tile {tile} is unavailable for local H3 sampling.")
            continue
        cells_by_source[source].extend(tile_cells)

    if not cells_by_source:
        return {}, warnings

    return aggregate_worldcover_sources_for_cells(
        cells=cells,
        cells_by_source=cells_by_source,
        warnings=warnings,
    )


def worldcover_tiles_for_cell(cell: UrbanGridCell) -> list[str]:
    if not cell.polygon:
        return [worldcover_tile(cell.centroid_latitude, cell.centroid_longitude)]

    lons = [float(pt[0]) for pt in cell.polygon]
    lats = [float(pt[1]) for pt in cell.polygon]
    min_lat_bucket = math.floor(min(lats) / 3.0) * 3
    max_lat_bucket = math.floor(max(lats) / 3.0) * 3
    min_lon_bucket = math.floor(min(lons) / 3.0) * 3
    max_lon_bucket = math.floor(max(lons) / 3.0) * 3

    tiles: list[str] = []
    for lat_b in range(min_lat_bucket, max_lat_bucket + 1, 3):
        for lon_b in range(min_lon_bucket, max_lon_bucket + 1, 3):
            tile = worldcover_tile(lat_b + 0.5, lon_b + 0.5)
            if tile not in tiles:
                tiles.append(tile)
    return tiles


def aggregate_worldcover_sources_for_cells(
    *,
    cells: list[UrbanGridCell],
    cells_by_source: dict[str, list[UrbanGridCell]],
    warnings: list[str],
) -> tuple[dict[str, LandCoverStats], list[str]]:
    raw_counts_by_cell: dict[str, Counter[int]] = defaultdict(Counter)
    total_pixels_by_cell: dict[str, int] = {}
    source_by_cell: dict[str, str] = {}
    out_warnings = list(warnings)

    for source, source_cells in cells_by_source.items():
        dedup_cells = list({c.h3_cell_id: c for c in source_cells}.values())
        tile_counts, tile_totals, tile_warnings = aggregate_worldcover_tile_zonal(
            source=source,
            cells=dedup_cells,
            count_total_for_ids={
                c.h3_cell_id for c in dedup_cells if c.h3_cell_id not in total_pixels_by_cell
            },
        )
        out_warnings.extend(tile_warnings)
        for cell_id, total_px in tile_totals.items():
            if cell_id not in total_pixels_by_cell and total_px > 0:
                total_pixels_by_cell[cell_id] = total_px
        for cell_id, code_counts in tile_counts.items():
            raw_counts_by_cell[cell_id].update(code_counts)
            source_by_cell.setdefault(cell_id, source)

    stats_by_cell: dict[str, LandCoverStats] = {}
    partial_cells = 0
    insufficient_cells = 0

    for cell in cells:
        cid = cell.h3_cell_id
        if cid not in total_pixels_by_cell and cid not in raw_counts_by_cell:
            continue
        total_px = total_pixels_by_cell.get(cid, 0)
        code_counts = raw_counts_by_cell.get(cid, Counter())
        src = source_by_cell.get(cid, next(iter(cells_by_source)))
        stats = build_zonal_land_cover_stats(
            code_counts=code_counts,
            total_pixel_count=total_px,
            source=src,
        )
        stats_by_cell[cid] = stats
        if stats.unavailable:
            insufficient_cells += 1
        elif stats.valid_pixel_fraction is not None and stats.valid_pixel_fraction < 0.99:
            partial_cells += 1

    if insufficient_cells > 0:
        out_warnings.append(
            f"{insufficient_cells} H3 cell(s) had valid WorldCover pixel coverage below "
            f"{int(MIN_LAND_COVER_VALID_PIXEL_FRACTION * 100)}% and were marked unavailable.",
        )
    if partial_cells > 0:
        out_warnings.append(
            f"{partial_cells} H3 cell(s) had partial WorldCover pixel coverage "
            f"(>= {int(MIN_LAND_COVER_VALID_PIXEL_FRACTION * 100)}%) due to nodata or raster edge; "
            "fractions were normalized strictly over valid pixels.",
        )

    return stats_by_cell, out_warnings


def aggregate_worldcover_tile_zonal(
    *,
    source: str,
    cells: list[UrbanGridCell],
    count_total_for_ids: set[str],
    strip_height_px: int = ZONAL_STRIP_HEIGHT_PX,
) -> tuple[dict[str, Counter[int]], dict[str, int], list[str]]:
    try:
        import numpy as np
        import rasterio
        from rasterio.features import geometry_mask, rasterize
        from rasterio.warp import transform_geom
        from rasterio.windows import Window, from_bounds
    except ImportError:
        return {}, {}, ["rasterio and numpy are required for zonal WorldCover aggregation."]

    env_options = {}
    if source.startswith(("http://", "https://")):
        env_options = {
            "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
            "GDAL_HTTP_CONNECTTIMEOUT": "10",
            "GDAL_HTTP_TIMEOUT": "60",
            "GDAL_HTTP_MAX_RETRY": "2",
            "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif",
        }

    warnings: list[str] = []
    counts_out: dict[str, Counter[int]] = {}
    totals_out: dict[str, int] = {}

    try:
        with rasterio.Env(**env_options):
            with rasterio.open(source) as dataset:
                is_wgs84 = not dataset.crs or dataset.crs.to_string() == "EPSG:4326"
                prepared_cells: list[tuple[int, UrbanGridCell, dict[str, object], float, float, float, float]] = []

                for idx, cell in enumerate(cells, start=1):
                    geom: dict[str, object] = {"type": "Polygon", "coordinates": [cell.polygon]}
                    if not is_wgs84:
                        geom = transform_geom("EPSG:4326", dataset.crs, geom)
                    coords = geom["coordinates"][0]  # type: ignore[index]
                    xs = [float(p[0]) for p in coords]
                    ys = [float(p[1]) for p in coords]
                    prepared_cells.append(
                        (idx, cell, geom, min(xs), min(ys), max(xs), max(ys)),
                    )

                if not prepared_cells:
                    return {}, {}, []

                joint_min_x = min(item[3] for item in prepared_cells)
                joint_min_y = min(item[4] for item in prepared_cells)
                joint_max_x = max(item[5] for item in prepared_cells)
                joint_max_y = max(item[6] for item in prepared_cells)

                raw_win = from_bounds(
                    joint_min_x,
                    joint_min_y,
                    joint_max_x,
                    joint_max_y,
                    transform=dataset.transform,
                )
                col_start = math.floor(raw_win.col_off) - 1
                row_start = math.floor(raw_win.row_off) - 1
                col_end = math.ceil(raw_win.col_off + raw_win.width) + 1
                row_end = math.ceil(raw_win.row_off + raw_win.height) + 1
                full_width = max(1, col_end - col_start)

                n_cells = len(prepared_cells)
                total_px_arr = np.zeros(n_cells + 1, dtype=np.int64)
                class_matrix = np.zeros((n_cells + 1, 256), dtype=np.int64)
                overflow_counts: dict[int, Counter[int]] = defaultdict(Counter)

                raw_nodata = dataset.nodata
                int_nodata = (
                    int(round(raw_nodata))
                    if raw_nodata is not None and not math.isnan(float(raw_nodata))
                    else WORLD_COVER_NODATA_VALUE
                )

                for r0 in range(row_start, row_end, max(64, strip_height_px)):
                    r1 = min(row_end, r0 + max(64, strip_height_px))
                    strip_h = r1 - r0
                    strip_win = Window(col_start, r0, full_width, strip_h)
                    strip_transform = dataset.window_transform(strip_win)

                    y_a = float(strip_transform.f)
                    y_b = float(strip_transform.f + strip_h * strip_transform.e)
                    strip_min_y = min(y_a, y_b)
                    strip_max_y = max(y_a, y_b)

                    shapes = [
                        (geom, idx)
                        for idx, _cell, geom, _minx, miny, _maxx, maxy in prepared_cells
                        if maxy >= strip_min_y and miny <= strip_max_y
                    ]
                    if not shapes:
                        continue

                    cell_grid = rasterize(
                        shapes,
                        out_shape=(strip_h, full_width),
                        transform=strip_transform,
                        fill=0,
                        all_touched=False,
                        dtype=np.int32,
                    )
                    total_px_arr += np.bincount(cell_grid.ravel(), minlength=n_cells + 1)

                    valid_c0 = max(0, col_start)
                    valid_c1 = min(dataset.width, col_end)
                    valid_r0 = max(0, r0)
                    valid_r1 = min(dataset.height, r1)

                    if valid_c1 > valid_c0 and valid_r1 > valid_r0:
                        read_win = Window(
                            valid_c0,
                            valid_r0,
                            valid_c1 - valid_c0,
                            valid_r1 - valid_r0,
                        )
                        band_data = dataset.read(1, window=read_win, masked=False)
                        sub_cells = cell_grid[
                            (valid_r0 - r0) : (valid_r1 - r0),
                            (valid_c0 - col_start) : (valid_c1 - col_start),
                        ]

                        if np.issubdtype(band_data.dtype, np.floating):
                            valid_mask = (sub_cells > 0) & (~np.isnan(band_data))
                            if raw_nodata is not None and not math.isnan(float(raw_nodata)):
                                valid_mask &= band_data != float(raw_nodata)
                            codes_1d = np.rint(band_data[valid_mask]).astype(np.int64)
                            cells_1d = sub_cells[valid_mask].astype(np.int64)
                            non_zero = (codes_1d != WORLD_COVER_NODATA_VALUE) & (codes_1d != int_nodata)
                            codes_1d = codes_1d[non_zero]
                            cells_1d = cells_1d[non_zero]
                        else:
                            valid_mask = (sub_cells > 0) & (band_data != WORLD_COVER_NODATA_VALUE)
                            if int_nodata != WORLD_COVER_NODATA_VALUE:
                                valid_mask &= band_data != int_nodata
                            cells_1d = sub_cells[valid_mask].astype(np.int64)
                            codes_1d = band_data[valid_mask].astype(np.int64)

                        if codes_1d.size > 0:
                            in_byte = (codes_1d >= 0) & (codes_1d < 256)
                            if np.all(in_byte):
                                flat = cells_1d * 256 + codes_1d
                                class_matrix += np.bincount(
                                    flat,
                                    minlength=(n_cells + 1) * 256,
                                ).reshape(n_cells + 1, 256)
                            else:
                                flat = cells_1d[in_byte] * 256 + codes_1d[in_byte]
                                class_matrix += np.bincount(
                                    flat,
                                    minlength=(n_cells + 1) * 256,
                                ).reshape(n_cells + 1, 256)
                                for c_idx, code_val in zip(
                                    cells_1d[~in_byte].tolist(),
                                    codes_1d[~in_byte].tolist(),
                                ):
                                    overflow_counts[int(c_idx)][int(code_val)] += 1

                        del band_data, sub_cells, valid_mask, cells_1d, codes_1d

                    del cell_grid

                # Fallback only for ultra-coarse synthetic fixture rasters where pixel centers missed a polygon
                for idx, cell, geom, minx, miny, maxx, maxy in prepared_cells:
                    cid = cell.h3_cell_id
                    tot_px = int(total_px_arr[idx])
                    code_counter: Counter[int] = Counter()

                    if tot_px == 0:
                        c_win = from_bounds(minx, miny, maxx, maxy, transform=dataset.transform)
                        uc0 = math.floor(c_win.col_off)
                        ur0 = math.floor(c_win.row_off)
                        uc1 = max(uc0 + 1, math.ceil(c_win.col_off + c_win.width))
                        ur1 = max(ur0 + 1, math.ceil(c_win.row_off + c_win.height))
                        u_win = Window(uc0, ur0, uc1 - uc0, ur1 - ur0)
                        mask_full = geometry_mask(
                            [geom],
                            out_shape=(int(u_win.height), int(u_win.width)),
                            transform=dataset.window_transform(u_win),
                            invert=True,
                            all_touched=True,
                        )
                        tot_px = int(np.sum(mask_full))
                        vc0, vc1 = max(0, uc0), min(dataset.width, uc1)
                        vr0, vr1 = max(0, ur0), min(dataset.height, ur1)
                        if tot_px > 0 and vc1 > vc0 and vr1 > vr0:
                            sub_b = dataset.read(
                                1,
                                window=Window(vc0, vr0, vc1 - vc0, vr1 - vr0),
                                masked=False,
                            )
                            sub_m = mask_full[(vr0 - ur0) : (vr1 - ur0), (vc0 - uc0) : (vc1 - uc0)]
                            vals = np.rint(sub_b[sub_m]).astype(np.int64)
                            for v in vals.tolist():
                                if v != WORLD_COVER_NODATA_VALUE and v != int_nodata:
                                    code_counter[int(v)] += 1
                    else:
                        nonzero_codes = np.nonzero(class_matrix[idx])[0]
                        for code_val in nonzero_codes.tolist():
                            code_counter[int(code_val)] = int(class_matrix[idx, code_val])
                        if idx in overflow_counts:
                            code_counter.update(overflow_counts[idx])

                    if cid in count_total_for_ids:
                        totals_out[cid] = tot_px
                    if code_counter:
                        counts_out[cid] = code_counter

    except (OSError, RuntimeError, ValueError) as exc:
        warnings.append(f"ESA WorldCover zonal aggregation failed for {source}: {exc}")

    return counts_out, totals_out, warnings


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


def build_zonal_land_cover_stats(
    *,
    code_counts: Counter[int],
    total_pixel_count: int,
    source: str,
) -> LandCoverStats:
    valid_code_counts: Counter[int] = Counter(
        {
            int(code): int(cnt)
            for code, cnt in code_counts.items()
            if int(code) != WORLD_COVER_NODATA_VALUE and int(cnt) > 0
        },
    )
    valid_px = sum(valid_code_counts.values())
    total_px = max(int(total_pixel_count), valid_px)
    valid_fraction = round(valid_px / total_px, 6) if total_px > 0 else 0.0

    if (
        total_px <= 0
        or valid_px <= 0
        or valid_fraction < MIN_LAND_COVER_VALID_PIXEL_FRACTION
    ):
        return LandCoverStats(
            fractions={},
            dominant_class="",
            entropy=0.0,
            sample_count=valid_px,
            source=source,
            fallback=True,
            unavailable=True,
            class_fractions=None,
            total_pixel_count=total_px,
            valid_pixel_count=valid_px,
            valid_pixel_fraction=valid_fraction,
        )

    esa_name_counts: Counter[str] = Counter()
    primary_counts: Counter[str] = Counter({key: 0 for key in PRIMARY_LAND_COVER_KEYS})

    for code, cnt in valid_code_counts.items():
        class_name = WORLD_COVER_CLASSES.get(code, f"unclassified_code_{code}")
        esa_name_counts[class_name] += cnt
        primary_key = WORLD_COVER_TO_PRIMARY_KEY.get(code, "other_land_cover")
        primary_counts[primary_key] += cnt

    primary_fractions = normalize_partition_fractions(
        raw_counts=primary_counts,
        valid_total=valid_px,
        ordered_keys=PRIMARY_LAND_COVER_KEYS,
    )
    ordered_esa_names = tuple(
        list(WORLD_COVER_CLASSES.values())
        + sorted(k for k in esa_name_counts if k not in WORLD_COVER_CLASSES.values())
    )
    active_esa_names = tuple(k for k in ordered_esa_names if esa_name_counts.get(k, 0) > 0)
    class_fractions = normalize_partition_fractions(
        raw_counts=esa_name_counts,
        valid_total=valid_px,
        ordered_keys=active_esa_names,
    )

    shrubland_frac = round(esa_name_counts.get("shrubland", 0) / valid_px, 6)
    green_frac = round(
        sum(esa_name_counts.get(name, 0) for name in green_classes()) / valid_px,
        6,
    )

    fractions = {
        **primary_fractions,
        "shrubland": shrubland_frac,
        "green": green_frac,
    }
    dominant_class = esa_name_counts.most_common(1)[0][0]

    return LandCoverStats(
        fractions=fractions,
        dominant_class=dominant_class,
        entropy=round(normalized_entropy(esa_name_counts.values()), 6),
        sample_count=valid_px,
        source=source,
        fallback=False,
        unavailable=False,
        class_fractions=class_fractions,
        total_pixel_count=total_px,
        valid_pixel_count=valid_px,
        valid_pixel_fraction=valid_fraction,
    )


def normalize_partition_fractions(
    *,
    raw_counts: Counter[str] | dict[str, int],
    valid_total: int,
    ordered_keys: tuple[str, ...],
    decimals: int = 6,
) -> dict[str, float]:
    if valid_total <= 0 or not ordered_keys:
        return {key: 0.0 for key in ordered_keys}

    rounded = {
        key: round(float(raw_counts.get(key, 0)) / float(valid_total), decimals)
        for key in ordered_keys
    }
    residual = round(1.0 - sum(rounded.values()), decimals)
    if residual != 0.0:
        largest_key = max(ordered_keys, key=lambda key: raw_counts.get(key, 0))
        rounded[largest_key] = round(
            clamp(rounded[largest_key] + residual, 0.0, 1.0),
            decimals,
        )
    return rounded


def build_land_cover_stats(values: list[float], source: str) -> LandCoverStats:
    code_counts: Counter[int] = Counter(
        int(round(value))
        for value in values
        if not math.isnan(float(value)) and int(round(value)) != WORLD_COVER_NODATA_VALUE
    )
    return build_zonal_land_cover_stats(
        code_counts=code_counts,
        total_pixel_count=len(values),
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
    if stats is None or stats.unavailable or value is None:
        reason = (
            f"{name} is unavailable because valid WorldCover pixel coverage "
            f"({stats.valid_pixel_fraction:.2%}) was below the "
            f"{MIN_LAND_COVER_VALID_PIXEL_FRACTION:.0%} minimum threshold."
            if stats is not None and stats.unavailable and stats.valid_pixel_fraction is not None
            else f"{name} requires valid ESA WorldCover pixels inside the H3 cell."
        )
        return unavailable_feature(
            unit="fraction_0_1",
            provider=WORLD_COVER_PROVIDER,
            dataset=WORLD_COVER_DATASET,
            retrieval_mode=(
                "insufficient_valid_cell_pixels"
                if stats is not None and stats.unavailable
                else "local_or_remote_raster_unavailable"
            ),
            sampling_method="h3_polygon_zonal_pixel_aggregation",
            method=reason,
        )

    return UrbanFeatureValue(
        value=round(float(value), 6),
        unit="fraction_0_1",
        provider=WORLD_COVER_PROVIDER,
        publisher=WORLD_COVER_PUBLISHER,
        dataset=WORLD_COVER_DATASET,
        reference_year=WORLD_COVER_REFERENCE_YEAR,
        native_spatial_resolution=WORLD_COVER_NATIVE_RESOLUTION,
        retrieval_mode="local_raster" if not stats.source.startswith("http") else "remote_cog",
        sampling_method=stats.sampling_method,
        aggregation_method=stats.aggregation_method,
        confidence=land_cover_confidence(stats),
        fallback=False,
        unavailable=False,
        method=(
            "Normalized share of valid non-nodata 10m ESA WorldCover 2021 v200 pixels "
            "inside the H3 polygon."
        ),
    )


def dominant_land_cover_feature(stats: LandCoverStats | None) -> UrbanFeatureValue:
    if stats is None or stats.unavailable or not stats.dominant_class:
        return unavailable_feature(
            unit="class_label",
            provider=WORLD_COVER_PROVIDER,
            dataset=WORLD_COVER_DATASET,
            retrieval_mode=(
                "insufficient_valid_cell_pixels"
                if stats is not None and stats.unavailable
                else "local_or_remote_raster_unavailable"
            ),
            sampling_method="h3_polygon_zonal_pixel_aggregation",
            method="Dominant land cover requires valid ESA WorldCover pixels inside the H3 cell.",
        )

    return UrbanFeatureValue(
        value=stats.dominant_class,
        unit="class_label",
        provider=WORLD_COVER_PROVIDER,
        publisher=WORLD_COVER_PUBLISHER,
        dataset=WORLD_COVER_DATASET,
        reference_year=WORLD_COVER_REFERENCE_YEAR,
        native_spatial_resolution=WORLD_COVER_NATIVE_RESOLUTION,
        retrieval_mode="local_raster" if not stats.source.startswith("http") else "remote_cog",
        sampling_method=stats.sampling_method,
        aggregation_method=stats.aggregation_method,
        confidence=land_cover_confidence(stats),
        fallback=False,
        unavailable=False,
        method="Most frequent ESA WorldCover 2021 v200 class among valid 10m pixels inside the H3 polygon.",
    )


def land_cover_entropy_feature(stats: LandCoverStats | None) -> UrbanFeatureValue:
    if stats is None or stats.unavailable:
        return unavailable_feature(
            unit="normalized_0_1",
            provider=WORLD_COVER_PROVIDER,
            dataset=WORLD_COVER_DATASET,
            retrieval_mode=(
                "insufficient_valid_cell_pixels"
                if stats is not None and stats.unavailable
                else "local_or_remote_raster_unavailable"
            ),
            sampling_method="h3_polygon_zonal_pixel_aggregation",
            method="Land-cover entropy requires valid ESA WorldCover pixels inside the H3 cell.",
        )

    return UrbanFeatureValue(
        value=round(float(stats.entropy), 6),
        unit="normalized_0_1",
        provider=WORLD_COVER_PROVIDER,
        publisher=WORLD_COVER_PUBLISHER,
        dataset=WORLD_COVER_DATASET,
        reference_year=WORLD_COVER_REFERENCE_YEAR,
        native_spatial_resolution=WORLD_COVER_NATIVE_RESOLUTION,
        retrieval_mode="local_raster" if not stats.source.startswith("http") else "remote_cog",
        sampling_method=stats.sampling_method,
        aggregation_method=stats.aggregation_method,
        confidence=land_cover_confidence(stats),
        fallback=False,
        unavailable=False,
        method="Normalized Shannon entropy of valid 10m ESA WorldCover 2021 v200 class pixels inside the H3 polygon.",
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
    available_lc = [st for st in land_cover_by_cell.values() if not st.unavailable]
    return {
        "land_cover_provider": WORLD_COVER_PROVIDER,
        "land_cover_publisher": WORLD_COVER_PUBLISHER,
        "land_cover_dataset": WORLD_COVER_DATASET,
        "land_cover_reference_year": WORLD_COVER_REFERENCE_YEAR,
        "land_cover_native_spatial_resolution": WORLD_COVER_NATIVE_RESOLUTION,
        "land_cover_cells_sampled": len(available_lc),
        "land_cover_sampling_method": "h3_polygon_zonal_pixel_aggregation",
        "land_cover_aggregation_method": "h3_polygon_zonal_pixel_histogram",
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
    has_land_cover = any(not st.unavailable for st in land_cover_by_cell.values())
    pop_suffix = (
        "worldpop_2020_sampled"
        if population_available
        else "population_unavailable"
    )
    if has_land_cover and elevation_by_cell:
        return f"land_cover_and_elevation_sampled_{pop_suffix}"
    if has_land_cover:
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
