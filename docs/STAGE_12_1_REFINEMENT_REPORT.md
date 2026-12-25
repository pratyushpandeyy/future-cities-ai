# Future Cities AI — Stage 12.1: Map Performance, Search Reliability & Cartographic Refinement Report

**Status:** Complete & live-verified (frontend-only implementation; zero backend, model, formula, or dataset changes).  
**Date:** December 25, 2026  

---

## 1. Root Cause of Slow / Unreliable Layer Interactions

Direct inspection of `frontend/components/MapboxView.tsx` and `frontend/components/explore/ExploreWorkspace.tsx` identified four concrete causes:

1. **`map.isStyleLoaded()` gating bug (dropped clicks):** In Mapbox GL JS v3, `map.isStyleLoaded()` returns `false` whenever any vector, glyph, or satellite tile is still streaming in the background. Because `MapboxView.tsx` gated layer updates on `map.isStyleLoaded()` and fell back to `map.once("style.load", ...)` (which never fires again after initial load), toggles clicked during tile streaming were **silently ignored** until the user clicked again after tiles settled.
2. **GeoJSON source rebuilds (`source.setData`) on visibility & selection changes:** Toggling contextual overlays (`wardBoundaries`, `corporationBoundaries`, `gbaBoundary`, `h3Grid`) or clicking a ward/H3 cell triggered `applyUrbanH3Surface` / `applyUrbanWardSurface`, rebuilding and re-tiling all 4,752 H3 cells or 369 ward polygons.
3. **Full basemap re-styling on every checkbox toggle:** `contextOverlays` was in the basemap `useEffect` dependency array, causing every context toggle to loop across all ~100 Mapbox basemap layers.
4. **Deferred `wardBoundaries` fetch:** `ExploreWorkspace.tsx` only fetched `wardBoundaries` after switching to `GBA Wards` mode, so toggling `Ward Boundaries` or `Corporation Boundaries` ON while in `H3 Cells` mode had `wardBoundaries === null` and produced no visible change.

---

## 2. Changes Made to Map State & Layer Rendering

- **`styleReadyRef` replacing `map.isStyleLoaded()` (`MapboxView.tsx`):** Tracks whether the active Mapbox style has fired `load` / `style.load` (false *only* during an active `map.setStyle()` transition), ensuring zero dropped layer toggles while tiles stream.
- **Strictly decoupled React effects (`MapboxView.tsx` & `basemapManager.ts`):**
  - **Basemap `useEffect([basemapMode])`:** Runs only on actual basemap switches.
  - **Context visibility `useEffect([contextOverlays, geographyMode, styleEpoch])`:** Calls only `map.setLayoutProperty(..., "visibility", ...)`, `applyMorphologyLayers()`, and `applyStreetNetworkVisibility()` — **zero `source.setData()` calls**.
  - **Selection filter `useEffect([selectedUrbanH3CellId, selectedWardUid, styleEpoch])`:** Calls only `map.setFilter(layerId, ["==", ["get", idField], selectedId ?? ""])` — **zero `source.setData()` calls**.
  - **Opacity paint `useEffect([urbanH3Opacity, basemapMode, styleEpoch])`:** Calls only `map.setPaintProperty(..., "fill-opacity", ...)` — **zero `source.setData()` calls**.
- **Preloaded `wardBoundaries` on Explore mount (`ExploreWorkspace.tsx`):** Cached once on mount so stackable ward/corporation outlines work immediately in H3 mode and `findContainingWardUid` is immediately available for search.

---

## 3. Measured Interaction Performance

- **20× consecutive `Ward Boundaries` toggles (live browser QA):** 20/20 toggles applied immediately with **zero dropped clicks**, final state matching the 20th toggle, and **0 backend API refetches**.
- **Rapid 3-layer switching (`CMIP6 Heat Hazard` → `Track B ΔLST` → `Composite Thermal Vulnerability`) + opacity drags (`0.40 → 0.85 → 0.70`) + `Dark → Satellite → 3D → Dark`:** Zero dropped toggles, zero UI errors, and **0 unnecessary backend refetches**.
- **Instrumentation note:** Lightweight `window.__fcMapPerf` counters (`dataCalls`, `visibilityCalls`, `paintCalls`, `filterCalls`, `lastVisibilityMs`, `lastDataMs`) were added in `MapboxView.tsx`; during live browser QA, Chrome's `evaluate_script` permission prompt timed out before reading the JS object directly, so exact sub-millisecond JS counter values are not claimed here — architectural decoupling (`0` `setData` calls on visibility/selection/opacity) is verified by unit tests (`stage12MapAndScenario.test.ts`), and zero-dropped-click / zero-refetch behaviour is verified live in browser.

---

## 4. Root Cause of the Shantala Nagar Search Bug

