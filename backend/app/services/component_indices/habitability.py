from app.models.schemas import ComponentIndex
from app.services.component_indices.shared import (
    aggregate_confidence,
    positive_label,
    round_score,
)


def future_habitability_score(
    *,
    thermal: ComponentIndex,
    flood: ComponentIndex,
    water: ComponentIndex,
    green: ComponentIndex,
    urban_heat: ComponentIndex,
    air: ComponentIndex,
) -> ComponentIndex:
    score = (
        (100 - thermal.score) * 0.28
        + (100 - flood.score) * 0.18
        + water.score * 0.17
        + green.score * 0.14
        + urban_heat.score * 0.13
        + (100 - air.score) * 0.10
    )
    fallback_features = sorted(
        set(
            thermal.fallback_features
            + flood.fallback_features
            + water.fallback_features
            + green.fallback_features
            + urban_heat.fallback_features
            + air.fallback_features
        ),
    )

    return ComponentIndex(
        score=round_score(score),
        label=positive_label(score),
        reasoning=(
            "Future habitability is derived from lower thermal, flood, and air "
            "risk plus stronger water, green, and urban-heat resilience."
        ),
        features_used=[
            "thermal_stress",
            "flood_exposure",
            "water_security",
            "green_resilience",
            "urban_heat_resilience",
            "air_quality_risk",
        ],
        fallback_features=fallback_features,
        confidence=aggregate_confidence(
            [
                thermal.confidence,
                flood.confidence,
                water.confidence,
                green.confidence,
                urban_heat.confidence,
                air.confidence,
            ],
        ),
        explanation=(
            "Future habitability is derived from lower thermal, flood, and air "
            "risk plus stronger water, green, and urban-heat resilience."
        ),
    )
