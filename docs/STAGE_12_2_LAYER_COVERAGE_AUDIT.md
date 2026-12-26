# Future Cities AI — Stage 12.2: Geographical Layer Coverage Audit

**Status:** Strictly read-only data, API, and frontend rendering audit (no code, datasets, models, or APIs modified).  
**Date:** December 26, 2026  

---

## 1. Executive Summary & Direct Answer to the Observed Discrepancy

The apparent geographical footprint mismatch across the three screenshots is **not a data-coverage gap** in CMIP6 or Track B LST, and **not accidental frontend clipping**. It is caused entirely by the difference between the application's two **geography modes**:

1. **`GBA Wards` mode (`geographyMode === "wards"`):** Intentionally renders **only the 369 official Greater Bengaluru Authority (GBA) municipal wards** (`717.21 km²`, intersecting **1,043** H3 r8 cells) using `GET /api/urban-wards/grid-scores` and `bengaluru_gba_369_wards_v1.geojson`.
2. **`H3 Cells` mode (`geographyMode === "h3"`):** Renders the **full 4,752-cell canonical Bengaluru metropolitan H3 r8 grid** (`~3,502 km²`, bounding box `12.6938°N–13.2928°N`, `77.2409°E–77.9081°E`, comprising **1,043 cells intersecting GBA** + **3,709 cells outside GBA**).

In Screenshots 1 and 2, `GBA Wards` mode was active, so `CMIP6 Heat Hazard` and `Daytime Surface Temperature (ΔLST)` rendered strictly on the 369 GBA ward polygons. In Screenshot 3, selecting `Healthcare Accessibility` (which is configured as H3-r8-only: `wardSupported: false, h3Supported: true` in `frontend/components/map/mapLayerRegistry.ts`) automatically switched `ExploreWorkspace.tsx` from `GBA Wards` to `H3 Cells` via `selectPrimaryAnalyticalLayer()`, revealing the full 4,752-cell wider metropolitan H3 grid.

**Crucially:** Both **CMIP6 Heat Hazard (`4,752 / 4,752` valid cells)** and **Track B Daytime ΔLST (`4,702 / 4,752` valid terrestrial cells)** have full valid coverage across the **exact same wider 4,752-cell metropolitan H3 grid** (including **3,709** and **3,669** valid cells outside GBA, respectively). Switching to `H3 Cells` mode immediately displays them across the wider Bengaluru footprint.

---

## 2. Verified Layer Coverage Matrix (All 14 Layers)

All counts below were measured directly from the packaged Parquet deployment assets (`backend/data/deployment/*`) and live Python service calls (`get_urban_grid`, `get_urban_vulnerability_grid_scores`, `get_urban_accessibility_grid_scores`, `get_urban_ward_grid_scores`, `get_adaptation_priority_wards`) using reference scenario `SSP2-4.5, 2050, Month 4`.

