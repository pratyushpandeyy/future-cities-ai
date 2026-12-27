# Stage 15–17 — Data Integrity, Ranking & Product Quality Audit Report

**Project:** Future Cities AI (Bengaluru Urban Climate Intelligence Pilot)  
**Scope:** Forensic audit of API ranking convention (Phase A), WorldPop density contrast (Phase B), Evidence Quality status consistency (Phase C), Dossier vs. Comparison parity (Phase D), and compact GBA LISA choropleth (Phase E)  
**Status:** Complete & Verified  

---

## 1. Executive Classification of Findings

| Area | Classification | Summary |
|---|---|---|
| **Phase A — API Ranking (`Sadashiva Nagara`: `56.9/100`, `High`, `#327/369`)** | **Correct, but potentially confusing** | Mathematically exact (`#1 = highest priority`; `High` uses fixed absolute threshold `55–70`, while GBA scores span `50.58–75.92`). Retained formula untouched; added explicit UI convention note. |
| **Phase B — WorldPop Density (`60,820` vs. `494 people/km²`)** | **Correct, scientifically valid** | Exact EPSG:32643 area-weighted mean of linear WorldPop 2020 density (`0` missing cells, `0.0` discrepancy vs. manual calculation across 7 audited wards). Retained exact values; added WorldPop 2020 baseline disclosure. |
| **Phase C — Evidence Quality (`Coverage 100%` alongside `PARTIAL`)** | **Confirmed UI defect** | `WardDossierView.tsx` passed `vulnerability.valid_area_coverage_fraction` (`100%`) alongside `priorityDetail.data_completeness` (`partial`, caused by Accessibility `85.3%` coverage). Fixed with explicit 6-category completeness breakdown. |
| **Phase D — Dossier vs. Comparison Parity (`central_033` vs. `east_010`)** | **Verified consistent (0 defects)** | All 23 comparison rows match individual Ward Attribute Profiles and Stage 6C Ward Details (`0` mismatches). |
| **Phase E — GBA 369-Ward LISA Choropleth** | **Implemented (lightweight SVG)** | Added interactive Daytime/Nighttime SVG choropleth in Insights reusing authoritative Nov 2025 GBA ward boundaries and Stage 16 LISA outputs without duplicating Mapbox. |

---

## 2. Phase A — Adaptation Priority Index Ranking Audit

Audited `Sadashiva Nagara` (`west_050`) under `SSP2-4.5 · 2050 · Apr` against all 369 GBA wards:

- **Ranking direction:** Rank `#1` = **highest** adaptation priority (`west_089` Bapuji Nagara, `75.92/100`, `Very High`); Rank `#369` = **lowest** (`south_052` Talagattapura, `50.58/100`, `Moderate`). Both GBA (`#327/369`) and West Corporation (`#111/112`) rankings use the exact same descending convention.
- **Why `56.92/100` is simultaneously `High` and `#327/369`:**
  - Category bands use **fixed absolute thresholds** (`Very High ≥ 70`, `High 55–70`, `Moderate 40–55`, `Low < 40`).
  - Across all 369 GBA wards under `SSP2-4.5 · 2050 · Apr`, scores span `50.58–75.92` (`p10 = 56.62`, `median = 64.72`, `p90 = 72.21`): `98` Very High, `250` High, `21` Moderate, `0` Low. Thus `56.92` legitimately falls in the `High` absolute band while ranking near the bottom 11% relatively.
- **Monte Carlo consistency (`5,000` Dirichlet(1,1,1,1) draws):** Uses the identical `#1 = highest` convention — median rank `#338`, P10–P90 `#203–#368`, Top-20 frequency `0.0%`, Constrained Dirichlet(10,10,10,10) P10–P90 `#283–#358`.
- **Change made:** Preserved Stage 7 formulas 100% untouched; added `#1 = highest priority · Category uses fixed score bands (≥70 / 55–70 / 40–55 / <40)` directly beneath the rank in [WardAdaptationPrioritySection.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/explore/WardAdaptationPrioritySection.tsx).

---

## 3. Phase B — WorldPop Population Density Audit (7 Wards Verified)

Audited `bengaluru_vulnerability/bengaluru_static_env_h3_r8_v1.parquet` (`population_density_per_km2`, linear `people/km²`, verified `expm1(log1p_population_density_per_km2) == population_density_per_km2` across every cell) aggregated via exact EPSG:32643 `ward_area_weight`:

