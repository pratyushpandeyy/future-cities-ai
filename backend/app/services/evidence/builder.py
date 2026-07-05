from app.models.schemas import (
    ClimateFeatureVector,
    ComponentIndex,
    EvidenceSummary,
    ScientificSource,
)
from app.services.evidence.citations import build_scientific_sources
from app.services.evidence.confidence import (
    build_confidence_notes,
    confidence_label,
    evidence_quality_score,
)


def build_evidence_summary(
    *,
    feature_vector: ClimateFeatureVector | None,
    component_indices: dict[str, ComponentIndex],
) -> EvidenceSummary:
    sources = build_scientific_sources(feature_vector)
    quality_score = evidence_quality_score(
        feature_vector=feature_vector,
        component_indices=component_indices,
        scientific_sources=sources,
    )

    return EvidenceSummary(
        variables_used=variables_used(feature_vector),
        provider_names=sorted(
            {source.provider for source in sources if source.provider},
        ),
        dataset_names=sorted(
            {source.dataset for source in sources if source.dataset},
        ),
        confidence=confidence_label(quality_score),
        fallback_explanation=fallback_explanation(feature_vector, sources),
        sampling_methods=sorted(
            {source.sampling_method for source in sources if source.sampling_method},
        ),
        temporal_coverage=sorted(
            {source.temporal_coverage for source in sources if source.temporal_coverage},
        ),
        spatial_resolution=sorted(
            {source.spatial_resolution for source in sources if source.spatial_resolution},
        ),
        evidence_quality_score=quality_score,
        scientific_sources=sources,
        confidence_notes=build_confidence_notes(
            feature_vector=feature_vector,
            scientific_sources=sources,
            quality_score=quality_score,
        ),
    )


def variables_used(feature_vector: ClimateFeatureVector | None) -> list[str]:
    if not feature_vector:
        return []

    return sorted(feature_vector.features)


def fallback_explanation(
    feature_vector: ClimateFeatureVector | None,
    sources: list[ScientificSource],
) -> str:
    if not feature_vector:
        return "No feature vector was available, so the evidence engine could not inspect inputs."

    fallback_names = feature_vector.fallback_feature_names
    fallback_sources = [source for source in sources if source.fallback]

    if not fallback_names and not fallback_sources:
        return "No fallback features were reported for this scenario."

    examples = ", ".join(fallback_names[:6])
    suffix = "..." if len(fallback_names) > 6 else ""
    return (
        f"{len(fallback_names)} feature(s) used fallback or proxy evidence"
        f"{f' including {examples}{suffix}' if examples else ''}. "
        "Fallback values are retained in the response so AI explanations can "
        "state uncertainty instead of overstating precision."
    )
