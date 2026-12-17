# Future Cities AI — Portable Project Context

This document provides self-contained architectural, scientific, and product context for any coding agent (Claude, Gemini, or others) working on **Future Cities AI**.

---

## 1. Product Vision & Target Users

- **Vision:** Build a scientifically honest, neighbourhood-resolution urban climate adaptation and risk intelligence platform rather than a superficial global city-average dashboard.
- **Initial Pilot Geography:** **Bengaluru** (canonical `Bengaluru Urban` administrative boundary, `backend/data/boundaries/bangalore_urban.geojson`, `3,608 km²`).
- **Target Users & Use Cases:**
  - **Urban planners & municipal resilience teams:** Identify neighbourhood heat hotspots, compare tree-canopy vs. impervious surface exposure, and prioritise adaptation interventions (e.g., cool roofs, urban forestry).
  - **Climate researchers & analysts:** Inspect transparent, provenance-tracked H3 environmental, population, climate, and satellite thermal datasets without black-box scoring.
  - **Residents & decision-makers:** Explore neighbourhood thermal risk, outdoor biometeorology, indoor overheating archetypes, and grounded AI climate explanations.

---

## 2. Current Architecture

- **Frontend (`frontend/`):** Next.js 16 + React + TypeScript + Mapbox GL JS. Defaults to Bengaluru with an interactive H3 choropleth overlay and cell inspector (`BengaluruH3Inspector.tsx`).
- **Backend (`backend/app/`):** FastAPI + Python 3.12 + Pydantic v2. Routes in `backend/app/api/routes/` are kept thin; all geospatial, physics, and data logic lives in `backend/app/services/`.
- **Database (`backend/app/db/`):** Optional PostgreSQL/PostGIS SQLAlchemy foundation (`DATABASE_URL`); local GeoJSON/raster/cache files allow full offline Bengaluru operation without a running database.
- **Common Analytical Grid:** Uber H3 (`urban_grid.py`). Default analytical resolution for the Bengaluru satellite ML pipeline is **H3 `r8`** (`4,752` cells, mean area `0.759 km²`).
- **Production vs. Research Separation:**
  - **Production API services:** `urban_grid.py`, `urban_environment.py`, `urban_climate.py`, `urban_network.py`, `urban_intelligence.py`, `urban_vulnerability.py`, `urban_weather.py`, `advisor_engine.py`, `llm_client.py`.
  - **Offline ML research pipeline (NOT wired into production APIs/UI yet):** `urban_lst.py`, `urban_lst_features.py`, `scripts/prepare_bengaluru_landsat_lst.py`, `scripts/prepare_bengaluru_lst_features.py`, `scripts/train_bengaluru_lst_model.py`, `scripts/tune_bengaluru_lst_models.py`.

---

## 3. Scientific Objectives

1. Construct a reproducible, quality-controlled Bengaluru dataset of **observed daytime satellite Land Surface Temperature anomalies (`ΔLST`)** at H3 `r8`.
2. Quantify how much intra-urban daytime `ΔLST` variation is explained by observable urban surface characteristics (land cover, population density, and in Stage 3: scene-matched optical indices, topography, and urban morphology) under **strict spatially and temporally blocked validation**.
3. Only integrate ML models into user-facing risk scores or adaptation prioritisation after models demonstrate defensible out-of-space and out-of-time generalisation.

---

## 4. Existing Data Sources & Provenance

| Dataset | Native Resolution | Reference Period | Local Status | Usage |
|---|---|---|---|---|
| **ESA WorldCover 2021 v200** (`N12E075_Map.tif`) | `10m` | `2021` | Cached locally (`100%` of Bengaluru `r8`) | Exact strip-windowed zonal pixel fractions (`tree_cover`, `built_up`, `cropland`, `grassland`, `shrubland`, `bare_land`, `water`, `other_land_cover`) |
| **WorldPop 2020 UN-adjusted** (`worldpop_ind_ppp_2020_bengaluru.tif`) | `~100m` | `2020` | Cached locally (`99.98%` of `r8`; `1` missing cell) | Zonal population count & density (`population_density_per_km2`) |
| **Landsat 8 & 9 Collection 2 Level-2 (`ST_B10`)** via Microsoft Planetary Computer STAC | **~100m native TIRS** (delivered resampled to `30m` UTM `EPSG:32643`) | `2021–2025` (March–May pre-monsoon) | `19` accepted scenes (`79,997` obs) cached locally under `backend/data/cache/lst/bengaluru/` | Supervised ML target (`delta_lst_median_c`, `delta_lst_mean_c`) |
| **WorldClim v2.1 CMIP6** | `2.5 arc-min` (~4.5 km) | Future `2021–2100` climatologies | Cached locally | Macro-climate future hazard in `urban_climate.py` (NEVER used as ML feature for 2021–2025 LST) |
| **Open-Meteo Live Weather** | Point API (15-min) | Live | Remote API | Hyper-local Bengaluru rain/temp nowcast (`urban_weather.py`) |
| **OpenStreetMap (OSMnx)** | Vector | Current live snapshot | Code ready; GraphML not pre-cached locally (`0%` offline) | Street connectivity & geodesic park/hospital proximity (`urban_network.py`) |
| **Copernicus DEM GLO-30** | `30m` | Static | Not cached locally (`0%` offline) | Planned for Stage 3 terrain features |

