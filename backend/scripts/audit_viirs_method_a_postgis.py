"""Stage 14.2 — Independent PostGIS Audit: Direct Native VIIRS Pixel-to-Ward Intersection (Method A)
vs. Stage 13 H3-Mediated Ward Aggregation (Method B).

Offline scientific validation workflow — does NOT modify Stage 13 production assets or Method B.
Uses:
- Existing cached NASA VIIRS VNP21A2.002 HDF5 granules (229 composites, 2021-2025)
- Existing Stage 13 `apply_vnp21a2_qc_filter` QC methodology (exact parity)
- Existing Stage 14.1 PostGIS `spatial_admin_units` table (369 GBA wards)
- Existing Stage 13 Method B Parquet (`bengaluru_viirs_gba_wards_summary_v1.parquet`)
"""

from __future__ import annotations

import json
import math
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import rasterio
from pyproj import Transformer
from rasterio.warp import transform_bounds
from shapely.geometry import Polygon
from shapely.validation import make_valid
from sqlalchemy import text

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.db.session import engine, is_postgis_available  # noqa: E402
from scripts.prepare_viirs_bengaluru_lst import (  # noqa: E402
    BENGALURU_BBOX,
    CATALOG_PATH,
    RAW_DIR,
    VIIRS_PIXEL_AREA_KM2,
    apply_vnp21a2_qc_filter,
)

METHOD_B_WARD_PARQUET = (
    BACKEND_ROOT / "data" / "deployment" / "bengaluru_viirs_lst" / "bengaluru_viirs_gba_wards_summary_v1.parquet"
)
METHOD_B_H3_PARQUET = (
    BACKEND_ROOT / "data" / "deployment" / "bengaluru_viirs_lst" / "bengaluru_viirs_h3_r8_summary_v1.parquet"
)
AUDIT_OUT_DIR = BACKEND_ROOT / "data" / "cache" / "viirs" / "stage142_audit"
METHOD_A_WARD_PARQUET = AUDIT_OUT_DIR / "viirs_method_a_direct_ward_aggregation_v1.parquet"
COMPARISON_PARQUET = AUDIT_OUT_DIR / "viirs_method_a_vs_b_comparison_v1.parquet"
CROSSWALK_PARQUET = AUDIT_OUT_DIR / "viirs_method_a_pixel_ward_crosswalk_v1.parquet"
SUMMARY_JSON = AUDIT_OUT_DIR / "stage142_audit_summary_v1.json"


def build_native_sinusoidal_pixel_polygon(
    win_transform: Any,
    row: int,
    col: int,
    to_wgs84: Transformer,
    to_utm43n: Transformer,
    edge_steps: int = 2,
) -> tuple[Polygon, Polygon]:
    """Construct exact native MODIS Sinusoidal pixel footprint and project to WGS84 & EPSG:32643.

    Never constructs artificial squares in EPSG:4326: starts from the exact 4 Sinusoidal corners
    via `win_transform` and densifies each edge before transforming so sinusoidal skew is preserved.
    """
    corners_px = [(col, row), (col + 1, row), (col + 1, row + 1), (col, row + 1)]
    sin_ring: list[tuple[float, float]] = []
    for i in range(4):
        c0, r0 = corners_px[i]
        c1, r1 = corners_px[(i + 1) % 4]
        for s in range(edge_steps):
            t = s / edge_steps
            sx, sy = win_transform * (c0 + (c1 - c0) * t, r0 + (r1 - r0) * t)
            sin_ring.append((sx, sy))
    sin_ring.append(sin_ring[0])

    xs = [p[0] for p in sin_ring]
    ys = [p[1] for p in sin_ring]
    wgs_x, wgs_y = to_wgs84.transform(xs, ys)
    utm_x, utm_y = to_utm43n.transform(xs, ys)

    p_wgs = Polygon(zip(wgs_x, wgs_y))
    p_utm = Polygon(zip(utm_x, utm_y))
    if not p_wgs.is_valid:
        p_wgs = make_valid(p_wgs)
    if not p_utm.is_valid:
        p_utm = make_valid(p_utm)
    return p_wgs, p_utm


