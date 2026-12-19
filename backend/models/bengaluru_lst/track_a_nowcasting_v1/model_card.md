# Model Card — Bengaluru Daytime ΔLST Satellite-Backed Nowcasting Model (Track A) (`track_a_nowcasting_v1`)

*Created UTC: 2026-12-18T15:23:27.692750+00:00 | Binary SHA-256: `876c3159f8de1e1e8f55f52f7630b29ec6328a6000fac2c60fa720196fbdc2ea`*

## Mandatory Scientific Disclaimers

- Predicts daytime Landsat land-surface temperature anomaly (ΔLST, scene-relative at ~10:30 AM local solar time, ~100 m native TIRS resolution resampled to 30 m and aggregated to H3 r8), NOT 2-metre air temperature, UTCI, or human thermal comfort.
- Requires scene-matched satellite optical imagery (Landsat C2 L2 SR_B2..SR_B7) and incoming-scene terrestrial reference medians. Not an all-weather predictor and not a future climate scenario predictor.

## Intended Use & Out-of-Scope Uses

- **Intended use:** Spatial nowcasting and gap-filling of daytime Landsat land-surface temperature anomaly (ΔLST) across Bengaluru H3 r8 cells when a clear incoming Landsat 8/9 optical overpass (SR_B2..SR_B7) is available to compute citywide terrestrial medians.
- **Out-of-scope uses:**
  - Future-climate projection or multi-decade scenario forecasting.
  - Causal estimation of urban cooling interventions (e.g., planting trees).
  - Direct proxy for 2-metre air temperature, wet-bulb temperature, or UTCI.
  - Cloud-covered or partial-coverage scenes where terrestrial reference medians cannot be reliably estimated.

## Feature Selection Rationale

Selected Candidate A2 (12 features: Core 8 + Scene-Relative Optical 4) over Candidate A1 (16 features: Core 8 + Raw Optical 4 + Scene-Relative Optical 4) under the parsimony principle. On Combined 2025 deployment-reference validation, A1 vs A2 RMSE is virtually tied (1.7555 vs 1.7582°C, Δ = 0.0027°C; A2 has higher Spearman 0.7118 vs 0.7110 and wins Fold 2 by 0.0274°C). On Buffered Spatial r5, A2 is within 0.0191°C (1.7554 vs 1.7363°C) while eliminating four severe collinear raw/delta pairs (r = 0.89–0.98) that caused fold-to-fold SHAP instability.

## Frozen Feature Schema (Exact Order)

| Index | Feature | Role / Source |
|---:|---|---|
| 0 | `tree_cover_fraction` | ESA WorldCover 2021 10m zonal fraction (class 10) |
| 1 | `built_up_fraction` | ESA WorldCover 2021 10m zonal fraction (class 50) |
| 2 | `cropland_fraction` | ESA WorldCover 2021 10m zonal fraction (class 40) |
| 3 | `grassland_fraction` | ESA WorldCover 2021 10m zonal fraction (class 30) |
| 4 | `shrubland_fraction` | ESA WorldCover 2021 10m zonal fraction (class 20) |
| 5 | `bare_land_fraction` | ESA WorldCover 2021 10m zonal fraction (class 60) |
| 6 | `water_fraction` | ESA WorldCover 2021 10m zonal fraction (class 80) |
| 7 | `log1p_population_density_per_km2` | WorldPop 2020 constrained 100m log1p(density/km^2); native NaN preserved |
| 8 | `delta_ndvi` | Incoming-scene terrestrial-centered NDVI anomaly (SR_B5, SR_B4) |
| 9 | `delta_ndbi` | Incoming-scene terrestrial-centered NDBI anomaly (SR_B6, SR_B5) |
| 10 | `delta_mndwi` | Incoming-scene terrestrial-centered MNDWI anomaly (SR_B3, SR_B6) |
| 11 | `delta_albedo` | Incoming-scene terrestrial-centered Liang (2001) shortwave albedo anomaly |

## Validation Performance (Reproduced from Serialized `.cbm` Binaries)

| Validation Protocol | RMSE (°C) | MAE (°C) | R² | Within-Scene Spearman ρ | Within-Scene MC-RMSE (°C) |
|---|---:|---:|---:|---:|---:|
| buffered_spatial_r5_inductive | 1.7554 | 1.3192 | 0.6099 | 0.7755 | 1.7499 |
| combined_2025_deployment_reference | 1.7582 | 1.3494 | 0.4592 | 0.7118 | 1.7494 |
| combined_2025_strict_historical_fallback_diagnostic | 2.0379 | 1.5651 | 0.2735 | 0.7097 | 1.6967 |

