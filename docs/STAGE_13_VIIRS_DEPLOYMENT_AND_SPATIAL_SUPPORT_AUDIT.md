

# Stage 13 — VIIRS Deployment, Storage & Spatial-Support Audit

**Audit scope:** Read-only empirical audit of the completed Stage 13 NASA VIIRS `VNP21A2.002` implementation (no pipeline rebuild, no additional downloads, no code/model modifications, no Git commits).

---

## 1. Storage & Runtime Dependency Audit

### 1.1 Measured Storage Footprint

| Location | Contents | File Count | Exact Bytes | Human Size | Git Status |
|---|---|---:|---:|---:|---|
| `backend/data/cache/viirs/raw/` | Raw NASA `VNP21A2.002` `.h5` granules (`h25v07`, 2021–2025) | 229 | 1,163,117,088 | **1,109.23 MiB (1.083 GiB)** | Ignored (`.gitignore:24`) |
| `backend/data/cache/viirs/` | `cmr_vnp21a2_2021_2025_h25v07.json` (CMR catalog) | 1 | 78,321 | 76.49 KiB | Ignored (`.gitignore:24`) |
| `backend/data/deployment/bengaluru_viirs_lst/` | Prepared deployment assets (all 4 files) | 4 | **726,350** | **709.33 KiB (0.693 MiB)** | Trackable (not ignored) |

### 1.2 Individual Deployment Asset Sizes (`backend/data/deployment/bengaluru_viirs_lst/`)

| File | Rows | Exact Bytes | Size | Required at Runtime? |
|---|---:|---:|---:|---|
| `bengaluru_viirs_h3_r8_summary_v1.parquet` | 4,752 | 544,951 | 532.18 KiB | **Yes** (`/grid-scores`, `/grid/{h3}`, `/ward-scores`, `/compare`, Advisor H3) |
| `bengaluru_viirs_gba_wards_summary_v1.parquet` | 369 | 162,700 | 158.89 KiB | **Yes** (`/ward-scores`, `/ward/{uid}`, `/compare`, Advisor Ward) |
| `bengaluru_viirs_analysis_v1.json` | — | 15,759 | 15.39 KiB | **Yes** (`/overview`) |
| `manifest.json` | — | 2,940 | 2.87 KiB | **Yes** (`/overview`, `/grid-scores`, `/ward-scores`) |
| **Total Deployment Footprint** | — | **726,350** | **709.33 KiB** | **All 4 files required** |