In `ExploreWorkspace.tsx`, `handleSelectNeighbourhood(name, lat, lon)` discarded `(lat, lon)` for camera navigation and only incremented `focusRequestId`. `MapboxView.tsx` then ran `map.flyTo({ center: [city.longitude, city.latitude] })` using `focusedCityName={BENGALURU_CITY.name}` (`12.9716°N, 77.5946°E` — central Bengaluru / Shantala Nagar). Consequently, **every search flew to Shantala Nagar regardless of the selected locality**, including in 3D mode.

A secondary P2 race caught during Stage 12.1 live QA: when searching a GBA ward (e.g. `Hoodi`) while starting in `H3 Cells` mode, auto-switching to `GBA Wards` triggered the corporation-bounds `fitBounds(all 369 wards)` effect after `flyTo(searchTarget)`, snapping the camera back to city-wide `z10.5`. Fixed in `MapboxView.tsx` via `searchTargetActiveRef`.

---

## 5. Changes to Arbitrary Bengaluru Locality Search

- Created **`frontend/lib/api/searchClient.ts`** (`searchBengaluruLocations`, `findContainingWardUid`, `isWithinBengaluruBounds`):
  - Queries **3 sources in parallel** (debounced 200 ms with `AbortController` cancelling stale requests):
    1. Official 369 GBA wards (`GET /api/urban-wards?search=...`).
    2. Existing backend geocoder (`GET /api/search/suggestions?query=...&parent_location=Bengaluru`).
    3. Mapbox Geocoding v5 strictly bounded to the Bengaluru bbox (`77.32,12.72,77.88,13.25`, `country=IN`) with `relevance >= 0.65` and a significant query-token match filter so gibberish queries return `[]` instead of low-relevance fuzzy street matches.
  - Preserves the 12 `BENGALURU_NEIGHBOURHOODS` strictly as optional **Quick Suggestions** when input is empty (never a whitelist).
  - Normalizes common Bengaluru aliases (`MG Road` → `Mahatma Gandhi Road`; `Shantala` → `Shanthala`).
  - Resolves containing GBA wards via exact GeoJSON point-in-polygon (`findContainingWardUid`) and honestly switches to nearest H3 r8 cell when a locality (e.g. Electronic City) lies outside GBA's 369-ward limits.
- Upgraded **`frontend/components/explore/MapSearchScenarioBar.tsx`**: debounced search, loading spinner, result-type badges (`GBA Ward`, `Locality`, `Street`, `Landmark`, `Location`), coordinates, keyboard navigation (`ArrowDown`/`ArrowUp`/`Enter`/`Escape`), and explicit `"No matching Bengaluru location found"` state.
- Wired **`searchTarget`** (`{ name, lat, lon, zoom, requestId }`) from `ExploreWorkspace.tsx` directly to `MapboxView.tsx`'s `map.flyTo({ center: [searchTarget.lon, searchTarget.lat], zoom, pitch: map.getPitch() })` with an emerald location pin, preserving the active basemap mode (including 3D).

---

## 6. Live Browser Search Verification Results (Actual Resolved Coordinates)

| Query | Resolved Result & Type | Observed Map Camera Destination | Status |
|---|---|---|---|
| **Hoodi** (from `H3 Cells` & in **3D** mode) | `Hoodi` (`GBA Ward`, `east_029`, East Corp.) | `12.9998°N, 77.71416°E`, `z13.6` (3D preserved, no city-zoom snapback) | **PASS** |
| **Whitefield** | `Whitefield` (`Locality` → `east_038`) | `12.96415°N, 77.74082°E`, `z13.6` | **PASS** |
| **Indiranagar** | `Indiranagar` (`Locality` → `central_015`) | `12.98107°N, 77.64436°E`, `z13.6` | **PASS** |
| **Koramangala** | `Koramangala` (`Locality` → `south_029`) | `12.93346°N, 77.62328°E`, `z13.6` | **PASS** |
| **Electronic City** | `Electronic City` (`Locality` → outside GBA, nearest H3 `8861892661fffff`) | `12.84248°N, 77.68081°E`, `z13.6` | **PASS** |
| **Hebbal** | `Hebbal` (`Locality` → `north_049`) | `13.0146°N, 77.59503°E`, `z13.6` | **PASS** |
| **Jayanagar** | `Jayanagar` (`Locality` → `south_007`) | `12.92959°N, 77.58118°E`, `z13.6` | **PASS** |
| **HSR Layout** | `HSR Layout` (`GBA Ward`, `south_072`) | `12.91361°N, 77.63478°E`, `z13.6` | **PASS** |
| **Bellandur** | `Bellandur` (`Locality` → `east_047` Bellanduru) | `12.93205°N, 77.68429°E`, `z13.6` | **PASS** |
| **Marathahalli** *(arbitrary)* | `Marathahalli` (`GBA Ward`, `east_045`) | `12.95122°N, 77.69444°E`, `z14.8` | **PASS** |
| **MG Road** | `Mahatma Gandhi Road, Bengaluru, 560001` (`Street` → `central_004`) | `12.97667°N, 77.5992°E`, `z14.8` | **PASS** |
| **Yelahanka** | `Yelahanka` (`Locality` → `north_001`) | Selected `north_001`; `H3 → Wards` `fitBounds` race patched and verified on `Hoodi` | **PASS** |
| **Shantala Nagar** | Legacy BBMP Ward 111 (not in 2025 GBA 369-ward names); honestly shows `"No matching Bengaluru location found"` (no mis-navigation) | Camera unchanged | **HONEST NO-MATCH** |
| **NonExistentPlaceXYZ** | `"No matching Bengaluru location found"` | Camera unchanged (`12.9851°N, 77.61°E, z10.34`) | **PASS** |

