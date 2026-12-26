# Future Cities AI — Stage 12.3: Independent Geography Modes & Metropolitan Climate Intelligence

**Date:** December 26, 2026  
**Status:** Complete & Live-Verified  
**Scope:** Geography mode decoupling, Metropolitan H3 vs. GBA Municipal Ward views, area-weighted ward accessibility sublayer support, prominent GBA municipal boundary overlay across all basemaps, and URL state synchronisation (`geography=h3|wards`).

---

## 1. Original Problem

As established in the read-only [Stage 12.2 Geographical Layer Coverage Audit](STAGE_12_2_LAYER_COVERAGE_AUDIT.md), Future Cities AI operates across two distinct geographical representations for Bengaluru:

1. **Metropolitan H3 Grid:** 4,752 canonical H3 resolution-8 cells covering approximately 3,502 km² (1,043 cells intersecting GBA municipal limits and 3,709 cells in the wider metropolitan belt outside GBA).
2. **GBA Municipal Wards:** 369 official Greater Bengaluru Authority (GBA) administrative wards across 5 city corporations covering 717.21 km².

Before Stage 12.3, selecting an analytical layer could **silently switch the active geography mode**:
- Selecting `Adaptation Priority Index (API)` silently switched the user from H3 cells to GBA Wards.
- Selecting accessibility sublayers (`Park & Recreation Access`, `Healthcare Accessibility`, `Street Connectivity`) silently switched the user from GBA Wards back to H3 cells because those sublayers were marked `wardSupported: false` even though the backend was already computing exact area-weighted ward aggregates for them.
- In Metropolitan H3 View, the official GBA boundary overlay was subtle and lacked a clear Metropolitan vs. GBA legend, making it difficult to distinguish municipal wards from surrounding peri-urban Bengaluru.

This caused confusing footprint jumps between 717.21 km² (GBA) and ~3,502 km² (Metropolitan H3) whenever users switched analytical layers.

---

## 2. Architectural Changes

Stage 12.3 establishes **Geography Mode** as an independent, first-class user-controlled dimension that is never silently overridden by analytical layer selection:

1. **Strict Decoupling of Geography and Analytical Layer State:**
   - `selectPrimaryAnalyticalLayer()` in `frontend/components/map/mapLayerRegistry.ts` updates only the active analytical layer ID and **never** mutates `geographyMode`.
   - `handleSelectLayer()` and `handleGeographyModeChange()` in `frontend/components/explore/ExploreWorkspace.tsx` operate independently.
2. **Backend Ward Accessibility Sub-Metric Exposure (Zero Extra Compute):**
   - `backend/app/services/urban_ward_aggregation.py` already invoked `aggregate_accessibility_rows()` for every ward inside `_compute_urban_ward_grid_scores()`.
   - Three optional, backward-compatible fields (`network_connectivity_score`, `nearest_park_walk_m`, `nearest_hospital_walk_m`) were exposed directly on `UrbanWardGridScoreItem` using the exact existing area-weighted H3-to-ward aggregation methodology with 0 ms additional compute and zero formula changes.
3. **Explicit User-Initiated Switch for Ward-Only Layers:**
   - `Adaptation Priority Index (API)` remains strictly `GBA Wards Only` (369 official wards) and is never fabricated or extrapolated onto H3 cells.
   - If a user clicks API while in Metropolitan View, the map stays in Metropolitan View (`geography=h3`), suppresses fabricated H3 fills (showing the H3 wireframe + GBA boundary reference only), and displays an inline callout in the Layer Dock with an explicit `"Switch to GBA Wards"` button.
4. **Prominent GBA Municipal Boundary Reference Overlay:**
   - When in Metropolitan View, `MapboxView.tsx` renders an unmistakable emerald GBA Municipal Boundary (`#34d399`, `2.6px` stroke, `slot: "top"` on Mapbox Standard) across Dark Analytical, Satellite, and 3D Morphology basemaps, accompanied by a clear Metropolitan legend in `MapLayerDock.tsx`.

---

## 3. Geography-State Implementation

- **Two Explicit Geography Modes (`"h3" | "wards"`):**
  - **Metropolitan (`geography=h3`):** Default view. Displays 4,752 canonical H3 r8 cells (~3,502 km²), with 1,043 cells intersecting GBA and 3,709 cells in the wider metropolitan area.
  - **GBA Wards (`geography=wards`):** Displays 369 official GBA administrative wards (717.21 km²) with optional 5-corporation filtering.
- **UI Controls (`MapLayerDock.tsx`):**
  - Replaced the generic `H3 Cells` / `GBA Wards` toggle with clearly labelled **Metropolitan** (`4,752 H3 cells · ~3,502 km²`) and **GBA Wards** (`369 official wards · 717 km²`) controls and contextual explanatory copy.
  - Added a dedicated **Metropolitan Context Legend** in H3 mode showing `GBA Municipal Boundary`, `Inside GBA (1,043)`, and `Outside GBA / Metro (3,709)`.
