"""Scene-matched Landsat Collection 2 Level-2 optical spectral indices for Bengaluru H3 r8.

Extracts windowed 30m native OLI surface reflectance bands (SR_B2..SR_B7) for the
exact accepted Landsat scenes in the Stage 1C LST cache, applies USGS C2 L2 optical
scaling and QA masks, computes per-cell H3 r8 median spectral indices, and joins
them to the Stage 2B ML feature dataset without modifying any Stage 2B/2C artefacts.

Implemented optical indices:
- NDVI  = (SR_B5 - SR_B4) / (SR_B5 + SR_B4)   [vegetation presence & condition]
- NDBI  = (SR_B6 - SR_B5) / (SR_B6 + SR_B5)   [built-up / dry surface intensity proxy]
- NDMI  = (SR_B5 - SR_B6) / (SR_B5 + SR_B6)   [stored for traceability; exact -NDBI, excluded from ML inputs]
- MNDWI = (SR_B3 - SR_B6) / (SR_B3 + SR_B6)   [open water & surface moisture]
- Albedo (Liang 2001 Landsat OLI shortwave broadband):
    0.356*SR_B2 + 0.130*SR_B4 + 0.373*SR_B5 + 0.085*SR_B6 + 0.072*SR_B7 - 0.0018
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import time
from typing import Any, Sequence

import httpx
import numpy as np
import pandas as pd
import rasterio
from rasterio.features import rasterize
from rasterio.warp import transform_geom
from rasterio.windows import Window, from_bounds

from app.models.schemas import UrbanGridCell
from app.services.urban_grid import get_urban_grid
from app.services.urban_lst import (
    DEFAULT_LST_CACHE_DIR,
    LANDSAT_COLLECTION,
    PLANETARY_COMPUTER_SAS_TOKEN_URL,
    PLANETARY_COMPUTER_STAC_SEARCH_URL,
    QA_PIXEL_REJECT_MASK,
    QA_RADSAT_TERRAIN_OCCLUSION_BIT,
    PlanetaryComputerSasTokenManager,
    atomic_write_text,
    gdal_cog_env_options,
    is_auth_or_token_error,
    manifest_path as lst_manifest_path,
)
from app.services.urban_lst_features import (
    CORE_ML_FEATURES,
    DEFAULT_ML_CACHE_DIR,
    load_bengaluru_lst_feature_dataset,
)


DEFAULT_OPTICAL_CACHE_DIR = DEFAULT_LST_CACHE_DIR / "optical"
DEFAULT_STAGE3_OPTICAL_ML_DIR = DEFAULT_ML_CACHE_DIR / "stage3_optical"

# Official USGS Landsat Collection 2 Level-2 Surface Reflectance scaling:
#   SR = DN * 0.0000275 - 0.2
# Valid physical reflectance [0.0, 1.0] corresponds to 7273 <= DN <= 43636 (fill = 0).
SR_SCALE = 0.0000275
SR_OFFSET = -0.2
SR_FILL_DN = 0
SR_MIN_VALID = 0.0
SR_MAX_VALID = 1.0

# USGS Landsat 8/9 C2 QA_RADSAT optical bits for SR_B2..SR_B7 (bits 1..6) + Bit 11 terrain occlusion:
#   Bit 1: Band 2 (Blue), Bit 2: Band 3 (Green), Bit 3: Band 4 (Red),
#   Bit 4: Band 5 (NIR),  Bit 5: Band 6 (SWIR1), Bit 6: Band 7 (SWIR2),
#   Bit 11: Terrain occlusion.
OPTICAL_RADSAT_REJECT_MASK = (
    (1 << 1)
    | (1 << 2)
    | (1 << 3)
    | (1 << 4)
    | (1 << 5)
    | (1 << 6)
    | QA_RADSAT_TERRAIN_OCCLUSION_BIT
)

OPTICAL_ASSET_ALIASES: dict[str, tuple[str, ...]] = {
    "blue": ("blue", "SR_B2", "sr_b2"),
    "green": ("green", "SR_B3", "sr_b3"),
    "red": ("red", "SR_B4", "sr_b4"),
    "nir": ("nir08", "SR_B5", "sr_b5"),
    "swir1": ("swir16", "SR_B6", "sr_b6"),
    "swir2": ("swir22", "SR_B7", "sr_b7"),
    "qa_pixel": ("qa_pixel", "QA_PIXEL"),
    "qa_radsat": ("qa_radsat", "QA_RADSAT"),
}

# Approved non-redundant optical ML features (NDMI is excluded because NDMI == -NDBI identically).
OPTICAL_ML_FEATURES: tuple[str, ...] = (
    "ndvi_median",
    "ndbi_median",
    "mndwi_median",
    "albedo_median",
)


@dataclass(frozen=True)
class OpticalSceneRecord:
    scene_id: str
    acquisition_date: str
    platform: str
    assets: dict[str, str]


def scale_landsat_sr(dn: np.ndarray) -> np.ndarray:
    """Convert USGS Landsat Collection 2 Level-2 SR DN to physical reflectance."""
    return np.asarray(dn, dtype=np.float64) * SR_SCALE + SR_OFFSET


def compute_optical_indices_and_mask(
    *,
    blue_dn: np.ndarray,
    green_dn: np.ndarray,
    red_dn: np.ndarray,
    nir_dn: np.ndarray,
    swir1_dn: np.ndarray,
    swir2_dn: np.ndarray,
    qa_pixel: np.ndarray,
    qa_radsat: np.ndarray,
) -> tuple[np.ndarray, dict[str, np.ndarray], dict[str, int]]:
    """Apply optical QA masks and compute NDVI, NDBI, NDMI, MNDWI, and Liang (2001) Albedo."""
    bands_dn = (blue_dn, green_dn, red_dn, nir_dn, swir1_dn, swir2_dn)
    fill_mask = np.zeros(blue_dn.shape, dtype=bool)
    for b_dn in bands_dn:
        fill_mask |= np.asarray(b_dn) == SR_FILL_DN

    qa_px_bad = (np.asarray(qa_pixel, dtype=np.uint16) & QA_PIXEL_REJECT_MASK) != 0
    radsat_bad = (np.asarray(qa_radsat, dtype=np.uint16) & OPTICAL_RADSAT_REJECT_MASK) != 0

    blue = scale_landsat_sr(blue_dn)
    green = scale_landsat_sr(green_dn)
    red = scale_landsat_sr(red_dn)
    nir = scale_landsat_sr(nir_dn)
    swir1 = scale_landsat_sr(swir1_dn)
    swir2 = scale_landsat_sr(swir2_dn)

    sr_out_of_range = np.zeros(blue.shape, dtype=bool)
    for sr in (blue, green, red, nir, swir1, swir2):
        sr_out_of_range |= (~np.isfinite(sr)) | (sr < SR_MIN_VALID) | (sr > SR_MAX_VALID)

    # Denominator guards for normalized difference ratios
    denom_ndvi = nir + red
    denom_ndbi = swir1 + nir
    denom_mndwi = green + swir1
    denom_bad = (
        (np.abs(denom_ndvi) <= 1e-6)
        | (np.abs(denom_ndbi) <= 1e-6)
        | (np.abs(denom_mndwi) <= 1e-6)
    )

    # Liang (2001) shortwave broadband albedo for Landsat OLI
    albedo = (
        0.356 * blue
        + 0.130 * red
        + 0.373 * nir
        + 0.085 * swir1
        + 0.072 * swir2
        - 0.0018
    )
    albedo_bad = (~np.isfinite(albedo)) | (albedo < 0.0) | (albedo > 1.0)

    valid_mask = (
        (~fill_mask)
        & (~qa_px_bad)
        & (~radsat_bad)
        & (~sr_out_of_range)
        & (~denom_bad)
        & (~albedo_bad)
    )

    safe_ndvi = np.where(np.abs(denom_ndvi) > 1e-6, (nir - red) / np.where(np.abs(denom_ndvi) > 1e-6, denom_ndvi, 1.0), np.nan)
    safe_ndbi = np.where(np.abs(denom_ndbi) > 1e-6, (swir1 - nir) / np.where(np.abs(denom_ndbi) > 1e-6, denom_ndbi, 1.0), np.nan)
    safe_ndmi = -safe_ndbi  # Exact mathematical identity: (nir - swir1)/(nir + swir1) == -ndbi
    safe_mndwi = np.where(np.abs(denom_mndwi) > 1e-6, (green - swir1) / np.where(np.abs(denom_mndwi) > 1e-6, denom_mndwi, 1.0), np.nan)

    indices = {
        "ndvi": np.clip(safe_ndvi, -1.0, 1.0),
        "ndbi": np.clip(safe_ndbi, -1.0, 1.0),
        "ndmi": np.clip(safe_ndmi, -1.0, 1.0),
        "mndwi": np.clip(safe_mndwi, -1.0, 1.0),
        "albedo": albedo,
    }
    qc_summary = {
        "total_window_pixels": int(blue.size),
        "valid_pixels": int(np.sum(valid_mask)),
        "rejected_fill": int(np.sum(fill_mask)),
        "rejected_qa_pixel": int(np.sum((~fill_mask) & qa_px_bad)),
        "rejected_qa_radsat_optical_or_terrain": int(np.sum((~fill_mask) & (~qa_px_bad) & radsat_bad)),
        "rejected_sr_out_of_range": int(np.sum((~fill_mask) & (~qa_px_bad) & (~radsat_bad) & sr_out_of_range)),
        "rejected_denom_or_albedo_bounds": int(
            np.sum((~fill_mask) & (~qa_px_bad) & (~radsat_bad) & (~sr_out_of_range) & (denom_bad | albedo_bad))
        ),
    }
    return valid_mask, indices, qc_summary


def load_accepted_lst_scene_ids(
    lst_cache_dir: Path = DEFAULT_LST_CACHE_DIR,
    h3_resolution: int = 8,
) -> list[str]:
    m_path = lst_manifest_path(lst_cache_dir, h3_resolution)
    if not m_path.is_file():
        raise FileNotFoundError(f"Stage 1C LST manifest not found: {m_path}")
    manifest = json.loads(m_path.read_text(encoding="utf-8"))
    return [
        str(s["scene_id"])
        for s in manifest.get("scenes") or []
        if s.get("status") == "accepted"
    ]


def resolve_optical_assets(raw_assets: dict[str, Any]) -> dict[str, str]:
    resolved: dict[str, str] = {}
    for canonical, aliases in OPTICAL_ASSET_ALIASES.items():
        for alias in aliases:
            obj = raw_assets.get(alias)
            if isinstance(obj, dict) and obj.get("href"):
                resolved[canonical] = str(obj["href"])
                break
    return resolved


def discover_optical_assets_for_scenes(
    scene_ids: Sequence[str],
    *,
    stac_search_url: str = PLANETARY_COMPUTER_STAC_SEARCH_URL,
    http_client: httpx.Client | None = None,
    timeout_s: float = 30.0,
) -> list[OpticalSceneRecord]:
    """Query Planetary Computer STAC for exact accepted scene IDs and resolve SR_B2..B7 assets."""
    if not scene_ids:
        return []
    owns = http_client is None
    client = http_client or httpx.Client(timeout=timeout_s)
    try:
        resp = client.post(
            stac_search_url,
            json={
                "collections": [LANDSAT_COLLECTION],
                "ids": list(scene_ids),
                "limit": max(50, len(scene_ids)),
            },
            timeout=timeout_s,
        )
        resp.raise_for_status()
        features = resp.json().get("features") or []
    finally:
        if owns:
            client.close()

    records: list[OpticalSceneRecord] = []
    for item in features:
        sid = str(item.get("id") or "")
        props = item.get("properties") or {}
        dt_raw = str(props.get("datetime") or "")
        adate = dt_raw[:10] if len(dt_raw) >= 10 else ""
        assets = resolve_optical_assets(item.get("assets") or {})
        if not sid or not all(k in assets for k in OPTICAL_ASSET_ALIASES):
            continue
        records.append(
            OpticalSceneRecord(
                scene_id=sid,
                acquisition_date=adate,
                platform=str(props.get("platform") or "unknown").lower(),
                assets=assets,
            ),
        )
    return sorted(records, key=lambda r: (r.acquisition_date, r.scene_id))


def read_windowed_optical_arrays(
    *,
    scene: OpticalSceneRecord,
    cells: list[UrbanGridCell],
    token_manager: PlanetaryComputerSasTokenManager | None = None,
) -> tuple[dict[str, np.ndarray], rasterio.Affine, str, list[tuple[int, UrbanGridCell, dict[str, Any]]]]:
    """Read only the Bengaluru UTM window for all 8 optical + QA bands."""
    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            if attempt > 0 and token_manager is not None:
                token_manager.get_token(force_refresh=True)
            signed = {
                k: (token_manager.sign_url(href, force_refresh=False) if token_manager else href)
                for k, href in scene.assets.items()
            }
            env_opts = gdal_cog_env_options(signed["nir"])
            with rasterio.Env(**env_opts):
                with rasterio.open(signed["nir"]) as ref_ds:
                    crs_str = ref_ds.crs.to_string() if ref_ds.crs else "EPSG:4326"
                    is_wgs84 = (not ref_ds.crs) or (crs_str == "EPSG:4326")
                    prepared_cells: list[tuple[int, UrbanGridCell, dict[str, Any]]] = []
                    min_xs, min_ys, max_xs, max_ys = [], [], [], []
                    for idx, cell in enumerate(cells, start=1):
                        geom: dict[str, Any] = {"type": "Polygon", "coordinates": [cell.polygon]}
                        if not is_wgs84:
                            geom = transform_geom("EPSG:4326", ref_ds.crs, geom)
                        ring = geom["coordinates"][0]
                        xs = [float(p[0]) for p in ring]
                        ys = [float(p[1]) for p in ring]
                        min_xs.append(min(xs))
                        min_ys.append(min(ys))
                        max_xs.append(max(xs))
                        max_ys.append(max(ys))
                        prepared_cells.append((idx, cell, geom))

                    raw_win = from_bounds(
                        min(min_xs), min(min_ys), max(max_xs), max(max_ys),
                        transform=ref_ds.transform,
                    )
                    c0 = max(0, math.floor(raw_win.col_off) - 1)
                    r0 = max(0, math.floor(raw_win.row_off) - 1)
                    c1 = min(ref_ds.width, math.ceil(raw_win.col_off + raw_win.width) + 1)
                    r1 = min(ref_ds.height, math.ceil(raw_win.row_off + raw_win.height) + 1)
                    read_win = Window(c0, r0, c1 - c0, r1 - r0)
                    win_transform = ref_ds.window_transform(read_win)
                    ref_shape = (ref_ds.height, ref_ds.width)
                    ref_transform = ref_ds.transform
                    arrays: dict[str, np.ndarray] = {
                        "nir": ref_ds.read(1, window=read_win, masked=False),
                    }

                for band_key in ("blue", "green", "red", "swir1", "swir2", "qa_pixel", "qa_radsat"):
                    with rasterio.open(signed[band_key]) as ds:
                        if ds.shape == ref_shape and ds.transform == ref_transform:
                            b_win = read_win
                        else:
                            b_raw = from_bounds(
                                min(min_xs), min(min_ys), max(max_xs), max(max_ys),
                                transform=ds.transform,
                            )
                            b_win = Window(
                                max(0, math.floor(b_raw.col_off) - 1),
                                max(0, math.floor(b_raw.row_off) - 1),
                                int(read_win.width),
                                int(read_win.height),
                            )
                        arrays[band_key] = ds.read(1, window=b_win, masked=False)

                return arrays, win_transform, crs_str, prepared_cells
        except (OSError, RuntimeError, ValueError, rasterio.errors.RasterioError) as exc:
            last_exc = exc
            if attempt == 0 and token_manager is not None and is_auth_or_token_error(exc):
                continue
            raise
    assert last_exc is not None
    raise last_exc


def aggregate_optical_scene_to_h3(
    *,
    scene: OpticalSceneRecord,
    cells: list[UrbanGridCell],
    min_cell_valid_pixel_fraction: float = 0.70,
    token_manager: PlanetaryComputerSasTokenManager | None = None,
) -> dict[str, Any]:
    """Extract and aggregate optical spectral indices per H3 cell for one Landsat scene."""
    started = time.perf_counter()
    try:
        arrays, win_transform, crs_str, prepared_cells = read_windowed_optical_arrays(
            scene=scene,
            cells=cells,
            token_manager=token_manager,
        )
    except Exception as exc:
        return {
            "scene_id": scene.scene_id,
            "acquisition_date": scene.acquisition_date,
            "platform": scene.platform,
            "status": "failed",
            "error": f"{type(exc).__name__}: {exc}",
            "processing_time_s": round(time.perf_counter() - started, 3),
            "records": [],
        }

    valid_mask, indices, qc_summary = compute_optical_indices_and_mask(
        blue_dn=arrays["blue"],
        green_dn=arrays["green"],
        red_dn=arrays["red"],
        nir_dn=arrays["nir"],
        swir1_dn=arrays["swir1"],
        swir2_dn=arrays["swir2"],
        qa_pixel=arrays["qa_pixel"],
        qa_radsat=arrays["qa_radsat"],
    )

    win_h, win_w = arrays["nir"].shape
    cell_grid = rasterize(
        [(geom, idx) for idx, _c, geom in prepared_cells],
        out_shape=(win_h, win_w),
        transform=win_transform,
        fill=0,
        all_touched=False,
        dtype=np.int32,
    )
    total_px_per_cell = np.bincount(cell_grid.ravel(), minlength=len(prepared_cells) + 1)

    in_cell_valid = (cell_grid > 0) & valid_mask
    valid_cids = cell_grid[in_cell_valid]
    order = np.argsort(valid_cids, kind="mergesort")
    sorted_cids = valid_cids[order]
    sorted_idx_vals = {k: v[in_cell_valid][order] for k, v in indices.items()}

    unique_cids, starts, counts = np.unique(sorted_cids, return_index=True, return_counts=True)
    slices = {int(c): (int(s), int(s + n)) for c, s, n in zip(unique_cids.tolist(), starts.tolist(), counts.tolist())}

    records: list[dict[str, Any]] = []
    valid_cells = 0
    for idx, cell, _geom in prepared_cells:
        tot_px = int(total_px_per_cell[idx])
        bounds = slices.get(idx)
        val_px = (bounds[1] - bounds[0]) if bounds is not None else 0
        v_frac = (val_px / tot_px) if tot_px > 0 else 0.0
        if tot_px > 0 and val_px > 0 and v_frac >= min_cell_valid_pixel_fraction:
            s_i, e_i = bounds  # type: ignore[misc]
            ndvi_med = round(float(np.median(sorted_idx_vals["ndvi"][s_i:e_i])), 6)
            ndbi_med = round(float(np.median(sorted_idx_vals["ndbi"][s_i:e_i])), 6)
            ndmi_med = round(float(np.median(sorted_idx_vals["ndmi"][s_i:e_i])), 6)
            mndwi_med = round(float(np.median(sorted_idx_vals["mndwi"][s_i:e_i])), 6)
            albedo_med = round(float(np.median(sorted_idx_vals["albedo"][s_i:e_i])), 6)
            valid_cells += 1
        else:
            ndvi_med = ndbi_med = ndmi_med = mndwi_med = albedo_med = None

        records.append(
            {
                "scene_id": scene.scene_id,
                "acquisition_date": scene.acquisition_date,
                "platform": scene.platform,
                "h3_cell_id": cell.h3_cell_id,
                "optical_valid_pixel_count": val_px,
                "optical_total_pixel_count": tot_px,
                "optical_valid_pixel_fraction": round(v_frac, 6),
                "ndvi_median": ndvi_med,
                "ndbi_median": ndbi_med,
                "ndmi_median": ndmi_med,
                "mndwi_median": mndwi_med,
                "albedo_median": albedo_med,
            },
        )

    return {
        "scene_id": scene.scene_id,
        "acquisition_date": scene.acquisition_date,
        "platform": scene.platform,
        "status": "completed",
        "valid_cell_count": valid_cells,
        "total_cell_count": len(prepared_cells),
        "window_shape": [int(win_h), int(win_w)],
        "crs": crs_str,
        "pixel_qc_summary": qc_summary,
        "processing_time_s": round(time.perf_counter() - started, 3),
        "error": None,
        "records": records,
    }


def optical_scene_meta_path(cache_dir: Path, scene_id: str) -> Path:
    return cache_dir / "scenes" / f"{scene_id}.meta.json"


def optical_scene_jsonl_path(cache_dir: Path, scene_id: str) -> Path:
    return cache_dir / "scenes" / f"{scene_id}.jsonl"


def optical_combined_path(cache_dir: Path, h3_resolution: int = 8) -> Path:
    return cache_dir / f"bengaluru_landsat_optical_h3_r{h3_resolution}.jsonl"


def optical_manifest_path(cache_dir: Path, h3_resolution: int = 8) -> Path:
    return cache_dir / f"bengaluru_landsat_optical_h3_r{h3_resolution}_manifest.json"


def is_optical_scene_cached(cache_dir: Path, scene_id: str) -> tuple[bool, dict[str, Any] | None]:
    mp = optical_scene_meta_path(cache_dir, scene_id)
    jp = optical_scene_jsonl_path(cache_dir, scene_id)
    if not mp.is_file() or not jp.is_file():
        return False, None
    try:
        meta = json.loads(mp.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False, None
    return meta.get("status") == "completed", meta


def harvest_bengaluru_optical_indices(
    *,
    scenes: list[OpticalSceneRecord] | None = None,
    cells: list[UrbanGridCell] | None = None,
    optical_cache_dir: Path = DEFAULT_OPTICAL_CACHE_DIR,
    lst_cache_dir: Path = DEFAULT_LST_CACHE_DIR,
    h3_resolution: int = 8,
    min_cell_valid_pixel_fraction: float = 0.70,
    force: bool = False,
    token_manager: PlanetaryComputerSasTokenManager | None = None,
    http_client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Resumable harvesting of optical spectral indices for all accepted Stage 1C scenes."""
    started = time.perf_counter()
    grid_cells = cells or get_urban_grid("Bengaluru", resolution=h3_resolution).cells
    if scenes is None:
        accepted_ids = load_accepted_lst_scene_ids(lst_cache_dir, h3_resolution)
        scene_list = discover_optical_assets_for_scenes(accepted_ids, http_client=http_client)
    else:
        scene_list = list(scenes)

    sas_mgr = token_manager or PlanetaryComputerSasTokenManager(
        token_url=PLANETARY_COMPUTER_SAS_TOKEN_URL,
        http_client=http_client,
    )
    (optical_cache_dir / "scenes").mkdir(parents=True, exist_ok=True)

    summaries: list[dict[str, Any]] = []
    skipped = 0
    processed = 0
    failed = 0

    for sc in scene_list:
        cached_ok, cached_meta = is_optical_scene_cached(optical_cache_dir, sc.scene_id)
        if cached_ok and not force and cached_meta is not None:
            skipped += 1
            summaries.append({**cached_meta, "resumed_from_cache": True})
            continue

        res = aggregate_optical_scene_to_h3(
            scene=sc,
            cells=grid_cells,
            min_cell_valid_pixel_fraction=min_cell_valid_pixel_fraction,
            token_manager=sas_mgr,
        )
        processed += 1
        records = res.pop("records", [])
        meta = {
            **res,
            "processed_at_utc": datetime.now(timezone.utc).isoformat(),
            "resumed_from_cache": False,
        }
        if res["status"] == "completed":
            body = "\n".join(json.dumps(r, separators=(",", ":")) for r in records) + "\n"
            atomic_write_text(optical_scene_jsonl_path(optical_cache_dir, sc.scene_id), body)
        else:
            failed += 1
        atomic_write_text(
            optical_scene_meta_path(optical_cache_dir, sc.scene_id),
            json.dumps(meta, indent=2),
        )
        summaries.append(meta)

    out_jsonl = optical_combined_path(optical_cache_dir, h3_resolution)
    out_tmp = out_jsonl.with_suffix(".jsonl.tmp")
    total_rows = 0
    completed_scenes = 0
    with out_tmp.open("w", encoding="utf-8") as dst:
        for meta in summaries:
            if meta.get("status") == "completed":
                completed_scenes += 1
                jp = optical_scene_jsonl_path(optical_cache_dir, str(meta["scene_id"]))
                with jp.open("r", encoding="utf-8") as src:
                    for line in src:
                        if line.strip():
                            dst.write(line)
                            total_rows += 1
    os.replace(out_tmp, out_jsonl)

    manifest = {
        "schema_version": "bengaluru_landsat_optical_h3_v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "total_runtime_s": round(time.perf_counter() - started, 2),
        "dataset_path": str(out_jsonl),
        "provenance": {
            "collection": LANDSAT_COLLECTION,
            "native_optical_resolution": "30m OLI",
            "sr_scaling": "SR = DN * 0.0000275 - 0.2 (valid physical range [0.0, 1.0])",
            "qa_radsat_reject_bits": "bits 1-6 (OLI B2-B7 saturation) + bit 11 (terrain occlusion)",
            "indices": {
                "ndvi_median": "(SR_B5 - SR_B4) / (SR_B5 + SR_B4)",
                "ndbi_median": "(SR_B6 - SR_B5) / (SR_B6 + SR_B5)",
                "ndmi_median": "(SR_B5 - SR_B6) / (SR_B5 + SR_B6) [exact -NDBI; excluded from ML features to avoid exact collinearity]",
                "mndwi_median": "(SR_B3 - SR_B6) / (SR_B3 + SR_B6)",
                "albedo_median": "Liang (2001): 0.356*B2 + 0.130*B4 + 0.373*B5 + 0.085*B6 + 0.072*B7 - 0.0018",
            },
        },
        "summary": {
            "requested_scenes": len(scene_list),
            "completed_scenes": completed_scenes,
            "failed_scenes": failed,
            "skipped_cached_scenes": skipped,
            "processed_this_run": processed,
            "total_rows": total_rows,
            "sas_token_fetches": sas_mgr.fetch_count,
        },
        "scenes": summaries,
    }
    atomic_write_text(
        optical_manifest_path(optical_cache_dir, h3_resolution),
        json.dumps(manifest, indent=2),
    )
    return manifest


