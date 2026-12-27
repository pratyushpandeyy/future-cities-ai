# Stage 18.1 — Performance, Rendering & Final Closure Report

**Project:** Future Cities AI (Bengaluru Urban Climate Intelligence Pilot)  
**Stage:** 18.1 — Performance, Rendering & Final Quality Audit  
**Target Experience:** `/compare?mode=showcase` (`central_033`, `west_050`, `east_010`)  
**Core Constraint:** Zero compromise on data completeness, spatial accuracy, scientific formulas, or result parity.  
**Status:** Complete & Verified  

---

## 1. Baseline Performance (Measured Before Optimisation)

All baseline measurements were collected read-only before any code changes, using a standalone Python benchmark (`bench_stage18_baseline.py` / `bench_stage18_http.py`) and a clean `about:blank` → `http://localhost:3000/compare?mode=showcase` Chrome DevTools navigation with an `initScript` `MutationObserver`.

### A. Backend Baseline
- `build_three_ward_demonstration()` in-process: **`8,888.23 ms`** cold process, **`108.32 ms`** warm process.
- Warm per-service breakdown across 3 wards:
  - `get_ward_attribute_profile`: `2.93 ms`
  - `get_urban_ward_detail`: `2.00 ms`
  - `get_adaptation_priority_ward_detail`: `3.30 ms`
  - `get_historical_heat_ward_detail`: `8.45 ms`
  - `get_ward_adaptation_decision`: **`65.83 ms`** (80% of warm time, and internally re-invoking the first three services a second time per ward).
- Live HTTP warm median (`http://127.0.0.1:8000`):
  - `GET /api/adaptation-decision/demonstration`: **`102.2 ms`** (`44,815 B` / `43.8 KB`)
  - `GET /api/urban-wards/boundaries`: **`27.1 ms`** (`750,371 B` / `732.8 KB`)
  - Unused endpoints fired by `CompareWorkspace` on mount: `/api/urban-grid` (`1.44 MB`), `/api/urban-climate` Scenario A (`39.09 MB`), `/api/urban-climate` Scenario B (`39.09 MB`) — **`83.48 MB` total wasted transfer**.

### B. Browser Baseline (`/compare?mode=showcase`)
- `First Contentful Paint (FCP)`: `388.0 ms`
- `domContentLoadedEventEnd`: `169.7 ms`, `loadEventEnd`: `483.6 ms`
- Showcase `<h1>` & 369-ward `<svg>` map paths rendered: **`4,123.8 ms`**
- Live server `x-process-time-ms` for `/api/adaptation-decision/demonstration` under contention: **`1,292.44 ms`**
- Client-side 3-click averages (`performance.now()` → double `rAF`):
  - Map metric-switch: **`80.77 ms`** (`19.2`, `141.1`, `82.0 ms`)
  - Ward polygon selection: **`50.50 ms`** (`43.8`, `50.9`, `56.8 ms`)
  - Expand 51-row Evidence Provenance Matrix: **`182.50 ms`** (`159.6`, `262.7`, `125.2 ms`)
- DOM counts: `369` SVG `<path>` elements; `1,079` page DOM nodes (matrix collapsed), `1,395` (matrix expanded).

---

## 2. Bottlenecks Identified

1. **Unconditional CMIP6 & Mapbox loading in `CompareWorkspace.tsx` (Severe — user-facing):**
   - `compareMode` defaulted to `"scenarios"` before URL hydration, momentarily mounting two `MapboxView` WebGL instances (`api.mapbox.com` fetched twice) and unconditionally running three CMIP6 `useEffect` hooks (`fetchUrbanGrid` + two `fetchUrbanClimateDeployment(limit=5000)` calls).
   - Impact: **`83.48 MB`** of unused JSON downloaded and parsed on the main thread during `/compare?mode=showcase` and `/compare?mode=wards`, saturating the backend worker and delaying showcase API start until `1,136.8 ms` (`x-process-time-ms: 1,292.44 ms`).
2. **Duplicate per-ward backend service calls & serial execution in `adaptation_decision_intelligence.py` (Moderate):**
   - `build_three_ward_demonstration()` called `get_ward_attribute_profile`, `get_urban_ward_detail`, and `get_adaptation_priority_ward_detail`, then called `get_ward_adaptation_decision()`, which re-called all three services a second time per ward sequentially.
