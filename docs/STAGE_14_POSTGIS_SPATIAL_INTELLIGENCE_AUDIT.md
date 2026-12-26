# Stage 14 — PostGIS Spatial Intelligence Audit

**Audit type:** Strictly read-only architectural and implementation audit (no application code, database schema, migrations, scientific formulas, APIs, or frontend components were modified; no datasets downloaded; no Git commits made).

---

## Executive Summary

**PostGIS is not currently executing any spatial operations anywhere in Future Cities AI.**

Although `backend/scripts/seed_boundaries.py` runs `CREATE EXTENSION IF NOT EXISTS postgis` during manual database seeding, there are **zero** PostGIS `Geometry`/`Geography` columns, **zero** `geoalchemy2` dependencies, **zero** GiST spatial indexes, **zero** Alembic migrations, and **zero** `ST_*` SQL queries anywhere in `backend/app/`. All 5 SQLAlchemy tables store spatial data as plain `JSON` GeoJSON blobs or `Float` latitude/longitude columns. Moreover, PostgreSQL is **not running locally** (`localhost:5432` times out), and **100% of the active Bengaluru pilot (Stages 6–13)** runs completely without PostgreSQL by loading **7.67 MiB** of versioned Parquet/GeoJSON deployment assets into memory and executing spatial operations in Python (Shapely `STRtree`, GeoPandas, PyProj, H3, SciPy `cKDTree`, NetworkX).

Moving every geospatial operation into PostGIS would add unnecessary operational complexity and break zero-DB local development. Instead, PostGIS should be introduced **selectively** where persistent spatial indexing, multi-layer point-in-polygon resolution, and auditable SQL spatial joins/validation deliver genuine architectural value — always preserving graceful fallback when `DATABASE_URL` is absent or unreachable.

---

## 1. Existing PostGIS & PostgreSQL Capabilities