| # | Layer | H3 records | Valid H3 records | Outside GBA available? | Ward records | Actual limitation |
|---|---|---:|---:|---|---:|---|
| 1 | **CMIP6 Heat Hazard** | 4,752 | 4,752 (1,043 in / 3,709 out) | **Yes** (3,709 valid H3 cells) | 369 / 369 valid | Native WorldClim resolution is 2.5 arc-min (~4.5 km, 197 pixels); restricted to GBA only when `GBA Wards` mode is active. |
| 2 | **Daytime Surface Temperature (Track B ΔLST)** | 4,738 in Parquet (4,752 grid) | 4,702 (1,033 in / 3,669 out) | **Yes** (3,669 valid H3 cells) | 369 / 369 valid (350 complete, 19 partial) | 36 water-heavy cells (`water_fraction >= 0.20`) excluded by model eligibility rule + 14 peripheral canonical cells absent from static LST Parquet (`50` total unavailable on 4,752 grid). Restricted to GBA only in `GBA Wards` mode. |
| 3 | **Adaptation Priority Index (API)** | N/A (ward-only) | N/A (ward-only) | **No** (defined for 369 GBA wards only) | 369 / 369 eligible (267 complete, 102 partial) | Intentionally ward-level only (`h3Supported: false` in `mapLayerRegistry.ts`); Monte Carlo sensitivity & rankings are defined over the 369 GBA wards. |
| 4 | **Composite Thermal Vulnerability** | 4,752 | 4,752 (1,043 in / 3,709 out) | **Yes** (3,709 valid H3 cells) | 369 / 369 valid | Excludes OSM walking network in compact grid-scores mode (`network_included=False`). Restricted to GBA only in `GBA Wards` mode. |
| 5 | **Surface Heat Sensitivity** | 4,752 | 4,752 (1,043 in / 3,709 out) | **Yes** (3,709 valid H3 cells) | 369 / 369 valid | Derived from ESA WorldCover 2021 (10m). Restricted to GBA only in `GBA Wards` mode. |
| 6 | **Green & Blue Cooling** | 4,752 | 4,752 (1,043 in / 3,709 out) | **Yes** (3,709 valid H3 cells) | 369 / 369 valid | Land-cover-only weights (`0.67/0.16/0.17`) in full-grid mode (`network_included=False`). Restricted to GBA only in `GBA Wards` mode. |
| 7 | **Population Exposure (2020)** | 4,752 | 4,751 (1,043 in / 3,708 out) | **Yes** (3,708 valid H3 cells) | 369 / 369 valid | 1 peripheral cell outside GBA has null WorldPop 2020 density (explicitly preserved as unavailable, never coerced to `0.0`). Restricted to GBA only in `GBA Wards` mode. |
| 8 | **Overall Accessibility** | 4,752 | 4,507 (1,003 in / 3,504 out; 4,473 complete 3/3 + 34 partial 2/3) | **Yes** (3,504 valid H3 cells) | 369 / 369 valid (267 complete, 102 partial, 0 unavail) | 245 H3 cells unavailable (disconnected/unmapped pedestrian network). Restricted to GBA only in `GBA Wards` mode. |
| 9 | **Park Accessibility** | 4,752 | 4,505 (1,001 in / 3,504 out) | **Yes** (3,504 valid H3 cells) | Detail API only (not in `/grid-scores`) | 247 H3 cells unreachable/unmapped. `wardSupported: false` in `mapLayerRegistry.ts`, so selecting it switches to `H3 Cells` mode (wider footprint). |
| 10 | **Healthcare Accessibility** | 4,752 | 4,482 (987 in / 3,495 out) | **Yes** (3,495 valid H3 cells) | Detail API only (not in `/grid-scores`) | 270 H3 cells unreachable/unmapped. `wardSupported: false` in `mapLayerRegistry.ts`, so selecting it switches to `H3 Cells` mode (wider footprint). |
| 11 | **Street Connectivity** | 4,752 | 4,637 (1,041 in / 3,596 out) | **Yes** (3,596 valid H3 cells) | Detail API only (not in `/grid-scores`) | 115 H3 cells unmapped. `wardSupported: false` in `mapLayerRegistry.ts`, so selecting it switches to `H3 Cells` mode (wider footprint). |
| 12 | **Street Network (Contextual Overlay)** | N/A (Mapbox vector tiles) | Global Mapbox vector tiles (unbounded) | **Yes** (global basemap) | N/A (basemap toggle) | Toggles Mapbox basemap road layers (`dark-v11` / `satellite-streets-v12`) or road labels (`standard`); never clipped to GBA or loaded from the OSM pedestrian graph. |
| 13 | **Building Footprints (Contextual Overlay)** | N/A (Mapbox vector tiles) | Global Mapbox vector tiles (`z13.5+`) | **Yes** (global basemap) | N/A (basemap toggle) | Renders Mapbox `composite`/`building` vector tiles at `z ≥ 13.5` (and 3D at `z ≥ 14.5`); never clipped to GBA. *(Separate 2D MS Buildings metrics exist in `bengaluru_static_h3_r8_v1.parquet` for 4,738 H3 cells as drawer context only.)* |
| 14 | **Land Cover** | 4,752 (`static_env`) / 4,738 (`lst`) | 4,752 (`static_env`) / 4,738 (`lst`) | **Yes** (3,709 in `static_env` / 3,695 in `lst`) | 369 / 369 in ward detail (`tree`/`built_up`/`water_fraction`) | Currently surfaced in Ward/Cell drawers (`In Drawer` status in `GIS_FUTURE_LAYERS`); no dedicated standalone map choropleth layer yet. |

