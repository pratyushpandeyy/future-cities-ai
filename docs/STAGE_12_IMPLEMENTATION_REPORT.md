# Future Cities AI — Stage 12: Implementation & Validation Report

**Status:** Complete (frontend-only implementation; zero backend, model, formula, or dataset modifications).  
**Specification Reference:** `docs/STAGE_11_RESEARCH_AND_MAP_FEASIBILITY.md`  
**Date:** December 25, 2026  

---

## 1. Summary of Completed Changes

Stage 12 transformed Future Cities AI's Explore workspace into a modular, dark-mode GIS platform with three interchangeable basemap modes, a 5-group GIS layer manager, zoom-gated 2D/3D building visualisation, an Evidence Quality & Uncertainty Strip across ward and H3 views, paint-only opacity updates, and a fix for the P2 scenario URL-sync race.

All existing FastAPI contracts, Stage 10.2 cold-start performance optimisations, Parquet deployment assets, frozen CatBoost Track A/B models, CMIP6 calculations, Stage 7 API weights, Stage 8 intervention rules, Advisor/RAG flows, and `/compare` dual-map functionality were preserved intact.

---

## 2. New Architecture & Modified Files

### New Modules
- `frontend/components/map/mapLayerRegistry.ts` — Single source of truth for the 5 GIS layer groups (`Climate`, `Vulnerability`, `Urban Morphology`, `Accessibility`, `Administrative`), epistemic classifications, provenance metadata, mutual-exclusion primary choropleth routing (`selectPrimaryAnalyticalLayer`), and height/Track B disclosures.
- `frontend/components/map/basemapManager.ts` — Manages the 3 basemap modes (`dark`, `satellite`, `3d`), Mapbox GL JS v3 `slot` (`"middle"` / `"top"`) vs. Classic `beforeId` (`firstSymbolLayerId`) layer insertion, `fill-emissive-strength` / `line-emissive-strength` legibility under Standard dusk lighting, Dark Analytical green park/vegetation & muted blue water accents, road visibility toggles, and smooth camera pitch transitions.
- `frontend/components/map/morphologyLayerManager.ts` — Manages zoom-gated 2D building footprints (`minzoom: 13.5`) and 3D building extrusions (`minzoom: 14.5`) using Mapbox's existing vector tiles (`composite` / `building` on Classic styles; `show3dObjects` on Standard).
- `frontend/components/explore/BasemapSwitcher.tsx` — Compact bottom-right 3-mode basemap switcher (`Dark`, `Satellite`, `3D`) with emerald active styling and narrow/touch viewport (`< 768px`) guard disabling 3D mode on mobile.
- `frontend/components/explore/EvidenceQualityStrip.tsx` — Reusable scientific transparency strip (`variant: "compact" | "full"`) displaying epistemic class badges, area coverage %, completeness status, sub-H3-r8 small-ward smoothing warnings, verified Stage 7.1 Monte Carlo rank sensitivity, CMIP6 3-GCM subset spread, and Track B ΔLST limitations.
- `frontend/lib/api/__tests__/stage12MapAndScenario.test.ts` — Stage 12 automated regression suite (6 test cases).

### Modified Files
- `frontend/components/MapboxView.tsx` — Added `basemapMode` and `contextOverlays` props, `styleEpoch` + `map.once("style.load", ...)` restoration pipeline, paint-only opacity `useEffect`, `maxZoom: 18.5`, stackable administrative/H3 wireframe overlays, and accessibility sublayer rendering.
- `frontend/components/explore/MapLayerDock.tsx` — Upgraded to expandable 5-group GIS layer tree with mutually exclusive primary analytical choropleths, independently toggleable contextual overlays, compact `Info` provenance popover, and green cartographic accents.
- `frontend/components/explore/ExploreWorkspace.tsx` — Added `basemapMode` and `contextOverlays` state, mounted `BasemapSwitcher`, wired `selectPrimaryAnalyticalLayer` and accessibility sublayer error handling.
- `frontend/components/explore/WardContextDrawer.tsx`, `frontend/components/explore/CellContextDrawer.tsx`, `frontend/components/neighbourhood/WardDossierView.tsx` — Integrated `<EvidenceQualityStrip />`.
- `frontend/lib/scenario/ScenarioContext.tsx` — Fixed P2 rapid multi-control URL-sync race and added `popstate` browser back/forward support.
- `frontend/lib/api/mockClient.ts`, `frontend/lib/api/liveEnvironmentClient.ts`, `frontend/lib/api/urbanWardsClient.ts`, `frontend/components/BengaluruH3Inspector.tsx` — Extended `UrbanH3LayerKey` and `joinUrbanGridWithAccessibilityScores` with `park_accessibility`, `healthcare_accessibility`, and `street_connectivity` sublayers directly from existing API fields.
- `frontend/lib/scenario/__tests__/scenarioState.test.ts` — Updated test #12 to assert the Stage 12 5-group GIS layer taxonomy while preserving all colour-ramp checks.

---

## 3. Basemap Implementation

Three interchangeable basemap modes were implemented on `mapbox-gl@^3.23.1`:

