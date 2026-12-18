"""Copernicus GLO-30 DEM terrain feature extraction for Bengaluru H3 r8 cells (Stage 4).

Fetches windowed Copernicus DEM GLO-30 (1 arc-second, ~30 m) Cloud Optimized GeoTIFFs
from Microsoft Planetary Computer, mosaics intersecting tiles seamlessly in EPSG:4326,
reprojects the buffered Bengaluru window to metric UTM Zone 43N (EPSG:32643, 30 m),
derives terrain features without boundary/seam artefacts, aggregates over exact H3 r8
polygons, and joins the static terrain table to the Stage 3 optical ML dataset without
modifying any Stage 2B, Stage 2C, or Stage 3 artefacts.

Scientific & methodological notes:
- Source: Copernicus DEM GLO-30 (collection `cop-dem-glo-30`), vertical datum EGM2008
  orthometric height in meters above sea level.
- Native spacing is 1 arc-second (~30.8 m N-S, ~30.1 m E-W at 13 deg N), bilinearly
  resampled to 30 m UTM (EPSG:32643) for metric slope and neighborhood TPI derivatives.
  Resampled pixels inside an H3 r8 cell are not independent observations.
- Slope uses Horn's (1981) 3x3 finite-difference kernel; any pixel whose 3x3 window
  contains NoData/NaN is set to NaN (never zero-filled).
- Aspect is encoded as continuous 3D surface-normal horizontal components:
    aspect_northness = cos(aspect_rad) * sin(slope_rad)
    aspect_eastness  = sin(aspect_rad) * sin(slope_rad)
  This avoids circular wraparound (359 deg vs 1 deg) and flat-terrain discontinuity
  (flat surfaces naturally have northness = 0.0, eastness = 0.0).
- TPI (Topographic Position Index) compares pixel elevation to the valid-pixel mean
  elevation within a 510 m (17-pixel) radius (~1 km diameter, matching H3 r8 scale),
  distinguishing local ridges/hillocks (TPI > 0) from lake valleys/depressions (TPI < 0).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
from typing import Any, Sequence

import httpx
import numpy as np
import pandas as pd
import rasterio
from rasterio.crs import CRS
from rasterio.features import rasterize
from rasterio.transform import Affine, from_origin
from rasterio.warp import Resampling, reproject, transform_bounds, transform_geom
from rasterio.windows import Window, from_bounds

from app.models.schemas import UrbanGridCell
from app.services.urban_grid import get_urban_grid
from app.services.urban_lst import (
    DEFAULT_LST_CACHE_DIR,
    PLANETARY_COMPUTER_STAC_SEARCH_URL,
    PlanetaryComputerSasTokenManager,
    gdal_cog_env_options,
)
from app.services.urban_lst_optical import (
    DEFAULT_STAGE3_OPTICAL_ML_DIR,
    atomic_write_text,
)

COP_DEM_COLLECTION = "cop-dem-glo-30"
COP_DEM_SAS_TOKEN_URL = (
    "https://planetarycomputer.microsoft.com/api/sas/v1/token/cop-dem-glo-30"
)
TARGET_METRIC_CRS = "EPSG:32643"
TARGET_PIXEL_SIZE_M = 30.0
DEFAULT_BUFFER_M = 2500.0
TPI_RADIUS_PIXELS = 17  # 17 * 30 m = 510 m radius (~1 km neighborhood)
MIN_VALID_PIXEL_FRACTION = 0.70

# Physically plausible terrestrial elevation bounds (meters, EGM2008)
MIN_VALID_ELEVATION_M = -500.0
MAX_VALID_ELEVATION_M = 9000.0

DEFAULT_TERRAIN_CACHE_DIR = (
    Path(__file__).resolve().parents[2] / "data" / "cache" / "terrain" / "bengaluru"
)
DEFAULT_STAGE4_TERRAIN_ML_DIR = DEFAULT_LST_CACHE_DIR / "ml" / "stage4_terrain"

TERRAIN_ML_FEATURES: tuple[str, ...] = (
    "elevation_median_m",
    "slope_deg_median",
    "aspect_northness",
    "aspect_eastness",
    "tpi_500m_median_m",
)

TERRAIN_DIAGNOSTIC_COLUMNS: tuple[str, ...] = (
    "elevation_std_m",
    "terrain_valid_pixel_count",
    "terrain_total_pixel_count",
    "terrain_valid_pixel_fraction",
)


@dataclass(frozen=True)
class CopDemTile:
    tile_id: str
    bbox: tuple[float, float, float, float]
    data_href: str
    epsg: int | None = 4326


def clean_elevation_array(
    raw: np.ndarray,
    *,
    nodata: float | None = None,
) -> np.ndarray:
    """Convert raw DEM array to float64 meters, masking NoData/voids to NaN."""
    elev = np.asarray(raw, dtype=np.float64).copy()
    invalid = ~np.isfinite(elev)
    if nodata is not None and math.isfinite(float(nodata)):
        invalid |= np.isclose(elev, float(nodata), atol=1e-6)
    # Common DEM void sentinels (-32768, -9999) and implausible values
    invalid |= (elev < MIN_VALID_ELEVATION_M) | (elev > MAX_VALID_ELEVATION_M)
    elev[invalid] = np.nan
    return elev


def compute_horn_slope_and_aspect(
    elevation_m: np.ndarray,
    *,
    pixel_size_m: float = TARGET_PIXEL_SIZE_M,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute Horn (1981) 3x3 slope (degrees) and continuous aspect components.

    Returns:
      - slope_deg: degrees in [0, 90); NaN on 1-pixel border or if any 3x3 neighbor is NaN
      - aspect_northness: cos(aspect) * sin(slope_rad) in [-1, 1] (+1 = North-facing)
      - aspect_eastness:  sin(aspect) * sin(slope_rad) in [-1, 1] (+1 = East-facing)

    Note on coordinate orientation:
      Standard north-up raster: row index increases southward, col index increases eastward.
      Therefore:
        dz/dx (eastward gradient)  = ((c + 2f + i) - (a + 2d + g)) / (8 * dx)
        dz/dy (northward gradient) = ((a + 2b + c) - (g + 2h + i)) / (8 * dy)
      Downslope direction vector is (-dz/dx, -dz/dy) in (East, North) coordinates.
      So:
        eastness  = (-dz/dx) / sqrt(1 + (dz/dx)^2 + (dz/dy)^2) = sin(aspect) * sin(slope)
        northness = (-dz/dy) / sqrt(1 + (dz/dx)^2 + (dz/dy)^2) = cos(aspect) * sin(slope)
    """
    h, w = elevation_m.shape
    slope_deg = np.full((h, w), np.nan, dtype=np.float64)
    northness = np.full((h, w), np.nan, dtype=np.float64)
    eastness = np.full((h, w), np.nan, dtype=np.float64)

    if h < 3 or w < 3:
        return slope_deg, northness, eastness

    a = elevation_m[0:-2, 0:-2]
    b = elevation_m[0:-2, 1:-1]
    c = elevation_m[0:-2, 2:]
    d = elevation_m[1:-1, 0:-2]
    e = elevation_m[1:-1, 1:-1]
    f = elevation_m[1:-1, 2:]
    g = elevation_m[2:, 0:-2]
    hv = elevation_m[2:, 1:-1]
    iv = elevation_m[2:, 2:]

    valid = (
        np.isfinite(a) & np.isfinite(b) & np.isfinite(c)
        & np.isfinite(d) & np.isfinite(e) & np.isfinite(f)
        & np.isfinite(g) & np.isfinite(hv) & np.isfinite(iv)
    )

    denom = 8.0 * float(pixel_size_m)
    dz_dx = ((c + 2.0 * f + iv) - (a + 2.0 * d + g)) / denom
    dz_dy = ((a + 2.0 * b + c) - (g + 2.0 * hv + iv)) / denom

    grad_sq = dz_dx * dz_dx + dz_dy * dz_dy
    slope_rad = np.arctan(np.sqrt(grad_sq))
    norm = np.sqrt(1.0 + grad_sq)

    s_inner = np.where(valid, np.degrees(slope_rad), np.nan)
    e_inner = np.where(valid, -dz_dx / norm, np.nan)
    n_inner = np.where(valid, -dz_dy / norm, np.nan)

    slope_deg[1:-1, 1:-1] = s_inner
    eastness[1:-1, 1:-1] = e_inner
    northness[1:-1, 1:-1] = n_inner
    return slope_deg, northness, eastness


