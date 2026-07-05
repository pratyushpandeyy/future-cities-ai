from app.models.schemas import ClimateFeatureVector, ComponentIndex
from app.services.component_indices.shared import (
    clamp,
    collect,
    make_index,
    value_of,
)


def green_resilience_index(
    feature_vector: ClimateFeatureVector | None,
) -> ComponentIndex:
    values = collect(
        feature_vector,
        {
            "vegetation_index": 0.45,
            "ndvi_proxy_index": 0.45,
            "green_resilience_index": 0.45,
            "urban_footprint_index": 0.45,
            "water_stress_index": 0.5,
            "heat_stress_index": 0.5,
        },
    )
    score = (
        clamp(value_of(values, "vegetation_index")) * 28
        + clamp(value_of(values, "ndvi_proxy_index")) * 16
        + clamp(value_of(values, "green_resilience_index")) * 18
        + (1 - clamp(value_of(values, "urban_footprint_index"))) * 14
        + (1 - clamp(value_of(values, "water_stress_index"))) * 14
        + (1 - clamp(value_of(values, "heat_stress_index"))) * 10
    )

    return make_index(
        score=score,
        label_mode="positive",
        values=values,
        explanation=(
            "Green resilience is traced to vegetation, NDVI proxy, urban "
            "footprint, water stress, heat pressure, and derived green capacity."
        ),
    )