---

## 3. Detailed Layer-by-Layer Architecture & Endpoint Audit

### Canonical Analytical Grids
- **Canonical Bengaluru H3 r8 Grid (`backend/app/services/urban_grid.py`):** `4,752` cells covering the wider Bengaluru metropolitan/urban district GeoJSON (`boundary_name="Bengaluru Urban / Bangalore"`, `source="real_geojson"`, ~3,502 km²).
- **GBA 369-Ward Crosswalk (`backend/data/deployment/bengaluru_gba_wards/bengaluru_gba_wards_r8_crosswalk_v1.parquet`):** Exact EPSG:32643 intersection of 369 official GBA wards (717.21 km²) with the canonical H3 r8 grid (`2,969` ward–H3 overlap pairs). Exactly **1,043** H3 r8 cells intersect GBA; **3,709** canonical H3 r8 cells lie outside GBA municipal limits (e.g., Electronic City, outer Devanahalli/Yelahanka peri-urban corridors, Anekal, Hoskote border).

### Endpoint & Mode Routing (H3 Mode vs. GBA Wards Mode)
| Layer(s) | Endpoint in `H3 Cells` Mode | Endpoint in `GBA Wards` Mode | Frontend Clipping? |
|---|---|---|---|
| **CMIP6 Heat Hazard** | `GET /api/urban-climate?limit=5000` (`bengaluru_h3_r8_worldclim_crosswalk.parquet`, 4,752 cells) | `GET /api/urban-wards/grid-scores` (aggregates 1,043 GBA-intersecting cells onto 369 wards) | **No** — mode-driven geometry |
| **Track B ΔLST** | `GET /api/urban-lst/predictions?limit=5000` (`bengaluru_static_h3_r8_v1.parquet`, 4,702 valid / 4,752 grid) | `GET /api/urban-wards/grid-scores` (aggregates onto 369 wards) | **No** — mode-driven geometry |
| **Composite, Sensitivity, Green Cooling, Pop Exposure** | `GET /api/urban-vulnerability/grid-scores?limit=5000` (`bengaluru_static_env_h3_r8_v1.parquet`, 4,752 cells) | `GET /api/urban-wards/grid-scores` (aggregates onto 369 wards) | **No** — mode-driven geometry |
| **Overall Accessibility** | `GET /api/urban-accessibility/grid-scores?limit=5000` (4,507 valid / 4,752 cells) | `GET /api/urban-wards/grid-scores` (aggregates onto 369 wards) | **No** — mode-driven geometry |
| **Park / Healthcare / Street Connectivity Sublayers** | `GET /api/urban-accessibility/grid-scores?limit=5000` (`joinUrbanGridWithAccessibilityScores(..., sublayer)` in `liveEnvironmentClient.ts`) | **Auto-switches to `H3 Cells` mode** (`selectPrimaryAnalyticalLayer` in `mapLayerRegistry.ts`) because `/api/urban-wards/grid-scores` omits the 3 sub-metrics (they exist only in `/api/urban-wards/{ward_uid}` detail) | **No** — triggers mode switch to H3 |
| **Adaptation Priority Index (API)** | **Auto-switches to `GBA Wards` mode** (`h3Supported: false`) | `GET /api/adaptation-priority/wards` (369 wards) | **No** — ward-only index |
| **Street Network & Building Footprints** | Mapbox native vector tiles (`basemapManager.ts`, `morphologyLayerManager.ts`) | Same Mapbox native vector tiles | **No** — global basemap |

---

## 4. Direct Answers to the 7 Investigation Questions

