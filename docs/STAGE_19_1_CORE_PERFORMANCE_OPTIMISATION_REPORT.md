# Stage 19.1 — Core Performance Optimisation Report

**Project:** Future Cities AI — Bengaluru Urban Climate Intelligence Pilot  
**Stage:** 19.1 — Core Performance Optimisation (Implementation Phases A–F; Verification Phase G)  
**Baseline Reference:** [STAGE_19_APPLICATION_WIDE_PERFORMANCE_AUDIT.md](file:///c:/Users/theol/future-cities-ai/docs/STAGE_19_APPLICATION_WIDE_PERFORMANCE_AUDIT.md)  
**Status:** Complete & Verified (100% Numerical Parity, 0 Console Errors, 0 Failed HTTP Requests)  

---

## 1. Implemented Changes (Phases A–F)

All six optimisation phases were implemented in order (**A → B → C → D → E → F**) without altering any scientific formula, weight, spatial resolution, dataset, or uncertainty disclosure:

- **Phase A — Single-Cell H3 Dossier Filtering (P0):**
  - Added optional `h3_index` query parameter (with HTTP `404` validation for invalid/unknown H3 cells) to `/api/urban-climate`, `/api/urban-vulnerability/grid-scores`, and `/api/urban-accessibility/grid-scores`. When omitted, full-grid default behaviour and schemas are preserved unchanged.
  - Updated `CellNeighbourhoodDossier` in `NeighbourhoodDossier.tsx` to pass `h3Index: activeCellId` across all 4 SSP climate calls, vulnerability, and accessibility, and added `resolvedCellFromNameRef` to eliminate the duplicate `/api/environment/current` call when opening via `?name=<locality>`.
- **Phase B — HTTP GZip Compression (P0):**
  - Registered `GZipMiddleware(minimum_size=1024)` in `backend/app/main.py` beneath `CORSMiddleware` so all JSON responses `≥ 1 KB` compress transparently when clients send `Accept-Encoding: gzip` while preserving identity responses and status codes.
- **Phase C — Opt-In Compact Urban Climate Grid Mode (P1):**
  - Added `compact: bool = False` query parameter to `/api/urban-climate` with `UrbanClimateCompactCell` and response-level `metric_provenance` (hoisting the 8 repeated provenance blocks once at response level while preserving all 4,752 cell values, `None`/unavailable flags, and 3-GCM ensemble min/max spreads).
  - Updated `fetchUrbanClimateDeployment` in `liveEnvironmentClient.ts` to request `compact=true` for bulk multi-cell queries and transparently hydrate `cell_features` sharing the single response-level provenance metadata so all existing consumers work unchanged.
- **Phase D — Lazy-Loading Inactive Explore Layers (P1):**
  - Gated Climate (`needsClimateData`), Vulnerability (`needsVulnerabilityData`), and Accessibility (`needsAccessibilityData`) effects in `ExploreWorkspace.tsx` so they only load when their corresponding map layer or `CellContextDrawer` is active, with `AbortController` cleanup and `sharedApiCache` reuse across layer switches. Track B ΔLST initial behaviour and Stage 13 VIIRS lazy loading remain untouched.
- **Phase E — API Client Caching Bug Fix (P1):**
  - Corrected all 10 two-argument `fetchBackendJson(path, options)` call sites across `adaptationDecisionClient.ts` (3), `spatialHeatClient.ts` (3), and `urbanAttributesClient.ts` (4) to pass `{ method: "GET" }` as the 2nd argument (`RequestInit`) and `{ cacheTtlMs, timeoutMs, ...options }` as the 3rd argument (`ApiRequestOptions`), restoring TTL caching, in-flight deduplication, `AbortSignal` propagation, and `30–60 s` timeouts.
- **Phase F — Non-Blocking Background Cold-Start Warming (P1):**
  - Added a daemon background warmup thread (`_warm_secondary_analytical_stores_background`) in `backend/app/main.py` that warms deterministic local analytical stores (Stage 13 VIIRS overview, Stage 15 urban-attribute correlations, Stage 16 Moran/LISA autocorrelation, urban/peri-urban analysis, and spatial block-bootstrap robust relationships) without blocking startup or pre-fetching live Open-Meteo/CAMS feeds.

---

## 2. Files Modified

### Backend
- [backend/app/main.py](file:///c:/Users/theol/future-cities-ai/backend/app/main.py) — `GZipMiddleware(minimum_size=1024)` + non-blocking background analytical warmup thread.
- [backend/app/models/schemas.py](file:///c:/Users/theol/future-cities-ai/backend/app/models/schemas.py) — `UrbanClimateCompactCell` and optional `compact`, `metric_provenance`, `compact_cells` fields on `UrbanClimateResponse`.
- [backend/app/services/urban_climate.py](file:///c:/Users/theol/future-cities-ai/backend/app/services/urban_climate.py) & [backend/app/api/routes/urban_climate.py](file:///c:/Users/theol/future-cities-ai/backend/app/api/routes/urban_climate.py) — `h3_index` filtering (`UnknownH3CellError` → `404`) and `compact=true` mode with `@lru_cache`.
- [backend/app/services/urban_vulnerability.py](file:///c:/Users/theol/future-cities-ai/backend/app/services/urban_vulnerability.py) & [backend/app/api/routes/urban_vulnerability.py](file:///c:/Users/theol/future-cities-ai/backend/app/api/routes/urban_vulnerability.py) — `h3_index` filtering (`404` on unknown cell).
- [backend/app/services/urban_accessibility_store.py](file:///c:/Users/theol/future-cities-ai/backend/app/services/urban_accessibility_store.py) & [backend/app/api/routes/urban_accessibility.py](file:///c:/Users/theol/future-cities-ai/backend/app/api/routes/urban_accessibility.py) — O(1) `h3_index` filtering (`404` on unknown cell).
- [backend/tests/test_stage191_performance_optimisations.py](file:///c:/Users/theol/future-cities-ai/backend/tests/test_stage191_performance_optimisations.py) — New Stage 19.1 parity, GZip, and compact-mode test suite.

### Frontend
- [frontend/lib/api/types.ts](file:///c:/Users/theol/future-cities-ai/frontend/lib/api/types.ts) — `UrbanClimateCompactCell` & optional compact fields on `UrbanClimateResponse`.
- [frontend/lib/api/liveEnvironmentClient.ts](file:///c:/Users/theol/future-cities-ai/frontend/lib/api/liveEnvironmentClient.ts) — `h3Index` query params, automatic `compact=true` for bulk climate queries, and `hydrateCompactClimateResponse()`.
- [frontend/components/neighbourhood/NeighbourhoodDossier.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/neighbourhood/NeighbourhoodDossier.tsx) — Single-cell `h3Index: activeCellId` requests + duplicate `/api/environment/current` guard.
- [frontend/components/explore/ExploreWorkspace.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/explore/ExploreWorkspace.tsx) — Demand-driven lazy loading for Climate, Vulnerability, and Accessibility with `AbortController`.
- [frontend/lib/api/adaptationDecisionClient.ts](file:///c:/Users/theol/future-cities-ai/frontend/lib/api/adaptationDecisionClient.ts), [frontend/lib/api/spatialHeatClient.ts](file:///c:/Users/theol/future-cities-ai/frontend/lib/api/spatialHeatClient.ts), [frontend/lib/api/urbanAttributesClient.ts](file:///c:/Users/theol/future-cities-ai/frontend/lib/api/urbanAttributesClient.ts) — Fixed all 10 `fetchBackendJson` 3-argument signatures.
- [frontend/lib/api/__tests__/stage1516FrontendIntegration.test.ts](file:///c:/Users/theol/future-cities-ai/frontend/lib/api/__tests__/stage1516FrontendIntegration.test.ts) & [frontend/lib/scenario/__tests__/scenarioState.test.ts](file:///c:/Users/theol/future-cities-ai/frontend/lib/scenario/__tests__/scenarioState.test.ts) — Added Stage 19.1 tests and updated legacy `limit: 5000` assertion.

---

## 3. Before / After Performance Measurements

### A. Route-by-Route Network Transfer (Live Chrome DevTools)
| Route | Stage 19 Baseline (Raw) | Stage 19.1 Raw Uncompressed (Est./Measured) | Stage 19.1 Wire Transferred (Gzipped) | Wire Reduction vs. Baseline |
| :--- | ---: | ---: | ---: | ---: |
| `/` (Overview) | `28.7 KB` (4 reqs) | `28.7 KB` | **`6.1 KB`** (`6,273 B`) | **`-78.7%`** |
| `/explore` (Initial Track B) | `47.3 MB` (8 reqs) | `~5.4 MB` *(5 reqs; +`732.8 KB` boundaries)* | **`287.1 KB`** *(fresh wire; `439.5 KB` w/ cold boundaries)* | **`-99.4%`** |
| `/neighbourhood?ward=central_033` | `105.0 KB` (11 reqs) | `~105.0 KB` | **`39.8 KB`** (`40,780 B`) | **`-62.1%`** |
| `/neighbourhood?name=Whitefield` | **`159.6 MB`** (10 reqs) | **`~52.0 KB`** (9 reqs, single-cell) | **`13.5 KB`** (`13,795 B`) | **`-99.99%` (~11,800× smaller)** |
| `/compare` (CMIP6 Scenarios) | **`79.6 MB`** (4 reqs) | **`~5.96 MB`** (2× compact climate + grid) | **`338.1 KB`** (`346,232 B`) | **`-99.58%` (~241× smaller)** |
| `/compare?mode=showcase` | `778.6 KB` (3 reqs) | `778.6 KB` | **`8.5 KB`** *(fresh wire; `160.9 KB` w/ cold boundaries)* | **`-79.3%` to `-98.9%`** |
| `/insights` (Spatial & Scenario) | `4.6 MB` (23 reqs) | `~3.8 MB` | **`140.2 KB`** *(fresh wire; **`0 B`** on repeat visit)* | **`-97.0%` (`-100%` repeat)** |

### B. Backend Endpoint Latencies & Compression (Live `http://127.0.0.1:8000`)
| Endpoint | Baseline Latency | Stage 19.1 Latency (1st / Warm Med) | Raw Size | Wire Gzipped Size | Compression Savings |
| :--- | ---: | ---: | ---: | ---: | ---: |
| `/api/urban-climate?limit=5000&compact=true` | `5,609 ms` / `430.2 ms` (`40,029.5 KB`) | `1,570.4 ms` / **`120.9 ms`** | `2,240.3 KB` (`-94.4%`) | **`70.3 KB`** | **`96.9%`** *(99.82% vs legacy)* |
| `/api/urban-climate?h3_index=...` | `430.2 ms` (`40,029.5 KB`) | `1,172.8 ms` / **`7.1 ms`** | `10.7 KB` | **`1.8 KB`** | **`83.1%`** |
| `/api/urban-vulnerability/grid-scores?h3_index=...` | `31.3 ms` (`1,389.5 KB`) | `212.8 ms` / **`6.9 ms`** | `2.4 KB` | **`1.1 KB`** | **`53.8%`** |
| `/api/urban-accessibility/grid-scores?h3_index=...` | `63.3 ms` (`1,862.3 KB`) | `8.1 ms` / **`8.1 ms`** | `4.2 KB` | **`2.0 KB`** | **`53.4%`** |
| `/api/urban-lst/predictions?limit=5000` | `73.4 ms` (`3,202.0 KB`) | `185.1 ms` / `149.9 ms` | `3,202.0 KB` | **`89.7 KB`** | **`97.2%`** |
| `/api/urban-vulnerability/grid-scores?limit=5000` | `31.3 ms` (`1,389.5 KB`) | `93.1 ms` / `93.1 ms` | `1,389.5 KB` | **`88.3 KB`** | **`93.6%`** |
| `/api/urban-accessibility/grid-scores?limit=5000` | `63.3 ms` (`1,862.3 KB`) | `130.8 ms` / `130.8 ms` | `1,862.3 KB` | **`162.5 KB`** | **`91.3%`** |
| `/api/urban-grid?resolution=8` | `28.8 ms` (`1,477.4 KB`) | `200.5 ms` / `200.5 ms` | `1,477.4 KB` | **`196.6 KB`** | **`86.7%`** |
| `/api/urban-wards/boundaries` | `30.3 ms` (`732.8 KB`) | `156.0 ms` / `158.4 ms` | `732.8 KB` | **`152.4 KB`** | **`79.2%`** |
| `/api/spatial-heat/robust-relationships` | **`4,543.6 ms` cold** / `5.2 ms` warm | **`7.1 ms` 1st** / `5.6 ms` warm | `6.3 KB` | **`1.3 KB`** | **`79.1%`** |
| `/api/spatial-heat/autocorrelation` | `675.4 ms` cold / `24.5 ms` warm | **`18.4 ms` 1st** / `18.4 ms` warm | `124.6 KB` | **`17.4 KB`** | **`86.0%`** |
| `/api/urban-attributes/heat-correlations` | `88.7 ms` cold / `16.4 ms` warm | **`7.4 ms` 1st** / `5.0 ms` warm | `10.7 KB` | **`1.4 KB`** | **`87.1%`** |
| `/api/historical-heat/overview` | `109.5 ms` cold / `16.3 ms` warm | **`6.0 ms` 1st** / `4.9 ms` warm | `13.8 KB` | **`3.7 KB`** | **`73.1%`** |

---

## 4. Numerical Parity & Regression Test Results

- **Stage 19.1 Numerical Parity, GZip & Compact Tests (`tests.test_stage191_performance_optimisations`):** **3 / 3 passed** (`19.48 s`):
  - Single-cell `h3_index` filtering matches full-grid responses **bit-for-bit** across all 4 SSPs (`ssp126`, `ssp245`, `ssp370`, `ssp585`), vulnerability, and accessibility, and returns HTTP `404` for unknown/invalid H3 cells.
  - GZip responses match uncompressed identity responses **byte-for-byte** (excluding volatile request timestamps) across all 6 tested endpoints.
  - Compact `/api/urban-climate?compact=true` matches legacy full-grid across all **4,752 cells** (all 8 metrics, `unavailable` flags, and 3-GCM ensemble min/max) with all 8 provenance blocks preserved in `metric_provenance`.
- **Adjacent Core Backend Regression Suites (`test_urban_climate`, `test_urban_vulnerability_grid_scores`, `test_urban_accessibility`, `test_stage17_adaptation_decision`):** **25 / 25 passed** (**28 / 28 combined** with Stage 19.1).
- **Frontend Unit & Integration Suite (`lib/**/*.test.ts`):** **95 / 95 passed** (`1.75 s`).
- **Next.js Production Build (`npm run build`):** **PASSED** (exit code `0`, 0 TypeScript errors, all 9 routes compiled and prerendered).

---

## 5. Live Browser QA Summary

Verified across all 7 routes (`/` , `/explore`, `/neighbourhood?ward=central_033`, `/neighbourhood?name=Whitefield`, `/compare`, `/compare?mode=showcase`, `/insights`) via Chrome DevTools:
- **Console errors:** `0` across all 7 routes.
- **Failed HTTP requests:** `0` across all 7 routes.
- **GZip active:** `content-encoding: gzip` confirmed on **100%** of fresh backend responses.
- **Explore lazy loading:** Climate, Vulnerability, and Accessibility did NOT fire on initial Track B ΔLST load; clicking `CMIP6 Macro Heat Hazard` cleanly fetched `/api/urban-climate?...&limit=5000&compact=true` (`200`, `gzip`, `70.3 KB`, `125.7 ms`) and rendered on demand.
- **Whitefield single-cell dossier:** All 4 SSP climate calls, vulnerability, and accessibility used `h3_index=88618921d1fffff` (`0` `limit=5000` calls, `0` duplicate `/api/environment/current` calls); all 4 SSP rows (`35.0 / 35.1 / 35.8 / 35.7 °C`), vulnerability (`55.1 Elevated`), and accessibility (`80.0 / 100`, park `296 m`, hospital `649 m`) displayed accurately.
- **Insights Phase E caching:** Navigating `/insights` → `/` → `/insights` triggered **0** backend requests (100% client cache hit across all Stage 15/16/18 endpoints).

---

## 6. Backend Memory, Remaining Bottlenecks & Deferred Recommendations

### Post-Warmup Backend Memory Observation (`uvicorn app.main:app`, PID `60776`)
- Startup static store warmup completed in **`1,644.76 ms`** (`startup_static_stores_warmed`), followed by non-blocking background analytical warmup in **`4,910.11 ms`** (`background_analytical_stores_warmed`).
- After the full 7-route multi-scenario browser sweep (covering `/explore`, `/compare`, `/neighbourhood?name=Whitefield` across 4 SSPs, and `/insights` across 16 SSP×Period combinations), committed private memory reached **`2,524.6 MB`** (`PrivateBytesMB`, with `WorkingSetMB: 119.4 MB` after idle OS trim).
- **Root cause:** `cached_urban_climate` (`@lru_cache(maxsize=64)`) retains full 4,752-cell `UrbanClimateResponse` Pydantic object graphs (`~100+ MB` each), and distinct `limit` values (`0` for `h3_index` lookups vs. `5000` for grid queries) create separate cache entries.

### Remaining Bottlenecks & Deferred Recommendations
1. **Backend `cached_urban_climate` Memory Footprint (P1/P2, Deferred):** Querying `bengaluru_climate_store` directly for single-cell `h3_index` lookups and compact responses (instead of caching full 4,752-cell legacy `UrbanClimateResponse` Pydantic graphs with `maxsize=64`) will cut multi-scenario backend private memory from `~2.5 GB` back down to `< 900 MB`.
2. **Deployment Multi-Worker Uvicorn (Deferred to Deployment):** Running Uvicorn with `--workers 2+` (or behind Nginx/Caddy) will prevent cold external Open-Meteo/CAMS fetches (`~3 s`) from queueing local analytical endpoints.
3. **Non-Mapbox Asset Splitting (P2, Deferred):** Moving `mapbox-gl/dist/mapbox-gl.css` (`128 KB`) out of `app/layout.tsx` and dynamically importing `MapboxView` (`1.9 MB` chunk) in `CompareWorkspace.tsx` will further trim initial JS/CSS on non-map routes.
4. **Insights 16-Call SSP Matrix Batching (P2, Deferred):** Now compressed to `~140 KB` total and cached client-side (`0 B` on repeat visits), so batching into one endpoint is lower priority.
5. **Client Cache LRU Cap (P3, Deferred):** Adding a max-entry cap to `ApiResponseCache` and unifying the 4 standalone module-level `Map` caches will further harden memory bounds over very long multi-scenario sessions.
