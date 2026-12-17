# Future Cities AI — Implementation Status & Handover

**Last updated:** 2026-12-17 (after completion of Stage 2C).  
**Git baseline before Stage 2B/2C commit:** `96002ec` (`1A + 1B + 1C - Dataset Creation`).

---

## 1. Completed Work

| Stage | Status | Key Code & Scripts |
|---|---|---|
| **Stage 1A** — WorldCover 10m zonal + canopy separation | **Complete & Committed (`96002ec`)** | `backend/app/models/schemas.py`, `backend/app/services/urban_environment.py`, `backend/app/services/urban_vulnerability.py`, `backend/tests/test_urban_environment.py` |
| **Stage 1B** — Landsat 8/9 C2 L2 `ST_B10` pipeline + `QA_RADSAT` Bit-11 fix | **Complete & Committed (`96002ec`)** | `backend/app/services/urban_lst.py`, `backend/scripts/prepare_bengaluru_landsat_lst.py`, `backend/tests/test_urban_lst.py` |
| **Stage 1C** — Two-scene pilot + full `2021–2025` March–May harvest | **Complete (Cached Locally, Gitignored)** | `37` eligible scenes → `19` accepted, `18` rejected (`< 60%` usable terrestrial cells), `0` failed; **`79,997` observations** across **`4,738` H3 `r8` cells** |
| **Stage 2A** — Feature engineering & validation design | **Complete (Design Audited)** | Verified `59.2%` between-cell spatial variance ceiling, `H3 r5` (`22` groups) grouping, inductive baselines |
| **Stage 2B** — ML feature builder & initial Ridge/CatBoost modelling | **Complete (Staged for Commit)** | `backend/app/services/urban_lst_features.py`, `backend/scripts/prepare_bengaluru_lst_features.py`, `backend/scripts/train_bengaluru_lst_model.py`, `backend/tests/test_urban_lst_ml.py` |
| **Stage 2C** — Strict nested HPO (Ridge vs. CatBoost) | **Complete (Staged for Commit)** | `backend/scripts/tune_bengaluru_lst_models.py`, `backend/tests/test_urban_lst_stage2c.py` |

---

## 2. Current Model Performance (Terrestrial Cells, `n = 79,535`, Target `delta_lst_median_c`)

### Stage 2B vs. Stage 2C Benchmark Comparison

| Evaluation | Model | Stage 2B RMSE (`R²`) | Stage 2C RMSE (`R²`) | ΔRMSE | Stage 2C Spearman `ρ` | Fold RMSE Std |
|---|---|---:|---:|---:|---:|---:|
| **Buffered spatial `r5` (inductive, 2-ring, `2.41 km` min gap)** | Zero | `2.8149` (`-0.0031`) | `2.8149` (`-0.0031`) | `0.0000` | — | `±0.1714` |
| | Ridge | `2.2450` (`0.3620`) | **`2.2530`** (`0.3574`) | `+0.0080` (`+0.36%`) | **`0.5943`** | `±0.1960` |
| | CatBoost | `2.2477` (`0.3604`) | **`2.2390`** (`0.3654`) | `-0.0087` (`-0.39%`) | `0.5873` | `±0.1901` |
| **Combined 2025 spatio-temporal (`2021–2024` → `2025`, unseen `r5`)** | Zero | `2.3928` (`-0.0016`) | `2.3928` (`-0.0016`) | `0.0000` | — | `±0.1499` |
| | Ridge | `2.1746` (`0.1728`) | **`2.1798`** (`0.1688`) | `+0.0052` (`+0.24%`) | **`0.4795`** | `±0.1815` |
| | CatBoost | `2.2024` (`0.1515`) | **`2.1656`** (`0.1796`) | `-0.0368` (`-1.67%`) | `0.4714` | `±0.1505` |

### Selected Stage 2C Reference Configurations (`2021–2024` Inner 3-Fold `r5` CV)
- **Ridge:** `alpha=0.1, fit_intercept=True, scale=True, add_indicator=True` (inner RMSE `2.1540 °C`, `R²=0.4344`).
- **CatBoost:** `depth=5, learning_rate=0.08, iterations=500 (early-stopped at 130), l2_leaf_reg=10.0, random_strength=1.0, min_data_in_leaf=10` (inner RMSE `2.1308 °C`, `R²=0.4466`).
- **Interpretation:** Tuning eliminated CatBoost's Stage 2B overfitting, leaving Ridge and CatBoost **statistically tied** (`ΔRMSE = 0.014 °C` vs. `±0.15–0.19 °C` fold std). Neither model is ready for production integration yet; feature representation (and 2021 WorldCover aging) is the bottleneck.

---

