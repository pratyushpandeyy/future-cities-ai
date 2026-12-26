# Future Cities AI — Stage 12.6: Metropolitan Air Quality Intelligence

**Date:** December 26, 2026  
**Status:** Complete & Live-Verified  

---

## 1. Data Sources, Provenance & Accessibility Assessment

| Source / Provider | Measurement Category | Variables | Spatial Support | Temporal Coverage | Access / Licence Status |
|---|---|---|---|---|---|
| **Open-Meteo Air Quality / CAMS Global** | `atmospheric_model_estimate` | PM2.5, PM10, NO₂, O₃ (`µg/m³`), US EPA AQI, European EEA AQI | 9 distinct native CAMS Global grid nodes (~0.4° / ~40 km native, snapped to ~0.25°–0.3° query grid) covering Bengaluru | Live hourly + multi-year hourly archive (365-day seasonal/monthly summary verified live) | Open programmatic access (no API key required); CC-BY 4.0 / Copernicus CAMS attribution |
| **CPCB / KSPCB CAAQMS Station Registry** | `ground_monitoring_station` | PM2.5, PM10, NO₂, O₃ (monitored list) | 11 operational ground monitoring station coordinates (`10` inside GBA, `1` outside GBA in Jigani Industrial Area) | Static station metadata verified; live readings gated | Direct CPCB endpoint returned HTTP 404; OpenAQ v3 returned HTTP 401 without `OPENAQ_API_KEY`. Live readings honestly marked `unavailable_api_key_required` (never fabricated). |
| **Derived CPCB Indian National AQI (NAQI)** | `derived_estimate` | Indian National AQI (`0–500`), category, dominant pollutant | Native CAMS grid node (derived from 24h PM2.5/PM10/NO₂ + 8h rolling max O₃) | Latest complete 24-hour day (≥18 valid hours) | Computed strictly per CPCB NAQI (2014) breakpoint tables & ≥3-pollutant rule (including PM2.5 or PM10) |

---

## 2. Pollutants & AQI Systems Supported

- **Pollutants (`µg/m³`):** `pm2_5`, `pm10`, `nitrogen_dioxide` (NO₂), and `ozone` (O₃).
- **AQI Separation (Never Mixed):**
  - `us_epa_aqi` — Source-provided US EPA AQI (0–500).
  - `european_eea_aqi` — Source-provided European EEA AQI.
  - `indian_national_aqi_cpcb` — Official CPCB Indian National AQI computed strictly from 24h average PM2.5/PM10/NO₂ and 8h rolling max O₃, requiring ≥3 valid pollutants including PM2.5 or PM10 (returns `unavailable` when incomplete).
- **Source-Attribution Guardrail:** Every API response, UI panel, and Advisor prompt explicitly states that pollutant concentrations alone do not identify emission sources (PM10 ≠ road/construction dust; PM2.5 ≠ vehicle emissions; NO₂ ≠ proof of traffic causation).

---

## 3. Spatial & Temporal Coverage + Aggregation Methodology

- **No Fake High-Resolution Upsampling:** CAMS estimates are NEVER interpolated onto the 4,752 H3 r8 cells or rendered as a high-resolution H3 heatmap.
- **Native CAMS Grid Association:** Each administrative unit (Municipality, Gram Panchayat, Revenue Village, Taluk) is associated with its nearest native CAMS grid node (`cams:12.8:77.3` through `cams:13.3:77.9`) with an explicit `shared_spatial_support_disclosure`.
- **Transparent Cross-Unit Comparison:** `GET /api/air-quality/compare` computes `shared_cams_grid_cell: bool` and warns explicitly when two compared units fall inside the same ~40 km CAMS grid cell.
- **Monitoring Station Proximity:** Lists the 3 nearest CPCB/KSPCB CAAQMS stations with exact Haversine distance (km) and an explicit disclaimer that a point station does not measure area-wide pollution across a Gram Panchayat or village.
- **Historical & Seasonal Aggregation:** Hourly CAMS archives (past 365 days) are aggregated into monthly averages, 4 Indian meteorological seasons (`Winter Dec–Feb`, `Pre-Monsoon Mar–May`, `Monsoon Jun–Sep`, `Post-Monsoon Oct–Nov`), completeness fractions, and high-pollution episode days (`PM2.5 > 60 µg/m³` and `PM10 > 100 µg/m³` requiring ≥18 valid hours/day).
- **Descriptive Urban Context:** Surfaces Stage 12.5 `built_up_fraction`, `tree_cover_fraction`, `water_fraction`, `worldpop_density_per_km2`, and `network_connectivity_score` strictly as descriptive context (no causal attribution).

---

## 4. Backend & Frontend Changes

### Backend
- [`backend/app/services/providers/open_meteo_client.py`](../backend/app/services/providers/open_meteo_client.py) — Added `fetch_historical_air_quality()` reusing existing `OpenMeteoClient`.
- [`backend/app/services/air_quality_intelligence.py`](../backend/app/services/air_quality_intelligence.py) — Strict 3-category AQ data model, official CPCB NAQI calculator, 11-station Bengaluru CAAQMS registry, 9-node native CAMS live & 365-day historical archive aggregator, and same-level AQ comparator.
- [`backend/app/api/routes/air_quality.py`](../backend/app/api/routes/air_quality.py) (mounted in [`backend/app/main.py`](../backend/app/main.py)):
  - `GET /api/air-quality/overview`
  - `GET /api/air-quality/admin/{level}/{unit_id}`
  - `GET /api/air-quality/compare?level=&unit_a=&unit_b=`

