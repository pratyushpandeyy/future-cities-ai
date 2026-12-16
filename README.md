# Future Cities AI — High-Resolution Urban Climate Intelligence Platform

**Future Cities AI** is an end-to-end geospatial climate-vulnerability, biometeorology, and AI advisory platform built with **Next.js (Mapbox GL JS)** and **FastAPI (Python)**.

Rather than treating climate risk as a coarse city-wide average, Future Cities AI ships a deep **Bengaluru High-Resolution H3 Climate-Vulnerability Pilot** alongside a global scenario engine—joining **CMIP6 climate projections**, **10m ESA WorldCover land cover**, **100m WorldPop 2020 population exposure**, **OpenStreetMap walking street networks**, **live 15-minute Open-Meteo hyper-local rain & temperature nowcasts**, **physical UTCI / Wet-Bulb biometeorology**, a **KIT-inspired "Living Room" indoor overheating & cool-roof simulator**, and a **Gemini-first RAG Climate Advisor**.

---

## Key Capabilities Built

### 1. Bengaluru High-Resolution H3 Pilot (Neighborhood Analytical Grid)
- **Canonical H3 Grid (`GET /api/urban-grid`)**: Resolves the Bengaluru Urban administrative boundary and tessellates it into stable H3 hexagons (default `r6` / `r7`, configurable `r6`–`r9`) with polygons and centroids.
- **Persistent OSMnx Street & Amenity Graph (`GET /api/urban-network`)**: Builds an OpenStreetMap walking network for Bengaluru, computes per-cell road density, intersection density, average node degree, dead-end counts, connectivity score, and geodesic distances to nearest hospitals and parks. Persists atomically to a versioned GraphML cache (`backend/data/cache/urban_network/bengaluru_walk_network_v1.graphml` + `.pois.json`) with 4-tier load precedence (`@lru_cache` → persisted GraphML → live OSMnx build → graceful `network_unavailable`).
- **10m Land Cover & 100m Baseline Population (`GET /api/urban-environment`)**:
  - Samples **ESA WorldCover 2021 (10m native)** across deterministic 7-point patterns inside each H3 cell (`green_cover_fraction`, `built_up_fraction`, `water_fraction`, `bare_land_fraction`, dominant land cover, land-cover entropy, and derived imperviousness/green-buffer/heat-retention proxies).
  - Aggregates **WorldPop 2020 UN-adjusted (~100m native)** population count rasters clipped to Bengaluru (`scripts/prepare_worldpop_bengaluru.py`) into per-cell `estimated_population` and `population_density_per_km2`.
- **CMIP6 Future Climate Exposure (`GET /api/urban-climate`)**: Bulk-samples **WorldClim v2.1 CMIP6 (2.5 arc-min / ~4.5 km native)** `tmax`, `tmin`, and `precipitation` rasters across SSP2-4.5 / SSP5-8.5 for 20-year climatological periods (e.g., `2041-2060` for `year=2050`).
- **Unified Feature Join (`GET /api/urban-intelligence`)**: Joins Grid, Network, Land Cover, Population, and Future Climate strictly by `h3_cell_id` (never by array index) with per-cell and aggregate completeness reporting (`join_summary`).

### 2. IPCC-Framed Vulnerability Engine, Biometeorology & "Living Room" Simulator (`GET /api/urban-vulnerability`)
- **Interpretable Component Indices**:
  - `heat_hazard_index` (Hazard — WorldClim CMIP6 `future_tmax_c` / `future_tmin_c`)
  - `heat_sensitivity_proxy_index` (Sensitivity proxy — 10m ESA WorldCover surface composition)
  - `green_cooling_capacity_index` (Adaptive capacity proxy — 10m green/blue cover + OSM park proximity)
  - `network_accessibility_index` (Adaptive capacity proxy — OSM connectivity + geodesic hospital/park access)
  - `population_exposure_index` (Exposure — WorldPop 2020 baseline density)
  - `flood_hazard_index` (Intentionally marked `Unavailable` because macro-scale rainfall alone is not a hydrological flood-inundation map)
