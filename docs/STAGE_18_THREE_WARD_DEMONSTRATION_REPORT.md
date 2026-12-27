# Stage 18 — Three-Ward Product Demonstration Report

**Project:** Future Cities AI (Bengaluru Urban Climate Intelligence Pilot)  
**Stage:** 18 — Evidence-Based Three-Ward Product Demonstration  
**Wards Demonstrated:** `central_033` (Dharmaraya Swamy Temple Ward), `west_050` (Sadashiva Nagara), `east_010` (Basavanapura)  
**Status:** Complete & Verified  

---

## 1. Existing Components Reused vs. New Additions

### Reused Without Duplication
- **Backend services:** Stage 6C `get_urban_ward_detail`, Stage 7 `get_adaptation_priority_ward_detail` (formulas untouched), Stage 12.7 `get_ward_interventions` (rules untouched), Stage 13 `get_historical_heat_ward_detail`, Stage 14.3 `summarize_facilities_in_area`, Stage 15 `get_ward_attribute_profile`, Stage 16 `get_spatial_autocorrelation_summary`.
- **Frontend infrastructure:** Existing `/compare` route (`CompareWorkspace.tsx`), `ScenarioContext`, `fetchUrbanWardBoundaries()` (authoritative Nov 2025 GBA 369-ward boundaries), and `/neighbourhood?ward=<uid>` Ward Dossiers.

