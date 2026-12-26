# Stage 16 — Spatially Robust Urban Heat Analysis Report

**Project:** Future Cities AI (Bengaluru Urban Climate Intelligence Pilot)  
**Stage:** 16 — Spatial Autocorrelation, Urban vs. Peri-Urban Stratification, Spatial Block Bootstrap & Advisor Integration  
**Status:** Complete & Verified  

---

## 1. Phase A — Audit of Existing Spatial Support & Stage 15 Outputs

Before implementing Stage 16, all existing spatial assets and Stage 15 aggregation pipelines were audited:

1. **GBA 369-Ward Spatial Graph:** Official November 2025 GBA ward polygons (`bengaluru_gba_369_wards_v1.geojson`) form a fully connected Queen-contiguity graph with **0 islands**, minimum 2 neighbors, median 6 neighbors, and maximum 15 neighbors.
2. **Native VIIRS Pixel Spatial Graph:** Across the 4,752 metropolitan H3 r8 cells, **523 native VIIRS pixels** are shared by 2–3 H3 cells, collapsing to **4,217 unique native VIIRS pixels** (`viirs_pixel_id`). Their native sinusoidal `(viirs_pixel_row, viirs_pixel_col)` 8-neighbor Queen-contiguity grid has **0 islands**, minimum 3 neighbors, and median 8 neighbors.
3. **Prior Gaps Addressed by Stage 16:** Stage 15 reported unadjusted Pearson/Spearman correlations without spatial autocorrelation diagnostics (Moran's I / LISA), without spatially blocked confidence intervals, without multiple-comparison FDR correction, and without empirical stratification of the daytime correlation reversal.

---

## 2. Phase B — Spatial Autocorrelation Diagnostics (Global Moran's I & Anselin LISA)

Implemented in [spatial_heat_analysis.py](file:///c:/Users/theol/future-cities-ai/backend/app/services/spatial_heat_analysis.py) (`GET /api/spatial-heat/autocorrelation`) using row-standardized Queen contiguity matrices and 499 seeded permutations + Benjamini–Hochberg FDR correction:

### Global Moran's I Results (All 6 Variables, 499 Permutations)

| Variable | GBA Wards ($n=369$, Queen) | GBA $z$-score | GBA Perm. $p$ / FDR $q$ | Metro Unique VIIRS Pixels ($n \le 4,217$, 8-Nbr) | Metro $z$-score |
|---|---:|---:|---:|---:|---:|
| VIIRS Daytime LST (°C) | **`+0.6449`** | `+21.25` | `0.0020` / `0.002` | **`+0.6487`** | `+80.70` |
| VIIRS Nighttime LST (°C) | **`+0.7268`** | `+22.86` | `0.0020` / `0.002` | **`+0.8809`** | `+110.50` |
| Building Footprint Coverage (%) | **`+0.7082`** | `+22.93` | `0.0020` / `0.002` | **`+0.8440`** | `+111.02` |
| Built-Up Land Cover (%) | **`+0.6179`** | `+20.11` | `0.0020` / `0.002` | **`+0.8190`** | `+109.12` |
| Tree Cover (%) | **`+0.5297`** | `+17.00` | `0.0020` / `0.002` | **`+0.5175`** | `+67.57` |
| Population Density (`people/km²`) | **`+0.8863`** | `+28.15` | `0.0020` / `0.002` | **`+0.8917`** | `+114.11` |

*Implication:* All six variables exhibit **strong positive spatial autocorrelation** ($I = +0.52$ to $+0.89$, $p = 0.002$). Naive i.i.d. $p$-values therefore overstate effective sample size, motivating spatially blocked inference (Phase D).

### Local Moran's I (Anselin LISA, 369 GBA Wards, 499 Conditional Permutations)
- **VIIRS Daytime LST:** `57 HH` (warm clusters), `53 LL` (cool clusters), `3 HL` spatial outliers, `0 LH`, `256 NS` (`46` strictly BH-FDR significant at $q < 0.05$).
- **VIIRS Nighttime LST:** `56 HH` (warm clusters), `57 LL` (cool clusters), `3 HL` spatial outliers, `0 LH`, `253 NS` (`60` strictly BH-FDR significant at $q < 0.05$).

---

## 3. Phase C — Urban vs. Peri-Urban Analysis & Daytime Reversal

Implemented in `GET /api/spatial-heat/urban-peri-urban` on all **4,217 unique native VIIRS pixels** using two transparent, pre-existing stratifications (official GBA municipal boundary and ESA WorldCover 2021 built-up thresholds: `≥50%`, `15–50%`, `<15%`):

| Stratum | Unique Pixels | Built-Up Med. | Cropland Med. | Tree Med. | Day LST Med. | Night LST Med. | Within Built↔Day $\rho$ | Within Tree↔Day $\rho$ |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **Inside GBA Limits** | 926 | 62.1% | 4.6% | 16.3% | **36.79 °C** | **20.81 °C** | — | — |
| **Outside GBA Limits** | 3,291 | 4.9% | 49.7% | 10.3% | **38.48 °C** | **18.99 °C** | — | — |
| **Urban Core ($\ge 50\%$ Built)** | 690 | 74.7% | 3.2% | 12.3% | 37.04 °C | 21.03 °C | `+0.088` | `-0.453` |
| **Peri-Urban (15–50% Built)** | 846 | 26.4% | 32.3% | 13.9% | 37.77 °C | 19.61 °C | `-0.259` | `-0.641` |
| **Rural / Cropland ($< 15\%$ Built)** | 2,681 | 3.3% | 53.9% | 10.4% | 38.49 °C | 18.88 °C | `+0.056` | `-0.555` |

**Empirical Finding:** The daytime built-up correlation reversal between GBA wards ($\rho = +0.45$) and the pooled metropolitan footprint ($\rho = -0.25$) is consistent with a **compositional shift (Simpson's paradox)**: outside-GBA pixels are ~50% cropland with lower tree canopy and sit **+1.69 °C warmer in daytime** (`38.48` vs. `36.79 °C`), driving a strong positive cropland–daytime LST association ($\rho = +0.62$). At night, the thermal contrast flips cleanly: GBA is **+1.82 °C warmer** (`20.81` vs. `18.99 °C`), so built-up–nighttime associations remain strongly positive across both scopes.

*Classification disclosure:* No official government urban/peri-urban zoning dataset exists in local assets; strata use transparent administrative and WorldCover thresholds and cannot isolate individual radiative or aerodynamic cooling mechanisms.

---

## 4. Phase D — Spatially Robust Attribute–Temperature Relationships

Implemented in `GET /api/spatial-heat/robust-relationships` using **spatial block bootstrap** (300 resamples over contiguous H3 resolution-6 spatial blocks, ~36 km²; 28 blocks in GBA), **2.5%–97.5% outlier trimming**, **stratum demeaning** (within the 5 GBA Corporations or within WorldCover urban/peri-urban/rural strata), and **BH-FDR $q$-values**:

### Headline GBA Wards Results (`n = 369`, `28` H3 r6 Spatial Blocks)

| Attribute | Thermal Target | Raw $\rho$ | Trimmed $\rho$ | Corp-Stratified $\rho$ | 95% Spatial Block CI | Effect Size | Persists? |
|---|---|---:|---:|---:|---:|---|---|
| Building Footprint (%) | VIIRS Daytime LST | `+0.366` | `+0.317` | `+0.319` | `[+0.116, +0.474]` | Moderate | **Yes** |
| Building Footprint (%) | VIIRS Nighttime LST | **`+0.817`** | `+0.783` | `+0.792` | **`[+0.749, +0.856]`** | Strong | **Yes** |
| Built-Up Land Cover (%) | VIIRS Daytime LST | `+0.452` | `+0.401` | `+0.417` | `[+0.287, +0.552]` | Moderate | **Yes** |
| Built-Up Land Cover (%) | VIIRS Nighttime LST | **`+0.820`** | `+0.774` | `+0.775` | **`[+0.747, +0.868]`** | Strong | **Yes** |
| Tree Cover (%) | VIIRS Daytime LST | **`-0.612`** | `-0.524` | `-0.575` | **`[-0.709, -0.473]`** | Strong | **Yes** |
| Tree Cover (%) | VIIRS Nighttime LST | **`-0.670`** | `-0.624` | `-0.586` | **`[-0.744, -0.533]`** | Strong | **Yes** |

All six headline GBA relationships remain directionally consistent and statistically persistent after accounting for spatial clustering (H3 r6 block bootstrap), extreme outliers (2.5%–97.5% trimming), corporation-level mean differences, and BH-FDR multiple comparisons.

---

## 5. Phases E & F — Insights Frontend & AI Advisor Integration

- **Insights UI:** Added [spatialHeatClient.ts](file:///c:/Users/theol/future-cities-ai/frontend/lib/api/spatialHeatClient.ts) and [SpatialHeatIntelligenceSection.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/insights/SpatialHeatIntelligenceSection.tsx), mounted inside [InsightsWorkspace.tsx](file:///c:/Users/theol/future-cities-ai/frontend/components/insights/InsightsWorkspace.tsx), surfacing Global Moran's I, GBA LISA Daytime vs. Nighttime cluster summaries (with direct Dossier links), Urban vs. Peri-Urban compositional comparison, and Spatially Block-Bootstrapped relationships.
- **Advisor Integration:** Extended `AdvisorStructuredEvidence` in [advisor_evidence.py](file:///c:/Users/theol/future-cities-ai/backend/app/services/advisor_evidence.py) with `spatial_heat_analysis` (via `build_advisor_spatial_heat_evidence(ward_uid)`), and surfaced grounded Stage 16 Moran's I, ward LISA cluster context, urban/peri-urban reversal evidence, and explicit non-causal limitations in [ai_explanation.py](file:///c:/Users/theol/future-cities-ai/backend/app/services/ai_explanation.py).

---

## 6. Verification & Limitations

- **Backend tests:** [test_stage16_spatial_heat_analysis.py](file:///c:/Users/theol/future-cities-ai/backend/tests/test_stage16_spatial_heat_analysis.py) + full Stages 3–15 regression suite — **65 / 65 passed** in `27.06s`.
- **Frontend tests:** [stage16SpatialHeat.test.ts](file:///c:/Users/theol/future-cities-ai/frontend/lib/api/__tests__/stage16SpatialHeat.test.ts) + all existing frontend suites — **87 / 87 passed** in `958 ms`.
- **Production build:** `npm run build` compiled, type-checked, and prerendered all 9 routes cleanly (exit code `0`).
- **Key limitations:** Observational cross-sectional associations only (no causal attribution or cooling predictions); radiative surface skin temperature (LST) is distinct from 2m air temperature and UTCI; ESA WorldCover 2021 cropland does not distinguish irrigated crops from dry seasonal fallow land.