## 3. Exact Current Feature List (`CORE_ML_FEATURES`)

1. `tree_cover_fraction` (ESA WorldCover 2021, 10m zonal; `0` missing)
2. `built_up_fraction` (ESA WorldCover 2021, 10m zonal; `0` missing)
3. `cropland_fraction` (ESA WorldCover 2021, 10m zonal; `0` missing)
4. `grassland_fraction` (ESA WorldCover 2021, 10m zonal; `0` missing)
5. `shrubland_fraction` (ESA WorldCover 2021, 10m zonal; `0` missing)
6. `bare_land_fraction` (ESA WorldCover 2021, 10m zonal; `0` missing)
7. `water_fraction` (ESA WorldCover 2021, 10m zonal; `0` missing)
8. `log1p_population_density_per_km2` (WorldPop 2020, ~100m zonal; `17` missing rows = `1` cell across 17 scenes, preserved as `NaN`)

*Tested & rejected/deferred ablations:* `land_cover_entropy` (slight degradation); `day_of_year_sin/cos` (risk of 19-date memorisation in spatial CV).  
*Separate OOD stress test:* `462` water-heavy rows (`36` cells, `water_fraction > 0.20`) excluded from terrestrial training/validation.

---

## 4. Existing Local Experiment Artefact Locations (All Gitignored under `backend/data/cache/`)

- **Stage 1C Landsat Cache:** `backend/data/cache/lst/bengaluru/` (`153.41 MB`: `bengaluru_landsat_lst_h3_r8.jsonl`, `bengaluru_landsat_lst_h3_r8_manifest.json`, `scenes/*.jsonl`, `scenes/*.meta.json`).
- **Stage 2B Feature Table:** `backend/data/cache/lst/bengaluru/ml/bengaluru_lst_ml_dataset_r8.parquet` (`4.05 MB`) + `bengaluru_lst_ml_dataset_r8_manifest.json`.
- **Stage 2B Historical Results (DO NOT OVERWRITE):** `backend/data/cache/lst/bengaluru/ml/experiments/` (`stage2b_experiment_report.json`, `catboost_core8_terrestrial.cbm`, `ridge_core8_terrestrial.pkl`).
- **Stage 2C Nested HPO Results (DO NOT OVERWRITE):** `backend/data/cache/lst/bengaluru/ml/stage2c_hpo/` (`stage2c_experiment_report.json`, `stage2c_summary.md`, `stage2c_manifest.json`, `ridge_selected_config.json`, `catboost_selected_config.json`, `candidate_search_results.json`, `ridge_stage2c_terrestrial.pkl`, `catboost_stage2c_terrestrial.cbm`).

---

## 5. Latest Known Test Results

| Suite | Result | Notes |
|---|---|---|
| `test_urban_lst_stage2c.py` | **4 / 4 OK** (`7.78 s`) | Offline; verified nested splits, inductive baselines, zero 2025 leakage, Stage 2B preservation |
| `test_urban_lst_ml.py` | **6 / 6 OK** (`5.63 s`) | Offline; verified join integrity, allowlist/forbidden guards, fold-only imputation, water-heavy split |
| `test_urban_lst.py` | **8 / 8 OK** (`1.38 s`) | Offline; verified USGS `ST_B10` scaling, `QA_RADSAT` Bit 11, pagination, SAS retry, resumability |
| `test_urban_environment.py` | **17 / 17 OK** (`0.80 s`) | Verified Stage 1A zonal WorldCover & canopy separation |
| `test_urban_vulnerability.py` + `test_urban_intelligence.py` + `test_population_data.py` | **21 / 21 OK** | Verified downstream urban pilot compatibility |

*Note on environment:* `scikit-learn==1.10.0` and `catboost==1.2.10` are installed in `backend/.venv`, but `backend/requirements.txt` has not yet been updated (awaiting user approval). `shap` is not installed yet.

---

## 6. Outstanding Work & Immediate Next Task

- **Immediate Next Task — Stage 3A (Read-Only Feature-Source Feasibility Audit):**
  1. Audit scene-matched Landsat Collection 2 Level-2 optical bands (`SR_B4`, `SR_B5`, `SR_B6`, `SR_B3`) on the 19 accepted scenes for per-scene NDVI, NDBI, and NDWI/albedo extraction.
  2. Audit local caching & zonal aggregation feasibility for **Copernicus DEM GLO-30** (`30m` elevation/slope/TPI).
  3. Audit **OSM urban morphology** (`urban_network.py` / Overture / building footprints) completeness and reverse-temporal-mismatch risks over Bengaluru.
- **Not yet started:** Stage 3B feature extraction, Stage 3C controlled ablations, SHAP analysis, and any production API/UI ML integration.
