# Future Cities AI — Stage 12.7: Differentiated Intervention Intelligence & Air-Quality Terminology Corrections

**Date:** December 26, 2026  
**Status:** Complete & Live-Verified  
**Library Version:** `gba_interventions_v2.0`

---

## 1. Baseline Intervention-Engine Diagnostic (`gba_interventions_v1.0`)

A baseline diagnostic across 25 diverse Bengaluru GBA wards spanning all 5 city corporations revealed weak differentiation in Stage 8 (`gba_interventions_v1.0`):
- **Alphabetical Tie-Breaking Domination:** `assessments.sort(key=lambda a: (SUITABILITY_SORT_ORDER[a.suitability_category], a.name))` sorted all `Strong candidate` items alphabetically. Because 5–8 interventions simultaneously met coarse binary thresholds (`heat_hazard >= 50`, `exposure >= 55`), **18 of 25 wards (72%)** received one of just two alphabetical top-3 rankings (`Blue-Green Corridors`, `Community Cooling Centres`, `Cool Roofs` in 10 wards; `Community Cooling Centres`, `Cool Roofs`, `Green Roofs` in 8 wards).
- **Over-Broad Triggers:** `blue_green_corridors_lake_restoration` triggered `Strong candidate` in 17/25 wards—including completely dry wards with `0.0%` surface water—because its fallback `or (green < 35 and 0.40 <= built <= 0.85)` clause fired across most of the city.
- **Collapsed Concepts:** Ward-specific evidence confidence and unverified implementation feasibility were not structurally separated from suitability.

---

## 2. Existing vs. Improved Suitability Logic (`v1.0` → `v2.0`)

| Aspect | Stage 8 (`gba_interventions_v1.0`) | Stage 12.7 (`gba_interventions_v2.0`) |
|---|---|---|
| **Ranking order** | Qualitative bucket + alphabetical `a.name` | Qualitative bucket + descending intervention-specific `suitability_score` (`0–100`) |
| **Scoring mechanism** | Coarse binary step thresholds | Smooth piecewise-linear positive ramps + explicit domain-specific negative penalties |
| **Water / Blue-Green rule** | Fired Strong even at `0.0%` water | Requires mapped water presence (`water >= 1.5%` for Strong; `-28.0` penalty when `< 0.5%`) |
| **Confidence & Feasibility** | Static literature `evidence_quality` only | Separates `suitability_score` / `suitability_category`, ward-specific `evidence_confidence` (`high`/`moderate`/`low`), and `implementation_feasibility_status` (`unverified_requires_site_audit`) |
| **Lower-rank transparency** | None | Explicit `scoring_breakdown` (+ and - factors) and `lower_rank_explanation` on every non-top item |

---

## 3. Intervention-Specific Scoring Methodology & Thresholds

All 10 existing interventions are retained with zero fabricated interventions, costs, or °C cooling estimates. Each computes a deterministic `0–100` score from its own positive indicators (`_ramp` / `_inv_ramp`) minus domain-specific penalties, classifying as `Strong candidate` (`>= 68.0` + positive gate), `Potential candidate` (`45.0–67.9`, or capped), `Limited suitability` (`< 45.0`), or `Insufficient data` (`suitability_score = None` when any required indicator is missing):