def _metric_stats(a: pd.Series, b: pd.Series) -> dict[str, Any]:
    df = pd.DataFrame({"a": pd.to_numeric(a, errors="coerce"), "b": pd.to_numeric(b, errors="coerce")}).dropna()
    n = int(len(df))
    if n == 0:
        return {"n": 0}
    diff = df["a"] - df["b"]
    abs_diff = diff.abs()
    return {
        "n": n,
        "mean_bias_a_minus_b_c": round(float(diff.mean()), 4),
        "mae_c": round(float(abs_diff.mean()), 4),
        "rmse_c": round(float(math.sqrt(float((diff ** 2).mean()))), 4),
        "median_abs_diff_c": round(float(abs_diff.median()), 4),
        "p95_abs_diff_c": round(float(abs_diff.quantile(0.95)), 4),
        "max_abs_diff_c": round(float(abs_diff.max()), 4),
        "pearson_r": round(float(df["a"].corr(df["b"], method="pearson")), 5),
        "spearman_r": round(float(df["a"].corr(df["b"], method="spearman")), 5),
        "gt_0_5c_count": int((abs_diff > 0.5).sum()),
        "gt_0_5c_pct": round(float((abs_diff > 0.5).mean() * 100.0), 2),
        "gt_1_0c_count": int((abs_diff > 1.0).sum()),
        "gt_1_0c_pct": round(float((abs_diff > 1.0).mean() * 100.0), 2),
        "gt_2_0c_count": int((abs_diff > 2.0).sum()),
        "gt_2_0c_pct": round(float((abs_diff > 2.0).mean() * 100.0), 2),
    }


