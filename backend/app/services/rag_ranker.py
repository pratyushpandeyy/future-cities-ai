import re
from dataclasses import dataclass

from app.models.schemas import KnowledgeChunk, RAGQueryRequest


TRUSTED_PUBLISHER_WEIGHTS = {
    "ipcc": 0.13,
    "usgs": 0.12,
    "nasa": 0.11,
    "national aeronautics and space administration": 0.11,
    "who": 0.1,
    "world health organization": 0.1,
    "copernicus": 0.1,
    "noaa": 0.1,
    "national oceanic and atmospheric administration": 0.1,
    "us epa": 0.1,
    "landscape and urban planning": 0.1,
    "lancet": 0.1,
    "city climate plans": 0.08,
    "c40 cities": 0.07,
    "worldclim": 0.07,
    "unep": 0.07,
    "un-habitat": 0.07,
    "neurips": 0.08,
}

CREDIBILITY_TIER_WEIGHTS = {
    "tier_1_scientific_assessment": 0.12,
    "tier_1_peer_reviewed": 0.11,
    "tier_1_public_health": 0.11,
    "tier_1_scientific_agency": 0.11,
    "tier_1_climate_service": 0.1,
    "tier_2_institutional_guidance": 0.08,
    "tier_2_city_plan": 0.08,
    "curated_seed": 0.06,
    "high": 0.06,
    "local_note_unverified": -0.03,
}

STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "for",
    "from",
    "how",
    "i",
    "if",
    "in",
    "is",
    "it",
    "of",
    "or",
    "should",
    "the",
    "to",
    "with",
}


@dataclass(frozen=True)
class RankedCandidate:
    chunk: KnowledgeChunk
    semantic_score: float
    keyword_score: float
    metadata_score: float
    credibility_score: float

    @property
    def final_score(self) -> float:
        return round(
            (0.5 * self.semantic_score)
            + (0.25 * self.keyword_score)
            + (0.17 * self.metadata_score)
            + (0.08 * self.credibility_score),
            4,
        )


def hybrid_rerank(
    *,
    candidates: list[tuple[KnowledgeChunk, float]],
    payload: RAGQueryRequest,
    top_k: int,
) -> list[KnowledgeChunk]:
    """Rerank retrieved chunks using semantic, keyword, metadata, and trust signals."""

    query_terms = query_tokens(payload)
    ranked = [
        score_candidate(chunk=chunk, semantic_score=semantic_score, query_terms=query_terms, payload=payload)
        for chunk, semantic_score in candidates
    ]
    selected = sorted(
        ranked,
        key=lambda candidate: candidate.final_score,
        reverse=True,
    )[:top_k]

    return [
        candidate.chunk.model_copy(
            update={
                "relevance_score": candidate.final_score,
                "metadata": {
                    **candidate.chunk.metadata,
                    "ranking": {
                        "semantic_score": round(candidate.semantic_score, 4),
                        "keyword_score": round(candidate.keyword_score, 4),
                        "metadata_score": round(candidate.metadata_score, 4),
                        "credibility_score": round(candidate.credibility_score, 4),
                        "reranker": "hybrid_metadata_reranker_v1",
                    },
                },
            },
        )
        for candidate in selected
    ]


def score_candidate(
    *,
    chunk: KnowledgeChunk,
    semantic_score: float,
    query_terms: set[str],
    payload: RAGQueryRequest,
) -> RankedCandidate:
    return RankedCandidate(
        chunk=chunk,
        semantic_score=max(0.0, min(1.0, semantic_score)),
        keyword_score=keyword_overlap_score(chunk, query_terms),
        metadata_score=metadata_match_score(chunk, payload),
        credibility_score=credibility_score(chunk),
    )


def query_tokens(payload: RAGQueryRequest) -> set[str]:
    text_parts = [
        payload.query_text or "",
        payload.location or "",
        payload.climate_region_type or "",
        payload.season or "",
        " ".join(payload.risks),
        " ".join(payload.hazard_types),
    ]
    return tokenize(" ".join(text_parts))


