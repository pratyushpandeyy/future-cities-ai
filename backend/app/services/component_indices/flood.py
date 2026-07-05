from app.models.schemas import ClimateFeatureVector, ComponentIndex
from app.services.component_indices.shared import (
    clamp,
    collect,
    make_index,
    normalize,
    value_of,
)


def flood_exposure_index(
    feature_vector: ClimateFeatureVector | None,
) -> ComponentIndex:
    values = collect(
        feature_vector,
        {
            "future_monthly_precipitation_mm": 90.0,
            "precipitation_anomaly_pct": 10.0,
            "heavy_precipitation_days": 2.0,
            "flash_flood_potential_index": 0.35,
            "coastal_exposure_index": 0.25,
            "elevation_m": 200.0,
            "slope_index": 0.1,
            "urban_density_index": 0.55,
        },
    )
    score = (
        normalize(value_of(values, "future_monthly_precipitation_mm"), 40, 280) * 20
        + normalize(value_of(values, "precipitation_anomaly_pct"), -10, 45) * 16
        + normalize(value_of(values, "heavy_precipitation_days"), 0, 12) * 14
        + clamp(value_of(values, "flash_flood_potential_index")) * 18
        + clamp(value_of(values, "coastal_exposure_index")) * 14
        + (1 - normalize(value_of(values, "elevation_m"), 0, 900)) * 9
        + clamp(value_of(values, "slope_index")) * 4
        + clamp(value_of(values, "urban_density_index")) * 5
    )

    return make_index(
        score=score,
        label_mode="risk",
        values=values,
        explanation=(
            "Flood exposure is traced to future precipitation, heavy rain days, "
            "flash-flood potential, coast, terrain, elevation, and urban form."
        ),
    )