| Ward UID | Ward Name | Corp | Area (km²) | H3 Cells (Missing) | H3 Range (people/km²) | Manual Weighted Mean | Stage 15 Profile | Stage 6C Detail |
|---|---|---|---:|---:|---:|---:|---:|---:|
| `central_033` | Dharmaraya Swamy Temple Ward | Central | 0.761 | 6 (0) | 52,321 – 66,299 | **60,819.5** | **60,819.5** | **60,819.5** |
| `east_010` | Basavanapura | East | 3.941 | 13 (0) | 127.6 – 1,461.2 | **493.5** | **493.5** | **493.5** |
| `west_050` | Sadashiva Nagara | West | 4.970 | 14 (0) | 14,022 – 63,096 | **27,760.4** | **27,760.4** | **27,760.4** |
| `south_015` | Shakambarinagara | South | 1.726 | 9 (0) | 1,964 – 2,666 | **2,537.1** | **2,537.1** | **2,537.1** |
| `west_025` | Vinayaka Layout | West | 2.575 | 9 (0) | 25,231 – 50,008 | **40,508.3** | **40,508.3** | **40,508.3** |
| `north_020` | Sampigehalli | North | 8.789 | 23 (0) | 355.0 – 14,020 | **9,150.7** | **9,150.7** | **9,150.7** |
| `east_001` | K Narayanapura | East | 4.769 | 16 (0) | 261.4 – 12,735 | **1,082.1** | **1,082.1** | **1,082.1** |

- **Verdict:** Values are **100% mathematically accurate** and faithfully reflect WorldPop 2020 UN-adjusted constrained cells (`central_033` sits in the dense Chickpet/KR Market historic core; `east_010` Basavanapura sits on the outer eastern fringe in the 2020 baseline). No values were altered; added an explicit WorldPop 2020 baseline qualification note in [WardComparisonPanel.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/compare/WardComparisonPanel.tsx).

---

## 4. Phase C — Evidence Quality Status Consistency (Confirmed Defect Fixed)

- **Root Cause:** In `Sadashiva Nagara` (`west_050`), Physical, Thermal (Track B ΔLST), Climate (CMIP6), and Vulnerability (H/E/S) are **100% `complete`**, whereas **Accessibility / Adaptive Capacity (A)** is **`partial` (`85.3%` coverage; 12 complete, 1 partial, 1 unavailable H3 cell)**. Previously, `WardDossierView.tsx` displayed `Coverage 100%` (from vulnerability) next to `PARTIAL` (from API overall completeness).
- **Fix Applied:** Extended [EvidenceQualityStrip.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/explore/EvidenceQualityStrip.tsx) and [WardDossierView.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/neighbourhood/WardDossierView.tsx) to show `Min. category coverage` alongside `Overall: <status>` plus explicit per-category badges (`Physical`, `Thermal`, `Climate`, `Vulnerability`, `Accessibility`, `Interventions`), making it immediately clear *which* category causes a `partial` overall status.

---

## 5. Phase D — Dossier vs. Comparison Consistency

Cross-checked all **23** comparison rows for `central_033` (Dharmaraya Swamy Temple Ward) vs. `east_010` (Basavanapura) between `GET /api/urban-attributes/compare`, `GET /api/urban-attributes/wards/{uid}`, and `GET /api/urban-wards/{uid}`:
- **0 mismatches** across all 23 metrics (morphology, land cover, terrain, population density, Track B ΔLST, VIIRS day/night LST, vulnerability, and accessibility).

---

## 6. Phase E — Compact GBA Ward LISA Choropleth

Added [GbaLisaClusterMap.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/insights/GbaLisaClusterMap.tsx), mounted inside [SpatialHeatIntelligenceSection.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/insights/SpatialHeatIntelligenceSection.tsx):
- Renders all 369 authoritative GBA ward polygons via lightweight cosine-projected SVG (zero new dependencies, zero Mapbox duplication).
- Provides a **Daytime VIIRS LST / Nighttime VIIRS LST** toggle, 5-class LISA legend (`HH`, `LL`, `HL`, `LH`, `NS`), hover ward inspector (`Local I`, `p`, `BH-FDR q`, `LST`), click-through to Ward Dossier, and explicit non-causal + sample-size disclosures (`n=369`, 499 conditional permutations).

---

## 7. Phase F — Verification & Remaining Limitations

- **Backend Regression Suite:** **69 / 69 passed** in `32.59s` (including new Phase A/B/D assertions in [test_stage17_adaptation_decision.py](file:///c:/Users/theol/future-cities-ai/backend/tests/test_stage17_adaptation_decision.py)).
- **Frontend Regression Suite:** **93 / 93 passed** in `1.67s` (including new Phase A/C/E assertions in [stage1516FrontendIntegration.test.ts](file:///c:/Users/theol/future-cities-ai/frontend/lib/api/__tests__/stage1516FrontendIntegration.test.ts)).
- **Next.js Production Build (`npm run build`):** Compiled, type-checked, and prerendered all 9 routes cleanly (exit code `0`); live Next.js server restarted with updated build.
- **Intentionally Unchanged:** Stage 7 API formula & fixed thresholds, WorldPop 2020 linear density values, Stage 12.7 suitability scores, and Stage 16 LISA statistics.
- **Remaining Limitations:** WorldPop 2020 baseline does not reflect post-2020 eastern peri-urban residential growth; fixed API score thresholds place most Bengaluru wards in `High`/`Very High` under 2050 SSP2-4.5 heat hazard.
