import json
import math
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.models.schemas import (
    KnowledgeChunk,
    KnowledgeSource,
    RAGQueryRequest,
    RAGQueryResponse,
)
from app.services.rag_ranker import hybrid_rerank
from app.services.rag_vector_store import DEFAULT_VECTOR_STORE_PATH, query_vector_store


KNOWLEDGE_SEED_PATH = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "knowledge"
    / "climate_advisor_seed.json"
)
KNOWLEDGE_INDEX_PATH = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "knowledge"
    / "climate_knowledge_index.json"
)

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

SUPPORTED_TRUSTED_SOURCES = [
    "IPCC",
    "NASA",
    "WHO",
    "Copernicus",
    "NOAA",
    "City Climate Plans",
]


@dataclass(frozen=True)
class VectorizedChunk:
    chunk: KnowledgeChunk
    terms: set[str]
    vector: dict[str, float]


def retrieve_climate_knowledge(payload: RAGQueryRequest) -> RAGQueryResponse:
    candidate_limit = min(24, max(payload.max_chunks * 4, payload.max_chunks))
    vector_chunks = query_vector_store(
        payload.query_text or "",
        location=payload.location,
        hazard_types=payload.hazard_types or payload.risks,
        top_k=candidate_limit,
    )
    keyword_chunks = keyword_search(payload, candidate_limit)

    if vector_chunks:
        selected = hybrid_rerank(
            candidates=merge_candidates(vector_chunks, keyword_chunks),
            payload=payload,
            top_k=payload.max_chunks,
        )
        return RAGQueryResponse(
            query_text=payload.query_text or "",
            retrieval_mode="hybrid",
            chunks=selected,
            retrieved_chunks=selected,
            metadata={
                "vector_store_path": str(DEFAULT_VECTOR_STORE_PATH),
                "retrieved_chunk_count": len(selected),
                "semantic_candidate_count": len(vector_chunks),
                "keyword_candidate_count": len(keyword_chunks),
                "fallback_used": False,
                "semantic_search": "local_hashed_embedding",
                "hybrid_search": "semantic_plus_keyword_plus_metadata",
                "reranking": "hybrid_metadata_reranker_v1",
                "supported_trusted_sources": SUPPORTED_TRUSTED_SOURCES,
            },
            grounding_summary=grounding_summary(selected),
        )

    selected = keyword_chunks[: payload.max_chunks]

    return RAGQueryResponse(
        query_text=payload.query_text or "",
        retrieval_mode="keyword_fallback",
        chunks=selected,
        retrieved_chunks=selected,
        metadata={
            "active_knowledge_path": str(active_knowledge_path()),
            "retrieved_chunk_count": len(selected),
            "keyword_candidate_count": len(keyword_chunks),
            "fallback_used": True,
            "fallback_reason": "Vector store unavailable or returned no matches.",
            "supported_trusted_sources": SUPPORTED_TRUSTED_SOURCES,
        },
        grounding_summary=grounding_summary(selected),
    )


def keyword_search(payload: RAGQueryRequest, limit: int) -> list[KnowledgeChunk]:
    index = load_vector_index()
    query_terms = query_tokens(payload)
    query_vector = build_query_vector(query_terms)
    scored_chunks = [
        score_vectorized_chunk(
            vectorized_chunk=vectorized_chunk,
            query_terms=query_terms,
            query_vector=query_vector,
            payload=payload,
        )
        for vectorized_chunk in index
    ]
    ranked_chunks = sorted(
        (chunk for chunk in scored_chunks if chunk.relevance_score > 0),
        key=lambda chunk: chunk.relevance_score,
        reverse=True,
    )
    return ranked_chunks[:limit] or scored_chunks[:limit]


def merge_candidates(
    vector_chunks: list[KnowledgeChunk],
    keyword_chunks: list[KnowledgeChunk],
) -> list[tuple[KnowledgeChunk, float]]:
    candidates: dict[str, tuple[KnowledgeChunk, float]] = {}

    for chunk in keyword_chunks:
        candidates[chunk.chunk_id] = (chunk, 0.0)

    for chunk in vector_chunks:
        existing = candidates.get(chunk.chunk_id)
        if existing is None:
            candidates[chunk.chunk_id] = (chunk, chunk.relevance_score)
            continue

        _, existing_semantic_score = existing
        candidates[chunk.chunk_id] = (
            chunk,
            max(existing_semantic_score, chunk.relevance_score),
        )

    return list(candidates.values())


@lru_cache(maxsize=1)
def load_knowledge_chunks() -> list[KnowledgeChunk]:
    knowledge_path = active_knowledge_path()

    if not knowledge_path.exists():
        return []

    raw_chunks = json.loads(knowledge_path.read_text(encoding="utf-8"))
    return [
        promote_chunk_metadata(
            KnowledgeChunk(
                chunk_id=str(item["chunk_id"]),
                title=str(item["title"]),
                text=str(item["text"]),
                source=KnowledgeSource(**item["source"]),
                tags=[str(tag) for tag in item.get("tags", [])],
                relevance_score=0.0,
                metadata=dict(item.get("metadata", {})),
            )
        )
        for item in raw_chunks
    ]