| Component | Verified Current State | Source Reference |
|---|---|---|
| Connection config | `DATABASE_URL` loaded from `backend/.env`; `create_engine(..., pool_pre_ping=True, connect_args={"connect_timeout": 2})` | [`backend/app/db/config.py:1-14`](file:///c:/Users/theol/future-cities-ai/backend/app/db/config.py#L1-L14), [`backend/app/db/session.py:13-25`](file:///c:/Users/theol/future-cities-ai/backend/app/db/session.py#L13-L25) |
| Live DB status (audited) | Unreachable locally (`psycopg.errors.ConnectionTimeout` on `localhost:5432`) | Direct SQLAlchemy probe |
| PostGIS extension activation | `CREATE EXTENSION IF NOT EXISTS postgis` executed **only** inside manual seed script | [`backend/scripts/seed_boundaries.py:66`](file:///c:/Users/theol/future-cities-ai/backend/scripts/seed_boundaries.py#L66) |
| Python DB dependencies | `sqlalchemy`, `psycopg[binary]`; **`geoalchemy2` is NOT installed/declared** | [`backend/requirements.txt:1-13`](file:///c:/Users/theol/future-cities-ai/backend/requirements.txt#L1-L13) |
| Schema migrations | **None** (no Alembic); tables created imperatively via `Base.metadata.create_all(bind=engine)` | [`backend/scripts/seed_boundaries.py:68`](file:///c:/Users/theol/future-cities-ai/backend/scripts/seed_boundaries.py#L68) |
| ORM models & geometry storage | 5 tables (`administrative_boundaries`, `places`, `climate_datasets`, `climate_feature_cache`, `saved_scenarios`) — **0 `Geometry`/`Geography` columns**; geometries stored as `JSON` (`geometry_geojson`, `point_geojson`) or `Float` (`latitude`, `longitude`) | [`backend/app/db/models.py:9-188`](file:///c:/Users/theol/future-cities-ai/backend/app/db/models.py#L9-L188) |
| Spatial indexes (GiST) | **0 GiST indexes** (only standard B-tree indexes on `id`, `name`, `latitude`, `longitude`, etc.) | [`backend/app/db/models.py:9-188`](file:///c:/Users/theol/future-cities-ai/backend/app/db/models.py#L9-L188) |
| SQL spatial queries (`ST_*`) | **0 occurrences** across all files in `backend/app/` | Repository-wide `Select-String` audit |

---

## 2. Actual Database-Backed Workflows vs. Python-Only Spatial Workflows

### 2.1 Actual Database-Backed Workflows (All Non-Spatial)
Only 5 backend services reference `SessionLocal` / `is_database_configured()`:
1. [`boundaries.py`](file:///c:/Users/theol/future-cities-ai/backend/app/services/boundaries.py#L149-L165): Reads `AdministrativeBoundary` rows by **string name/alias matching** (not `ST_Contains`), and only as a fallback *after* local JSON files in `backend/data/boundaries/`.
2. [`spatial_resolution.py`](file:///c:/Users/theol/future-cities-ai/backend/app/services/spatial_resolution.py#L73-L99): Upserts geocoded `Place` rows by `provider_key` (with in-memory `_DB_AVAILABLE_FOR_PLACES` circuit breaker).
3. [`feature_cache.py`](file:///c:/Users/theol/future-cities-ai/backend/app/services/feature_cache.py#L33-L171): Key-value caching of legacy climate feature vectors (`ClimateFeatureCache`) with 30-second unreachable cooldown.
4. [`dataset_registry.py`](file:///c:/Users/theol/future-cities-ai/backend/app/services/dataset_registry.py#L252-L294): Metadata catalog CRUD (`ClimateDataset`).
5. [`saved_scenarios.py`](file:///c:/Users/theol/future-cities-ai/backend/app/services/saved_scenarios.py#L12-L50): User saved-scenario CRUD (`SavedScenario`).

### 2.2 Python-Only Spatial Workflows (Active Stages 6–13)
All active Bengaluru geospatial intelligence executes strictly in Python against local Parquet/GeoJSON assets:
- **GBA 369-ward & 5-corporation crosswalk (`prepare_bengaluru_gba_wards.py`):** Shapely `STRtree`, `unary_union`, `make_valid`, EPSG:32643 polygon intersections (`2,969` ward–H3 pairs) → Parquet.
- **Metropolitan administrative crosswalks (`prepare_bengaluru_metro_admin_boundaries.py`, `build_bengaluru_metro_admin_crosswalks.py`):** GeoPandas + Shapely `STRtree` for 12 Taluks, 13 Municipalities, 191 Gram Panchayats, and 1,600 Villages → Parquet/GeoJSON.
- **Runtime ward & admin aggregation (`urban_ward_aggregation.py`, `admin_analytics_aggregation.py`):** Pandas/NumPy weighted averages over in-memory crosswalk DataFrames.
- **Urban morphology (`urban_lst_morphology.py`):** Shapely `STRtree` spatial joins over Microsoft Building Footprints and OSM roads.
- **Walking-network accessibility (`urban_accessibility_builder.py`):** SciPy `cKDTree` (snapping to nodes) + NetworkX reversed-graph multi-source Dijkstra for true walking-network shortest paths (parks & hospitals) → Parquet.
- **Air-quality station & CAMS node proximity (`air_quality_intelligence.py`):** Pure Python Haversine distance over 11 CAAQMS stations and 9 CAMS nodes.
- **VIIRS historical day/night LST (`prepare_viirs_bengaluru_lst.py`):** Rasterio + PyProj Sinusoidal centroid lookup + Pandas H3-to-ward crosswalk aggregation → Parquet.
- **Frontend point-in-ward search (`urbanWardsClient.ts`):** Client-side ray-casting (`findContainingWardUid`) over loaded 369-ward GeoJSON.

---

## 3. Evaluation of Eight Core PostGIS Capabilities

| PostGIS Capability | Existing Usage | Relevant Python Services | Meaningful Advantage Over Current Python? | Trade-Offs |
|---|---|---|---|---|
| **`ST_Intersects`** | None | `prepare_bengaluru_gba_wards.py`, `build_bengaluru_metro_admin_crosswalks.py`, `urban_lst_morphology.py` | **Moderate (for offline/ad-hoc queries)** — eliminates loading large GeoJSONs into Python memory for multi-layer spatial queries. | Requires Postgres running; offline Shapely `STRtree` already completes in seconds. |
| **`ST_Intersection`** | None | `prepare_bengaluru_gba_wards.py`, `prepare_viirs_bengaluru_lst.py` (Method A candidate) | **High (for auditable SQL polygon-overlay comparisons)** — declarative, exact planar/geodesic overlay in SQL. | Slower for one-off raster/vector scripts if data must be loaded into Postgres first. |
| **`ST_Area`** | None | `prepare_bengaluru_gba_wards.py`, `build_bengaluru_metro_admin_crosswalks.py` | **Moderate** — `ST_Area(ST_Transform(geom, 32643))` or `ST_Area(geom::geography)` gives auditable SQL area weights. | Existing EPSG:32643 Parquet crosswalks are already validated and sub-millisecond in RAM. |
| **`ST_DWithin`** | None | `air_quality_intelligence.py`, `urban_accessibility_builder.py` (candidate pre-filtering) | **High (for live radius filtering & multi-layer proximity)** — GiST-accelerated radius queries for stations, parks, hospitals, wards within $X$ km. | Straight-line only; **never** replaces walking-network routing. |
| **`ST_Distance`** | None | `air_quality_intelligence.py`, `urban_network.py` | **Moderate** — exact spheroidal `ST_Distance(geog_a, geog_b)` + `<->` KNN operator for nearest-N infrastructure queries. | Must be strictly labelled geodesic/straight-line distance, not walking-network distance. |
| **`ST_Contains`** | None | `boundaries.py`, `spatial_resolution.py`, `urbanWardsClient.ts` | **High (Best immediate win)** — single indexed SQL query resolves any `(lat, lon)` to its exact GBA Ward, Corporation, Taluk, Municipality, Gram Panchayat, Village, and H3 cell simultaneously! | Currently `boundaries.py` uses brittle alias strings and ignores the 2,185 Stage 6/12.4 polygons entirely. |
| **`ST_Transform`** | None | `prepare_viirs_bengaluru_lst.py`, `prepare_bengaluru_gba_wards.py`, `urban_accessibility_builder.py` | **Low–Moderate** — convenient inside SQL pipelines (`EPSG:4326 ↔ EPSG:32643`), though PyProj/GDAL already handles custom MODIS Sinusoidal CRSs cleanly. | Custom MODIS Sinusoidal spheroid (`6371007.181 m`) requires custom `spatial_ref_sys` SRID registration in PostGIS. |
| **GiST Indexes** | None | None | **High (when scaling beyond Bengaluru or serving ad-hoc spatial queries)** — $O(\log N)$ bounding-box & KNN lookup across thousands/millions of geometries. | Minimal overhead (~2–5 MB index size for all 2,185 Bengaluru admin polygons + 4,752 H3 cells). |

---

## 4. Deep-Dive Audit of Three Concrete Workflows

### A. Administrative & H3 Spatial Aggregation
- **Current state:** `bengaluru_gba_wards_r8_crosswalk_v1.parquet` (`2,969` rows) and `bengaluru_metro_admin_r8_crosswalk_v1.parquet` are precomputed offline in Python (EPSG:32643) and joined in RAM via Pandas/NumPy in `urban_ward_aggregation.py` and `admin_analytics_aggregation.py` (~15–40 ms warm).
- **PostGIS assessment:** Moving runtime Stage 6/7 ward aggregation into live SQL `ST_Intersection` would be **slower** than precomputed Parquet crosswalks and would risk breaking the zero-DB dev workflow. However, storing the **canonical polygons + precomputed crosswalk tables** in PostGIS enables auditable SQL validation, ad-hoc spatial joins (e.g., "find all High-API wards intersecting a user-drawn corridor or within 2 km of a hospital"), and unified point-in-polygon resolution across all 5 administrative tiers (`gba_ward`, `taluk`, `municipality`, `gram_panchayat`, `village`) without touching Stage 6 or Stage 7 formulas.

### B. VIIRS Native Pixel-to-Ward Spatial Intersection (Method A vs. Method B)
- **Current state (Stage 13):** Uses **Method B** — H3 r8 centroid → enclosing ~926.6 m Sinusoidal VIIRS pixel → exact EPSG:32643 H3-to-ward crosswalk aggregation.
- **PostGIS Method A feasibility (as an independent comparison methodology, NOT replacing Method B):**
  - *Required preparation:* Export the ~4,217 native Bengaluru VIIRS pixel footprint polygons (transformed from MODIS Sinusoidal to `EPSG:4326`/`EPSG:32643` in Python via `rasterio`/`pyproj`) into a PostGIS table `viirs_native_pixels` with a GiST index, alongside `gba_wards` (369 polygons).
  - *SQL comparison query:* `ST_Intersects` + `ST_Area(ST_Intersection(ST_Transform(w.geom, 32643), ST_Transform(p.geom, 32643)))` computes exact native pixel-to-ward area weights directly in PostGIS, allowing a quantitative parity audit (`|Method_A - Method_B|`) across all 369 wards (especially the 143 small wards `< 0.86 km²`).
  - *Cost/benefit verdict:* **High scientific value as an offline validation/comparison study**, low implementation complexity (~150 lines of SQL + Python), and zero disruption to the fast Stage 13 serving path.

### C. Spatial Proximity & Infrastructure Queries
- **Current state:**
  - True walking-network distances to parks and hospitals (`urban_accessibility_builder.py`) are computed offline via reversed-graph multi-source Dijkstra on a directed OSM pedestrian NetworkX graph (`bengaluru_accessibility_r8_v1.parquet`, 4,752 cells).
  - Air-quality station proximity (`air_quality_intelligence.py`) loops over 11 CAAQMS stations in Python using Haversine.
- **Critical scientific distinction:** **PostGIS `ST_Distance` / `ST_DWithin` computes straight-line (geodesic/planar) distance, NOT walking-network shortest-path distance.** It must **never** replace Stage 3's NetworkX walking-network accessibility calculations (unless `pgRouting` is separately adopted, which is unnecessary here).
- **Where PostGIS genuinely adds value:**
  1. **Spatial pre-filtering & radius inventory queries** (`ST_DWithin` + GiST + `<->` KNN): e.g., *"Which CPCB/KSPCB stations, public parks, hospitals, or cooling shelters lie within 1.5 km of this ward or user-clicked point?"*
  2. **Ad-hoc corridor / buffer analysis**: e.g., identifying high-vulnerability wards or H3 cells within 500 m of major transit corridors, lakes, or heat-vulnerable facilities.

---

## 5. Recommended Division of Responsibility (Target Architecture)

| Layer | Responsibility | Concrete Scope in Future Cities AI |
|---|---|---|
| **PostGIS (PostgreSQL)** | Persistent vector storage, GiST spatial indexing, point-in-polygon resolution, radius/KNN proximity filtering, auditable SQL spatial joins & validation | `admin_boundaries` (369 GBA wards + 5 corps + 1,816 metro admin units), `h3_cells` (4,752 polygons), `infrastructure_points` (CAAQMS stations, OSM parks/hospitals), `viirs_native_pixels` (Method A audit), `ST_Contains`, `ST_DWithin`, `ST_Intersects`, `ST_Intersection`, `ST_Area`. |
| **Python (FastAPI + Offline Scripts)** | ML inference, raster processing, scientific aggregation, walking-network routing, AI Advisor synthesis | CatBoost Track A/B (`urban_lst_inference.py`), Rasterio/HDF5 VIIRS & WorldClim processing, NetworkX Dijkstra walking accessibility, Stage 7 API + Dirichlet Monte Carlo, Stage 8 interventions, Stage 9 Advisor. |
| **H3 (Resolution 8)** | Canonical analytical join grid | Common spatial key (`h3_cell_id`) joining WorldCover, WorldPop, DEM, CMIP6, Track B, VIIRS, and OSM accessibility across 4,752 cells. |
| **Frontend (Next.js + Mapbox)** | Interactive cartography, scenario exploration, dossier inspection | Mapbox GL JS v3 choropleths/overlays, URL-synced scenario state, drawers/dossiers, Advisor UI. |

---

## 6. Performance, Local Dev & Cloud Deployment Considerations

- **Current DB footprint if all Bengaluru vectors are loaded into PostGIS:**
  - Total existing `backend/data/deployment/` across all 8 directories is **7.67 MiB** (`bengaluru_metro_admin`: `3.53 MiB`, `bengaluru_lst`: `0.82 MiB`, `bengaluru_gba_wards`: `0.82 MiB`, `bengaluru_viirs_lst`: `0.69 MiB`, `bengaluru_climate`: `0.62 MiB`, `bengaluru_adaptation_priority`: `0.51 MiB`, `bengaluru_vulnerability`: `0.45 MiB`, `bengaluru_accessibility`: `0.22 MiB`).
  - Loaded into PostGIS with GiST indexes (`~2,190` admin polygons + `4,752` H3 polygons + `~5,000` infrastructure/station points), total database size would be **< 40 MB** — fitting easily inside free/starter managed PostGIS tiers (Supabase Free 500 MB, Neon Free 512 MB, Railway/Render Starter).
- **Local development policy:** Keep PostgreSQL/PostGIS **optional with automatic graceful fallback** to local Parquet/GeoJSON assets (via existing `is_database_configured()` + short connect timeout + circuit breaker), plus provide a minimal `docker-compose.yml` (`postgis/postgis:16-3.4-alpine`) for contributors who want local PostGIS active.
- **Indexing & query performance:** GiST indexes on `geom` (`SRID 4326`) + `ST_Contains` / `ST_DWithin` deliver `< 2 ms` point-in-polygon and radius queries for Bengaluru, and scale smoothly to multi-city datasets where loading full GeoJSONs into Python/browser memory would break down.

---

## 7. Prioritised Implementation Plan

| Priority | Initiative | Core PostGIS Ops | Complexity | Dependencies |
|---|---|---|---|---|
| **P1 (First)** | **PostGIS Administrative Geometry Store & Unified Point-in-Polygon Resolution** (`POST/GET /api/spatial/resolve-point` + upgrade `boundaries.py` / `spatial_resolution.py` with automatic Parquet/GeoJSON fallback) | `Geometry(MultiPolygon, 4326)`, `GiST`, `ST_Contains`, `ST_SetSRID`, `ST_MakePoint` | **Low–Medium** | `geoalchemy2`, `docker-compose.yml` (PostGIS 16), Alembic or idempotent loader script for existing Stage 6/12.4 GeoJSONs |
| **P2** | **PostGIS Infrastructure & Monitoring-Station Proximity Layer** (GiST-indexed CAAQMS stations + OSM parks/hospitals for radius inventory & nearest-N *geodesic* queries, explicitly separated from Stage 3 walking-network distances) | `Geography(Point, 4326)`, `GiST`, `ST_DWithin`, `ST_Distance`, `<->` KNN | **Medium** | P1 PostGIS foundation + Stage 3 cached OSM destination points |
| **P3** | **Independent PostGIS Method A vs. Method B VIIRS Pixel-to-Ward Audit** (offline SQL `ST_Intersection` + `ST_Area` parity comparison against Stage 13 Method B across all 369 wards) | `ST_Intersects`, `ST_Intersection`, `ST_Transform(..., 32643)`, `ST_Area` | **Medium** | P1 PostGIS foundation + native VIIRS pixel footprint export from `prepare_viirs_bengaluru_lst.py` |

---

## 8. Recommended First Implementation Task

**Task:** **Stage 14.1 — PostGIS Administrative Geometry Foundation & Unified Point-in-Polygon Resolution**

1. Add a lightweight `docker-compose.yml` (`postgis/postgis:16-3.4-alpine`) and `geoalchemy2` to `backend/requirements.txt`.
2. Add a clean, idempotent loader script (`backend/scripts/load_postgis_bengaluru_geometries.py`) that loads the existing canonical Bengaluru geometries (**369 GBA wards, 5 corporations, 12 taluks, 13 municipalities, 191 gram panchayats, 1,600 villages, and 4,752 H3 r8 cells**) into PostGIS `Geometry(..., 4326)` tables with **GiST spatial indexes**.
3. Expose a fast, indexed PostGIS spatial lookup service (`ST_Contains`) that resolves any `(lat, lon)` in Bengaluru to its complete administrative hierarchy (GBA Ward + Corporation + Taluk + Municipality/GP/Village + H3 r8 cell) in a single `< 5 ms` SQL query, while **preserving automatic graceful fallback** to the existing in-memory Parquet/GeoJSON path whenever PostgreSQL is unavailable.

*Why start here:* It activates real PostGIS `Geometry` columns, GiST indexes, and `ST_Contains` queries immediately on existing validated assets (zero new data downloads, zero formula changes, zero risk to Stages 6–13), and creates the exact database foundation needed for P2 (proximity) and P3 (VIIRS Method A parity audit).