def compute_tpi(
    elevation_m: np.ndarray,
    *,
    radius_pixels: int = TPI_RADIUS_PIXELS,
    min_valid_fraction: float = MIN_VALID_PIXEL_FRACTION,
) -> np.ndarray:
    """Compute NaN-safe Topographic Position Index over a (2*r+1)x(2*r+1) window.

    Uses 2D integral images (summed-area tables) in O(H*W) time and O(H*W) memory.
    Border pixels within `radius_pixels` of the array edge are set to NaN so partial
    edge windows never introduce artefacts.
    """
    h, w = elevation_m.shape
    tpi = np.full((h, w), np.nan, dtype=np.float64)
    r = int(radius_pixels)
    win_size = 2 * r + 1
    if r <= 0 or h < win_size or w < win_size:
        return tpi

    finite = np.isfinite(elevation_m)
    vals = np.where(finite, elevation_m, 0.0)
    cnts = finite.astype(np.int64)

    # Integral images with 1-pixel zero padding on top and left
    sat_val = np.zeros((h + 1, w + 1), dtype=np.float64)
    sat_cnt = np.zeros((h + 1, w + 1), dtype=np.int64)
    sat_val[1:, 1:] = np.cumsum(np.cumsum(vals, axis=0), axis=1)
    sat_cnt[1:, 1:] = np.cumsum(np.cumsum(cnts, axis=0), axis=1)

    r0 = np.arange(0, h - win_size + 1)
    r1 = r0 + win_size
    c0 = np.arange(0, w - win_size + 1)
    c1 = c0 + win_size

    # Broadcast slice indices for the interior region [r : h-r, r : w-r]
    win_sum = (
        sat_val[r1[:, None], c1[None, :]]
        - sat_val[r0[:, None], c1[None, :]]
        - sat_val[r1[:, None], c0[None, :]]
        + sat_val[r0[:, None], c0[None, :]]
    )
    win_cnt = (
        sat_cnt[r1[:, None], c1[None, :]]
        - sat_cnt[r0[:, None], c1[None, :]]
        - sat_cnt[r1[:, None], c0[None, :]]
        + sat_cnt[r0[:, None], c0[None, :]]
    )

    center = elevation_m[r : h - r, r : w - r]
    center_valid = finite[r : h - r, r : w - r]
    total_win_pixels = win_size * win_size
    min_cnt = max(1, int(math.ceil(total_win_pixels * float(min_valid_fraction))))

    ok = center_valid & (win_cnt >= min_cnt)
    with np.errstate(divide="ignore", invalid="ignore"):
        neigh_mean = np.where(ok, win_sum / win_cnt, np.nan)
    tpi[r : h - r, r : w - r] = np.where(ok, center - neigh_mean, np.nan)
    return tpi


