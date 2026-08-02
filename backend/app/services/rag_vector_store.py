import hashlib
import json
import math
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.models.schemas import KnowledgeChunk, KnowledgeSource


BACKEND_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_VECTOR_STORE_PATH = (
    BACKEND_ROOT / "data" / "knowledge" / "climate_vector_store.json"
)

EMBEDDING_DIMENSIONS = 384
VECTOR_STORE_VERSION = "local_hashed_embedding_v1"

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


def build_vector_store(
    chunks: list[KnowledgeChunk | dict[str, Any]],
    output_path: Path = DEFAULT_VECTOR_STORE_PATH,
    dimensions: int = EMBEDDING_DIMENSIONS,
) -> dict[str, Any]:
    """Persist a small local vector index for trusted climate knowledge chunks."""

    normalized_chunks = [normalize_chunk(chunk) for chunk in chunks]
    records = [
        {
            "chunk": chunk.model_dump(),
            "embedding": embed_chunk(chunk, dimensions),
        }
        for chunk in normalized_chunks
    ]
    store = {
        "version": VECTOR_STORE_VERSION,
        "embedding_dimensions": dimensions,
        "created_at": datetime.now(UTC).isoformat(),
        "chunk_count": len(records),
        "records": records,
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(store, indent=2), encoding="utf-8")
    return store


def query_vector_store(
    query: str,
    *,
    location: str | None = None,
    hazard_types: list[str] | None = None,
    top_k: int = 5,
    vector_store_path: Path = DEFAULT_VECTOR_STORE_PATH,
) -> list[KnowledgeChunk] | None:
    store = load_vector_store(vector_store_path)

    if not store:
        return None

    dimensions = int(store.get("embedding_dimensions", EMBEDDING_DIMENSIONS))
    hazard_types = hazard_types or []
    enriched_query = " ".join([query, location or "", " ".join(hazard_types)])
    query_embedding = embed_text(enriched_query, dimensions)

    scored_chunks: list[KnowledgeChunk] = []
    for record in store.get("records", []):
        chunk = normalize_chunk(record.get("chunk", {}))
        embedding = [float(value) for value in record.get("embedding", [])]

        if not embedding:
            continue

        score = cosine_similarity(query_embedding, embedding)
        score += metadata_boost(chunk, location=location, hazard_types=hazard_types)

        if score <= 0:
            continue

        scored_chunks.append(
            chunk.model_copy(update={"relevance_score": round(score, 4)}),
        )

    return sorted(
        scored_chunks,
        key=lambda chunk: chunk.relevance_score,
        reverse=True,
    )[:top_k]


def load_vector_store(path: Path = DEFAULT_VECTOR_STORE_PATH) -> dict[str, Any] | None:
    if not path.exists():
        return None

    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def normalize_chunk(chunk: KnowledgeChunk | dict[str, Any]) -> KnowledgeChunk:
    if isinstance(chunk, KnowledgeChunk):
        return chunk_with_promoted_metadata(chunk)

    source = chunk.get("source") or {}
    metadata = dict(chunk.get("metadata", {}))
    normalized_source = KnowledgeSource(**source)

    return KnowledgeChunk(
        chunk_id=str(chunk.get("chunk_id", "")),
        title=str(chunk.get("title", "")),
        text=str(chunk.get("text", "")),
        source=normalized_source,
        tags=[str(tag) for tag in chunk.get("tags", [])],
        relevance_score=float(chunk.get("relevance_score", 0.0)),
        hazard=text_or_none(chunk.get("hazard") or metadata.get("hazard_type")),
        geography=text_or_none(chunk.get("geography") or metadata.get("geography")),
        climate_variable=text_or_none(
            chunk.get("climate_variable") or metadata.get("climate_variable"),
        ),
        time_horizon=text_or_none(chunk.get("time_horizon") or metadata.get("time_horizon")),
        publisher=text_or_none(chunk.get("publisher") or metadata.get("publisher") or normalized_source.publisher),
        source_url=text_or_none(chunk.get("source_url") or metadata.get("source_url") or normalized_source.url),
        publication_year=int_or_none(
            chunk.get("publication_year")
            or metadata.get("publication_year")
            or normalized_source.year,
        ),
        credibility_tier=text_or_none(
            chunk.get("credibility_tier") or metadata.get("credibility_tier"),
        ),
        metadata=metadata,
    )


