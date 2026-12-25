# Future Cities AI — Stage 11: Scientific Research, Dataset Evaluation & Map Architecture Feasibility

**Status:** Read-only research & feasibility decision document (no source code, API, model, or dataset modifications performed).  
**Target City:** Bengaluru — Greater Bengaluru Authority (GBA) 369 Wards across 5 Municipal Corporations + 4,752-cell canonical H3 resolution-8 analytical grid.  
**Date:** December 25, 2026  

---

## 1. Executive Summary

Future Cities AI has completed core engineering through **Stage 10.2**: all 369 GBA wards, 7+ analytical map layers, 4 CMIP6 SSP pathways (3 GCMs + subset ensemble), frozen CatBoost Track A/B daytime ΔLST models, precomputed OSM walking-network accessibility, Monte Carlo Adaptation Priority Index (API), deterministic 10-intervention screening, and the grounded AI Advisor operate end-to-end with **~150 ms cold-start ward grid-scores** and **< 20 ms warm ward detail**.

Before starting a major UI/UX redesign (Stage 12), this report evaluates three scientific research tracks and the Mapbox GL JS architecture needed for a dark-mode, three-basemap (Satellite, Dark Analytical, 3D Urban Morphology) geospatial intelligence platform.

### Key Verdicts at a Glance

| Topic | Recommendation | Rationale |
|---|---|---|
| **Uncertainty & Sensitivity UI (Stage 7.1 + CMIP6 spread + coverage)** | **IMPLEMENT DURING UI REDESIGN** | Highest scientific + product ROI; data already exists in backend APIs (`ranking_robustness`, `p10–p90` rank intervals, 3-GCM `ensemble_min/max`, `valid_area_coverage_fraction`, Track B `R² ≈ 0.20` caveat). Zero backend changes required. |
| **3 Basemap Modes (Satellite, Dark Analytical, 3D Morphology)** | **IMPLEMENT DURING UI REDESIGN** | Fully feasible on existing `mapbox-gl@^3.23.1` with zero backend changes, using `mapbox://styles/mapbox/dark-v11`, `satellite-streets-v12`, and `standard` / `standard-satellite` + a dedicated `style.load` restoration pipeline. |
| **3D Buildings & Building Heights (Interactive Map)** | **IMPLEMENT DURING UI REDESIGN (Mapbox native 3D vector tiles first)** | Use Mapbox Standard / Streets v8 native vector tiles (`fill-extrusion` / Standard 3D buildings) at `zoom ≥ 14.5` with explicit disclosure of sourced vs. estimated/default heights; **never** load all Bengaluru buildings as one GeoJSON. |
| **Google Open Buildings 2.5D Temporal (4m, 2016–2023)** | **DEFER TO FUTURE RESEARCH (Best candidate for Bengaluru height analytics)** | Superior to GHSL `GHS-BUILT-H` (100m) for Bengaluru building-height & vertical-growth analytics; CC BY 4.0; modelled from Sentinel-2 (not LiDAR), so must be labeled *estimated height*. |
| **GHSL R2023A (`GHS-BUILT-H`, `GHS-BUILT-V`, `GHS-BUILT-S`, `GHS-POP`)** | **DEFER TO FUTURE RESEARCH (Descriptive context only; do NOT use for 3D rendering or Track B retraining now)** | 100m modelled heights (2018 anchor, AW3D30/SRTM + Sentinel-2) cannot render individual 3D buildings and add limited value over existing 10m WorldCover + 2026 Microsoft Building Footprints + 30m Copernicus DEM. |
| **MODIS / VIIRS Daytime vs. Nighttime LST (`VNP21A1D/N`, `MOD21A1D/N`)** | **DEFER TO FUTURE RESEARCH (Descriptive city/ward diurnal analysis only)** | Scientifically valuable for distinguishing daytime heating vs. nighttime heat retention, but 1 km delivered grid (750m native VIIRS) is coarser than H3 r8 (~0.74 km²) and 124 small GBA wards. Must never be presented as H3 r8 high-resolution data or merged into Track B ML. |

---

## 2. Current Architecture Findings

Verified directly against repository documentation (`docs/SCIENTIFIC_METHODOLOGY_AND_LIMITATIONS.md`, `frontend/package.json`) and live frontend/backend source files.

### 2.1 Verified Stack & Production Capabilities
- **Frontend (`frontend/package.json`):** `next@16.2.6`, `react@19.2.4`, `typescript@^5`, `tailwindcss@^4`, `mapbox-gl@^3.23.1`, `lucide-react@^1.14.0`, `framer-motion@^12.38.0`.
- **Backend:** FastAPI + Python, H3 r8 canonical grid (`4,752` cells), exact EPSG:32643 GBA crosswalk (`369` wards, `5` corporations, `2,969` ward–H3 pairs, `124` small wards `< 0.737 km²`), Parquet deployment assets with SHA-256 manifests verified on `/ready` (`backend/app/api/routes/health.py`).
- **Stage 10.2 Performance Foundation (DO NOT REGRESS):**
  - Packaged static H3 r8 environmental asset (`backend/data/deployment/bengaluru_vulnerability/bengaluru_static_env_h3_r8_v1.parquet`, 462.2 KB) eliminates 18.6s cold GeoTIFF rasterization.
  - Scalar fast paths in `backend/app/services/urban_vulnerability.py` and `backend/app/services/urban_ward_aggregation.py` + native-pixel deduplication in `backend/app/services/climate_data/bengaluru_climate_store.py`.
  - Thread-safe in-process `SingleFlightCache` (`backend/app/services/single_flight.py`) prevents concurrent cold-start stampedes.
  - Lightweight FastAPI lifespan pre-warming (`backend/app/main.py`, ~1.16s at boot) yields ~150 ms cold ward `grid-scores` and ~12–20 ms ward detail.
- **Frozen ML Models:**
  - `track_a_nowcasting_v1` (12 features, incoming optical scene nowcasting).
  - `track_b_static_v1` (13 features: Core-8 + Terrain-5, served across `4,702` eligible terrestrial H3 r8 cells; modest predictive performance, `R² ≈ 0.20` on the combined 2025 deployment reference — strictly a static daytime surface-anomaly diagnostic, not an air-temperature or future-climate predictor).
  - Descriptive 2D morphology (`Microsoft Global ML Building Footprints 2026-02-03` + `OSM Roads 2026`) is already packaged inside `bengaluru_static_h3_r8_v1.parquet` as descriptive context (excluded from Track B ML).

### 2.2 Non-Negotiable Scientific Boundaries to Preserve
1. Landsat `ΔLST` is **daytime (~10:30 AM) surface skin temperature anomaly**, not 2m air temperature, UTCI, or human thermal comfort.
2. WorldClim v2.1 CMIP6 native resolution is **2.5 arc-minutes (~4.5 km)**; H3/ward sampling does not create micro-climate resolution, and scenarios are **projections, not deterministic forecasts**.
3. SHAP values and feature associations are **observational, not causal intervention effects**.
4. WorldPop 2020 density is a **baseline model-derived density (~100m)**, not an official census headcount or future demographic projection.
5. Adaptive capacity uses **land-cover and walking-network proxies**, not household socioeconomic or cooling-access surveys.
6. Intervention suitability (`gba_interventions_v1.0`) is **qualitative deterministic screening**, not a quantified °C cooling estimate.
7. `124/369` GBA wards are smaller than one H3 r8 cell (`~0.737 km²`) and require explicit spatial-smoothing disclosures.

---

## 3. Scientific Dataset Research

