# Stage 14.3 — PostGIS Proximity & Infrastructure Intelligence Report

**Project:** Future Cities AI (Bengaluru Urban Climate Intelligence Pilot)  
**Stage:** 14.3 — PostGIS Proximity & Infrastructure Intelligence  
**Status:** Complete & Verified Against Live PostgreSQL 16 + PostGIS 3.4  

---

## 1. Objective & Scientific Scope

Stage 14.3 introduces reusable, GiST-indexed PostGIS proximity and infrastructure inventory queries over Bengaluru's existing local infrastructure datasets, with automatic graceful fallback to an in-memory Python (`PyProj Geod` WGS84 + Shapely `STRtree`) engine when PostgreSQL/PostGIS is unavailable.

### Explicit Boundary Against Stage 3 Walking-Network Accessibility

| Capability | Stage 3 Walking Accessibility (`/api/urban-accessibility`) | Stage 14.3 PostGIS Proximity (`/api/spatial/proximity/*`) |
|---|---|---|
| **Distance metric** | Pedestrian street-network shortest path (NetworkX + OSM pedestrian graph) | **WGS84 straight-line geodesic distance** (PostGIS `Geography` / `PyProj Geod`) |
| **Granularity** | Precomputed per H3 r8 cell (4,752 cells) & area-weighted to GBA wards | Arbitrary `(lat, lon)` coordinate, search radius, KNN nearest-k, or administrative/H3 polygon inventory |
| **Intended use** | Walkable access to parks, hospitals, and street connectivity scoring | Point-level facility discovery, radius screening, nearest-facility lookup, ward/H3 facility inventory |
| **Relationship** | **Untouched** — no weights, scores, or assets modified | **Complementary** — every response carries `distance_basis="geodesic_straight_line_wgs84"` and an explicit `distance_disclaimer` stating distances are not pedestrian walking-network distances |

---

## 2. Existing Infrastructure Dataset Audit (Zero New Downloads)

All infrastructure records were extracted exclusively from existing local repository/cache datasets already acquired in prior stages:

1. **OSM Green Space & Healthcare Inventory (Stage 3 local snapshots):**
   - Source files: `backend/data/cache/accessibility/bengaluru/raw/osm_destinations/osm_destinations_bengaluru_{ne,nw,se,sw}.json` (4 quadrants, 61,528 raw OSM elements).
   - Tag classification reuses Stage 3's exact public-access filter (`PARK_LEISURE_TAGS`, `PARK_LANDUSE_TAGS`, `HEALTHCARE_AMENITY_TAGS`, excluding private access tags).
2. **Official Air-Quality Monitoring Stations (Stage 12.6):**
   - Source: `BENGALURU_CAAQMS_STATIONS` in `backend/app/services/air_quality_intelligence.py` (11 official CPCB/KSPCB CAAQMS stations).
3. **Excluded / Retained Strictly for Stage 3:**
   - `osm_pedestrian/*.json` (~23 MB) and `bengaluru_accessibility_r8_v1.parquet` remain strictly dedicated to Stage 3 NetworkX walking-network calculations and are not duplicated into PostGIS.

### Extracted Inventory Summary (`5,861` Deduplicated Facilities)

| Category | Subtype | Facility Count | Notes |
|---|---|---:|---|
| `park` | `park` | 1,981 | Public OSM parks |
| `park` | `garden` | 678 | Public OSM gardens |
| `park` | `recreation_ground` | 532 | Public OSM recreation grounds |
| `park` | `playground` | 391 | Public OSM playgrounds |
| `park` | `nature_reserve` | 1 | Public OSM nature reserve |
| **Park subtotal** | | **3,583** | |
| `healthcare` | `hospital` | 1,193 | OSM hospitals |
| `healthcare` | `clinic` | 1,074 | OSM clinics |
| **Healthcare subtotal** | | **2,267** | |
| `air_quality_station` | `caaqms_station` | 11 | Official CPCB/KSPCB CAAQMS stations |
| **Total** | | **5,861** | **3,005 named**; **5,004 (85.4%) inside GBA wards** |

---

## 3. PostGIS Schema, Indexing & Deployment Asset

### Database Model (`backend/app/db/models.py`)
- Table: `spatial_infrastructure_points` (`SpatialInfrastructurePoint`)
- Spatial column: `geog` — `Geography(geometry_type="POINT", srid=4326)` for exact WGS84 spheroidal distance calculations in metres without UTM projection distortion.
- Spatial index: `ix_spatial_infrastructure_points_geog_gist` (`USING GIST (geog)`).
- Supporting B-tree indexes: `facility_id` (PK), `category`, `subtype`, `name`, `h3_r8_index`, `gba_ward_uid`.

### Idempotent Loader & Compact Deployment Asset
- Script: `backend/scripts/load_postgis_bengaluru_infrastructure.py`
- Compact fallback asset: `backend/data/deployment/bengaluru_infrastructure/bengaluru_infrastructure_points_v1.parquet` (**252,970 bytes / ~0.24 MB**) + `manifest.json`.
- Live PostGIS idempotency verification (two consecutive runs):
  - **Run 1:** `5,861` rows loaded in `6.58s`, table size `2.61 MB`, total DB `38.47 MB`, GiST index `ix_spatial_infrastructure_points_geog_gist` verified.
  - **Run 2:** `5,861` rows (0 duplicates, 100% idempotent `ON CONFLICT (facility_id) DO UPDATE`) in `6.15s`, total DB `40.79 MB`.