### 1.3 Gitignore & Runtime Verification
- **Gitignore verification (`git check-ignore -v`):** Both `backend/data/cache/viirs/raw/*.h5` and `backend/data/cache/viirs/cmr_vnp21a2_2021_2025_h25v07.json` match `.gitignore:24` (`backend/data/cache/`). The 4 deployment assets under `backend/data/deployment/bengaluru_viirs_lst/` are not ignored.
- **Runtime independence from raw HDF5:** Verified in [`backend/app/services/historical_heat_intelligence.py`](file:///c:/Users/theol/future-cities-ai/backend/app/services/historical_heat_intelligence.py) (`L29-33`, `L87-113`): the FastAPI backend loads **only** the 4 deployment files via `@lru_cache(maxsize=1)`. It never imports `rasterio`, never reads `backend/data/cache/viirs/`, never requires raw `.h5` files, and never requires `EARTHDATA_TOKEN` or external network access at runtime.
- **Hosting tier fit:** At **709.33 KiB** (a **1,601× reduction** vs. raw HDF5), the entire Stage 13 deployment asset fits trivially inside any free or low-cost container/PaaS tier (Render, Railway, Fly.io, Cloud Run, AWS Lambda container image) with negligible RAM and cold-start overhead.

---

## 2. Spatial-Support Audit

Inspected [`backend/scripts/prepare_viirs_bengaluru_lst.py`](file:///c:/Users/theol/future-cities-ai/backend/scripts/prepare_viirs_bengaluru_lst.py) (`L305-333`) and the generated `bengaluru_viirs_h3_r8_summary_v1.parquet`:

### 2.1 H3-to-VIIRS Mapping Mechanics
- Each canonical Bengaluru H3 r8 hexagon (~0.737 km², ~461 m edge) is mapped by projecting its centroid (`h3.cell_to_latlng(hid)`) from `EPSG:4326` into the native `VNP21A2.002` MODIS Sinusoidal CRS (`926.625 m` pixel grid, ~0.8586 km² per pixel) and taking the exact enclosing native pixel `(math.floor(row_f), math.floor(col_f))`.
- **No upsampling or spatial interpolation** (bilinear/cubic) is performed.
- **Consequence:** H3 r8 cells are **NOT** independent 740 m satellite observations; they are an analytical join grid sampling a slightly coarser (~926.6 m) native raster.

### 2.2 Measured Shared Native Pixel Support (4,752 H3 r8 Cells)
- **Unique native VIIRS pixels supporting 4,752 H3 cells:** **4,217** (`1.127` H3 cells per unique pixel).
- **Exact cells-per-pixel distribution:**
  - `1` H3 cell per pixel: **3,694** pixels (`3,694` H3 cells, 77.7%)
  - `2` H3 cells sharing the same pixel: **511** pixels (`1,022` H3 cells, 21.5%)
  - `3` H3 cells sharing the same pixel: **12** pixels (`36` H3 cells, 0.8%)
- **Total H3 cells inheriting an identical native pixel value from a shared pixel:** **1,058 / 4,752 cells (22.3%)** across **523 shared native pixels**.

### 2.3 Native Pixel Retention & Disclosure Audit
- **Retained in deployment data:** `viirs_pixel_row`, `viirs_pixel_col`, and `viirs_pixel_id` (`h25v07:r{row}:c{col}`) are stored in `bengaluru_viirs_h3_r8_summary_v1.parquet`.
- **Disclosed in API & Frontend:**
  - `/api/historical-heat/grid-scores` returns `unique_viirs_pixels` (`4217`) alongside `cell_count` (`4752`), plus `viirs_pixel_id` per cell.
  - `/api/historical-heat/grid/{h3_index}` returns `viirs_pixel_id` and a `resolution_warning` stating that neighbouring H3 cells can map to the same ~926.6 m native pixel without upsampling.
  - `/api/historical-heat/compare` (`scope=h3_r8_cell`) explicitly computes `shared_viirs_pixel: bool` and warns when two H3 cells fall inside the same native pixel.
  - `MapboxView.tsx` hover tooltips display `viirs_pixel_id`, and `HistoricalDayNightHeatSection.tsx` displays `resolution_warning` and `viirs_pixel_id`.
- **Minor disclosure gap identified:** The per-cell `/grid/{h3_index}` payload does not currently expose the exact integer `shared_h3_cell_count_on_pixel` (1, 2, or 3), and `MapLayerDock` does not surface the `4,217 unique pixels / 4,752 H3 cells` ratio directly in the dock legend. (Recommended low-cost future enhancement; not blocking.)

---

## 3. GBA Ward Aggregation Audit

Inspected [`backend/scripts/prepare_viirs_bengaluru_lst.py`](file:///c:/Users/theol/future-cities-ai/backend/scripts/prepare_viirs_bengaluru_lst.py) (`L465-531`):

### 3.1 Actual Implementation: **Method B**
The pipeline implements **Method B**:
> **H3 centroid-to-native-VIIRS pixel assignment** (`L310-322`), followed by **exact EPSG:32643 area-weighted aggregation from H3 r8 cells to GBA wards** via `bengaluru_gba_wards_r8_crosswalk_v1.parquet` (`L478-524`).

It does **NOT** perform Method A (direct native VIIRS Sinusoidal pixel polygon intersection with GBA ward polygons).

### 3.2 Measured Ward Pixel Support
- **Total GBA wards:** **369**
- **Unique native VIIRS pixels per ward:** `min = 1`, `median = 6.0`, `max = 38`.
- **Wards mapped to a single native VIIRS pixel (`unique_viirs_pixel_count == 1`):** **2 wards**.
- **Small wards smaller than one native ~0.8586 km² VIIRS pixel (`is_small_ward_sub_viirs_1km == True`):** **143 / 369 wards (38.8%)**.

### 3.3 Scientific Implications & Adequacy of Disclosures
- **Implications of Method B vs. Method A:**
  - Because H3 r8 (~0.737 km²) and native VIIRS (~0.859 km²) are similar in scale, Method B acts as a two-step area-weighted spatial proxy. For medium/large wards spanning 6–38 native pixels, the difference between Method B and Method A is small and consistent with the rest of Future Cities AI's H3-mediated analytical architecture.
  - For small wards (`< 0.86 km²`, 143 wards), H3-centroid snapping can shift boundary weight slightly toward an adjacent native pixel compared to direct pixel-polygon intersection.
- **Disclosure adequacy:**
  - `manifest.json` (`spatial_aggregation.gba_ward_method`) explicitly states `"Exact EPSG:32643 area-weighted mean of valid H3 r8 cells via bengaluru_gba_wards_r8_crosswalk_v1.parquet"`, and `is_small_ward_sub_viirs_1km` + `resolution_warning` clearly warn users when a ward is smaller than a single VIIRS pixel.
  - **Audit note:** The UI resolution warning explains the `< 0.86 km²` pixel-size limit accurately, though adding one clause noting that ward summaries are aggregated via the H3 r8 join grid (Method B, not direct pixel-polygon intersection) would make methodology disclosure even more transparent. Rewriting the pipeline to Method A is **not** necessary for the current pilot.

---

## 4. Temporal & Quality Audit

### 4.1 Eight-Day Composite & Overpass-Time Semantics
- **Eight-day composite interpretation:** Each `VNP21A2.002` granule is an 8-day arithmetic mean of clear-sky daily `VNP21A1D` (daytime) and `VNP21A1N` (nighttime) observations — **not** a single-day snapshot and **not** an all-sky average (inherent clear-sky sampling bias).
- **Overpass-time metadata:** Preserved per H3 cell and ward from `View_Time_Day` and `View_Time_Night` (scaled by `0.1 h`), yielding Bengaluru 2021–2025 medians of **13.2 h (~1:12 PM LST)** daytime and **1.4 h (~1:24 AM LST)** nighttime.
- **QC filtering (`apply_vnp21a2_qc_filter`, `L103-135`):** Enforces `raw in [7500, 65535]`, `mandatory_qa == 0` OR (`mandatory_qa == 1` AND `cloud_bits <= 1` AND `accuracy_bits <= 2`), plus `[-20 °C, +80 °C]` sanity bounds. Cloud-masked (`mandatory == 2`), not-produced (`mandatory == 3`), cloudy, poor-accuracy (`> 2 K`), and fill `0` pixels remain strictly `NaN` / `null`.

### 4.2 Seasonal Composite Counts & Observation Coverage (4,752 H3 Cells, 2021–2025)

| Season | Composites (5 yr) | Day Valid Frac (Min / Med / Max) | Day NaN Cells | Night Valid Frac (Min / Med / Max) | Night NaN Cells |
|---|---:|---|---:|---|---:|
| Winter (Dec–Feb) | 60 | `63.3% / 81.7% / 91.7%` | 0 | `70.0% / 91.7% / 100.0%` | 0 |
| Pre-Monsoon (Mar–May) | 55 | `25.5% / 50.9% / 67.3%` | 0 | `54.6% / 76.4% / 87.3%` | 0 |
| **Monsoon (Jun–Sep)** | **79** | **`0.0% / 3.8% / 13.9%`** | **84** | **`12.7% / 26.6% / 36.7%`** | **0** |
| Post-Monsoon (Oct–Nov) | 35 | `5.7% / 25.7% / 45.7%` | 0 | `31.4% / 54.3% / 77.1%` | 0 |

### 4.3 Critical Monsoon Qualification Finding
- Across all **79** Monsoon 8-day composites (2021–2025):
  - **84 / 4,752 H3 cells (1.8%)** have **zero** valid daytime monsoon observations (`NaN`, preserved honestly as unavailable).
  - **2,415 / 4,752 H3 cells (50.8%)** have **`<= 3` valid daytime monsoon composites** across the entire 5-year period (median valid fraction **3.8%**, i.e., ~3 clear-sky 8-day composites out of 79!).
  - Consequently, reported Monsoon daytime medians reflect **rare clear-sky breaks during monsoon**, NOT typical overcast/rainy monsoon days.
- **UI qualification status:**
  - `HistoricalDayNightHeatSection.tsx` (`L226-263`) displays the exact `Valid D/N` percentages per season (e.g., `4%/27%` for Monsoon), which is factually honest.
  - **Recommended targeted UI improvement (P2):** Add an explicit low-coverage clear-sky warning note in `HistoricalDayNightHeatSection.tsx` and `MapLayerDock.tsx` whenever `season === "monsoon"` (or `valid_fraction < 0.15`), stating *"Clear-sky sample only (<15% valid daytime composites due to monsoon cloud cover); does not represent all monsoon days."*

---

## 5. Deployment Recommendation & Earth Engine Evaluation

### 5.1 Asset Placement Matrix

| Asset / Directory | Size | GitHub Repo | Backend Deployment | Separate Object Storage | Local Cache Only |
|---|---:|---|---|---|---|
| `backend/data/deployment/bengaluru_viirs_lst/*` (4 files) | **709.33 KiB** | **Yes** (versioned deployment asset, matching existing `bengaluru_climate/`, `bengaluru_lst/`, `bengaluru_gba_wards/`) | **Yes** (packaged directly with backend image) | Optional backup only | No |
| `backend/scripts/prepare_viirs_bengaluru_lst.py` | ~22 KiB | **Yes** (reproducible pipeline code) | Not needed at runtime | No | No |
| `backend/data/cache/viirs/raw/*.h5` (229 granules) | **1.083 GiB** | **No** (gitignored) | **No** | Optional archive if desired | **Yes** (re-downloadable via NASA CMR/LP DAAC) |
| `backend/data/cache/viirs/cmr_vnp21a2_2021_2025_h25v07.json` | 76.49 KiB | **No** (gitignored) | **No** | No | **Yes** |

### 5.2 Is Google Earth Engine Necessary?
- **No — Earth Engine is not necessary for the current Bengaluru implementation.**
  - Bengaluru fits inside a single MODIS/VIIRS tile (`h25v07`), 5 full years of `VNP21A2.002` (229 composites) process offline in **56.4 seconds**, and the deployment output is **709.33 KiB**.
  - Direct NASA LP DAAC ingestion avoids Google Earth Engine's commercial-use licensing constraints, service-account/quota management, and opaque server-side reprojection defaults, while retaining full auditability of native Sinusoidal pixel coordinates and exact QC bit-masks.
  - Earth Engine would only warrant consideration in a future multi-city / continental expansion processing dozens of tiles or multi-decade daily (`VNP21A1D/N`) archives dynamically.