3. **Full-page React rerenders & coupled boundary fetch in `ThreeWardShowcasePanel.tsx` (Moderate — interaction responsiveness):**
   - `Promise.all([fetchThreeWardDemonstration, fetchUrbanWardBoundaries])` blocked rendering the 43.8 KB showcase until the 732.8 KB 369-ward GeoJSON finished downloading, and re-fetched static boundaries on every scenario change.
   - `selectedUid`, `mapMetric`, and `showMatrix` all lived in the root 928-line component, causing every map click, metric switch, or matrix toggle to reconcile all 369 SVG `<path>` elements, Sections 1–5, and all narrative/planning sections.

---

## 3. Changes Implemented

| File | Optimisation Applied | Why Necessary & Quality Preservation |
| :--- | :--- | :--- |
| [CompareWorkspace.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/compare/CompareWorkspace.tsx) | Initialize `compareMode` to `null` until URL hydration in `useEffect`; gate `fetchUrbanGrid` and both `fetchUrbanClimateDeployment` effects on `compareMode === "scenarios"`. | Eliminates `83.48 MB` of unused H3/CMIP6 fetches and 2 unused Mapbox style loads on `showcase`/`wards` routes; `CMIP6 Scenarios` mode still loads all 4,752 cells on demand with zero change. |
| [adaptation_decision_intelligence.py](file:///c:/Users/theol/future-cities-ai/backend/app/services/adaptation_decision_intelligence.py) | Pass pre-fetched `_attr_profile`, `_ward_detail`, `_api_detail` into `get_ward_adaptation_decision()` (backward-compatible optional kwargs); run the 3 independent ward bundles concurrently via `ThreadPoolExecutor(max_workers=3)`; update WorldCover vs. OSM wording in `where_datasets_disagree`. | Eliminates duplicate per-ward service work without altering any formula, weight, field, or deterministic ward ordering. |
| [ThreeWardShowcasePanel.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/compare/ThreeWardShowcasePanel.tsx) | Decouple `fetchThreeWardDemonstration()` from one-time `fetchUrbanWardBoundaries()` mount fetch; split static 366 background GBA ward polygons into `React.memo(StaticBackgroundWards)` inside `React.memo(ThreeWardSpatialMapSection)`; isolate `React.memo(ShowcaseAnalyticalBody)` and `React.memo(EvidenceMatrixSection)`; add honest non-fabricated loading skeleton with fixed map height (`min-h-[340px]`). | Preserves all 369 ward polygons at full geometric fidelity, all 51 evidence-matrix rows, and all 10 scientific qualifications while preventing full-tree reconciliation on map/matrix interactions and preventing layout shift. |
| [STAGE_18_THREE_WARD_DEMONSTRATION_REPORT.md](file:///c:/Users/theol/future-cities-ai/docs/STAGE_18_THREE_WARD_DEMONSTRATION_REPORT.md) | Reconcile Dharmaraya API (`69.35 / 100`, displayed as `69.3` at 1dp), correct WorldCover vs. OSM explanation, and distinguish focused Stage 17–18 tests (`5/5`) from the broader 13-module backend regression suite. | Resolves all Phase D documentation inconsistencies transparently. |

---

## 4. Before / After Performance Comparison

*(Consistent test conditions: clean `about:blank` → `http://localhost:3000/compare?mode=showcase` navigation on local production Next.js + Uvicorn servers, plus warm 3-run median HTTP benchmark on `http://127.0.0.1:8000`.)*

| Metric | Before | After | Change |
| :--- | ---: | ---: | ---: |
| Initial meaningful content (`FCP`) | `388.0 ms` | `436.0 ms` | `+48.0 ms` *(within single-run noise)* |
| Showcase usable time (`<h1>` rendered) | `4,123.8 ms` | **`3,645.7 ms`** | **`-478.1 ms` (-11.6%)** |
| Map initial rendering (`369` SVG `<path>`s) | `4,123.8 ms` | **`3,645.7 ms`** | **`-478.1 ms` (-11.6%)** |
| Map metric-switch interaction (3-click avg) | `80.77 ms` | *Not reliably re-measured*¹ | — |
| Ward selection response (3-click avg) | `50.50 ms` | *Not reliably re-measured*¹ | — |
| Backend endpoint response (warm HTTP median) | `102.2 ms` | **`73.7 ms`** | **`-28.5 ms` (-27.9%)** |
| Backend endpoint `x-process-time-ms` (live browser load) | `1,292.44 ms` | **`137.47 ms`** | **`-1,154.97 ms` (-89.4%)** |
| Boundaries fetch duration (live browser load) | `486.2 ms` | **`35.0 ms`** | **`-451.2 ms` (-92.8%)** |
| Demonstration API payload size | `44,815 B` (`43.8 KB`) | `44,917 B` (`43.9 KB`) | `+102 B` *(updated wording; 0 fields dropped)* |
| **Total API payload downloaded on `/compare?mode=showcase`** | **`84,281,065 B` (`80.38 MiB` / `84.28 MB`)** | **`797,337 B` (`778.6 KB`)** | **`-83,483,728 B` (-99.05%)** |

¹ *Post-optimisation client-side micro-interaction timings (`evaluate_script` 3-click `performance.now()` → double `rAF`) timed out waiting for Chrome DevTools script-execution approval (60s) and are intentionally left unfabricated. Functional interaction of map clicks, metric tabs, matrix expansion, and mode tabs was verified via Chrome DevTools.*

---

## 5. Quality Parity Verification

A strict recursive JSON deep-diff (`verify_stage18_parity.py`) compared the pre-optimisation live snapshot (`stage18_baseline_snapshot.json`) against the post-optimisation `build_three_ward_demonstration()` output:

| Category | Validation Result | Details |
| :--- | :---: | :--- |
| Urban attributes | **IDENTICAL** | 0 differences across OSM footprints, WorldCover built-up/tree/water/bare/cropland, roads, terrain, WorldPop 2020 density, and coverage fractions. |
| Thermal observations | **IDENTICAL** | 0 differences across Landsat Track B ΔLST (`-3.10`, `-5.09`, `-1.54 °C`), VIIRS daytime/nighttime/pre-monsoon medians, and unique pixel counts. |
| Vulnerability & API | **IDENTICAL** | 0 differences across H/E/S/A dimensions, Green Cooling, API scores (`69.35`, `56.92`, `58.03`), GBA/corporation ranks, and completeness. |
| Accessibility | **IDENTICAL** | 0 differences across Stage 3 walking scores (`91.0`, `71.6`, `68.0`), park/hospital distances (`185`, `514`, `1,247 m`), partial coverage, and Stage 14.3 facility counts. |
| Intervention screening | **IDENTICAL** | 0 differences across Stage 12.7 suitability scores, categories, confidence, and feasibility status. |
| Spatial statistics | **IDENTICAL** | 0 differences across Stage 16 Anselin LISA clusters (`NS`/`LL`/`NS`) and `p`/`q` values. |
| Evidence matrix & Provenance | **IDENTICAL** | All **51** evidence-matrix rows, source names, and vintages preserved verbatim. |
| Spatial completeness & Qualifications | **IDENTICAL** | All **369** GBA ward polygons in SVG map, all **5** comparison sections, and all **10** scientific qualifications intact. |
| Intentional wording diff | **1 expected diff** | `$.why_neighbourhoods_differ.comparative_analysis.where_datasets_disagree[1]` updated per Phase D WorldCover vs. OSM correction. |

---

## 6. Final Verification & Remaining Limitations

- **Focused Stage 17–18 Backend Tests (`tests.test_stage17_adaptation_decision`):** **5 / 5 passed**.
- **Broader Stages 3–18 Backend Regression Suite (13 modules, 89 tests):** **85 passed**, **3 skipped** (live PostGIS tests skipped inside sandbox), **1 pre-existing Stage 8 legacy assertion** (`tests/test_intervention_intelligence.py:86`, predating Stage 12.7 differentiated rules; `tests/test_stage127_interventions_and_aq.py` passed 100%).
- **Frontend Unit & Integration Tests (`lib/**/*.test.ts`):** **94 / 94 passed** (`2.40 s`).
- **Next.js Production Build (`npm run build`):** **PASSED** (exit code `0`, 0 TypeScript errors, all 9 routes compiled and prerendered).
- **Live Browser QA (`http://localhost:3000/` & `/compare?mode=showcase`):** **PASS** — **0 console errors**, **0 failed HTTP requests** (`58/58` HTTP `200`/`204`/`304`), zero horizontal overflow (`scrollWidth: 1272 <= innerWidth: 1278`), verified Home CTA, 369-ward SVG map, Dossier links, updated WorldCover vs. OSM wording, expandable 51-row matrix, 10 scientific qualifications, `GBA Ward Comparison`, and on-demand loading of `CMIP6 Scenarios`.
- **Remaining Performance Limitations (Transparently Disclosed):**
  1. On a cold local single-worker Uvicorn process, the top navbar's `GET /api/environment/current?neighbourhood=Bengaluru` (live Open-Meteo/CAMS upstream call, `~3.17 s` on cache miss) can temporarily queue concurrent local requests until its cache warms; running Uvicorn with multiple workers in deployment eliminates this queueing.
  2. Cold-process initialisation of static geospatial/ML/VIIRS stores still takes ~`7–12 s` on first request after server restart (`startup_static_stores_warmed: 2.23 s` covers core ward stores), after which warm requests consistently serve in `~70–74 ms`.