### Frontend
- [`frontend/lib/api/airQualityClient.ts`](../frontend/lib/api/airQualityClient.ts) (exported via [`frontend/lib/api/index.ts`](../frontend/lib/api/index.ts)) — Typed, cached clients for AQ overview and administrative AQ profiles.
- [`frontend/components/map/mapLayerRegistry.ts`](../frontend/components/map/mapLayerRegistry.ts) & [`frontend/components/map/airQualityOverlayManager.ts`](../frontend/components/map/airQualityOverlayManager.ts) — Added two independently toggleable overlays under `Climate` (both **OFF by default**): `AQ Monitoring Stations (CPCB/KSPCB)` (cyan/amber point markers) and `AQ Model Grid (CAMS ~40 km)` (coarse dashed yellow squares with PM2.5 labels).
- [`frontend/components/MapboxView.tsx`](../frontend/components/MapboxView.tsx), [`frontend/components/explore/ExploreWorkspace.tsx`](../frontend/components/explore/ExploreWorkspace.tsx), [`frontend/components/explore/MapLayerDock.tsx`](../frontend/components/explore/MapLayerDock.tsx), and [`frontend/components/explore/AdminReferenceCard.tsx`](../frontend/components/explore/AdminReferenceCard.tsx) — Lazy-loaded map overlays and a dedicated **`Air Quality`** tab inside the Metropolitan Administrative Climate Profile Drawer.

---

## 5. AI Advisor Integration

- Extended `_build_metro_admin_structured_evidence()` in [`advisor_evidence.py`](../backend/app/services/advisor_evidence.py) and `deterministic_grounded_analysis()` in [`ai_explanation.py`](../backend/app/services/ai_explanation.py) with structured `air_quality_intelligence` (native CAMS grid node, nearest CAAQMS station distance/status, `shared_cams_grid_with_comparison`, AQI separation, and source-attribution guardrails).

---

## 6. Tests & Live Browser QA

- **Backend Tests:** `python -m unittest tests.test_stage126_air_quality tests.test_stage125_admin_analytics tests.test_urban_ward_aggregation -v` → **21 / 21 PASSED** in `12.42s`.
- **Frontend Tests:** `node --test` over compiled `frontend/lib/**/*.test.ts` (including 2 new tests in [`stage126AirQuality.test.ts`](../frontend/lib/api/__tests__/stage126AirQuality.test.ts)) → **70 / 70 PASSED** in `872ms`.
- **Production Build:** `npm run build` (`Next.js 16.2.6 Turbopack`) → **SUCCEEDED** (`9 / 9` routes, `0` errors).
- **Live Browser QA (`http://localhost:3000`, 1440×900):** **All checks PASSED**, **0 console errors**, **0 HTTP 4xx/5xx across 64 requests**:
  - `AQ Monitoring Stations` (10 cyan GBA + 1 amber Jigani) and `AQ Model Grid (CAMS ~40 km)` (coarse dashed yellow squares) toggled independently and rendered cleanly (`C:\Users\theol\AppData\Local\Temp\chrome-devtools-mcp-80sn46\screenshot.png`).
  - `Air Quality` tab for `Bangalore (North)` Taluk rendered live CAMS pollutants (`PM2.5 16.4`, `PM10 19.8`, `NO₂ 2.6`, `O₃ 131.0 µg/m³`), 3 separate AQI scales (`US EPA 79`, `European EEA 66`, `Indian National AQI (CPCB) 157 · Moderate`), 366-day seasonal averages (Winter `30.9 / 32.4` vs Monsoon `9.3 / 14.6 µg/m³`), nearest CAAQMS stations (`Peenya 7.73 km`, `Hebbal 7.95 km`, `Saneguravahalli 10.16 km`), and disclaimers (`C:\Users\theol\AppData\Local\Temp\chrome-devtools-mcp-7a81ax\screenshot.png`).
  - Stage 12.5 `Profile` tab and `GBA Wards` (`369` wards) passed regression checks.

---

## 7. Scientific Limitations & Remaining Data Gaps

- **Unauthenticated Ground-Station Feed:** Live CPCB/KSPCB CAAQMS measurements require an authenticated OpenAQ v3 (`OPENAQ_API_KEY`) or CPCB feed; without a key, station locations are shown accurately with `unavailable_api_key_required` and zero fabricated readings.
- **Sparse Outer-Metro Monitoring:** 10 of 11 mapped CAAQMS stations lie inside GBA; only 1 (`Jigani`) lies in outer Bengaluru, leaving most outer Taluks, Gram Panchayats, and Villages without local ground monitoring.
- **Coarse CAMS Model Resolution:** CAMS Global (~40 km native) cannot resolve hyper-local traffic corridors, construction sites, or intra-taluk gradients.
- **Git State:** No changes were committed or pushed.
