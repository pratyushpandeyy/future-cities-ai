# Stage 19.2 — Climate Cache Memory Optimisation Report

**Project:** Future Cities AI — Bengaluru Urban Climate Intelligence Pilot  
**Stage:** 19.2 — Climate Cache Memory Optimisation (Phases A–G)  
**Investigation Reference:** [STAGE_19_2_CLIMATE_CACHE_MEMORY_INVESTIGATION.md](file:///c:/Users/theol/future-cities-ai/docs/STAGE_19_2_CLIMATE_CACHE_MEMORY_INVESTIGATION.md)  
**Status:** Complete & Verified (100% 4-SSP Numerical & Provenance Parity, 7/7 Live Browser QA PASS)  

---

## 1. What Was Optimised

All changes were strictly scoped to [backend/app/services/urban_climate.py](file:///c:/Users/theol/future-cities-ai/backend/app/services/urban_climate.py), [backend/app/models/schemas.py](file:///c:/Users/theol/future-cities-ai/backend/app/models/schemas.py), and tests ([test_stage192_climate_cache_memory.py](file:///c:/Users/theol/future-cities-ai/backend/tests/test_stage192_climate_cache_memory.py), [test_stage191_performance_optimisations.py](file:///c:/Users/theol/future-cities-ai/backend/tests/test_stage191_performance_optimisations.py)). Zero frontend files were modified.

- **Phase A — Direct Single-Cell Sampling (`h3_index`):** `get_urban_climate(..., h3_index=...)` resolves the single requested `UrbanGridCell` from the already-cached `get_urban_grid()` and calls `sample_bengaluru_deployment_climate(cells=[matched_cell], ...)` directly, returning exact single-cell features without constructing or caching any 4,752-cell full-grid object. HTTP `404` (`UnknownH3CellError`) is preserved for invalid/unknown H3 cells.
- **Phase B — Independent Bounded Compact Cache (`maxsize=16`):** `_cached_compact_urban_climate` now samples directly via `sample_bengaluru_deployment_climate(cells=grid.cells, ...)` and constructs immutable `_CachedCompactClimateEntry` records (`tuple[UrbanClimateCompactCell, ...]`) without calling `cached_urban_climate` or instantiating the 129 MB legacy Pydantic graph.
- **Phase C — Canonical Cache Keys:** Compact cache keys were canonicalised to `(normalized_location, period, resolved_ssp, ssp_label, ssp_resolution_source, requested_model, resolved_month, resolution)`. Redundant `limit` (`1`, `5`, `5000`), period-equivalent `year` (`2050` vs. `2055` → `2041-2060`), and ignored `season` (when `explicit_month` is provided) share a single cached entry, while `limit` slicing and exact caller `requested_year` metadata are applied on return. Distinct SSPs, periods, months, models, locations, and resolutions remain strictly separate.
- **Phase D — On-Demand Legacy Full-Grid Responses:** Full-grid legacy responses (`compact=False`, `limit=0` or `limit > 10`) are constructed on demand via the authoritative sampler and never retained in any LRU cache. `cached_urban_climate` (`maxsize=16`) is reserved strictly for tiny legacy slices (`1 <= limit <= 10`, e.g., Overview `limit=1`), with `model_copy(deep=True)` on return.
- **Phase E — Mutability Safety:** `UrbanClimateCompactCell` is now frozen (`ConfigDict(frozen=True)`, `unavailable_metrics: tuple[str, ...]`), and `_materialize_compact_response()` always returns fresh lists (`compact_cells`, `warnings`) and deep-copied metadata dicts (`climate_source_summary`, `metric_provenance`, `cache_metadata`), guaranteeing zero cross-request mutation.

---

## 2. Original Climate Datasets & References Preserved

- **Authoritative Data Store:** `BengaluruClimateDeploymentStore` (`backend/data/deployment/bengaluru_climate/bengaluru_worldclim_cmip6_pixels_v1.parquet` + 4,752-cell H3 r8 crosswalk, SHA-256 verified fail-closed).
- **Dataset & Native Resolution:** WorldClim v2.1 CMIP6 future climate climatologies at native `2.5 arc-minutes` (`~4.5 km`).
- **SSP Pathways:** All four pathways preserved (`ssp126`, `ssp245`, `ssp370`, `ssp585`).
- **GCMs & Ensemble:** All three GCMs (`MPI-ESM1-2-HR`, `MIROC6`, `CNRM-CM6-1`) and the three-GCM subset ensemble median/mean/min/max preserved untouched.
- **Temporal Coverage:** All four 20-year periods (`2021-2040`, `2041-2060`, `2061-2080`, `2081-2100`) and all 12 months preserved untouched.
- **Sampling Function:** Every path (single-cell, compact, and legacy) executes the exact same `sample_bengaluru_deployment_climate(...)` function.

---

## 3. Confirmation of Scientific Integrity

- **Zero** changes to climate datasets, rasters, crosswalks, GCMs, SSPs, or periods.
- **Zero** changes to formulas, rounding (`round(..., 3)` for climate variables/thermal range, `round(..., 4)` for normalized exposures), thresholds (`28–44 °C`, `20–32 °C`, `50–420 mm`), or missing-data/unavailable semantics.
- **Zero** changes to provenance fields, spatial honesty warnings, or uncertainty disclosures.

---

## 4. Four-SSP Numerical Parity & Provenance Verification

Verified in [test_stage192_climate_cache_memory.py](file:///c:/Users/theol/future-cities-ai/backend/tests/test_stage192_climate_cache_memory.py) with exact equality (`assertEqual`, zero weakened tolerances):

| Pathway / Model | Cells Verified | Metrics Checked (8/cell) | Ensemble Min/Max | Single-Cell vs. Full-Grid | All 8 Provenance Blocks | Result |
| :--- | ---: | :---: | :---: | :---: | :---: | :---: |
| `ssp126` (3-GCM Ensemble) | `4,752` | Exact match | Exact match | Exact match | Preserved (`requested_year=2050`) | **PASS** |
| `ssp245` (3-GCM Ensemble) | `4,752` | Exact match | Exact match | Exact match | Preserved (`requested_year=2050`) | **PASS** |
| `ssp370` (3-GCM Ensemble) | `4,752` | Exact match | Exact match | Exact match | Preserved (`requested_year=2050`) | **PASS** |
| `ssp585` (3-GCM Ensemble) | `4,752` | Exact match | Exact match | Exact match | Preserved (`requested_year=2050`) | **PASS** |
| `ssp245` (`MIROC6` single GCM) | `4,752` | Exact match | `None` (no fabricated spread) | Exact match | Preserved (`is_ensemble=False`) | **PASS** |

- **Provenance & Hydration:** All 8 metric provenance blocks (`future_tmax_c`, `future_tmin_c`, `future_precipitation_mm`, `daytime_heat_exposure`, `nighttime_heat_exposure`, `thermal_range`, `precipitation_exposure`, `precipitation_change_pct`) are built directly via `build_cell_climate_features()` on the first cell and hydrated transparently by `frontend/lib/api/liveEnvironmentClient.ts` without any frontend changes.

---

## 5. Cache Behaviour & Memory Measurements (Before vs. After)

### A. Isolated 7-Route Diagnostic Workload (`tracemalloc` + Win32 `GetProcessMemoryInfo`)
| Workload Step | Stage 19.1 Before (PyHeap / Priv / WS) | Stage 19.2 After (PyHeap / Priv / WS) | Cache State (After) | Improvement |
| :--- | ---: | ---: | :---: | :--- |
| `1. Climate store + H3 r8 grid` | `69.1 / 968.1 / 455.9 MB` | `69.1 / 965.8 / 455.2 MB` | `full(0/16) cmp(0/16)` | Identical baseline |
| `2. Full-grid legacy (limit=5000)` | `198.2 / 1,096.8 / 582.0 MB` | **`69.0 / 971.3 / 460.3 MB`** | `full(0/16) cmp(0/16)` | **`-129.2 MB` PyHeap** (0 MB retained) |
| `3. +1 compact full-grid (limit=5000)` | `204.3 / 1,104.9 / 590.2 MB` | **`76.5 / 973.8 / 461.9 MB`** | `full(0/16) cmp(1/16)` | **`+7.4 MB`** vs `+135.2 MB` |
| `4. Overview (2× limit=1)` | `204.3 / 1,104.9 / 590.3 MB` | **`76.6 / 973.8 / 461.9 MB`** | `full(2/16) cmp(1/16)` | `+0.1 MB` |
| `5. Whitefield single-cell 4 SSPs` | **`721.0 / 1,822.0 / 1,289.7 MB`** | **`76.6 / 973.8 / 461.9 MB`** | `full(2/16) cmp(1/16)` | **`-644.4 MB` PyHeap / `-848.2 MB` Priv (`+0.0 MB` growth)** |
| `6. Compare (2× limit=5000 compact)` | `991.5 / 2,250.7 / 1,708.6 MB` | **`91.4 / 990.1 / 477.4 MB`** | `full(2/16) cmp(3/16)` | **`-900.1 MB` PyHeap / `-1,260.6 MB` Priv** |
| `7. Insights (16× limit=5 compact)` | `993.9 / 2,253.3 / 1,711.7 MB` | **`187.7 / 1,203.9 / 687.1 MB`** | `full(2/16) cmp(16/16 h=3 m=16)` | **`-806.2 MB` PyHeap / `-1,049.4 MB` Priv** |
| `8. +4 full-grid scenario/season keys` | **`1,534.9 / 2,978.6 / 2,408.6 MB`** | **`187.7 / 1,203.9 / 687.2 MB`** | `full(2/16) cmp(16/16 h=7 m=16)` | **`-1,347.2 MB` PyHeap (`-87.8%`) / `-1,774.7 MB` Priv (`-1.73 GB`)** |
| `9. After cache_clear() + gc.collect()` | `69.0 / 1,021.5 / 489.0 MB` | `69.0 / 1,008.0 / 494.3 MB` | `full(0/16) cmp(0/16)` | Cleanly reclaimed |

- **Retained climate-response Python heap at full `16/16` capacity:** **`118.7 MB`** (`187.7 - 69.0 MB`, `~7.4 MB` per full-grid compact scenario — **`-91.9%`** vs. the `1,465.8 MB` Stage 19.1 heap, with a hard upper bound of `16` entries).
- **Mutability verification:** `compact_cells shared=False`, `warnings shared=False`, `compact_cell_frozen=True`.

### B. Live Uvicorn Server Memory (After Real 7-Route Browser QA Sweep)
- **Stage 19.1 Live Uvicorn (`PID 60776`):** `PrivateBytesMB = 2,524.6 MB`.
- **Stage 19.2 Live Uvicorn (`PID 16960`):** `WorkingSetMB = 558.5 MB`, **`PrivateBytesMB = 1,673.0 MB`** (**`-851.6 MB`** live committed memory reduction across the full multi-stage server with all Stage 3–18 stores loaded).

---

## 6. Performance Improvements & Full Regression Results

- **Single-cell `/api/urban-climate?h3_index=...` cold/warm latency:** Dropped from `1,172–1,654 ms` (cold full-grid build) to **`3.5–8.5 ms`** (**~200–300× faster** on first request).
- **Compact `/api/urban-climate?limit=5000&compact=true` warm latency:** **`26.7–88.2 ms`** in `TestClient` (down from `430.2 ms` legacy).
- **Backend Tests (`test_stage192_climate_cache_memory`, `test_stage191_performance_optimisations`, `test_urban_climate`):** **18 / 18 passed** (`22.07 s`).
- **Frontend Unit & Integration Tests (`lib/**/*.test.ts`):** **95 / 95 passed** (`2.99 s`).
- **Next.js Production Build (`npm run build`):** **PASSED** (exit code `0`, 0 TypeScript errors, all 9 routes compiled and prerendered).
- **Live 7-Route Browser QA (`http://localhost:3000` → `http://127.0.0.1:8000`):** **7 / 7 PASS** — **0 console errors**, **0 failed HTTP requests** across `/`, `/explore` (+ on-demand `CMIP6 Heat Hazard`), `/neighbourhood?ward=central_033`, `/neighbourhood?name=Whitefield` (all 4 SSPs via `h3_index`), `/compare`, `/compare?mode=showcase`, and `/insights`.

---

## 7. Remaining Limitations, Risks & Unexecuted Tests

- **Hard-capped `~118.7 MB` at `16/16` compact entries:** Slightly above the `100 MB` rule-of-thumb target because the Insights 4×4 SSP×Period table populates all 16 distinct `(period, ssp)` combinations; if an even tighter cap is ever needed on constrained containers, lowering `_cached_compact_urban_climate` `maxsize` from `16` to `8` halves retained heap to `~59 MB` with zero architectural change.
- **Full-grid legacy `compact=False` latency:** Because full-grid legacy requests are no longer LRU-cached, any external API client explicitly requesting `compact=false&limit=5000` pays on-demand construction (~`1.2–1.5 s`); all frontend bulk callers use `compact=true`.
- **Unexecuted Tests:** No live external LLM (`POST /api/advisor/query`) or external-API-dependent tests were re-run since Stage 19.2 did not modify Advisor or live weather/AQ providers.