1. **`cool_roofs`:** Built-up (`0.45`, `30–90%`), Track B ΔLST (`0.25`, `-0.5 to +2.0 °C`), Exposure (`0.20`), Heat Hazard (`0.10`); penalty `-15` max when tree cover `> 30%`. Strong gate: `built >= 55%` & `exp >= 50`.
2. **`urban_tree_planting`:** Low tree cover (`0.45`, inv `3–35%`), Heat Sensitivity (`0.25`), Exposure (`0.20`), Heat Hazard (`0.10`); penalties: built-up saturation `> 82%` (`-14` max), existing canopy `>= 28%` (`-25` max). Strong gate: `tree < 22%` & `exp >= 45`.
3. **`shaded_pedestrian_corridors`:** Street connectivity (`0.40`, `45–95`), low tree cover (`0.25`), Exposure (`0.25`), Heat Hazard (`0.10`); penalties: connectivity `< 45` (`-20` max), tree cover `> 28%` (`-15` max). Strong gate: `conn >= 52` & `tree < 26%`.
4. **`community_cooling_centres_heat_preparedness`:** Exposure (`0.35`), Hospital walk (`0.25`, `400–2500m`), Park walk (`0.20`, `300–1800m`), Heat Hazard (`0.20`); penalty `-15` when both hospital `< 650m` and park `< 450m`.
5. **`neighbourhood_parks_restoration`:** Park walk (`0.40`, `350–2000m`), low green cooling (`0.30`), Exposure (`0.20`), Heat Hazard (`0.10`); penalties: park `< 450m` & green `> 40` (`-20`), extreme built-up `> 85%` (`-12` max).
6. **`passive_building_cooling`:** Heat Sensitivity (`0.40`), Built-up (`0.30`), Exposure (`0.20`), Heat Hazard (`0.10`); penalty `-20` when built-up `< 35%`.
7. **`blue_green_corridors_lake_restoration`:** Water fraction (`0.50`, `0.5–8.0%`), non-saturated fabric (`0.20`, inv built-up `55–95%`), Sensitivity (`0.15`), Heat Hazard (`0.15`); penalty `-28` when water `< 0.5%`. Strong gate: `water >= 1.5%`.
8. **`green_roofs_walls`:** Hyper-dense built-up (`0.45`, `60–95%`), severe canopy deficit (`0.35`, inv `2–20%`), Sensitivity (`0.20`); penalties: built-up `< 65%` (`-20`), tree `>= 20%` (`-15`). Strong gate: `built >= 78%` & `tree < 12%`.
9. **`shaded_transit_public_spaces`:** Connectivity (`0.35`, `45–95`), Exposure (`0.35`), Heat Hazard (`0.15`), ΔLST (`0.15`); penalties: connectivity `< 40` (`-20`), tree `> 32%` (`-12`).
10. **`cool_pavements_targeted`:** Built-up (`0.35`), ΔLST (`0.35`), Sensitivity (`0.30`), minus `-8` canyon-glare penalty; deliberately capped at `Potential candidate` (`<= 64.0`) pending canyon aspect-ratio audit.

---

## 4. Missing-Data, Evidence Confidence & Feasibility Separation

- **Missing Data:** Never coerced to `0.0`. Missing required inputs return `Insufficient data`, `suitability_score = None`, and `evidence_confidence = "low"`.
- **Evidence Confidence (`high` / `moderate` / `low`):** Determined strictly by indicator availability, minimum valid-area coverage (`>= 90%` vs `60–89%` vs `< 60%`), ward completeness, and small-ward (`< 0.74 km²`) smoothing status.
- **Implementation Feasibility:** Always `unverified_requires_site_audit`, explicitly disclosing that land tenure, roof load capacity, utilities, drainage, and municipal budgets are not observed in ward-level datasets.

---

## 5. Representative Ward Differentiation Results (SSP2-4.5, 2050, April)

| Ward (UID & Corp) | Built-Up | Tree | Water | Park / Hosp Walk | #1 Recommended Intervention | Score & Class | Evidence Confidence |
|---|---:|---:|---:|---:|---|---:|---|
| **Old Guddadahalli** (`central_051`, Central, small) | 97.9% | 1.9% | 0.0% | 987m / 294m | **Green Roofs & Vertical Greening** | 96.6 (`Strong`) | `moderate` *(small ward)* |
| **Kodi Chikkanahalli** (`south_061`, South) | 77.7% | 9.9% | 9.4% | 617m / 618m | **Blue-Green Corridors & Lake Restoration** | 75.5 (`Strong`) | `moderate` |
| **Jnana Bharathi Ward** (`west_024`, West) | 46.1% | 38.7% | 0.1% | 602m / 1110m | **Community Cooling Centres & Preparedness** | 46.1 (`Potential`) | `moderate` |
| **Beguru** (`south_036`, South) | 54.1% | 12.2% | 2.8% | 997m / 1173m | **Urban Tree Planting & Canopy Expansion** | 54.8 (`Potential`) | `high` |
| **Ramaswamy Palya** (`central_001`, Central, small) | 57.9% | 31.6% | 0.0% | 870m / 1024m | **Shaded Transit & Public Spaces** | 66.5 (`Potential`) | `moderate` *(small ward)* |
| **Bapuji Nagara** (`west_089`, West, small) | 97.1% | 2.5% | 0.0% | 1760m / 948m | **Green Roofs & Vertical Greening** | 95.4 (`Strong`) | `moderate` *(small ward)* |