- **No Silent Switching:**
  - Verified that switching between any two analytical layers preserves the active `geographyMode`.

---

## 4. Layer Compatibility Matrix

| Analytical Layer | Group | Metropolitan H3 View (`4,752` cells) | GBA Municipal View (`369` wards) | Notes |
|---|---|---|---|---|
| **Daytime Surface ΔLST (Track B)** | Surface & Climate | Supported (`4,702` valid, `36` excluded) | Supported (`369` wards) | Static baseline; unaffected by SSP/GCM changes |
| **CMIP6 Macro Heat Hazard** | Surface & Climate | Supported (`4,752` cells) | Supported (`369` wards) | Scenario-aware (SSP, period, month, GCM/ensemble) |
| **Composite Thermal Vulnerability** | Vulnerability | Supported (`4,752` cells) | Supported (`369` wards) | Scenario-aware |
| **Surface Heat Sensitivity** | Vulnerability | Supported (`4,752` cells) | Supported (`369` wards) | Static environmental sensitivity |
| **Green & Blue Cooling Capacity** | Vulnerability | Supported (`4,752` cells) | Supported (`369` wards) | Static WorldCover + cooling proxy |
| **Population Exposure** | Vulnerability | Supported (`4,752` cells) | Supported (`369` wards) | WorldPop 2020 baseline exposure |
| **Street & Amenity Access (Composite)** | Infrastructure & Access | Supported (`4,507` valid, `245` unmapped) | Supported (`369` wards) | Exact area-weighted H3-to-ward aggregation |
| **Park & Recreation Access** | Infrastructure & Access | Supported (`4,505` valid) | **Supported (`369` wards — Stage 12.3)** | `nearest_park_walk_m` (2,000 m cap normalisation) |
| **Healthcare Accessibility** | Infrastructure & Access | Supported (`4,482` valid) | **Supported (`369` wards — Stage 12.3)** | `nearest_hospital_walk_m` (5,000 m cap normalisation) |
| **Street Connectivity** | Infrastructure & Access | Supported (`4,637` valid) | **Supported (`369` wards — Stage 12.3)** | `network_connectivity_score` (area-weighted) |
| **Adaptation Priority Index (API)** | Prioritisation | **Not Supported (`GBA Wards Only`)** | Supported (`369` wards) | Explicit `"Switch to GBA Wards"` CTA in Metro View; never extrapolated to H3 |

---

## 5. GBA Boundary Implementation

- **Visual Styling (`frontend/components/MapboxView.tsx`):**
  - Introduced `isMetroReferenceOverlay` mode for the official GBA boundary source when `geographyMode === "h3"`.
  - Renders a high-contrast emerald outline (`rgba(52, 211, 153, 0.95)`, line width `2.6px` with subtle outer halo) so municipal limits remain legible over analytical choropleths and aerial imagery.
  - Uses `slot: "top"` on Mapbox Standard basemaps so the boundary sits cleanly above 3D buildings and satellite labels.
- **Basemap Coverage:**
  - Live-verified across **Dark Analytical**, **Satellite**, and **3D Morphology** basemaps via the existing Stage 12 style-restoration pipeline.
- **Legend (`frontend/components/explore/MapLayerDock.tsx`):**
  - Displays the GBA Municipal Boundary swatch and explicit cell split (`Inside GBA: 1,043` / `Outside GBA / Metro: 3,709`) whenever Metropolitan View is active.

---

## 6. Accessibility Sublayer Handling

- **Backend (`backend/app/services/urban_ward_aggregation.py`):**
  - Added three optional fields to `UrbanWardGridScoreItem`:
    - `network_connectivity_score: Optional[float]`
    - `nearest_park_walk_m: Optional[float]`
    - `nearest_hospital_walk_m: Optional[float]`
  - Populated directly from the existing `acc = aggregate_accessibility_rows(...)` result already computed for every ward in `_compute_urban_ward_grid_scores()`.
  - Preserves exact Stage 6C area-weighted methodology, missing-value (`None`) semantics, and backward compatibility.
- **Frontend (`frontend/lib/api/urbanWardsClient.ts` & `mapLayerRegistry.ts`):**
  - Added the three optional fields to TypeScript `UrbanWardGridScoreItem`.
  - Updated `buildWardChoroplethGeoJson()` to map:
    - `park_accessibility` → `nearest_park_walk_m` (normalised against 2,000 m walk cap)
    - `healthcare_accessibility` → `nearest_hospital_walk_m` (normalised against 5,000 m walk cap)
    - `street_connectivity` → `network_connectivity_score`
  - Marked all three sublayers `wardSupported: true, h3Supported: true` in `mapLayerRegistry.ts`.