### Fold-Level RMSE (°C) — Buffered Spatial `r5` (Inductive, 2-Ring Buffer)

| Fold | Val Rows | RMSE (°C) | MAE (°C) | R² | Spearman ρ |
|---:|---:|---:|---:|---:|---:|
| 0 | 15840 | 1.5507 | 1.1792 | 0.6309 | 0.8156 |
| 1 | 15935 | 1.7029 | 1.2849 | 0.6515 | 0.8133 |
| 2 | 15881 | 1.8101 | 1.3437 | 0.5267 | 0.7581 |
| 3 | 16108 | 1.9605 | 1.4325 | 0.5326 | 0.7380 |
| 4 | 15771 | 1.7234 | 1.3539 | 0.6096 | 0.8293 |

## Empirical OOF Residual Breakdown by Dominant Land Cover

> *Note: These are empirical out-of-fold validation statistics on Buffered Spatial `r5` (`n = 79,535`), NOT calibrated prediction intervals.*

| Dominant Land Cover | OOF N | RMSE (°C) | MAE (°C) | Bias (°C) | Empirical P05 (°C) | Empirical P95 (°C) |
|---|---:|---:|---:|---:|---:|---:|
| `bare_sparse_vegetation` | 172 | 2.0908 | 1.5854 | +0.7876 | -2.0667 | +3.2124 |
| `built_up` | 16773 | 1.4071 | 1.1046 | -0.0036 | -2.4466 | +2.0725 |
| `cropland` | 47852 | 1.7959 | 1.3314 | +0.0049 | -2.6857 | +3.0403 |
| `grassland` | 2158 | 2.2156 | 1.7290 | +0.3897 | -2.9329 | +3.8814 |
| `shrubland` | 6658 | 1.9671 | 1.5236 | +0.0812 | -2.9702 | +3.4645 |
| `tree_cover` | 5922 | 1.8577 | 1.4414 | +0.1825 | -2.7204 | +3.5171 |

## Known Failure Modes & Scientific Limitations

- Degrades by ~0.28°C if incoming-scene terrestrial optical medians are unavailable and substituted with historical medians (blocked by inference contract).
- Higher residuals in peri-urban cropland/grassland/shrubland fringes (RMSE ~1.8–2.2°C) than dense urban built-up cells (RMSE ~1.2–1.35°C).
- Degraded accuracy in late-May partial-cloud / convective shower scenes (e.g. LC09_20240505, RMSE ~2.9°C).
- Temporal mismatch between static WorldCover 2021 / WorldPop 2020 and rapid 2021-2025 peri-urban construction.

## Provenance, Final Fitting Procedure & Runtime Contract

- **Feature schema version:** `bengaluru_lst_track_a_schema_v1`
- **Source dataset (repo-relative):** `backend/data/cache/lst/bengaluru/ml/stage5b_morphology/bengaluru_lst_ml_dataset_r8_stage5b.parquet`
- **Final fitting procedure:** The frozen `model.cbm` binary is a **final production refit** trained on all **`79,535` eligible terrestrial observations** (`2021–2025`, pre-monsoon March–May, `4,702` unique H3 `r8` cells, `19` Landsat 8/9 scenes — **including `17,603` observations from `2025`**; `462` water-heavy rows with `water_fraction >= 0.20` excluded).
- **Separation from validation:** All reported validation metrics above were estimated separately using out-of-fold models (5-fold Buffered Spatial `r5` with 2-ring buffer, and 5-fold Combined 2025 Spatio-Temporal trained strictly on `2021–2024` excluding all `2025` rows and held-out `r5` groups), not from this final full-dataset refit.
- **Terrestrial reference rule:** `is_terrestrial_baseline_cell == True` (fallback `water_fraction < 0.20` when flag is omitted).
- **Model binary:** `backend/models/bengaluru_lst/track_a_nowcasting_v1/model.cbm` (`85368` bytes, SHA-256 `876c3159f8de1e1e8f55f52f7630b29ec6328a6000fac2c60fa720196fbdc2ea`)
- **Inference helper:** `backend/app/services/urban_lst_inference.py::TrackANowcastingPredictor`
