# Stage 13 — Historical Day/Night Urban Heat Intelligence Report

## 0. Preliminary Scientific Corrections to Stage 12.8

Before implementing the NASA VIIRS pipeline, two targeted scientific corrections were applied to Stage 12.8 and verified with dedicated regression tests in [`backend/tests/test_stage128_multi_hazard.py`](file:///c:/Users/theol/future-cities-ai/backend/tests/test_stage128_multi_hazard.py):

1. **Separated Heat Hazard from Adaptation Priority (Step 0A):**
   - [`multi_hazard_intelligence.py`](file:///c:/Users/theol/future-cities-ai/backend/app/services/multi_hazard_intelligence.py) and [`advisor_evidence.py`](file:///c:/Users/theol/future-cities-ai/backend/app/services/advisor_evidence.py) now distinguish `is_elevated_heat_hazard` (strictly CMIP6 Heat Hazard `>= 55.0`), `is_elevated_adaptation_priority` (strictly Stage 7 API `>= 55.0`, GBA wards only), and `heat_vulnerability_context`.
   - High Stage 7 Adaptation Priority or composite vulnerability no longer triggers `is_elevated_heat_hazard`, and combination labels explicitly state *"Elevated heat hazard + ..."* / *"Neither heat hazard nor air-quality estimate is elevated"*.
   - Stage 7 API weights, formulas, and thresholds were left completely unchanged.

2. **Fixed Air-Quality Averaging-Period Compatibility (Step 0B):**
   - Audited Stage 12.6 [`air_quality_intelligence.py`](file:///c:/Users/theol/future-cities-ai/backend/app/services/air_quality_intelligence.py): Open-Meteo `current` PM2.5/PM10 values are instantaneous hourly model snapshots, whereas `aggregate_hourly_cams_archive()` computes genuine `>=18h` 24-hour daily means.
   - Exposed `latest_24h_date`, `latest_24h_pm25_mean_ug_m3`, and `latest_24h_pm10_mean_ug_m3` on `HistoricalAirQualitySummary`.
   - Removed instantaneous hourly PM2.5/PM10 comparisons against CPCB 24-hour NAAQS standards (`60 / 100 µg/m³`) from `_evaluate_aq_elevation()` and `advisor_evidence.py`; 24-hour standards are evaluated strictly against complete (`>=18h`) 24-hour daily CAMS means, with explicit `averaging_period_note` disclosures when 24-hour averages are unavailable.

---

## 1. Selected VIIRS Product & Official Documentation

- **Selected Product:** **NASA Suomi-NPP VIIRS `VNP21A2` Version 2** — *VIIRS/NPP Land Surface Temperature/Emissivity 8-Day L3 Global 1 km SIN Grid*
- **Official DOI & Documentation:** `10.5067/VIIRS/VNP21A2.002` ([https://doi.org/10.5067/VIIRS/VNP21A2.002](https://doi.org/10.5067/VIIRS/VNP21A2.002))
- **Algorithm:** Physics-based **Temperature/Emissivity Separation (TES)** using VIIRS Thermal Infrared bands **M14 (8.55 µm)**, **M15 (10.76 µm)**, and **M16 (12.01 µm)** (VNP21 ATBD, NASA LP DAAC).
- **Why `VNP21A2.002` was chosen:**
  - Provides both **Daytime (`LST_Day_1KM`, ~13:00–13:30 LST)** and **Nighttime (`LST_Night_1KM`, ~01:00–01:30 LST)** observations in every granule alongside per-pixel `QC_Day`, `QC_Night`, `View_Time_Day`, and `View_Time_Night`.
  - Dynamically retrieves surface emissivity via TES (better suited to heterogeneous urban materials than fixed land-cover emissivity look-up tables).
  - 8-day compositing dramatically improves cloud-free completeness over Bengaluru's convective/monsoon cloud cover while keeping storage compact (~5.4 MB per granule, 229 granules across 5 complete years).
- **License & Attribution:** NASA Earthdata Open Data Policy (public domain / open scientific reuse with DOI citation `10.5067/VIIRS/VNP21A2.002`, NASA LP DAAC / VIIRS Land SIPS).

---

## 2. Data Acquisition & Provenance

- **Offline Pipeline:** [`backend/scripts/prepare_viirs_bengaluru_lst.py`](file:///c:/Users/theol/future-cities-ai/backend/scripts/prepare_viirs_bengaluru_lst.py)
- **Authentication & Access:** NASA CMR catalog query + authenticated Earthdata Cloud (`EARTHDATA_TOKEN` in gitignored `backend/.env`), tile **`h25v07`** covering Bengaluru (`77.25–77.95°E, 12.65–13.35°N`).
- **Reproducibility & Caching:** CMR catalog cached to `backend/data/cache/viirs/cmr_vnp21a2_2021_2025_h25v07.json` and raw HDF5 granules cached to `backend/data/cache/viirs/raw/` (gitignored; skips already-downloaded files on reruns).
- **Granules Processed:** **229 / 229** 8-day composites (`VNP21A2.A2021001.h25v07.002` through `VNP21A2.A2025361.h25v07.002`, **2021-01-01 to 2025-12-31**), `0` failed downloads.
- **Deployment Assets (`backend/data/deployment/bengaluru_viirs_lst/`):**
  - `bengaluru_viirs_h3_r8_summary_v1.parquet` (4,752 rows)
  - `bengaluru_viirs_gba_wards_summary_v1.parquet` (369 rows)
  - `bengaluru_viirs_analysis_v1.json` (correlations, seasonal summaries, top/bottom wards)
  - `manifest.json` (full metadata, CRS WKT, QC rules, SHA-256 checksums)

---

## 3. Native Spatial & Temporal Resolution

- **Native CRS:** MODIS Sinusoidal Grid (custom sphere `R = 6,371,007.181 m`), extracted Bengaluru window `84 × 107` pixels.
- **Native Pixel Size:** **926.625 m × 926.625 m** (**~0.8586 km²** per pixel; nominal 1 km grid).
- **Scale & Offset:** `uint16` scaled by `0.02 K` (`LST_°C = raw * 0.02 - 273.15`); fill value `0`.
- **Observed Local Solar Overpass Times (Bengaluru 2021–2025 median):**
  - Daytime: **13.2 h (~1:12 PM LST)**
  - Nighttime: **1.4 h (~1:24 AM LST)**

---

## 4. Quality Filtering & Missingness

Implemented in `apply_vnp21a2_qc_filter()` following the official NASA VNP21A2.002 QC bit layout:
- **Accepted pixels:** `raw_lst in [7500, 65535]` AND (`mandatory_qa == 0` [good quality] OR (`mandatory_qa == 1` [nominal] AND `cloud_bits <= 1` [clear/probably clear] AND `accuracy_bits <= 2` [<= 2 K])) AND physical urban sanity guard `[-20 °C, +80 °C]`.
- **Rejected pixels:** Cloud-masked (`mandatory_qa == 2`), not produced (`mandatory_qa == 3`), cloudy (`cloud_bits >= 2`), poor accuracy (`accuracy_bits == 3`, `> 2 K`), and fill value `0` are preserved strictly as **`NaN` / `null`** (never coerced to `0.0`).

---

## 5. Temporal Coverage & Cloud Contamination

Across all 229 8-day composites (2021–2025) over the Bengaluru metropolitan region:
- **Overall Valid Observation Fraction:** Daytime **38.8%**, Nighttime **59.8%** (cloud-masked fraction: Daytime **18.9%**, Nighttime **23.0%**; remainder filtered by nominal accuracy/opacity QA).
- **Seasonal Breakdown (2021–2025):**

| Season | Metro Day Median (°C) | Metro Night Median (°C) | Metro Day − Night (°C) | GBA Ward Day Median (°C) | GBA Ward Night Median (°C) | Day Valid % | Night Valid % |
|---|---:|---:|---:|---:|---:|---:|---:|
| Winter (Dec–Feb) | 36.17 | 16.59 | 19.73 | 34.61 | 19.01 | 81.1% | 91.8% |
| Pre-Monsoon (Mar–May) | 43.61 | 22.01 | 21.64 | 41.33 | 24.42 | 50.9% | 76.4% |
| Monsoon (Jun–Sep) | 37.13 | 21.27 | 15.86 | 38.19 | 21.92 | 4.5% | 26.2% |
| Post-Monsoon (Oct–Nov) | 32.69 | 18.71 | 13.90 | 34.65 | 21.08 | 24.5% | 54.4% |

*Key observation:* Monsoon daytime valid coverage drops to **4.5%** due to persistent southwest-monsoon cloud cover, while Winter achieves **81.1%** daytime and **91.8%** nighttime valid coverage.

---

## 6. Spatial Aggregation Methodology (No Upsampling)

- **H3 r8 Cells (4,752 cells):** Each H3 r8 centroid (~0.737 km²) is projected to native MODIS Sinusoidal coordinates to look up its exact enclosing native ~926.6 m VIIRS pixel `(row, col)` — **4,752 H3 cells map onto 4,217 unique native VIIRS pixels** with zero upsampling.
- **GBA Wards (369 wards):** Aggregated via exact EPSG:32643 area-weighted mean using `bengaluru_gba_wards_r8_crosswalk_v1.parquet`, tracking `unique_viirs_pixel_count`, `valid_area_coverage_fraction`, and `completeness_status`.
- **Small-Ward Coverage Disclosure:** **143 of 369 GBA wards** have area `< 0.8586 km²` (smaller than a single native 926.6 m VIIRS pixel) and carry explicit `is_small_ward_sub_viirs_1km = True` flags and `resolution_warning` disclosures across API, map, Ward Dossier, and Advisor outputs.

---

## 7. Daytime, Nighttime & Day–Night Indicators

- **Bengaluru Metropolitan Medians (2021–2025):**
  - Daytime LST: **38.11 °C** (`482` persistent daytime-warm H3 cells across `>= 3` seasons)
  - Nighttime LST: **19.23 °C** (`942` persistent nighttime-warm H3 cells; `24` persistent day & night H3 cells)
  - Day − Night LST Contrast: **18.98 °C** (paired-composite median **20.78 °C**)
- **GBA Municipal Core vs. Wider Metro (2021–2025):**
  - GBA Ward Medians: Daytime **36.83 °C** (`-1.28 °C` vs. metro), Nighttime **21.29 °C** (**`+2.06 °C` warmer at night than wider metro**), Day − Night Contrast **15.56 °C** (`3.42 °C` narrower diurnal range than wider metro).
  - Warmest Nighttime GBA Wards (2021–2025 median): *Maruthi Mandira Ward* (`west_077`, **22.48 °C**), *Marenahalli West* (`west_075`, **22.46 °C**), *Shakthi Ganapathi Nagara* (`west_045`, **22.35 °C**), *Attigupe* (`west_082`, **22.32 °C**), *Shankar Mutt* (`west_044`, **22.31 °C**) — all dense western/central urban wards (note: all carry small-ward `< 0.86 km²` caveats).

---

## 8. Descriptive Relationships with Land Cover, Landsat Track B & CMIP6

Descriptive correlations across canonical Bengaluru H3 r8 cells (**observational only — never causal**):

| Contextual / Reference Indicator | VIIRS Day LST (Spearman / Pearson) | VIIRS Night LST (Spearman / Pearson) | VIIRS Day − Night Diff (Spearman / Pearson) |
|---|---:|---:|---:|
| ESA WorldCover Built-Up Fraction (`n=4,738`) | `-0.253 / -0.258` | **`+0.577 / +0.745`** | `-0.438 / -0.526` |
| ESA WorldCover Tree-Cover Fraction (`n=4,738`) | **`-0.543 / -0.529`** | `+0.207 / +0.143` | `-0.489 / -0.449` |
| ESA WorldCover Water Fraction (`n=4,738`) | `-0.117 / -0.252` | `+0.131 / +0.158` | `-0.134 / -0.255` |
| WorldPop 2020 Population Density (`n=4,737`) | `-0.152 / -0.190` | **`+0.252 / +0.494`** | `-0.229 / -0.362` |
| Landsat Track B Daytime ΔLST (`n=4,702`) | **`+0.733 / +0.740`** | **`-0.533 / -0.550`** | `+0.779 / +0.790` |
| CMIP6 Heat Hazard SSP2-4.5 2050 Apr (`n=4,752`) | `+0.117 / +0.063` | `+0.108 / +0.103` | `+0.027 / -0.001` |

*Scientific interpretation:*
- **Strong daytime cross-sensor agreement** between VIIRS Daytime LST (~1:30 PM, ~1 km TES) and Landsat Track B Daytime ΔLST (~10:30 AM, ~100 m TIRS; Spearman $r = +0.733$) — while accounting for sensor, resolution, overpass time, and algorithm differences.
- **Divergent daytime vs. nighttime urban thermal regimes:** Peri-urban bare soil and dry cropland reach higher midday radiative temperatures and cool rapidly at night, whereas dense built-up urban wards (high built-up fraction & population density) retain stored thermal energy overnight (Built-Up vs. Night LST Pearson $r = +0.745$), producing elevated nighttime surface temperatures and smaller diurnal LST swings.
- **Orthogonality to CMIP6:** Near-zero spatial correlation (`r ≈ 0.06–0.12`) with ~4.5 km future CMIP6 Heat Hazard confirms that historical satellite LST captures intra-urban micro/meso-scale surface variation, whereas CMIP6 captures macro-scale future climate forcing — reinforcing why they are never combined into a single score.

---

## 9. Backend API, Frontend & Advisor Integration

- **Backend Service & Routes:** [`historical_heat_intelligence.py`](file:///c:/Users/theol/future-cities-ai/backend/app/services/historical_heat_intelligence.py) & [`historical_heat.py`](file:///c:/Users/theol/future-cities-ai/backend/app/api/routes/historical_heat.py) mounted in [`main.py`](file:///c:/Users/theol/future-cities-ai/backend/app/main.py):
  - `GET /api/historical-heat/overview` (~12.7 ms)
  - `GET /api/historical-heat/grid-scores?season=...&year=...` (~160 ms for 4,752 cells)
  - `GET /api/historical-heat/ward-scores?season=...&year=...&corporation=...` (~27 ms for 369 wards)
  - `GET /api/historical-heat/ward/{ward_uid}` (~5.8 ms)
  - `GET /api/historical-heat/grid/{h3_index}`
  - `GET /api/historical-heat/compare?scope=...&unit_a=...&unit_b=...`
- **Frontend:**
  - Typed client [`historicalHeatClient.ts`](file:///c:/Users/theol/future-cities-ai/frontend/lib/api/historicalHeatClient.ts) exported via [`index.ts`](file:///c:/Users/theol/future-cities-ai/frontend/lib/api/index.ts).
  - Three independently selectable climate layers registered in [`mapLayerRegistry.ts`](file:///c:/Users/theol/future-cities-ai/frontend/components/map/mapLayerRegistry.ts) and rendered in [`MapboxView.tsx`](file:///c:/Users/theol/future-cities-ai/frontend/components/MapboxView.tsx) & [`ExploreWorkspace.tsx`](file:///c:/Users/theol/future-cities-ai/frontend/components/explore/ExploreWorkspace.tsx) for both Metropolitan H3 and GBA Wards: `viirs_day_lst`, `viirs_night_lst`, and `viirs_day_night_diff`, with seasonal & annual window selectors in [`MapLayerDock.tsx`](file:///c:/Users/theol/future-cities-ai/frontend/components/explore/MapLayerDock.tsx).
  - Collapsible [`HistoricalDayNightHeatSection.tsx`](file:///c:/Users/theol/future-cities-ai/frontend/components/explore/HistoricalDayNightHeatSection.tsx) mounted in [`WardContextDrawer.tsx`](file:///c:/Users/theol/future-cities-ai/frontend/components/explore/WardContextDrawer.tsx), [`CellContextDrawer.tsx`](file:///c:/Users/theol/future-cities-ai/frontend/components/explore/CellContextDrawer.tsx), and [`WardDossierView.tsx`](file:///c:/Users/theol/future-cities-ai/frontend/components/neighbourhood/WardDossierView.tsx) (including the explicit 4-capability **Temporal & Sensor Distinction** table).
- **Stage 9 Advisor Integration:** [`advisor_evidence.py`](file:///c:/Users/theol/future-cities-ai/backend/app/services/advisor_evidence.py) attaches `historical_viirs_heat` for GBA wards (including cross-ward comparisons) and H3 cells; [`ai_explanation.py`](file:///c:/Users/theol/future-cities-ai/backend/app/services/ai_explanation.py) synthesizes day/night/diurnal observations and enforces non-air-temperature & sensor-distinction guardrails in deterministic fallback and LLM synthesis.

---

## 10. Verification & Live Browser QA Results

- **Backend unit & regression tests:** **30 / 30 PASSED (`OK`, 12.26 s)** across [`test_stage13_historical_heat.py`](file:///c:/Users/theol/future-cities-ai/backend/tests/test_stage13_historical_heat.py) (6 tests), [`test_stage128_multi_hazard.py`](file:///c:/Users/theol/future-cities-ai/backend/tests/test_stage128_multi_hazard.py) (9 tests including 13.0A & 13.0B), and Stages 12.5–12.7 (15 regression tests).
- **Frontend unit tests (`node --test`):** **81 / 81 PASSED (`0 failed`, 1.04 s)** including 4 new tests in [`stage13HistoricalHeat.test.ts`](file:///c:/Users/theol/future-cities-ai/frontend/lib/api/__tests__/stage13HistoricalHeat.test.ts).
- **Production build (`npm run build`):** **PASSED** (0 TypeScript errors, all 9 routes built).
- **Live Browser QA (`http://localhost:3000`, 1440×900):** **ALL 3 CHECKS PASSED** with **0 console errors** and **0 HTTP 4xx/5xx responses** across 75 requests:
  - `/neighbourhood?ward=central_051`: Verified `Day / Night Surface Temperature (NASA VIIRS)` (`Daytime 38.49 °C`, `Nighttime 22.01 °C` [`+2.78 °C vs metro`], `Day − Night 16.48 °C`, small-ward `< 0.86 km²` caveat, 4-season table, 5-year annual table, and Temporal & Sensor Distinction table).
  - `/explore?geography=h3`: Verified all 3 VIIRS layers under `CLIMATE`, `VIIRS Nighttime LST (2021–2025)` choropleth across 4,752 H3 cells, `Pre-Mon` seasonal switching, and seamless switch to `GBA Wards` (369 wards with `Partial (143)` dashed outlines).

---

## 11. Limitations & Future Research

- **Radiative skin temperature ≠ air temperature / thermal comfort:** VIIRS LST (~926.6 m) does not measure 2 m air temperature, humidity, wind, indoor heat, UTCI, or health/mortality outcomes.
- **Monsoon cloud bias:** Southwest-monsoon daytime valid observation fraction is only 4.5% (clear-sky bias toward non-rainy days); seasonal statistics disclose valid observation fractions explicitly.
- **Native ~1 km spatial support:** 143 of 369 GBA wards are smaller than one native 926.6 m VIIRS pixel. Future work could explore ECOSTRESS (~70 m) or Sentinel-3 SLSTR synergy where multi-year archive coverage permits, plus ground-based urban weather-station air-temperature validation.
- **No Git commits or pushes were made;** raw HDF5 granules remain strictly in gitignored `backend/data/cache/viirs/raw/`.
