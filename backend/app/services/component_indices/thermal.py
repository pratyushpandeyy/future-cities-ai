from app.models.schemas import ClimateFeatureVector, ComponentIndex
from app.services.component_indices.shared import (
    clamp,
    collect,
    make_index,
    normalize,
    value_of,
)


def thermal_stress_index(
    feature_vector: ClimateFeatureVector | None,
) -> ComponentIndex:
    values = collect(
        feature_vector,
        {
            "future_monthly_tmax_c": 30.0,
            "future_monthly_tmin_c": 22.0,
            "heat_stress_index": 0.5,
            "relative_humidity_pct": 60.0,
            "wet_bulb_temperature_c": 24.0,
            "heatwave_days": 8.0,
            "urban_density_index": 0.55,
        },
    )
    score = (
        normalize(value_of(values, "future_monthly_tmax_c"), 24, 42) * 24
        + normalize(value_of(values, "future_monthly_tmin_c"), 18, 32) * 14
        + clamp(value_of(values, "heat_stress_index")) * 18
        + normalize(value_of(values, "relative_humidity_pct"), 45, 88) * 10
        + normalize(value_of(values, "wet_bulb_temperature_c"), 22, 33) * 16
        + normalize(value_of(values, "heatwave_days"), 0, 30) * 10
        + clamp(value_of(values, "urban_density_index")) * 8
    )

    return make_index(
        score=score,
        label_mode="risk",
        values=values,
        explanation=(
            "Thermal stress is traced to future maximum temperature, warm "
            "nights, wet-bulb heat, heatwave days, humidity, and urban density."
        ),
    )