- **Weight-Sensitivity & Rank Stability**: Evaluates `composite_heat_vulnerability` under 3 transparent weight regimes (`balanced_default`, `hazard_dominant`, `micro_form_dominant`), automatically renormalizes if any dimension is unavailable, and computes pairwise **Spearman rank-stability correlation** across cells.
- **Outdoor Biometeorology (Physical °C Metrics)**:
  - **Psychrometric Wet-Bulb Temperature ($T_w$)** via the Stull (2011) equation.
  - **Mean Radiant Temperature ($T_{\text{mrt}}$)** contrasting unshaded impervious street canyons vs. tree-canopy shade from 10m WorldCover fractions.
  - **Universal Thermal Climate Index (UTCI, °C)** (unshaded, tree-shaded, and cell-effective UTCI + official stress category + canopy cooling $\Delta\text{UTCI}$ + nocturnal Urban Heat Island $\Delta T_{\text{UHI}}$).
- **KIT-Inspired "Living Room" Indoor Overheating & Cool-Roof Simulator**:
  - First-order RC building envelope thermal balance model across **4 Bengaluru building archetypes**:
    1. `top_floor_uninsulated_rcc` (Top-Floor Uninsulated RCC Flat-Roof Apartment, $\alpha = 0.25$)
    2. `metal_sheet_informal_roof` (Tin / Metal-Sheet Roof Low-Income Home, $\alpha = 0.20$)
    3. `shaded_middle_floor_masonry` (Shaded Middle/Ground-Floor Masonry Home, $\alpha = 0.35$)
    4. `bcarp_cool_roof_retrofit` (BCARP 2023 Cool-Roof + Cross-Ventilated Retrofit, $\alpha = 0.75$)
  - Estimates peak indoor operative temperature (°C) without AC, nighttime indoor temperature (°C), sleep-disruption hours above the WHO $26^\circ\text{C}$ threshold, and cooling savings ($-\Delta^\circ\text{C}$) from a BCARP cool-roof and street-tree intervention.

### 3. Live Hyper-Local Bengaluru Weather Nowcast (`GET /api/urban-weather`)
- Queries **Open-Meteo's multi-point live weather API** (15-minute resolution) across Bengaluru H3 centroids to detect neighborhood-level spatial rain divergence (e.g., rain falling in Whitefield while Jayanagar stays dry), live 2m air temperature, apparent temperature, relative humidity, and precipitation/showers.

### 4. Grounded Gemini-First RAG Climate Advisor (`POST /api/advisor/query`)
- **LLM Client (`backend/app/services/llm_client.py`)**: Uses **Google Gemini (`GEMINI_API_KEY`, default `gemini-2.5-flash`)** as the primary LLM provider, with optional OpenAI fallback (`OPENAI_API_KEY`) and deterministic structured template fallback when offline or unconfigured.
- **Bengaluru Scientific & Policy RAG Store**: Vector/hybrid retrieval over curated climate-science chunks including Bengaluru-specific policy and research documents:
  - **Bengaluru Climate Action and Resilience Plan (BCARP 2023)** — BBMP / WRI India
  - **IISc Urban Heat Island & Tree Canopy Studies** (Prof. T.V. Ramachandra et al.)
  - **Bengaluru Valley-System Hydrology & Raja Kaluve Drainage**
  - **KSNDMC Hyper-Local Weather & Urban Microclimate Observations**
- **Strict Grounding**: Attaches the queried neighborhood's focal H3 cell measurements, vulnerability indices, biometeorology (UTCI & Wet-Bulb), living-room simulation estimates, and city-wide comparison cells directly into the advisor's structured evidence payload.

### 5. Interactive Mapbox GL JS Frontend (Bengaluru-First Workspace)
- **Bengaluru-First Default View**: Home and `/map` default directly into Bengaluru with sub-millisecond seeded neighborhood autocomplete (`Whitefield`, `Koramangala`, `Indiranagar`, `Jayanagar`, `Hebbal`, `Electronic City`, etc.) and fast local boundary resolution.
- **H3 Hexagonal Map Overlay & Inspector (`BengaluruH3Inspector.tsx`)**:
  - Toggleable H3 resolution (`r6` / `r7`) and 8 interactive choropleth layers: Composite Thermal Vulnerability, Surface Heat Sensitivity (10m), Green & Blue Cooling (10m), Future Macro Heat Hazard (2.5m), Street & Hospital Access, Population Exposure (2020), Live Rain Nowcast, and Live Temp Nowcast.
  - Clicking any H3 hexagon opens the **H3 Cell Evidence Inspector** showing composite score, Outdoor Biometeorology (Sun vs. Tree-Shaded UTCI & Wet-Bulb °C), interactive 4-archetype **Living-Room Overheating & Cool-Roof Simulator**, weight-sensitivity spread, all IPCC component indices, raw measurements with native resolution/provenance, and live Open-Meteo nowcast.