Across the 6 contrasting wards, **5 distinct #1 interventions** emerge naturally from physical ward evidence, while two genuinely similar hyper-dense wards (`central_051` and `west_089`) coherently share `green_roofs_walls` at #1. Across the 25-ward benchmark, distinct top-3 rankings more than doubled (`6` → `13+`).

---

## 6. Advisor Integration & Administrative Geography Guardrails

- Extended [`advisor_evidence.py`](../backend/app/services/advisor_evidence.py) so Gemini and the deterministic fallback receive `suitability_score`, `scoring_breakdown`, `evidence_confidence`, `evidence_confidence_rationale`, `implementation_feasibility_status`, and `lower_rank_explanation` for all 10 interventions without creating a parallel Advisor.
- Actionable intervention screening remains strictly within the 369 GBA ward pipeline; non-GBA metropolitan administrative units (Stage 12.5) retain descriptive climate and environmental profiles without unvalidated GBA intervention extrapolation.

---

## 7. Stage 12.6 Air-Quality Terminology Corrections

- Relabelled CAMS-derived Indian AQI in [`air_quality_intelligence.py`](../backend/app/services/air_quality_intelligence.py) to **`CPCB-method-derived AQI estimate (based on CAMS)`** (never `Indian National AQI (CPCB)` or official CPCB station AQI).
- Corrected inclusive rolling-window math (`end_dt - timedelta(days=span_days - 1)`) so a 365-day rolling archive spans **exactly 365 calendar days inclusive** (`2025-12-26 to 2026-12-25`), labelled **`Rolling 1-Year Seasonal Pattern (CAMS Archive)`** in [`AdminReferenceCard.tsx`](../frontend/components/explore/AdminReferenceCard.tsx) and explicitly distinguished from multi-year ground monitoring in [`advisor_evidence.py`](../backend/app/services/advisor_evidence.py).

---

## 8. Tests, Build & Live Browser QA

- **Backend Tests:** `python -m unittest tests.test_stage127_interventions_and_aq tests.test_stage126_air_quality tests.test_stage125_admin_analytics -v` → **15 / 15 PASSED** in `10.87s`.
- **Frontend Tests:** `node --test` over compiled `frontend/lib/**/*.test.ts` (including [`stage127DifferentiatedInterventions.test.ts`](../frontend/lib/api/__tests__/stage127DifferentiatedInterventions.test.ts)) → **72 / 72 PASSED** in `1.00s`.
- **Production Build:** `npm run build` (`Next.js 16.2.6 Turbopack`) → **SUCCEEDED** (`9 / 9` routes, `0` errors).
- **Live Browser QA (`http://localhost:3000`, 1440×900):** **3 / 3 checks PASSED**, **0 console errors**, **0 HTTP 4xx/5xx**:
  - `central_051` (`Old Guddadahalli`): #1 `Green Roofs` (`96.6`), #4 `Urban Tree Planting` (`79.9`, showing `-14.0` built-up saturation penalty & `Ranked below...`), #10 `Blue-Green Corridors` (`0.0 Limited suitability`) (`C:\Users\theol\.gemini\antigravity\brain\b0dbfe23-fa3e-4118-be1f-970883c846f7\.system_generated\steps\2118\media_0.png`).
  - `south_061` (`Kodi Chikkanahalli`): #1 `Blue-Green Corridors & Lake Restoration` (`75.5 Strong candidate`).
  - `Bangalore (North)` Taluk `Air Quality` tab: verified `CPCB-method-derived AQI estimate (based on CAMS)` and `Rolling 1-Year Seasonal Pattern (CAMS Archive)` (`2025-12-26 to 2026-12-25`, `365d`) (`C:\Users\theol\AppData\Local\Temp\chrome-devtools-mcp-i0dESp\screenshot.png`).

---

## 9. Remaining Limitations & Future Research

- **Unverified Site-Level Feasibility:** All 10 interventions remain screening-level (`unverified_requires_site_audit`) because parcel land tenure, roof structural load/material, underground utilities, street-canyon geometry, hydrological drainage, and municipal budgets are absent from current datasets.
- **No Empirical Cooling-Effect or Cost Models:** Suitability scores reflect indicator alignment only and do not predict °C temperature reductions, energy savings, or health-outcome impacts.
- **Git State:** No changes were committed or pushed.
