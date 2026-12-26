"""Stage 13 — Offline NASA VIIRS VNP21A2.002 Historical Day/Night LST Pipeline for Bengaluru.

Retrieves authoritative NASA Suomi-NPP VIIRS 8-Day 1 km Land Surface Temperature & Emissivity
(VNP21A2 Version 2, DOI: 10.5067/VIIRS/VNP21A2.002, TES algorithm, MODIS Sinusoidal grid,
~926.625 m native pixel size) for tile h25v07 across 2021-2025 (229 8-day composites).

Scientific integrity principles:
- Strictly separates Daytime (~13:00-13:30 LST) and Nighttime (~01:00-01:30 LST) observations.
- Applies official NASA VNP21A2.002 QC bit-flag filtering (mandatory QA, cloud opacity, LST accuracy).
- Preserves missing/cloud-masked pixels strictly as NaN (NEVER coerced to 0.0).
- Does NOT upsample native 926.6 m VIIRS pixels: each H3 r8 cell (~0.737 km²) maps to its exact
  enclosing native VIIRS pixel (row, col), and GBA wards aggregate via exact EPSG:32643 area weights
  with explicit `unique_viirs_pixel_count` and `is_small_ward_sub_viirs_1km` warnings.
- Reproducible and resumable: caches CMR catalog and skips already-downloaded raw HDF5 granules.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import h3
import httpx
import numpy as np
import pandas as pd
import rasterio
from pyproj import Transformer
from rasterio.warp import transform_bounds

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

CACHE_DIR = BACKEND_ROOT / "data" / "cache" / "viirs"
RAW_DIR = CACHE_DIR / "raw"
CATALOG_PATH = CACHE_DIR / "cmr_vnp21a2_2021_2025_h25v07.json"

DEPLOY_DIR = BACKEND_ROOT / "data" / "deployment" / "bengaluru_viirs_lst"
H3_OUT_PATH = DEPLOY_DIR / "bengaluru_viirs_h3_r8_summary_v1.parquet"
WARD_OUT_PATH = DEPLOY_DIR / "bengaluru_viirs_gba_wards_summary_v1.parquet"
ANALYSIS_OUT_PATH = DEPLOY_DIR / "bengaluru_viirs_analysis_v1.json"
MANIFEST_OUT_PATH = DEPLOY_DIR / "manifest.json"

STATIC_H3_PATH = BACKEND_ROOT / "data" / "deployment" / "bengaluru_lst" / "bengaluru_static_h3_r8_v1.parquet"
CROSSWALK_PATH = BACKEND_ROOT / "data" / "deployment" / "bengaluru_gba_wards" / "bengaluru_gba_wards_r8_crosswalk_v1.parquet"
WARDS_GEOJSON_PATH = BACKEND_ROOT / "data" / "deployment" / "bengaluru_gba_wards" / "bengaluru_gba_369_wards_v1.geojson"

BENGALURU_BBOX = (77.25, 12.65, 77.95, 13.35)
VIIRS_PIXEL_RES_M = 926.625433055
VIIRS_PIXEL_AREA_KM2 = (VIIRS_PIXEL_RES_M / 1000.0) ** 2  # ~0.8586 km²

SEASONS = ("winter", "pre_monsoon", "monsoon", "post_monsoon")
SEASON_LABELS = {
    "winter": "Winter (Dec-Feb)",
    "pre_monsoon": "Pre-Monsoon (Mar-May)",
    "monsoon": "Monsoon (Jun-Sep)",
    "post_monsoon": "Post-Monsoon (Oct-Nov)",
}
YEARS = (2021, 2022, 2023, 2024, 2025)


def load_earthdata_token() -> str:
    env_tok = os.environ.get("EARTHDATA_TOKEN", "").strip()
    if env_tok:
        return env_tok
    env_path = BACKEND_ROOT / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            if line.startswith("EARTHDATA_TOKEN="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise RuntimeError("EARTHDATA_TOKEN not found in environment or backend/.env")


def season_for_month(month: int) -> str:
    if month in (12, 1, 2):
        return "winter"
    if month in (3, 4, 5):
        return "pre_monsoon"
    if month in (6, 7, 8, 9):
        return "monsoon"
    return "post_monsoon"


def apply_vnp21a2_qc_filter(
    raw_lst: np.ndarray,
    qc: np.ndarray,
    scale_factor: float = 0.02,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Apply official NASA VNP21A2.002 bit-flag QC and convert raw uint16 Kelvin to Celsius.

    VNP21A2.002 QC_Day / QC_Night uint8 bit layout (NASA LP DAAC VNP21 User Guide):
    - Bits 0-1 (Mandatory QA): 00=good, 01=other/nominal, 10=not produced (cloud), 11=not produced (other)
    - Bits 4-5 (Cloud/Opacity): 00=confidently clear, 01=probably clear, 10=probably cloudy, 11=cloudy
    - Bits 6-7 (LST Accuracy): 00=<=1K, 01=1-1.5K, 10=1.5-2K, 11=>2K (poor)

    Returns:
        (lst_celsius_float32_with_nan, valid_mask_bool, cloud_masked_bool)
    """
    mandatory_qa = qc & 0b11
    cloud_bits = (qc >> 4) & 0b11
    accuracy_bits = (qc >> 6) & 0b11

    cloud_masked = mandatory_qa == 2
    good_qa = mandatory_qa == 0
    nominal_acceptable = (mandatory_qa == 1) & (cloud_bits <= 1) & (accuracy_bits <= 2)
    valid_raw = (raw_lst >= 7500) & (raw_lst <= 65535)
    valid_mask = valid_raw & (good_qa | nominal_acceptable)

    lst_c = np.full(raw_lst.shape, np.nan, dtype=np.float32)
    if np.any(valid_mask):
        celsius = raw_lst[valid_mask].astype(np.float32) * np.float32(scale_factor) - np.float32(273.15)
        # Physical sanity guard for terrestrial urban LST (-20 °C to +80 °C)
        plausible = (celsius >= -20.0) & (celsius <= 80.0)
        valid_indices = np.flatnonzero(valid_mask)
        keep_indices = valid_indices[plausible]
        lst_c.flat[keep_indices] = celsius[plausible]
        if not np.all(plausible):
            valid_mask = np.isfinite(lst_c)

    return lst_c, valid_mask, cloud_masked


