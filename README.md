# Future Cities AI — Urban Climate Adaptation & Risk Intelligence Platform

**Future Cities AI** is an evidence-backed urban climate adaptation and risk intelligence platform for the **Greater Bengaluru Authority (GBA) 369-ward** pilot (5 City Corporations: Central, East, North, South, West).

Built with a **Next.js 16 / React / TypeScript / Mapbox GL JS** map-first frontend and a **FastAPI / Python 3.12** backend, the platform integrates satellite thermal modelling, CMIP6 macro-climate projections, H3 resolution-8 spatial analytics, exact EPSG:32643 ward aggregation, a Monte Carlo-audited Adaptation Prioritisation Index, a deterministic Intervention Intelligence screening engine, and an evidence-grounded AI Climate Advisor.

---

## Documentation Index

- **[Architecture, Deployment & Operations](docs/ARCHITECTURE_AND_DEPLOYMENT.md)** — Offline vs. runtime separation, deployment asset manifest, clean-environment setup, `/health` & `/ready` probes, and troubleshooting.
- **[Scientific Methodology, Provenance & Limitations](docs/SCIENTIFIC_METHODOLOGY_AND_LIMITATIONS.md)** — Epistemic classification table (measured vs. model-derived vs. proxy vs. normative vs. unavailable) and full scientific guardrails.
- **[Municipal Demonstration & Technical Interview Guide](docs/DEMO_AND_INTERVIEW_GUIDE.md)** — Reproducible two-ward walkthrough (`Sampangirama Nagar` vs. `Uday Nagar`) and 12 technical Q&As.

---

## Implemented Capabilities (Stages 1–10)

| Capability | Status | Key Endpoints / Modules |
|---|---|---|
| **GBA 369-Ward Geography & Exact H3 r8 Crosswalk** | Implemented | `GET /api/urban-wards/boundaries`, `/grid-scores`, `/{ward_uid}`, `/corporations` |
| **Frozen Track A & Track B CatBoost ΔLST Models** | Implemented | `GET /api/urban-lst/models`, `/predictions`, `POST /predict-scene` (`4,702` eligible terrestrial H3 r8 cells) |
| **WorldClim v2.1 CMIP6 (4 SSPs × 3 GCMs + Median)** | Implemented | `GET /api/urban-climate` (`SSP1-2.6` to `SSP5-8.5`, 2021–2100, ~4.5 km native) |
| **Full-Grid H3 Vulnerability & Offline OSM Accessibility** | Implemented | `GET /api/urban-vulnerability/grid-scores`, `GET /api/urban-accessibility/grid-scores` |
| **Live Gridded Weather & Air Quality (Open-Meteo / CAMS)** | Implemented | `GET /api/environment/current` |
| **Adaptation Prioritisation Index + 5,000-Run Monte Carlo** | Implemented | `GET /api/adaptation-priority/wards`, `/{ward_uid}`, `/{ward_uid}/sensitivity`, `/corporations`, `/methodology` |
| **Intervention Intelligence (10-Intervention Evidence Library)** | Implemented | `GET /api/interventions`, `/wards/{ward_uid}`, `/wards/{ward_uid}/{id}/rationale`, `/compare` |
| **Integrated AI Decision Support Advisor (Stages 6–8 + RAG)** | Implemented | `POST /api/advisor/query` (ward diagnosis, intervention & cross-ward comparison, deterministic fallback) |
| **Map-First Frontend Workspace & Ward Dossier** | Implemented | `/explore`, `/neighbourhood?ward=<uid>`, `/compare`, `/insights`, `/` |
| **Operational Readiness & Structured Logging** | Implemented | `GET /health`, `GET /ready`, `X-Request-ID`, `X-Process-Time-Ms`, configurable `ALLOWED_ORIGINS` |

---

## Quick Start (Clean Environment)

See [docs/ARCHITECTURE_AND_DEPLOYMENT.md](docs/ARCHITECTURE_AND_DEPLOYMENT.md) for full details and troubleshooting.

### 1. Backend (`Python 3.12+`)
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```
Verify readiness: `http://127.0.0.1:8000/ready` → `{"status": "ready", ...}`

### 2. Optional Local PostGIS Spatial Foundation (Stages 14.1–14.3)
PostgreSQL/PostGIS is **optional** — the application runs fully without a database using its in-memory Shapely `STRtree` + `PyProj Geod` + Parquet/GeoJSON fallback. To enable GiST-indexed PostGIS point-in-polygon resolution and infrastructure proximity queries locally:

```powershell
# 1. Start PostGIS 16 (requires Docker Desktop)
docker compose up -d

# 2. Ensure backend/.env includes:
# DATABASE_URL=postgresql+psycopg://future_cities:future_cities_dev@localhost:5432/future_cities_ai

# 3. Idempotently load canonical administrative & H3 r8 polygons (6,937 geometries)
.\backend\.venv\Scripts\python.exe backend\scripts\load_postgis_bengaluru_geometries.py

# 4. Idempotently load Bengaluru infrastructure points (5,861 parks, hospitals/clinics, CAAQMS stations)
.\backend\.venv\Scripts\python.exe backend\scripts\load_postgis_bengaluru_infrastructure.py
```
Test unified spatial resolution & geodesic proximity (`resolution_backend: "postgis"` when running, or `"python_fallback"` when stopped):
- Point-in-polygon: `http://127.0.0.1:8000/api/spatial/point?lat=12.9756&lon=77.6066`
- Radius inventory (WGS84 geodesic, not walking distance): `http://127.0.0.1:8000/api/spatial/proximity/radius?lat=12.9756&lon=77.6066&radius_m=1500&category=park`
- Nearest facilities (GiST KNN): `http://127.0.0.1:8000/api/spatial/proximity/nearest?lat=12.9698&lon=77.75&category=healthcare&limit=5`
- Administrative / H3 area inventory: `http://127.0.0.1:8000/api/spatial/proximity/area?scope=gba_ward&unit_id=central_033`

### 3. Frontend (`Node 20.19+ LTS`)
```powershell
cd frontend
npm install
Copy-Item .env.example .env.local
# Add NEXT_PUBLIC_MAPBOX_TOKEN in frontend/.env.local
npm run build
npm run start
```
Open `http://localhost:3000/explore`.

---

## Core Scientific Guardrails

- **Track B ΔLST** is scene-relative daytime Landsat skin temperature anomaly (~10:30 AM LST), **not** 2m air temperature, UTCI, or human thermal comfort, and does not change with CMIP6 SSP controls.
- **CMIP6 projections** are 20-year regional climatologies (~4.5 km native); H3 r8 / ward aggregation does not create independent sub-4.5 km climate information.
- **WorldPop 2020** provides contextual population density (`people/km²`), **not** official ward census headcounts.
- **Adaptation Priority Index (`0.25H + 0.25E + 0.25S + 0.25A`)** is an initial normative decision-support index (not empirically calibrated) with separate data-completeness, weighting-sensitivity, and climate-scenario-sensitivity reporting.
- **Intervention Intelligence** provides deterministic suitability screening, **not** cooling-effectiveness (°C) predictions, cost estimates, or confirmed engineering feasibility.