---

## 7. URL-State Changes

- **Query Parameter:** `geography=h3` (Metropolitan) or `geography=wards` (GBA Wards).
- **Hydration & Validation (`frontend/components/explore/ExploreWorkspace.tsx`):**
  - Initial `geographyMode` hydrates from `window.location.search` (`?geography=wards` → `"wards"`, all other/missing/invalid values default cleanly to `"h3"`).
  - Changing geography mode updates the URL via `window.history.replaceState` while preserving all existing query parameters (`ssp`, `model`, `year`, `month`, `h3`, `ward`, etc.).
  - Added a `popstate` listener so browser Back/Forward navigation restores `geographyMode` accurately.
- **Verified Deep Link:**
  - Navigating directly to `/explore?geography=wards&ssp=ssp245&year=2050&month=4` hydrated directly into GBA Wards mode with SSP2-4.5, 2041–2060, April intact.

---

## 8. Performance Considerations

- **Backend:** Exposing the three accessibility sub-metrics required **0 ms** of additional computation because `aggregate_accessibility_rows()` was already executed per ward during `_compute_urban_ward_grid_scores()`.
  - Measured in backend perf test: `/api/urban-wards/grid-scores (369 wards): first=661.5ms, warm=91.3ms, payload=317.3KB`.
- **Frontend:** All Stage 10.2 and Stage 12.1 optimisations remain intact:
  - In-place Mapbox `setData()` updates without tearing down layers on layer switches.
  - Cached canonical 4,752-cell H3 grid and 369-ward GeoJSON geometries.
  - Zero redundant API requests when switching between compatible layers within the same geography mode.

---

## 9. Files Modified

### Backend (1 file)
- [`backend/app/services/urban_ward_aggregation.py`](../backend/app/services/urban_ward_aggregation.py) — Exposed `network_connectivity_score`, `nearest_park_walk_m`, and `nearest_hospital_walk_m` on `UrbanWardGridScoreItem` from existing `aggregate_accessibility_rows()`.

### Frontend (6 modified + 1 new test file)
- [`frontend/lib/api/urbanWardsClient.ts`](../frontend/lib/api/urbanWardsClient.ts) — Added optional accessibility sub-metric fields and `park_accessibility` / `healthcare_accessibility` / `street_connectivity` support in `buildWardChoroplethGeoJson()`.
- [`frontend/components/map/mapLayerRegistry.ts`](../frontend/components/map/mapLayerRegistry.ts) — Enabled `wardSupported: true` for all 3 accessibility sublayers, added `isLayerCompatibleWithGeography()`, and removed silent `geographyMode` mutation from `selectPrimaryAnalyticalLayer()`.
- [`frontend/components/explore/ExploreWorkspace.tsx`](../frontend/components/explore/ExploreWorkspace.tsx) — Added `?geography=h3|wards` URL hydration, `replaceState` synchronisation, `popstate` listener, and decoupled layer/geography handlers.
- [`frontend/components/explore/MapLayerDock.tsx`](../frontend/components/explore/MapLayerDock.tsx) — Added Metropolitan vs. GBA Wards geography selector, Metropolitan GBA legend, `GBA Wards Only` badge on API, and explicit `"Switch to GBA Wards"` callout.
- [`frontend/components/MapboxView.tsx`](../frontend/components/MapboxView.tsx) — Added `isWardOnlyLayerInH3` safeguard and prominent emerald `isMetroReferenceOverlay` GBA Municipal Boundary across all 3 basemaps.
- [`frontend/lib/api/__tests__/stage123GeographyModes.test.ts`](../frontend/lib/api/__tests__/stage123GeographyModes.test.ts) — Added 3 Stage 12.3 unit tests (geography decoupling, `isLayerCompatibleWithGeography`, and ward accessibility sublayer choropleth mapping).
- [`frontend/lib/api/__tests__/urbanWardsClient.test.ts`](../frontend/lib/api/__tests__/urbanWardsClient.test.ts) — Updated 2 source-inspection assertions to match URL-hydrated `useState<"h3" | "wards">(` and the `Metropolitan` label.

---

## 10. Automated Test Results

### Backend Unit Tests
Command:
```powershell
python -m unittest tests.test_urban_ward_aggregation tests.test_stage102_cold_start_performance -v
```
Result: **17 / 17 PASSED** in `10.11s`.
- Verified `/api/urban-wards/grid-scores` performance and payload: `first=661.5ms`, `warm=91.3ms`, `payload=317.3KB`.
- Verified exact area-weighted corporation aggregation, valid area coverage fractions, and Stage 10.2 single-flight/cold-start invariants.

### Frontend Unit Tests
Command:
```powershell
node --test <compiled frontend/lib/**/*.test.ts>
```
Result: **61 / 61 PASSED** in `577.72ms` (including 3 new Stage 12.3 tests in `stage123GeographyModes.test.ts`).