def embed_chunk(chunk: KnowledgeChunk, dimensions: int) -> list[float]:
    metadata_text = searchable_metadata_text(chunk)
    text = " ".join([chunk.title, chunk.text, " ".join(chunk.tags), metadata_text])
    return embed_text(text, dimensions)


def chunk_with_promoted_metadata(chunk: KnowledgeChunk) -> KnowledgeChunk:
    metadata = dict(chunk.metadata)
    source = chunk.source
    updates = {
        "hazard": chunk.hazard or text_or_none(metadata.get("hazard_type")),
        "geography": chunk.geography or text_or_none(metadata.get("geography")),
        "climate_variable": chunk.climate_variable
        or text_or_none(metadata.get("climate_variable")),
        "time_horizon": chunk.time_horizon or text_or_none(metadata.get("time_horizon")),
        "publisher": chunk.publisher or text_or_none(metadata.get("publisher") or source.publisher),
        "source_url": chunk.source_url or text_or_none(metadata.get("source_url") or source.url),
        "publication_year": chunk.publication_year
        or int_or_none(metadata.get("publication_year") or source.year),
        "credibility_tier": chunk.credibility_tier
        or text_or_none(metadata.get("credibility_tier")),
    }
    return chunk.model_copy(update=updates)


def searchable_metadata_text(chunk: KnowledgeChunk) -> str:
    metadata_values = [str(value) for value in chunk.metadata.values() if value is not None]
    typed_values = [
        chunk.hazard,
        chunk.geography,
        chunk.climate_variable,
        chunk.time_horizon,
        chunk.publisher,
        chunk.credibility_tier,
    ]
    return " ".join([*metadata_values, *(value for value in typed_values if value)])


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


def embed_text(text: str, dimensions: int = EMBEDDING_DIMENSIONS) -> list[float]:
    """Create a deterministic hashed bag-of-words embedding.

    This is intentionally dependency-light. Later we can replace only this function
    with sentence-transformer/OpenAI embeddings while keeping the same vector-store API.
    """

    vector = [0.0] * dimensions
    tokens = tokenize(text)

    for token in tokens:
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        index = int.from_bytes(digest[:4], "big") % dimensions
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        vector[index] += sign * token_weight(token)

    return normalize_vector(vector)


def tokenize(text: str) -> list[str]:
    tokens = [
        token
        for token in re.findall(r"[a-zA-Z][a-zA-Z0-9_+-]{2,}", text.lower())
        if token not in STOPWORDS
    ]
    expanded = list(tokens)

    if "asthma" in tokens or "respiratory" in tokens:
        expanded.extend(["health", "air", "heat", "respiratory"])
    if "monsoon" in tokens:
        expanded.extend(["flood", "rainfall", "drainage"])
    if "relocate" in tokens or "relocation" in tokens or "instead" in tokens:
        expanded.extend(["relocation", "tradeoffs", "migration"])
    if "green" in tokens or "vegetation" in tokens:
        expanded.extend(["green", "vegetation", "resilience"])

    return expanded


def token_weight(token: str) -> float:
    if token in {"heat", "flood", "health", "water", "coastal", "urban"}:
        return 1.35

    return 1.0


def normalize_vector(vector: list[float]) -> list[float]:
    magnitude = math.sqrt(sum(value * value for value in vector))

    if magnitude == 0:
        return vector

    return [value / magnitude for value in vector]


def cosine_similarity(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0

    return sum(left_value * right_value for left_value, right_value in zip(left, right))


def metadata_boost(
    chunk: KnowledgeChunk,
    *,
    location: str | None,
    hazard_types: list[str],
) -> float:
    chunk = chunk_with_promoted_metadata(chunk)
    metadata_values = searchable_metadata_text(chunk).lower()
    tags = {tag.lower() for tag in chunk.tags}
    score = 0.0

    for hazard in hazard_types:
        hazard_lower = hazard.lower()
        if hazard_lower in tags or hazard_lower in metadata_values:
            score += 0.05

    if location and location.lower() in metadata_values:
        score += 0.03

    return score