1. **Dark Analytical (`dark`, default):** `mapbox://styles/mapbox/dark-v11` with subtle green vegetation/park accents (`rgba(16, 68, 48, 0.58)`), muted blue water (`#0c2238`), muted roads, and green/emerald selection highlights.
2. **Satellite (`satellite`):** `mapbox://styles/mapbox/satellite-streets-v12` preserving aerial imagery, road labels, ward/corporation boundaries, H3 overlays, and adjustable opacity.
3. **3D Urban Morphology (`3d`):** `mapbox://styles/mapbox/standard` with `lightPreset: "dusk"`, `show3dObjects: true`, smooth `0° ↔ 45°` pitch transition, `slot: "middle"` for analytical choropleths (`fill-emissive-strength: 0.65`) and `slot: "top"` for ward labels.

**Style-Switching Restoration:** Every `map.setStyle()` call registers a single `map.once("style.load", ...)` handler (cleaned up on unmount/rapid switches) that re-applies basemap enhancements, morphology layers, and increments `styleEpoch`, cleanly re-hydrating all custom sources, layers, selection highlights, and hover/click listeners from in-memory React state with **zero backend API refetches** and **zero duplicate event handlers**.

---

## 4. Layer Manager Implementation

`MapLayerDock.tsx` implements a compact, scrollable 5-group GIS tree:
- **Climate:** CMIP6 Heat Hazard, Daytime Surface Temperature (Track B ΔLST), Historical Heat Patterns *(marked `Planned` — Stage 13 VIIRS)*.
- **Vulnerability:** Adaptation Priority Index (API — ward-only), Composite Thermal Vulnerability, Surface Heat Sensitivity, Green & Blue Cooling, Population Exposure (2020).
- **Urban Morphology:** Building Footprints (`z13.5–z18.5`), Building Heights / 3D Buildings (`z14.5–z18.5`), Street Network (`z10–z18.5`), Built-up Density & Land Cover *(marked `In Drawer`)*.
- **Accessibility:** Overall Accessibility, Park Accessibility (H3 r8, 2,000 m cap), Healthcare Accessibility (H3 r8, 5,000 m cap), Street Connectivity (H3 r8).
- **Administrative:** GBA Boundary, Corporation Boundaries, Ward Boundaries (stackable even in H3 mode), H3 Grid (r8 wireframe).

**Mutual Exclusion & Composability:** Selecting any primary analytical layer replaces the active filled choropleth (preventing two continuous colour ramps from stacking), while contextual overlays remain independently toggleable via checkboxes. Selecting an H3-only accessibility sublayer from Ward mode or selecting ward-only API from H3 mode transitions geography mode cleanly via `selectPrimaryAnalyticalLayer()`.

---

## 5. Building Visualisation & Height Provenance

- Uses Mapbox's built-in vector tiles exclusively (`composite` / `building` on Classic styles; native `show3dObjects` on Standard) — zero raw GeoJSON downloads.
- **Progressive Zoom Thresholds:** City scale (`z < 13.5`) renders boundaries/choropleths only; neighbourhood scale (`z ≥ 13.5`) fades in subtle 2D building footprint outlines; block/street scale (`z ≥ 14.5`, desktop only) enables 3D extrusions with smooth height interpolation (`14.5 → 15.2`).
- **Explicit Provenance Disclosure:** Displayed in the `Info` popover whenever 3D buildings are active: *"3D building heights combine mapped and inferred/default building data. They are indicative visual context, not a verified LiDAR building-height survey."*

---

## 6. Scientific Transparency & Uncertainty Verification

- **Stage 7.1 Sensitivity Artifact Verification:** Inspected `backend/data/deployment/bengaluru_adaptation_priority/bengaluru_gba_adaptation_sensitivity_v1.json` directly:
  - Both `monte_carlo_uniform` (`Dirichlet(1,1,1,1)`, 5,000 runs, seed 42) and `monte_carlo_constrained` (`Dirichlet(10,10,10,10)`, 5,000 runs, seed 142) are present and complete across all 369 wards (e.g., `central_033`: uniform P10–P90 `#101–#167`, `sensitive`; constrained P10–P90 `#107–#122`, `high`).
  - As established in Stage 7.1, the static `level1_predefined_stability.heat_focused.top20_jaccard` (`0.8261`) in the JSON is **not** consumed by the live API (which dynamically computes fixed-k Jaccard `0.9048`). Per-ward Monte Carlo intervals are therefore verified and displayed in `EvidenceQualityStrip` strictly labeled **"Weight-sensitivity rank interval across 5,000 Dirichlet weight draws"** (never "confidence interval").
- **CMIP6 3-GCM Spread:** Surfaces median + `[min–max °C]` across the 3-GCM subset with explicit note that it reflects the 3-GCM subset rather than the full CMIP6 model universe.
- **Track B Limitations:** Surfaces daytime (~10:30 AM) Landsat surface-skin anomaly, non-equivalence to 2m air temperature/UTCI, and combined 2025 deployment reference `R² ≈ 0.20` inside the compact `Info` popover and `EvidenceQualityStrip`.

---

