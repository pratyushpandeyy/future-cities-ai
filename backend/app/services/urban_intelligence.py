from __future__ import annotations

import time
from functools import lru_cache

from app.models.schemas import (
    UrbanClimateCellFeatures,
    UrbanClimateFeatureValue,
    UrbanEnvironmentCellFeatures,
    UrbanFeatureValue,
    UrbanGridCell,
    UrbanIntelligenceCellCompleteness,
    UrbanIntelligenceCellPackage,
    UrbanIntelligencePopulationFeatures,
    UrbanIntelligenceResponse,
    UrbanIntelligenceSummary,
    UrbanNetworkFeature,
)
from app.services.urban_climate import get_urban_climate
from app.services.urban_environment import get_urban_environment
from app.services.urban_grid import (
    DEFAULT_BENGALURU_H3_RESOLUTION,
    get_urban_grid,
    is_bengaluru_pilot_location,
    normalize_location,
    normalize_resolution,
    urban_grid_cache_info,
)
from app.services.urban_network import get_urban_network, urban_network_cache_info


DEFAULT_INTELLIGENCE_CELL_LIMIT = 200
MAX_INTELLIGENCE_CELL_LIMIT = 2_000


def get_urban_intelligence(
    *,
    location: str,
    year: int = 2050,
    scenario: str = "ssp245",
    model: str | None = None,
    warming_level: float | None = None,
    season: str | None = None,
    resolution: int | None = None,
    limit: int | None = None,
) -> UrbanIntelligenceResponse:
    """Build a canonical per-cell H3 feature package for supported pilot cities.

    Reuses urban_grid, urban_network, urban_environment (land cover + WorldPop
    population), and urban_climate, joining strictly by exact h3_cell_id.
    """

    started = time.perf_counter()
    normalized_loc = normalize_location(location)

    if not is_bengaluru_pilot_location(normalized_loc):
        return UrbanIntelligenceResponse(
            location=location,
            supported=False,
            year=year,
            scenario=scenario,
            model=model,
            season=season,
            warming_level=warming_level,
            h3_resolution=normalize_resolution(resolution)
            if resolution is not None
            else DEFAULT_BENGALURU_H3_RESOLUTION,
            cell_count=0,
            warnings=[
                "Unified H3 urban intelligence v1 is enabled only for the Bengaluru pilot.",
            ],
            data_quality="unsupported_city",
            generation_time_ms=round((time.perf_counter() - started) * 1000, 2),
            message="Global search, boundary lookup, and scenario scoring remain unchanged.",
        )

    resolved_resolution = normalize_resolution(resolution)
    resolved_limit = normalize_intelligence_limit(limit)
    normalized_scen = (scenario or "ssp245").strip().lower()
    normalized_mod = (model or "").strip()
    normalized_seas = (season or "annual").strip().lower()
    rounded_warming = round(float(warming_level), 3) if warming_level is not None else None

    cached = cached_urban_intelligence(
        normalized_loc,
        int(year),
        normalized_scen,
        normalized_mod,
        rounded_warming,
        normalized_seas,
        resolved_resolution,
        resolved_limit,
    )
    return cached.model_copy(
        update={
            "location": location,
            "generation_time_ms": round((time.perf_counter() - started) * 1000, 2),
        },
    )


