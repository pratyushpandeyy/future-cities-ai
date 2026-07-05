from app.models.schemas import ClimateFeatureVector, ComponentIndex, EngineeredFeature


RISK_LABELS = (
    (76, "High"),
    (52, "Elevated"),
    (30, "Moderate"),
    (0, "Low"),
)
POSITIVE_LABELS = (
    (76, "Strong"),
    (52, "Moderate"),
    (30, "Fragile"),
    (0, "Weak"),
)


def collect(
    feature_vector: ClimateFeatureVector | None,
    defaults: dict[str, float],
) -> dict[str, EngineeredFeature]:
    features = feature_vector.features if feature_vector else {}
    return {
        name: features.get(
            name,
            EngineeredFeature(
                value=default,
                unit="proxy",
                source="component-index fallback default",
                dataset_key=None,
                is_fallback=True,
                confidence="low",
            ),
        )
        for name, default in defaults.items()
    }


def value_of(values: dict[str, EngineeredFeature], name: str) -> float:
    return float(values[name].value)


def make_index(
    *,
    score: float,
    label_mode: str,
    values: dict[str, EngineeredFeature],
    explanation: str,
) -> ComponentIndex:
    return ComponentIndex(
        score=round_score(score),
        label=risk_label(score) if label_mode == "risk" else positive_label(score),
        reasoning=explanation,
        features_used=list(values),
        fallback_features=[
            name for name, feature in values.items() if feature.is_fallback
        ],
        confidence=component_confidence(values),
        explanation=explanation,
    )


def component_confidence(values: dict[str, EngineeredFeature]) -> str:
    if not values:
        return "low"

    fallback_count = sum(1 for feature in values.values() if feature.is_fallback)
    fallback_ratio = fallback_count / len(values)
    if fallback_ratio <= 0.25:
        return "high"
    if fallback_ratio <= 0.55:
        return "medium"
    return "low"


def aggregate_confidence(confidences: list[str]) -> str:
    scores = {"low": 0, "medium": 1, "high": 2}
    average = sum(scores.get(value.lower(), 0) for value in confidences) / len(
        confidences,
    )
    if average >= 1.5:
        return "high"
    if average >= 0.75:
        return "medium"
    return "low"


def normalize(value: float, low: float, high: float) -> float:
    if high == low:
        return 0.0
    return clamp((float(value) - low) / (high - low))


def clamp(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def risk_label(score: float) -> str:
    for threshold, label in RISK_LABELS:
        if score >= threshold:
            return label
    return "Low"


def positive_label(score: float) -> str:
    for threshold, label in POSITIVE_LABELS:
        if score >= threshold:
            return label
    return "Weak"


def round_score(value: float) -> int:
    return max(0, min(100, round(value)))
