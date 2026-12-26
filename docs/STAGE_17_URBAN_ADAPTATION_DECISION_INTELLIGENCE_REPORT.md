# Stage 17 — Urban Adaptation Decision Intelligence Report

**Project:** Future Cities AI (Bengaluru Urban Climate Intelligence Pilot)  
**Stage:** 17 — Unified Ward Adaptation Decision Synthesis, Evidence-Linked Intervention Matching, Decision Comparison & Advisor Integration  
**Status:** Complete & Verified  

---

## 1. Phase A — Audit of Existing Decision-Support Components

Stage 17 reuses all existing verified services without duplicating logic, altering Stage 7 vulnerability/priority formulas, or modifying Stage 12.7 intervention suitability scores:

- **Stage 6C (`urban_ward_aggregation.py`):** Ward vulnerability, CMIP6 macro heat hazard, Track B ΔLST, Stage 3 walking-network accessibility.
- **Stage 7 (`adaptation_prioritisation.py`):** Equal-weight normative Adaptation Priority Index (API) and Monte Carlo rank robustness.
- **Stage 12.7 (`intervention_intelligence.py`):** 10-intervention evidence catalogue with strictly separate suitability (`0–100`), evidence confidence, and feasibility proxy (`unverified_requires_site_audit`).
- **Stage 14.3 (`postgis_proximity_service.py`):** Ward-contained parks, healthcare facilities, and CAAQMS stations (explicitly distinguished from Stage 3 walking distances).
- **Stage 15 (`urban_attribute_intelligence.py`):** Ward physical attribute profile (OSM morphology, ESA WorldCover 2021, Copernicus GLO-30 terrain, WorldPop 2020 linear density) and city-ward medians.
- **Stage 16 (`spatial_heat_analysis.py`):** Anselin LISA daytime/nighttime spatial cluster classifications (`HH`, `LL`, `HL`, `LH`, `NS`) and spatial autocorrelation diagnostics.

---

## 2. Phases B & C — Unified Ward Evidence Synthesis & Intervention Matching

Implemented in [adaptation_decision_intelligence.py](file:///c:/Users/theol/future-cities-ai/backend/app/services/adaptation_decision_intelligence.py) and exposed via [adaptation_decision.py](file:///c:/Users/theol/future-cities-ai/backend/app/api/routes/adaptation_decision.py):

1. `GET /api/adaptation-decision/wards/{ward_uid}?year=2050&scenario=ssp245&month=4`
   - Assembles **Climate & Thermal Context** (CMIP6 hazard, Composite Vulnerability, VIIRS day/night LST, Landsat Track B ΔLST), **Urban Characteristics** (11 physical attributes), **Spatial LISA Cluster Context** (daytime & nighttime regime classification), **Infrastructure Context** (Stage 3 walking distances + Stage 14.3 contained parks/healthcare/AQ stations), and **Data Confidence / Unresolved Questions**.
   - Preserves source, observation/projection period, native spatial resolution, coverage, missingness, and epistemic class (`observed_or_mapped`, `model_derived`, `projected_climatology`, `normative_index`) on every evidence item.
   - Enriches all 10 Stage 12.7 interventions with supporting Stage 15 observed physical attributes, Stage 13/16 daytime/nighttime thermal & LISA context, vulnerability dimensions, and explicit cautions/missing-data notes while keeping **Suitability**, **Confidence**, and **Feasibility Proxy** strictly separate and leaving all Stage 12.7 scores 100% unchanged.
2. `GET /api/adaptation-decision/compare?ward_a=...&ward_b=...`
   - Compares two GBA wards across Adaptation Priority, CMIP6 heat hazard, day/night VIIRS LST, Track B ΔLST, urban morphology, vegetation/land cover, population exposure, accessibility, parks/healthcare inventory, LISA clusters, and all 10 Stage 12.7 intervention suitability scores, with a concise factual explanation of why leading screening options differ.

---

## 3. Phases D, E & F — Ward Dossier, Comparison & AI Advisor Integration

- **Ward Adaptation Dossier (Phase D):** Created [adaptationDecisionClient.ts](file:///c:/Users/theol/future-cities-ai/frontend/lib/api/adaptationDecisionClient.ts) and [WardAdaptationDecisionSection.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/neighbourhood/WardAdaptationDecisionSection.tsx), mounted inside [WardDossierView.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/neighbourhood/WardDossierView.tsx).
- **Ward Comparison for Decision-Making (Phase E):** Extended [WardComparisonPanel.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/compare/WardComparisonPanel.tsx) with LISA spatial cluster badges, API priority summary, *"Why Leading Adaptation Screening Options Differ"*, and the 10-intervention side-by-side suitability table.
- **Advisor Integration (Phase F):** Extended `AdvisorStructuredEvidence` in [advisor_evidence.py](file:///c:/Users/theol/future-cities-ai/backend/app/services/advisor_evidence.py) with `adaptation_decision_intelligence` and surfaced grounded thermal regime, infrastructure counts, top screening hypotheses (with separate suitability/confidence/feasibility), and strict non-causal/no-cooling-estimate guardrails in [ai_explanation.py](file:///c:/Users/theol/future-cities-ai/backend/app/services/ai_explanation.py).

---

## 4. Phase G — Verification & Non-Negotiable Constraints

- **No new opaque composite score** introduced; Stage 7 API and Stage 12.7 suitability formulas verified 100% preserved by unit test assertions.
- **Zero cooling °C, cost, mortality, or ROI estimates** invented; all intervention recommendations are explicitly framed as screening hypotheses requiring site-level audits.
- **Backend tests:** [test_stage17_adaptation_decision.py](file:///c:/Users/theol/future-cities-ai/backend/tests/test_stage17_adaptation_decision.py) (3/3 passed; `/api/adaptation-decision/wards/central_033` 45 ms, `/compare` 56 ms) + full Stages 3–16 regression suite (65/65 passed) — **68 / 68 passed**.
- **Frontend tests:** [stage17AdaptationDecision.test.ts](file:///c:/Users/theol/future-cities-ai/frontend/lib/api/__tests__/stage17AdaptationDecision.test.ts) + all prior suites — **89 / 89 passed** in `1.18s`.
- **Next.js production build (`npm run build`):** compiled, type-checked, and prerendered all 9 routes cleanly (exit code `0`).
