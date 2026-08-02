# RAG Pipeline

Future Cities AI uses retrieval-augmented generation so climate explanations can cite local, trusted knowledge instead of relying only on the language model.

## Current Design

The v1 RAG system has three layers:

1. Semantic retrieval
   - File: `backend/app/services/rag_vector_store.py`
   - Store: `backend/data/knowledge/climate_vector_store.json`
   - Method: deterministic hashed text embeddings with cosine similarity.

2. Hybrid retrieval and reranking
   - File: `backend/app/services/rag_retrieval.py`
   - Ranker: `backend/app/services/rag_ranker.py`
   - Method: merge semantic candidates with keyword candidates, then rerank by semantic similarity, keyword overlap, metadata match, publisher trust, and credibility tier.

3. Keyword fallback
   - File: `backend/app/services/rag_retrieval.py`
   - Store: `backend/data/knowledge/climate_knowledge_index.json`
   - Used when the vector store is missing, corrupt, or returns no useful matches.

This is intentionally lightweight. It behaves like a local vector database without requiring Chroma, FAISS, Docker, or paid hosting. Later, `rag_vector_store.py` can be replaced by Chroma, pgvector, Pinecone, or another vector DB while keeping the API shape stable.

## Files

- `backend/app/services/rag_ingestion.py`
  Reads trusted local documents, chunks them, attaches metadata, writes the chunk index, and builds the vector store.

- `backend/app/services/rag_vector_store.py`
  Converts chunks and queries into numeric vectors, saves/loads the vector store, and returns semantic candidates by cosine similarity.

- `backend/app/services/rag_retrieval.py`
  Main retrieval service used by the advisor. It queries semantic retrieval, runs keyword retrieval, merges candidates, applies hybrid reranking, and falls back safely when the vector store is unavailable.

- `backend/app/services/rag_ranker.py`
  Scores candidate chunks using semantic score, keyword overlap, metadata match, and scientific credibility.

- `backend/scripts/ingest_climate_docs.py`
  CLI script to rebuild the knowledge index and vector store.

- `backend/app/api/routes/rag.py`
  FastAPI route for `POST /api/rag/query`.

## Supported Documents

Place trusted documents in:

```text
backend/data/knowledge/raw/
```

Supported formats:

- `.txt`
- `.md`
- `.pdf` if `pypdf` or `PyPDF2` is installed
- saved web article text files

The system does not scrape random webpages automatically.

## Metadata

Each chunk stores:

- `hazard`
- `geography`
- `climate_variable`
- `time_horizon`
- `publisher`
- `source_url`
- `publication_year`
- `credibility_tier`
- `source_title`
- `hazard_type`
- `chunk_id`

You can add a sidecar metadata file next to a document:

```text
backend/data/knowledge/raw/ipcc_heat_notes.md
backend/data/knowledge/raw/ipcc_heat_notes.md.json
```

Example sidecar:

```json
{
  "source_title": "IPCC Urban Heat Notes",
  "publisher": "IPCC",
  "source_url": "https://www.ipcc.ch/report/ar6/wg2/",
  "publication_year": 2022,
  "geography": "global",
  "hazard_type": "heat",
  "climate_variable": "temperature",
  "time_horizon": "future",
  "credibility_tier": "high"
}
```

## Supported Source Families

The seed knowledge base and metadata model are designed for:

- IPCC scientific assessment evidence
- NASA climate indicators
- WHO climate-health guidance
- Copernicus climate/reanalysis services
- NOAA climate extremes evidence
- City Climate Plans and local adaptation plans

For production use, save trusted source text into `backend/data/knowledge/raw/` and add sidecar metadata with the fields above. The ingestion script will chunk and index it.

## Rebuild Command

From the repo root:

```powershell
python backend/scripts/ingest_climate_docs.py
```

Or from `backend/`:

```powershell
python scripts/ingest_climate_docs.py
```

Outputs:

```text
backend/data/knowledge/climate_knowledge_index.json
backend/data/knowledge/climate_vector_store.json
```

## API

Endpoint:

```http
POST /api/rag/query
```

Request:

```json
{
  "query": "How does heat affect asthma risk in dense cities?",
  "location": "Mumbai",
  "hazard_types": ["heat", "health"],
  "top_k": 5
}
```

Older internal callers can still use:

```json
{
  "query_text": "How does heat affect asthma risk in dense cities?",
  "risks": ["heat", "health"],
  "max_chunks": 5
}
```

Response includes:

- `retrieved_chunks`
- `metadata`
- `relevance_score`
- `retrieval_mode`

`retrieval_mode` is:

- `hybrid`
- `keyword_fallback`

The response metadata also reports:

- semantic candidate count
- keyword candidate count
- reranking method
- supported trusted source families
- fallback reason if the vector store was unavailable

## Why This Matters

The AI advisor should not invent climate facts. The intended flow is:

```text
user question
-> RAG query
-> trusted climate chunks
-> numeric climate scores/features
-> AI explanation grounded in both text evidence and backend-computed values
```

This v1 is not a full scientific literature engine yet. It is a production-shaped local knowledge system: trusted chunks, typed metadata, semantic retrieval, hybrid reranking, and deterministic fallback. Later, `rag_vector_store.py` can be swapped for pgvector, Chroma, FAISS, Pinecone, or OpenAI embeddings without changing the advisor API.