1. **Why do accessibility layers appear beyond GBA while CMIP6 and LST appear restricted to GBA in the screenshots?**  
   Because Screenshots 1 & 2 were captured in **`GBA Wards` mode** (which draws only the 369 GBA ward polygons), whereas Screenshot 3 was captured in **`H3 Cells` mode** (which draws the full 4,752-cell metropolitan H3 grid). Furthermore, clicking `Park Accessibility`, `Healthcare Accessibility`, or `Street Connectivity` while in `GBA Wards` mode automatically switches the map to `H3 Cells` mode via `selectPrimaryAnalyticalLayer()` (`mapLayerRegistry.ts:435–450`), which visually expands the coloured footprint from 717 km² (GBA) to ~3,502 km² (canonical H3 grid).
2. **Does CMIP6 data actually exist for the wider H3 grid?**  
   **Yes.** `bengaluru_h3_r8_worldclim_crosswalk.parquet` covers all **4,752 / 4,752** canonical H3 r8 cells (`1,043` inside GBA + **`3,709` outside GBA**) with zero missing cells across all 4 SSPs, 3 GCMs, 4 periods, and 12 months.
3. **Does valid Track B LST data exist outside GBA?**  
   **Yes.** `bengaluru_static_h3_r8_v1.parquet` produces **4,702** valid terrestrial Track B ΔLST predictions: **1,033** inside GBA and **3,669** outside GBA (with `36` water-heavy cells and `14` edge cells explicitly marked unavailable).
4. **Is the limitation in data coverage, API response, frontend selection or rendering?**  
   It is **frontend geography-mode selection (`GBA Wards` vs. `H3 Cells`) + API schema scope for the 3 accessibility sublayers**. Specifically:
   - All 7 primary H3 layers already have full 4,752-cell API responses and full 4,752-cell rendering in `H3 Cells` mode.
   - The 3 accessibility sublayers (`park_accessibility`, `healthcare_accessibility`, `street_connectivity`) are not included in the compact `UrbanWardGridScoreItem` schema returned by `/api/urban-wards/grid-scores` (though they ARE computed in `/api/urban-wards/{ward_uid}` detail), so `mapLayerRegistry.ts` marks them `wardSupported: false` and switches to `H3 Cells` mode when selected.
5. **Are there layers that have broader H3 data but are accidentally clipped by the frontend?**  
   **No.** `MapboxView.tsx` never clips H3 data to GBA; in `H3 Cells` mode it renders all 4,752 canonical cells returned by `/api/urban-grid`.
6. **Does selecting GBA Wards intentionally restrict all analytical layers to GBA?**  
   **Yes — by design.** `GBA Wards` mode aggregates H3 r8 data strictly onto the 369 official GBA administrative wards using exact EPSG:32643 intersection areas (`urban_ward_aggregation.py`), because areas outside GBA do not have official GBA ward boundaries.
7. **Is there any valid scientific basis for displaying each layer outside GBA?**  
   - **Valid outside GBA (H3 r8 metropolitan context):** **CMIP6 Heat Hazard**, **Track B Daytime ΔLST**, **Composite Thermal Vulnerability**, **Surface Heat Sensitivity**, **Green & Blue Cooling**, **Population Exposure (2020)**, and **Accessibility** (Overall, Park, Healthcare, Connectivity) are all genuinely computed from real raster/vector data across the 4,752-cell Bengaluru metropolitan district (covering major urban growth corridors outside GBA such as Electronic City, Jigani, Sarjapur, and peri-urban Yelahanka/Devanahalli). Displaying them in `H3 Cells` mode is scientifically valid provided the map clearly shows the GBA boundary so users distinguish municipal GBA territory from peri-urban Bengaluru.
   - **NOT valid outside GBA:** **Adaptation Priority Index (API)** and **GBA Ward rankings** are strictly municipal-governance constructs defined over the 369 official GBA wards and should remain restricted to GBA.
   - **UX Recommendation (for a future stage, not implemented here):** To avoid user confusion when switching between `GBA Wards` and H3-only accessibility sublayers, either (a) add `nearest_park_walk_m`, `nearest_hospital_walk_m`, and `network_connectivity_score` to `/api/urban-wards/grid-scores` so all 3 accessibility sublayers also work inside `GBA Wards` mode, or (b) display a clear toast/indicator whenever selecting an H3-only sublayer switches the map from `GBA Wards` to `H3 Cells` metropolitan view.
