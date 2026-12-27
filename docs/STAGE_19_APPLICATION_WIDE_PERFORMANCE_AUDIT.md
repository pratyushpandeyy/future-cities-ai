# Stage 19 — Application-Wide Performance & Loading Audit

**Project:** Future Cities AI — Bengaluru Urban Climate Intelligence Pilot  
**Stage:** 19 — Application-Wide Performance & Loading Audit (Strictly Read-Only Diagnosis)  
**Audit Date:** 2026-12-27  
**Core Non-Negotiable:** No optimisation recommendation may compromise scientific accuracy, spatial resolution, numerical formulas, data completeness, provenance, or epistemic transparency.  

---

## 1. Executive Summary

Future Cities AI is functionally healthy across all six active routes (**0 console errors**, **0 failed HTTP requests**, stable backend RSS at **`684.5–725.5 MB`**), and several areas are already well-optimised (Overview `/` at `28.7 KB` total API payload, GBA Ward Dossier at `105 KB`, Stage 18.1 Three-Ward Showcase at `778.6 KB`, and lazy-loaded Stage 13 VIIRS layers).

However, empirical end-to-end profiling across the frontend, network layer, and FastAPI backend revealed **five high-impact, 100%-correctness-preserving bottlenecks** that dominate perceived latency and transfer volume:

1. **P0 — Single-cell H3 dossier (`/neighbourhood?name=Whitefield`) downloads `~159.6 MB` of JSON (`39.09 MB × 4 SSPs` + vulnerability + accessibility full 4,752-cell grids) to display 1 cell**, stalling for up to `6.0 s` per request.
2. **P0 — No HTTP compression (`GZipMiddleware`) on FastAPI + `40.99 MB` `/api/urban-climate?limit=5000` payload bloat:** Every cell repeats 8 full nested provenance objects (`9,071 B/cell × 4,752 cells = 40.03 MB` raw). Standard GZip alone compresses `/api/urban-climate` by **`98.7%`** (`40.03 MB` → **`511.1 KB`**) and `/api/urban-lst/predictions` by **`97.0%`** (`3.20 MB` → **`97.4 KB`**) with zero schema or analytical change.
3. **P1 — Eager inactive-layer loading on `/explore` (`~47.3 MB` on initial load):** Downloads Climate (`39.09 MB`), Vulnerability (`1.36 MB`), and Accessibility (`1.82 MB`) on mount even though the default active layer is Track B ΔLST (`2.82 MB`).
4. **P1 — Systemic 2-argument `fetchBackendJson` bug silently disables client caching across 10 functions in Stages 15–18** (`adaptationDecisionClient.ts`, `spatialHeatClient.ts`, `urbanAttributesClient.ts`), causing repeated fetches (including `robust-relationships`, `4.54 s` cold) and reverting `60 s` timeouts to `20 s`.
5. **P1 — Cold-start latency spikes on un-warmed Stage 12.6 / 12.8 / 16 stores & single-worker Uvicorn queueing:** `/api/air-quality/overview` (`8.78 s` cold → `18.3 ms` warm), `/api/spatial-heat/robust-relationships` (`4.54 s` cold → `5.2 ms` warm), and cold `/api/environment/current` (`3.08 s` live Open-Meteo/CAMS miss from global `TopNav`) queue concurrent local requests on a single Uvicorn worker.

---

## 2. Complete Route & Feature Inventory (Phase A)