def fetch_or_load_cmr_catalog() -> list[dict[str, Any]]:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    if CATALOG_PATH.exists():
        data = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
        if isinstance(data, list) and len(data) >= 200:
            return data

    cmr_url = (
        "https://cmr.earthdata.nasa.gov/search/granules.json"
        "?short_name=VNP21A2&version=002"
        "&bounding_box=77.3,12.7,77.9,13.3"
        "&temporal=2021-01-01T00:00:00Z,2025-12-31T23:59:59Z"
        "&page_size=250"
    )
    resp = httpx.get(cmr_url, timeout=30.0)
    resp.raise_for_status()
    entries = resp.json().get("feed", {}).get("entry", [])
    granules: list[dict[str, Any]] = []
    for e in entries:
        title = str(e.get("title") or "")
        if "h25v07" not in title:
            continue
        h5_url = next(
            (l["href"] for l in (e.get("links") or []) if str(l.get("href", "")).endswith(".h5")),
            None,
        )
        if not h5_url:
            continue
        granules.append(
            {
                "granule_id": title,
                "time_start": e.get("time_start"),
                "time_end": e.get("time_end"),
                "url": h5_url,
            }
        )
    granules.sort(key=lambda g: g["time_start"] or g["granule_id"])
    CATALOG_PATH.write_text(json.dumps(granules, indent=2), encoding="utf-8")
    return granules


def _download_one(granule: dict[str, Any], token: str) -> tuple[str, str, int]:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    out_path = RAW_DIR / f"{granule['granule_id']}.h5"
    if out_path.exists() and out_path.stat().st_size > 100_000:
        return (granule["granule_id"], "cached", out_path.stat().st_size)

    headers = {"Authorization": f"Bearer {token}"}
    for attempt in range(3):
        try:
            with httpx.Client(follow_redirects=True, timeout=90.0, headers=headers) as client:
                r = client.get(granule["url"])
                if r.status_code == 200 and len(r.content) > 100_000:
                    tmp = out_path.with_suffix(".h5.tmp")
                    tmp.write_bytes(r.content)
                    tmp.replace(out_path)
                    return (granule["granule_id"], "downloaded", len(r.content))
                if attempt == 2:
                    return (granule["granule_id"], f"http_{r.status_code}", len(r.content))
        except Exception as exc:
            if attempt == 2:
                return (granule["granule_id"], f"error:{exc}", 0)
        time.sleep(1.5 * (attempt + 1))
    return (granule["granule_id"], "failed", 0)


def download_granules(granules: list[dict[str, Any]], token: str, max_workers: int = 6) -> dict[str, int]:
    stats = {"cached": 0, "downloaded": 0, "failed": 0}
    total = len(granules)
    done = 0
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = {pool.submit(_download_one, g, token): g for g in granules}
        for fut in as_completed(futs):
            gid, status, _ = fut.result()
            done += 1
            if status == "cached":
                stats["cached"] += 1
            elif status == "downloaded":
                stats["downloaded"] += 1
            else:
                stats["failed"] += 1
                print(f"  [WARN] {gid}: {status}", flush=True)
            if done % 25 == 0 or done == total:
                print(
                    f"  Download progress: {done}/{total} (downloaded={stats['downloaded']}, cached={stats['cached']}, failed={stats['failed']})",
                    flush=True,
                )
    return stats


def _extract_composite(h5_path: Path, win: Any) -> dict[str, np.ndarray]:
    prefix = f"HDF5:{h5_path}://HDFEOS/GRIDS/VIIRS_Grid_8Day_1km_LST21/Data_Fields/"
    out: dict[str, np.ndarray] = {}
    for field in ("LST_Day_1KM", "LST_Night_1KM", "QC_Day", "QC_Night", "View_Time_Day", "View_Time_Night"):
        with rasterio.open(prefix + field) as ds:
            out[field] = ds.read(1, window=win)
    return out


def _safe_median(arr: np.ndarray) -> float | None:
    vals = arr[np.isfinite(arr)]
    return round(float(np.median(vals)), 3) if vals.size > 0 else None


def _safe_mean(arr: np.ndarray) -> float | None:
    vals = arr[np.isfinite(arr)]
    return round(float(np.mean(vals)), 3) if vals.size > 0 else None


