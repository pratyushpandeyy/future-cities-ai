# Future Cities AI — Scientific Methodology, Provenance & Limitations

This document consolidates the scientific methodology, data provenance, and explicit boundaries of the Bengaluru Greater Bengaluru Authority (GBA) 369-ward climate adaptation decision-support MVP (Stages 1–10).

---

## 1. Epistemic Classification Table

| Layer / Output | Epistemic Class | Source / Method | What It Establishes | What It Does NOT Establish |
|---|---|---|---|---|
| **GBA 369-Ward Boundaries & Crosswalk** | **Measured / Administrative** | Govt. of Karnataka UDD Gazette (Nov 19 / Dec 1, 2025) via OpenCity/BharAtlas; exact EPSG:32643 intersection with H3 r8 | Official 369 wards across 5 corporations (`717.21 km²`); exact area weights (`2,969` pairs) | Does not create sub-H3-r8 resolution for the `124` wards `< 0.737 km²` |
| **Land Cover Fractions** | **Measured (Remote Sensing)** | ESA WorldCover 2021 v200 (10m zonal pixel aggregation) | Tree canopy separated from built-up, cropland, grassland, shrubland, bare land, water | Does not measure vacant public land ownership, tree height, or 2026 land-use changes |
| **Population Density** | **Model-Derived Baseline** | WorldPop 2020 UN-adjusted (~100m native) | Contextual baseline population density (`people/km²`) & `0–100` exposure index | NOT official census ward headcounts; NOT future demographic projections |
| **Track B Daytime ΔLST** | **Model-Derived (ML)** | Frozen CatBoost (`track_b_static_v1`, 13 features) trained on 19 Landsat 8/9 C2 L2 scenes (2021–2025 Mar–May) | Scene-relative daytime surface temperature anomaly (~10:30 AM LST) vs. Bengaluru terrestrial median | NOT 2m air temperature, NOT UTCI/human thermal comfort, NOT future climate, NOT causal cooling |
| **CMIP6 Macro-Climate** | **Projected (Climate Model)** | WorldClim v2.1 downscaled CMIP6 (4 SSPs × 3 GCMs: MPI-ESM1-2-HR, MIROC6, CNRM-CM6-1; 2.5 arc-min / ~4.5 km) | 20-year regional climatology (`tmax`, `tmin`, `prec`) and 3-GCM subset spread | NOT deterministic forecasts; NOT independent 800m H3 or ward-scale climate projections |
| **Live Weather & Air Quality** | **Gridded Live Estimate** | Open-Meteo NWP (~1–11 km) & Copernicus CAMS (~10–40 km) | Current gridded atmospheric context | NOT in-situ street-level or H3-cell ground sensors |
| **Green Cooling & Walking Access** | **Proxy Indicator** | ESA WorldCover 2021 + offline 2026 OSM walking graph & parks/hospitals | Proxy for vegetative cooling & pedestrian network proximity | NOT direct household heat coping capacity, park shade quality, or clinic bed capacity |
| **Adaptation Priority Index (API)** | **Normative Composite Index** | `0.25H + 0.25E + 0.25S + 0.25A` (excludes Composite Thermal Vulnerability); operational thresholds (`≥70 / ≥55 / ≥40 / <40`) | Transparent decision-support screening & Monte Carlo weight-sensitivity analysis | NOT empirically calibrated weights; NOT mortality/morbidity prediction; NOT optimal budget allocation |
| **Intervention Suitability** | **Deterministic Screening** | Rule-based evaluation of 10 interventions (`gba_interventions_v1.0`) grounded in IPCC/UNEP/WHO/NDMA/peer-reviewed sources | Qualitative alignment (`Strong` / `Potential` / `Limited` / `Insufficient data`) + missing feasibility checklist | NOT expected °C cooling reduction; NOT engineering/land/budget feasibility approval |
| **AI Advisor Narrative** | **AI / Rule Synthesis** | Grounded synthesis over structured Stage 6–8 evidence + local RAG + clickable institutional citations | Structured explanation, comparison, and caveat communication | NOT independent scientific evidence |
| **Unavailable Data** | **Explicitly Unavailable** | Building heights/roof materials, cadastral land ownership, indoor cooling/AC, household income, epidemiological outcomes, hydrological flood depth | Surfaced explicitly under *Missing Information Before Decision* | Never fabricated or silently coerced to `0.0` |

