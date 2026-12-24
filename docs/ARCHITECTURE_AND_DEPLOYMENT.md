# Future Cities AI — Architecture, Deployment & Operations Guide

## 1. System Architecture Overview

Future Cities AI is a geospatial urban climate adaptation decision-support platform focused on the **Greater Bengaluru Authority (GBA) 369-ward** pilot (5 City Corporations: Central, East, North, South, West).

```mermaid
flowchart LR
  subgraph Offline["Offline Preprocessing Pipelines (Reproducible Scripts)"]
    W1["WorldClim v2.1 CMIP6\n144 GeoTIFFs (4 SSPs x 3 GCMs)"] --> A1["bengaluru_climate\nParquet + Manifest"]
    W2["Landsat 8/9 C2 L2 + WorldCover\n+ WorldPop + GLO-30 DEM"] --> A2["bengaluru_lst Parquet\n+ Track A/B CatBoost .cbm"]
    W3["OSM Walking Network\n+ Parks & Hospitals"] --> A3["bengaluru_accessibility\nParquet + Manifest"]
    W4["GBA 369-Ward Gazette GeoJSON\n+ EPSG:32643 Intersection"] --> A4["bengaluru_gba_wards\nGeoJSON + Crosswalk Parquet"]
    A1 & A2 & A3 & A4 --> A5["bengaluru_adaptation_priority\n5,000-run Monte Carlo JSON"]
  end

  subgraph Runtime["Runtime Serving Layer (FastAPI + Next.js)"]
    API["FastAPI Backend (127.0.0.1:8000)\nCached Singletons + /health + /ready"]
    UI["Next.js 16 + Mapbox GL Frontend\n(/explore, /neighbourhood, /compare, /insights)"]
    LLM["Optional Gemini/OpenAI LLM\n(Deterministic Grounded Fallback)"]
  end

  A1 & A2 & A3 & A4 & A5 --> API
  API <--> UI
  API -. "Optional" .-> LLM
```

### Offline Preprocessing vs. Runtime Services
- **Offline (never executed on user HTTP requests):**
  - WorldClim CMIP6 GeoTIFF cropping & H3 r8 crosswalk export (`backend/scripts/export_bengaluru_climate_deployment_asset.py`)
  - Landsat C2 L2 ST_B10 harvesting, feature engineering, CatBoost Track A/B model freezing (`backend/scripts/freeze_stage6b_models.py`, `export_stage71_deployment_asset.py`)
  - Offline OSM walking-network shortest-path accessibility (`backend/scripts/prepare_bengaluru_accessibility.py`)
  - GBA 369-ward EPSG:32643 H3 r8 crosswalk (`backend/scripts/prepare_bengaluru_gba_wards.py`)
  - 5,000-run Dirichlet Monte Carlo + 4-SSP × 3-GCM sensitivity precomputation (`backend/scripts/prepare_bengaluru_adaptation_sensitivity.py`)
- **Runtime (FastAPI + Next.js):**
  - Serves checksum-verified compact Parquet/GeoJSON/JSON/`.cbm` deployment assets from `backend/data/deployment/` and `backend/models/bengaluru_lst/`.
  - **Zero runtime dependency on raw rasters (`backend/data/raw/`), experimental caches (`backend/data/cache/`), or live Overpass API calls.**
  - PostgreSQL/PostGIS (`DATABASE_URL`) is optional for legacy saved scenarios; an automatic 30-second unreachable-DB cooldown prevents connection-timeout stalls when running without a local Postgres instance.
  - External LLM (`GEMINI_API_KEY` / `OPENAI_API_KEY`) is optional; when omitted or unreachable, the Advisor seamlessly uses its deterministic grounded synthesis engine.

---

## 2. Deployment Asset Manifest (Required at Runtime)

