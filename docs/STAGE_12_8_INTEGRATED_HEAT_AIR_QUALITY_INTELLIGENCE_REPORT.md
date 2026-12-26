# Stage 12.8 — Integrated Heat & Air-Quality Intelligence Report

## 1. Executive Summary

Stage 12.8 integrates Future Cities AI's existing urban heat, vulnerability, and adaptation-priority intelligence (Stages 6, 7, 12.5) with its metropolitan air-quality intelligence (Stages 12.6, 12.7) into a unified, scientifically defensible multi-hazard decision-support layer for Bengaluru.

Rather than manufacturing an unsupported composite multi-hazard numerical score or upsampling coarse atmospheric-model air quality (~40 km CAMS) to ward or H3 r8 (~0.74 km²) precision, Stage 12.8 keeps **Heat** and **Air Quality** strictly separated, explicitly discloses spatial and temporal incompatibilities, computes exact shared CAMS grid-node counts across all 369 GBA wards (e.g., **335 of 369 GBA wards** fall inside `cams:13.0:77.6`), and exposes four transparent descriptive contextual combinations (plus `insufficient_evidence`) across the backend API, Stage 9 AI Advisor, GBA Ward Drawer/Dossier, Metropolitan Administrative Comparison, and Explore Map.

---

## 2. Scientific Methodology & Guardrails

### 2.1 Why No Single Combined Multi-Hazard Score Is Calculated
- `combined_multi_hazard_score` is explicitly `None` (`null` in JSON) and `combined_score_status` is `"not_implemented_scientifically_unsupported"`.
- Combining multi-decadal CMIP6 macro-climate projections (~4.5 km, 20-year periods), static 2021–2025 daytime (~10:30 AM) scene-relative Landsat ΔLST (Track B, ~100 m native / H3 r8), and live/rolling-1-year CAMS Global atmospheric-model air quality (~40 km native) into a single weighted numerical index is scientifically indefensible without contemporaneous co-exposure measurements or local epidemiological dose-response data.

### 2.2 Descriptive Contextual Evidence Combinations
Using existing documented thresholds (never arbitrary new weights):
- **Heat dimension elevated (`is_elevated_heat = True`)**:
  - GBA wards: Stage 7 Adaptation Priority Index `>= 55.0` ("High" / "Very High") OR CMIP6 Heat Hazard `>= 55.0`.
  - Metropolitan administrative units outside GBA: CMIP6 Heat Hazard `>= 55.0` (with explicit `adaptation_priority_status = "not_available_gba_wards_only"`).
- **Regional air-quality dimension elevated (`is_elevated_aq = True`)**:
  - CPCB-method-derived AQI estimate (based on CAMS) `> 100` (Moderate or worse), OR US EPA AQI (CAMS) `> 100`, OR CAMS PM2.5 `> 60 µg/m³` (CPCB 24h NAAQS), OR CAMS PM10 `> 100 µg/m³` (CPCB 24h NAAQS).
- **Five deterministic classifications (`classify_multi_hazard_combination`)**:
  1. `elevated_heat_and_elevated_aq` — *"Elevated heat + elevated air-pollution estimate"*
  2. `elevated_heat_and_lower_aq` — *"Elevated heat + lower air-pollution estimate"*
  3. `lower_heat_and_elevated_aq` — *"Lower heat + elevated air-pollution estimate"*
  4. `neither_elevated` — *"Neither dimension currently indicates elevated conditions"*
  5. `insufficient_evidence` — *"Insufficient evidence to classify both dimensions"* (whenever either dimension is unavailable; missing values are never coerced to `0.0`).

### 2.3 Spatial, Temporal & Terminology Disclosures
- **Spatial compatibility**: `mismatched_coarse_cams_vs_local_heat` — explicitly discloses that CAMS (~40 km native) provides shared regional atmospheric context, not independent ward-level or street-level pollution measurements.
- **Temporal compatibility**: `contextual_non_contemporaneous` — explicitly distinguishes future 20-year CMIP6 scenarios + static 2021–2025 Track B ΔLST from live CAMS snapshots and rolling 1-year (`365d` inclusive) CAMS archives.
- **Confidence cap**: Overall multi-hazard confidence is capped at `"moderate"` (never `"high"`) when complete, and downgraded to `"low"` whenever coverage is partial or unavailable, because regional air quality is modelled (~40 km) rather than station-observed.
- **Stage 12.7 AQI terminology preserved**: Indian AQI derived from CAMS is always labelled `"CPCB-method-derived AQI estimate (based on CAMS)"` (never official CPCB ground-station AQI), and all three AQI systems (US EPA, European EEA, CPCB-method-derived) remain strictly separated.
- **No causal or emission-source claims**: Co-occurring heat and pollution signals do not establish causal interactions or attribute pollutants to specific local sources (e.g., PM10 is not labelled road dust; PM2.5 is not labelled vehicle emissions).

