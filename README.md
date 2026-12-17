# Future Cities AI — Urban Climate Adaptation & Risk Intelligence Platform

**Future Cities AI** is an urban climate adaptation and risk intelligence platform designed to identify neighbourhood-level climate vulnerabilities, quantify environmental and population exposure, and eventually prioritise urban adaptation interventions.

Its initial geographical focus is **Bengaluru** (Bengaluru Urban administrative boundary), built as a high-resolution **H3** analytical platform with a **Next.js / React / TypeScript** frontend and a **FastAPI / Python** backend.

---

## Current Architecture & Implementation Status

### Technology Stack (Implemented in Repository)
- **Frontend:** Next.js 16, React, TypeScript, Mapbox GL JS (`frontend/`).
- **Backend:** FastAPI, Python 3.12, Pydantic v2 (`backend/app/`).
- **Database Foundation:** PostgreSQL / PostGIS schema and SQLAlchemy models (`backend/app/db/`), optional at runtime with local file fallbacks.
- **Spatial Indexing & Geospatial Processing:** Uber H3 (`h3`), `rasterio`, `numpy`, `pandas`, `pyarrow`, `shapely`, `osmnx`, `networkx`.
- **Satellite & Environmental Pipelines:** Microsoft Planetary Computer STAC + windowed Cloud Optimized GeoTIFF (COG) Landsat 8/9 Collection 2 Level-2 (`ST_B10`), local 10m ESA WorldCover 2021 v200 zonal aggregation, and ~100m WorldPop 2020 baseline population aggregation.
- **Offline ML Experimentation Pipeline:** `scikit-learn` (Ridge) and `catboost` (CatBoostRegressor) with strict nested spatially grouped (`h3_parent_r5`) and spatio-temporal validation (`backend/scripts/`).

### Capability Maturity Matrix

| Capability | Status | Details |
|---|---|---|
| Canonical Bengaluru H3 Grid (`r6`–`r9`, `4,752` cells at `r8`) | **Implemented** | `backend/app/services/urban_grid.py`, `GET /api/urban-grid` |
| 10m ESA WorldCover 2021 Zonal Aggregation + Tree-Canopy Separation | **Implemented** | Strip-windowed exact pixel histograms (`urban_environment.py`, `GET /api/urban-environment`) |
| ~100m WorldPop 2020 Baseline Population Aggregation | **Implemented** | Clipped Bengaluru raster (`population_data.py`, `scripts/prepare_worldpop_bengaluru.py`) |
| WorldClim v2.1 CMIP6 Future Climate Sampling (`2.5 arc-min` / ~4.5 km) | **Implemented** | `urban_climate.py`, `GET /api/urban-climate` |
| Unified H3 Join, IPCC Vulnerability Screening, UTCI Biometeorology & RC Living-Room Simulator | **Implemented** | `urban_intelligence.py`, `urban_vulnerability.py`, `GET /api/urban-vulnerability` |
| Live 15-min Hyper-Local Bengaluru Weather Nowcast (Open-Meteo) | **Implemented** | `urban_weather.py`, `GET /api/urban-weather` |
| Gemini-First RAG Climate Advisor (`POST /api/advisor/query`) | **Implemented** | Grounded in H3 evidence + Bengaluru policy/research chunks (`llm_client.py`, `advisor_engine.py`) |
| Bengaluru Mapbox GL JS Workspace & H3 Cell Inspector | **Implemented** | `frontend/app/map/page.tsx`, `frontend/components/BengaluruH3Inspector.tsx` |
| Landsat 8/9 C2 L2 `ST_B10` Windowed COG Pipeline & 2021–2025 Harvest | **Implemented** | `urban_lst.py`, `scripts/prepare_bengaluru_landsat_lst.py` (`79,997` obs cached locally) |
| Offline Bengaluru LST ML Pipeline (Feature Builder + Nested HPO) | **Implemented (Research / Offline)** | `urban_lst_features.py`, `train_bengaluru_lst_model.py`, `tune_bengaluru_lst_models.py` — **not** integrated into production API/UI |
| Persistent OSMnx Walking Network Cache (`urban_network.py`) | **Partially Implemented** | Code, GraphML persistence logic, and unit tests exist; local Bengaluru GraphML cache is not pre-built offline |
| Copernicus DEM GLO-30 Elevation (`urban_environment.py`) | **Partially Implemented** | Remote COG sampling hook exists but is disabled by default (`REMOTE_ENVIRONMENTAL_FEATURES_ENABLED=false`) and `0%` cached locally |
| H3 Flood Hazard / Water Stress / Air Quality Layers | **Planned** | Explicitly returned as `Unavailable` (rainfall alone is not a flood map) |
| Stage 3 Enriched ML Features (Landsat Optical Indices, Local DEM, OSM Morphology) & SHAP | **Planned** | Next roadmap phase — not yet implemented |

