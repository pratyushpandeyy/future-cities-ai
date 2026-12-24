# Future Cities AI — Municipal Demonstration & Technical Interview Guide

## 1. Reproducible Two-Ward Demonstration Workflow

This 5-minute walkthrough demonstrates the complete decision-support loop (Stages 6–9) using two contrasting GBA wards under `SSP2-4.5 · 2050 · April (3-GCM Ensemble Median)`:

| Dimension | `Sampangirama Nagar` (`central_004`, Central) | `Uday Nagar` (`east_021`, East) |
|---|---|---|
| **Area & H3 Cells** | `4.68 km²` · `14` H3 r8 cells | `0.78 km²` · `4` H3 r8 cells |
| **Land Cover** | `58.4%` built-up · `37.6%` tree canopy | `83.8%` built-up · `13.0%` tree canopy |
| **Data Completeness** | `Partial` (explicit amber reminder) | `Complete` |
| **Adaptation Priority (API)** | `61.4 / 100` (`High`, Rank `#257/369`, `sensitive`) | `61.9 / 100` (`High`, Rank `#240/369`, `sensitive`) |
| **Stage 8 Intervention Profile** | **2 Strong · 5 Potential · 3 Limited** (0 urban greening strong — canopy already 37.6%) | **9 Strong · 1 Potential · 0 Limited** (3 urban greening strong; Cool Pavements capped at Potential) |

### Step-by-Step Demo Script
1. Open `/explore`, switch geography mode to **`GBA Wards`**, and select **`Adaptation Priority Index (API)`** (369-ward choropleth).
2. Filter to **`Central`**, select **`Sampangirama Nagar` (`central_004`)**.
3. Inspect **Adaptation Priority Index (API)** (4 dimension bars, `P10–P90` Monte Carlo rank interval, 6 weighting scenarios, 4-SSP table) and **Intervention Intelligence** (`2 strong · 5 potential`, expand `Cool Roofs` to show supporting indicators, missing feasibility info, and 3 clickable citations).
4. Switch to the **`Advisor`** tab and click: *"Why is Sampangirama Nagar prioritised, and which interventions are most suitable here?"*
5. Click the context-retaining follow-up chip: *"Compare cool roofs and urban tree planting for Sampangirama Nagar."* (Demonstrates why `urban_tree_planting` is `Limited suitability` here due to 37.6% canopy, and why no artificial winner is invented.)
6. Submit cross-ward comparison: *"Compare this ward with east_021 for urban greening and ranking robustness."* (Shows how two wards with nearly identical API scores — `61.4` vs `61.9` — have dramatically different intervention profiles: `0` vs `3` strong urban greening candidates!)
7. Click **`Open Full Ward Dossier`** (`/neighbourhood?ward=central_004`) to show full editorial dossier parity and URL scenario hydration.

---

## 2. Technical Interview Preparation (12 Core Questions)

1. **Why H3 resolution 8?** H3 provides equal-area, hierarchical hexagonal indexing (~0.74 km² at r8) with uniform neighbor geometry for joining heterogeneous rasters (10m WorldCover, 30m DEM, ~100m WorldPop/Landsat TIRS, ~4.5 km CMIP6) and computing exact polygon intersections with administrative wards — without claiming that H3 increases native source resolution.
2. **Why PostGIS?** PostGIS provides standard spatial SQL storage for user-saved scenarios and persistent geospatial entities, while our runtime analytical serving uses precomputed, checksum-verified Parquet/GeoJSON deployment assets with an automatic 30s DB cooldown so the analytical platform runs reliably even without a live Postgres instance.
3. **Why CMIP6 (WorldClim v2.1)?** CMIP6 provides standardized, peer-reviewed multi-scenario climate projections across four Shared Socioeconomic Pathways (SSP1-2.6 to SSP5-8.5) and four 20-year horizons (2021–2100), avoiding synthetic or extrapolated climate fallbacks.
4. **Why multiple GCMs?** Single climate models carry structural bias; combining three independent GCMs (`MPI-ESM1-2-HR`, `MIROC6`, `CNRM-CM6-1`) into a subset median plus min–max spread exposes inter-model climate uncertainty transparently (while explicitly noting it is a 3-GCM subset, not the full CMIP6 ensemble).
5. **How were spatial weights calculated?** Exact EPSG:32643 (UTM 43N, metric) polygon intersections between all 369 GBA ward polygons and 4,752 H3 r8 cells (`2,969` pairs). Intensive metrics use `sum(val * overlap_area) / sum(valid_overlap_area)`, valid coverage uses total ward area as denominator, and corporation aggregates aggregate directly from H3 intersections rather than averaging ward averages.
6. **Why equal weighting (25% each) for API?** Without validated ward-level heat-mortality outcomes or formal municipal stakeholder elicitation, equal weighting is the most transparent, auditable normative starting assumption. PCA or entropy weighting would create false statistical authority without outcome ground truth.
7. **What did the Monte Carlo sensitivity analysis reveal?** Running `5,000` uniform `Dirichlet(1,1,1,1)` simulations (broad simplex exploration) and `5,000` constrained `Dirichlet(10,10,10,10)` simulations (narrower perturbation around equal weights) showed that top-priority wards (`Bapuji Nagara`, `Manorayanapalya`, `Old Guddadahalli`, `Kammanahalli`) remain in the top-20 >91% (uniform) and 100% (constrained) of runs, while mid-pack ranks are weight-sensitive because city-wide scores are tightly clustered (`std = 5.95`). That tells planners to act confidently on the high-risk tail and avoid over-interpreting small mid-pack rank differences.
8. **Why deterministic intervention rules instead of an ML recommender?** There are no labeled ground-truth municipal intervention outcomes in Bengaluru to train a supervised recommender. Deterministic, auditable rules grounded in observed ward indicators and published literature ensure every recommendation is explainable, reproducible, and explicitly distinguishes suitability from effectiveness and feasibility.
9. **How is RAG grounded?** A local hashed-embedding vector store + reranker retrieves curated scientific guidance chunks (Landsat LST vs air temp, cool roofs, tree canopy, CMIP6 uncertainty), which are combined with structured Stage 6–8 backend evidence and clickable institutional citations from the intervention library.
10. **How are hallucinations controlled?** Structured evidence is computed deterministically in Python first; the LLM only synthesizes the supplied JSON under strict system guardrails; output JSON is schema-validated; `evidence_used` and `citations` are always taken from verified backend records; and when the LLM is unavailable or malformed, the system falls back cleanly to deterministic grounded synthesis.
11. **What are the main scientific limitations?** Track B ΔLST is daytime skin temperature (not 2m air temp or UTCI); CMIP6 is ~4.5 km native; `124/369` wards are smaller than one H3 r8 cell; WorldPop 2020 is baseline density (not headcount); accessibility is a proximity proxy; no building heights, roof materials, land ownership, or flood-depth models exist yet.
12. **What would need to change for multi-city deployment?** Parameterize the offline preprocessing pipeline (city boundary + administrative ward GeoJSON, WorldClim crop bbox, Landsat WRS path/row, OSM PBF extract, and city-specific CatBoost retraining/validation), externalize deployment assets to object storage (S3/GCS) with manifest versioning, and add async worker/cache warming for multi-city concurrency.
