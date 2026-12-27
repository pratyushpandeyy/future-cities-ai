# Stage 19.2 — Climate Cache Memory Investigation Report

**Project:** Future Cities AI — Bengaluru Urban Climate Intelligence Pilot  
**Stage:** 19.2 — Read-Only Diagnosis of `cached_urban_climate` Memory Footprint  
**Trigger:** Stage 19.1 closure check observed `PrivateBytesMB = 2,524.6 MB` on Uvicorn after the 7-route sweep.  
**Status:** Read-Only Investigation Complete (Zero Production Code Modified)  

---

## 1. Executive Summary & Confirmed Root Cause

An isolated diagnostic replay of the 7-route climate query pattern confirmed with **100% certainty** that `cached_urban_climate` in [urban_climate.py](file:///c:/Users/theol/future-cities-ai/backend/app/services/urban_climate.py) is the root cause of the `~2.5 GB` committed backend memory:

- **Per-entry cost:** A single full-grid (4,752-cell) legacy `UrbanClimateResponse` consumes **`+129.1 MB`** of Python heap (`+128.7 MB` Windows `PrivateBytesMB`) because it instantiates `4,752 × 8 = 38,016` nested Pydantic `UrbanClimateFeatureValue` objects. At `maxsize=64`, the cache has a theoretical worst-case ceiling of **`~8.26 GB`**.
- **Compact vs. legacy size:** The equivalent 4,752-cell compact response (`compact=True`) consumes only **`+6.1 MB`** of Python heap (**`21.2×` smaller**), **yet `_cached_compact_urban_climate` calls `cached_urban_climate` first**, forcing the 129 MB legacy object graph into memory even when the caller only requested `compact=True`.
- **Cache key fragmentation:** Three redundant key dimensions (`limit=0` vs. `limit=5000` vs. `limit=5` vs. `limit=1`; `season="summer"` vs. `"spring"` when `month=4` is explicit; and raw `year` instead of resolved CMIP6 20-year `period`) multiply full-grid entries unnecessarily. Single-cell `h3_index` lookups on `/neighbourhood?name=Whitefield` alone added **`+717.1 MB` PrivateBytes** (`4 × ~179 MB`) because they called `cached_urban_climate(..., limit=0)`.
- **100% reclaimable on clear:** Calling `cache_clear()` + `gc.collect()` immediately reclaimed **`1,957.1 MB` PrivateBytes** (`2,978.6 MB` → `1,021.5 MB`) and **`1,465.9 MB` Python heap** (`1,534.9 MB` → `69.0 MB`, **`95.5%`** of heap).
- **Mutability risk confirmed:** Cached `UrbanClimateResponse` models are **not frozen** (`frozen=False`), and `get_urban_climate()` returns a shallow `model_copy()` that shares mutable `cell_features` and `warnings` list references with the LRU cache (`cell_features shared=True`, `warnings shared=True`).

---

## 2. Phase A — Cache Architecture, Callers & Related Caches

### A. Exact Cache Keys in `backend/app/services/urban_climate.py`
Two separate `@lru_cache(maxsize=64)` functions share the exact same 9-tuple key:
```python
(
    normalized_location,   # str, e.g. "bengaluru"
    year,                  # int (raw year; 2050 & 2055 resolve to same period "2041-2060")
    requested_scenario,    # str, e.g. "ssp245"
    requested_model,       # str, e.g. "" or "MIROC6"
    warming_level,         # float | None
    season,                # str, e.g. "summer" vs "spring" (ignored when explicit_month is set!)
    explicit_month,        # int | None, e.g. 4
    resolution,            # int, e.g. 8
    limit,                 # int: 0 (h3_index path), 1 (Overview), 5 (Insights), 5000 (Explore/Compare)
)
```
1. **`cached_urban_climate` (`@lru_cache(maxsize=64)`):** Builds and caches full `UrbanClimateResponse` with `cell_features` (38,016 Pydantic objects for 4,752 cells).
2. **`_cached_compact_urban_climate` (`@lru_cache(maxsize=64)`):** Calls `cached_urban_climate(...)` internally, then converts to `compact_cells`, **duplicating** the entry in both caches and retaining the 129 MB legacy graph in `cached_urban_climate`.
3. **Single-cell `h3_index` path:** Calls `cached_urban_climate(..., limit=0)` — creating a **separate 129 MB full-grid entry** (`limit=0`) distinct from `/explore` and `/compare` (`limit=5000`).

### B. All Callers of `get_urban_climate`
- [routes/urban_climate.py](file:///c:/Users/theol/future-cities-ai/backend/app/api/routes/urban_climate.py) — public `/api/urban-climate` endpoint.
- [advisor_evidence.py](file:///c:/Users/theol/future-cities-ai/backend/app/services/advisor_evidence.py#L767) — Advisor climate context.
- [urban_intelligence.py](file:///c:/Users/theol/future-cities-ai/backend/app/services/urban_intelligence.py#L144) — legacy urban intelligence path.
- [urban_vulnerability.py](file:///c:/Users/theol/future-cities-ai/backend/app/services/urban_vulnerability.py#L1972) — non-r8 fallback path (canonical r8 uses `bengaluru_climate_store` directly).
- [urban_ward_aggregation.py](file:///c:/Users/theol/future-cities-ai/backend/app/services/urban_ward_aggregation.py#L53) — imported for helper/fallback compatibility (primary path uses `bengaluru_climate_store`).

### C. Other Climate-Related Backend Caches (Healthy & Compact)
- **`BengaluruClimateDeploymentStore`** ([bengaluru_climate_store.py](file:///c:/Users/theol/future-cities-ai/backend/app/services/climate_data/bengaluru_climate_store.py)): Singleton in-memory dict (`_pixel_index` + `_crosswalk`) covering all 4 SSPs × 3 GCMs × 4 periods × 12 months. Together with `get_urban_grid("bengaluru", 8)` (`@lru_cache(maxsize=8)`), total Python heap is only **`69.1 MB`**.
- **`_GRID_SCORES_CACHE`** (`urban_vulnerability.py`, `SingleFlightCache(maxsize=32)`): Compact scalar vulnerability scores.
- **`_SCENARIO_H3_CACHE`** (`urban_ward_aggregation.py`, `SingleFlightCache(maxsize=32)`) & **`_WARD_GRID_SCORES_CACHE`** (`maxsize=64`): Compact ward aggregates (`369` wards).
- **`_PRIORITY_SCENARIO_CACHE`** (`adaptation_prioritisation.py`, `SingleFlightCache(maxsize=32)`): Compact 369-ward API scores.

### D. Mutability Audit
- `UrbanClimateResponse`, `UrbanClimateCellFeatures`, `UrbanClimateFeatureValue`, and `UrbanClimateCompactCell` in [schemas.py](file:///c:/Users/theol/future-cities-ai/backend/app/models/schemas.py) do **not** set `model_config = ConfigDict(frozen=True)`.
- `get_urban_climate()` returns `cached.model_copy(update={...})` — a shallow copy. Diagnostic verification confirmed `cell_features shared=True`, `warnings shared=True`, `frozen=False`. Any accidental in-place mutation by a caller would corrupt the shared LRU entry for all subsequent requests.

---

## 3. Phase B — Isolated Diagnostic Measurements

Measured in a fresh isolated Python 3.12 process (`scratch/diag_stage192_climate_cache.py`, zero impact on running Uvicorn) using Win32 `GetProcessMemoryInfo` (`WorkingSetSize`, `PrivateUsage`) and Python `tracemalloc`:

| Step (Simulated 7-Route Workload) | WorkingSet (MB) | PrivateBytes (MB) | PyHeap `tracemalloc` (MB) | `cached_urban_climate` (`size/max`, `h`, `m`) | `_cached_compact` (`size/max`, `h`, `m`) |
| :--- | ---: | ---: | ---: | :---: | :---: |
| `0. Initial import baseline` | `126.2` | `579.2` | `0.0` | `0/64 (h=0, m=0)` | `0/64 (h=0, m=0)` |
| `1. Climate store + H3 r8 grid` | `455.9` | `968.1` | `69.1` | `0/64 (h=0, m=0)` | `0/64 (h=0, m=0)` |
| `2. +1 full-grid legacy (limit=5000)` | `582.0` | `1,096.8` | **`198.2`** *(+129.1)* | `1/64 (h=0, m=1)` | `0/64 (h=0, m=0)` |
| `3. +1 compact same key (limit=5000)` | `590.2` | `1,104.9` | **`204.3`** *(+6.1)* | `1/64 (h=1, m=1)` | `1/64 (h=0, m=1)` |
| `4. Overview (2× limit=1)` | `590.3` | `1,104.9` | `204.3` *(+0.0)* | `3/64 (h=1, m=3)` | `1/64 (h=0, m=1)` |
| `5. Whitefield single-cell 4 SSPs (limit=0!)` | `1,289.7` | **`1,822.0`** *(+717.1)* | **`721.0`** *(+516.7)* | `7/64 (h=1, m=7)` | `1/64 (h=0, m=1)` |
| `6. Compare (2× limit=5000 compact)` | `1,708.6` | **`2,250.7`** *(+428.7)* | **`991.5`** *(+270.5)* | `9/64 (h=1, m=9)` | `3/64 (h=0, m=3)` |
| `7. Insights (16× limit=5 compact)` | `1,711.7` | `2,253.3` *(+2.6)* | `993.9` *(+2.4)* | `25/64 (h=1, m=25)` | `19/64 (h=0, m=19)` |
| `8. +4 full-grid scenario/season keys` | `2,408.6` | **`2,978.6`** *(+725.3)* | **`1,534.9`** *(+541.0)* | `29/64 (h=1, m=29)` | `23/64 (h=0, m=23)` |
| `9. After cache_clear() + gc.collect()` | **`489.0`** | **`1,021.5`** *(-1,957.1)* | **`69.0`** *(-1,465.9)* | `0/64 (h=0, m=0)` | `0/64 (h=0, m=0)` |

---

## 4. Phase C — Comparison of Bounded Cache Designs

| Design Option | Worst-Case Cache Heap | Warm Latency | Pros | Cons |
| :--- | ---: | :--- | :--- | :--- |
| **1. Simply reduce `lru_cache(maxsize=8)`** | `~1.03 GB` | Fast for 8 keys | 1-line change | Still wastes `~129 MB` per entry; 16 Insights calls immediately evict full-grid entries (thrashing); single-cell still builds 4,752-cell graphs |
| **2. Cache compact climate responses directly (`~6.1 MB`/entry)** | **`~98 MB`** (`maxsize=16`) | `< 10 ms` compact | **`21.2×` smaller** than legacy; avoids building legacy objects on `compact=True` | Legacy `compact=False` callers still need on-demand construction or a tiny legacy cache |
| **3. Cache underlying immutable sampled data & build response on demand** | `~15–30 MB` | `~20–40 ms` compact / `~180 ms` legacy | Minimal RAM; zero mutable shared Pydantic state | Slightly slower warm compact serialization if `UrbanClimateCompactCell` list rebuilt every request |
| **4. Separate single-cell & full-grid policies** | `0 MB` for `h3_index` | `~2–5 ms` single-cell | Eliminates `+516.7 MB` single-cell bloat completely | Does not fix full-grid `/explore` & `/compare` bloat alone |
| **5. Canonicalize cache key (drop `limit`, raw `year`, ignored `season`)** | Eliminates duplicate keys | Higher hit rate | Deduplicates `limit=0/1/5/5000`, `2050/2055`, and `summer/spring` when `month` is set | Must slice `[:limit]` at return time |

### Recommended Design (Simplest High-Impact Bounded Architecture)
Combine **#2 + #4 + #5** in `backend/app/services/urban_climate.py` (zero API schema or frontend changes):

1. **Direct single-cell sampling (`h3_index`) without touching any full-grid cache:**
   - Look up the single `UrbanGridCell` from `get_urban_grid()` (already cached) and call `sample_bengaluru_deployment_climate(cells=[matched_cell], ...)` directly, then `build_cell_climate_features(...)` for that 1 cell (~`2–5 ms`, **`0 MB` cache growth**).
2. **Canonical scenario cache key (eliminate `limit`, raw `year`, and ignored `season`):**
   - Key compact full-grid cache by `(normalized_location, resolved_period, resolved_ssp, requested_model, resolved_month, resolution)` — always sampling the full canonical grid once, then slicing `[:limit]` when returning (`limit=1`, `limit=5`, `limit=5000` all share **one** `6.1 MB` entry!).
3. **Cache compact responses directly (`@lru_cache(maxsize=16)` → `≤ ~98 MB` hard ceiling):**
   - Build `_cached_compact_urban_climate` **directly** from `sample_bengaluru_deployment_climate(...)` without calling `cached_urban_climate`!
   - Keep legacy `compact=False` uncached (or `@lru_cache(maxsize=2)`, `≤ 258 MB` ceiling, only hit by legacy/non-compact API clients), constructing full `UrbanClimateCellFeatures` on demand for `limit <= 5` (e.g., Overview `limit=1`) in `< 5 ms`.
4. **Prevent shared mutable state:**
   - Return fresh shallow list copies (`warnings=list(...)`, `compact_cells=cached.compact_cells[:limit]`) and freeze `UrbanClimateCompactCell` (`ConfigDict(frozen=True)`).

**Projected Impact:** After the exact same 7-route + 4-extra-scenario workload, Python heap drops from **`1,534.9 MB` → `~115 MB` (`-92.5%`)**, and Uvicorn `PrivateBytesMB` drops from **`~2.5–3.0 GB` → `~1.05 GB`**, with **zero loss in warm compact latency** and **faster single-cell cold latency** (`1,172 ms` → `< 10 ms`)!

---

## 5. Risks & Proposed Regression Test Plan

### Risks
- **Low Risk — `requested_year` in provenance:** Canonicalizing by `period` (`2041-2060`) must still populate `year=requested_year` and `requested_year` in `metric_provenance` at return time so `year=2050` vs. `year=2055` return the exact requested year metadata.
- **Low Risk — `urban_climate_cache_info()` telemetry:** Keep `urban_climate_cache_info()` returning valid hit/miss/currsize/maxsize stats from the new bounded cache so existing tests inspecting `cache_metadata` continue passing.
- **Zero Risk to Scientific Outputs:** Underlying `BengaluruClimateDeploymentStore` sampling, ensemble median/min/max calculations, units, and unavailable semantics remain 100% untouched.

### Proposed Regression Test Plan (for Stage 19.2 Implementation)
1. **Bit-for-bit numerical parity:** Compare single-cell `h3_index` direct sampling against legacy full-grid across all 4 SSPs and both ensemble & single-GCM modes (`MIROC6`).
2. **Compact vs. legacy 4,752-cell parity:** Re-verify `test_phase_c_compact_climate_numerical_and_provenance_parity` across all 4,752 cells.
3. **Key deduplication test:** Verify `limit=1`, `limit=5`, `limit=5000`, and `season="summer"` vs. `season="spring"` (with `month=4`) share **1** compact cache entry (`misses == 1`) while returning exact `cell_count` and exact `requested_year`.
4. **Memory bound test:** Replay the 7-route sweep in a unit/diagnostic test and assert `tracemalloc` cache heap growth stays `< 150 MB` and `currsize <= 16`.
5. **Immutability test:** Verify mutating `resp.warnings` on a returned response does not alter subsequent cached responses.
