import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.services.rag_vector_store import DEFAULT_VECTOR_STORE_PATH, build_vector_store


BACKEND_ROOT = Path(__file__).resolve().parents[2]
KNOWLEDGE_DIR = BACKEND_ROOT / "data" / "knowledge"
SEED_PATH = KNOWLEDGE_DIR / "climate_advisor_seed.json"
RAW_DIR = KNOWLEDGE_DIR / "raw"
INDEX_PATH = KNOWLEDGE_DIR / "climate_knowledge_index.json"

SUPPORTED_TEXT_SUFFIXES = {".txt", ".md"}


def ingest_climate_documents(
    raw_dir: Path = RAW_DIR,
    index_output_path: Path = INDEX_PATH,
    vector_output_path: Path = DEFAULT_VECTOR_STORE_PATH,
    chunk_words: int = 160,
) -> dict[str, object]:
    """Build chunk JSON plus a local vector store from trusted climate documents."""

    seed_chunks = load_seed_chunks()
    raw_chunks, skipped_files = build_raw_chunks(raw_dir, chunk_words)
    chunks = [*seed_chunks, *raw_chunks]

    index_output_path.parent.mkdir(parents=True, exist_ok=True)
    index_output_path.write_text(json.dumps(chunks, indent=2), encoding="utf-8")
    vector_store = build_vector_store(chunks, output_path=vector_output_path)

    return {
        "index_output_path": str(index_output_path),
        "vector_output_path": str(vector_output_path),
        "seed_chunks": len(seed_chunks),
        "raw_chunks": len(raw_chunks),
        "total_chunks": len(chunks),
        "vector_records": vector_store["chunk_count"],
        "skipped_files": skipped_files,
    }


def load_seed_chunks() -> list[dict[str, object]]:
    if not SEED_PATH.exists():
        return []

    raw_chunks = json.loads(SEED_PATH.read_text(encoding="utf-8"))
    return [with_metadata(chunk, source="curated_seed") for chunk in raw_chunks]


def build_raw_chunks(
    raw_dir: Path,
    chunk_words: int,
) -> tuple[list[dict[str, object]], list[str]]:
    if not raw_dir.exists():
        return [], []

    chunks: list[dict[str, object]] = []
    skipped_files: list[str] = []

    for path in sorted(raw_dir.rglob("*")):
        if not path.is_file():
            continue

        if path.suffix.lower() in SUPPORTED_TEXT_SUFFIXES:
            text = path.read_text(encoding="utf-8", errors="ignore")
        elif path.suffix.lower() == ".pdf":
            text = read_pdf_text(path)
            if not text:
                skipped_files.append(str(path))
                continue
        else:
            continue

        normalized_text = normalize_text(text)
        if not normalized_text:
            skipped_files.append(str(path))
            continue

        metadata = read_sidecar_metadata(path, normalized_text)
        title = metadata["source_title"]

        for index, chunk_text in enumerate(split_text(normalized_text, chunk_words), start=1):
            chunk_metadata = {
                **metadata,
                "chunk_id": f"local-{path.stem}-{index:03d}",
            }
            chunks.append(
                {
                    "chunk_id": chunk_metadata["chunk_id"],
                    "title": title,
                    "text": chunk_text,
                    "source": {
                        "title": title,
                        "publisher": metadata["publisher"],
                        "year": metadata["publication_year"],
                        "url": metadata["source_url"],
                    },
                    "tags": infer_tags(f"{title} {chunk_text}"),
                    "metadata": chunk_metadata,
                },
            )

    return chunks, skipped_files


def read_pdf_text(path: Path) -> str:
    try:
        from pypdf import PdfReader  # type: ignore
    except ImportError:
        try:
            from PyPDF2 import PdfReader  # type: ignore
        except ImportError:
            return ""

    reader = PdfReader(str(path))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def read_sidecar_metadata(path: Path, text: str) -> dict[str, object]:
    sidecar_path = path.with_suffix(path.suffix + ".json")
    if sidecar_path.exists():
        metadata = json.loads(sidecar_path.read_text(encoding="utf-8"))
    else:
        metadata = {}

    title = str(metadata.get("source_title") or title_for(path, text))
    publisher = str(metadata.get("publisher") or "Local research note")
    publication_year = metadata.get("publication_year")

    return {
        "source_title": title,
        "publisher": publisher,
        "source_url": metadata.get("source_url"),
        "publication_year": publication_year,
        "geography": metadata.get("geography") or infer_geography(text),
        "hazard_type": metadata.get("hazard_type") or infer_primary_hazard(text),
        "climate_variable": metadata.get("climate_variable") or infer_climate_variable(text),
        "time_horizon": metadata.get("time_horizon") or infer_time_horizon(text),
        "credibility_tier": metadata.get("credibility_tier")
        or credibility_tier_for_publisher(publisher),
        "ingested_at": datetime.now(UTC).isoformat(),
    }