### 3A. GHSL — Global Human Settlement Layer (JRC R2023A)

Evaluated against European Commission Joint Research Centre (JRC) GHSL Data Package 2023 (R2023A) documentation and peer-reviewed validation studies.

| Criterion | Verified Finding (GHSL R2023A) |
|---|---|
| **Products** | `GHS-BUILT-S` (built-up surface m², residential/non-residential), `GHS-BUILT-V` (built-up volume m³), `GHS-BUILT-H` (average building height m), `GHS-POP` (dasymetric population grid). |
| **Bengaluru / GBA Coverage** | Global coverage including full Bengaluru / GBA footprint (verified: global Mollweide EPSG:54009 & WGS84 EPSG:4326 tiles). |
| **Native Spatial Resolution** | `GHS-BUILT-S`: **10m** (2018 Sentinel-2 anchor) and **100m** (multitemporal). `GHS-BUILT-H` and `GHS-BUILT-V`: **100m** (100m × 100m grid cells). `GHS-POP`: **100m** (3 arc-sec) and 1 km. |
| **Temporal Reference** | `GHS-BUILT-H`: **2018** single anchor epoch. `GHS-BUILT-S`, `GHS-BUILT-V`, `GHS-POP`: 5-year epochs **1975–2030** (2025/2030 are extrapolated/projected, not observed). |
| **Methodology** | `GHS-BUILT-S` uses Symbolic Machine Learning (SML) on 10m Sentinel-2 (2018) + historical Landsat. `GHS-BUILT-H` **models** average building height at 100m by combining coarse global DEMs (ALOS AW3D30 ~30m, SRTM30) with Sentinel-2 structural/shadow cues. `GHS-BUILT-V` = `GHS-BUILT-S × GHS-BUILT-H` (a derived volume proxy, not direct 3D LiDAR measurement). `GHS-POP` disaggregates CIESIN GPWv4.11 / UN WPP using `GHS-BUILT-S/V`. |
| **Licensing** | **CC BY 4.0** (free commercial & non-commercial use with JRC attribution). |
| **Height Accuracy & Limitations** | **Modelled estimate, not measured height.** Global DEMs (AW3D30/SRTM) suffer from ~30m native resolution, terrain-slope leakage, and tall-tree canopy interference (particularly problematic in Bengaluru's tree-lined older wards like Malleswaram, Jayanagar, and Cantonment). Validation literature reports higher error in heterogeneous Global South / developing-city fabrics and mixed informal/low-rise settlements. Also temporally stale (**2018** misses 2019–2026 high-rise growth along ORR, Whitefield, Sarjapur, and Hebbal). |
| **H3 r8 & Ward Compatibility** | Compatible via zonal aggregation onto H3 r8 (~0.74 km², ~74 GHSL 100m pixels per cell) and existing EPSG:32643 ward crosswalk. |
| **Value Beyond WorldCover + OSM + Copernicus DEM + MS Buildings** | **Low-to-moderate.** We already have 10m ESA WorldCover 2021 built-up fraction, 2026 Microsoft Building Footprints (coverage, count, footprint area IQR), 2026 OSM roads, and 30m Copernicus GLO-30 DEM. `GHS-BUILT-H`/`V` adds a coarse 100m *modelled* verticality proxy, but 2018 temporal lag + canopy/DEM confounding limit its incremental precision. |
| **Can it Support 3D Building Visualisation?** | **No.** 100m raster grid cells cannot extrude individual building footprints. |
| **ML Feature vs. Descriptive Context** | **Descriptive context only** (if ever added). Should not be added to Track B without a fresh spatially-blocked ablation experiment, and Google Open Buildings 2.5D (4m, 2016–2023) is a stronger vertical-morphology candidate if Bengaluru height analytics are pursued later. |

**Verdict on GHSL:** **DEFER TO FUTURE RESEARCH.** Do not integrate now.

---

### 3B. MODIS / VIIRS — Daytime vs. Nighttime Land Surface Temperature

Evaluated against NASA LP DAAC documentation for `MOD21A1D`/`MOD21A1N` (Terra MODIS, TES), `MYD11A1` / `MYD21A1D/N` (Aqua MODIS), and `VNP21A1D`/`VNP21A1N` (Suomi-NPP VIIRS, TES).

| Criterion | Verified Finding (MODIS & VIIRS Thermal Products) |
|---|---|
| **Daytime & Nighttime Observations** | **Yes.** Terra (`MOD21A1D/N`): ~10:30 AM / 10:30 PM local solar time. Aqua (`MYD11A1`, `MYD21A1D/N`) & Suomi-NPP VIIRS (`VNP21A1D/N`): **~1:30 PM (near peak daytime heating) / ~1:30 AM (deep nocturnal heat retention)**. |
| **Algorithm Distinction** | `MOD21`/`VNP21` use physics-based **Temperature/Emissivity Separation (TES)** + Water Vapor Scaling (preferred over `MOD11`/`MYD11` Split-Window in heterogeneous urban surfaces with mixed roof/asphalt emissivities). |
| **Native vs. Delivered Resolution** | MODIS: **1,000 m** native & delivered. VIIRS `VNP21A1`: **750 m** native sensor resolution, resampled to **1,000 m** sinusoidal L3 grid. |
| **Temporal Frequency** | **Daily** (2 day + 2 night overpasses/day across Terra + Aqua/VIIRS), enabling multi-year seasonal composites. |
| **Cloud Missingness** | Thermal IR cannot penetrate clouds. Bengaluru experiences heavy cloud cover during Southwest Monsoon (June–September) and Northeast Monsoon (October–November); **pre-monsoon dry season (March–May)** and **winter (December–February)** yield high clear-sky availability. |
| **Historical Coverage** | MODIS Terra: 2000–present (aging platform, orbit drift). MODIS Aqua: 2002–present. VIIRS Suomi-NPP (`VNP21`): **2012–present** (operational continuity via NOAA-20/21 `VJ121`). |
| **Bengaluru Suitability** | **High for city-wide and corporation-scale diurnal SUHI characterization** (distinguishing daytime solar heating vs. nighttime thermal mass retention and persistent day+night hotspots). **Unsuitable for H3 r8 or sub-km small-ward resolution:** a 1 km pixel (`1.0 km²`) is larger than an H3 r8 cell (`~0.74 km²`) and larger than all `124` small GBA wards. |
| **Processing Complexity** | Moderate: sinusoidal projection reprojection, QC bitmask filtering, multi-year dry-season compositing, and Earthdata authentication / HDF5/NetCDF ingestion. |
| **Licensing** | **Public domain / NASA EOSDIS open data** (free with attribution). |
| **Compatibility with Landsat LST** | **Complementary, not mergeable into a single high-res surface.** Landsat (~100m native TIRS, ~10:30 AM only, 16-day revisit) resolves intra-urban spatial detail; VIIRS `VNP21A1D/N` (~1 km, ~1:30 PM / ~1:30 AM, daily) captures the **diurnal cycle and nocturnal heat retention** that Landsat cannot observe. |
| **Best Initial Use** | **Descriptive historical diurnal analysis** (e.g., corporation-level or macro-zone daytime vs. nighttime SUHI seasonal climatology), **NOT** H3 r8 ML training and **never** downscaled/presented as 800m H3 data. |

**Verdict on MODIS/VIIRS:** **DEFER TO FUTURE RESEARCH** (high scientific value for a future Phase/Stage 13 diurnal heat module, specifically using **VIIRS `VNP21A1D/N`** at explicit 1 km / corporation scale — not needed for the Stage 12 UI/UX redesign).

---

### 3C. Uncertainty Communication & Independent Validation

This is the **highest-impact scientific refinement** available right now because much of the underlying uncertainty data is **already computed and served by our backend**, yet under-communicated in the primary map and drawer UX.

#### What Already Exists vs. What Should Be Exposed in UI
| Uncertainty Dimension | Backend Status | Recommended UI Presentation (Scientifically Honest) |
|---|---|---|
| **API Weight Sensitivity (Stage 7.1)** | **Already implemented** (`adaptation_prioritisation.py` + `bengaluru_gba_adaptation_sensitivity_v1.json`: 6 predefined weight scenarios + 5,000-run `Dirichlet(1,1,1,1)` uniform simplex + 5,000-run `Dirichlet(10,10,10,10)` constrained perturbation). | Surface directly in ward drawer & dossier header: **Priority Score**, **Rank Stability badge** (`High` / `Moderate` / `Sensitive`), **P10–P90 Rank Interval** across Monte Carlo runs, and **Top-20 frequency**. **Label strictly as "Weight-Sensitivity Rank Interval (P10–P90 across 5,000 Dirichlet weight draws)" — NEVER call it a statistical "confidence interval".** |
| **CMIP6 Multi-GCM Spread** | **Already implemented** (`ensemble_min`, `ensemble_max`, `gcm_count=3`, `models_used` in `UrbanWardDetailResponse` and `UrbanClimateResponse`). | Display explicit **3-GCM range** (e.g., `37.4 °C [36.1–38.8 °C across 3 GCMs]`) beside the ensemble median and clarify that it is a *3-GCM subset spread*, not the full CMIP6 distribution. |
| **Data Completeness & Spatial Coverage** | **Already implemented** (`valid_area_coverage_fraction`, `completeness_status`, `is_small_ward_sub_h3_r8`, `underlying_resolution_warning`, `score_completeness` 3/3 vs 2/3). | Promote into a compact **Evidence Quality Strip** on every ward/cell card (Coverage %, Complete/Partial/Unavailable badge, Small-ward `<0.74 km²` smoothing badge). |
| **Track B CatBoost Prediction Uncertainty** | **Partially documented** (model card has holdout RMSE/MAE/`R² ≈ 0.20`; no per-cell prediction intervals). | Show model-level validation caveat prominently whenever Track B ΔLST is active (`Combined 2025 holdout R² ≈ 0.20, RMSE ≈ 2.1°C; static daytime surface diagnostic`). **Defer** quantile/conformal CatBoost prediction intervals and land-cover-stratified error bars to a future ML research stage (requires retraining/post-hoc calibration outside Stage 11–12 scope). |

#### Independent External Validation References for Bengaluru
1. **Indian Institute of Science (IISc) — T.V. Ramachandra et al. (Centre for Ecological Sciences):** Multi-decadal Landsat/MODIS Bengaluru UHI studies documenting +2°C to +4°C surface heat anomalies in built-up/industrial cores (e.g., Peenya, Whitefield, Koramangala, Majestic) vs. vegetated/lake corridors (Cubbon Park, Lalbagh, IISc campus). Useful as a **qualitative spatial-pattern sanity check** against our Track B ΔLST hotspots.
2. **India Meteorological Department (IMD):** Long-term 2m Stevenson-screen air temperature records (Bengaluru City Observatory, HAL Airport, KIA). Useful for macro-warming context, **not** direct pixel-to-pixel validation of Landsat skin temperature (LST ≠ 2m $T_a$).
3. **Karnataka State Natural Disaster Monitoring Centre (KSNDMC):** Dense telemetry network of Automated Weather Stations (AWS) across Bengaluru wards/micro-watersheds measuring 2m air temperature, relative humidity, and wind. *Verification caveat:* Public programmatic API availability, historical archive access, and redistribution licensing for KSNDMC AWS station data could **not** be verified during this read-only audit; treat as a future external-validation partnership opportunity rather than an immediately integrable feed.

---

## 4. Methodology Improvement Opportunities

Distinguishing what requires **zero backend/model changes** vs. **future scientific research**:

1. **Immediate (UI/UX Redesign — Zero Backend/ML Changes):**
   - Add an **Evidence Quality & Uncertainty Strip** to `WardContextDrawer.tsx`, `CellContextDrawer.tsx`, and `WardDossierView.tsx` surfacing: epistemic class badge (`Modelled ML` / `Projected CMIP6` / `Measured Remote Sensing` / `Proxy` / `Normative Index`), `valid_area_coverage_fraction`, `ranking_robustness` + `p10–p90` rank interval, 3-GCM spread, and `is_small_ward_sub_h3_r8` smoothing flag.
   - Surface Track B's modest `R² ≈ 0.20` and daytime-only (~10:30 AM) surface-skin caveat right in the layer inspector rather than burying it in footnotes.
2. **Future Research (Post-UI Redesign — Requires Offline Pipelines / New Assets):**
   - **Diurnal Heat Complement (Stage 13 candidate):** Offline VIIRS `VNP21A1D` + `VNP21A1N` (2015–2025 March–May composites) aggregated at explicit 1 km / GBA corporation & macro-zone scale to distinguish daytime hotspots vs. nighttime heat-retaining wards.
   - **Vertical Urban Morphology (Stage 13/14 candidate):** Offline zonal aggregation of **Google Open Buildings 2.5D Temporal (2023, 4m, CC BY 4.0)** onto H3 r8 and GBA wards to compute mean/p90 estimated building height and building-height-to-street-width canyon proxies (labeled *Sentinel-2 modelled estimates*).
   - **CatBoost Uncertainty Quantification:** Out-of-fold conformal prediction intervals (split conformal on spatially blocked folds) and land-cover-stratified error reporting for Track B without changing core predictions.
   - **Independent Ground-Station Benchmarking:** Cross-checking Open-Meteo / Track B spatial gradients against published IISc Bengaluru UHI studies and (if licensing/access is confirmed) KSNDMC AWS 2m air-temperature anomalies.

---

## 5. Mapbox Implementation Findings (Actual Codebase Audit)

Verified directly in `frontend/package.json`, `frontend/components/MapboxView.tsx` (2,456 lines), `frontend/components/explore/MapLayerDock.tsx` (477 lines), and `frontend/components/explore/ExploreWorkspace.tsx` (1,014 lines).

| # | Audit Dimension | Verified Current Implementation |
|---|---|---|
| 1 | **Mapbox GL JS Version** | `mapbox-gl: "^3.23.1"` (`frontend/package.json`). Supports Mapbox GL JS v3 core features: `standard`, `standard-satellite`, `slots` (`bottom`/`middle`/`top`), `setConfigProperty`, `setTerrain`, 3D buildings, and `fill-extrusion`. |
| 2 | **Map Component Architecture** | Single monolithic client component: `frontend/components/MapboxView.tsx` (2,456 lines), consumed by `ExploreWorkspace.tsx` and `CompareWorkspace.tsx`. Mixes legacy regional climate-surface code (`ensureRegionClimateLayers`, `AreaRiskInspector`, `ClimateOverlay`, city/region DOM markers) with the active Bengaluru H3 r8 and GBA 369-ward choropleth pipelines. |
| 3 | **Existing Style & Style URL** | Hardcoded constant `const MAPBOX_STYLE = "mapbox://styles/mapbox/dark-v11"` (`MapboxView.tsx:96`). `projection: "mercator"`, `minZoom: 2.0`, `maxZoom: 16` (`MapboxView.tsx:1456–1464`). No basemap switcher exists. |
| 4 | **Custom Source Registration** | Five GeoJSON sources created imperatively via `map.addSource(...)` / updated via `source.setData(...)`: `future-cities-urban-h3-source` (`promoteId: "h3_cell_id"`), `future-cities-urban-ward-source` (`promoteId: "gba_ward_uid"`), `future-cities-urban-corp-source`, plus legacy `future-cities-region-climate-surface` and `future-cities-region-boundary`. |
| 5 | **H3 Layer Rendering** | `applyUrbanH3Surface()` (`MapboxView.tsx:860–1135`) joins 4,752 H3 polygons client-side (`joinUrbanGridWithLstPredictions`, `joinUrbanGridWithClimateHeatHazard`, `joinUrbanGridWithVulnerabilityScores`, `joinUrbanGridWithAccessibilityScores`) and renders 4 layers (`fill`, `line`, `hover` via `feature-state`, `selected` via filter), inserted before `firstSymbolLayerId`. |
| 6 | **Ward Boundary Rendering** | `applyUrbanWardSurface()` (`MapboxView.tsx:1137–1388`) builds GeoJSON via `buildAdaptationPriorityGeoJson` / `buildWardChoroplethGeoJson` and renders 7 layers: `fill`, `line`, `partial-line` (amber dashed), `corp-line`, `hover` (`feature-state`), `selected` (cyan filter), and `ward-label` (`symbol`, `minzoom: 12.2`). |
| 7 | **Visibility & Opacity** | Managed via React state (`activeLayer`, `opacity`, `geographyMode`, `corporationFilter`) in `ExploreWorkspace.tsx` -> passed as props -> mutated via `map.setLayoutProperty(..., "visibility", ...)` and `map.setPaintProperty(..., "fill-opacity", ...)`. Only **one** analytical layer can be active at a time (radio selection in `MapLayerDock.tsx`). |
| 8 | **Interactions & Selection** | `click`, `mousemove`, `mouseleave` bound per layer (`URBAN_H3_FILL_LAYER_ID`, `URBAN_WARD_FILL_LAYER_ID`) in dedicated `useEffect`s. Hover uses `map.setFeatureState({ source, id }, { hover: true })` + imperative DOM ref tooltip (`hoverTooltipRef`) with **zero React re-renders on mousemove**. Selection flows up via `onSelectUrbanH3Cell` / `onSelectWard`. |
| 9 | **Map State Preservation** | `mapRef` is created once per `mapId` (`useEffect(..., [mapId])`), preserving camera/zoom/pan across layer/scenario changes. `syncedView` / `onViewChange` syncs dual maps on `/compare`. `ExploreWorkspace` owns `selectedWardUid`, `selectedCellId`, `activeLayer`, `opacity`, `geographyMode`, `corporationFilter`; `ScenarioContext` owns URL-synced CMIP6 scenario state. |
| 10 | **Style-Switching Behaviour** | **Not implemented.** Currently `map.once("load", ...)` runs only once at mount. Calling `map.setStyle(...)` in Mapbox GL JS v3 **destroys all custom runtime sources and layers**; `MapboxView.tsx` has **no `style.load` restoration handler**, and `firstSymbolLayerId` lookup (`map.getStyle().layers?.find(l => l.type === "symbol")`) **fails on Mapbox Standard / Standard Satellite** because Standard styles encapsulate basemap layers inside an imported fragment and expose `slot` (`"bottom"`, `"middle"`, `"top"`) instead of top-level symbol layer IDs. |
| 11 | **Loading, Errors & Missing Data** | Missing Mapbox token shows a clean blocking overlay (`MapboxView.tsx:2418`). Unavailable H3/ward cells render as translucent slate (`rgba(51,65,85,0.24)` via `["case", ["==", ["get", "unavailable"], true], ...]`); partial wards render at `0.78×` opacity with an amber dashed outline (`URBAN_WARD_PARTIAL_LINE_LAYER_ID`). API errors & retry controls live in `MapLayerDock.tsx` and `WardContextDrawer.tsx`. |
| 12 | **Existing Performance Optimisations** | Imperative hover tooltip (zero React re-renders), `promoteId` feature-state hover, single-instance Mapbox lifecycle, client-side API response caches + `AbortController` (Stage 10.1), and compact polygon-free backend grid-score endpoints (Stage 10.2). **Note:** `applyUrbanH3Surface` currently rebuilds the 4,752-feature GeoJSON and calls `source.setData(...)` even when only `fillOpacity` changes — an easy paint-only split win during redesign. |

### 5.1 Feasibility of the Three Target Visual Modes on `mapbox-gl@^3.23.1`

| Mode | Recommended Mapbox Style | Key Capabilities & Caveats | Backend Changes? |
|---|---|---|---|
| **Mode 1: Satellite** (Enfoque-style) | `mapbox://styles/mapbox/satellite-streets-v12` (or `standard-satellite` with `show3dObjects: false`) | Crisp aerial imagery + roads/parks/lakes/labels. Analytical H3/ward fills sit below labels (`beforeId: firstSymbolLayerId` on `satellite-streets-v12`, or `slot: "middle"` on `standard-satellite`) with adjustable opacity (`0.20–0.85`). | **None** |
| **Mode 2: Dark Analytical Map** | `mapbox://styles/mapbox/dark-v11` (with runtime subtle green cartographic paint overrides for parks/vegetation/water/accents, OR a custom Mapbox Studio dark style) | Preserves full control over classic layer IDs (`landuse`, `park`, `water`, `road-*`), charcoal/black canvas, muted roads/labels, green cartographic accents for vegetation/neutral chrome, blue water, grey built fabric, and yellow/orange/red reserved strictly for heat/risk. | **None** |
| **Mode 3: 3D Urban Morphology** (Bakery Street-style) | `mapbox://styles/mapbox/standard` (`lightPreset: "dusk"` or `"night"`, `show3dObjects: true`, `pitch: 45–55`, `maxZoom: 18`) OR `dark-v11` + `composite` `building` `fill-extrusion` layer at `zoom ≥ 14.5` | **Critical trade-off verified:** `mapbox://styles/mapbox/standard` natively renders 3D buildings, trees, lighting, and terrain out-of-the-box with `slot: "middle"` for analytical overlays (`fill-emissive-strength` keeps choropleths legible in `dusk`/`night` lighting). However, Standard does **not** allow styling individual building extrusions by custom data attributes, whereas a `fill-extrusion` layer on `dark-v11` (`source: "composite"`, `source-layer: "building"`) allows custom height-based coloring and distinguishing known vs. estimated heights (`["has", "height"]`). **Recommendation:** Use **`standard` (`lightPreset: "dusk"`)** or **`standard-satellite`** for realistic 3D context, OR **`dark-v11` + `composite` `fill-extrusion`** for dark analytical 3D inspection — both work natively in `mapbox-gl@3.23.1` with `maxZoom` raised from `16` to `18.5`. | **None** |

---

## 6. Building-Height & Building-Footprint Dataset Evaluation

All candidates evaluated for Bengaluru / GBA coverage, height provenance, licensing, and Mapbox rendering feasibility.

| Source | Bengaluru / GBA Coverage | Native Resolution | Temporal Reference | Height Information | Completeness & Known Gaps | Licensing | Integration Format | Rendering Performance |
|---|---|---|---|---|---|---|---|---|
| **Mapbox Streets v8 / Standard 3D (`composite` `building`)** | Full Bengaluru / GBA (derived from OSM + proprietary/ML fusion) | Individual vector building polygons | Continuously updated | **Mixed:** OSM `height`/`building:levels` where tagged + Mapbox-inferred/default heights where missing. *Exact Bengaluru tagged-height % not verifiable without live tile inspection.* | High footprint coverage in urban core; peripheral layouts vary; height attribute often defaults to low-rise (~3–10m) when untagged. | Mapbox Terms of Service (included in existing `NEXT_PUBLIC_MAPBOX_TOKEN`; cannot export/train ML on Mapbox data). | Native Mapbox **Vector Tiles** (already streamed by basemap). | **Excellent** (GPU-accelerated tiled streaming; zero extra payload). |
| **OpenStreetMap (`building=*`, `height`, `building:levels`)** | Full GBA footprint, uneven ward-by-ward | Individual vector polygons | Continuous (2026 live) | **Measured / crowd-sourced** where tagged (`height`, `building:levels`); **missing** on majority of Indian residential buildings. | Footprints are moderate-to-high in central/IT corridors (CBD, Indiranagar, Whitefield) but sparse in peripheral/informal wards; explicit `height`/`building:levels` tags are typically sparse (<10–20% in Indian cities — *exact GBA % unverified in this read-only pass*). | **ODbL 1.0** (share-alike attribution required). | Vector tiles (PMTiles / Mapbox tileset) if self-hosted; **too large for raw GeoJSON**. | Good via vector tiles; **unacceptable** as raw GeoJSON (>1M+ polygons). |
| **Microsoft Global ML Building Footprints** *(already used in Stage 5B)* | Full Bengaluru / GBA | Individual vector polygons (~0.5m imagery derived) | 2026-02-03 snapshot (already cached locally for Stage 5B) | **Missing (2D footprints only in India).** Microsoft publishes heights only for select regions (US/Europe/etc.), not verified for Bengaluru. | Very high 2D footprint recall across both core and peripheral Bengaluru; occasional merged roofs in ultra-dense informal clusters. | **ODbL** (open with attribution). | Already aggregated to H3 r8 in `bengaluru_static_h3_r8_v1.parquet`; raw polygons require vector tiles/PMTiles. | Already **0 ms extra** at H3/ward level; raw 2D polygons require tiling. |
| **Google Open Buildings 2.5D Temporal Dataset** | Full Global South including **Bengaluru / GBA** (verified) | **4 m** effective raster (super-resolved from 10m Sentinel-2) | Annual **2016–2023** | **Modelled estimate** (`building_height` band in meters + `building_presence` + `building_fractional_count`). Not LiDAR. | Complete wall-to-wall raster coverage of GBA; accuracy degrades slightly in ultra-dense low-rise/slum fabrics and under dense tree canopy. | **CC BY 4.0** (also ODbL option). | Offline zonal aggregation to **Parquet** (H3 r8 + GBA wards) or COG/raster tiles. | **Excellent** as H3/ward Parquet summary; not individual vector extrusions. |
| **Overture Maps Buildings** | Global including Bengaluru / GBA | Individual vector polygons (fuses OSM + Microsoft + Google Open Buildings) | Monthly releases (2025–2026) | **Mixed:** preserves OSM `height`/`num_floors` where present; **null/missing** for most ML-only footprints in India. | Highest open-data 2D footprint completeness globally; height coverage in Bengaluru remains limited by underlying OSM tags. | **ODbL / CDLA-Permissive-2.0** (varies by source property; per-feature provenance preserved). | GeoParquet -> **PMTiles** / Mapbox Tileset. | **Excellent** if compiled to PMTiles/vector tiles; requires build pipeline. |
| **GHSL `GHS-BUILT-H` & `GHS-BUILT-V` (R2023A)** | Full Bengaluru / GBA | **100 m** raster grid | **2018** anchor (`GHS-BUILT-H`); 1975–2030 (`GHS-BUILT-V`) | **Modelled height** (AW3D30/SRTM + Sentinel-2) and **derived volume proxy** (`S × H`). | Wall-to-wall 100m grid; dated (2018) and affected by DEM terrain/canopy interference. | **CC BY 4.0**. | Offline zonal aggregation to H3 r8 / ward Parquet. | Fast as H3/ward summary; **cannot render 3D buildings**. |

### 6.1 Scientific Honesty Rule for Building Heights & Zoom Thresholds
To ensure heights are **never silently fabricated**:
- Visually distinguish buildings with **sourced/tagged height** (`height` / `building:levels` present) vs. **default/estimated height** (e.g., muted low-contrast neutral extrusion + explicit UI badge: *"3D building heights combine mapped OpenStreetMap/Mapbox heights where available with default low-rise extrusions where height data is unavailable; not a LiDAR survey"*).
- **Recommended Zoom-Dependent Rendering Thresholds:**
  - `zoom 9.5 – 12.9` (**City / Corporation Scale**): GBA corporation outlines, 369 ward choropleths (or H3 r8 grid), no 3D buildings.
  - `zoom 13.0 – 14.4` (**Neighbourhood Scale**): Ward labels (`minzoom: 12.2`), subtle 2D building footprints/outlines fade in, analytical fill opacity softly steps down (`× 0.85`) so street networks and parks remain crisp.
  - `zoom 14.5 – 18.5` (**Block / Street Scale**): 3D building extrusions (`minzoom: 14.5`) smoothly interpolate height (`0 → full height` across `z14.5–z15.2`), optional camera pitch transition (`0° → 45°` in 3D Morphology mode only), roads/labels remain legible above analytical fills.

---

## 7. Layer-Management Design (Professional GIS Architecture)

### 7.1 Target 5-Group Layer Taxonomy & Reuse Mapping

| Group | Layer | Status & Requirement | Source / Ref Year | Native Resolution | Zoom Range | Composability |
|---|---|---|---|---|---|---|
| **Climate** | CMIP6 Heat Hazard | **Reuse existing** (`/api/urban-climate`, `/api/urban-wards/grid-scores`) | WorldClim v2.1 CMIP6 (2021–2100) | 2.5 arc-min (~4.5 km) | `9–18` | Primary choropleth (mutually exclusive with other filled choropleths) |
| **Climate** | Daytime Surface Temperature (Track B ΔLST) | **Reuse existing** (`/api/urban-lst/predictions`, ward grid-scores) | Frozen CatBoost on Landsat 8/9 (2021–2025) | ~100m TIRS → H3 r8 | `9–18` | Primary choropleth (strictly independent of CMIP6 SSP controls) |
| **Climate** | Future Climate Scenario (Tmax/Tmin/Prec) | **Reuse existing** (inspect/compare via CMIP6 endpoints) | WorldClim v2.1 CMIP6 (4 SSPs × 3 GCMs) | 2.5 arc-min (~4.5 km) | `9–18` | Scenario selector + metric overlay |
| **Climate** | Historical Heat Patterns (Day/Night SUHI) | **Future research** (requires VIIRS `VNP21A1D/N` backend pipeline) | VIIRS `VNP21A1D/N` (proposed) | 750m native / 1 km grid | `9–13` | Corporation/macro-zone only (never H3 r8) |
| **Vulnerability** | Adaptation Priority Index (API) | **Reuse existing** (`/api/adaptation-priority/wards`) | Stage 7 equal-weight `0.25(H+E+S+A)` | GBA Ward (H3 r8 + 4.5 km) | `9–16` | Primary choropleth (ward mode only) |
| **Vulnerability** | Composite Thermal Vulnerability | **Reuse existing** (`/api/urban-vulnerability/grid-scores`, ward grid-scores) | Multi-source IPCC composite | 10m – 4.5 km join | `9–18` | Primary choropleth |
| **Vulnerability** | Surface Heat Sensitivity | **Reuse existing** | ESA WorldCover 2021 v200 | 10m → H3 r8 / Ward | `9–18` | Primary choropleth |
| **Vulnerability** | Green & Blue Cooling | **Reuse existing** | ESA WorldCover 2021 | 10m → H3 r8 / Ward | `9–18` | Primary choropleth |
| **Vulnerability** | Population Exposure (2020) | **Reuse existing** | WorldPop 2020 UN-adjusted | ~100m → H3 r8 / Ward | `9–18` | Primary choropleth |
| **Urban Morphology** | Building Footprints & 3D Heights | **Frontend change** (Mapbox native vector `building` / Standard 3D) | Mapbox Streets v8 / OSM (mixed) | Vector building polygons | `13.5+` (2D), `14.5+` (3D) | **Stackable** on top of any choropleth at low/medium fill opacity |
| **Urban Morphology** | Built-up Density / Land Cover | **Frontend + minor API expose** (already in `bengaluru_static_h3_r8_v1.parquet` & ward detail `tree/built_up/water_fraction`) | ESA WorldCover 2021 + MS Buildings 2026 | 10m / H3 r8 | `9–18` | Primary choropleth or drawer inspection |
| **Urban Morphology** | Street Network | **Reuse basemap** (Mapbox vector roads, styled cleanly) | Mapbox Streets / OSM | Vector roads | `11–18` | Always-on basemap context toggle |
| **Accessibility** | Street & Amenity Access (Composite) | **Reuse existing** (`/api/urban-accessibility/grid-scores`, ward grid-scores) | 2026 OSM walking graph | H3 r8 walking network | `9–18` | Primary choropleth |
| **Accessibility** | Park Accessibility / Healthcare Accessibility / Street Connectivity | **Frontend change** (sub-metrics already returned per cell/ward in existing APIs!) | 2026 OSM walking graph + parks/hospitals | H3 r8 walking network | `9–18` | Primary choropleth (one active at a time) |
| **Administrative** | GBA Boundary & 5 Corporations | **Reuse existing** (`corporations_geojson` in `/api/urban-wards/boundaries`) | Govt. of Karnataka Nov/Dec 2025 Gazette | Vector polygons | `9–18` | **Stackable** outline overlay |
| **Administrative** | 369 Ward Boundaries | **Reuse existing** (`wards_geojson`) | Govt. of Karnataka Nov/Dec 2025 Gazette | Vector polygons | `10–18` | **Stackable** outline overlay (even in H3 mode!) |
| **Administrative** | H3 r8 Grid | **Reuse existing** (`/api/urban-grid`) | Canonical Bengaluru H3 r8 (4,752 cells) | ~0.74 km² hexagons | `10.5–18` | **Stackable** subtle wireframe or primary choropleth |

### 7.2 Layer Combinations to Prevent (Cartographic & Scientific Guardrails)
1. **Never stack two filled choropleths simultaneously** (e.g., Track B ΔLST fill + CMIP6 Heat Hazard fill): alpha-blending two continuous colour ramps creates unreadable muddy colours and conflates daytime surface skin temperature with 4.5 km future air-temperature projections. Enforce **1 active analytical fill layer** + **multiple toggleable structural/context overlays** (ward outlines, corporation outlines, H3 wireframe, 3D buildings, labels).
2. **Never combine API (`adaptation_priority`) with H3 cell mode** (API is defined and Monte Carlo-validated at the 369-ward scale — already enforced in `MapLayerDock.tsx:287`).
3. **Never show 3D building extrusions at city-wide zoom (`zoom < 14.0`)**: causes severe visual clutter and GPU overdraw across Bengaluru.
4. **Never imply CMIP6 SSP controls alter Track B ΔLST, WorldPop 2020, WorldCover 2021, or OSM Accessibility**: keep an explicit *"Static layer — independent of CMIP6 scenario"* indicator whenever a non-CMIP6 layer is active.

---

## 8. Proposed Map Architecture (Evaluated Against Current Codebase)

The proposed modular architecture cleanly decomposes `frontend/components/MapboxView.tsx` (currently 2,456 lines) into cohesive TypeScript modules under `frontend/components/map/` **without changing any backend API or breaking `/compare` dual-map sync**:

```text
frontend/components/map/
├── MapController.tsx          # Thin React shell: mounts mapboxgl.Map once, owns style-ready epoch
├── basemapManager.ts          # Manages 3 basemaps (dark-v11, satellite-streets-v12, standard/3D),
│                              #   style.load restoration, lightPreset, pitch/maxZoom transitions
├── analyticalLayerManager.ts  # Registers/updates H3 & Ward sources/layers, paint-only opacity updates,
│                              #   slot vs beforeId compatibility across Standard & Classic styles
├── morphologyLayerManager.ts  # Zoom-gated 2D footprints & 3D fill-extrusion buildings + height disclosure
├── interactionManager.ts      # Feature-state hover, imperative DOM tooltip, ward/H3/building selection
└── mapLayerRegistry.ts        # Single source of truth for the 5 layer groups, legends, provenance, guardrails
```

### Critical Mapbox GL JS v3 Technical Mechanics
1. **Safe Style Switching (`setStyle` + `style.load`):**
   - In Mapbox GL JS v3, `map.setStyle(nextStyleUrl)` wipes all runtime sources (`URBAN_H3_SOURCE_ID`, `URBAN_WARD_SOURCE_ID`, `URBAN_CORP_SOURCE_ID`) and custom layers.
   - **Solution:** Store a `styleEpoch` counter in `MapController`. When the user switches basemaps (`dark` ↔ `satellite` ↔ `3d`), `basemapManager.ts` saves nothing in React — because `ExploreWorkspace` already holds `selectedWardUid`, `selectedCellId`, `activeLayer`, `opacity`, `wardBoundaries`, `wardGridScores`, and `ScenarioContext` holds the CMIP6 scenario!
   - On `map.once("style.load", ...)`:
     1. Apply basemap-specific configs (e.g., green park/vegetation accents on `dark-v11`, or `map.setConfigProperty("basemap", "lightPreset", "dusk")` on `standard`).
     2. Re-hydrate all active analytical & administrative sources/layers from the already-cached in-memory GeoJSON refs (zero network refetch!).
     3. Re-bind layer-specific interaction handlers and re-apply the current selection highlight.
     4. Never reset camera center/zoom (only smoothly ease `pitch` between `0°` and `45°` when toggling 3D Morphology mode).
2. **Handling `slot` (Standard) vs. `beforeId` (Classic `dark-v11` / `satellite-streets-v12`):**
   - Create one helper `addAnalyticalLayer(map, layerSpec, basemapMode)`:
     - On **Classic styles** (`dark-v11`, `satellite-streets-v12`): insert before `firstSymbolLayerId` so city/road/ward labels stay sharp above the choropleth.
     - On **Mapbox Standard / Standard Satellite**: omit `beforeId` and set `slot: "middle"` + `"fill-emissive-strength": 0.65` (so `dusk`/`night` 3D lighting does not darken analytical choropleth colours).
3. **Decouple Data Updates from Paint Updates:**
   - Currently in `MapboxView.tsx:1671–1718`, dragging the opacity slider re-runs `applyUrbanH3Surface` / `applyUrbanWardSurface` and calls `source.setData(geojson)` on 4,752 polygons! Splitting `updateSourceData()` from `updateLayerPaint(opacity)` makes opacity dragging 60fps instantaneous.

---

## 9. Performance & Technical Risks

Preserving Stage 10.2's ~150 ms backend latency requires preventing frontend GPU/memory bottlenecks:

| Risk Area | Root Cause / Impact | Mitigation (Simplest Robust Architecture) |
|---|---|---|
| **H3 Polygon Re-Serialization (4,752 cells)** | Calling `source.setData()` on opacity/hover/selection changes triggers WebWorker GeoJSON retiling (~80–150 ms stutter). | Separate `setData()` (only when dataset/layer changes) from `setPaintProperty()` (opacity) and `setFilter()` / `setFeatureState()` (selection/hover). |
| **Giant Building-Footprint GeoJSON** | Bengaluru has >1.5 million building footprints; loading them as GeoJSON would crash browser tabs (>250 MB JSON). | **Strictly prohibited.** Use Mapbox's built-in vector tiles (`composite` `building` / Standard 3D) for interactive rendering at `zoom ≥ 13.5–14.5`. If custom Overture/Google 2.5D building tiles are ever needed in a future stage, serve via static **PMTiles** (HTTP range requests, zero tile server) — not GeoJSON. |
| **3D Extrusion GPU Overdraw & Mobile Perf** | Rendering 3D buildings at low zoom or on mobile GPUs drops FPS below 20 and increases WebGL memory. | Gate 3D extrusions to `minzoom: 14.5`, cap `pitch ≤ 50°`, disable 3D mode by default on narrow/touch viewports (`< 768px`), and keep `antialias` off unless 3D mode is active. |
| **Style-Switch Memory Leaks / Duplicate Handlers** | Repeated `setStyle()` calls without cleaning up old `map.on("click", layerId, ...)` listeners or cached GeoJSON references leak memory and fire duplicate clicks. | Centralise listener cleanup in `interactionManager.ts` tied to `styleEpoch`; reuse single memoized GeoJSON objects across style switches. |
| **Dual-Map `/compare` Memory** | `/compare` mounts two `MapboxView` instances simultaneously. | Keep `/compare` locked to lightweight 2D Dark / Satellite basemaps (disable 3D extrusion in dual-map compare mode) to stay within WebGL context limits. |
| **Minor P2 URL-Sync Race (Observed in Stage 10.2 QA)** | Rapid back-to-back clicks on two different scenario controls after a deep-linked URL briefly reverted the URL query string. | Fix `ScenarioContext.tsx` functional state updater / `router.replace` batching during Stage 12 UI work. |

---

## 10. Prioritised Recommendations & Decision Matrix

### 10.1 Decision Matrix

| Proposed Improvement | Classification | Sci. Value | Product Value | Tech Complexity | Data Avail. | Impl. Cost | Key Scientific Risk | Dependencies |
|---|---|---|---|---|---|---|---|---|
| **3 Basemap Modes (Satellite, Dark Analytical w/ green accents, 3D Morphology) + `style.load` Manager** | **IMPLEMENT DURING UI REDESIGN** | Medium | **Very High** | Medium | Ready (`mapbox-gl@3.23.1`) | Medium (frontend only) | Must not distort risk ramp legibility under 3D lighting | Refactor `MapboxView.tsx` |
| **Prominent Uncertainty & Evidence-Quality UI (Stage 7.1 rank intervals, 3-GCM spread, coverage, Track B `R²≈0.20`)** | **IMPLEMENT DURING UI REDESIGN** | **Very High** | **Very High** | Low | **Already in API** | Low (frontend only) | Never call Dirichlet intervals "confidence intervals" | None |
| **5-Group GIS Layer Panel + Paint-Only Opacity + Accessibility Sub-Layers** | **IMPLEMENT DURING UI REDESIGN** | High | **Very High** | Low–Medium | **Already in API** | Medium (frontend only) | Prevent stacking two filled choropleths | `MapLayerDock.tsx`, `ExploreWorkspace.tsx` |
| **Native 3D Building Extrusion at `zoom ≥ 14.5` (Mapbox vector tiles + height caveat)** | **IMPLEMENT DURING UI REDESIGN** | Medium | **Very High** | Medium | Ready (Mapbox tiles) | Low–Medium | Must disclose mixed sourced vs. default heights | `basemapManager.ts`, `morphologyLayerManager.ts` |
| **Fix P2 `ScenarioContext` Rapid Multi-Control URL-Sync Race** | **IMPLEMENT NOW / START OF STAGE 12** | Low | High | Low | N/A | Very Low | None | `ScenarioContext.tsx` |
| **MODIS / VIIRS Day vs. Night LST (`VNP21A1D/N`) Historical Diurnal Module** | **DEFER TO FUTURE RESEARCH** | **Very High** | High | Medium–High | Open (NASA LP DAAC) | Medium–High | 1 km resolution must never be presented as H3 r8 | Offline Earthdata ingestion + new Parquet asset |
| **Google Open Buildings 2.5D Temporal (4m, 2016–2023) Height Analytics** | **DEFER TO FUTURE RESEARCH** | High | High | Medium–High | Open (CC BY 4.0) | Medium–High | Sentinel-2 modelled height, not LiDAR | Offline zonal aggregation + new Parquet asset |
| **CatBoost Conformal Prediction Intervals & Land-Cover Error Stratification** | **DEFER TO FUTURE RESEARCH** | High | Medium | Medium | Local ML cache | Medium | Must preserve spatially blocked validation | Offline ML evaluation script |
| **GHSL R2023A (`GHS-BUILT-H`, `GHS-BUILT-V`, `GHS-BUILT-S`, `GHS-POP`)** | **DEFER TO FUTURE RESEARCH** | Low–Medium | Low | Medium | Open (CC BY 4.0) | Medium | 2018 temporal lag; 100m DEM/canopy height bias | Offline zonal pipeline (superseded by Google 2.5D for heights) |
| **Raw GeoJSON Building Footprints (>1.5M polygons) or Custom Tile Server** | **DO NOT IMPLEMENT** | Low | Negative (lag/crash) | High | Open | High | None — pure engineering anti-pattern | — |
| **Retraining Track B ML on 1 km MODIS/VIIRS or 100m GHSL** | **DO NOT IMPLEMENT** | Negative (scale mismatch) | Low | High | Open | High | Ecological fallacy / spatial-scale conflation | — |

### 10.2 Direct Answers to the 12 Decision Questions

1. **Which scientific datasets genuinely improve the current product?**  
   **VIIRS `VNP21A1D/N`** (for daytime vs. nighttime heat retention at city/corporation scale) and **Google Open Buildings 2.5D Temporal (4m, 2016–2023)** (for estimated building heights and vertical growth analytics). Both should be deferred to a dedicated post-redesign scientific stage rather than blocking Stage 12.
2. **Which datasets are interesting but unnecessary right now?**  
   **GHSL R2023A** (`GHS-BUILT-S/V/H/POP`, 2018 100m anchor — largely redundant with 10m WorldCover 2021 + 2026 MS Buildings + WorldPop 2020) and **Overture Maps raw vector builds** (unnecessary while Mapbox native vector tiles serve 3D building inspection).
3. **Should GHSL be integrated now?**  
   **No.** Defer to future research; if Bengaluru vertical-morphology analytics are added later, prefer Google Open Buildings 2.5D (4m, 2023) over GHSL's 100m 2018 height grid.
4. **Should MODIS/VIIRS be integrated now?**  
   **No.** Defer to a future diurnal-heat stage (using `VNP21A1D/N` as descriptive historical analysis at explicit 1 km / corporation scale, never merged into H3 r8).
5. **Should uncertainty information become more prominent in the UI?**  
   **Yes — top priority for Stage 12.** Promote Stage 7.1 `ranking_robustness` & P10–P90 weight-sensitivity intervals, 3-GCM spread, area coverage %, small-ward warnings, and Track B `R² ≈ 0.20` directly into the primary drawers and layer legend.
6. **Can we support satellite and dark vector basemaps without backend changes?**  
   **Yes, 100% frontend-only** via `mapbox-gl@3.23.1` (`dark-v11` + `satellite-streets-v12`) with a `style.load` source/layer restoration manager.
7. **Can we implement 3D buildings using our existing Mapbox architecture?**  
   **Yes, 100% frontend-only** using `mapbox://styles/mapbox/standard` (`lightPreset: "dusk"`) or `dark-v11` + `composite` `building` `fill-extrusion` at `zoom ≥ 14.5` (raising `maxZoom` from `16` to `18.5`).
8. **What is the best source of building-height data for Bengaluru?**  
   - **For interactive 3D map rendering (Stage 12):** Mapbox native vector tiles (`Standard` / `Streets v8` `building` layer) with explicit mixed-height provenance disclosure.  
   - **For future ward/H3 analytical height metrics (post-Stage 12):** **Google Open Buildings 2.5D Temporal Dataset (2023, 4m, CC BY 4.0)**, clearly labeled as Sentinel-2 modelled height estimates.
9. **What components need modification?**  
   - Refactor `frontend/components/MapboxView.tsx` into modular `frontend/components/map/*` managers.  
   - Upgrade `frontend/components/explore/MapLayerDock.tsx` (5-group GIS layer panel, basemap switcher, zoom hints, provenance popovers).  
   - Update `frontend/components/explore/ExploreWorkspace.tsx` (basemap state, administrative overlay toggles, paint-only opacity).  
   - Enhance `frontend/components/explore/WardContextDrawer.tsx`, `CellContextDrawer.tsx`, and `frontend/components/neighbourhood/WardDossierView.tsx` (Evidence Quality & Uncertainty Strip).  
   - Patch `frontend/lib/scenario/ScenarioContext.tsx` (rapid multi-control URL-sync race).
10. **What are the biggest performance risks?**  
    (a) Calling `source.setData()` on 4,752 H3 polygons during opacity drags; (b) ever loading raw building GeoJSON; (c) rendering 3D extrusions below `zoom 14.5` or in dual-map `/compare`; (d) leaking Mapbox event listeners across `setStyle()` switches.
11. **What should the next implementation stage (Stage 12) accomplish?**  
    Deliver the dark-mode, green-accented **3-basemap Mapbox architecture** (`Dark Analytical`, `Satellite`, `3D Urban Morphology`), the **5-group GIS layer manager**, the **Evidence Quality & Uncertainty Strip**, and the **paint-only opacity / `ScenarioContext` fixes** — with zero backend/model changes and full regression + live browser QA.
12. **What should we explicitly avoid changing?**  
    Do **not** modify frozen Track A/B `.cbm` models, Stage 10.2 backend caching/single-flight/deployment Parquet assets, CMIP6 or vulnerability formulas, Stage 7 API weights/Monte Carlo outputs, Stage 8 intervention rules, or public FastAPI route contracts.

---

## 11. UI/UX Implementation Roadmap & Concise Stage 12 Recommendation

### Stage 12 — Map Architecture & Visual Redesign (Recommended Next Stage — Frontend Only)
- **Phase 12A (Map Engine Modularisation & 3 Basemaps):** Extract `basemapManager.ts`, `analyticalLayerManager.ts`, `morphologyLayerManager.ts`, and `interactionManager.ts` from `MapboxView.tsx`; implement `Dark Analytical` (charcoal/black + muted green cartographic accents), `Satellite` (`satellite-streets-v12`), and `3D Urban Morphology` (`zoom ≥ 14.5`, pitch transition, explicit height caveat) with rock-solid `style.load` restoration and paint-only opacity updates.
- **Phase 12B (5-Group GIS Layer Panel & Guardrails):** Upgrade `MapLayerDock.tsx` to the 5-group taxonomy (`Climate`, `Vulnerability`, `Urban Morphology`, `Accessibility`, `Administrative`), expose existing accessibility sub-metrics and stackable administrative outlines, enforce single-choropleth mutual exclusion, and fix the P2 `ScenarioContext.tsx` URL-sync race.
- **Phase 12C (Uncertainty & Scientific Transparency Polish):** Add the compact **Evidence Quality & Uncertainty Strip** to `WardContextDrawer`, `CellContextDrawer`, and `WardDossierView` (P10–P90 weight-sensitivity interval, 3-GCM spread, area coverage, small-ward badge, Track B `R² ≈ 0.20` caveat).
- **Phase 12D (Validation):** Run full frontend unit tests (`49+` + new basemap/style-restoration tests), production `next build`, and live cold-start browser QA across all 3 basemaps and 5 routes.

### Stage 13+ — Future Scientific Expansion (Deferred)
- **Stage 13A:** Offline VIIRS `VNP21A1D/N` (2015–2025 Mar–May) diurnal daytime vs. nighttime SUHI descriptive layer (1 km / corporation scale).
- **Stage 13B:** Offline Google Open Buildings 2.5D Temporal (2023, 4m) vertical-morphology summary metrics + CatBoost conformal uncertainty intervals.

---

## 12. Official References & Dataset Documentation

- **GHSL R2023A:** European Commission Joint Research Centre (JRC), *GHSL Data Package 2023 (R2023A)* — `GHS-BUILT-S`, `GHS-BUILT-V`, `GHS-BUILT-H`, `GHS-POP`, CC BY 4.0: https://human-settlement.emergency.copernicus.eu/download.php
- **MODIS & VIIRS LST:** NASA LP DAAC — `MOD21A1D` / `MOD21A1N` (Terra MODIS TES 1 km), `MYD11A1` (Aqua MODIS SW 1 km), and `VNP21A1D` / `VNP21A1N` (Suomi-NPP VIIRS TES 750m native / 1 km gridded): https://lpdaac.usgs.gov/products/vnp21a1dv002/ and https://lpdaac.usgs.gov/products/mod21a1dv061/
- **Google Open Buildings 2.5D Temporal Dataset:** Sirko et al., Google Research (2023), 4m Sentinel-2-derived annual presence/count/height (2016–2023), CC BY 4.0: https://sites.research.google/gr/open-buildings/temporal/
- **Overture Maps Buildings:** Overture Maps Foundation Global Buildings Theme (GeoParquet): https://docs.overturemaps.org/guides/buildings/
- **Mapbox GL JS v3 Architecture:** Mapbox GL JS v3 (`Standard`, `Standard Satellite`, `slots`, `setStyle` / `style.load`, `setConfigProperty`, `fill-extrusion`): https://docs.mapbox.com/mapbox-gl-js/guides/migrate-to-v3/ and https://docs.mapbox.com/style-spec/reference/slots/
- **Bengaluru UHI Independent Literature:** Ramachandra, T.V. et al., Centre for Ecological Sciences, Indian Institute of Science (IISc), Bengaluru Urban Heat Island & Land-Use Dynamics studies (Landsat/MODIS + IMD/ground observations); IMD & KSNDMC meteorological networks (*KSNDMC programmatic API & licensing unverified in this read-only audit*).