def discover_cop_dem_tiles(
    bbox_wgs84: tuple[float, float, float, float],
    *,
    stac_search_url: str = PLANETARY_COMPUTER_STAC_SEARCH_URL,
    timeout_seconds: float = 30.0,
) -> list[CopDemTile]:
    """Query Planetary Computer STAC for Copernicus GLO-30 DEM tiles intersecting bbox."""
    with httpx.Client(timeout=timeout_seconds) as client:
        resp = client.post(
            stac_search_url,
            json={
                "collections": [COP_DEM_COLLECTION],
                "bbox": [float(x) for x in bbox_wgs84],
                "limit": 50,
            },
        )
        resp.raise_for_status()
        payload = resp.json()

    tiles: list[CopDemTile] = []
    for feat in payload.get("features", []):
        assets = feat.get("assets", {})
        if "data" not in assets or "href" not in assets["data"]:
            continue
        tb = feat.get("bbox", [0.0, 0.0, 0.0, 0.0])
        tiles.append(
            CopDemTile(
                tile_id=str(feat["id"]),
                bbox=(float(tb[0]), float(tb[1]), float(tb[2]), float(tb[3])),
                data_href=str(assets["data"]["href"]),
                epsg=feat.get("properties", {}).get("proj:epsg", 4326),
            ),
        )
    tiles.sort(key=lambda t: t.tile_id)
    return tiles


