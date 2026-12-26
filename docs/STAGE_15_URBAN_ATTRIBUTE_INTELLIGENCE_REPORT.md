# Stage 15 — Urban Attribute Intelligence & Ward Comparison Report

**Project:** Future Cities AI (Bengaluru Urban Climate Intelligence Pilot)  
**Stage:** 15 — Urban Attribute Intelligence, Ward-to-Ward Comparison & Descriptive Heat-Attribute Analysis  
**Status:** Complete & Verified  

---

## 1. Existing Attribute Inventory (Phase A Audit)

Before writing code, all local deployment assets under `backend/data/deployment/` were audited for schema, coverage, missingness, and native resolution. No external datasets were downloaded.

| Attribute | Deployment Asset | Native Resolution | Data Year / Period | Units | GBA H3 Coverage (`1,043` cells) | Metro H3 Coverage (`4,752` cells) | Prior Ward Aggregation |
|---|---|---|---|---|---:|---:|---|
| Building footprint coverage | `bengaluru_lst/bengaluru_static_h3_r8_v1.parquet` | Vector OSM → H3 r8 | 2024–2025 OSM snapshot | `%` (from `0..1`) | 1,043 / 1,043 (0 missing) | 4,738 / 4,752 (14 absent) | **New in Stage 15** |
| Built-up land cover | `bengaluru_vulnerability/bengaluru_static_env_h3_r8_v1.parquet` | 10 m (ESA WorldCover v200) | 2021 | `%` (from `0..1`) | 1,043 / 1,043 (0 missing) | 4,752 / 4,752 (0 missing) | Existing (Track B context) |
| Road-length density | `bengaluru_lst/bengaluru_static_h3_r8_v1.parquet` | Vector OSM → H3 r8 | 2024–2025 OSM snapshot | `km/km²` | 1,043 / 1,043 (0 missing) | 4,738 / 4,752 | **New in Stage 15** |
| Street intersection density | `bengaluru_lst/bengaluru_static_h3_r8_v1.parquet` | Vector OSM → H3 r8 | 2024–2025 OSM snapshot | `nodes/km²` | 1,043 / 1,043 (0 missing) | 4,738 / 4,752 | **New in Stage 15** |
| Tree cover | `bengaluru_vulnerability/bengaluru_static_env_h3_r8_v1.parquet` | 10 m (ESA WorldCover v200) | 2021 | `%` | 1,043 / 1,043 (0 missing) | 4,752 / 4,752 | Existing |
| Surface water cover | `bengaluru_vulnerability/bengaluru_static_env_h3_r8_v1.parquet` | 10 m (ESA WorldCover v200) | 2021 | `%` | 1,043 / 1,043 (0 missing) | 4,752 / 4,752 | Existing |
| Bare / sparse land | `bengaluru_vulnerability/bengaluru_static_env_h3_r8_v1.parquet` | 10 m (ESA WorldCover v200) | 2021 | `%` | 1,043 / 1,043 (0 missing) | 4,752 / 4,752 | **New in Stage 15** |
| Cropland | `bengaluru_vulnerability/bengaluru_static_env_h3_r8_v1.parquet` | 10 m (ESA WorldCover v200) | 2021 | `%` | 1,043 / 1,043 (0 missing) | 4,752 / 4,752 | **New in Stage 15** |
| Elevation | `bengaluru_lst/bengaluru_static_h3_r8_v1.parquet` | 30 m (Copernicus GLO-30) | 2011–2015 reference | `m` | 1,043 / 1,043 (0 missing) | 4,738 / 4,752 | **New in Stage 15** |
| Terrain slope | `bengaluru_lst/bengaluru_static_h3_r8_v1.parquet` | 30 m (Copernicus GLO-30) | 2011–2015 reference | `°` | 1,043 / 1,043 (0 missing) | 4,738 / 4,752 | **New in Stage 15** |
| Population density | `bengaluru_vulnerability/bengaluru_static_env_h3_r8_v1.parquet` | ~100 m (WorldPop 2020) | 2020 baseline | `people/km²` | 1,043 / 1,043 (0 missing) | 4,751 / 4,752 (1 missing) | Existing |
| Landsat Track B ΔLST | Frozen CatBoost Track B (`urban_lst_serving.py`) | ~100 m TIRS (30 m resampled) | Daytime (~10:30 AM) | `°C (ΔLST)` | 1,043 / 1,043 | 4,702 eligible terrestrial | Existing |
| VIIRS Daytime / Nighttime LST | `bengaluru_viirs_lst/bengaluru_viirs_gba_wards_summary_v1.parquet` | ~740 m–1 km native | 2021–2025 (229 scenes) | `°C` | 369 / 369 wards | 4,217 unique native pixels | Existing (Stage 13) |