### Focused New Additions
- **Backend orchestrator & endpoint:** `build_three_ward_demonstration()` in [adaptation_decision_intelligence.py](file:///c:/Users/theol/future-cities-ai/backend/app/services/adaptation_decision_intelligence.py) and `GET /api/adaptation-decision/demonstration` in [adaptation_decision.py](file:///c:/Users/theol/future-cities-ai/backend/app/api/routes/adaptation_decision.py).
- **Frontend showcase:** `fetchThreeWardDemonstration()` in [adaptationDecisionClient.ts](file:///c:/Users/theol/future-cities-ai/frontend/lib/api/adaptationDecisionClient.ts), [ThreeWardShowcasePanel.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/compare/ThreeWardShowcasePanel.tsx) mounted as the `3-Ward Showcase` mode (`?mode=showcase`) in [CompareWorkspace.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/compare/CompareWorkspace.tsx), and a `"3-Ward Product Demo"` entry point button on [page.tsx](file:///c:/Users/theol/future-cities-ai/frontend/app/page.tsx).

---

## 2. Canonical Three-Ward Evidence Matrix (Phase A Audit — `SSP2-4.5 · 2050 · Apr`)

All values retrieved directly from live backend APIs — zero manual overrides or synthetic values:

| Category | Attribute | Dharmaraya Swamy Temple (`central_033`) | Sadashiva Nagara (`west_050`) | Basavanapura (`east_010`) | Unit | Source & Vintage |
|---|---|---:|---:|---:|---|---|
| Geography | Ward Area / H3 Cells | `0.76 km²` (6) | `4.97 km²` (14) | `3.94 km²` (13) | km² | GBA Nov 2025 Delimitation |
| Urban Form | OSM Building Footprint Coverage | **37.9%** | 17.2% | 18.1% | `%` | OSM 2024–2025 (distinct from built-up) |
| Urban Form | ESA WorldCover Built-Up Cover | **85.2%** | 40.9% | 63.1% | `%` | ESA WorldCover v200 (2021, 10 m) |
| Urban Form | Road-Length Density | **33.7** | 19.9 | 22.9 | `km/km²` | OSM Road Network 2024–2025 |
| Urban Form | Street Intersection Density | **422.1** | 160.2 | 212.7 | `nodes/km²` | OSM Road Network 2024–2025 |
| Natural Env | Tree Cover | 14.3% | **53.9%** | **9.3%** | `%` | ESA WorldCover v200 (2021, 10 m) |
| Natural Env | Surface Water Cover | 0.03% | 1.77% | **6.16%** | `%` | ESA WorldCover v200 (2021, 10 m) |
| Natural Env | Bare / Sparse Land | 0.13% | 0.80% | **2.64%** | `%` | ESA WorldCover v200 (2021, 10 m) |
| Natural Env | Cropland | 0.13% | 0.59% | **10.42%** | `%` | ESA WorldCover v200 (2021, 10 m) |
| Terrain/Pop | Mean Elevation / Slope | `904 m` / `2.7°` | **`936 m`** / `3.3°` | `875 m` / `1.5°` | m / ° | Copernicus DEM GLO-30 |
| Terrain/Pop | WorldPop Population Density | **60,820** | 27,760 | **494** | `people/km²` | WorldPop 2020 baseline (linear) |
| Thermal | Landsat Track B Daytime ΔLST | `-3.10 °C` (100% cov) | **`-5.09 °C`** (100% cov) | **`-1.54 °C`** (87% cov, partial) | `°C (ΔLST)` | Frozen Track B (~10:30 AM, scene-relative) |
| Thermal | VIIRS Daytime LST Median | **`38.15 °C`** | **`34.09 °C`** | `36.33 °C` | `°C` | NASA VNP21A2.002 (2021–2025, ~1:30 PM) |
| Thermal | VIIRS Pre-Monsoon Daytime LST | **`42.06 °C`** | `38.09 °C` | `41.47 °C` | `°C` | NASA VNP21A2.002 (Mar–May) |
| Thermal | VIIRS Nighttime LST Median | **`21.38 °C`** | **`20.69 °C`** | `21.28 °C` | `°C` | NASA VNP21A2.002 (2021–2025, ~1:30 AM) |
| Thermal | VIIRS Day–Night Surface Range | `16.77 °C` | `13.39 °C` | `15.05 °C` | `°C` | NASA VNP21A2.002 |
| Spatial Heat | Anselin LISA (Day / Night) | `NS` / `NS` | **`LL` (q=0.027)** / `NS` | `NS` / `NS` | Cluster | Stage 16 Queen Contiguity (499 perms) |
| Priority | Adaptation Priority Index (API) | **`69.35 / 100`** (`69.3` at 1dp, `#112/369`) | `56.92 / 100` (`56.9` at 1dp, `#327/369`) | `58.03 / 100` (`58.0` at 1dp, `#312/369`) | `0–100` | Stage 7 Equal-Weight (H/E/S/A) |
| Priority | H / E / S / A Dimensions | `56.4 / 100.0 / 72.6 / 48.5` | `55.8 / 95.1 / 36.0 / 40.8*` | `56.4 / 57.1 / 60.6 / 58.0*` | `0–100` | *Partial A due to accessibility |
| Access | Walking Accessibility Score | **`91.0 / 100`** (complete) | `71.6 / 100` (partial, 85%) | **`68.0 / 100`** (partial, 97%) | `0–100` | Stage 3 NetworkX Pedestrian Graph |
| Access | Nearest Park / Hospital (Walk) | `185 m` / `324 m` | `514 m` / `763 m` | **`1,247 m`** / **`988 m`** | `m` | Stage 3 OSM Walking Network |
| Access | Parks / Healthcare Inside Ward | `9` / `4` | `57` / `15` | `2` / `6` | count | Stage 14.3 Polygon Containment |
| Screening | Leading Stage 12.7 Intervention | **Shaded Pedestrian Corridors** (`82.1`, Strong) | **Community Cooling Centres** (`47.4`, Potential) | **Blue-Green Corridors & Lake Restoration** (`68.3`, Strong) | `0–100` | Stage 12.7 Rule-Based Screening |

---

## 3. Key Comparative Findings ("Why These Neighbourhoods Differ")

1. **Three Distinct Urban Archetypes Yield Three Distinct Adaptation Hypotheses:**
   - **Dharmaraya Swamy Temple Ward (`central_033`)** is a hyper-dense historic core (`85.2%` built-up, `37.9%` building footprints, `60,820 people/km²` 2020 baseline) with the warmest VIIRS daytime (`38.15 °C`) and nighttime (`21.38 °C`) surface temperatures and highest API (`69.35/100`, displayed as `69.3/100` at 1dp), yet *excellent* street-network walking access (`185 m` to park). Screening prioritizes **street-level shade corridors (`82.1`) and passive building cooling (`78.2`)**.
   - **Sadashiva Nagara (`west_050`)** has `53.9%` tree cover and `936 m` elevation, recording the coolest temperatures across all three thermal indicators (`34.09 °C` VIIRS day, `20.69 °C` VIIRS night, `-5.09 °C` Track B) and forming a statistically significant **LISA daytime cool cluster (`LL`, $q = 0.027$)**. Despite high exposure (`95.1`), low heat sensitivity (`36.0`) and strong green cooling (`46.9`) place it at `#327/369` with **zero `Strong candidate` structural heat interventions** — only seasonal preparedness (`47.4`, Potential).
   - **Basavanapura (`east_010`)** is an eastern peri-urban ward with the lowest tree cover (`9.3%`), highest surface water (`6.16%`), highest cropland (`10.4%`), and longest walking distances (`1,247 m` to park; only 2 parks inside ward). Screening uniquely elevates **Blue-Green Corridors & Lake Buffer Restoration (`68.3`, Strong)** alongside **Urban Tree Planting (`61.1`)** and **Neighbourhood Parks (`58.6`)**.
2. **Where Datasets Disagree (Transparently Disclosed):**
   - **VIIRS Daytime LST (~1:30 PM, absolute)** shows `central_033` (`38.15 °C`) warmer than `east_010` (`36.33 °C`), while **Landsat Track B ΔLST (~10:30 AM, scene-relative)** is warmer in `east_010` (`-1.54 °C`) than `central_033` (`-3.10 °C`) due to overpass timing, native resolution (~100 m vs. ~927 m), and scene-relative anomaly framing.
   - **ESA WorldCover built-up (`63.1%` in `east_010`)** vs. **OSM building footprints (`18.1%`)**: ESA WorldCover built-up fraction is a satellite land-cover classification, whereas OSM building footprint coverage measures mapped building polygons; they differ in definitions, spatial characteristics, and mapping completeness.

---

## 4. Missing / Partial Evidence & Scientific Qualifications

- **Partial Coverage Preserved (Never Coerced to Zero):**
  - `west_050`: Accessibility is `partial` (`85.3%` coverage; 12 complete, 1 partial, 1 unavailable H3 cell).
  - `east_010`: Landsat Track B ΔLST is `partial` (`86.9%` coverage due to excluded water-heavy cells) and Accessibility is `partial` (`97.3%` coverage; 1 unavailable H3 cell).
- **All 10 Scientific Qualifications** are surfaced directly in the API response and UI (scene-relative Landsat vs. absolute VIIRS skin temperature vs. 2m air/UTCI; regional ~4.5 km CMIP6; WorldCover vs. OSM footprints; WorldPop 2020 baseline; non-causal LISA/correlations; screening suitability ≠ validated cooling/cost/feasibility; walking network vs. straight-line proximity).

---

## 5. Tests, Build & Live Browser QA Results

- **Focused Stage 17–18 Backend Suite (`tests.test_stage17_adaptation_decision`):** **5 / 5 passed** (`16.51s`), including `test_stage18_three_ward_demonstration_endpoint_and_integrity` (`GET /api/adaptation-decision/demonstration?year=2050&scenario=ssp245&month=4` HTTP `200`).
- **Broader Stages 3–18 Backend Regression Suite (13 modules, 89 tests):** **85 passed**, **3 skipped** (live PostGIS tests skipped inside sandbox without external PostgreSQL access), **1 pre-existing Stage 8 legacy failure** (`test_intervention_intelligence.py:86`, superseded by Stage 12.7 differentiated rules; `test_stage127_interventions_and_aq` passed 100%). All 12 current Stages 3–18 modules passed.
- **Frontend Unit & Integration Suite:** **94 / 94 passed** (`905 ms`, including Stage 18 showcase integration tests).
- **Next.js Production Build (`npm run build`):** **PASSED** (exit code `0`, all 9 routes compiled, type-checked, and prerendered).
- **Live Browser QA (`http://localhost:3000/` → `http://localhost:3000/compare?mode=showcase`):** **PASS** across all 6 checks — **0 console errors**, **0 failed HTTP requests** (`120/120` HTTP `200`/`204`/`304`), zero horizontal overflow (`scrollWidth: 1914 <= innerWidth: 1920`), verified Home CTA link, interactive 369-ward SVG map with 4-metric switcher and polygon selection updating Dossier links, all 5 comparison sections, `"Why These Neighbourhoods Differ"`, `"What This Means for Adaptation Planning"`, expandable 51-row Evidence Provenance Matrix, all 10 Scientific Qualifications, and regression switches to `GBA Ward Comparison` and `CMIP6 Scenarios`.
  - [01_stage18_hero_and_map.png](file:///C:/Users/theol/.gemini/antigravity/brain/d3b8f02d-8fdd-45a3-92cf-2659632a124c/qa_screenshots_stage18/01_stage18_hero_and_map.png)
  - [02_stage18_sections_1_to_4.png](file:///C:/Users/theol/.gemini/antigravity/brain/d3b8f02d-8fdd-45a3-92cf-2659632a124c/qa_screenshots_stage18/02_stage18_sections_1_to_4.png)
  - [03_stage18_interventions_and_narrative.png](file:///C:/Users/theol/.gemini/antigravity/brain/d3b8f02d-8fdd-45a3-92cf-2659632a124c/qa_screenshots_stage18/03_stage18_interventions_and_narrative.png)
  - [04_stage18_planning_and_matrix.png](file:///C:/Users/theol/.gemini/antigravity/brain/d3b8f02d-8fdd-45a3-92cf-2659632a124c/qa_screenshots_stage18/04_stage18_planning_and_matrix.png)