---

## 5. Current Modelling Approach

- **Granularity:** One row per `(scene_id, h3_cell_id)` preserving all individual scene observations (no collapsing into seasonal averages for training).
- **Terrestrial Modeling Scope:** Primary training and validation use terrestrial cells only (`is_terrestrial_baseline_cell == True`, `water_fraction <= 0.20`, `79,535` rows across `4,702` cells). Water-heavy cells (`462` rows across `36` cells) are strictly separated as an out-of-distribution stress test.
- **Primary Target:** `delta_lst_median_c = lst_median_c - scene_terrestrial_median_baseline_c` (secondary: `delta_lst_mean_c`).
- **Core 8 Features:** `tree_cover_fraction`, `built_up_fraction`, `cropland_fraction`, `grassland_fraction`, `shrubland_fraction`, `bare_land_fraction`, `water_fraction`, `log1p_population_density_per_km2`.
- **Forbidden Inputs (Enforced by `validate_feature_columns`):** Any LST/target/baseline/DN column, `green_cover_fraction`, `other_land_cover_fraction`, hand-crafted proxies, `lat`/`lon`, `h3_cell_id`, `h3_parent_r5`/`r6`, `scene_id`, `year`, `month`.
- **Validation Protocol:**
  - **Buffered Spatial `r5` CV:** 5-fold balanced GroupKFold by `h3_parent_r5` (`22` groups) with a 2-ring H3 `r8` border exclusion buffer (`min train-to-val Haversine distance = 2.411 km`) and **inductive training-only scene baselines** (training-fold terrestrial median applied identically to both train and val).
  - **Combined 2025 Spatio-Temporal CV:** 5-fold outer evaluation training strictly on `2021–2024` outside the held-out `r5` fold and testing on `2025` inside the held-out `r5` fold (zero cell, `r5`, scene, or `2025` overlap; zero `2025` data in inner tuning or early stopping).
- **Models Compared:** Zero-anomaly baseline, Ridge regression (fold-only median imputation + scaling), and CatBoostRegressor (native `NaN` handling, inner-only early stopping).

---

## 6. Critical Scientific Caveats

1. **LST ≠ Air Temperature ≠ UTCI:** Observed `ST_B10` is daytime (~10:40 AM IST) radiometric land surface skin temperature.
2. **No Causal Claims:** Spatial correlations between land cover and `ΔLST` do not prove causal cooling effects of interventions.
3. **100m Native Thermal Resolution:** Delivered 30m Landsat `ST_B10` pixels are resampled from ~100m TIRS observations and are not independent 30m measurements.
4. **QA_RADSAT Semantics (USGS Landsat 8/9 C2):** TIRS is not affected by radiometric saturation. Only **Bit 11 (terrain occlusion)** invalidates `ST_B10`; optical OLI saturation bits (`0–6, 8`) and unused bits (`7, 9–10`) are not rejected.
5. **Temporal Mismatch:** Static `2021` WorldCover and `2020` WorldPop features are joined against `2021–2025` scenes; 2022–2025 peri-urban construction introduces label noise reflected in lower `2025` generalisation.
6. **Scene-Relative Baselines:** `ΔLST` removes synoptic day-to-day temperature shifts (`34.9–48.3 °C` baselines) and cannot be compared directly as absolute temperatures across dates.
7. **Missing Values:** Never turn missing values into `0.0`. Preserve `NaN` / `unavailable=True`.

---

## 7. Completed Stages & Current Roadmap

- **Completed:** Stage 1A (WorldCover 10m zonal + tree canopy separation), Stage 1B (Landsat C2 L2 `ST_B10` pipeline), Stage 1C (2-scene pilot + full 2021–2025 harvest), Stage 2A (feature & validation design), Stage 2B (initial Ridge/CatBoost modelling), Stage 2C (strict nested HPO confirming Ridge and CatBoost are statistically tied on the 8-feature set).
- **Upcoming Roadmap (Stage 3 — Planned, Not Implemented):**
  1. **Stage 3A:** Feature-source feasibility audit (Landsat optical indices, Copernicus DEM, OSM urban morphology).
  2. **Stage 3B:** Scene-matched Landsat optical indices (NDVI, NDBI, NDWI/albedo proxies) + local Copernicus DEM + cached OSM morphology extraction.
  3. **Stage 3C:** Controlled feature ablations under identical buffered spatial `r5` and combined 2025 spatio-temporal CV, followed by SHAP interpretation only if out-of-sample generalisation improves meaningfully.