| Bundle | Path | Purpose | Integrity |
|---|---|---|---|
| **GBA 369 Wards** | `backend/data/deployment/bengaluru_gba_wards/` | 369-ward GeoJSON, 5-corporation GeoJSON, 2,969-row EPSG:32643 H3 crosswalk Parquet | SHA-256 verified via `manifest.json` |
| **CMIP6 Climate** | `backend/data/deployment/bengaluru_climate/` | 4 SSPs × 3 GCMs × 4 periods × 12 months (`tmax`, `tmin`, `prec`) + 4,752-cell H3 crosswalk | SHA-256 verified via `manifest.json` |
| **Track B Static Features** | `backend/data/deployment/bengaluru_lst/` | 4,752-cell H3 r8 static features (WorldCover 2021, WorldPop 2020, GLO-30 DEM, descriptive morphology) | SHA-256 verified via `bengaluru_static_h3_r8_v1_manifest.json` |
| **Frozen LST Models** | `backend/models/bengaluru_lst/track_a_nowcasting_v1/` & `track_b_static_v1/` | Frozen CatBoost `.cbm` binaries, `feature_schema.json`, `model_card.json` | SHA-256 verified on load |
| **Walking Accessibility** | `backend/data/deployment/bengaluru_accessibility/` | Precomputed 2026 OSM walking-network connectivity + park/hospital shortest-path distances | SHA-256 verified via `manifest.json` |
| **Sensitivity Asset** | `backend/data/deployment/bengaluru_adaptation_priority/` | Precomputed 5,000-run uniform (`seed=42`) & constrained (`seed=142`) Dirichlet + 4-SSP × 3-GCM JSON (`518.5 KB`) | SHA-256 verified via `manifest.json` |

---

## 3. Clean-Environment Setup & Startup

### Prerequisites
- **Python:** `3.12+` (verified on `3.12.5`)
- **Node.js:** `20.19+ LTS` (required for Next.js 16 & Chrome DevTools MCP)
- **Mapbox public token:** `NEXT_PUBLIC_MAPBOX_TOKEN` in `frontend/.env.local`

### Backend Setup & Run
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### Frontend Setup & Run
```powershell
cd frontend
npm install
Copy-Item .env.example .env.local
# Edit frontend/.env.local to set NEXT_PUBLIC_MAPBOX_TOKEN
npm run build
npm run start
```

### Health & Readiness Checks
- **Liveness:** `GET http://127.0.0.1:8000/health` → `200 {"status": "ok"}`
- **Readiness:** `GET http://127.0.0.1:8000/ready` → `200 {"status": "ready", "assets": {...}, "llm_configured": ...}` (returns `503` if any required deployment manifest or model binary is missing).

### Operational Observability
- Every non-`/health` request emits a structured JSON log line (`event`, `request_id`, `method`, `path`, `status_code`, `latency_ms`) and attaches `X-Request-ID` and `X-Process-Time-Ms` response headers.
- Sensitive fields (API keys, request bodies, prompts) are never logged.
- Unhandled server errors return a sanitized JSON `500` payload with `request_id` and never expose Python stack traces.

---

## 4. Troubleshooting Guide

| Symptom | Cause | Fix |
|---|---|---|
| `GET /ready` returns `503 degraded` | One or more files under `backend/data/deployment/` or `backend/models/bengaluru_lst/` are missing | Verify all 5 deployment bundles and both `.cbm` models are present; inspect the `assets` map in `/ready`. |
| First ward request after restart takes ~20–30s | One-time in-memory cold-start loading of H3 grid, WorldCover/WorldPop/climate Parquets, and crosswalks | Normal one-time warmup per worker process; subsequent warm requests complete in `< 20 ms`. |
| Advisor returns `deterministic_grounded` instead of LLM | `GEMINI_API_KEY` / `OPENAI_API_KEY` not set or LLM unreachable | Expected safe fallback — responses remain fully grounded in Stage 6–8 evidence. |
| Mapbox tiles fail to load | Missing or invalid `NEXT_PUBLIC_MAPBOX_TOKEN` | Set a valid Mapbox public token in `frontend/.env.local` and rebuild (`npm run build`). |
| CORS error from non-localhost frontend | Origin not listed in `ALLOWED_ORIGINS` | Set `ALLOWED_ORIGINS=https://your-domain.example` in `backend/.env`. |