### Global Shell & Shared Providers
- **[layout.tsx](file:///c:/Users/theol/future-cities-ai/frontend/app/layout.tsx):** Loads `Geist`/`Geist_Mono` fonts and **globally imports `mapbox-gl/dist/mapbox-gl.css` (`128.1 KB`)** on every route, even routes without Mapbox.
- **[AppShell.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/shell/AppShell.tsx):** Wraps every route in `ScenarioProvider` (URL-synced SSP/model/year/month) + sticky [TopNav.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/shell/TopNav.tsx).
- **[TopNav.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/shell/TopNav.tsx):** Fires `GET /api/environment/current?neighbourhood=Bengaluru` on initial app mount (deduplicated via `sharedApiCache` when `/` also requests it).

### Frontend Routes & Workflows
| Route | Main Purpose | Major Components Rendered | Initial API Calls | Deferred API Calls | Data Dependencies | Expensive Operations |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`/`** ([page.tsx](file:///c:/Users/theol/future-cities-ai/frontend/app/page.tsx)) | Executive landing brief, 3 scientific pillars, locality links, Overview Advisor | `OverviewPage`, `ClimateAdvisorPanel` | 4 calls: `/api/environment/current`, `/api/urban-lst/models`, 2× `/api/urban-climate?limit=1` | `POST /api/advisor/query` on submit | Track B meta, Open-Meteo/CAMS, CMIP6 sample | None (fast, `~28.7 KB`) |
| **`/explore`** & **`/map`** ([explore/page.tsx](file:///c:/Users/theol/future-cities-ai/frontend/app/explore/page.tsx)) | Primary Mapbox GL map workspace (H3 r8 + 369 GBA Wards + Metro Admin + AQ + VIIRS) | `ExploreWorkspace` (1,433 lines), `MapboxView`, `MapLayerDock`, `MapSearchScenarioBar`, `CellContextDrawer`, `WardContextDrawer`, `AdminReferenceCard` | 8 calls: `urban-grid`, `urban-lst/models`, `urban-lst/predictions(5000)`, `urban-climate(5000)`, `urban-vulnerability/grid-scores(5000)`, `urban-accessibility/grid-scores(5000)`, `urban-wards/boundaries`, `environment/current` | VIIRS grid/ward scores, `urban-wards/grid-scores`, `adaptation-priority/wards`, `metro-admin` overlays, `air-quality/overview`, ward detail, Advisor | All Bengaluru H3 r8 + GBA 369-ward + VIIRS + AQ + CMIP6 stores | `39.09 MB` climate JSON parse + 4,752-cell GeoJSON joins + Mapbox WebGL rendering + 45+ state hooks in root |
| **`/neighbourhood?ward=<uid>`** ([neighbourhood/page.tsx](file:///c:/Users/theol/future-cities-ai/frontend/app/neighbourhood/page.tsx)) | Full GBA Ward Dossier (vulnerability, API, VIIRS, attributes, interventions, Stage 17 decision, Advisor) | `WardDossierView`, `WardAdaptationPrioritySection`, `WardInterventionsSection`, `MultiHazardContextSection`, `HistoricalDayNightHeatSection`, `WardAttributeProfileSection`, `WardAdaptationDecisionSection`, `ClimateAdvisorPanel` | 11 calls: 4× `urban-wards/{uid}` (4 SSPs), `adaptation-priority/wards/{uid}`, `interventions/wards/{uid}`, `multi-hazard/ward/{uid}`, `historical-heat/ward/{uid}`, `urban-attributes/wards/{uid}`, `adaptation-decision/wards/{uid}`, `environment/current` | `POST /api/advisor/query` | Stage 6C–17 ward services | Overlapping backend ward assembly across 11 small calls (`~105 KB` total; fast) |
| **`/neighbourhood?name=<loc>`** ([NeighbourhoodDossier.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/neighbourhood/NeighbourhoodDossier.tsx)) | H3 r8 Cell Dossier (Track B LST, live env, 4-SSP table, vulnerability, accessibility, Advisor) | `CellNeighbourhoodDossier`, `ScenarioSelectors`, `ClimateAdvisorPanel` | 10 calls: 2× `environment/current`, `urban-lst/predictions(limit=1)`, **4× `urban-climate(limit=5000)`**, `urban-vulnerability/grid-scores(5000)`, `urban-accessibility/grid-scores(5000)` | `POST /api/advisor/query` | Full 4,752-cell climate, vuln & access grids | **`~159.6 MB` JSON download & parse** for 1 H3 cell (`2.7–6.0 s` per climate request) |
| **`/compare`** ([CompareWorkspace.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/compare/CompareWorkspace.tsx)) | Side-by-side synchronized CMIP6 Scenario A vs B Mapbox maps | `CompareWorkspace`, 2× `MapboxView`, `ScenarioSelectors`, `ClimateAdvisorPanel` | 4 calls: `urban-grid(r8)`, 2× `urban-climate(limit=5000)`, `environment/current` | `POST /api/advisor/query` when Advisor opened | 4,752 H3 polygons + 2× 4,752 climate cells | **`~79.6 MB` JSON parse** + dual Mapbox WebGL canvases |
| **`/compare?mode=wards`** | GBA Ward-to-Ward Physical, Thermal & Decision Comparison | `CompareWorkspace`, `WardComparisonPanel` | 4 calls: `/api/urban-wards`, `/api/urban-attributes/compare`, `/api/adaptation-decision/compare`, `environment/current` | Re-fetch on Ward A/B change | Stage 15 + Stage 17 ward comparison | Lightweight (`~60 KB`); Stage 18.1 eliminated unused CMIP6 fetches |
| **`/compare?mode=showcase`** | Stage 18 Three-Ward Product Demonstration (`central_033`, `west_050`, `east_010`) | `CompareWorkspace`, `ThreeWardShowcasePanel` (memoized SVG map + sections + matrix) | 3 calls: `/api/adaptation-decision/demonstration` (`43.9 KB`), `/api/urban-wards/boundaries` (`732.8 KB`), `environment/current` | Expand 51-row matrix (client-only) | Stage 18 orchestrator + 369 GBA boundaries | Stage 18.1 already optimised (`778.6 KB` total, `137 ms` backend processing) |
| **`/insights`** ([InsightsWorkspace.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/insights/InsightsWorkspace.tsx)) | City-wide Track B distribution, 4×4 SSP×Period table, Stage 15 correlations, Stage 16 spatial heat & LISA SVG map | `InsightsWorkspace`, `HeatAttributeAnalysisSection`, `SpatialHeatIntelligenceSection`, `GbaLisaClusterMap` | **23 calls:** `urban-lst/predictions(5000)`, **16× `urban-climate(limit=5)`**, `urban-attributes/heat-correlations`, `spatial-heat/autocorrelation`, `spatial-heat/urban-peri-urban`, `spatial-heat/robust-relationships`, `urban-wards/boundaries`, `environment/current` | Re-fetch 16× climate on month/model change; scope toggle on Stage 15/16 | Full Track B predictions + CMIP6 + Stage 15/16 spatial stats | 23 simultaneous requests (`~4.6 MB`); `robust-relationships` takes `4.54 s` cold; client cache broken on Stage 15/16 |

### Backend API Surface
35 route modules mounted in [main.py](file:///c:/Users/theol/future-cities-ai/backend/app/main.py) (`health`, `environment`, `urban_grid`, `urban_climate`, `urban_lst`, `urban_vulnerability`, `urban_accessibility`, `urban_wards`, `adaptation_prioritisation`, `intervention_intelligence`, `historical_heat`, `urban_attributes`, `spatial_heat`, `adaptation_decision`, `air_quality`, `multi_hazard`, `metro_admin_geography`, `admin_analytics`, `advisor`, `rag`, `explain`, `search`, `spatial`, plus legacy city/scenario routes).

---

## 3. Route-by-Route Loading & Network Analysis (Phase B)

| Route | Backend API Calls | Total Raw API Payload | Largest Single Request | Duplicate / Unnecessary Calls | Console Errors / Failed HTTP |
| :--- | :---: | ---: | :--- | :--- | :---: |
| `/` (Overview) | 4 | **`28.7 KB`** | `/api/urban-climate?...&limit=1` (`10.7 KB`) | None (`TopNav` + `OverviewPage` cleanly deduplicated) | `0` / `0` |
| `/explore` | 8 | **`~47.3 MB`** | `/api/urban-climate?...&limit=5000` (`39.09 MB`) | Eagerly fetches Climate (`39.1 MB`), Vulnerability (`1.36 MB`), and Accessibility (`1.82 MB`) while Track B ΔLST is active | `0` / `0` |
| `/neighbourhood?ward=central_033` | 11 | **`~105 KB`** | `/api/adaptation-decision/wards/central_033` (`37.6 KB`) | 4× `urban-wards/{uid}` + overlapping sub-section calls (all small) | `0` / `0` |
| `/neighbourhood?name=Whitefield` | 10 | **`~159.6 MB`** | 4× `/api/urban-climate?...&limit=5000` (`39.09 MB` each) | **Critical:** 6 full 4,752-cell grid requests for 1 H3 cell + duplicate `environment/current` (`neighbourhood` then `h3_index`) | `0` / `0` |
| `/compare` (CMIP6 Scenarios) | 4 | **`~79.6 MB`** | 2× `/api/urban-climate?...&limit=5000` (`39.09 MB` each) | None, but uncompressed `40.99 MB` × 2 payloads | `0` / `0` |
| `/compare?mode=showcase` | 3 | **`778.6 KB`** | `/api/urban-wards/boundaries` (`732.8 KB`) | None (Stage 18.1 eliminated `83.48 MB` waste) | `0` / `0` |
| `/insights` | 23 | **`~4.6 MB`** | `/api/urban-lst/predictions?limit=5000` (`2.82 MB`) | 16 separate `/api/urban-climate?limit=5` requests (`710 KB`); Stage 15/16 client caching broken | `0` / `0` |

### Why `/api/urban-climate?limit=5000` is `40.03 MB`
Direct inspection of the live JSON response shows `cell_count = 4,752` and **`9,071 bytes` per cell**. Each cell embeds 8 metric objects (`future_tmax_c`, `future_tmin_c`, `future_precipitation_mm`, `daytime_heat_exposure`, `nighttime_heat_exposure`, `thermal_range`, `precipitation_exposure`, `precipitation_change_pct`), and every one of those 8 objects repeats identical provenance/method/resolution/ensemble metadata strings — **`38,016` duplicate metadata blocks per response**. Compressing the exact same JSON with standard GZip (`level=6`) shrinks it from **`40,029.5 KB` → `511.1 KB` (`98.7%` reduction)** without changing a single byte of the JSON schema.

---

## 4. Frontend Rendering, Caching & Bundle Analysis (Phase C)

### Largest Production Build Chunks (`frontend/.next/static/chunks/`)
| Chunk | Size (KB) | Likely Contents | Audit Finding |
| :--- | ---: | :--- | :--- |
| `15_qplo3rv98n.js` | **`1,897.0 KB`** | `mapbox-gl` v3.23.1 | Statically imported by `CompareWorkspace.tsx` (loaded even on `?mode=showcase` & `?mode=wards`) and `ExploreWorkspace.tsx`. Dynamic `next/dynamic({ ssr: false })` import in `CompareWorkspace` avoids parsing 1.9 MB JS on non-Mapbox compare modes. |
| `07lhk_q6pmm3r.js` | `222.2 KB` | React / Next runtime | Expected core runtime. |
| `0aqsx66b2d_pf.js` | `146.8 KB` | Next.js App Router client | Expected core runtime. |
| `11nob7rs~bj0e.css` | **`128.1 KB`** | `mapbox-gl/dist/mapbox-gl.css` | Globally imported in `app/layout.tsx`, loaded on `/`, `/neighbourhood`, `/insights`, `/compare?mode=showcase`. Moving import into `MapboxView.tsx` restricts it to map routes. |
| `03~yq9q893hmn.js` | `110.0 KB` | `framer-motion` / UI utilities | Expected shared UI chunk. |

### Confirmed Frontend Code & Caching Issues
1. **Broken `fetchBackendJson` 2-argument calls (10 functions across 3 files):**
   - Signature in [config.ts](file:///c:/Users/theol/future-cities-ai/frontend/lib/api/config.ts#L140-L144) is `fetchBackendJson(path, init?, options?)`.
   - [adaptationDecisionClient.ts](file:///c:/Users/theol/future-cities-ai/frontend/lib/api/adaptationDecisionClient.ts) (3 functions), [spatialHeatClient.ts](file:///c:/Users/theol/future-cities-ai/frontend/lib/api/spatialHeatClient.ts) (3 functions), and [urbanAttributesClient.ts](file:///c:/Users/theol/future-cities-ai/frontend/lib/api/urbanAttributesClient.ts) (4 functions) pass `{ cacheTtlMs, timeoutMs, ...options }` as the **2nd argument (`init`)** instead of the **3rd argument (`options`)**.
   - **Impact:** Zero client-side caching, zero in-flight deduplication, lost `AbortSignal` propagation, and `60 s` timeouts silently reverted to `20 s` across all Stage 15–18 endpoints.
2. **Oversized root state container in [ExploreWorkspace.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/explore/ExploreWorkspace.tsx) (1,433 lines, 45+ `useState` hooks):**
   - Opacity slider changes, ward/cell clicks, and overlay toggles re-run the entire `ExploreWorkspace` render body. While `MapboxView` already has memoized/decoupled `useEffect` hooks (Stage 12.1), isolating drawer/dock state would further reduce React reconciliation overhead.
3. **Unbounded module-level `Map` caches in 4 clients + `ApiResponseCache`:**
   - `airQualityClient.ts`, `historicalHeatClient.ts`, `metroAdminClient.ts`, and `multiHazardClient.ts` keep module-level `Map` caches with no TTL and no max-entry bound (and pass `{ signal }` in `init`, which `fetchBackendJson` overwrites with its internal `controller.signal`). `sharedApiCache` in `config.ts` expires entries lazily on `get()` only, without an entry cap.

---

## 5. Backend & Data Pipeline Analysis (Phase D)

Measured live against `http://127.0.0.1:8000` (3 runs per endpoint; `1st ms` reflects first sweep call, `Med ms` reflects warm 3-run median; GZip measured at standard `compresslevel=6`):

| Endpoint | Status | 1st ms | Warm Med ms | Raw KB | Gzip KB | Gzip Savings | Notes |
| :--- | :---: | ---: | ---: | ---: | ---: | ---: | :--- |
| `/health` | 200 | `440.5` | `8.8` | `0.0` | `0.0` | — | Fast |
| `/api/environment/current?neighbourhood=Bengaluru` | 200 | **`3,075.2`** | `29.7` | `2.0` | `1.0` | `51.7%` | Upstream Open-Meteo/CAMS fetch on cache miss |
| `/api/urban-grid?location=bengaluru&resolution=8` | 200 | `134.0` | `28.8` | **`1,477.4`** | `200.5` | **`86.4%`** | Warmed at startup |
| `/api/urban-climate?...&limit=5000` | 200 | **`5,609.3`** | **`430.2`** | **`40,029.5`** | **`511.1`** | **`98.7%`** | Largest payload & serialization cost in app |
| `/api/urban-climate?...&limit=1` | 200 | `14.9` | `5.8` | `10.7` | `1.8` | `83.1%` | Very fast when bounded |
| `/api/urban-lst/models` | 200 | `18.9` | `6.4` | `4.7` | `1.5` | `67.1%` | Fast |
| `/api/urban-lst/predictions?...&limit=5000` | 200 | `99.8` | `73.4` | **`3,202.0`** | `97.4` | **`97.0%`** | Huge GZip win |
| `/api/urban-vulnerability/grid-scores?...&limit=5000` | 200 | `26.3` | `31.3` | **`1,389.5`** | `96.1` | **`93.1%`** | Fast compute; huge GZip win |
| `/api/urban-accessibility/grid-scores?...&limit=5000` | 200 | `72.6` | `63.3` | **`1,862.3`** | `169.7` | **`90.9%`** | Fast compute; huge GZip win |
| `/api/urban-wards/boundaries` | 200 | `25.8` | `30.3` | **`732.8`** | `153.5` | **`79.0%`** | Static GeoJSON; good HTTP cache candidate |
| `/api/urban-wards/grid-scores` | 200 | `16.0` | `9.2` | `317.3` | `27.8` | `91.2%` | Very fast |
| `/api/urban-wards/central_033` | 200 | `30.0` | `6.0` | `8.1` | `2.7` | `67.1%` | Very fast |
| `/api/adaptation-priority/wards` | 200 | `15.0` | `11.1` | `357.8` | `29.1` | `91.9%` | Very fast |
| `/api/adaptation-priority/wards/central_033` | 200 | `13.2` | `29.4` | `6.1` | `2.0` | `67.8%` | Fast |
| `/api/interventions/wards/central_033` | 200 | `37.1` | `8.5` | `74.9` | `11.8` | `84.3%` | Very fast |
| `/api/historical-heat/overview` | 200 | `109.5` | `16.3` | `13.8` | `3.8` | `72.8%` | Fast |
| `/api/historical-heat/ward/central_033` | 200 | `30.8` | `8.0` | `4.5` | `1.7` | `61.2%` | Very fast |
| `/api/urban-attributes/wards/central_033` | 200 | `114.6` | `30.5` | `10.2` | `2.5` | `75.3%` | Fast |
| `/api/urban-attributes/compare` | 200 | `11.8` | `9.5` | `12.2` | `3.2` | `74.1%` | Very fast |
| `/api/urban-attributes/heat-correlations?scope=gba_wards` | 200 | `88.7` | `16.4` | `10.7` | `1.4` | `87.0%` | Fast |
| `/api/spatial-heat/autocorrelation?scope=gba_wards` | 200 | `675.4` | `24.5` | `124.6` | `18.3` | `85.3%` | Warm cache works well |
| `/api/spatial-heat/urban-peri-urban` | 200 | `993.0` | `4.9` | `4.7` | `1.6` | `65.3%` | Warm cache works well |
| `/api/spatial-heat/robust-relationships?scope=gba_wards` | 200 | **`4,543.6`** | `5.2` | `6.3` | `1.3` | `78.8%` | Spatial block bootstrap; slow cold, instant warm |
| `/api/adaptation-decision/wards/central_033` | 200 | `203.3` | `63.8` | `37.6` | `5.9` | `84.3%` | Fast |
| `/api/adaptation-decision/compare` | 200 | `115.9` | `98.9` | `6.7` | `2.2` | `67.7%` | Fast |
| `/api/adaptation-decision/demonstration` | 200 | `262.0` | `77.4` | `43.9` | `7.5` | `82.8%` | Optimised in Stage 18.1 |
| `/api/air-quality/overview` | 200 | **`8,780.9`** | `18.3` | `45.5` | `3.3` | `92.7%` | Live upstream AQ fetch / store init on cold call |
| `/api/admin-analytics/levels` | 200 | `699.7` | `22.9` | `3.7` | `1.0` | `72.0%` | Fast warm |
| `/api/multi-hazard/ward/central_033` | 200 | **`2,011.1`** | `20.0` | `16.2` | `4.3` | `73.3%` | Cold AQ/hazard init; fast warm |

---

## 6. Memory & Runtime Stability Analysis (Phase E)

- **Backend RSS (`uvicorn app.main:app` `python.exe` PID `19220`):**
  - After startup store warmup + initial traffic: **`684.5 MB`**.
  - After sweeping all remaining Stage 12–18 endpoints (VIIRS, Air Quality, Admin Analytics, Multi-Hazard, Spatial Heat): **`725.5 MB`** (`+41.0 MB` one-time lazy store hydration, stable thereafter).
  - **Assessment:** Expected static geospatial/ML cache footprint; no runaway backend leak observed.
- **Frontend Client Memory Risks (Extended Usage):**
  - Holding multiple uncompressed `40.99 MB` `UrbanClimateResponse` objects inside `sharedApiCache` (e.g., visiting `/neighbourhood?name=Whitefield` caches 4 SSPs = **`164 MB`** of JS object graphs; switching scenarios on `/explore` or `/compare` adds `~41 MB` per scenario) with **no LRU cap** will grow browser tab heap substantially during long multi-scenario sessions.
  - Four client modules (`airQualityClient`, `historicalHeatClient`, `metroAdminClient`, `multiHazardClient`) use unbounded module-level `Map` caches that never evict.

---

## 7. Realistic User Workflow Measurements (Phase F)

| Workflow | Observed Behaviour & Bottlenecks | Errors / Failed HTTP |
| :--- | :--- | :---: |
| **1. General Exploration (`/` → `/explore` → layer switch → dossier)** | `/` loads instantaneously (`28.7 KB`). `/explore` triggers a `~47.3 MB` burst (`~3.3 s` backend serialization) due to eager Climate/Vulnerability/Accessibility fetches while Track B is active. Switching to `VIIRS Daytime LST` was responsive and cleanly lazy-loaded only `historical-heat/grid-scores`. Ward Dossier (`/neighbourhood?ward=central_033`) loaded rapidly (`~105 KB`). | `0` / `0` |
| **2. Ward Comparison (`/compare?mode=wards`)** | Lightweight (`~60 KB`), zero unused CMIP6 fetches after Stage 18.1; re-fetches on navigation due to 2-arg `fetchBackendJson` bug in `urbanAttributesClient` & `adaptationDecisionClient`. | `0` / `0` |
| **3. Three-Ward Demonstration (`/compare?mode=showcase`)** | Already optimised in Stage 18.1 (`778.6 KB` total, `137 ms` backend processing, 369 SVG paths, 51-row collapsible matrix, zero overflow). | `0` / `0` |
| **4. Climate Scenarios (`/compare`)** | Cleanly loads on demand (`~79.6 MB` raw for 2 scenarios + grid), but uncompressed `40.99 MB × 2` payloads cause noticeable download/parse wait. | `0` / `0` |
| **5. Historical Heat (VIIRS on `/explore` & Ward Dossier)** | Already lazy-loaded on `/explore` (`historical-heat/grid-scores?season=all` only fetched when VIIRS layer selected); Ward Dossier VIIRS detail is `4.5 KB` (`8.0 ms` warm). | `0` / `0` |
| **6. Air Quality (`/api/air-quality/overview` & multi-hazard)** | Cold call takes `8.78 s` (`18.3 ms` warm). Lazy-loaded on `/explore` (defaults OFF); well-scoped on `WardDossierView` (`16.2 KB`). | `0` / `0` |
| **7. Advisor (`POST /api/advisor/query`)** | Deferred cleanly until user submits a query (zero eager page-load cost). End-to-end LLM latency depends on external Gemini/OpenAI API and was not re-benchmarked in this read-only audit (previously profiled in Milestone 4 Phase 5). | N/A (deferred) |

---

## 8. Confirmed Bottlenecks vs. Acceptable Performance (Phase G)

### Prioritised Optimisation Recommendations

| Priority | Route / Feature | Component / Endpoint | Measured Impact | Root Cause | Proposed Fix | Expected Improvement | Risk / Analytical Safety |
| :---: | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **P0** | `/neighbourhood?name=<loc>` (Cell Dossier) | [NeighbourhoodDossier.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/neighbourhood/NeighbourhoodDossier.tsx), `urban_climate.py`, `urban_vulnerability.py`, `urban_accessibility.py` | **`~159.6 MB`** downloaded & `2.7–6.0 s` per SSP call to read **1 H3 cell** | `CellNeighbourhoodDossier` calls `limit=5000` on 4× `/api/urban-climate`, vulnerability, and accessibility because those 3 endpoints lack an `h3_index` filter (unlike `/api/urban-lst/predictions`) | Add optional `h3_index: str | None` query filter to those 3 endpoints (preserving full-grid default) and pass `activeCellId` from `CellNeighbourhoodDossier`; also avoid duplicate `environment/current` call | **`-99.9%` payload** (`159.6 MB` → `~60 KB`), sub-100 ms load | **Very low risk; 100% identical numerical results** |
| **P0** | Application-wide (all large JSON endpoints) | [main.py](file:///c:/Users/theol/future-cities-ai/backend/app/main.py) | `40.03 MB` climate, `3.20 MB` LST, `1.86 MB` access, `1.48 MB` grid, `1.39 MB` vuln served uncompressed | No `GZipMiddleware` registered on FastAPI | Add `app.add_middleware(GZipMiddleware, minimum_size=1024)` | **`-85%` to `-98.7%` wire transfer** (`40.03 MB` → `511 KB` for climate) | **Zero risk; byte-for-byte identical JSON** |
| **P1** | `/explore`, `/compare` | `urban_climate.py` / `urban_climate.py` service | `40.03 MB` raw JSON (`9,071 B/cell`), `430 ms` warm / `3.2–5.6 s` serialization + ~41 MB browser heap per scenario | 8 nested provenance objects repeated verbatim on all 4,752 cells (`38,016` duplicate blocks) | Add an opt-in `compact=true` (or `/api/urban-climate/grid-scores` matching `/api/urban-vulnerability/grid-scores`) returning provenance once at response level + compact per-cell numeric values | **`-95%+` raw JSON & browser memory**, `~5–8×` faster serialization & `JSON.parse` | **Low risk; preserves full provenance at response level and keeps legacy schema unchanged** |
| **P1** | `/explore` | [ExploreWorkspace.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/explore/ExploreWorkspace.tsx) | **`~47.3 MB`** initial API load & `~3.3 s` initial stall | Eagerly fetches Climate (`39.1 MB`), Vulnerability (`1.36 MB`), and Accessibility (`1.82 MB`) on mount when default active layer is Track B ΔLST | Lazy-load Climate, Vulnerability, and Accessibility when their layer or drawer is activated (matching existing Stage 13 VIIRS pattern) | **`-90%` initial `/explore` API payload** (`47.3 MB` → `~5.0 MB` raw, `~450 KB` gzipped) | **Low risk; identical data when layer selected** |
| **P1** | `/insights`, `/compare?mode=wards`, `/compare?mode=showcase`, Ward Dossier | `adaptationDecisionClient.ts`, `spatialHeatClient.ts`, `urbanAttributesClient.ts` | 10 functions have **0 client caching**, broken `AbortSignal`, and reverted 20s timeouts (`4.54 s` cold `robust-relationships` uncached) | `{ cacheTtlMs, timeoutMs, ...options }` passed as 2nd arg (`init`) instead of 3rd arg (`options`) to `fetchBackendJson` | Pass `{ method: "GET" }` as 2nd arg and `{ cacheTtlMs, timeoutMs, ...options }` as 3rd arg across all 10 functions | Instant repeat navigation on Insights, Ward Comparison, Showcase, and Dossiers | **Zero risk; fixes unintended bug** |
| **P2** | `/insights` | [InsightsWorkspace.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/insights/InsightsWorkspace.tsx) | **23 parallel requests** on load (16× `/api/urban-climate?limit=5`) | 4 SSP × 4 Period table makes 16 separate HTTP calls | Add a single compact `/api/urban-climate/summary-matrix` endpoint (or keep 16 calls gated behind GZip + `limit=1`) | Cuts Insights initial request count from `23` → `8` (or `5×` smaller if `limit=1`) | **Low risk; identical values** |
| **P2** | Non-Mapbox routes (`/`, `/insights`, `/neighbourhood`, `/compare?mode=showcase`) | [layout.tsx](file:///c:/Users/theol/future-cities-ai/frontend/app/layout.tsx), [CompareWorkspace.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/compare/CompareWorkspace.tsx) | `1,897 KB` `mapbox-gl` JS chunk + `128.1 KB` `mapbox-gl.css` loaded unnecessarily | Global CSS import in `layout.tsx` + static `MapboxView` import in `CompareWorkspace.tsx` | Move `mapbox-gl.css` import into `MapboxView.tsx`; load `MapboxView` via `next/dynamic({ ssr: false })` in `CompareWorkspace.tsx` | Removes `~2.0 MB` unused JS/CSS from non-Mapbox views | **Low risk; no functional change** |
| **P2** | Cold start & local concurrency | [main.py](file:///c:/Users/theol/future-cities-ai/backend/app/main.py) | `8.78 s` cold AQ overview, `4.54 s` cold robust-relationships, `3.08 s` cold `TopNav` live env queueing local worker | Single Uvicorn worker + un-warmed Stage 12.6/16 stores | Warm `spatial_heat` / `urban_attributes` in background or startup, add `Cache-Control` headers on static `/api/urban-wards/boundaries`, and run multi-worker Uvicorn (`--workers 2+`) in production | Eliminates cold spikes and single-worker queueing | **Low risk; identical outputs** |
| **P3** | Extended multi-session usage | [config.ts](file:///c:/Users/theol/future-cities-ai/frontend/lib/api/config.ts), `airQualityClient.ts`, `historicalHeatClient.ts`, `metroAdminClient.ts`, `multiHazardClient.ts` | Gradual client heap growth across many scenario switches | Unbounded `Map` caches without LRU cap or TTL | Add max-entry LRU cap (e.g., 50 entries) to `ApiResponseCache` and route the 4 standalone clients through `sharedApiCache` | Bounded browser memory over long sessions | **Zero risk** |

### Already Acceptable Performance (Do Not Over-Optimise)
- **`/` Overview:** `28.7 KB` total API payload, 4 calls, deduplicated `environment/current`, instant render.
- **`/compare?mode=showcase` & `?mode=wards`:** Optimised in Stage 18.1 (`778.6 KB` / `~60 KB`, `0` wasted Mapbox/CMIP6 calls).
- **Warm Stage 6C/7/12.7/13/15/16/17 ward endpoints:** `5–77 ms` warm median, compact `4–44 KB` payloads.
- **Stage 13 VIIRS on `/explore`:** Already cleanly lazy-loaded on layer switch.

### Suspected / Needs Additional Profiling Later
- **Client-side JS heap delta over 20+ repeated WebGL mount/unmount cycles** (`/explore` ↔ `/compare` ↔ `/insights`) via Chrome Memory Heap Snapshots to confirm Mapbox GL WebGL context disposal under prolonged usage.
- **React Profiler flamegraph inside `ExploreWorkspace.tsx`** when dragging the opacity slider or rapidly switching wards, after P0/P1 network fixes land.

---

## 9. Consolidated Performance Baseline (Phase H)

| Metric | Route / Feature | Baseline | Measurement Method |
| :--- | :--- | ---: | :--- |
| Initial API payload | `/` (Overview) | `28.7 KB` (4 reqs) | Chrome DevTools Network (`content-length`) |
| Initial API payload | `/explore` | `~47.3 MB` (8 reqs) | Chrome DevTools Network (`content-length`) |
| Initial API payload | `/neighbourhood?ward=central_033` | `~105 KB` (11 reqs) | Chrome DevTools Network (`content-length`) |
| Initial API payload | `/neighbourhood?name=Whitefield` | `~159.6 MB` (10 reqs) | Chrome DevTools Network (`content-length`) |
| Initial API payload | `/compare` (CMIP6 Scenarios) | `~79.6 MB` (4 reqs) | Chrome DevTools Network (`content-length`) |
| Initial API payload | `/compare?mode=showcase` | `778.6 KB` (3 reqs) | Chrome DevTools Network (`content-length`, Stage 18.1) |
| Initial API payload | `/insights` | `~4.6 MB` (23 reqs) | Chrome DevTools Network (`content-length`) |
| Showcase usable time (`<h1>` + 369 SVG) | `/compare?mode=showcase` | `3,645.7 ms` *(FCP `436 ms`)* | Chrome DevTools `initScript` MutationObserver |
| Largest backend endpoint (warm) | `/api/urban-climate?limit=5000` | `430.2 ms` (`40.03 MB` raw) | Python 3-run HTTP median (`127.0.0.1:8000`) |
| Slowest cold backend endpoints | `/api/air-quality/overview`, `/api/spatial-heat/robust-relationships` | `8,780.9 ms` / `4,543.6 ms` | Python cold HTTP probe (`127.0.0.1:8000`) |
| Backend process RSS | FastAPI (`uvicorn`, 1 worker) | `684.5 → 725.5 MB` | Windows `Win32_Process.WorkingSetSize` |
| Largest frontend JS / CSS bundles | `mapbox-gl` chunk / CSS | `1,897.0 KB` / `128.1 KB` | `frontend/.next/static/chunks/` production build |

---

## 10. Testing Methodology & Limitations

- **Environment:** Windows host, Node.js Next.js `16.2.6` (Turbopack production build on `http://localhost:3000`), Python 3.12 FastAPI + single-worker Uvicorn (`http://127.0.0.1:8000`), Docker PostGIS `16-3.4-alpine` (`localhost:5432`), Google Chrome via Chrome DevTools MCP.
- **Methodology:** Every browser route measurement reset state via `about:blank` before navigating; payload sizes were read directly from HTTP `content-length` headers (because cross-origin `127.0.0.1:8000` omits `Timing-Allow-Origin`). Backend latencies were measured directly via 3-run `urllib.request` sweeps and `gzip.compress(..., compresslevel=6)`.
- **Limitations:**
  1. Single-worker local Uvicorn serializes concurrent synchronous endpoints; production multi-worker timings will exhibit less queueing.
  2. Live external upstream endpoints (`/api/environment/current`, `/api/air-quality/overview`, `POST /api/advisor/query`) vary with third-party Open-Meteo/CAMS/LLM network latency.
  3. Zero production code, formulas, or datasets were modified during Stage 19.