---

## 3. Architecture & Files Changed

### Backend
- **New service**: [`backend/app/services/multi_hazard_intelligence.py`](file:///c:/Users/theol/future-cities-ai/backend/app/services/multi_hazard_intelligence.py)
  - `get_ward_multi_hazard_profile`, `get_admin_unit_multi_hazard_profile`, `compare_multi_hazard_units`, `classify_multi_hazard_combination`, `_gba_ward_counts_by_cams_node`.
  - Reuses Stage 6C `get_urban_ward_detail`, Stage 7 `get_adaptation_priority_ward_detail`, Stage 12.5 `get_admin_unit_profile`, and Stage 12.6 `fetch_cams_node_snapshot`, `fetch_cams_historical_summary`, `nearest_cams_grid_node`, `get_nearest_caaqms_stations`.
- **New routes**: [`backend/app/api/routes/multi_hazard.py`](file:///c:/Users/theol/future-cities-ai/backend/app/api/routes/multi_hazard.py) mounted in [`backend/app/main.py`](file:///c:/Users/theol/future-cities-ai/backend/app/main.py):
  - `GET /api/multi-hazard/ward/{ward_uid}`
  - `GET /api/multi-hazard/admin/{level}/{unit_id}`
  - `GET /api/multi-hazard/compare?scope=...&unit_a=...&unit_b=...`
- **Stage 9 Advisor integration**:
  - [`backend/app/services/advisor_evidence.py`](file:///c:/Users/theol/future-cities-ai/backend/app/services/advisor_evidence.py): Added `multi_hazard_context` to `AdvisorStructuredEvidence` and populated it in both `_build_ward_structured_evidence` (including `shared_gba_ward_count_on_node` and `shared_cams_grid_with_comparison`) and `_build_metro_admin_structured_evidence`.
  - [`backend/app/services/ai_explanation.py`](file:///c:/Users/theol/future-cities-ai/backend/app/services/ai_explanation.py): Synthesizes `multi_hazard_context` in `_deterministic_ward_grounded_analysis`, `deterministic_grounded_analysis`, and `synthesize_grounded_advisor_analysis` with explicit "no single combined numerical score" and shared CAMS grid disclosures.

### Frontend
- **Typed API client**: [`frontend/lib/api/multiHazardClient.ts`](file:///c:/Users/theol/future-cities-ai/frontend/lib/api/multiHazardClient.ts) exported from [`frontend/lib/api/index.ts`](file:///c:/Users/theol/future-cities-ai/frontend/lib/api/index.ts).
- **GBA Ward Drawer & Dossier**:
  - New collapsible component [`frontend/components/explore/MultiHazardContextSection.tsx`](file:///c:/Users/theol/future-cities-ai/frontend/components/explore/MultiHazardContextSection.tsx) (`compact` and `full` variants).
  - Wired into [`frontend/components/explore/WardContextDrawer.tsx`](file:///c:/Users/theol/future-cities-ai/frontend/components/explore/WardContextDrawer.tsx) and [`frontend/components/neighbourhood/WardDossierView.tsx`](file:///c:/Users/theol/future-cities-ai/frontend/components/neighbourhood/WardDossierView.tsx) directly below `WardInterventionsSection`.
- **Metropolitan Administrative Comparison**:
  - [`frontend/components/explore/AdminReferenceCard.tsx`](file:///c:/Users/theol/future-cities-ai/frontend/components/explore/AdminReferenceCard.tsx): `Compare` tab calls `compareMultiHazardUnits` and displays the **Heat & Regional AQ Context** card with `No Combined Score`, both units' CAMS node IDs, contextual combination labels, and explicit shared vs. distinct CAMS grid-node disclosure.
- **Explore Map Layer Dock**:
  - [`frontend/components/explore/MapLayerDock.tsx`](file:///c:/Users/theol/future-cities-ai/frontend/components/explore/MapLayerDock.tsx): Added a subtle 1-click **"Contextual Heat + AQ View"** toggle under the `Climate` group (defaults to `OFF`) that activates coarse ~40 km CAMS grid + CPCB/KSPCB station overlays on top of the active Heat layer without creating a ward-level AQ choropleth.

---

## 4. Verification Results

### 4.1 Backend Automated Tests
Command:
```powershell
Set-Location backend; .\.venv\Scripts\python.exe -m unittest tests.test_stage128_multi_hazard tests.test_stage127_interventions_and_aq tests.test_stage126_air_quality tests.test_stage125_admin_analytics -v
```
- **Result**: **22 / 22 PASSED (`OK`)** in `8.388s` (7 new Stage 12.8 tests + 15 regression tests across Stages 12.5–12.7).
- Verified: all 5 combination states, missing CAMS → `insufficient_evidence` (no zero-fill), `combined_multi_hazard_score is None`, shared CAMS grid-node detection across nearby GBA wards (`central_051` vs `central_033`), `not_available_gba_wards_only` for Taluks outside GBA, Advisor deterministic fallback citing "no single combined numerical score" and CAMS support, and HTTP 200 on `/api/multi-hazard/*`.

### 4.2 Frontend Unit Tests & Production Build
- **Frontend unit tests (`node --test`)**: **77 / 77 PASSED (`0 failed`)** in `776 ms`, including 5 new tests in [`frontend/lib/api/__tests__/stage128MultiHazard.test.ts`](file:///c:/Users/theol/future-cities-ai/frontend/lib/api/__tests__/stage128MultiHazard.test.ts).
- **Next.js production build (`npm run build`)**: **PASSED** with 0 TypeScript errors and all 9 routes statically generated.

### 4.3 Focused Live Browser QA (`http://localhost:3000`, 1440×900)
Verified against live FastAPI (`127.0.0.1:8000`) and Next.js production server (`localhost:3000`):
1. **GBA Ward Dossier (`/neighbourhood?ward=central_051`) — PASS**:
   - `GET /api/multi-hazard/ward/central_051?year=2050&scenario=ssp245&month=4&include_historical=true` → `200 OK`.
   - Displayed `Elevated heat + elevated air-pollution estimate`, `CONTEXTUAL ONLY · NO COMBINED SCORE`, separate `HEAT DIMENSION (WARD)` (`API 74.4/100`, `CMIP6 heat hazard 56.9/100`) vs. `REGIONAL AIR QUALITY (CAMS:13.0:77.6)`, **`335 of 369 GBA wards share this exact CAMS grid node`**, all three separated AQI scales (`US EPA AQI: 79`, `European EEA AQI: 66`, `CPCB-method-derived AQI estimate (based on CAMS): 157 Moderate`), spatial/temporal compatibility disclosures, `Confidence (moderate)`, and nearest station `Bapuji Nagar (1.44 km away; status: unavailable_api_key_required)`.
2. **Explore Map (`/explore?geography=h3&admin=taluk`) — PASS**:
   - `Contextual Heat + AQ View` defaulted to `OFF`; toggling `ON` activated coarse ~40 km CAMS grid cells + CAAQMS point markers on top of Heat without creating a ward-level AQ choropleth.
   - Selected `Bangalore (North)` Taluk → `Compare` tab → `Hosakote (Bengaluru Rural)` (`GET /api/multi-hazard/compare?...&scope=taluk&unit_a=taluk:kgis:2001&unit_b=taluk:kgis:2104` → `200 OK`): displayed `HEAT & REGIONAL AQ CONTEXT`, `No Combined Score`, distinct nodes `cams:13.0:77.6` vs. `cams:13.0:77.9`, and explicit distinct-node disclosure.
3. **Console & Network Audit — PASS**:
   - **0 console errors** and **0 HTTP 4xx/5xx responses** across all 72 requests.

---

## 5. Known Limitations & Unchanged Scope
- Live CPCB/KSPCB CAAQMS ground-station observations remain gated behind `OPENAQ_API_KEY`; stations appear with explicit `unavailable_api_key_required` status and distance-only context.
- Existing CMIP6 deployment assets, Track A/B frozen models, Stage 7 API weights/formulas, Stage 12.6 CAMS ingestion, and H3 spatial crosswalks were preserved unchanged.
- No Git commits or pushes were made.