def mosaic_and_reproject_dem_to_metric(
    tile_hrefs: Sequence[str],
    *,
    target_bounds_metric: tuple[float, float, float, float],
    target_crs: str = TARGET_METRIC_CRS,
    pixel_size_m: float = TARGET_PIXEL_SIZE_M,
    token_manager: PlanetaryComputerSasTokenManager | None = None,
) -> tuple[np.ndarray, Affine, CRS, dict[str, Any]]:
    """Read windowed DEM strips from one or more tiles, mosaic seamlessly, and warp to metric UTM.

    Returns (elevation_m_float64, metric_transform, metric_crs, provenance_meta).
    """
    if not tile_hrefs:
        raise ValueError("At least one DEM tile href is required.")

    min_x, min_y, max_x, max_y = target_bounds_metric
    dst_crs = CRS.from_string(target_crs)
    width = int(math.ceil((max_x - min_x) / float(pixel_size_m)))
    height = int(math.ceil((max_y - min_y) / float(pixel_size_m)))
    dst_transform = from_origin(min_x, max_y, float(pixel_size_m), float(pixel_size_m))

    # Expand WGS84 read bounds slightly to guarantee bilinear interpolation support
    wgs_bounds = transform_bounds(dst_crs, CRS.from_epsg(4326), min_x, min_y, max_x, max_y)
    pad_deg = 0.01
    req_west = wgs_bounds[0] - pad_deg
    req_south = wgs_bounds[1] - pad_deg
    req_east = wgs_bounds[2] + pad_deg
    req_north = wgs_bounds[3] + pad_deg

    # Reproject each tile's intersecting window directly into the common metric grid
    # using weighted averaging only if tiles overlap; Copernicus 1x1 deg tiles abut cleanly.
    dst_sum = np.zeros((height, width), dtype=np.float64)
    dst_cnt = np.zeros((height, width), dtype=np.int32)
    tile_meta: list[dict[str, Any]] = []

    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            if attempt > 0 and token_manager is not None:
                token_manager.get_token(force_refresh=True)
            dst_sum.fill(0.0)
            dst_cnt.fill(0)
            tile_meta.clear()

            for href in tile_hrefs:
                signed = token_manager.sign_url(href, force_refresh=False) if token_manager else href
                env_opts = gdal_cog_env_options(signed)
                with rasterio.Env(**env_opts):
                    with rasterio.open(signed) as ds:
                        src_crs = ds.crs or CRS.from_epsg(4326)
                        if src_crs.to_epsg() == 4326:
                            b_left, b_bottom, b_right, b_top = req_west, req_south, req_east, req_north
                        else:
                            b_left, b_bottom, b_right, b_top = transform_bounds(
                                dst_crs, src_crs, min_x - 300.0, min_y - 300.0, max_x + 300.0, max_y + 300.0
                            )

                        # Intersect requested bounds with dataset bounds
                        ix_left = max(b_left, ds.bounds.left)
                        ix_bottom = max(b_bottom, ds.bounds.bottom)
                        ix_right = min(b_right, ds.bounds.right)
                        ix_top = min(b_top, ds.bounds.top)
                        if ix_left >= ix_right or ix_bottom >= ix_top:
                            continue

                        raw_win = from_bounds(ix_left, ix_bottom, ix_right, ix_top, transform=ds.transform)
                        c0 = max(0, math.floor(raw_win.col_off) - 2)
                        r0 = max(0, math.floor(raw_win.row_off) - 2)
                        c1 = min(ds.width, math.ceil(raw_win.col_off + raw_win.width) + 2)
                        r1 = min(ds.height, math.ceil(raw_win.row_off + raw_win.height) + 2)
                        read_win = Window(c0, r0, c1 - c0, r1 - r0)
                        src_arr = clean_elevation_array(
                            ds.read(1, window=read_win, masked=False),
                            nodata=ds.nodata,
                        )
                        src_transform = ds.window_transform(read_win)

                        warped = np.full((height, width), np.nan, dtype=np.float64)
                        reproject(
                            source=src_arr,
                            destination=warped,
                            src_transform=src_transform,
                            src_crs=src_crs,
                            src_nodata=np.nan,
                            dst_transform=dst_transform,
                            dst_crs=dst_crs,
                            dst_nodata=np.nan,
                            resampling=Resampling.bilinear,
                        )
                        valid = np.isfinite(warped)
                        dst_sum[valid] += warped[valid]
                        dst_cnt[valid] += 1
                        tile_meta.append(
                            {
                                "src_crs": src_crs.to_string(),
                                "src_res": [float(ds.res[0]), float(ds.res[1])],
                                "read_window": [int(c0), int(r0), int(c1 - c0), int(r1 - r0)],
                                "valid_warped_pixels": int(valid.sum()),
                            },
                        )
            break
        except Exception as exc:
            last_exc = exc
            if attempt == 0 and token_manager is not None and (
                "401" in str(exc) or "403" in str(exc) or "Unauthorized" in str(exc)
            ):
                continue
            raise
    else:
        if last_exc is not None:
            raise last_exc

    with np.errstate(divide="ignore", invalid="ignore"):
        elev_metric = np.where(dst_cnt > 0, dst_sum / dst_cnt, np.nan)

    provenance = {
        "target_crs": target_crs,
        "pixel_size_m": float(pixel_size_m),
        "grid_shape": [int(height), int(width)],
        "valid_pixels": int(np.isfinite(elev_metric).sum()),
        "tiles_read": tile_meta,
    }
    return elev_metric, dst_transform, dst_crs, provenance