def _safe_iqr(arr: np.ndarray) -> float | None:
    vals = arr[np.isfinite(arr)]
    if vals.size < 2:
        return None
    q75, q25 = np.percentile(vals, [75, 25])
    return round(float(q75 - q25), 3)


def _safe_std(vals_list: list[float]) -> float | None:
    if len(vals_list) < 2:
        return None
    return round(float(np.std(vals_list, ddof=1)), 3)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _corr_pair(x: pd.Series, y: pd.Series) -> dict[str, Any]:
    df = pd.DataFrame({"x": pd.to_numeric(x, errors="coerce"), "y": pd.to_numeric(y, errors="coerce")}).dropna()
    n = int(len(df))
    if n < 5:
        return {"n": n, "spearman_r": None, "pearson_r": None}
    return {
        "n": n,
        "spearman_r": round(float(df["x"].corr(df["y"], method="spearman")), 4),
        "pearson_r": round(float(df["x"].corr(df["y"], method="pearson")), 4),
    }


def main() -> None:
    t0 = time.perf_counter()
    print("=== Stage 13: NASA VIIRS VNP21A2.002 Bengaluru Historical LST Pipeline ===", flush=True)
    token = load_earthdata_token()
    granules = fetch_or_load_cmr_catalog()
    print(f"Catalog granules (h25v07, 2021-2025): {len(granules)}", flush=True)

    dl_stats = download_granules(granules, token, max_workers=6)
    valid_granules: list[dict[str, Any]] = []
    for g in granules:
        p = RAW_DIR / f"{g['granule_id']}.h5"
        if p.exists() and p.stat().st_size > 100_000:
            valid_granules.append({**g, "path": p})
    if not valid_granules:
        raise RuntimeError("No valid VNP21A2.002 HDF5 files available.")
    print(f"Processing {len(valid_granules)} valid VNP21A2.002 8-day composites...", flush=True)

    # Establish native MODIS Sinusoidal CRS & Bengaluru window from first granule
    sample_sd = f"HDF5:{valid_granules[0]['path']}://HDFEOS/GRIDS/VIIRS_Grid_8Day_1km_LST21/Data_Fields/LST_Day_1KM"
    with rasterio.open(sample_sd) as ds0:
        viirs_crs = ds0.crs
        sin_bounds = transform_bounds("EPSG:4326", viirs_crs, *BENGALURU_BBOX)
        win = ds0.window(*sin_bounds).round_offsets().round_lengths()
        win_transform = ds0.window_transform(win)
        win_h, win_w = int(win.height), int(win.width)
        crs_wkt = viirs_crs.to_wkt()

    print(f"Native Sinusoidal window: {win_h} x {win_w} pixels (~{VIIRS_PIXEL_RES_M:.1f} m resolution)", flush=True)

    # Load all 4,752 canonical Bengaluru H3 r8 cells (union of WorldClim crosswalk + static H3)
    static_h3 = pd.read_parquet(STATIC_H3_PATH).copy()
    if "h3_index" not in static_h3.columns and "h3_cell_id" in static_h3.columns:
        static_h3["h3_index"] = static_h3["h3_cell_id"].astype(str)
    if "population_density_per_km2" not in static_h3.columns and "log1p_population_density_per_km2" in static_h3.columns:
        static_h3["population_density_per_km2"] = np.expm1(
            pd.to_numeric(static_h3["log1p_population_density_per_km2"], errors="coerce")
        )
    clim_cw_path = BACKEND_ROOT / "data" / "deployment" / "bengaluru_climate" / "bengaluru_h3_r8_worldclim_crosswalk.parquet"
    if clim_cw_path.exists():
        clim_cw = pd.read_parquet(clim_cw_path)
        id_col = "h3_cell_id" if "h3_cell_id" in clim_cw.columns else "h3_index"
        h3_ids = sorted(set(clim_cw[id_col].astype(str).tolist()) | set(static_h3["h3_index"].astype(str).tolist()))
    else:
        h3_ids = sorted(static_h3["h3_index"].astype(str).tolist())
    transformer = Transformer.from_crs("EPSG:4326", viirs_crs, always_xy=True)

    cell_rows = np.empty(len(h3_ids), dtype=np.int32)
    cell_cols = np.empty(len(h3_ids), dtype=np.int32)
    inv_t = ~win_transform
    for i, hid in enumerate(h3_ids):
        lat, lon = h3.cell_to_latlng(hid)
        sx, sy = transformer.transform(lon, lat)
        col_f, row_f = inv_t * (sx, sy)
        cell_rows[i] = int(math.floor(row_f))
        cell_cols[i] = int(math.floor(col_f))

    if np.any((cell_rows < 0) | (cell_rows >= win_h) | (cell_cols < 0) | (cell_cols >= win_w)):
        raise RuntimeError("One or more H3 centroids fell outside the Bengaluru VIIRS extraction window.")

    unique_pixels = len(set(zip(cell_rows.tolist(), cell_cols.tolist())))
    print(f"Mapped {len(h3_ids)} H3 r8 cells onto {unique_pixels} unique native ~926.6 m VIIRS pixels (no upsampling).", flush=True)

    # Extract time-series stacks across all valid 8-day composites (shape: N_comp x N_cells)
    n_comp = len(valid_granules)
    n_cells = len(h3_ids)
    day_stack = np.full((n_comp, n_cells), np.nan, dtype=np.float32)
    night_stack = np.full((n_comp, n_cells), np.nan, dtype=np.float32)
    day_cloud_stack = np.zeros((n_comp, n_cells), dtype=bool)
    night_cloud_stack = np.zeros((n_comp, n_cells), dtype=bool)
    day_time_stack = np.full((n_comp, n_cells), np.nan, dtype=np.float32)
    night_time_stack = np.full((n_comp, n_cells), np.nan, dtype=np.float32)

    comp_years = np.empty(n_comp, dtype=np.int16)
    comp_months = np.empty(n_comp, dtype=np.int8)
    comp_seasons: list[str] = []

    for idx, g in enumerate(valid_granules):
        ts = str(g["time_start"] or "")
        yr = int(ts[:4])
        mo = int(ts[5:7])
        comp_years[idx] = yr
        comp_months[idx] = mo
        comp_seasons.append(season_for_month(mo))

        raw = _extract_composite(g["path"], win)
        d_c, d_ok, d_cld = apply_vnp21a2_qc_filter(raw["LST_Day_1KM"], raw["QC_Day"])
        n_c, n_ok, n_cld = apply_vnp21a2_qc_filter(raw["LST_Night_1KM"], raw["QC_Night"])

        day_stack[idx] = d_c[cell_rows, cell_cols]
        night_stack[idx] = n_c[cell_rows, cell_cols]
        day_cloud_stack[idx] = d_cld[cell_rows, cell_cols]
        night_cloud_stack[idx] = n_cld[cell_rows, cell_cols]

        vt_d = raw["View_Time_Day"][cell_rows, cell_cols]
        vt_n = raw["View_Time_Night"][cell_rows, cell_cols]
        d_ok_c = d_ok[cell_rows, cell_cols] & (vt_d > 0) & (vt_d <= 240)
        n_ok_c = n_ok[cell_rows, cell_cols] & (vt_n > 0) & (vt_n <= 240)
        day_time_stack[idx, d_ok_c] = vt_d[d_ok_c].astype(np.float32) * np.float32(0.1)
        night_time_stack[idx, n_ok_c] = vt_n[n_ok_c].astype(np.float32) * np.float32(0.1)

        if (idx + 1) % 50 == 0 or idx + 1 == n_comp:
            print(f"  Extracted {idx + 1}/{n_comp} composites...", flush=True)

    comp_seasons_arr = np.array(comp_seasons)
    paired_diff_stack = day_stack - night_stack  # NaN wherever either day or night is missing

    # Compute per-H3-cell indicators
    records: list[dict[str, Any]] = []
    for i, hid in enumerate(h3_ids):
        d_col = day_stack[:, i]
        n_col = night_stack[:, i]
        p_col = paired_diff_stack[:, i]

        d_valid = int(np.isfinite(d_col).sum())
        n_valid = int(np.isfinite(n_col).sum())
        p_valid = int(np.isfinite(p_col).sum())

        d_med = _safe_median(d_col)
        n_med = _safe_median(n_col)
        d_minus_n = round(d_med - n_med, 3) if (d_med is not None and n_med is not None) else None
        p_med = _safe_median(p_col)

        rec: dict[str, Any] = {
            "h3_index": hid,
            "viirs_pixel_row": int(cell_rows[i]),
            "viirs_pixel_col": int(cell_cols[i]),
            "viirs_pixel_id": f"h25v07:r{int(cell_rows[i])}:c{int(cell_cols[i])}",
            "total_composites": n_comp,
            "day_obs_count": d_valid,
            "night_obs_count": n_valid,
            "paired_obs_count": p_valid,
            "day_valid_fraction": round(d_valid / n_comp, 4),
            "night_valid_fraction": round(n_valid / n_comp, 4),
            "day_cloud_masked_fraction": round(float(day_cloud_stack[:, i].mean()), 4),
            "night_cloud_masked_fraction": round(float(night_cloud_stack[:, i].mean()), 4),
            "day_lst_median_c": d_med,
            "day_lst_mean_c": _safe_mean(d_col),
            "day_lst_iqr_c": _safe_iqr(d_col),
            "night_lst_median_c": n_med,
            "night_lst_mean_c": _safe_mean(n_col),
            "night_lst_iqr_c": _safe_iqr(n_col),
            "day_night_diff_c": d_minus_n,
            "paired_day_night_diff_c": p_med,
            "median_day_overpass_local_hr": _safe_median(day_time_stack[:, i]),
            "median_night_overpass_local_hr": _safe_median(night_time_stack[:, i]),
        }

        # Annual medians & interannual variation (2021-2025)
        yr_d_meds: list[float] = []
        yr_n_meds: list[float] = []
        for yr in YEARS:
            ym = comp_years == yr
            dm_y = _safe_median(d_col[ym])
            nm_y = _safe_median(n_col[ym])
            rec[f"day_lst_{yr}_c"] = dm_y
            rec[f"night_lst_{yr}_c"] = nm_y
            if dm_y is not None:
                yr_d_meds.append(dm_y)
            if nm_y is not None:
                yr_n_meds.append(nm_y)
        rec["day_interannual_std_c"] = _safe_std(yr_d_meds)
        rec["night_interannual_std_c"] = _safe_std(yr_n_meds)

        # Seasonal medians (Winter, Pre-Monsoon, Monsoon, Post-Monsoon)
        for sk in SEASONS:
            sm = comp_seasons_arr == sk
            s_d = _safe_median(d_col[sm])
            s_n = _safe_median(n_col[sm])
            s_p = _safe_median(p_col[sm])
            rec[f"day_lst_{sk}_c"] = s_d
            rec[f"night_lst_{sk}_c"] = s_n
            rec[f"day_night_diff_{sk}_c"] = (
                round(s_d - s_n, 3) if (s_d is not None and s_n is not None) else None
            )
            rec[f"paired_diff_{sk}_c"] = s_p
            rec[f"day_valid_frac_{sk}"] = round(float(np.isfinite(d_col[sm]).mean()), 4)
            rec[f"night_valid_frac_{sk}"] = round(float(np.isfinite(n_col[sm]).mean()), 4)

        records.append(rec)

    h3_df = pd.DataFrame(records)

    # Compute relative anomalies vs Bengaluru metropolitan median & seasonal persistence flags
    metro_day_med = float(h3_df["day_lst_median_c"].median())
    metro_night_med = float(h3_df["night_lst_median_c"].median())
    h3_df["day_anomaly_vs_metro_c"] = (h3_df["day_lst_median_c"] - metro_day_med).round(3)
    h3_df["night_anomaly_vs_metro_c"] = (h3_df["night_lst_median_c"] - metro_night_med).round(3)

    day_warm_seasons = np.zeros(len(h3_df), dtype=np.int8)
    night_warm_seasons = np.zeros(len(h3_df), dtype=np.int8)
    for sk in SEASONS:
        s_d_p75 = float(h3_df[f"day_lst_{sk}_c"].quantile(0.75))
        s_n_p75 = float(h3_df[f"night_lst_{sk}_c"].quantile(0.75))
        day_warm_seasons += (h3_df[f"day_lst_{sk}_c"] >= s_d_p75).fillna(False).to_numpy(dtype=np.int8)
        night_warm_seasons += (h3_df[f"night_lst_{sk}_c"] >= s_n_p75).fillna(False).to_numpy(dtype=np.int8)

    diff_p25 = float(h3_df["day_night_diff_c"].quantile(0.25))
    night_p75 = float(h3_df["night_lst_median_c"].quantile(0.75))
    h3_df["day_warm_season_count"] = day_warm_seasons
    h3_df["night_warm_season_count"] = night_warm_seasons
    h3_df["persistent_day_warmth"] = day_warm_seasons >= 3
    h3_df["persistent_night_warmth"] = night_warm_seasons >= 3
    h3_df["persistent_day_and_night_warmth"] = (day_warm_seasons >= 3) & (night_warm_seasons >= 3)
    h3_df["small_diurnal_cooling_with_warm_night"] = (
        (h3_df["day_night_diff_c"] <= diff_p25) & (h3_df["night_lst_median_c"] >= night_p75)
    ).fillna(False)

    # Aggregate to 369 GBA wards via exact EPSG:32643 area-weighted crosswalk
    cw = pd.read_parquet(CROSSWALK_PATH)
    wards_gj = json.loads(WARDS_GEOJSON_PATH.read_text(encoding="utf-8"))
    ward_meta = {
        str(f["properties"]["gba_ward_uid"]): f["properties"]
        for f in wards_gj.get("features", [])
    }

    h3_lookup = h3_df.set_index("h3_index")
    agg_cols = [
        "day_lst_median_c", "day_lst_mean_c", "day_lst_iqr_c", "day_interannual_std_c",
        "night_lst_median_c", "night_lst_mean_c", "night_lst_iqr_c", "night_interannual_std_c",
        "day_night_diff_c", "paired_day_night_diff_c",
        "day_anomaly_vs_metro_c", "night_anomaly_vs_metro_c",
        "day_valid_fraction", "night_valid_fraction",
        "day_cloud_masked_fraction", "night_cloud_masked_fraction",
        "median_day_overpass_local_hr", "median_night_overpass_local_hr",
        *[f"day_lst_{yr}_c" for yr in YEARS],
        *[f"night_lst_{yr}_c" for yr in YEARS],
        *[f"day_lst_{sk}_c" for sk in SEASONS],
        *[f"night_lst_{sk}_c" for sk in SEASONS],
        *[f"day_night_diff_{sk}_c" for sk in SEASONS],
        *[f"paired_diff_{sk}_c" for sk in SEASONS],
        *[f"day_valid_frac_{sk}" for sk in SEASONS],
        *[f"night_valid_frac_{sk}" for sk in SEASONS],
    ]

    ward_rows: list[dict[str, Any]] = []
    for w_uid, grp in cw.groupby("gba_ward_uid"):
        w_uid_s = str(w_uid)
        meta = ward_meta.get(w_uid_s, {})
        ward_area = float(meta.get("ward_area_km2") or grp["overlap_area_km2"].sum())
        sub = grp.merge(h3_lookup, left_on="h3_cell_id", right_index=True, how="left")
        weights = sub["ward_area_weight"].to_numpy(dtype=np.float64)

        w_rec: dict[str, Any] = {
            "gba_ward_uid": w_uid_s,
            "ward_name": str(meta.get("ward_name") or w_uid_s),
            "corporation": str(meta.get("corporation") or grp["corporation"].iloc[0]),
            "ward_area_km2": round(ward_area, 4),
            "intersecting_h3_cell_count": int(len(sub)),
            "unique_viirs_pixel_count": int(sub["viirs_pixel_id"].dropna().nunique()),
            "is_small_ward_sub_viirs_1km": bool(ward_area < VIIRS_PIXEL_AREA_KM2),
            "total_composites": n_comp,
        }

        for col in agg_cols:
            vals = pd.to_numeric(sub[col], errors="coerce").to_numpy(dtype=np.float64)
            ok = np.isfinite(vals) & np.isfinite(weights) & (weights > 0)
            w_sum = float(weights[ok].sum())
            w_rec[col] = round(float(np.sum(vals[ok] * weights[ok]) / w_sum), 3) if w_sum > 0 else None

        # Valid area coverage based on daytime & nighttime availability
        d_ok_area = float(weights[np.isfinite(pd.to_numeric(sub["day_lst_median_c"], errors="coerce"))].sum())
        n_ok_area = float(weights[np.isfinite(pd.to_numeric(sub["night_lst_median_c"], errors="coerce"))].sum())
        cov_frac = round(min(1.0, min(d_ok_area, n_ok_area)), 4)
        w_rec["valid_area_coverage_fraction"] = cov_frac
        w_rec["day_obs_count_mean"] = round(float(sub["day_obs_count"].mean()), 1) if sub["day_obs_count"].notna().any() else 0.0
        w_rec["night_obs_count_mean"] = round(float(sub["night_obs_count"].mean()), 1) if sub["night_obs_count"].notna().any() else 0.0
        w_rec["paired_obs_count_mean"] = round(float(sub["paired_obs_count"].mean()), 1) if sub["paired_obs_count"].notna().any() else 0.0
        w_rec["completeness_status"] = (
            "complete" if cov_frac >= 0.99 and not w_rec["is_small_ward_sub_viirs_1km"]
            else ("partial" if cov_frac > 0 else "unavailable")
        )
        ward_rows.append(w_rec)

    ward_df = pd.DataFrame(ward_rows).sort_values("gba_ward_uid").reset_index(drop=True)

    # Ward-level persistence flags (within GBA wards)
    w_d_p75 = float(ward_df["day_lst_median_c"].quantile(0.75))
    w_n_p75 = float(ward_df["night_lst_median_c"].quantile(0.75))
    w_diff_p25 = float(ward_df["day_night_diff_c"].quantile(0.25))
    ward_df["persistent_day_warmth"] = (ward_df["day_lst_median_c"] >= w_d_p75).fillna(False)
    ward_df["persistent_night_warmth"] = (ward_df["night_lst_median_c"] >= w_n_p75).fillna(False)
    ward_df["persistent_day_and_night_warmth"] = ward_df["persistent_day_warmth"] & ward_df["persistent_night_warmth"]
    ward_df["small_diurnal_cooling_with_warm_night"] = (
        (ward_df["day_night_diff_c"] <= w_diff_p25) & (ward_df["night_lst_median_c"] >= w_n_p75)
    ).fillna(False)

    # Descriptive spatial & temporal correlations (Stage 13 Section 5 — observational only, NEVER causal!)
    from app.services.urban_lst_serving import get_urban_lst_service
    from app.services.urban_vulnerability import get_urban_vulnerability_grid_scores

    tb_resp = get_urban_lst_service().get_predictions(location="bengaluru", requested_track="track_b_static_v1", limit=5000)
    tb_df = pd.DataFrame(
        [{"h3_index": p.h3_index, "track_b_delta_lst_c": p.predicted_delta_lst_c} for p in tb_resp.predictions],
        columns=["h3_index", "track_b_delta_lst_c"],
    )
    vuln_resp = get_urban_vulnerability_grid_scores(location="bengaluru", resolution=8, year=2050, scenario="ssp245", month=4)
    vuln_df = pd.DataFrame(
        [{"h3_index": c.h3_cell_id, "cmip6_heat_hazard": c.heat_hazard_score, "population_exposure": c.population_exposure_score} for c in vuln_resp.cells]
    )

    merged_h3 = (
        h3_df.merge(
            static_h3[["h3_index", "built_up_fraction", "tree_cover_fraction", "water_fraction", "population_density_per_km2"]],
            on="h3_index",
            how="left",
        )
        .merge(tb_df, on="h3_index", how="left")
        .merge(vuln_df, on="h3_index", how="left")
    )

    corr_targets = [
        ("built_up_fraction", "ESA WorldCover 2021 Built-Up Fraction"),
        ("tree_cover_fraction", "ESA WorldCover 2021 Tree-Cover Fraction"),
        ("water_fraction", "ESA WorldCover 2021 Water Fraction"),
        ("population_density_per_km2", "WorldPop 2020 Population Density"),
        ("track_b_delta_lst_c", "Landsat Track B Daytime ΔLST (2021-2025)"),
        ("cmip6_heat_hazard", "CMIP6 Macro Heat Hazard (SSP2-4.5, 2050 Apr)"),
    ]
    h3_correlations: dict[str, dict[str, Any]] = {}
    for viirs_col in ("day_lst_median_c", "night_lst_median_c", "day_night_diff_c"):
        h3_correlations[viirs_col] = {
            t_col: {"label": t_label, **_corr_pair(merged_h3[viirs_col], merged_h3[t_col])}
            for t_col, t_label in corr_targets
        }

    # Seasonal citywide summary
    seasonal_summary = []
    for sk in SEASONS:
        seasonal_summary.append(
            {
                "season_key": sk,
                "season_label": SEASON_LABELS[sk],
                "metro_day_median_c": _safe_median(h3_df[f"day_lst_{sk}_c"].to_numpy(dtype=np.float64)),
                "metro_night_median_c": _safe_median(h3_df[f"night_lst_{sk}_c"].to_numpy(dtype=np.float64)),
                "metro_day_night_diff_c": _safe_median(h3_df[f"day_night_diff_{sk}_c"].to_numpy(dtype=np.float64)),
                "gba_day_median_c": _safe_median(ward_df[f"day_lst_{sk}_c"].to_numpy(dtype=np.float64)),
                "gba_night_median_c": _safe_median(ward_df[f"night_lst_{sk}_c"].to_numpy(dtype=np.float64)),
                "mean_day_valid_fraction": round(float(h3_df[f"day_valid_frac_{sk}"].mean()), 4),
                "mean_night_valid_fraction": round(float(h3_df[f"night_valid_frac_{sk}"].mean()), 4),
            }
        )

    # Top/bottom wards for analysis summary
    top_night_wards = (
        ward_df.nlargest(10, "night_lst_median_c")[
            ["gba_ward_uid", "ward_name", "corporation", "day_lst_median_c", "night_lst_median_c", "day_night_diff_c", "unique_viirs_pixel_count", "is_small_ward_sub_viirs_1km"]
        ].to_dict(orient="records")
    )
    top_day_wards = (
        ward_df.nlargest(10, "day_lst_median_c")[
            ["gba_ward_uid", "ward_name", "corporation", "day_lst_median_c", "night_lst_median_c", "day_night_diff_c", "unique_viirs_pixel_count", "is_small_ward_sub_viirs_1km"]
        ].to_dict(orient="records")
    )
    smallest_diff_warm_night_wards = (
        ward_df[ward_df["small_diurnal_cooling_with_warm_night"]]
        .nsmallest(10, "day_night_diff_c")[
            ["gba_ward_uid", "ward_name", "corporation", "day_lst_median_c", "night_lst_median_c", "day_night_diff_c", "unique_viirs_pixel_count"]
        ].to_dict(orient="records")
    )

    # Save deployment assets
    DEPLOY_DIR.mkdir(parents=True, exist_ok=True)
    h3_df.to_parquet(H3_OUT_PATH, index=False)
    ward_df.to_parquet(WARD_OUT_PATH, index=False)

    analysis_payload = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "product": "NASA VIIRS VNP21A2 Version 2 (8-Day 1 km Day/Night LST&E, TES algorithm)",
        "doi": "https://doi.org/10.5067/VIIRS/VNP21A2.002",
        "window": {
            "start_date": valid_granules[0]["time_start"][:10],
            "end_date": valid_granules[-1]["time_end"][:10],
            "composite_count": n_comp,
            "years": list(YEARS),
        },
        "metro_summary": {
            "h3_cell_count": len(h3_df),
            "unique_native_viirs_pixels": unique_pixels,
            "day_lst_median_c": round(metro_day_med, 3),
            "night_lst_median_c": round(metro_night_med, 3),
            "day_night_diff_median_c": _safe_median(h3_df["day_night_diff_c"].to_numpy(dtype=np.float64)),
            "paired_day_night_diff_median_c": _safe_median(h3_df["paired_day_night_diff_c"].to_numpy(dtype=np.float64)),
            "mean_day_valid_fraction": round(float(h3_df["day_valid_fraction"].mean()), 4),
            "mean_night_valid_fraction": round(float(h3_df["night_valid_fraction"].mean()), 4),
            "mean_day_cloud_masked_fraction": round(float(h3_df["day_cloud_masked_fraction"].mean()), 4),
            "mean_night_cloud_masked_fraction": round(float(h3_df["night_cloud_masked_fraction"].mean()), 4),
            "median_day_overpass_local_hr": _safe_median(h3_df["median_day_overpass_local_hr"].to_numpy(dtype=np.float64)),
            "median_night_overpass_local_hr": _safe_median(h3_df["median_night_overpass_local_hr"].to_numpy(dtype=np.float64)),
            "persistent_day_warmth_cells": int(h3_df["persistent_day_warmth"].sum()),
            "persistent_night_warmth_cells": int(h3_df["persistent_night_warmth"].sum()),
            "persistent_both_warmth_cells": int(h3_df["persistent_day_and_night_warmth"].sum()),
        },
        "gba_ward_summary": {
            "ward_count": len(ward_df),
            "small_wards_sub_viirs_1km_count": int(ward_df["is_small_ward_sub_viirs_1km"].sum()),
            "day_lst_median_c": _safe_median(ward_df["day_lst_median_c"].to_numpy(dtype=np.float64)),
            "night_lst_median_c": _safe_median(ward_df["night_lst_median_c"].to_numpy(dtype=np.float64)),
            "day_night_diff_median_c": _safe_median(ward_df["day_night_diff_c"].to_numpy(dtype=np.float64)),
            "persistent_both_warmth_wards": int(ward_df["persistent_day_and_night_warmth"].sum()),
        },
        "seasonal_summary": seasonal_summary,
        "descriptive_correlations_h3_r8": h3_correlations,
        "top_night_lst_wards": top_night_wards,
        "top_day_lst_wards": top_day_wards,
        "smallest_diurnal_diff_warm_night_wards": smallest_diff_warm_night_wards,
        "scientific_disclaimers": [
            "Observational correlations do NOT establish causal effects.",
            "VIIRS VNP21A2.002 LST is radiative skin temperature at ~926.6 m native resolution (~13:00-13:30 and ~01:00-01:30 LST), NOT 2m air temperature, UTCI, indoor temperature, or direct human thermal comfort.",
            "Agreement or divergence between VIIRS (~1 km, ~13:30 LST, TES) and Landsat Track B (~100 m TIRS, ~10:30 LST, single-channel scene-relative ΔLST) reflects differences in sensor, spatial scale, overpass time, and algorithm.",
            "A smaller day-night LST difference does not by itself establish poor nighttime human thermal comfort.",
        ],
    }
    ANALYSIS_OUT_PATH.write_text(json.dumps(analysis_payload, indent=2), encoding="utf-8")

    manifest = {
        "asset_version": "v1",
        "stage": "Stage 13 — Historical Day/Night Urban Heat Intelligence",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "product": {
            "short_name": "VNP21A2",
            "version": "002",
            "long_name": "VIIRS/NPP Land Surface Temperature/Emissivity 8-Day L3 Global 1km SIN Grid",
            "platform": "Suomi-NPP",
            "sensor": "VIIRS (TIR bands M14 8.55 µm, M15 10.76 µm, M16 12.01 µm)",
            "algorithm": "Temperature/Emissivity Separation (TES)",
            "doi": "10.5067/VIIRS/VNP21A2.002",
            "doi_url": "https://doi.org/10.5067/VIIRS/VNP21A2.002",
            "provider": "NASA LP DAAC / VIIRS Land SIPS",
            "license_attribution": "NASA Earthdata Open Data Policy (public domain / open scientific reuse with DOI citation).",
            "tile": "h25v07",
            "native_crs_wkt": crs_wkt,
            "native_pixel_resolution_m": round(VIIRS_PIXEL_RES_M, 3),
            "native_pixel_area_km2": round(VIIRS_PIXEL_AREA_KM2, 4),
            "scale_factor_k": 0.02,
            "fill_value": 0,
        },
        "temporal_coverage": {
            "start_date": valid_granules[0]["time_start"][:10],
            "end_date": valid_granules[-1]["time_end"][:10],
            "composite_interval_days": 8,
            "granules_cataloged": len(granules),
            "granules_processed": n_comp,
            "download_stats": dl_stats,
        },
        "qc_filtering": {
            "rule": "raw_lst in [7500, 65535] AND (mandatory_qa == 0 OR (mandatory_qa == 1 AND cloud_bits <= 1 AND accuracy_bits <= 2)) AND lst_c in [-20, 80]",
            "missing_value_policy": "Preserved strictly as NaN/null; never coerced to 0.0.",
        },
        "spatial_aggregation": {
            "h3_method": "Exact centroid-to-native-Sinusoidal-pixel lookup (NO upsampling; 4,752 H3 r8 cells mapped onto unique ~926.6 m VIIRS pixels).",
            "gba_ward_method": "Exact EPSG:32643 area-weighted mean of valid H3 r8 cells via bengaluru_gba_wards_r8_crosswalk_v1.parquet.",
            "small_ward_threshold_km2": round(VIIRS_PIXEL_AREA_KM2, 4),
            "small_wards_sub_viirs_1km_count": int(ward_df["is_small_ward_sub_viirs_1km"].sum()),
        },
        "files": {
            H3_OUT_PATH.name: {"rows": len(h3_df), "bytes": H3_OUT_PATH.stat().st_size, "sha256": _sha256(H3_OUT_PATH)},
            WARD_OUT_PATH.name: {"rows": len(ward_df), "bytes": WARD_OUT_PATH.stat().st_size, "sha256": _sha256(WARD_OUT_PATH)},
            ANALYSIS_OUT_PATH.name: {"bytes": ANALYSIS_OUT_PATH.stat().st_size, "sha256": _sha256(ANALYSIS_OUT_PATH)},
        },
    }
    MANIFEST_OUT_PATH.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    elapsed = time.perf_counter() - t0
    print(f"=== Stage 13 VIIRS preparation COMPLETE in {elapsed:.1f}s ===", flush=True)
    print(f"Metro medians: Day={metro_day_med:.2f} °C, Night={metro_night_med:.2f} °C, Diff={analysis_payload['metro_summary']['day_night_diff_median_c']} °C", flush=True)
    print(f"Valid fractions: Day={analysis_payload['metro_summary']['mean_day_valid_fraction']*100:.1f}%, Night={analysis_payload['metro_summary']['mean_night_valid_fraction']*100:.1f}%", flush=True)
    print(f"Small GBA wards (<0.86 km² VIIRS pixel): {analysis_payload['gba_ward_summary']['small_wards_sub_viirs_1km_count']}/369", flush=True)


if __name__ == "__main__":
    main()