---

## 4. Reusable Proximity Service & API Endpoints

### Service (`backend/app/services/postgis_proximity_service.py`)
- `find_facilities_within_radius(...)` — PostGIS `ST_DWithin(f.geog, pt.g, :radius_m)` + `ST_Distance` vs. vectorized `pyproj.Geod(ellps="WGS84").inv`.
- `find_nearest_facilities(...)` — Two-stage PostGIS GiST KNN (`ORDER BY f.geog <-> pt.g LIMIT knn_pool` followed by exact `ST_Distance` re-ranking) vs. `pyproj.Geod`.
- `summarize_facilities_in_area(...)` — Supports `gba_ward`, `municipality`, `gram_panchayat`, `village`, `taluk` (PostGIS `ST_Covers(u.geom, f.geog::geometry)` vs. Shapely `STRtree.query(poly, predicate="covers")`) and `h3_r8_cell` (exact `h3_r8_index` match).
- Dedicated table health check `is_postgis_infrastructure_available()` with 30-second cooldown prevents repeated connection blocks when PostgreSQL is offline.

### FastAPI Endpoints (`backend/app/api/routes/spatial.py`)
Existing `/api/spatial/resolve` and `/api/spatial/point` remain unchanged. Added:
- `GET /api/spatial/proximity/radius?lat=...&lon=...&radius_m=2000&category=...&subtype=...&limit=50&backend=auto`
- `GET /api/spatial/proximity/nearest?lat=...&lon=...&category=...&subtype=...&limit=5&max_distance_m=...&backend=auto`
- `GET /api/spatial/proximity/area?scope=gba_ward&unit_id=central_033&category=...&limit=100&backend=auto`

---

## 5. GiST Index Proof, Parity & Performance Benchmark

Measured against live `postgis/postgis:16-3.4-alpine` across 10 representative Bengaluru coordinates (radius 2 km + nearest-5 healthcare) and 5 GBA wards (`central_033`, `east_010`, `south_015`, `north_020`, `west_025`):

### PostGIS vs. Python Fallback Parity
- **Exact facility ID & order parity:** **`25 / 25` (100.0%)**
- **Maximum geodesic distance discrepancy:** **`0.00 m`** (exact agreement to 2 decimal places between PostGIS `Geography` WGS84 spheroid and `PyProj Geod(ellps="WGS84")`).

### PostGIS `EXPLAIN (ANALYZE, BUFFERS)` Proof
- **2 km Radius (`ST_DWithin`):**
  - Plan: `Bitmap Index Scan on ix_spatial_infrastructure_points_geog_gist` → `Bitmap Heap Scan` → `top-N heapsort`
  - DB execution time: **`2.852 ms`** (`shared hit=106`)
- **Nearest-5 KNN (`<->`):**
  - Plan: `Index Scan using ix_spatial_infrastructure_points_geog_gist on spatial_infrastructure_points`
  - DB execution time: **`0.708 ms`** (`shared hit=11`)

### End-to-End Service Latency (Median, Including Python + Docker TCP Roundtrip)

| Query Type | PostGIS Median (ms) | Python Fallback Median (ms) | Notes |
|---|---:|---:|---|
| 2 km Radius Inventory | 35.02 ms | 33.17 ms | PostGIS DB execution is `2.85 ms`; remainder is localhost TCP + SQLAlchemy hydration |
| Nearest-5 Healthcare (KNN) | 24.61 ms | 11.91 ms | PostGIS DB execution is `0.71 ms`; Python fallback scans 2,267 vectorized points in RAM |
| GBA Ward Area Inventory | 43.37 ms | 29.35 ms | PostGIS uses `ST_Covers(spatial_admin_units.geom, geog::geometry)` |

---

## 6. Verification & Regression Testing

- **Stage 14.3 Unit, API & Live Parity Suite (`backend/tests/test_stage143_postgis_proximity.py`):** **9 / 9 passed** (radius inventory, category/subtype filters, out-of-coverage boundary, nearest-k + `max_distance_m`, ward & H3 area inventory, invalid input 422/404 handling, DB-offline graceful fallback & 503 enforcement, live PostGIS vs. Python 100% parity).
- **Full Backend Regression Suite** (`test_stage143_postgis_proximity`, `test_stage142_viirs_method_a_audit`, `test_stage141_postgis_spatial`, `test_stage13_historical_heat`, `test_stage128_multi_hazard`, `test_stage127_interventions_and_aq`, `test_stage126_air_quality`, `test_stage125_admin_analytics`, `test_urban_accessibility`): **54 / 54 passed** in `23.57s` (`test_urban_accessibility` confirms Stage 3 NetworkX walking accessibility is untouched).
- **Frontend Production Build (`npm run build`):** verified clean with zero regressions.

---

## 7. Known Limitations

1. **Straight-Line Geodesic Distance Only:** PostGIS `Geography` distances do not account for road barriers, lakes, railway crossings, or pedestrian routing. Walking-network accessibility remains exclusively served by Stage 3 (`/api/urban-accessibility`).
2. **OSM Completeness & Naming:** Of 5,861 facilities, 3,005 have explicit OSM names; unnamed polygons/nodes retain their subtype (`park`, `playground`, `clinic`, etc.) and OSM ID.
3. **Static Snapshot:** OSM facilities reflect the Stage 3 local snapshot; re-running `load_postgis_bengaluru_infrastructure.py` idempotently refreshes both the Parquet asset and PostGIS table whenever local snapshots are updated.