---

## Architecture & Repository Layout

```text
future-cities-ai/
├── frontend/                              # Next.js 16 + React + TypeScript + Mapbox GL JS
│   ├── app/
│   │   ├── page.tsx                       # Bengaluru-first landing & climate workspace
│   │   └── map/page.tsx                   # Full interactive Mapbox + H3 Pilot + Advisor UI
│   ├── components/
│   │   ├── MapboxView.tsx                 # Mapbox GL JS renderer + H3 GeoJSON choropleth
│   │   ├── BengaluruH3Inspector.tsx       # H3 layer dock, UTCI card, Living-Room Simulator
│   │   └── SearchScenarioBar.tsx          # Fast place autocomplete & scenario controls
│   └── lib/api/                           # Typed API client & fallback mocks
├── backend/                               # FastAPI + Python 3.12
│   ├── app/
│   │   ├── main.py                        # FastAPI app & router registration
│   │   ├── models/schemas.py              # Pydantic request/response contracts
│   │   ├── api/routes/                    # Thin HTTP route controllers
│   │   │   ├── urban_grid.py              # GET /api/urban-grid
│   │   │   ├── urban_network.py           # GET /api/urban-network
│   │   │   ├── urban_environment.py       # GET /api/urban-environment
│   │   │   ├── urban_climate.py           # GET /api/urban-climate
│   │   │   ├── urban_intelligence.py      # GET /api/urban-intelligence
│   │   │   ├── urban_vulnerability.py     # GET /api/urban-vulnerability
│   │   │   ├── urban_weather.py           # GET /api/urban-weather
│   │   │   ├── advisor.py                 # POST /api/advisor/query
│   │   │   └── ...                        # search, spatial, scenario, region, climate, rag
│   │   └── services/                      # Business logic, providers, physics & ML services
│   │       ├── urban_*.py                 # Bengaluru H3 pilot services
│   │       ├── population_data.py         # WorldPop 2020 zonal aggregation
│   │       ├── llm_client.py              # Gemini-first / OpenAI LLM client
│   │       ├── advisor_engine.py          # Grounded advisor orchestrator
│   │       ├── rag_*.py                   # Vector store, ranker, ingestion, retrieval
│   │       ├── climate_data/              # Multi-provider broker (WorldClim, NASA NEX, ERA5)
│   │       ├── component_indices/         # Modular global climate component indices
│   │       └── evidence/                  # Scientific evidence & citation builders
│   ├── data/knowledge/                    # Seeded RAG knowledge base & vector store
│   ├── scripts/                           # Dataset downloaders & WorldPop clip utility
│   └── tests/                             # Offline unit & API test suites
└── docs/                                  # Project vision, data storage, & RAG docs
```

---

## Quick Start

### 1. Backend Setup (FastAPI)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

Edit `backend/.env` as needed:

```env
# Primary LLM for the Climate Advisor (recommended)
GEMINI_API_KEY=your_gemini_api_key
GEMINI_MODEL=gemini-2.5-flash

# Optional secondary providers
# OPENAI_API_KEY=your_openai_key
# MAPBOX_GEOCODING_TOKEN=your_mapbox_token
# DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/future_cities_ai
```

Start the API server:

```powershell
uvicorn app.main:app --reload
```

API runs at `http://127.0.0.1:8000` (Swagger UI at `http://127.0.0.1:8000/docs`).

### 2. Frontend Setup (Next.js)

Create `frontend/.env.local` (never commit):

```env
NEXT_PUBLIC_MAPBOX_TOKEN=your_mapbox_token
NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000
```

Run the dev server:

```powershell
cd frontend
npm install
npm run dev
```

Frontend runs at `http://localhost:3000` (interactive map at `http://localhost:3000/map`).

---

## Local Data Preparation (Gitignored Runtime Caches)

Large rasters and GraphML files stay out of Git under `backend/data/raw/`, `backend/data/cache/`, and `backend/cache/`.

### WorldPop 2020 Clipped Bengaluru Raster (~1.5 MB clipped)

```powershell
cd backend
python scripts/prepare_worldpop_bengaluru.py --confirm-download
```

