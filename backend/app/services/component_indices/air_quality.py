from app.models.schemas import ClimateFeatureVector, ComponentIndex
from app.services.component_indices.shared import (
    clamp,
    collect,
    make_index,
    normalize,
    value_of,
)


def air_quality_risk_index(
    feature_vector: ClimateFeatureVector | None,
) -> ComponentIndex:
    values = collect(
        feature_vector,
        {
            "heat_stress_index": 0.5,
            "urban_density_index": 0.55,
            "population_density_index": 0.6,
            "vegetation_index": 0.45,
            "future_monthly_tmax_c": 30.0,
            "wind_speed": 2.5,
        },
    )
    score = (
        clamp(value_of(values, "heat_stress_index")) * 25
        + clamp(value_of(values, "urban_density_index")) * 22
        + clamp(value_of(values, "population_density_index")) * 16
        + (1 - clamp(value_of(values, "vegetation_index"))) * 14
        + normalize(value_of(values, "future_monthly_tmax_c"), 25, 42) * 16
        + (1 - normalize(value_of(values, "wind_speed"), 0.5, 8)) * 7
    )

    return make_index(
        score=score,
        label_mode="risk",
        values=values,
        explanation=(
            "Air-quality risk is traced to heat, urban density, population "
            "density, low vegetation, maximum temperature, and weak wind mixing."
        ),
    )
