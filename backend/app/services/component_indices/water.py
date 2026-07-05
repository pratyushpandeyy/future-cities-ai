from app.models.schemas import ClimateFeatureVector, ComponentIndex
from app.services.component_indices.shared import (
    clamp,
    collect,
    make_index,
    normalize,
    value_of,
)


def water_security_index(
    feature_vector: ClimateFeatureVector | None,
) -> ComponentIndex:
    values = collect(
        feature_vector,
        {
            "water_stress_index": 0.5,
            "future_monthly_precipitation_mm": 90.0,
            "precipitation_anomaly_pct": 10.0,
            "dry_spell_length": 8.0,
            "drought_severity_index": 0.45,
            "vegetation_index": 0.45,
        },
    )
    score = (
        (1 - clamp(value_of(values, "water_stress_index"))) * 34
        + normalize(value_of(values, "future_monthly_precipitation_mm"), 35, 190) * 18
        + (1 - normalize(-value_of(values, "precipitation_anomaly_pct"), -40, 20)) * 10
        + (1 - normalize(value_of(values, "dry_spell_length"), 0, 30)) * 12
        + (1 - clamp(value_of(values, "drought_severity_index"))) * 14
        + clamp(value_of(values, "vegetation_index")) * 12
    )

    return make_index(
        score=score,
        label_mode="positive",
        values=values,
        explanation=(
            "Water security is traced to water stress, future precipitation, "
            "precipitation change, dry spells, drought severity, and vegetation."
        ),
    )