def promote_chunk_metadata(chunk: KnowledgeChunk) -> KnowledgeChunk:
    metadata = chunk.metadata
    return chunk.model_copy(
        update={
            "hazard": chunk.hazard or text_or_none(metadata.get("hazard_type")),
            "geography": chunk.geography or text_or_none(metadata.get("geography")),
            "climate_variable": chunk.climate_variable
            or text_or_none(metadata.get("climate_variable")),
            "time_horizon": chunk.time_horizon or text_or_none(metadata.get("time_horizon")),
            "publisher": chunk.publisher
            or text_or_none(metadata.get("publisher") or chunk.source.publisher),
            "source_url": chunk.source_url
            or text_or_none(metadata.get("source_url") or chunk.source.url),
            "publication_year": chunk.publication_year
            or int_or_none(metadata.get("publication_year") or chunk.source.year),
            "credibility_tier": chunk.credibility_tier
            or text_or_none(metadata.get("credibility_tier")),
        },
    )


def text_or_none(value: object) -> str | None:
    if value is None:
        return None

    text = str(value).strip()
    return text or None


def int_or_none(value: object) -> int | None:
    if value is None:
        return None

    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def active_knowledge_path() -> Path:
    if KNOWLEDGE_INDEX_PATH.exists():
        return KNOWLEDGE_INDEX_PATH

    return KNOWLEDGE_SEED_PATH


@lru_cache(maxsize=1)
def load_vector_index() -> list[VectorizedChunk]:
    chunks = load_knowledge_chunks()

    if not chunks:
        return []

    chunk_terms = [
        tokenize(
            " ".join(
                [
                    chunk.title,
                    chunk.text,
                    " ".join(chunk.tags),
                    " ".join(str(value) for value in chunk.metadata.values()),
                ],
            ),
        )
        for chunk in chunks
    ]
    document_frequency = build_document_frequency(chunk_terms)
    document_count = len(chunks)

    return [
        VectorizedChunk(
            chunk=chunk,
            terms=terms,
            vector=tfidf_vector(
                terms=terms,
                document_frequency=document_frequency,
                document_count=document_count,
            ),
        )
        for chunk, terms in zip(chunks, chunk_terms, strict=True)
    ]


def build_document_frequency(term_sets: list[set[str]]) -> dict[str, int]:
    document_frequency: dict[str, int] = {}

    for terms in term_sets:
        for term in terms:
            document_frequency[term] = document_frequency.get(term, 0) + 1

    return document_frequency


def tfidf_vector(
    terms: set[str],
    document_frequency: dict[str, int],
    document_count: int,
) -> dict[str, float]:
    vector = {}

    for term in terms:
        inverse_document_frequency = math.log(
            (1 + document_count) / (1 + document_frequency.get(term, 0)),
        ) + 1
        vector[term] = inverse_document_frequency

    return normalize_vector(vector)


def build_query_vector(query_terms: set[str]) -> dict[str, float]:
    if not query_terms:
        return {}

    return normalize_vector({term: 1.0 for term in query_terms})


def normalize_vector(vector: dict[str, float]) -> dict[str, float]:
    magnitude = math.sqrt(sum(value * value for value in vector.values()))

    if magnitude == 0:
        return vector

    return {term: value / magnitude for term, value in vector.items()}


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
        expanded.update({"health", "air", "heat", "respiratory"})
    if "monsoon" in tokens:
        expanded.update({"flood", "rainfall", "drainage"})
    if "relocate" in tokens or "relocation" in tokens or "instead" in tokens:
        expanded.update({"relocation", "tradeoffs", "migration"})
    if "green" in tokens or "vegetation" in tokens:
        expanded.update({"green", "vegetation", "resilience"})

    return expanded


def score_vectorized_chunk(
    vectorized_chunk: VectorizedChunk,
    query_terms: set[str],
    query_vector: dict[str, float],
    payload: RAGQueryRequest,
) -> KnowledgeChunk:
    chunk = vectorized_chunk.chunk
    vector_score = cosine_similarity(query_vector, vectorized_chunk.vector)
    tag_overlap = query_terms.intersection({tag.lower() for tag in chunk.tags})
    score = vector_score + (0.08 * len(tag_overlap))

    if payload.climate_region_type and payload.climate_region_type in vectorized_chunk.terms:
        score += 0.05
    if payload.season and payload.season.lower() in vectorized_chunk.terms:
        score += 0.05

    normalized = round(score, 4)

    return chunk.model_copy(update={"relevance_score": normalized})


def cosine_similarity(left: dict[str, float], right: dict[str, float]) -> float:
    if not left or not right:
        return 0.0

    return sum(value * right.get(term, 0.0) for term, value in left.items())


def grounding_summary(chunks: list[KnowledgeChunk]) -> str:
    if not chunks:
        return "No climate knowledge chunks were available for retrieval."

    sources = []
    for chunk in chunks:
        source_name = f"{chunk.source.publisher}: {chunk.source.title}"
        if source_name not in sources:
            sources.append(source_name)

    return "Retrieved scientific RAG evidence from " + "; ".join(sources[:3]) + "."