@lru_cache(maxsize=32)
def cached_urban_intelligence(
    normalized_location: str,
    year: int,
    scenario: str,
    model: str,
    warming_level: float | None,
    season: str,
    resolution: int,
    limit: int,
) -> UrbanIntelligenceResponse:
    grid_response = get_urban_grid(normalized_location, resolution=resolution)
    if not grid_response.supported or not grid_response.cells:
        return UrbanIntelligenceResponse(
            location=normalized_location,
            supported=grid_response.supported,
            parent_city=grid_response.parent_city,
            boundary_name=grid_response.boundary_name,
            boundary_source=grid_response.boundary_source,
            year=year,
            scenario=scenario,
            model=model or None,
            season=season,
            warming_level=warming_level,
            h3_resolution=grid_response.resolution or resolution,
            cell_count=0,
            warnings=["Bengaluru H3 grid could not be resolved for unified feature joining."],
            data_quality="grid_unavailable",
            message=grid_response.message,
        )

    selected_cells = grid_response.cells[:limit]
    network_response = get_urban_network(
        location=normalized_location,
        resolution=resolution,
        limit=limit,
    )
    environment_response = get_urban_environment(
        location=normalized_location,
        resolution=resolution,
        limit=limit,
    )
    climate_response = get_urban_climate(
        location=normalized_location,
        year=year,
        scenario=scenario,
        model=model or None,
        warming_level=warming_level,
        season=season,
        resolution=resolution,
        limit=limit,
    )

    joined_cells, join_summary, join_warnings = join_h3_cell_packages(
        grid_cells=selected_cells,
        network_features=network_response.cell_features,
        environment_features=environment_response.cell_features,
        climate_features=climate_response.cell_features,
    )

    warnings = dedupe_warnings(
        [
            *join_warnings,
            *network_response.warnings,
            *environment_response.warnings,
            *climate_response.warnings,
        ],
    )

    data_quality = classify_intelligence_data_quality(
        network_quality=network_response.data_quality,
        environment_quality=environment_response.data_quality,
        climate_quality=climate_response.data_quality,
        join_summary=join_summary,
    )

    return UrbanIntelligenceResponse(
        location=normalized_location,
        supported=True,
        parent_city=grid_response.parent_city,
        boundary_name=grid_response.boundary_name,
        boundary_source=grid_response.boundary_source,
        year=year,
        scenario=scenario,
        model=climate_response.model or (model or None),
        season=climate_response.season or season,
        warming_level=warming_level,
        h3_resolution=grid_response.resolution,
        climate_native_resolution=climate_response.climate_native_resolution,
        resolved_climate_period=climate_response.resolved_climate_period,
        cell_count=len(joined_cells),
        join_summary=join_summary,
        source_summaries={
            "grid": {
                "generation_mode": grid_response.generation_mode,
                "boundary_name": grid_response.boundary_name,
                "boundary_source": grid_response.boundary_source,
                "total_city_cells_at_resolution": grid_response.cell_count,
            },
            "network": {
                "source": network_response.network_source,
                "data_quality": network_response.data_quality,
                "graph_metadata": network_response.graph_metadata,
            },
            "environment": environment_response.environment_source_summary,
            "population": environment_response.population_source_summary,
            "climate": climate_response.climate_source_summary,
        },
        cells=joined_cells,
        warnings=warnings,
        data_quality=data_quality,
        cache_metadata={
            "grid": urban_grid_cache_info(),
            "network": urban_network_cache_info(),
            "environment": environment_response.cache_metadata,
            "climate": climate_response.cache_metadata,
        },
        message=(
            "Unified Bengaluru H3 intelligence package joined strictly by h3_cell_id "
            "across grid, network, land cover, baseline population, and future climate."
        ),
    )


def join_h3_cell_packages(
    *,
    grid_cells: list[UrbanGridCell],
    network_features: list[UrbanNetworkFeature],
    environment_features: list[UrbanEnvironmentCellFeatures],
    climate_features: list[UrbanClimateCellFeatures],
) -> tuple[list[UrbanIntelligenceCellPackage], UrbanIntelligenceSummary, list[str]]:
    """Join per-layer feature records onto canonical H3 cells strictly by h3_cell_id."""

    canonical_ids = {cell.h3_cell_id for cell in grid_cells}
    network_by_id = {item.h3_cell_id: item for item in network_features}
    environment_by_id = {item.h3_cell_id: item for item in environment_features}
    climate_by_id = {item.h3_cell_id: item for item in climate_features}

    unmatched_network = sorted(set(network_by_id) - canonical_ids)
    unmatched_environment = sorted(set(environment_by_id) - canonical_ids)
    unmatched_climate = sorted(set(climate_by_id) - canonical_ids)

    warnings: list[str] = []
    if unmatched_network or unmatched_environment or unmatched_climate:
        warnings.append(
            "One or more layer responses contained h3_cell_id values outside the "
            "canonical H3 grid selection; unmatched cells were ignored rather than "
            "joined by array position.",
        )

    packages: list[UrbanIntelligenceCellPackage] = []
    coverage_counts = {
        "network": 0,
        "land_cover": 0,
        "elevation": 0,
        "population": 0,
        "climate": 0,
    }

    for cell in grid_cells:
        cell_id = cell.h3_cell_id
        net_feat = network_by_id.get(cell_id)
        env_feat = environment_by_id.get(cell_id)
        clim_feat = climate_by_id.get(cell_id)

        pop_feat = extract_population_subpackage(env_feat)
        completeness = compute_cell_completeness(
            network=net_feat,
            environment=env_feat,
            population=pop_feat,
            climate=clim_feat,
        )

        if completeness.network_available:
            coverage_counts["network"] += 1
        if completeness.land_cover_available:
            coverage_counts["land_cover"] += 1
        if completeness.elevation_available:
            coverage_counts["elevation"] += 1
        if completeness.population_available:
            coverage_counts["population"] += 1
        if completeness.climate_available:
            coverage_counts["climate"] += 1

        packages.append(
            UrbanIntelligenceCellPackage(
                h3_cell_id=cell_id,
                parent_city=cell.parent_city,
                boundary_id=cell.boundary_id,
                resolution=cell.resolution,
                centroid_latitude=cell.centroid_latitude,
                centroid_longitude=cell.centroid_longitude,
                polygon=cell.polygon,
                network=net_feat,
                environment=env_feat,
                population=pop_feat,
                climate=clim_feat,
                completeness=completeness,
            ),
        )

    total_cells = len(packages)
    coverage_ratios = {
        layer: round(count / total_cells, 4) if total_cells > 0 else 0.0
        for layer, count in coverage_counts.items()
    }
    overall_completeness = (
        round(
            sum(pkg.completeness.completeness_ratio for pkg in packages) / total_cells,
            4,
        )
        if total_cells > 0
        else 0.0
    )

    summary = UrbanIntelligenceSummary(
        requested_cell_count=len(grid_cells),
        joined_cell_count=total_cells,
        join_key="h3_cell_id",
        join_method="exact_h3_cell_id_lookup",
        layer_coverage_counts=coverage_counts,
        layer_coverage_ratios=coverage_ratios,
        unmatched_layer_cell_ids={
            "network": unmatched_network,
            "environment": unmatched_environment,
            "climate": unmatched_climate,
        },
        overall_completeness_ratio=overall_completeness,
    )

    return packages, summary, warnings


