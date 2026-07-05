from app.models.schemas import ClimateFeatureVector, ComponentIndex
from app.services.component_indices.shared import (
    clamp,
    collect,
    make_index,
    normalize,
    value_of,
)


def urban_heat_resilience_index(
    feature_vector: ClimateFeatureVector | None,
) -> ComponentIndex:
    values = collect(
        feature_vector,
        {
            "vegetation_index": 0.45,
            "urban_density_index": 0.55,
            "urban_heat_island_index": 0.45,
            "nighttime_heat_retention_index": 0.45,
            "evaporative_cooling_potential_index": 0.45,
            "future_monthly_tmin_c": 22.0,
            "elevation_m": 200.0,
        },
    )
    score = (
        clamp(value_of(values, "vegetation_index")) * 22
        + (1 - clamp(value_of(values, "urban_density_index"))) * 17
        + (1 - clamp(value_of(values, "urban_heat_island_index"))) * 17
        + (1 - clamp(value_of(values, "nighttime_heat_retention_index"))) * 14
        + clamp(value_of(values, "evaporative_cooling_potential_index")) * 12
        + (1 - normalize(value_of(values, "future_monthly_tmin_c"), 18, 32)) * 12
        + normalize(value_of(values, "elevation_m"), 0, 1000) * 6
    )

    return make_index(
        score=score,
        label_mode="positive",
        values=values,
        explanation=(
            "Urban heat resilience is traced to vegetation, density, UHI, "
            "nighttime heat retention, evaporative cooling, nights, and elevation."
        ),
    )