def run_audit() -> dict[str, Any]:
    t_total = time.perf_counter()
    if not is_postgis_available(force_check=True) or engine is None:
        raise RuntimeError("Live PostGIS database is required for Stage 14.2 audit.")

    catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    valid_granules = [g for g in catalog if (RAW_DIR / f"{g['granule_id']}.h5").exists()]
    n_comp = len(valid_granules)
    print(f"=== Stage 14.2 Method A PostGIS Audit ({n_comp} cached VNP21A2.002 composites) ===", flush=True)

    # 1. Inspect native Sinusoidal grid & construct exact pixel polygons for Bengaluru window
    t_geom = time.perf_counter()
    sample_path = RAW_DIR / f"{valid_granules[0]['granule_id']}.h5"
    sample_sd = f"HDF5:{sample_path}://HDFEOS/GRIDS/VIIRS_Grid_8Day_1km_LST21/Data_Fields/LST_Day_1KM"
    with rasterio.open(sample_sd) as ds0:
        viirs_crs = ds0.crs
        sin_bounds = transform_bounds("EPSG:4326", viirs_crs, *BENGALURU_BBOX)
        win = ds0.window(*sin_bounds).round_offsets().round_lengths()
        win_transform = ds0.window_transform(win)
        win_h, win_w = int(win.height), int(win.width)
        win_bounds_sin = rasterio.windows.bounds(win, ds0.transform)

    to_wgs84 = Transformer.from_crs(viirs_crs, "EPSG:4326", always_xy=True)
    to_utm43n = Transformer.from_crs(viirs_crs, "EPSG:32643", always_xy=True)

    # First build all 84x107 native pixel footprints and load into PostGIS to intersect with GBA wards
    pixel_rows_list: list[dict[str, Any]] = []
    utm_areas_km2: list[float] = []
    for r in range(win_h):
        for c in range(win_w):
            p_wgs, p_utm = build_native_sinusoidal_pixel_polygon(win_transform, r, c, to_wgs84, to_utm43n)
            area_km2 = float(p_utm.area) / 1e6
            utm_areas_km2.append(area_km2)
            pixel_rows_list.append(
                {
                    "pixel_id": f"h25v07:r{r}:c{c}",
                    "pixel_row": r,
                    "pixel_col": c,
                    "pixel_area_km2": round(area_km2, 6),
                    "wgs_wkt": f"SRID=4326;{p_wgs.wkt}",
                    "utm_wkt": f"SRID=32643;{p_utm.wkt}",
                }
            )
    geom_build_s = round(time.perf_counter() - t_geom, 3)
    print(
        f"Built {len(pixel_rows_list)} native Sinusoidal pixel polygons ({win_h}x{win_w}) in {geom_build_s}s; "
        f"UTM43N pixel area min/med/max = {min(utm_areas_km2):.5f} / {float(np.median(utm_areas_km2)):.5f} / {max(utm_areas_km2):.5f} km²",
        flush=True,
    )

    # 2. Load native pixel footprints into PostGIS audit table & create GiST indexes
    t_pg_load = time.perf_counter()
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS viirs_native_pixels_audit"))
        conn.execute(
            text(
                """
                CREATE TABLE viirs_native_pixels_audit (
                    pixel_id VARCHAR(32) PRIMARY KEY,
                    pixel_row INTEGER NOT NULL,
                    pixel_col INTEGER NOT NULL,
                    pixel_area_km2 DOUBLE PRECISION NOT NULL,
                    day_lst_median_c DOUBLE PRECISION,
                    night_lst_median_c DOUBLE PRECISION,
                    day_obs_count INTEGER,
                    night_obs_count INTEGER,
                    day_valid_fraction DOUBLE PRECISION,
                    night_valid_fraction DOUBLE PRECISION,
                    geom GEOMETRY(POLYGON, 4326) NOT NULL,
                    geom_utm43n GEOMETRY(POLYGON, 32643) NOT NULL
                )
                """
            )
        )
        insert_sql = text(
            """
            INSERT INTO viirs_native_pixels_audit (pixel_id, pixel_row, pixel_col, pixel_area_km2, geom, geom_utm43n)
            VALUES (:pixel_id, :pixel_row, :pixel_col, :pixel_area_km2, ST_GeomFromEWKT(:wgs_wkt), ST_GeomFromEWKT(:utm_wkt))
            """
        )
        for i in range(0, len(pixel_rows_list), 1000):
            conn.execute(insert_sql, pixel_rows_list[i : i + 1000])
        conn.execute(text("CREATE INDEX ix_viirs_native_pixels_audit_geom_gist ON viirs_native_pixels_audit USING gist (geom)"))
        conn.execute(text("CREATE INDEX ix_viirs_native_pixels_audit_utm_gist ON viirs_native_pixels_audit USING gist (geom_utm43n)"))
        conn.execute(text("ANALYZE viirs_native_pixels_audit"))

        invalid_pixels = int(
            conn.execute(
                text("SELECT COUNT(*) FROM viirs_native_pixels_audit WHERE NOT ST_IsValid(geom) OR NOT ST_IsValid(geom_utm43n)")
            ).scalar()
            or 0
        )
        # Find exact subset of native pixels intersecting the 369 GBA wards via PostGIS GiST index
        gba_hit_rows = conn.execute(
            text(
                """
                SELECT DISTINCT p.pixel_id, p.pixel_row, p.pixel_col
                FROM viirs_native_pixels_audit p
                JOIN spatial_admin_units w
                  ON w.admin_level = 'gba_ward'
                 AND ST_Intersects(w.geom, p.geom)
                ORDER BY p.pixel_row, p.pixel_col
                """
            )
        ).fetchall()
    pg_load_s = round(time.perf_counter() - t_pg_load, 3)
    print(
        f"Loaded {len(pixel_rows_list)} native pixels into PostGIS in {pg_load_s}s (invalid={invalid_pixels}); "
        f"{len(gba_hit_rows)} unique native pixels intersect the 369 GBA wards.",
        flush=True,
    )

    # 3. Extract exact QC-filtered 2021-2025 daytime & nighttime medians for all GBA-intersecting native pixels
    t_extract = time.perf_counter()
    hit_ids = [r[0] for r in gba_hit_rows]
    hit_r = np.array([int(r[1]) for r in gba_hit_rows], dtype=np.int32)
    hit_c = np.array([int(r[2]) for r in gba_hit_rows], dtype=np.int32)
    n_hit = len(hit_ids)

    day_stack = np.full((n_comp, n_hit), np.nan, dtype=np.float32)
    night_stack = np.full((n_comp, n_hit), np.nan, dtype=np.float32)
    for idx, g in enumerate(valid_granules):
        h5_path = RAW_DIR / f"{g['granule_id']}.h5"
        prefix = f"HDF5:{h5_path}://HDFEOS/GRIDS/VIIRS_Grid_8Day_1km_LST21/Data_Fields/"
        with rasterio.open(prefix + "LST_Day_1KM") as ds:
            d_raw = ds.read(1, window=win)
        with rasterio.open(prefix + "QC_Day") as ds:
            d_qc = ds.read(1, window=win)
        with rasterio.open(prefix + "LST_Night_1KM") as ds:
            n_raw = ds.read(1, window=win)
        with rasterio.open(prefix + "QC_Night") as ds:
            n_qc = ds.read(1, window=win)

        d_c, _, _ = apply_vnp21a2_qc_filter(d_raw, d_qc)
        n_c, _, _ = apply_vnp21a2_qc_filter(n_raw, n_qc)
        day_stack[idx] = d_c[hit_r, hit_c]
        night_stack[idx] = n_c[hit_r, hit_c]
        if (idx + 1) % 75 == 0 or idx + 1 == n_comp:
            print(f"  QC-filtered {idx + 1}/{n_comp} composites...", flush=True)

    extract_s = round(time.perf_counter() - t_extract, 3)

    # Update PostGIS pixel thermal values
    pixel_updates: list[dict[str, Any]] = []
    for i, pid in enumerate(hit_ids):
        dc = day_stack[:, i]
        nc = night_stack[:, i]
        d_fin = dc[np.isfinite(dc)]
        n_fin = nc[np.isfinite(nc)]
        pixel_updates.append(
            {
                "pixel_id": pid,
                "day_lst_median_c": round(float(np.median(d_fin)), 3) if d_fin.size > 0 else None,
                "night_lst_median_c": round(float(np.median(n_fin)), 3) if n_fin.size > 0 else None,
                "day_obs_count": int(d_fin.size),
                "night_obs_count": int(n_fin.size),
                "day_valid_fraction": round(float(d_fin.size / n_comp), 4),
                "night_valid_fraction": round(float(n_fin.size / n_comp), 4),
            }
        )

    # Independent QC parity check against Stage 13 H3 Parquet on shared pixel IDs
    h3_b = pd.read_parquet(METHOD_B_H3_PARQUET)[["viirs_pixel_id", "day_lst_median_c", "night_lst_median_c"]].drop_duplicates("viirs_pixel_id")
    pix_df = pd.DataFrame(pixel_updates)
    qc_chk = pix_df.merge(h3_b, left_on="pixel_id", right_on="viirs_pixel_id", suffixes=("_a", "_b"))
    max_qc_day_diff = float((qc_chk["day_lst_median_c_a"] - qc_chk["day_lst_median_c_b"]).abs().max())
    max_qc_night_diff = float((qc_chk["night_lst_median_c_a"] - qc_chk["night_lst_median_c_b"]).abs().max())
    print(f"Pixel-level QC parity vs Stage 13 ({len(qc_chk)} shared pixels): max_day_diff={max_qc_day_diff:.6f} °C, max_night_diff={max_qc_night_diff:.6f} °C", flush=True)

    with engine.begin() as conn:
        upd_sql = text(
            """
            UPDATE viirs_native_pixels_audit
            SET day_lst_median_c = :day_lst_median_c,
                night_lst_median_c = :night_lst_median_c,
                day_obs_count = :day_obs_count,
                night_obs_count = :night_obs_count,
                day_valid_fraction = :day_valid_fraction,
                night_valid_fraction = :night_valid_fraction
            WHERE pixel_id = :pixel_id
            """
        )
        conn.execute(upd_sql, pixel_updates)
        conn.execute(text("ANALYZE viirs_native_pixels_audit"))

    # 4. Run PostGIS ST_Intersects + ST_Intersection + ST_Area in EPSG:32643 for all 369 GBA wards
    t_pg_xsect = time.perf_counter()
    crosswalk_sql = text(
        """
        SELECT
            w.unit_id AS gba_ward_uid,
            w.unit_name AS ward_name,
            w.corporation,
            ST_Area(ST_Transform(w.geom, 32643)) / 1e6 AS ward_area_utm_km2,
            p.pixel_id,
            p.pixel_row,
            p.pixel_col,
            p.day_lst_median_c,
            p.night_lst_median_c,
            p.day_obs_count,
            p.night_obs_count,
            p.day_valid_fraction,
            p.night_valid_fraction,
            ST_Area(ST_Intersection(ST_Transform(w.geom, 32643), p.geom_utm43n)) / 1e6 AS overlap_area_km2
        FROM spatial_admin_units w
        JOIN viirs_native_pixels_audit p
          ON ST_Intersects(w.geom, p.geom)
        WHERE w.admin_level = 'gba_ward'
          AND ST_Area(ST_Intersection(ST_Transform(w.geom, 32643), p.geom_utm43n)) > 0
        ORDER BY w.unit_id, p.pixel_id
        """
    )
    explain_sql = text(
        """
        EXPLAIN ANALYZE
        SELECT w.unit_id, p.pixel_id,
               ST_Area(ST_Intersection(ST_Transform(w.geom, 32643), p.geom_utm43n)) / 1e6
        FROM spatial_admin_units w
        JOIN viirs_native_pixels_audit p
          ON ST_Intersects(w.geom, p.geom)
        WHERE w.admin_level = 'gba_ward'
        """
    )

    with engine.connect() as conn:
        explain_lines = [r[0] for r in conn.execute(explain_sql).fetchall()]
        cw_rows = [dict(r) for r in conn.execute(crosswalk_sql).mappings()]
        audit_tbl_bytes = int(conn.execute(text("SELECT pg_total_relation_size('viirs_native_pixels_audit')")).scalar() or 0)
        db_bytes = int(conn.execute(text("SELECT pg_database_size(current_database())")).scalar() or 0)
    pg_xsect_s = round(time.perf_counter() - t_pg_xsect, 3)

    cw_df = pd.DataFrame(cw_rows)
    print(f"PostGIS direct intersection returned {len(cw_df)} pixel-ward overlap pairs in {pg_xsect_s}s.", flush=True)

    # Aggregate Method A directly per ward (area-weighted over valid pixels only; no double counting)
    method_a_rows: list[dict[str, Any]] = []
    for uid, grp in cw_df.groupby("gba_ward_uid"):
        ward_area = float(grp["ward_area_utm_km2"].iloc[0])
        total_overlap = float(grp["overlap_area_km2"].sum())
        area_conservation_ratio = round(total_overlap / ward_area, 6) if ward_area > 0 else 0.0

        d_valid = grp[grp["day_lst_median_c"].notna()]
        n_valid = grp[grp["night_lst_median_c"].notna()]

        d_wsum = float(d_valid["overlap_area_km2"].sum())
        n_wsum = float(n_valid["overlap_area_km2"].sum())

        d_lst_a = round(float((d_valid["day_lst_median_c"] * d_valid["overlap_area_km2"]).sum() / d_wsum), 3) if d_wsum > 0 else None
        n_lst_a = round(float((n_valid["night_lst_median_c"] * n_valid["overlap_area_km2"]).sum() / n_wsum), 3) if n_wsum > 0 else None
        d_vf_a = round(float((d_valid["day_valid_fraction"] * d_valid["overlap_area_km2"]).sum() / d_wsum), 4) if d_wsum > 0 else None
        n_vf_a = round(float((n_valid["night_valid_fraction"] * n_valid["overlap_area_km2"]).sum() / n_wsum), 4) if n_wsum > 0 else None

        method_a_rows.append(
            {
                "gba_ward_uid": str(uid),
                "ward_name": str(grp["ward_name"].iloc[0]),
                "corporation": str(grp["corporation"].iloc[0]),
                "ward_area_utm_km2": round(ward_area, 4),
                "total_overlap_area_km2": round(total_overlap, 4),
                "area_conservation_ratio": area_conservation_ratio,
                "method_a_intersecting_pixels": int(len(grp)),
                "method_a_valid_day_pixels": int(len(d_valid)),
                "method_a_valid_night_pixels": int(len(n_valid)),
                "method_a_day_coverage_fraction": round(min(1.0, d_wsum / ward_area), 4) if ward_area > 0 else 0.0,
                "method_a_night_coverage_fraction": round(min(1.0, n_wsum / ward_area), 4) if ward_area > 0 else 0.0,
                "method_a_day_lst_c": d_lst_a,
                "method_a_night_lst_c": n_lst_a,
                "method_a_day_night_diff_c": round(d_lst_a - n_lst_a, 3) if (d_lst_a is not None and n_lst_a is not None) else None,
                "method_a_day_valid_obs_fraction": d_vf_a,
                "method_a_night_valid_obs_fraction": n_vf_a,
            }
        )

    ma_df = pd.DataFrame(method_a_rows).sort_values("gba_ward_uid").reset_index(drop=True)
    mb_df = pd.read_parquet(METHOD_B_WARD_PARQUET).sort_values("gba_ward_uid").reset_index(drop=True)

    # 5. Merge Method A & Method B across all 369 GBA wards
    comp = ma_df.merge(
        mb_df[
            [
                "gba_ward_uid",
                "ward_area_km2",
                "intersecting_h3_cell_count",
                "unique_viirs_pixel_count",
                "is_small_ward_sub_viirs_1km",
                "valid_area_coverage_fraction",
                "day_lst_median_c",
                "night_lst_median_c",
                "day_night_diff_c",
                "day_valid_fraction",
                "night_valid_fraction",
            ]
        ].rename(
            columns={
                "ward_area_km2": "method_b_ward_area_km2",
                "intersecting_h3_cell_count": "method_b_h3_cells",
                "unique_viirs_pixel_count": "method_b_unique_pixels",
                "valid_area_coverage_fraction": "method_b_coverage_fraction",
                "day_lst_median_c": "method_b_day_lst_c",
                "night_lst_median_c": "method_b_night_lst_c",
                "day_night_diff_c": "method_b_day_night_diff_c",
                "day_valid_fraction": "method_b_day_valid_obs_fraction",
                "night_valid_fraction": "method_b_night_valid_obs_fraction",
            }
        ),
        on="gba_ward_uid",
        how="inner",
    )

    comp["day_diff_a_minus_b_c"] = (comp["method_a_day_lst_c"] - comp["method_b_day_lst_c"]).round(4)
    comp["day_abs_diff_c"] = comp["day_diff_a_minus_b_c"].abs().round(4)
    comp["night_diff_a_minus_b_c"] = (comp["method_a_night_lst_c"] - comp["method_b_night_lst_c"]).round(4)
    comp["night_abs_diff_c"] = comp["night_diff_a_minus_b_c"].abs().round(4)
    comp["pixel_count_diff_a_minus_b"] = comp["method_a_intersecting_pixels"] - comp["method_b_unique_pixels"]
    comp["h3_shares_viirs_pixel"] = comp["method_b_h3_cells"] > comp["method_b_unique_pixels"]

    # Stratifications
    small_mask = comp["is_small_ward_sub_viirs_1km"]
    few_px_mask = comp["method_a_intersecting_pixels"] <= 3
    shared_h3_mask = comp["h3_shares_viirs_pixel"]

    summary: dict[str, Any] = {
        "ward_count": int(len(comp)),
        "native_grid": {
            "window_shape": [win_h, win_w],
            "total_window_pixels": len(pixel_rows_list),
            "gba_intersecting_pixels": len(gba_hit_rows),
            "pixel_ward_overlap_pairs": len(cw_df),
            "pixel_area_utm43n_min_med_max_km2": [
                round(float(min(utm_areas_km2)), 5),
                round(float(np.median(utm_areas_km2)), 5),
                round(float(max(utm_areas_km2)), 5),
            ],
            "invalid_pixel_geometries": invalid_pixels,
            "area_conservation_min_med_max": [
                round(float(ma_df["area_conservation_ratio"].min()), 6),
                round(float(ma_df["area_conservation_ratio"].median()), 6),
                round(float(ma_df["area_conservation_ratio"].max()), 6),
            ],
            "pixel_level_qc_parity_max_diff_c": {
                "day": round(max_qc_day_diff, 6),
                "night": round(max_qc_night_diff, 6),
                "shared_pixels_checked": int(len(qc_chk)),
            },
        },
        "overall_daytime": _metric_stats(comp["method_a_day_lst_c"], comp["method_b_day_lst_c"]),
        "overall_nighttime": _metric_stats(comp["method_a_night_lst_c"], comp["method_b_night_lst_c"]),
        "stratified_daytime": {
            "small_wards_lt_0_86km2": _metric_stats(comp.loc[small_mask, "method_a_day_lst_c"], comp.loc[small_mask, "method_b_day_lst_c"]),
            "larger_wards_ge_0_86km2": _metric_stats(comp.loc[~small_mask, "method_a_day_lst_c"], comp.loc[~small_mask, "method_b_day_lst_c"]),
            "few_pixels_le_3": _metric_stats(comp.loc[few_px_mask, "method_a_day_lst_c"], comp.loc[few_px_mask, "method_b_day_lst_c"]),
            "many_pixels_ge_4": _metric_stats(comp.loc[~few_px_mask, "method_a_day_lst_c"], comp.loc[~few_px_mask, "method_b_day_lst_c"]),
            "h3_shared_pixel_wards": _metric_stats(comp.loc[shared_h3_mask, "method_a_day_lst_c"], comp.loc[shared_h3_mask, "method_b_day_lst_c"]),
        },
        "stratified_nighttime": {
            "small_wards_lt_0_86km2": _metric_stats(comp.loc[small_mask, "method_a_night_lst_c"], comp.loc[small_mask, "method_b_night_lst_c"]),
            "larger_wards_ge_0_86km2": _metric_stats(comp.loc[~small_mask, "method_a_night_lst_c"], comp.loc[~small_mask, "method_b_night_lst_c"]),
            "few_pixels_le_3": _metric_stats(comp.loc[few_px_mask, "method_a_night_lst_c"], comp.loc[few_px_mask, "method_b_night_lst_c"]),
            "many_pixels_ge_4": _metric_stats(comp.loc[~few_px_mask, "method_a_night_lst_c"], comp.loc[~few_px_mask, "method_b_night_lst_c"]),
            "h3_shared_pixel_wards": _metric_stats(comp.loc[shared_h3_mask, "method_a_night_lst_c"], comp.loc[shared_h3_mask, "method_b_night_lst_c"]),
        },
        "pixel_support_diff": {
            "method_a_pixels_min_med_max": [
                int(comp["method_a_intersecting_pixels"].min()),
                float(comp["method_a_intersecting_pixels"].median()),
                int(comp["method_a_intersecting_pixels"].max()),
            ],
            "method_b_pixels_min_med_max": [
                int(comp["method_b_unique_pixels"].min()),
                float(comp["method_b_unique_pixels"].median()),
                int(comp["method_b_unique_pixels"].max()),
            ],
            "mean_pixel_count_diff_a_minus_b": round(float(comp["pixel_count_diff_a_minus_b"].mean()), 2),
            "wards_where_a_fewer_pixels_than_b": int((comp["pixel_count_diff_a_minus_b"] < 0).sum()),
            "wards_where_a_more_pixels_than_b": int((comp["pixel_count_diff_a_minus_b"] > 0).sum()),
        },
        "top_10_daytime_discrepancies": comp.nlargest(10, "day_abs_diff_c")[
            [
                "gba_ward_uid", "ward_name", "corporation", "ward_area_utm_km2",
                "is_small_ward_sub_viirs_1km", "method_a_intersecting_pixels", "method_b_unique_pixels",
                "method_a_day_lst_c", "method_b_day_lst_c", "day_diff_a_minus_b_c",
            ]
        ].to_dict(orient="records"),
        "top_10_nighttime_discrepancies": comp.nlargest(10, "night_abs_diff_c")[
            [
                "gba_ward_uid", "ward_name", "corporation", "ward_area_utm_km2",
                "is_small_ward_sub_viirs_1km", "method_a_intersecting_pixels", "method_b_unique_pixels",
                "method_a_night_lst_c", "method_b_night_lst_c", "night_diff_a_minus_b_c",
            ]
        ].to_dict(orient="records"),
        "timings_seconds": {
            "pixel_geometry_build": geom_build_s,
            "postgis_pixel_load_and_gist": pg_load_s,
            "viirs_229_composites_qc_extract": extract_s,
            "postgis_direct_intersection_369_wards": pg_xsect_s,
            "total_seconds": round(time.perf_counter() - t_total, 3),
        },
        "postgis_resources": {
            "viirs_native_pixels_audit_bytes": audit_tbl_bytes,
            "viirs_native_pixels_audit_mb": round(audit_tbl_bytes / 1_048_576, 3),
            "total_database_mb": round(db_bytes / 1_048_576, 3),
            "explain_analyze": explain_lines,
        },
    }

    AUDIT_OUT_DIR.mkdir(parents=True, exist_ok=True)
    ma_df.to_parquet(METHOD_A_WARD_PARQUET, index=False)
    comp.to_parquet(COMPARISON_PARQUET, index=False)
    cw_df.to_parquet(CROSSWALK_PARQUET, index=False)
    SUMMARY_JSON.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    # Generate diagnostic matplotlib plot if matplotlib is installed
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        fig, axes = plt.subplots(2, 2, figsize=(12, 9), dpi=140)
        fig.patch.set_facecolor("#0B111A")
        for ax in axes.flat:
            ax.set_facecolor("#0F1622")
            ax.tick_params(colors="#CBD5E1", labelsize=9)
            for sp in ax.spines.values():
                sp.set_color("#334155")
            ax.xaxis.label.set_color("#E2E8F0")
            ax.yaxis.label.set_color("#E2E8F0")
            ax.title.set_color("#F8FAFC")

        # 1. Daytime Scatter
        ax = axes[0, 0]
        ax.scatter(comp.loc[~small_mask, "method_b_day_lst_c"], comp.loc[~small_mask, "method_a_day_lst_c"], s=14, alpha=0.75, color="#38BDF8", label="Wards ≥ 0.86 km² (226)")
        ax.scatter(comp.loc[small_mask, "method_b_day_lst_c"], comp.loc[small_mask, "method_a_day_lst_c"], s=16, alpha=0.8, color="#F59E0B", label="Small wards < 0.86 km² (143)")
        lo, hi = comp["method_b_day_lst_c"].min() - 0.5, comp["method_b_day_lst_c"].max() + 0.5
        ax.plot([lo, hi], [lo, hi], "--", color="#94A3B8", lw=1)
        ax.set_title(f"Daytime LST: Method A vs B (r={summary['overall_daytime']['pearson_r']:.4f}, MAE={summary['overall_daytime']['mae_c']:.3f}°C)")
        ax.set_xlabel("Method B (H3-Mediated) °C")
        ax.set_ylabel("Method A (Direct PostGIS Pixel) °C")
        ax.legend(fontsize=8, facecolor="#0B111A", edgecolor="#334155", labelcolor="#E2E8F0")

        # 2. Nighttime Scatter
        ax = axes[0, 1]
        ax.scatter(comp.loc[~small_mask, "method_b_night_lst_c"], comp.loc[~small_mask, "method_a_night_lst_c"], s=14, alpha=0.75, color="#818CF8", label="Wards ≥ 0.86 km² (226)")
        ax.scatter(comp.loc[small_mask, "method_b_night_lst_c"], comp.loc[small_mask, "method_a_night_lst_c"], s=16, alpha=0.8, color="#F472B6", label="Small wards < 0.86 km² (143)")
        lo, hi = comp["method_b_night_lst_c"].min() - 0.3, comp["method_b_night_lst_c"].max() + 0.3
        ax.plot([lo, hi], [lo, hi], "--", color="#94A3B8", lw=1)
        ax.set_title(f"Nighttime LST: Method A vs B (r={summary['overall_nighttime']['pearson_r']:.4f}, MAE={summary['overall_nighttime']['mae_c']:.3f}°C)")
        ax.set_xlabel("Method B (H3-Mediated) °C")
        ax.set_ylabel("Method A (Direct PostGIS Pixel) °C")
        ax.legend(fontsize=8, facecolor="#0B111A", edgecolor="#334155", labelcolor="#E2E8F0")

        # 3. Daytime Difference Histogram
        ax = axes[1, 0]
        ax.hist(comp["day_diff_a_minus_b_c"], bins=35, color="#F59E0B", alpha=0.85, edgecolor="#0B111A")
        ax.axvline(0, color="#E2E8F0", lw=1, ls="--")
        ax.set_title("Daytime Difference Distribution (Method A − Method B)")
        ax.set_xlabel("Δ Daytime LST (°C)")
        ax.set_ylabel("Number of GBA Wards")

        # 4. Nighttime Difference Histogram
        ax = axes[1, 1]
        ax.hist(comp["night_diff_a_minus_b_c"], bins=35, color="#818CF8", alpha=0.85, edgecolor="#0B111A")
        ax.axvline(0, color="#E2E8F0", lw=1, ls="--")
        ax.set_title("Nighttime Difference Distribution (Method A − Method B)")
        ax.set_xlabel("Δ Nighttime LST (°C)")
        ax.set_ylabel("Number of GBA Wards")

        fig.suptitle("Stage 14.2 Audit — Direct PostGIS VIIRS Pixel-to-Ward (Method A) vs. H3-Mediated (Method B)", color="#F8FAFC", fontsize=12, fontweight="bold")
        fig.tight_layout(rect=[0, 0, 1, 0.96])
        plot_path = AUDIT_OUT_DIR / "stage142_method_a_vs_b_diagnostics.png"
        fig.savefig(plot_path, dpi=140)
        plt.close(fig)
        print(f"Saved diagnostic plot: {plot_path}", flush=True)
    except Exception as exc:
        print(f"Diagnostic plot skipped: {exc}", flush=True)

    print(f"=== Stage 14.2 Audit COMPLETE in {summary['timings_seconds']['total_seconds']}s ===", flush=True)
    print("DAYTIME:", json.dumps(summary["overall_daytime"]))
    print("NIGHTTIME:", json.dumps(summary["overall_nighttime"]))
    return summary


if __name__ == "__main__":
    run_audit()