def with_metadata(chunk: dict[str, Any], source: str) -> dict[str, object]:
    existing_metadata = dict(chunk.get("metadata", {}))
    source_info = dict(chunk.get("source", {}))
    tags = [str(tag) for tag in chunk.get("tags", [])]
    hazard_type = first_known_hazard(tags) or infer_primary_hazard(chunk.get("text", ""))

    metadata = {
        "source_title": source_info.get("title") or chunk.get("title"),
        "publisher": source_info.get("publisher") or "Unknown",
        "source_url": source_info.get("url"),
        "publication_year": source_info.get("year"),
        "geography": existing_metadata.get("geography") or infer_geography(chunk.get("text", "")),
        "hazard_type": existing_metadata.get("hazard_type") or hazard_type,
        "climate_variable": existing_metadata.get("climate_variable")
        or infer_climate_variable(chunk.get("text", "")),
        "time_horizon": existing_metadata.get("time_horizon")
        or infer_time_horizon(chunk.get("text", "")),
        "credibility_tier": existing_metadata.get("credibility_tier")
        or credibility_tier_for_publisher(str(source_info.get("publisher") or "")),
        "evidence_type": existing_metadata.get("evidence_type")
        or infer_evidence_type(str(source_info.get("publisher") or ""), tags),
        "chunk_id": chunk.get("chunk_id"),
        **existing_metadata,
    }

    return {**chunk, "metadata": metadata}


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def title_for(path: Path, text: str) -> str:
    heading = re.search(r"^#\s+(.+)$", text, flags=re.MULTILINE)
    if heading:
        return heading.group(1).strip()

    return path.stem.replace("_", " ").replace("-", " ").title()


def split_text(text: str, chunk_words: int) -> list[str]:
    words = text.split()
    if not words:
        return []

    chunks = []
    stride = max(50, chunk_words - 30)
    for start in range(0, len(words), stride):
        chunk = " ".join(words[start : start + chunk_words]).strip()
        if len(chunk.split()) >= 30:
            chunks.append(chunk)

    return chunks


def infer_tags(text: str) -> list[str]:
    lowered = text.lower()
    keyword_tags = {
        "heat": ["heat", "temperature", "hot", "warming"],
        "flood": ["flood", "rainfall", "precipitation", "storm", "drainage"],
        "health": ["health", "asthma", "respiratory", "elderly", "children"],
        "water stress": ["water stress", "drought", "scarcity"],
        "green cover": ["vegetation", "green", "tree", "canopy"],
        "relocation": ["relocation", "migration", "habitability"],
        "urban": ["urban", "city", "district", "neighborhood"],
    }
    tags = [
        tag
        for tag, keywords in keyword_tags.items()
        if any(keyword in lowered for keyword in keywords)
    ]

    return tags or ["climate"]


def infer_primary_hazard(text: str) -> str:
    tags = infer_tags(text)
    return first_known_hazard(tags) or "multi_hazard"


def infer_climate_variable(text: str) -> str:
    lowered = text.lower()
    variable_keywords = {
        "temperature": ["temperature", "heat", "hot", "warming", "tmax", "tmin"],
        "precipitation": ["precipitation", "rainfall", "storm", "monsoon"],
        "humidity": ["humidity", "humid", "wet bulb", "vapor pressure"],
        "air_quality": ["air quality", "pollution", "ozone", "respiratory"],
        "vegetation": ["vegetation", "green", "tree", "canopy"],
        "water_stress": ["water stress", "drought", "scarcity", "dry period"],
        "sea_level": ["sea level", "storm surge", "coastal"],
    }

    for variable, keywords in variable_keywords.items():
        if any(keyword in lowered for keyword in keywords):
            return variable

    return "multi_variable"


def infer_time_horizon(text: str) -> str:
    lowered = text.lower()
    years = [int(match) for match in re.findall(r"\b(20[2-9][0-9]|2100)\b", lowered)]

    if years:
        earliest = min(years)
        latest = max(years)
        if earliest == latest:
            return str(earliest)
        return f"{earliest}-{latest}"

    if any(term in lowered for term in ["future", "projection", "scenario", "cmip6"]):
        return "future"

    if any(term in lowered for term in ["historical", "baseline", "observed"]):
        return "historical"

    return "not_specified"


def first_known_hazard(tags: list[str]) -> str | None:
    for tag in tags:
        if tag in {"heat", "flood", "water stress", "green cover", "health"}:
            return tag

    return None


def infer_geography(text: str) -> str:
    lowered = text.lower()
    geography_keywords = {
        "india": ["india", "bengaluru", "bangalore", "mumbai", "delhi", "chennai", "pune"],
        "europe": ["europe", "madrid", "paris", "manchester", "istanbul"],
        "coastal": ["coastal", "sea level", "storm surge"],
        "global": ["global", "worldwide", "cities"],
    }

    for geography, keywords in geography_keywords.items():
        if any(re.search(rf"\b{re.escape(keyword)}\b", lowered) for keyword in keywords):
            return geography

    return "global"


def infer_evidence_type(publisher: str, tags: list[str]) -> str:
    normalized = publisher.lower()
    tag_set = {t.lower() for t in tags}
    if "methodology" in tag_set or "shap" in tag_set or "delta_lst" in tag_set:
        return "methodology_note"
    if "city climate" in normalized or "c40" in normalized or "city climate plans" in tag_set:
        return "policy_plan"
    return "scientific_literature"


def credibility_tier_for_publisher(publisher: str) -> str:
    normalized = publisher.lower()

    if "ipcc" in normalized:
        return "tier_1_scientific_assessment"
    if "world health organization" in normalized or normalized == "who" or "lancet" in normalized:
        return "tier_1_public_health"
    if any(k in normalized for k in ("nasa", "noaa", "usgs", "epa", "wmo")):
        return "tier_1_scientific_agency"
    if "copernicus" in normalized or "worldclim" in normalized:
        return "tier_1_climate_service"
    if "landscape and urban planning" in normalized or "neurips" in normalized:
        return "tier_1_peer_reviewed"
    if "city climate" in normalized or "c40" in normalized:
        return "tier_2_city_plan"
    if any(name in normalized for name in ["un-habitat", "unep", "undrr", "world bank", "wri"]):
        return "tier_2_institutional_guidance"

    return "local_note_unverified"