def aggregate_terrain_to_h3_cells(
    cells: Sequence[UrbanGridCell],
    *,
    elevation_m: np.ndarray,
    slope_deg: np.ndarray,
    aspect_northness: np.ndarray,
    aspect_eastness: np.ndarray,
    tpi_500m_m: np.ndarray,
    transform: Affine,
    crs: CRS,
    min_valid_pixel_fraction: float = MIN_VALID_PIXEL_FRACTION,
) -> list[dict[str, Any]]:
    """Aggregate metric 30m terrain rasters into exact H3 r8 cell polygons."""
    height, width = elevation_m.shape
    shapes: list[tuple[dict[str, Any], int]] = []
    for idx, cell in enumerate(cells, start=1):
        geom: dict[str, Any] = {"type": "Polygon", "coordinates": [cell.polygon]}
        if crs.to_epsg() != 4326:
            geom = transform_geom("EPSG:4326", crs, geom)
        shapes.append((geom, idx))

    cell_ids_grid = rasterize(
        shapes=shapes,
        out_shape=(height, width),
        transform=transform,
        fill=0,
        dtype="int32",
        all_touched=False,
    )

    flat_cid = cell_ids_grid.ravel()
    in_mask = flat_cid > 0
    order = np.argsort(flat_cid[in_mask], kind="mergesort")
    sorted_cids = flat_cid[in_mask][order]

    # Pre-flatten rasters for fast contiguous slicing per cell
    elev_f = elevation_m.ravel()[in_mask][order]
    slope_f = slope_deg.ravel()[in_mask][order]
    north_f = aspect_northness.ravel()[in_mask][order]
    east_f = aspect_eastness.ravel()[in_mask][order]
    tpi_f = tpi_500m_m.ravel()[in_mask][order]

    all_valid_f = (
        np.isfinite(elev_f)
        & np.isfinite(slope_f)
        & np.isfinite(north_f)
        & np.isfinite(east_f)
        & np.isfinite(tpi_f)
    )

    unique_cids, start_idx, counts = np.unique(
        sorted_cids, return_index=True, return_counts=True
    )
    cid_lookup = {
        int(cid): (int(s), int(s + c))
        for cid, s, c in zip(unique_cids, start_idx, counts)
    }

    rows: list[dict[str, Any]] = []
    for idx, cell in enumerate(cells, start=1):
        span = cid_lookup.get(idx)
        if span is None:
            rows.append(
                {
                    "h3_cell_id": cell.h3_cell_id,
                    "elevation_median_m": None,
                    "elevation_std_m": None,
                    "slope_deg_median": None,
                    "aspect_northness": None,
                    "aspect_eastness": None,
                    "tpi_500m_median_m": None,
                    "terrain_valid_pixel_count": 0,
                    "terrain_total_pixel_count": 0,
                    "terrain_valid_pixel_fraction": 0.0,
                },
            )
            continue

        s, e = span
        total_px = e - s
        vmask = all_valid_f[s:e]
        valid_px = int(vmask.sum())
        valid_frac = valid_px / total_px if total_px > 0 else 0.0

        if valid_px > 0 and valid_frac >= float(min_valid_pixel_fraction):
            ev = elev_f[s:e][vmask]
            sl = slope_f[s:e][vmask]
            no = north_f[s:e][vmask]
            ea = east_f[s:e][vmask]
            tp = tpi_f[s:e][vmask]
            row = {
                "h3_cell_id": cell.h3_cell_id,
                "elevation_median_m": round(float(np.median(ev)), 3),
                "elevation_std_m": round(float(np.std(ev)), 3),
                "slope_deg_median": round(float(np.median(sl)), 4),
                "aspect_northness": round(float(np.mean(no)), 6),
                "aspect_eastness": round(float(np.mean(ea)), 6),
                "tpi_500m_median_m": round(float(np.median(tp)), 3),
                "terrain_valid_pixel_count": valid_px,
                "terrain_total_pixel_count": total_px,
                "terrain_valid_pixel_fraction": round(float(valid_frac), 6),
            }
        else:
            row = {
                "h3_cell_id": cell.h3_cell_id,
                "elevation_median_m": None,
                "elevation_std_m": None,
                "slope_deg_median": None,
                "aspect_northness": None,
                "aspect_eastness": None,
                "tpi_500m_median_m": None,
                "terrain_valid_pixel_count": valid_px,
                "terrain_total_pixel_count": total_px,
                "terrain_valid_pixel_fraction": round(float(valid_frac), 6),
            }
        rows.append(row)

    return rows