## 7. Scenario URL-Sync Fix (P2)

- **Root Cause:** In `ScenarioContext.tsx`, Effect 1 depended on `scenario` while Effect 2 updated the URL via `window.history.replaceState(...)` (which does not update Next.js's `useSearchParams()`). Rapid consecutive scenario clicks caused Effect 1 to see a mismatch between stale `searchParams` and `lastAppliedQueryRef`, reverting the user's selection.
- **Fix:** Decoupled `lastHydratedSearchParamsRef` from `replaceState`, removed `scenario` from Effect 1's dependency array (`[searchParams, onHydrateFromUrl]`), and added a `popstate` listener for browser back/forward navigation. Verified both in unit tests and live browser QA.

---

## 8. Performance Optimisations

- **Paint-Only Opacity:** Separated opacity updates into a dedicated `useEffect([urbanH3Opacity, styleEpoch])` calling only `map.setPaintProperty(...)` — zero `source.setData()` re-serialization on 4,752 H3 cells or 369 wards when dragging the slider.
- **Zero Refetches on Style Switch:** Verified zero backend HTTP calls across 6 consecutive basemap switches (`Dark → Satellite → 3D → Dark × 2`).
- **Mobile 3D Guard:** 3D morphology is disabled on viewports `< 768px` to protect mobile GPU/WebGL stability.
- **Backend Stage 10.2 Untouched:** Zero backend files modified.

---

## 9. Automated Tests & Production Build Results

- **Frontend Unit Tests:** Compiled `frontend/lib/**/*.test.ts` and ran `node --test` → **55/55 passed in 628.98 ms** (49 existing + 6 new Stage 12 tests).
- **Production Next.js Build:** `npm run build` (`Next.js 16.2.6 Turbopack`) → **Succeeded** (`Compiled in 12.1s`, `TypeScript in 12.7s`, `9/9 static routes prerendered`, 0 errors).

---

## 10. Live Browser QA Results

Executed against live Next.js production server (`http://localhost:3000`) + FastAPI (`http://127.0.0.1:8000`) at desktop `1440×900` and mobile `390×844`:

- **All 15/15 checks PASSED** with **0 console errors** and **0 HTTP 4xx/5xx responses**.
- Verified: Dark Analytical default, 5-group GIS Layer Dock, GBA Wards → Central → API → `WardContextDrawer` + `EvidenceQualityStrip`, Satellite overlay legibility & hover tooltips, 3D Morphology at `z16.13 / 45° pitch` + height provenance disclosure, repeated `Dark → Satellite → 3D → Dark` (×2) with zero backend refetches & zero duplicate listeners, smooth opacity adjustment, H3 `Park Accessibility` sublayer + `CellContextDrawer` + `EvidenceQualityStrip`, rapid `SSP1-2.6 → 2041–2060` URL-sync persistence, dual-map `/compare`, full `WardDossierView` (`/neighbourhood?ward=central_033`), and mobile `390×844` layout with guarded 3D button.
- **Screenshots Captured (Browser Session Artifacts):**
  - Dark Analytical: `C:\Users\theol\.gemini\antigravity\brain\b0dbfe23-fa3e-4118-be1f-970883c846f7\.system_generated\steps\1348\media_0.png`
  - Satellite: `C:\Users\theol\AppData\Local\Temp\chrome-devtools-mcp-Ub4DfH\screenshot.png`
  - 3D Morphology + Info Popover: `C:\Users\theol\.gemini\antigravity\brain\b0dbfe23-fa3e-4118-be1f-970883c846f7\.system_generated\steps\1371\media_0.png`

---

## 11. Remaining Limitations & Deferred Items

- **Deferred Scientific Layers (Per Stage 11):** Historical Day/Night Heat Patterns (VIIRS `VNP21A1D/N` at 1 km / corporation scale) and Google Open Buildings 2.5D Temporal (4m, 2016–2023) vertical-morphology analytics remain deferred to Stage 13+.
- **Building-Level Interaction:** Mapbox Standard 3D buildings provide visual physical context and zoom-gated extrusions, but do not expose verified per-building height provenance or custom attribute panels (intentionally omitted to avoid fabricating attributes).
- **Accessibility Sublayers in Ward Mode:** Park, Healthcare, and Street Connectivity choropleths operate at H3 r8 resolution (auto-switching to H3 mode when selected); ward-level detail drawers continue to display all 4 sub-metrics per selected ward.
- **Minor Visual Polish Note:** At `1440×900` with `WardContextDrawer` open, `BasemapSwitcher` sits flush near the drawer's left edge (fully clickable; `sm:right-[408px]` would add a few extra pixels of margin if desired later).
- **Git State:** No changes have been committed or pushed.

---

## 12. Recommended Next Steps

1. Review the live application across all three basemap modes and commit/push the Stages 10–12 milestones once approved.
2. When ready for **Stage 13 (Scientific Expansion)**, start with offline **VIIRS `VNP21A1D/N`** daytime vs. nighttime diurnal SUHI analysis at explicit 1 km / corporation scale, followed by **Google Open Buildings 2.5D Temporal (2023, 4m)** descriptive height analytics.