### Morphology Completeness Audit
In `bengaluru_static_h3_r8_v1.parquet`, `morphology_completeness_flag` classifies metro H3 cells into `mapped_buildings_present` (3,867), `genuinely_unbuilt_or_sparse` (740), and `potential_building_gap` (131). Stage 15 aggregates `morphology_gap_area_fraction` per ward and surfaces an explicit OSM building completeness notice whenever a ward intersects gap-flagged cells.

---

## 2. Data Sources & Provenance

- **Urban Morphology:** OpenStreetMap building footprints & road network (Stage 5B static snapshot aggregated to H3 r8).
- **Land Cover:** ESA WorldCover v200 (2021, 10 m native).
- **Terrain:** Copernicus DEM GLO-30 (30 m native, H3 r8 medians).
- **Population:** WorldPop 2020 UN-Adjusted Constrained (~100 m native linear density `people/km²`).
- **Thermal Observations:** Frozen CatBoost Track B daytime scene-relative ΔLST (Landsat 8/9 Collection 2 `ST_B10`) and NASA VIIRS `VNP21A2.002` 8-day daytime/nighttime LST composites (2021–2025, 229 scenes).

---

## 3. Newly Exposed Attributes & Backend API

Implemented in [urban_attribute_intelligence.py](file:///c:/Users/theol/future-cities-ai/backend/app/services/urban_attribute_intelligence.py) and exposed via [urban_attributes.py](file:///c:/Users/theol/future-cities-ai/backend/app/api/routes/urban_attributes.py):

1. `GET /api/urban-attributes/wards/{ward_uid}` — **Ward Attribute Profile** (4 separated sections: `urban_form`, `natural_environment`, `terrain_and_population`, `thermal_context`; each metric includes value, unit, source, data period, native resolution, aggregation method, area coverage, contributing/missing cell counts, completeness status, city-ward median, and limitation note).
2. `GET /api/urban-attributes/compare?ward_a=...&ward_b=...&year=2050&scenario=ssp245&month=4` — **Ward-to-Ward Comparison** across 23 physical, thermal, vulnerability, and Stage 3 walking-network accessibility rows, with absolute difference, relative difference (only for ratio-scale positive quantities; disabled for °C interval/anomaly variables), missingness preservation, and plain-English descriptive differences.
3. `GET /api/urban-attributes/heat-correlations?scope=gba_wards|metro_unique_viirs_pixels` — **Descriptive Heat-Attribute Analysis** computing Pearson $r$ (+ $p$) and Spearman $\rho$ (+ $p$) across 6 urban attributes × 3 thermal targets.

---

## 4. Aggregation Methodology

- All physical attributes (morphology, land cover, terrain, linear WorldPop density) are aggregated from H3 r8 cells to the 369 GBA wards using exact EPSG:32643 area weights (`ward_area_weight` from `bengaluru_gba_wards_r8_crosswalk_v1.parquet`).
- Missing cells are excluded from the weighted average numerator/denominator and explicitly reported via `valid_area_coverage_fraction` and `missing_cell_count`; missing values are **never** coerced to `0.0`.
- WorldPop `population_density_per_km2` uses linear area-weighted averaging; `log1p_population_density_per_km2` is **never** summed or presented as ward population.

---

## 5. Ward Attribute Profile Implementation (Phase B)

Integrated into [WardDossierView.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/neighbourhood/WardDossierView.tsx) via [WardAttributeProfileSection.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/neighbourhood/WardAttributeProfileSection.tsx) and [urbanAttributesClient.ts](file:///c:/Users/theol/future-cities-ai/frontend/lib/api/urbanAttributesClient.ts):
- Displays **Urban Form**, **Natural Environment**, **Terrain & Population**, and **Thermal Context** as distinct visual blocks above Vulnerability Indices.
- Shows GBA 369-ward median context, coverage, source/period/resolution, and limitation disclosures on every card, plus a direct **"Compare with another ward"** link to `/compare?mode=wards&wardA=<ward_uid>`.

---

## 6. Ward Comparison Implementation (Phase C)

Integrated into [CompareWorkspace.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/compare/CompareWorkspace.tsx) via [WardComparisonPanel.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/compare/WardComparisonPanel.tsx):
- Adds a non-disruptive mode toggle (`CMIP6 Scenarios` | `GBA Ward Comparison`) preserving 100% of existing synchronized CMIP6 comparison maps.
- Supports selecting any two of the 369 GBA wards (with Swap button and URL parameter hydration `?mode=wards&wardA=...&wardB=...`).
- Renders aligned dual horizontal bars, exact values, absolute/relative differences (`A minus B`), plain-English descriptive highlights, and explicit `Unavailable` / `Not comparable` handling.

---

## 7. Descriptive Statistical Analysis Methodology & Verified Results (Phase D)

Integrated into [InsightsWorkspace.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/insights/InsightsWorkspace.tsx) via [HeatAttributeAnalysisSection.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/insights/HeatAttributeAnalysisSection.tsx).

### Spatial Support Discipline
- **GBA Wards (`scope=gba_wards`, `n = 369`):** Each ward is an administrative aggregation unit.
- **Metropolitan Scope (`scope=metro_unique_viirs_pixels`):** For VIIRS daytime/nighttime LST, the 4,752 H3 cells are **collapsed to unique native `viirs_pixel_id` observations (`n = 4,206–4,217`)** so multiple H3 cells inheriting the same ~740 m–1 km VIIRS pixel are never treated as independent satellite observations. Landsat Track B ΔLST is evaluated on `4,702` eligible terrestrial H3 r8 cells.

### Verified Observational Correlations (GBA Wards `n = 369` vs. Metro Unique VIIRS Pixels `n = 4,206–4,217`)

| Urban Attribute | GBA VIIRS Day ($r$ / $\rho$) | GBA VIIRS Night ($r$ / $\rho$) | Metro VIIRS Day ($r$ / $\rho$) | Metro VIIRS Night ($r$ / $\rho$) |
|---|---:|---:|---:|---:|
| Building Footprint Coverage (%) | `+0.351` / `+0.367` | **`+0.828` / `+0.817`** | `-0.277` / `-0.335` | **`+0.733` / `+0.575`** |
| Built-Up Land Cover (%) | `+0.434` / `+0.452` | **`+0.822` / `+0.820`** | `-0.262` / `-0.255` | **`+0.750` / `+0.577`** |
| Tree Cover (%) | **`-0.624` / `-0.612`** | **`-0.585` / `-0.670`** | **`-0.538` / `-0.551`** | `+0.146` / `+0.215` |
| Surface Water Cover (%) | `-0.342` / `-0.278` | `-0.074` / `-0.380` | `-0.269` / `-0.120` | `+0.166` / `+0.130` |
| Road-Length Density (`km/km²`) | `+0.373` / `+0.379` | **`+0.826` / `+0.816`** | `-0.206` / `-0.200` | **`+0.740` / `+0.606`** |
| Population Density (`people/km²`) | `+0.268` / `+0.238` | `+0.428` / `+0.466` | `-0.187` / `-0.151` | `+0.496` / `+0.249` |

*Scientific interpretation (observational only):* Inside GBA wards, nighttime VIIRS LST exhibits a strong positive association with building footprint coverage, built-up fraction, and road density ($\rho \approx +0.82$), while tree cover shows a strong negative association across both daytime and nighttime LST ($\rho = -0.61$ to $-0.67$). Across the wider 3,502 km² metropolitan footprint, nighttime built-up warmth persists ($\rho \approx +0.58$ to $+0.61$), whereas daytime LST shows a negative association with urban density because dry peri-urban cropland and bare soils outside GBA reach higher midday skin temperatures than shaded urban areas. **These are cross-sectional observational associations, not causal intervention effects.**

---

## 8. Scientific Limitations

1. **No Causal Claims:** Correlations do not establish that modifying tree cover, building footprints, or road density will produce a specific °C temperature reduction.
2. **Surface Skin Temperature vs. Human Thermal Comfort:** Landsat Track B ΔLST and VIIRS day/night LST measure clear-sky land surface skin temperature, not 2m air temperature, humidity, or UTCI.
3. **Distinct Morphology Definitions:** OSM building footprint coverage is not ESA WorldCover built-up fraction, and neither directly measures impervious/paved surface fraction or measured building height (Mapbox 3D extrusions are visual only).
4. **Spatial Autocorrelation & Small Wards:** Neighbouring wards share spatial correlation, and small GBA wards (< 0.74 km²) inherit H3 r8 and ~1 km VIIRS neighbourhood values.

---

## 9. Tests & Build Results

- **Backend Stage 15 & Full Regression Suite:** Verified via `unittest` (`test_stage15_urban_attributes` + Stages 14.3, 14.2, 14.1, 13, 12.8, 12.7, 12.6, 12.5, and Stage 3 `test_urban_accessibility`) — **59 / 59 passed** in `18.63s`.
- **Frontend Unit Tests:** Verified via `node --test` including [stage15UrbanAttributes.test.ts](file:///c:/Users/theol/future-cities-ai/frontend/lib/api/__tests__/stage15UrbanAttributes.test.ts) — **84 / 84 passed** in `745 ms`.
- **Next.js Production Build (`npm run build`):** Compiled, type-checked, and prerendered cleanly with zero errors.

---

## 10. Remaining Data Gaps & Future Opportunities

- **Measured Building Height / Sky View Factor:** Incorporating GHSL Built-H or LiDAR/stereo-photogrammetry heights would enable true 3D canyon geometry analysis beyond 2D footprints.
- **Impervious / Albedo Surfaces:** High-resolution Sentinel-2 / Landsat surface albedo and imperviousness layers could separate paved roads/rooftops from permeable bare soil.
- **2m Air-Temperature & Humidity Sensor Network:** Integrating dense ground weather stations would bridge the gap between satellite skin temperature (LST) and human heat stress (UTCI / Wet-Bulb).