def extract_population_subpackage(
    environment: UrbanEnvironmentCellFeatures | None,
) -> UrbanIntelligencePopulationFeatures | None:
    if environment is None:
        return None

    return UrbanIntelligencePopulationFeatures(
        population_density_per_km2=environment.population_density_per_km2,
        estimated_population=environment.estimated_population,
    )


def compute_cell_completeness(
    *,
    network: UrbanNetworkFeature | None,
    environment: UrbanEnvironmentCellFeatures | None,
    population: UrbanIntelligencePopulationFeatures | None,
    climate: UrbanClimateCellFeatures | None,
) -> UrbanIntelligenceCellCompleteness:
    network_ok = is_network_available(network)
    land_cover_ok = is_environment_feature_available(
        environment.green_cover_fraction if environment else None,
    ) or is_environment_feature_available(
        environment.built_up_fraction if environment else None,
    )
    elevation_ok = is_environment_feature_available(
        environment.mean_elevation_m if environment else None,
    )
    population_ok = is_environment_feature_available(
        population.population_density_per_km2 if population else None,
    ) or is_environment_feature_available(
        population.estimated_population if population else None,
    )
    climate_ok = (
        is_climate_feature_available(climate.future_tmax_c if climate else None)
        or is_climate_feature_available(climate.future_tmin_c if climate else None)
        or is_climate_feature_available(climate.future_precipitation_mm if climate else None)
    )

    layer_flags = [
        ("network", network_ok),
        ("land_cover", land_cover_ok),
        ("elevation", elevation_ok),
        ("population", population_ok),
        ("climate", climate_ok),
    ]
    available_count = sum(1 for _name, available in layer_flags if available)
    missing_layers = [name for name, available in layer_flags if not available]
    total_layers = len(layer_flags)

    return UrbanIntelligenceCellCompleteness(
        network_available=network_ok,
        land_cover_available=land_cover_ok,
        elevation_available=elevation_ok,
        population_available=population_ok,
        climate_available=climate_ok,
        available_layer_count=available_count,
        total_layer_count=total_layers,
        completeness_ratio=round(available_count / total_layers, 4),
        missing_layers=missing_layers,
    )


def is_network_available(network: UrbanNetworkFeature | None) -> bool:
    if network is None:
        return False

    return any(
        value is not None
        for value in (
            network.road_length_m,
            network.road_density,
            network.node_count,
            network.edge_count,
            network.intersection_count,
            network.network_connectivity_score,
        )
    )


def is_environment_feature_available(feature: UrbanFeatureValue | None) -> bool:
    if feature is None:
        return False
    if feature.unavailable:
        return False
    return feature.value is not None


def is_climate_feature_available(feature: UrbanClimateFeatureValue | None) -> bool:
    if feature is None:
        return False
    if feature.unavailable:
        return False
    return feature.value is not None


def classify_intelligence_data_quality(
    *,
    network_quality: str,
    environment_quality: str,
    climate_quality: str,
    join_summary: UrbanIntelligenceSummary,
) -> str:
    counts = join_summary.layer_coverage_counts
    if counts.get("land_cover", 0) > 0 and counts.get("climate", 0) > 0:
        if counts.get("network", 0) > 0 and counts.get("population", 0) > 0:
            return "full_core_layers_available"
        return "partial_layers_real_provenance"

    if any(count > 0 for count in counts.values()):
        return "degraded_partial_layers"

    return f"layers_unavailable({network_quality},{environment_quality},{climate_quality})"


def normalize_intelligence_limit(limit: int | None) -> int:
    if limit is None:
        return DEFAULT_INTELLIGENCE_CELL_LIMIT
    return max(1, min(MAX_INTELLIGENCE_CELL_LIMIT, int(limit)))


def dedupe_warnings(warnings: list[str]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for warning in warnings:
        cleaned = warning.strip()
        if not cleaned or cleaned in seen:
            continue
        seen.add(cleaned)
        ordered.append(cleaned)
    return ordered


def clear_urban_intelligence_cache() -> None:
    cached_urban_intelligence.cache_clear()
