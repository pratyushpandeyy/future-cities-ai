# Stage 14.2 — Direct VIIRS Native Pixel-to-Ward Intersection Audit (Method A vs. Method B)

**Audit type:** Independent offline scientific validation using live PostGIS (`postgis/postgis:16-3.4-alpine`). Stage 13 production assets, Method B, Ward Dossier, frontend, and Stage 6–12 pipelines were **not** modified.

---

## 1. Methodology & Purpose

Stage 13 aggregates 2021–2025 NASA Suomi-NPP VIIRS `VNP21A2.002` (8-Day 1 km Day/Night LST&E) observations to Bengaluru's 369 official GBA wards using **Method B (H3-mediated aggregation)**:
1. Project each canonical H3 r8 centroid (~0.737 km²) into the native MODIS Sinusoidal CRS (`~926.625 m` pixel grid) to assign its enclosing native VIIRS pixel.
2. Aggregate valid H3 cell values to GBA wards via exact `EPSG:32643` area weights (`bengaluru_gba_wards_r8_crosswalk_v1.parquet`).

Stage 14.2 implements an independent offline reference methodology — **Method A (Direct Native Pixel-Footprint-to-Ward Intersection)** — in [`backend/scripts/audit_viirs_method_a_postgis.py`](file:///c:/Users/theol/future-cities-ai/backend/scripts/audit_viirs_method_a_postgis.py):
1. Construct exact native MODIS Sinusoidal pixel footprint polygons directly from the `VNP21A2.002` geotransform.
2. Load those native pixel polygons into PostGIS (`viirs_native_pixels_audit`) with GiST spatial indexes.
3. Compute direct polygon overlap areas against all 369 GBA wards (`spatial_admin_units`) in `EPSG:32643` using PostGIS `ST_Intersects`, `ST_Intersection`, and `ST_Area`.
4. Compare Method A and Method B across all 369 GBA wards using identical QC-filtered 2021–2025 pixel observations.

---

## 2. Native Pixel Geometry Construction & Validation

- **Source Raster:** Cached `VNP21A2.002` tile `h25v07`, Bengaluru Sinusoidal extraction window `84 × 107` (**8,988** native pixels).
- **No artificial EPSG:4326 squares:** Each pixel polygon is constructed from its 4 exact Sinusoidal corners via `win_transform`, with edge densification before projecting to `EPSG:4326` (preserving Sinusoidal skew) and `EPSG:32643` (UTM Zone 43N for planar area calculations).
- **Geometric validation:**
  - Invalid pixel geometries (`ST_IsValid` in both `4326` and `32643`): **`0 / 8,988`**.
  - Projected UTM 43N pixel area: **`0.85569` min / `0.85637` median / `0.85720` max km²** (consistent with nominal `926.625 m × 926.625 m = 0.8586 km²`).
  - Unique native pixels intersecting the 369 GBA wards: **`932` pixels** forming **`2,826` pixel–ward overlap pairs**.
  - **Area conservation (no double counting or sliver loss):** Across all 369 GBA wards, `SUM(overlap_area_km2) / ward_area_utm_km2` is **`1.000000` min / `1.000000` median / `1.000000` max**.
  - **Pixel-level QC parity vs. Stage 13:** Reusing `apply_vnp21a2_qc_filter()` across all 229 cached HDF5 composites yielded **`0.000000 °C` maximum daytime and nighttime difference** across all 932 shared native pixels — proving that 100% of observed ward differences stem purely from spatial aggregation geometry, not QC or temporal drift.

---

## 3. Spatial Intersection & Aggregation Formulas

Inside PostGIS:
```sql
SELECT
    w.unit_id AS gba_ward_uid,
    p.pixel_id,
    ST_Area(ST_Intersection(ST_Transform(w.geom, 32643), p.geom_utm43n)) / 1e6 AS overlap_area_km2
FROM spatial_admin_units w
JOIN viirs_native_pixels_audit p
  ON ST_Intersects(w.geom, p.geom)
WHERE w.admin_level = 'gba_ward'
  AND ST_Area(ST_Intersection(ST_Transform(w.geom, 32643), p.geom_utm43n)) > 0;
```

For each ward $w$ and valid QC-filtered pixels $p \in V_w$:
$$\text{LST}^{(A)}_{w} = \frac{\sum_{p \in V_w} \text{LST}_p \cdot A_{w \cap p}}{\sum_{p \in V_w} A_{w \cap p}}, \qquad \text{Coverage}^{(A)}_{w} = \frac{\sum_{p \in V_w} A_{w \cap p}}{A_w}$$

---

## 4. Overall Method A vs. Method B Statistical Comparison (All 369 GBA Wards)

| Metric | Daytime LST (369 Wards) | Nighttime LST (369 Wards) |
|---|---:|---:|
| **Pearson $r$** | **`0.96604`** | **`0.98052`** |
| **Spearman $\rho$** | **`0.96281`** | **`0.97482`** |
| **Mean Bias (`A − B`)** | `+0.0272 °C` | `+0.0221 °C` |
| **Mean Absolute Error (MAE)** | **`0.1661 °C`** | **`0.0858 °C`** |
| **Root Mean Squared Error (RMSE)** | **`0.2308 °C`** | **`0.1188 °C`** |
| **Median Absolute Difference** | **`0.1190 °C`** | **`0.0600 °C`** |
| **95th Percentile `|A − B|`** | `0.4946 °C` | `0.2578 °C` |
| **Maximum `|A − B|`** | `1.0160 °C` | `0.5610 °C` |
| **Wards with `|A − B| > 0.5 °C`** | `18 / 369` (`4.88%`) | `2 / 369` (`0.54%`) |
| **Wards with `|A − B| > 1.0 °C`** | `1 / 369` (`0.27%`) | `0 / 369` (`0.00%`) |
| **Wards with `|A − B| > 2.0 °C`** | `0 / 369` (`0.00%`) | `0 / 369` (`0.00%`) |
| **Intersecting Native Pixels (Min / Med / Max)** | Method A: `1 / 6.0 / 40` | Method B: `1 / 6.0 / 38` |

*Interpretation:* Agreement is remarkably strong for both daytime ($r = 0.966$, MAE `0.17 °C`) and nighttime ($r = 0.981$, MAE `0.09 °C`). Nighttime LST exhibits roughly half the spatial aggregation discrepancy of daytime LST because nocturnal urban thermal gradients are smoother across ~1 km boundaries than midday surface-emissivity/albedo contrasts.

---

## 5. Small-Ward & Spatial-Resolution Uncertainty Analysis

| Ward Subgroup | $n$ | Daytime MAE (°C) | Daytime RMSE (°C) | Day `>0.5 °C` | Nighttime MAE (°C) | Nighttime RMSE (°C) | Night `>0.5 °C` |
|---|---:|---:|---:|---:|---:|---:|---:|
| **Small wards (`< 0.86 km²`)** | 143 | **`0.2004`** | `0.2756` | `12 (8.39%)` | **`0.1033`** | `0.1445` | `2 (1.40%)` |
| **Larger wards (`≥ 0.86 km²`)** | 226 | **`0.1444`** | `0.1972` | `6 (2.65%)` | **`0.0748`** | `0.0991` | `0 (0.00%)` |
| **Few pixels (`≤ 3` intersecting)** | 41 | `0.2110` | `0.3142` | `4 (9.76%)` | `0.0806` | `0.1179` | `0 (0.00%)` |
| **Many pixels (`≥ 4` intersecting)** | 328 | `0.1605` | `0.2181` | `14 (4.27%)` | `0.0865` | `0.1189` | `2 (0.61%)` |
| **H3 shared-pixel wards** | 104 | `0.1722` | `0.2259` | `4 (3.85%)` | `0.1084` | `0.1513` | `2 (1.92%)` |

### Top Largest Discrepancies (Diagnostics)
- **Daytime (top 5):**
  1. `central_006` (*Bharathi Nagar*, `0.34 km²`, small ward): Method A `36.97 °C` vs. B `35.95 °C` (`+1.016 °C`; 3 vs. 4 pixels — adjacent park/cantonment pixel weighted differently via H3 centroid snap).
  2. `west_052` (*Kodandarampura*, `0.50 km²`, small ward): `35.59 °C` vs. `34.59 °C` (`+0.993 °C`).
  3. `west_053` (*Malleshwaram*, `2.14 km²`): `35.85 °C` vs. `34.99 °C` (`+0.855 °C`; sharp thermal gradient next to Sankey Tank / IISc green campus).
  4. `central_059` (*Nehru Nagar*, `1.80 km²`): `37.68 °C` vs. `36.87 °C` (`+0.806 °C`).
  5. `west_092` (*Muneshwara Block*, `0.64 km²`, small ward): `37.89 °C` vs. `37.21 °C` (`+0.675 °C`).
- **Nighttime (top 3):**
  1. `south_030` (*Jakkasandra*, `0.80 km²`, small ward): `21.58 °C` vs. `21.02 °C` (`+0.561 °C`).
  2. `west_055` (*Subramanyanagara*, `0.83 km²`, small ward): `21.50 °C` vs. `20.95 °C` (`+0.555 °C`).
  3. `west_005` (*Rajeshwarinagar*, `0.47 km²`, small ward): `21.46 °C` vs. `21.84 °C` (`-0.383 °C`).

**Attribution of differences:** Because pixel-level QC parity is `0.000000 °C` and both methods achieve `100%` spatial coverage on all 369 wards, discrepancies are attributable strictly to **H3 centroid-to-pixel snapping vs. direct Sinusoidal pixel boundary clipping** — most pronounced in small wards (`< 0.86 km²`) or wards straddling sharp urban/park/lake thermal edges (e.g., Malleshwaram / Sankey Tank, Bharathi Nagar / Cantonment). Crucially, **direct pixel intersection does NOT create finer thermal resolution than the native ~926.6 m sensor**.

---

## 6. Machine-Readable Outputs & Diagnostics

Saved to `backend/data/cache/viirs/stage142_audit/` (gitignored audit outputs):
- `viirs_method_a_direct_ward_aggregation_v1.parquet` (369 wards, direct PostGIS Method A)
- `viirs_method_a_vs_b_comparison_v1.parquet` (369 wards, full Method A vs. B diff + stratification columns)
- `viirs_method_a_pixel_ward_crosswalk_v1.parquet` (2,826 exact EPSG:32643 pixel–ward overlap records)
- `stage142_audit_summary_v1.json` (complete statistical & benchmark summary)
- `stage142_method_a_vs_b_diagnostics.png` (4-panel scatter & difference-distribution plot)

---

## 7. Performance Benchmarks & PostGIS Resource Usage

- **Total end-to-end audit runtime:** **`37.18 s`**
  - Construct 8,988 native Sinusoidal pixel polygons (`4326` + `32643`): `3.18 s`
  - Load into PostGIS + build GiST indexes: `2.36 s`
  - QC-filter 229 cached HDF5 composites for 932 GBA pixels: `13.58 s`
  - PostGIS `ST_Intersects` + `ST_Intersection` + `ST_Area` across all 369 wards: `2.47 s` (`EXPLAIN ANALYZE` execution time: **`894.35 ms`** using `Index Scan using ix_viirs_native_pixels_audit_geom_gist`).
- **Database footprint:** `viirs_native_pixels_audit` = **`5.68 MiB`** (total database size `35.85 MiB`).

---

## 8. Scientific Limitations

- Both Method A and Method B share the fundamental physical limits of `VNP21A2.002`: ~926.6 m radiative skin temperature (not 2 m air temperature or UTCI), 8-day clear-sky compositing bias (especially monsoon daytime), and `~1.0–1.5 K` nominal TES retrieval uncertainty.
- For the 143 wards smaller than one native VIIRS pixel (`< 0.86 km²`), even exact Method A intersection represents a spatial average of surrounding ~1 km pixels rather than independent sub-ward measurements.

---

## 9. Final Recommendation

**Decision: Retain Method B (Stage 13 H3-mediated ward aggregation) for production, with explicit H3-proxy & small-ward qualifications — and keep Method A available as an offline PostGIS audit tool for selected high-gradient or small-ward sensitivity checks.**

*Evidence basis:*
1. Across all 369 GBA wards, Method B reproduces direct PostGIS pixel-to-ward intersection with **Pearson $r = 0.966$ (Daytime, MAE `0.166 °C`)** and **Pearson $r = 0.981$ (Nighttime, MAE `0.086 °C`)**, **0 wards `> 2.0 °C`**, and only **1 / 369 daytime ward (`0.27%`)** marginally above `1.0 °C` (`1.016 °C`).
2. These geometric aggregation differences (`0.09–0.17 °C` MAE) are an order of magnitude smaller than VIIRS `VNP21A2.002`'s native radiometric retrieval accuracy (`1.0–1.5 K`), confirming that Method B is scientifically representative for city-wide and corporation-level urban heat screening while keeping Stage 13 seamlessly aligned with Future Cities AI's canonical H3 r8 analytical join grid.