---

## 2. Layer-by-Layer Scientific Details

### A. Climate Projections (CMIP6)
- Four SSPs (`SSP1-2.6`, `SSP2-4.5`, `SSP3-7.0`, `SSP5-8.5`), three GCMs (`MPI-ESM1-2-HR`, `MIROC6`, `CNRM-CM6-1`) plus 3-GCM subset median, four 20-year periods (`2021–2040` through `2081–2100`), 12 months.
- Native spatial resolution is **2.5 arc-minutes (~4.5 km)**. Sampling onto H3 r8 (~0.74 km²) or aggregating to GBA wards summarizes overlapping regional pixels without creating independent micro-climate projections.

### B. Remote Sensing & Frozen ML Models (Track A & Track B)
- **Target:** Scene-relative daytime Landsat 8/9 Collection 2 Level-2 `ST_B10` anomaly (`ΔLST`, °C relative to Bengaluru terrestrial scene median at ~10:30 AM local solar time).
- **Track A (`track_a_nowcasting_v1`):** 12 features (Core-8 + 4 scene-relative optical anomalies) for incoming satellite scenes.
- **Track B (`track_b_static_v1`):** 13 features (Core-8 + Terrain-5) frozen static baseline served across 4,702 eligible terrestrial H3 r8 cells (`water_fraction < 0.20`). Track B is strictly independent of CMIP6 SSP controls.
- Native Landsat TIRS resolution is ~100m (delivered resampled to 30m); 30m pixels are not independent thermal observations.

### C. Vulnerability Dimensions & Adaptation Priority Index (API)
- Baseline formula: `API = 0.25*H + 0.25*E + 0.25*S + 0.25*A` on `0–100`.
- `A` (Adaptive Capacity Deficit) inverts beneficial resilience proxies: `0.50*(100 - green_cooling) + 0.50*(100 - network_accessibility)`.
- `Composite Thermal Vulnerability` is strictly excluded as an API input to prevent double counting.
- **Equal weighting** is an initial transparent normative assumption (not empirically calibrated).
- **Sensitivity analysis (3 separate dimensions of uncertainty):**
  1. **Level 1 (6 predefined weighting scenarios):** Deterministic fixed-`k` (`k=20`) Jaccard (`0.6000`–`1.0000`) & Spearman (`0.9726`–`0.9993`).
  2. **Level 2 (Monte Carlo):** `5,000` runs `Dirichlet(1,1,1,1)` (`seed=42`, broad uniform exploration of the weight simplex) and `5,000` runs `Dirichlet(10,10,10,10)` (`seed=142`, narrower perturbation concentrated around equal weighting). Neither is a formal worst-case optimisation or proof of policy-optimal weights.
  3. **Level 3 (Climate-scenario sensitivity):** Separate evaluation across all 4 SSPs and 3 GCMs.
- **Missing data:** Coverage uses total EPSG:32643 ward area as denominator. Partial wards (`102/369`, mostly peripheral OSM accessibility coverage) are explicitly flagged rather than excluded or zero-filled.
- **Correlations:** Correlations between API and its own components (`H, E, S, A`) are mechanically influenced by the additive formula and must not be interpreted as independent feature importance or causal effects.

### D. Intervention Intelligence & Integrated AI Advisor
- Ten interventions (`gba_interventions_v1.0`) evaluated deterministically via indicator-specific rules into qualitative categories (`Strong candidate`, `Potential candidate`, `Limited suitability`, `Insufficient data`).
- Every intervention preserves institutional source provenance (IPCC AR6 WGII Ch. 6, UNEP, WHO, NDMA India, UN-Habitat, Bowler et al. 2010, Santamouris 2014) with clickable URLs/DOIs.
- The Advisor separates empirical/modelled data, deterministic screening, published literature, and AI synthesis, and refuses unsupported quantitative claims (°C cooling reductions, mortality reductions, ward headcounts, or financial costs).