---

## Bengaluru Scientific & Data Pipeline

1. **Spatial Grid (`H3 r8`):** The canonical Bengaluru Urban polygon (`bangalore_urban.geojson`) tessellates into **`4,752` H3 `r8` cells** (mean area `0.759 km²`). H3 is a common analytical join grid; it does not increase the native resolution of source datasets.
2. **ESA WorldCover 2021 (`10m` native) Zonal Aggregation:** Full-polygon pixel histograms (`43,126,045` valid 10m pixels across `4,752` cells, zero double-counting) separate overhead **`tree_cover_fraction`** (`10`) from **`built_up_fraction`** (`50`), **`cropland_fraction`** (`40`), **`grassland_fraction`** (`30`), **`bare_land_fraction`** (`60`), **`water_fraction`** (`80`), and **`other_land_cover_fraction`** (`20, 70, 90, 95, 100`, with **`shrubland_fraction`** preserved separately and never labeled `"unknown"`). Downstream shade/cooling calculations use `tree_cover_fraction` rather than equating dry cropland or shrubland with tree canopy.
3. **WorldPop 2020 (`~100m` native):** Baseline population counts aggregated into `population_density_per_km2` (`99.98%` cell coverage; `1` missing cell preserved as `NaN`, never turned into `0`).
4. **Landsat 8/9 Collection 2 Level-2 Surface Temperature (`ST_B10`):**
   - Discovered via Microsoft Planetary Computer STAC (`WRS 144/051`, Tier 1, `2021–2025`, pre-monsoon March–May, `eo:cloud_cover <= 30%`) and read via Bengaluru-windowed COG HTTP range requests (`[2246 × 2444]` pixels in `EPSG:32643`, never downloading full scenes).
   - Converted with official USGS scaling: `ST(K) = DN × 0.00341802 + 149.0`, `ST(°C) = ST(K) - 273.15`.
   - Quality-controlled via `QA_PIXEL` (bits 0–5), `QA_RADSAT` (Bit 11 terrain occlusion only — TIRS is not affected by radiometric saturation), `ST_QA <= 3.5 K`, `ST_CDIST >= 0.20 km`, physical range `5–70 °C`, per-cell valid fraction `>= 0.70`, and scene terrestrial usable fraction `>= 0.60`.
   - **Native thermal resolution disclosure:** Landsat TIRS native thermal resolution is **approximately 100m**, resampled onto the delivered **30m** UTM grid. Resampled 30m pixels are **not** independent thermal measurements; per-cell `approx_native_100m_footprint_count` is reported strictly as an area-equivalent estimate.
5. **Scene-Relative Daytime LST Anomaly (`delta_lst_median_c`):**
   - Computed per scene relative to the Bengaluru terrestrial median (`water_fraction <= 0.20`; water-heavy cells are excluded from the terrestrial baseline and evaluated separately as an out-of-distribution stress test).
   - **Critical variable distinction:** The ML target is **scene-relative daytime (~10:40 AM IST) radiometric Land Surface Temperature anomaly (`°C`)**. It is **NOT** 2m air temperature, **NOT** UTCI, **NOT** human thermal comfort, and **NOT** a future climate forecast.