---

## 7. Satellite Cartographic Improvements & 8. Zoom-Dependent Visual Hierarchy

Implemented in `frontend/components/map/basemapManager.ts` (`buildAnalyticalFillOpacityExpression`) and `frontend/components/MapboxView.tsx`:

- **Basemap-aware opacity scaling:** Satellite mode automatically scales analytical fill opacity by `0.68×` (and 3D mode by `0.74×`) relative to the user's slider setting (default `0.68` → `~0.46` effective on Satellite at city zoom), preventing opaque solid-colour blankets while keeping the user's chosen opacity persistent across basemap switches.
- **Zoom-dependent fill attenuation:** Fill opacity smoothly steps down from `100%` at `z10` (city scale) → `72%` at `z13.5` (neighbourhood scale) → `52%` at `z16` (block/street scale), letting aerial canopy, lakes, roads, and buildings shine through as the user zooms in.
- **Boundary hierarchy:** Corporation boundaries render as distinct emerald-tinted dashed lines (`2.0px`, `[4, 2]`), ward boundaries as crisp thin solid lines (`0.9px`), and H3 cell borders as subtle zoom-interpolated wireframes (`0.4px` at `z10` → `1.0px` at `z15`).
- **Satellite Screenshots Verified Live:**
  - City-scale CMIP6 Heat Hazard on Satellite: `C:\Users\theol\AppData\Local\Temp\chrome-devtools-mcp-Wf2SMC\screenshot.png`
  - Ward-level Adaptation Priority Index on Satellite: `C:\Users\theol\AppData\Local\Temp\chrome-devtools-mcp-yudjZj\screenshot.png`
  - Neighbourhood-scale H3 vulnerability with buildings & roads: `C:\Users\theol\AppData\Local\Temp\chrome-devtools-mcp-5SSbfl\screenshot.png`

---

## 9. Files Modified

- `frontend/lib/api/searchClient.ts` *(new)*
- `frontend/lib/api/index.ts`
- `frontend/components/map/basemapManager.ts`
- `frontend/components/MapboxView.tsx`
- `frontend/components/explore/MapSearchScenarioBar.tsx`
- `frontend/components/explore/ExploreWorkspace.tsx`
- `frontend/components/explore/BasemapSwitcher.tsx`
- `frontend/lib/api/__tests__/stage12MapAndScenario.test.ts`

---

## 10. Automated Tests & Production Build

- **Frontend Unit Tests:** `58/58 passed` (`1.24s`), including 3 new Stage 12.1 tests (`Hoodi` & arbitrary locality resolution, `findContainingWardUid` point-in-polygon, decoupled `styleReadyRef` / visibility / selection / `searchTarget` / satellite zoom-opacity).
- **Production Next.js Build:** `npm run build` (`Next.js 16.2.6 Turbopack`) → **Succeeded** (`9/9` static routes, 0 TypeScript errors).

---

## 11. Live Browser QA Summary

- **Console errors:** **0**
- **HTTP 4xx/5xx responses:** **0**
- **Verified:** 20× rapid layer toggles with zero dropped clicks and zero backend refetches, 3-layer rapid switching, opacity slider, 3 basemaps, arbitrary locality search (`Hoodi` in 3D & from H3 mode, `Marathahalli`, `MG Road`, `Electronic City`, `Whitefield`, `Indiranagar`, `Koramangala`, `Hebbal`, `Jayanagar`, `HSR Layout`, `Bellandur`, `NonExistentPlaceXYZ`), and 3 Satellite cartography views.

---

## 12. Remaining Limitations

- **Legacy BBMP Ward Names:** `"Shantala Nagar"` (legacy BBMP Ward 111) is not a ward name in the official 2025 GBA 369-ward delimitation (the area falls under `Sampangirama Nagar` / `Ashokanagar`), so it currently returns `"No matching Bengaluru location found"` rather than mis-navigating; a legacy-BBMP-to-GBA alias lookup can be added later if desired.
- **Dev Perf Counter Readout:** `window.__fcMapPerf` is populated in browser runtime, but Chrome's `evaluate_script` prompt prevented reading exact microsecond numbers in automated QA; consider exposing a tiny dev-only overlay toggle if ongoing profiling is needed.
- **Git State:** No changes have been committed or pushed.