def tokenize(text: str) -> set[str]:
    tokens = {
        token
        for token in re.findall(r"[a-zA-Z][a-zA-Z0-9_+-]{2,}", text.lower())
        if token not in STOPWORDS
    }
    expanded = set(tokens)

    if "asthma" in tokens or "respiratory" in tokens:
        expanded.update({"health", "air", "quality", "heat", "respiratory"})
    if "monsoon" in tokens:
        expanded.update({"flood", "rainfall", "precipitation", "drainage"})
    if "relocate" in tokens or "relocation" in tokens or "instead" in tokens:
        expanded.update({"relocation", "tradeoffs", "migration", "habitability"})
    if "green" in tokens or "vegetation" in tokens or "canopy" in tokens or "tree" in tokens:
        expanded.update({"green", "vegetation", "canopy", "tree", "shade", "evapotranspiration", "resilience"})
    if "lst" in tokens or "delta_lst" in tokens or "surface" in tokens or "landsat" in tokens:
        expanded.update({"lst", "delta_lst", "surface", "temperature", "landsat", "anomaly", "terrestrial"})
    if "albedo" in tokens or "roof" in tokens or "roofs" in tokens or "cool" in tokens:
        expanded.update({"albedo", "cool", "roofs", "reflective", "surface", "energy", "balance"})
    if "utci" in tokens or "comfort" in tokens or "wet" in tokens:
        expanded.update({"utci", "comfort", "mrt", "air", "temperature", "humidity"})
    if "uhi" in tokens or "island" in tokens or "islands" in tokens:
        expanded.update({"urban", "heat", "island", "surface", "canopy", "retention"})
    if "aqi" in tokens or "pm2" in tokens or "pm2.5" in tokens or "pm25" in tokens:
        expanded.update({"air", "quality", "pollution", "ozone", "respiratory", "health"})
    if any(t in tokens for t in ("ssp", "ssp126", "ssp245", "ssp370", "ssp585", "cmip6", "gcm", "ensemble")):
        expanded.update({"cmip6", "ssp126", "ssp245", "ssp370", "ssp585", "gcm", "ensemble", "uncertainty", "scenarios"})
    if "shap" in tokens or "causal" in tokens or "causality" in tokens or "intervention" in tokens:
        expanded.update({"shap", "feature", "importance", "causal", "causality", "correlation", "intervention"})
    if "population" in tokens or "density" in tokens or "worldpop" in tokens:
        expanded.update({"population", "density", "exposure", "vulnerability", "worldpop"})
    if "permeable" in tokens or "blue-green" in tokens or "sponge" in tokens:
        expanded.update({"permeable", "blue-green", "drainage", "wetlands", "adaptation"})

    return expanded


def keyword_overlap_score(chunk: KnowledgeChunk, query_terms: set[str]) -> float:
    if not query_terms:
        return 0.0

    chunk_terms = tokenize(
        " ".join(
            [
                chunk.title,
                chunk.text,
                " ".join(chunk.tags),
                metadata_text(chunk),
            ],
        ),
    )
    overlap = query_terms.intersection(chunk_terms)
    return min(1.0, len(overlap) / max(1, len(query_terms)))


def metadata_match_score(chunk: KnowledgeChunk, payload: RAGQueryRequest) -> float:
    score = 0.0
    metadata = metadata_text(chunk).lower()
    hazards = [hazard.lower() for hazard in [*payload.risks, *payload.hazard_types]]

    for hazard in hazards:
        if hazard and (hazard in metadata or hazard in {tag.lower() for tag in chunk.tags}):
            score += 0.18

    if payload.location and payload.location.lower() in metadata:
        score += 0.12

    if payload.climate_region_type and payload.climate_region_type.lower() in metadata:
        score += 0.08

    if payload.season and payload.season.lower() in metadata:
        score += 0.05

    if chunk.hazard and chunk.hazard.lower() in hazards:
        score += 0.12

    return min(1.0, score)


def credibility_score(chunk: KnowledgeChunk) -> float:
    publisher = (chunk.publisher or chunk.source.publisher or "").lower()
    tier = (chunk.credibility_tier or "").lower()
    publisher_score = max(
        (weight for name, weight in TRUSTED_PUBLISHER_WEIGHTS.items() if name in publisher),
        default=0.02,
    )
    tier_score = CREDIBILITY_TIER_WEIGHTS.get(tier, 0.03)
    return max(0.0, min(1.0, publisher_score + tier_score))


def metadata_text(chunk: KnowledgeChunk) -> str:
    values = [
        chunk.hazard,
        chunk.geography,
        chunk.climate_variable,
        chunk.time_horizon,
        chunk.publisher,
        chunk.source_url,
        str(chunk.publication_year) if chunk.publication_year else None,
        chunk.credibility_tier,
        *[str(value) for value in chunk.metadata.values() if value is not None],
    ]
    return " ".join(value for value in values if value)