6. **Offline Eight-Feature ML Pipeline:** Models `delta_lst_median_c` using `tree_cover_fraction`, `built_up_fraction`, `cropland_fraction`, `grassland_fraction`, `shrubland_fraction`, `bare_land_fraction`, `water_fraction`, and `log1p_population_density_per_km2` with Ridge and CatBoost under spatially grouped (`h3_parent_r5`) buffered and combined spatio-temporal validation.

---

## Completed Development Stages

### Stage 1A — Land-Cover Zonal Aggregation
- Upgraded ESA WorldCover 2021 extraction from 7-point subsampling to exact strip-windowed (`1024`-row) H3 polygon pixel histograms (`3.04 s` across `4,752` `r8` cells; exact match to direct H3-union raster mask across `43,126,045` pixels).
- Separated `tree_cover_fraction` from cropland, grassland, and shrubland across cooling, sensitivity, biometeorology, and indoor overheating calculations while preserving legacy `green_cover_fraction`.
- Added valid-pixel coverage diagnostics (`land_cover_valid_pixel_fraction`, `< 50%` marked `unavailable=True`).

### Stage 1B — Landsat LST Extraction Pipeline
- Implemented `backend/app/services/urban_lst.py`, CLI `backend/scripts/prepare_bengaluru_landsat_lst.py`, and offline unit tests `backend/tests/test_urban_lst.py`.
- Implemented STAC pagination, Planetary Computer SAS token caching & 401/403 retry, official USGS `ST_B10` scaling, `QA_PIXEL` / `QA_RADSAT` (Bit 11 terrain occlusion) / `ST_QA` / `ST_CDIST` masking, terrestrial baseline gating, and atomic resumable per-scene caching under `backend/data/cache/lst/bengaluru/`.

### Stage 1C — Two-Scene Pilot & Full 2021–2025 Harvest
- Validated end-to-end COG streaming, quality gating, and resumability on a controlled two-scene pilot (`LC08_..._20240427_02_T1` & `LC09_..._20240505_02_T1`), then harvested all remaining eligible scenes (`37` discovered, **`19` accepted**, `18` rejected `< 60%` terrestrial coverage, **`0` failures**).
- Produced **`79,997` observations** across **`4,738` unique H3 `r8` cells** (`79,535` terrestrial observations across `4,702` cells + `462` water-heavy observations across `36` cells; `0` duplicates, `0` non-finite values; `153.41 MB` gitignored cache).

### Stage 2A — Feature Engineering & Validation Design
- Audited dataset integrity, exact H3 join coverage (`100%` WorldCover 2021, `99.98%` WorldPop 2020, `0%` local DEM/OSM), variance decomposition (`59.2%` between-cell spatial variance ceiling vs. `40.8%` within-cell temporal variability), and spatial grouping (`H3 parent r5`: `22` groups, ~`20%` fold balance).
- Designed the 8-feature allowlist, forbidden-column leakage guards, inductive training-only scene baselines, and spatial/temporal/spatio-temporal evaluation protocol.

### Stage 2B — Initial Baseline Modelling
- Implemented `urban_lst_features.py`, `prepare_bengaluru_lst_features.py`, `train_bengaluru_lst_model.py`, and `test_urban_lst_ml.py`.
- Evaluated Zero-anomaly, Ridge (`RidgeCV`, 5 alphas), and fixed CatBoost (`depth=6, iterations=500, lr=0.05, l2=5`) across stored/inductive `r5`, 2-ring buffered `r5` (`min dist = 2.411 km`), `r6`, LOYO temporal, 2025 forward, combined 2025 spatio-temporal, and water-heavy OOD stress tests.
- Confirmed strong signal over Zero (`RMSE 2.25 °C` vs `2.81 °C` on buffered spatial `r5`), but revealed mild spatial overfitting in untuned `depth=6` CatBoost on buffered spatial and combined 2025 splits.

### Stage 2C — Systematic Nested Hyperparameter Optimisation
- Implemented `tune_bengaluru_lst_models.py` and `test_urban_lst_stage2c.py`.
- Evaluated **`136` Ridge candidates** (`17` log-spaced alphas `1e-4..1e4` × `8` preprocessing variants) and **`30` seeded random CatBoost candidates** (+ `10` narrowed Round-2 candidates on `2021–2024` inner CV) using strict nested 5-outer × 3-inner `h3_parent_r5` spatial CV with inner-only early stopping (`50` rounds) and zero `2025` observations in tuning.
- **Verified Stage 2C Benchmarks** (`79,535` terrestrial obs, `4,702` H3 `r8` cells, `19` scenes, `8` core features):