def build_expanded_optical_ml_dataset(
    *,
    base_ml_cache_dir: Path = DEFAULT_ML_CACHE_DIR,
    optical_cache_dir: Path = DEFAULT_OPTICAL_CACHE_DIR,
    output_dir: Path = DEFAULT_STAGE3_OPTICAL_ML_DIR,
    h3_resolution: int = 8,
    write_cache: bool = True,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Left-join optical spectral indices onto the untouched Stage 2B Parquet by (scene_id, h3_cell_id)."""
    base_df = load_bengaluru_lst_feature_dataset(
        ml_cache_dir=base_ml_cache_dir,
        h3_resolution=h3_resolution,
    )
    opt_jsonl = optical_combined_path(optical_cache_dir, h3_resolution)
    if not opt_jsonl.is_file():
        raise FileNotFoundError(f"Consolidated optical JSONL not found: {opt_jsonl}")

    opt_rows: list[dict[str, Any]] = []
    seen_pairs: set[tuple[str, str]] = set()
    with opt_jsonl.open("r", encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            r = json.loads(line)
            pair = (str(r["scene_id"]), str(r["h3_cell_id"]))
            if pair in seen_pairs:
                raise ValueError(f"Duplicate optical (scene_id, h3_cell_id): {pair}")
            seen_pairs.add(pair)
            opt_rows.append(
                {
                    "scene_id": pair[0],
                    "h3_cell_id": pair[1],
                    "optical_valid_pixel_fraction": float(r["optical_valid_pixel_fraction"]),
                    "ndvi_median": float(r["ndvi_median"]) if r["ndvi_median"] is not None else float("nan"),
                    "ndbi_median": float(r["ndbi_median"]) if r["ndbi_median"] is not None else float("nan"),
                    "ndmi_median": float(r["ndmi_median"]) if r["ndmi_median"] is not None else float("nan"),
                    "mndwi_median": float(r["mndwi_median"]) if r["mndwi_median"] is not None else float("nan"),
                    "albedo_median": float(r["albedo_median"]) if r["albedo_median"] is not None else float("nan"),
                },
            )

    opt_df = pd.DataFrame(opt_rows)
    expanded = base_df.merge(
        opt_df,
        on=["scene_id", "h3_cell_id"],
        how="left",
        validate="one_to_one",
    )
    if len(expanded) != len(base_df):
        raise AssertionError("Row count changed during optical left join!")

    missing_counts = {
        col: int(expanded[col].isna().sum())
        for col in (*CORE_ML_FEATURES, *OPTICAL_ML_FEATURES, "ndmi_median")
    }
    manifest = {
        "schema_version": "bengaluru_lst_ml_stage3_optical_v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "total_rows": int(len(expanded)),
        "unique_h3_cells": int(expanded["h3_cell_id"].nunique()),
        "unique_scenes": int(expanded["scene_id"].nunique()),
        "core_features": list(CORE_ML_FEATURES),
        "optical_ml_features": list(OPTICAL_ML_FEATURES),
        "excluded_collinear_optical": {
            "ndmi_median": "Exact mathematical negative of ndbi_median (NDMI == -NDBI); retained in parquet metadata only, excluded from ML model inputs."
        },
        "missing_values_by_feature": missing_counts,
        "dataset_parquet": str(output_dir / f"bengaluru_lst_ml_dataset_r{h3_resolution}_optical.parquet"),
    }

    if write_cache:
        output_dir.mkdir(parents=True, exist_ok=True)
        out_p = output_dir / f"bengaluru_lst_ml_dataset_r{h3_resolution}_optical.parquet"
        tmp_p = out_p.with_suffix(".parquet.tmp")
        expanded.to_parquet(tmp_p, index=False)
        os.replace(tmp_p, out_p)
        atomic_write_text(
            output_dir / f"bengaluru_lst_ml_dataset_r{h3_resolution}_optical_manifest.json",
            json.dumps(manifest, indent=2),
        )

    return expanded, manifest
