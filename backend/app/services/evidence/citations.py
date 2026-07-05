from app.models.schemas import ClimateFeatureVector, ScientificSource


def build_scientific_sources(
    feature_vector: ClimateFeatureVector | None,
) -> list[ScientificSource]:
    if not feature_vector:
        return []

    grouped: dict[tuple[str | None, str | None, str | None], ScientificSource] = {}

    for feature_name, feature in feature_vector.features.items():
        metadata = feature_vector.feature_metadata.get(feature_name, {})
        provider = optional_str(metadata.get("provider")) or provider_from_source(
            feature.source,
        )
        dataset = (
            optional_str(metadata.get("dataset"))
            or optional_str(metadata.get("dataset_name"))
            or feature.dataset_key
        )
        sampling_method = optional_str(metadata.get("retrieval_mode")) or feature.source
        temporal_coverage = temporal_label(metadata, feature_vector)
        spatial_resolution = (
            optional_str(metadata.get("dataset_resolution"))
            or optional_str(metadata.get("resolution"))
            or feature_vector.resolution_level
        )
        key = (provider, dataset, sampling_method)
        source = grouped.setdefault(
            key,
            ScientificSource(
                provider=provider,
                dataset=dataset,
                sampling_method=sampling_method,
                temporal_coverage=temporal_coverage,
                spatial_resolution=spatial_resolution,
                confidence=feature.confidence,
                fallback=feature.is_fallback,
            ),
        )
        source.variables.append(feature_name)
        source.fallback = source.fallback or feature.is_fallback
        source.confidence = weaker_confidence(source.confidence, feature.confidence)

    return [
        source.model_copy(update={"variables": sorted(set(source.variables))})
        for source in grouped.values()
    ]


def temporal_label(
    metadata: dict[str, object],
    feature_vector: ClimateFeatureVector,
) -> str:
    period = optional_str(metadata.get("period"))
    month = optional_str(metadata.get("month"))
    year = optional_str(metadata.get("year")) or str(feature_vector.year)

    if period and month:
        return f"{period}, month {month}"
    if period:
        return period

    return year


def provider_from_source(source: str) -> str | None:
    if not source:
        return None

    return source.split(" / ", 1)[0]


def weaker_confidence(left: str | None, right: str | None) -> str | None:
    rank = {"low": 0, "medium": 1, "medium-high": 2, "high": 3}
    if left is None:
        return right
    if right is None:
        return left

    return left if rank.get(left.lower(), 0) <= rank.get(right.lower(), 0) else right


def optional_str(value: object) -> str | None:
    return str(value) if value is not None else None