def extract_bengaluru_terrain_features(
    *,
    h3_resolution: int = 8,
    cache_dir: Path = DEFAULT_TERRAIN_CACHE_DIR,
    force: bool = False,
    buffer_m: float = DEFAULT_BUFFER_M,
    tpi_radius_pixels: int = TPI_RADIUS_PIXELS,
) -> dict[str, Any]:
    """Discover, harvest, derive, and atomically cache Bengaluru H3 r8 terrain features."""
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = cache_dir / f"bengaluru_terrain_r{h3_resolution}.jsonl"
    manifest_path = cache_dir / f"bengaluru_terrain_r{h3_resolution}_manifest.json"

    if not force and jsonl_path.exists() and manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["skipped_cached"] = True
        return manifest

    grid = get_urban_grid("bengaluru", resolution=h3_resolution)
    cells = grid.cells

    # Compute union metric bounds of all Bengaluru H3 polygons + buffer_m
    dst_crs = CRS.from_string(TARGET_METRIC_CRS)
    xs_all: list[float] = []
    ys_all: list[float] = []
    lons_all: list[float] = []
    lats_all: list[float] = []
    for cell in cells:
        for p in cell.polygon:
            lons_all.append(float(p[0]))
            lats_all.append(float(p[1]))
        geom_utm = transform_geom("EPSG:4326", dst_crs, {"type": "Polygon", "coordinates": [cell.polygon]})
        for p in geom_utm["coordinates"][0]:
            xs_all.append(float(p[0]))
            ys_all.append(float(p[1]))

    buffered_metric_bounds = (
        min(xs_all) - float(buffer_m),
        min(ys_all) - float(buffer_m),
        max(xs_all) + float(buffer_m),
        max(ys_all) + float(buffer_m),
    )
    query_wgs84_bbox = (
        min(lons_all) - 0.05,
        min(lats_all) - 0.05,
        max(lons_all) + 0.05,
        max(lats_all) + 0.05,
    )

    tiles = discover_cop_dem_tiles(query_wgs84_bbox)
    if not tiles:
        raise RuntimeError(f"No Copernicus GLO-30 DEM tiles found for bbox {query_wgs84_bbox}")

    token_manager = PlanetaryComputerSasTokenManager(token_url=COP_DEM_SAS_TOKEN_URL)
    elev_m, metric_transform, metric_crs, mosaic_meta = mosaic_and_reproject_dem_to_metric(
        [t.data_href for t in tiles],
        target_bounds_metric=buffered_metric_bounds,
        target_crs=TARGET_METRIC_CRS,
        pixel_size_m=TARGET_PIXEL_SIZE_M,
        token_manager=token_manager,
    )

    slope_deg, northness, eastness = compute_horn_slope_and_aspect(
        elev_m, pixel_size_m=TARGET_PIXEL_SIZE_M
    )
    tpi_m = compute_tpi(elev_m, radius_pixels=tpi_radius_pixels)

    rows = aggregate_terrain_to_h3_cells(
        cells,
        elevation_m=elev_m,
        slope_deg=slope_deg,
        aspect_northness=northness,
        aspect_eastness=eastness,
        tpi_500m_m=tpi_m,
        transform=metric_transform,
        crs=metric_crs,
    )

    valid_cells = sum(1 for r in rows if r["elevation_median_m"] is not None)
    jsonl_text = "\n".join(json.dumps(r, separators=(",", ":")) for r in rows) + "\n"
    atomic_write_text(jsonl_path, jsonl_text)

    df_check = pd.DataFrame(rows)
    feature_stats: dict[str, dict[str, Any]] = {}
    for col in (*TERRAIN_ML_FEATURES, "elevation_std_m"):
        s = df_check[col].dropna()
        feature_stats[col] = {
            "valid_cells": int(len(s)),
            "missing_cells": int(df_check[col].isna().sum()),
            "min": round(float(s.min()), 4) if len(s) else None,
            "p05": round(float(s.quantile(0.05)), 4) if len(s) else None,
            "median": round(float(s.median()), 4) if len(s) else None,
            "mean": round(float(s.mean()), 4) if len(s) else None,
            "std": round(float(s.std()), 4) if len(s) else None,
            "p95": round(float(s.quantile(0.95)), 4) if len(s) else None,
            "max": round(float(s.max()), 4) if len(s) else None,
        }

    manifest = {
        "schema_version": "bengaluru_terrain_cop_dem_glo30_v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "skipped_cached": False,
        "source": {
            "collection": COP_DEM_COLLECTION,
            "vertical_datum": "EGM2008 orthometric height (meters)",
            "native_resolution": "1 arc-second (~30 m)",
            "resampled_metric_crs": TARGET_METRIC_CRS,
            "resampled_pixel_size_m": TARGET_PIXEL_SIZE_M,
            "buffer_m": float(buffer_m),
            "tpi_radius_pixels": int(tpi_radius_pixels),
            "tpi_radius_m": float(tpi_radius_pixels * TARGET_PIXEL_SIZE_M),
            "tiles": [{"tile_id": t.tile_id, "bbox": list(t.bbox)} for t in tiles],
            "note": (
                "Resampled 30m UTM DEM pixels within an H3 r8 polygon are not independent "
                "observations; terrain derivatives smooth sub-30m micro-topography."
            ),
        },
        "h3_resolution": int(h3_resolution),
        "total_h3_cells": len(rows),
        "valid_h3_cells": int(valid_cells),
        "missing_h3_cells": int(len(rows) - valid_cells),
        "sas_token_fetches": int(token_manager.fetch_count),
        "mosaic_provenance": mosaic_meta,
        "feature_summary": feature_stats,
        "terrain_jsonl": str(jsonl_path),
    }
    atomic_write_text(manifest_path, json.dumps(manifest, indent=2) + "\n")
    return manifest