Writes `backend/data/cache/population/worldpop/bengaluru/worldpop_ind_ppp_2020_bengaluru.tif` and cleans up the full India raster automatically.

### WorldClim CMIP6 GeoTIFF Matrix

```powershell
cd backend
python scripts/download_worldclim_cmip6.py --dry-run
python scripts/download_worldclim_cmip6.py --models MPI-ESM1-2-HR --scenarios ssp245 --periods 2041-2060 --variables tmax tmin prec
```

### ESA WorldCover Tiles (10m)

```powershell
cd backend
python scripts/download_worldcover_bbox.py --cities bengaluru --confirm
```

### Rebuild RAG Knowledge & Vector Index

```powershell
cd backend
python scripts/ingest_climate_docs.py
```

---

## Core API Endpoints

| Endpoint | Purpose |
| :--- | :--- |
| `GET /health` | Health check |
| `GET /api/urban-grid?location=Bengaluru&resolution=6` | Canonical Bengaluru H3 grid polygons & centroids |
| `GET /api/urban-network?location=Bengaluru&h3_resolution=6` | OSMnx walking graph & hospital/park proximity per H3 cell |
| `GET /api/urban-environment?location=Bengaluru&h3_resolution=6` | 10m ESA WorldCover + 100m WorldPop 2020 per H3 cell |
| `GET /api/urban-climate?location=Bengaluru&year=2050&scenario=ssp245` | WorldClim CMIP6 future `tmax`/`tmin`/`prec` per H3 cell |
| `GET /api/urban-intelligence?location=Bengaluru&year=2050&scenario=ssp245` | Unified H3 join across all 5 layers with completeness stats |
| `GET /api/urban-vulnerability?location=Bengaluru&year=2050&scenario=ssp245` | IPCC component indices, composite vulnerability, UTCI biometeorology, & Living-Room simulator |
| `GET /api/urban-weather?location=Bengaluru&h3_resolution=6` | Live 15-min Open-Meteo multi-point rain & temperature nowcast |
| `POST /api/advisor/query` | Gemini-first RAG Climate Advisor grounded in H3 & global evidence |
| `GET /api/search?query=Whitefield` | Place autocomplete (instant seeded Bengaluru localities + geocoding) |
| `POST /api/spatial/resolve` | Unified place + boundary + climate grid resolution |
| `POST /api/scenario/score` | Global scenario scoring & livability calculation |
| `GET /api/region-boundary?location=Bengaluru` | Administrative boundary lookup (local GeoJSON / PostGIS) |

---

## Running Tests & Type Checks

### Backend Pilot & Core Tests

```powershell
# From repository root
.\backend\.venv\Scripts\python.exe -m unittest discover -s backend/tests -t backend -p "test_urban_*.py"
.\backend\.venv\Scripts\python.exe -m unittest discover -s backend/tests -t backend -p "test_population_data.py"
```

### Frontend TypeScript Check

```powershell
cd frontend
npx tsc --noEmit
```

---

## Scientific Integrity & Known Limitations

This platform enforces strict provenance and uncertainty disclosure:

1. **H3 is a join grid, not a super-resolution model**: WorldClim CMIP6 projections have a native resolution of **2.5 arc-minutes (~4.5 km)**; adjacent H3 cells within the same climate pixel share the macro-climate hazard signal, while neighborhood-scale variation is driven by 10m ESA WorldCover land cover, vector OSM street networks, and 100m WorldPop population density.
2. **Missing data is never turned into zero**: Unavailable layers are explicitly marked `unavailable: true` and omitted cleanly with transparent weight renormalization.
3. **Rainfall is not a flood map**: `flood_hazard_index` is explicitly `Unavailable` at H3 scale until DEM drainage-accumulation and hydrological inundation layers are integrated.
4. **Geodesic vs. route distance**: Hospital and park proximity in v1 uses straight-line geodesic distance (`distance_method: "geodesic"`), not shortest-path walking-network routing.
5. **Baseline vs. future demographics**: Population counts reflect **WorldPop 2020 baseline** exposure, not 2050 demographic projections.
6. **Parameterized physics vs. CFD/EnergyPlus**: Outdoor UTCI uses Stull (2011) wet-bulb temperature and a parameterized solar/canopy radiation budget; the "Living Room" indoor simulator uses a transparent first-order RC envelope model across 4 representative Bengaluru building archetypes rather than full 3D EnergyPlus/CFD simulation.
