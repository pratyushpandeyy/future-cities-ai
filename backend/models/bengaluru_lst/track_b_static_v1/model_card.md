# Model Card — Bengaluru Daytime ΔLST Static Structural Baseline Model (Track B) (`track_b_static_v1`)

*Created UTC: 2026-12-18T15:23:27.692750+00:00 | Binary SHA-256: `06f6933fd3fc44bd742dfc81064bc285289feca38f718fd8b749c47dd861bc0c`*

## Mandatory Scientific Disclaimers

- Predicts daytime Landsat land-surface temperature anomaly (ΔLST, scene-relative at ~10:30 AM local solar time, ~100 m native TIRS resolution resampled to 30 m and aggregated to H3 r8), NOT 2-metre air temperature, UTCI, or human thermal comfort.
- Static structural/planning baseline trained on 2021-2025 daytime Landsat ΔLST. Not a causal intervention model and not a validated future climate forecasting model.

## Intended Use & Out-of-Scope Uses

- **Intended use:** Static structural baseline estimating typical pre-monsoon daytime Landsat ΔLST patterns across Bengaluru H3 r8 cells without requiring real-time satellite optical imagery.
- **Out-of-scope uses:**
  - Validated future-climate forecasting.
  - Causal simulation of urban planning interventions (e.g., densification, tree planting).
  - Direct proxy for 2-metre air temperature, wet-bulb temperature, or UTCI.

## Feature Selection Rationale

Frozen with 13 features (Core 8 + Copernicus GLO-30 Terrain 5), excluding the 8 Stage 5B 2D urban morphology features. Adding terrain to Core 8 improved CatBoost by -0.0823°C Buffered Spatial RMSE (5/5 folds) and -0.0523°C Combined 2025 RMSE with zero temporal mismatch. Adding 2026 2D morphology on top of terrain yielded negligible gain (-0.0083°C spatial, -0.0008°C Combined 2025) due to r = 0.89–0.93 collinearity with WorldCover built_up_fraction and absence of 3D building heights; morphology is retained solely as descriptive neighbourhood UI context.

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
| 8 | `elevation_median_m` | Copernicus GLO-30 DEM (EGM2008, 30m UTM) H3 r8 median elevation (m) |
| 9 | `slope_deg_median` | Horn (1981) 3x3 terrain slope H3 r8 median (degrees) |
| 10 | `aspect_northness` | Continuous surface-normal North component cos(aspect)*sin(slope) |
| 11 | `aspect_eastness` | Continuous surface-normal East component sin(aspect)*sin(slope) |
| 12 | `tpi_500m_median_m` | 510 m radius Topographic Position Index H3 r8 median (m) |

## Validation Performance (Reproduced from Serialized `.cbm` Binaries)

| Validation Protocol | RMSE (°C) | MAE (°C) | R² | Within-Scene Spearman ρ | Within-Scene MC-RMSE (°C) |
|---|---:|---:|---:|---:|---:|
| buffered_spatial_r5_inductive | 2.1591 | 1.6442 | 0.4099 | 0.6276 | 2.1530 |
| combined_2025_spatio_temporal | 2.1377 | 1.6557 | 0.2006 | 0.5022 | 2.1284 |

### Fold-Level RMSE (°C) — Buffered Spatial `r5` (Inductive, 2-Ring Buffer)

| Fold | Val Rows | RMSE (°C) | MAE (°C) | R² | Spearman ρ |
|---:|---:|---:|---:|---:|---:|
| 0 | 15840 | 1.9133 | 1.5001 | 0.4380 | 0.6853 |
| 1 | 15935 | 2.1288 | 1.6072 | 0.4554 | 0.7057 |
| 2 | 15881 | 2.2806 | 1.7298 | 0.2487 | 0.5835 |
| 3 | 16108 | 2.2882 | 1.6976 | 0.3633 | 0.6102 |
| 4 | 15771 | 2.1607 | 1.6853 | 0.3863 | 0.6657 |

## Empirical OOF Residual Breakdown by Dominant Land Cover

> *Note: These are empirical out-of-fold validation statistics on Buffered Spatial `r5` (`n = 79,535`), NOT calibrated prediction intervals.*

| Dominant Land Cover | OOF N | RMSE (°C) | MAE (°C) | Bias (°C) | Empirical P05 (°C) | Empirical P95 (°C) |
|---|---:|---:|---:|---:|---:|---:|
| `bare_sparse_vegetation` | 172 | 2.2000 | 1.5173 | -0.4272 | -3.9546 | +2.2341 |
| `built_up` | 16773 | 1.7718 | 1.4056 | +0.0407 | -3.0705 | +2.6848 |
| `cropland` | 47852 | 2.2243 | 1.6802 | +0.0045 | -3.2921 | +3.9373 |
| `grassland` | 2158 | 2.5345 | 1.9891 | -0.2472 | -3.8627 | +4.2513 |
| `shrubland` | 6658 | 2.4939 | 1.8993 | +0.0728 | -3.5322 | +4.4380 |
| `tree_cover` | 5922 | 2.0658 | 1.6197 | -0.0291 | -3.4694 | +3.4404 |

## Known Failure Modes & Scientific Limitations

- Moderate out-of-time/out-of-space explanatory power (Combined 2025 R² = 0.2006, RMSE = 2.1377°C) because static layers cannot observe day-specific soil/vegetation moisture.
- Higher errors in peri-urban cropland, grassland, and shrubland (RMSE 2.22–2.53°C) than urban built-up cells (RMSE ~1.75°C).
- Temporal mismatch between WorldCover 2021 / WorldPop 2020 and post-2021 peri-urban expansion.
- Lacks 3D building heights, sky-view factor, and roof material albedo.

## Provenance, Final Fitting Procedure & Runtime Contract

- **Feature schema version:** `bengaluru_lst_track_b_schema_v1`
- **Source dataset (repo-relative):** `backend/data/cache/lst/bengaluru/ml/stage5b_morphology/bengaluru_lst_ml_dataset_r8_stage5b.parquet`
- **Final fitting procedure:** The frozen `model.cbm` binary is a **final production refit** trained on all **`79,535` eligible terrestrial observations** (`2021–2025`, pre-monsoon March–May, `4,702` unique H3 `r8` cells, `19` Landsat 8/9 scenes — **including `17,603` observations from `2025`**; `462` water-heavy rows with `water_fraction >= 0.20` excluded).
- **Separation from validation:** All reported validation metrics above were estimated separately using out-of-fold models (5-fold Buffered Spatial `r5` with 2-ring buffer, and 5-fold Combined 2025 Spatio-Temporal trained strictly on `2021–2024` excluding all `2025` rows and held-out `r5` groups), not from this final full-dataset refit.
- **Model binary:** `backend/models/bengaluru_lst/track_b_static_v1/model.cbm` (`85440` bytes, SHA-256 `06f6933fd3fc44bd742dfc81064bc285289feca38f718fd8b749c47dd861bc0c`)
- **Inference helper:** `backend/app/services/urban_lst_inference.py::TrackBStaticPredictor`