def build_stage4_terrain_ml_dataset(
    *,
    stage3_parquet: Path = DEFAULT_STAGE3_OPTICAL_ML_DIR / "bengaluru_lst_ml_dataset_r8_optical.parquet",
    terrain_jsonl: Path = DEFAULT_TERRAIN_CACHE_DIR / "bengaluru_terrain_r8.jsonl",
    output_dir: Path = DEFAULT_STAGE4_TERRAIN_ML_DIR,
) -> dict[str, Any]:
    """Join static H3 r8 terrain features onto Stage 3 optical ML dataset into a separate Stage 4 Parquet."""
    stage3_parquet = Path(stage3_parquet)
    terrain_jsonl = Path(terrain_jsonl)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    if not stage3_parquet.exists():
        raise FileNotFoundError(f"Stage 3 optical ML dataset not found: {stage3_parquet}")
    if not terrain_jsonl.exists():
        raise FileNotFoundError(f"Terrain H3 cache not found: {terrain_jsonl}")

    base_df = pd.read_parquet(stage3_parquet)
    terrain_rows = [
        json.loads(line)
        for line in terrain_jsonl.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    terrain_df = pd.DataFrame(terrain_rows)

    if terrain_df["h3_cell_id"].duplicated().any():
        raise ValueError("Duplicate h3_cell_id rows found in terrain cache.")

    merged = base_df.merge(
        terrain_df,
        on="h3_cell_id",
        how="left",
        validate="many_to_one",
    )
    if len(merged) != len(base_df):
        raise AssertionError(f"Row count mismatch after terrain join: {len(merged)} != {len(base_df)}")
    if merged.duplicated(subset=["scene_id", "h3_cell_id"]).any():
        raise AssertionError("Duplicate (scene_id, h3_cell_id) detected after terrain join.")

    out_parquet = output_dir / "bengaluru_lst_ml_dataset_r8_terrain.parquet"
    tmp_parquet = out_parquet.with_suffix(".parquet.tmp")
    merged.to_parquet(tmp_parquet, index=False)
    os.replace(tmp_parquet, out_parquet)

    missing_by_feature = {
        col: int(merged[col].isna().sum())
        for col in (*TERRAIN_ML_FEATURES, "elevation_std_m")
    }
    manifest = {
        "schema_version": "bengaluru_lst_ml_stage4_terrain_v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_stage3_parquet": str(stage3_parquet),
        "source_terrain_jsonl": str(terrain_jsonl),
        "total_rows": int(len(merged)),
        "unique_h3_cells": int(merged["h3_cell_id"].nunique()),
        "unique_scenes": int(merged["scene_id"].nunique()),
        "terrain_ml_features": list(TERRAIN_ML_FEATURES),
        "terrain_diagnostic_columns": list(TERRAIN_DIAGNOSTIC_COLUMNS),
        "missing_values_by_terrain_feature": missing_by_feature,
        "dataset_parquet": str(out_parquet),
    }
    atomic_write_text(
        output_dir / "stage4_terrain_dataset_manifest.json",
        json.dumps(manifest, indent=2) + "\n",
    )
    return manifest