| Evaluation | Zero RMSE | Ridge RMSE (`R²`) | CatBoost RMSE (`R²`) | Fold RMSE Std (Ridge / CB) |
|---|---:|---:|---:|---:|
| **Buffered spatial `r5` (inductive, 2-ring, `2.41 km` min gap)** | `2.8149 °C` | **`2.2530 °C`** (`0.3574`) | **`2.2390 °C`** (`0.3654`) | `±0.1960` / `±0.1901 °C` |
| **Combined 2025 spatio-temporal (`2021–2024` → `2025`, unseen `r5`)** | `2.3928 °C` | **`2.1798 °C`** (`0.1688`) | **`2.1656 °C`** (`0.1796`) | `±0.1815` / `±0.1505 °C` |

- **Key finding:** Regularising CatBoost (`depth=5`, `l2_leaf_reg=10`, early-stopped at `130` trees instead of `500`) fixed its Stage 2B overfitting (`-0.0368 °C` on Combined 2025), but **Ridge and CatBoost are effectively tied**: the `0.014 °C` pooled RMSE difference is ~10–14× smaller than fold-to-fold standard deviation (`±0.15–0.19 °C`), fold wins are split (`3/5` Ridge buffered, `3/5` CatBoost combined 2025), and Ridge retains slightly higher within-scene Spearman correlation (`0.594` vs `0.587` buffered; `0.480` vs `0.471` combined 2025). **The current 8-feature representation—not model architecture or hyperparameters—is the primary bottleneck.**

---

## Scientific Integrity & Current Limitations

1. **LST is not air temperature:** Landsat `ST_B10` measures daytime (~10:40 AM IST) radiometric surface skin temperature, not 2m air temperature, UTCI, or human thermal comfort.
2. **Scene-relative anomalies are not cross-date absolute comparisons:** `delta_lst_median_c` removes synoptic baseline swings (`34.9–48.3 °C` across scenes) and cannot be interpreted directly as absolute temperatures across dates.
3. **Observational associations are not causal estimates:** Model weights/predictions reflect spatial correlations in Bengaluru and do not establish causal cooling effects of urban interventions.
4. **Native vs. resampled thermal resolution:** Landsat TIRS native resolution is ~100m (resampled to 30m); H3 `r8` cells represent ~75 area-equivalent 100m footprints, not 830 independent thermal measurements.
5. **WorldCover & WorldPop temporal limitations:** Static `2021` ESA WorldCover and `2020` WorldPop features do not capture 2022–2025 peripheral urban conversion, contributing to lower `2025` forward generalisation (`R² ≈ 0.17–0.18`).
6. **OSM completeness & historical coverage:** OpenStreetMap data reflects a current snapshot with uneven peripheral coverage and is not yet cached offline for Bengaluru ML training.
7. **Not yet ready for production ML deployment:** Neither Ridge nor CatBoost has demonstrated sufficiently strong out-of-space/out-of-time (`2025`) generalisation on the 8-feature set to integrate ML LST predictions into user-facing vulnerability scores.
8. **Unmodelled physical processes:** The 8 static features omit topography (elevation/slope), building height/urban canyon geometry, surface albedo/emissivity, and scene-matched vegetation/moisture state (`40.8%` of terrestrial variance is within-cell scene-to-scene variability).

---

## Upcoming Roadmap — Stage 3 (Planned, Not Yet Implemented)