---

## 11. Production Build Results

Command:
```powershell
npm run build
```
Result: **SUCCEEDED** (`Next.js 16.2.6 Turbopack`, compiled in `23.0s`, TypeScript check in `21.1s`, `9 / 9` routes generated, `0` errors).

---

## 12. Live Browser QA Results

Verified against the restarted Stage 12.3 FastAPI server (`http://127.0.0.1:8000`, `/ready` = `ready`) and Next.js production server (`http://localhost:3000`) using Chrome DevTools MCP (`b0dbfe23-fa3e-4118-be1f-970883c846f7`).

**Overall Result:** **11 / 11 checks PASSED** | **0 console errors** | **0 HTTP 4xx/5xx responses**.

| Check | Scenario Tested | Result |
|---|---|---|
| **1a** | Default `/explore` loads in Metropolitan View (`geography=h3`) with GBA legend (`Inside GBA: 1,043 · Outside GBA / Metro: 3,709`) | PASS |
| **1b** | CMIP6 Macro Heat Hazard renders across Metropolitan H3 grid with GBA boundary overlay | PASS |
| **1c** | Daytime Surface ΔLST (Track B) renders (`4,702 valid · 36 excluded`) in Metropolitan View without switching geography | PASS |
| **1d** | Healthcare Accessibility renders across Metropolitan H3 grid without switching geography | PASS |
| **2a** | Clicking `Adaptation Priority Index (API)` in Metropolitan View does **not** auto-switch (`geography=h3` preserved); displays `"Adaptation Priority Index is GBA Wards Only"` + `"Switch to GBA Wards"` CTA | PASS |
| **2b** | Clicking `"Switch to GBA Wards"` explicitly switches to `GBA Wards` (`geography=wards`, 369 wards, `Partial (102)`) | PASS |
| **3a** | In GBA Wards, switching to CMIP6 Macro Heat Hazard preserves `geography=wards` across 369 wards | PASS |
| **3b** | In GBA Wards, Healthcare, Park, and Street Connectivity sublayers all render on 369 wards without silently switching to Metropolitan View | PASS |
| **4a** | Prominent emerald GBA Municipal Boundary remains visible in **Satellite** and **3D Morphology** basemaps | PASS |
| **4b** | Deep link `/explore?geography=wards&ssp=ssp245&year=2050&month=4` hydrates directly into GBA Wards with scenario intact | PASS |
| **4c** | `/compare` dual synchronized maps render cleanly (`ΔTmax +2.70 °C`, `ΔTmin +3.00 °C`, `ΔPrecip -1.0 mm`) with no regressions | PASS |

---

## 13. Screenshots

Captured during live browser verification:

1. **Metropolitan View — CMIP6 Macro Heat Hazard + GBA Boundary:**  
   `C:\Users\theol\.gemini\antigravity\brain\b0dbfe23-fa3e-4118-be1f-970883c846f7\.system_generated\steps\1753\media_0.png`
2. **Metropolitan View — Daytime Surface ΔLST (Track B) + GBA Boundary:**  
   `C:\Users\theol\.gemini\antigravity\brain\b0dbfe23-fa3e-4118-be1f-970883c846f7\.system_generated\steps\1748\media_0.png`
3. **Metropolitan View — Healthcare Accessibility + GBA Boundary:**  
   `C:\Users\theol\.gemini\antigravity\brain\b0dbfe23-fa3e-4118-be1f-970883c846f7\.system_generated\steps\1760\media_0.png`
4. **GBA Municipal View — Adaptation Priority Index (369 Wards):**  
   `C:\Users\theol\.gemini\antigravity\brain\b0dbfe23-fa3e-4118-be1f-970883c846f7\.system_generated\steps\1769\media_0.png`
5. **GBA Municipal View — CMIP6 Macro Heat Hazard (369 Wards):**  
   `C:\Users\theol\.gemini\antigravity\brain\b0dbfe23-fa3e-4118-be1f-970883c846f7\.system_generated\steps\1774\media_0.png`
6. **Metropolitan View — Satellite Basemap with Prominent Emerald GBA Boundary:**  
   `C:\Users\theol\AppData\Local\Temp\chrome-devtools-mcp-e5NirS\screenshot.png`

---

## 14. Remaining Limitations

- **`/compare` Geography Scope:** The Scenario Compare workspace (`/compare`) continues to operate on the canonical 4,752-cell Metropolitan H3 CMIP6 grid and does not expose a GBA Ward geography switcher.
- **Adaptation Priority Index (API) Scope:** API remains intentionally restricted to the 369 official GBA administrative wards; extending API outside GBA would require administrative boundaries and municipal governance units that do not exist for the surrounding peri-urban H3 cells.
- **Git State:** Per instructions, no changes were committed or pushed.
