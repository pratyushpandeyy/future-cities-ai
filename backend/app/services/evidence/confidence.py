from app.models.schemas import ClimateFeatureVector, ComponentIndex, ScientificSource


CONFIDENCE_RANK = {
    "low": 0,
    "medium": 1,
    "medium-high": 2,
    "high": 3,
}


def evidence_quality_score(
    *,
    feature_vector: ClimateFeatureVector | None,
    component_indices: dict[str, ComponentIndex],
    scientific_sources: list[ScientificSource],
) -> int:
    if not feature_vector:
        return 25

    completeness_score = feature_vector.data_completeness * 42
    confidence_score = confidence_rank(feature_vector.confidence) / 3 * 26
    real_source_ratio = real_source_ratio_for(scientific_sources)
    source_score = real_source_ratio * 20
    component_score = component_confidence_score(component_indices) * 12

    return max(
        0,
        min(100, round(completeness_score + confidence_score + source_score + component_score)),
    )


def confidence_label(score: int) -> str:
    if score >= 76:
        return "high"
    if score >= 52:
        return "medium"
    return "low"


def build_confidence_notes(
    *,
    feature_vector: ClimateFeatureVector | None,
    scientific_sources: list[ScientificSource],
    quality_score: int,
) -> list[str]:
    if not feature_vector:
        return ["No feature vector was available; evidence quality is low."]

    notes = [
        f"Evidence quality score is {quality_score}/100.",
        f"Feature completeness is {round(feature_vector.data_completeness * 100)}%.",
    ]
    fallback_count = len(feature_vector.fallback_feature_names)
    if fallback_count:
        notes.append(f"{fallback_count} features used fallback or proxy values.")
    else:
        notes.append("No feature-level fallbacks were reported.")

    source_count = len(scientific_sources)
    notes.append(f"{source_count} distinct provider/dataset source groups were used.")

    if any(source.fallback for source in scientific_sources):
        notes.append(
            "Some provider outputs are deterministic placeholders until real datasets are wired.",
        )

    return notes


def confidence_rank(confidence: str | None) -> int:
    if not confidence:
        return 0

    return CONFIDENCE_RANK.get(confidence.lower(), 0)


def real_source_ratio_for(scientific_sources: list[ScientificSource]) -> float:
    if not scientific_sources:
        return 0.0

    real_count = sum(1 for source in scientific_sources if not source.fallback)
    return real_count / len(scientific_sources)


def component_confidence_score(
    component_indices: dict[str, ComponentIndex],
) -> float:
    if not component_indices:
        return 0.0

    total = sum(
        confidence_rank(component.confidence) / 3
        for component in component_indices.values()
    )
    return total / len(component_indices)