1. **Stage 3A — Feature-source feasibility audit:** Audit availability, resolution, temporal alignment, and licensing of candidate physical features for Bengaluru.
2. **Scene-matched Landsat optical indices:** Extract per-scene NDVI, NDBI, and NDWI/albedo proxies directly from the same Landsat 8/9 C2 L2 scenes to capture phenology, moisture, and 2021–2025 land-use change.
3. **Copernicus DEM terrain features:** Cache local 30m Copernicus DEM GLO-30 over Bengaluru and compute zonal elevation, slope, and topographic position per H3 `r8` cell.
4. **Urban morphology from OSM:** Persist Bengaluru OSM building/road morphology caches and evaluate temporal-mismatch risks explicitly.
5. **Controlled feature ablations:** Evaluate each feature group incrementally under identical buffered spatial `r5` and combined 2025 spatio-temporal nested CV.
6. **Model interpretation & evaluation:** Run SHAP and residual diagnostics only after achieving meaningful out-of-sample generalisation gains.

---

## Repository Layout

```text
future-cities-ai/
├── README.md                              # Project overview, pipeline, stages, benchmarks, roadmap
├── PROJECT_CONTEXT.md                     # Portable architecture & scientific context for coding agents
├── IMPLEMENTATION_STATUS.md               # Current handover: metrics, artefacts, tests, next task
├── AGENTS.md                              # Agent workflow & scientific integrity rules
├── frontend/                              # Next.js 16 + React + TypeScript + Mapbox GL JS
├── backend/
│   ├── app/
│   │   ├── main.py                        # FastAPI application & router registration
│   │   ├── api/routes/                    # Thin HTTP route controllers
│   │   ├── db/                            # Optional PostgreSQL/PostGIS SQLAlchemy models
│   │   ├── models/schemas.py              # Pydantic request/response contracts
│   │   └── services/
│   │       ├── urban_grid.py              # Canonical Bengaluru H3 grid
│   │       ├── urban_environment.py       # Stage 1A: 10m WorldCover zonal + WorldPop 2020
│   │       ├── urban_lst.py               # Stage 1B: Landsat C2 L2 ST_B10 windowed COG pipeline
│   │       ├── urban_lst_features.py      # Stage 2B: ML feature join & allowlist validator
│   │       ├── urban_vulnerability.py     # IPCC indices, UTCI biometeorology, Living-Room RC model
│   │       ├── urban_intelligence.py      # Unified H3 feature join
│   │       ├── urban_climate.py           # WorldClim CMIP6 future climate sampling
│   │       ├── urban_network.py           # OSMnx walking graph & amenity proximity
│   │       ├── urban_weather.py           # Live 15-min Open-Meteo hyper-local nowcast
│   │       └── advisor_engine.py / llm_client.py / rag_*.py
│   ├── scripts/
│   │   ├── prepare_bengaluru_landsat_lst.py   # Stage 1B/1C Landsat ST_B10 harvest CLI
│   │   ├── prepare_bengaluru_lst_features.py  # Stage 2B ML feature dataset builder CLI
│   │   ├── train_bengaluru_lst_model.py       # Stage 2B baseline training & validation CLI
│   │   ├── tune_bengaluru_lst_models.py       # Stage 2C strict nested HPO CLI
│   │   └── prepare_worldpop_bengaluru.py      # WorldPop 2020 clip utility
│   └── tests/                             # Offline unit & API test suites
└── docs/                                  # Historical design & vision notes
```

---

## Quick Start & Testing

### Backend (FastAPI)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
# Optional ML experimentation dependencies (Stage 2B/2C):
pip install scikit-learn catboost
copy .env.example .env
uvicorn app.main:app --reload
```

### Frontend (Next.js)

```powershell
cd frontend
npm install
npm run dev
```

### Offline Tests (From Repository Root)

```powershell
# Stage 1B + Stage 2B + Stage 2C offline LST & ML tests
.\backend\.venv\Scripts\python.exe -m unittest discover -s backend/tests -t backend -p "test_urban_lst*.py" -v

# Bengaluru H3 pilot & population tests
.\backend\.venv\Scripts\python.exe -m unittest discover -s backend/tests -t backend -p "test_urban_environment.py" -v
.\backend\.venv\Scripts\python.exe -m unittest discover -s backend/tests -t backend -p "test_urban_vulnerability.py" -v
.\backend\.venv\Scripts\python.exe -m unittest discover -s backend/tests -t backend -p "test_population_data.py" -v
```
