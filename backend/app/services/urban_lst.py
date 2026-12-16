"""Bengaluru Landsat Collection 2 Level-2 Surface Temperature (ST_B10) pipeline.

Discovers Landsat 8/9 Collection 2 Level-2 scenes via Microsoft Planetary Computer
STAC, reads only the Bengaluru-windowed Cloud Optimized GeoTIFF (COG) subsets
using HTTP range requests and SAS token signing, applies explicit USGS quality
control masks, aggregates valid pixels onto the canonical Bengaluru H3 grid,
and computes scene-relative terrestrial LST anomalies (delta LST).

Scientific notes:
- Landsat TIRS native thermal resolution is approximately 100m, resampled onto
  the delivered 30m UTM grid. Resampled 30m pixels are NOT independent thermal
  measurements.
- Landsat LST is radiometric land surface skin temperature (deg C), NOT 2m air
  temperature or UTCI.
- Scene-level cloud cover metadata is used only as an initial discovery filter
  and is never treated as proof of usable Bengaluru coverage.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import time
from typing import Any, Callable
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import httpx
import numpy as np
import rasterio
from rasterio.features import rasterize
from rasterio.warp import transform_geom
from rasterio.windows import Window, from_bounds

from app.models.schemas import UrbanGridCell
from app.services.urban_environment import get_urban_environment
from app.services.urban_grid import get_urban_grid, resolve_bengaluru_boundary


BACKEND_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_LST_CACHE_DIR = BACKEND_ROOT / "data" / "cache" / "lst" / "bengaluru"

PLANETARY_COMPUTER_STAC_SEARCH_URL = (
    "https://planetarycomputer.microsoft.com/api/stac/v1/search"
)
PLANETARY_COMPUTER_SAS_TOKEN_URL = (
    "https://planetarycomputer.microsoft.com/api/sas/v1/token/landsat-c2-l2"
)
LANDSAT_COLLECTION = "landsat-c2-l2"
DEFAULT_PLATFORMS: tuple[str, ...] = ("landsat-8", "landsat-9")
DEFAULT_WRS_PATH = "144"
DEFAULT_WRS_ROW = "051"
DEFAULT_COLLECTION_CATEGORY = "T1"

# Official USGS Landsat Collection 2 Level-2 ST_B10 radiometric conversion:
#   ST(K) = DN * 0.00341802 + 149.0
#   ST(C) = ST(K) - 273.15
ST_B10_SCALE = 0.00341802
ST_B10_OFFSET_K = 149.0
KELVIN_TO_CELSIUS_OFFSET = 273.15
ST_B10_FILL_DN = 0

# USGS Landsat Collection 2 Level-2 QA_PIXEL bit masks (uint16):
#   Bit 0 (1):  Fill
#   Bit 1 (2):  Dilated Cloud
#   Bit 2 (4):  Cirrus (high confidence)
#   Bit 3 (8):  Cloud
#   Bit 4 (16): Cloud Shadow
#   Bit 5 (32): Snow
QA_PIXEL_FILL_BIT = 1 << 0
QA_PIXEL_DILATED_CLOUD_BIT = 1 << 1
QA_PIXEL_CIRRUS_BIT = 1 << 2
QA_PIXEL_CLOUD_BIT = 1 << 3
QA_PIXEL_CLOUD_SHADOW_BIT = 1 << 4
QA_PIXEL_SNOW_BIT = 1 << 5
QA_PIXEL_REJECT_MASK = (
    QA_PIXEL_FILL_BIT
    | QA_PIXEL_DILATED_CLOUD_BIT
    | QA_PIXEL_CIRRUS_BIT
    | QA_PIXEL_CLOUD_BIT
    | QA_PIXEL_CLOUD_SHADOW_BIT
    | QA_PIXEL_SNOW_BIT
)

# Official USGS Landsat 8/9 Collection 2 QA_RADSAT bit definitions (uint16):
#   Bits 0..6:  OLI Bands 1..7 radiometric saturation (optical; not ST_B10)
#   Bit 7:      Unused
#   Bit 8:      Band 9 (cirrus) radiometric saturation (optical; not ST_B10)
#   Bits 9..10: Unused
#   Bit 11 (2048): Terrain occlusion
# The TIRS thermal sensor (including Band 10 / ST_B10) is not affected by
# radiometric saturation. Optical saturation bits (0..6, 8) and unused bits
# (7, 9..10) are therefore intentionally NOT rejected for ST_B10 extraction;
# only Bit 11 (terrain occlusion) invalidates an ST_B10 pixel.
# Reference: https://www.usgs.gov/landsat-missions/landsat-collection-2-quality-assessment-bands
QA_RADSAT_TERRAIN_OCCLUSION_BIT = 1 << 11
QA_RADSAT_REJECT_MASK = QA_RADSAT_TERRAIN_OCCLUSION_BIT

# USGS Landsat Collection 2 Level-2 ST_QA and ST_CDIST scale factors & nodata:
ST_QA_SCALE_K = 0.01
ST_QA_NODATA = -9999
ST_CDIST_SCALE_KM = 0.01
ST_CDIST_NODATA = -9999

# Native TIRS thermal footprint (~100m x 100m = 10,000 m2) vs resampled 30m grid.
NATIVE_THERMAL_FOOTPRINT_AREA_M2 = 10_000.0
DELIVERED_PIXEL_RESOLUTION_M = 30.0

# Asset key lookup aliases across Planetary Computer and USGS STAC metadata.
ASSET_KEY_ALIASES: dict[str, tuple[str, ...]] = {
    "st_b10": ("lwir11", "st_b10", "ST_B10"),
    "qa_pixel": ("qa_pixel", "QA_PIXEL"),
    "st_qa": ("qa", "st_qa", "ST_QA"),
    "st_cdist": ("cdist", "st_cdist", "ST_CDIST"),
    "qa_radsat": ("qa_radsat", "QA_RADSAT"),
}


@dataclass(frozen=True)
class LandsatLstConfig:
    start_year: int = 2021
    end_year: int = 2025
    months: tuple[int, ...] = (3, 4, 5)
    max_cloud_cover: float = 30.0
    h3_resolution: int = 8
    wrs_path: str = DEFAULT_WRS_PATH
    wrs_row: str = DEFAULT_WRS_ROW
    collection_category: str = DEFAULT_COLLECTION_CATEGORY
    platforms: tuple[str, ...] = DEFAULT_PLATFORMS
    max_st_qa_k: float = 3.5
    min_st_cdist_km: float = 0.20
    min_lst_c: float = 5.0
    max_lst_c: float = 70.0
    min_cell_valid_pixel_fraction: float = 0.70
    min_scene_terrestrial_cell_fraction: float = 0.60
    max_terrestrial_water_fraction: float = 0.20
    cache_dir: Path = DEFAULT_LST_CACHE_DIR
    stac_search_url: str = PLANETARY_COMPUTER_STAC_SEARCH_URL
    sas_token_url: str = PLANETARY_COMPUTER_SAS_TOKEN_URL
    request_timeout_s: float = 30.0
    max_stac_pages: int = 50


@dataclass(frozen=True)
class LandsatSceneRecord:
    scene_id: str
    acquisition_datetime: str
    acquisition_date: str
    year: int
    month: int
    platform: str
    wrs_path: str
    wrs_row: str
    collection_category: str
    scene_cloud_cover_pct: float | None
    bbox: list[float] | None
    assets: dict[str, str]
    stac_item_href: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class SceneProcessingResult:
    scene_id: str
    acquisition_date: str
    platform: str
    status: str  # "accepted" | "rejected_low_coverage" | "failed" | "skipped_cached"
    accepted_cell_count: int
    terrestrial_accepted_cell_count: int
    terrestrial_total_cell_count: int
    terrestrial_usable_fraction: float
    scene_terrestrial_mean_baseline_c: float | None
    scene_terrestrial_median_baseline_c: float | None
    pixel_qc_summary: dict[str, int] = field(default_factory=dict)
    window_shape: tuple[int, int] | None = None
    crs: str | None = None
    processing_time_s: float = 0.0
    error: str | None = None
    records: list[dict[str, Any]] = field(default_factory=list)


class PlanetaryComputerSasTokenManager:
    """Manages Microsoft Planetary Computer SAS token retrieval and refresh."""

    def __init__(
        self,
        *,
        token_url: str = PLANETARY_COMPUTER_SAS_TOKEN_URL,
        http_client: httpx.Client | None = None,
        refresh_margin_seconds: int = 300,
        timeout_s: float = 20.0,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self.token_url = token_url
        self._http_client = http_client
        self.refresh_margin_seconds = refresh_margin_seconds
        self.timeout_s = timeout_s
        self._now_fn = now_fn or (lambda: datetime.now(timezone.utc))
        self._token: str | None = None
        self._expiry: datetime | None = None
        self.fetch_count: int = 0

    def is_expired_or_missing(self) -> bool:
        if not self._token or self._expiry is None:
            return True
        cutoff = self._expiry - timedelta(seconds=self.refresh_margin_seconds)
        return self._now_fn() >= cutoff

    def get_token(self, *, force_refresh: bool = False) -> str:
        if not force_refresh and not self.is_expired_or_missing() and self._token:
            return self._token

        if self._http_client is not None:
            response = self._http_client.get(self.token_url, timeout=self.timeout_s)
        else:
            with httpx.Client(timeout=self.timeout_s) as client:
                response = client.get(self.token_url)

        response.raise_for_status()
        payload = response.json()
        token = str(payload.get("token") or "").strip().lstrip("?")
        if not token:
            raise RuntimeError("Planetary Computer SAS endpoint returned an empty token.")

        expiry_raw = payload.get("msft:expiry") or payload.get("expiry")
        if expiry_raw:
            expiry_str = str(expiry_raw).replace("Z", "+00:00")
            expiry_dt = datetime.fromisoformat(expiry_str)
            if expiry_dt.tzinfo is None:
                expiry_dt = expiry_dt.replace(tzinfo=timezone.utc)
        else:
            expiry_dt = self._now_fn() + timedelta(minutes=45)

        self._token = token
        self._expiry = expiry_dt
        self.fetch_count += 1
        return self._token

    def sign_url(self, href: str, *, force_refresh: bool = False) -> str:
        """Sign an HTTP(S) Azure Blob COG URL; leave local file paths untouched."""
        if not href.startswith(("http://", "https://")):
            return href
        token = self.get_token(force_refresh=force_refresh)
        return append_sas_token(href, token)


def append_sas_token(url: str, sas_token: str) -> str:
    parsed = urlparse(url)
    existing_params = dict(parse_qsl(parsed.query, keep_blank_values=True))
    token_params = dict(parse_qsl(sas_token.lstrip("?"), keep_blank_values=True))
    merged = {**existing_params, **token_params}
    return urlunparse(parsed._replace(query=urlencode(merged)))


def st_b10_dn_to_kelvin(dn: np.ndarray | float) -> np.ndarray | float:
    """Convert USGS Landsat Collection 2 Level-2 ST_B10 DN to Kelvin.

    Official USGS formula: ST(K) = DN * 0.00341802 + 149.0
    """
    return np.asarray(dn, dtype=np.float64) * ST_B10_SCALE + ST_B10_OFFSET_K


def st_b10_dn_to_celsius(dn: np.ndarray | float) -> np.ndarray | float:
    """Convert USGS Landsat Collection 2 Level-2 ST_B10 DN to degrees Celsius.

    ST(C) = (DN * 0.00341802 + 149.0) - 273.15
    """
    return st_b10_dn_to_kelvin(dn) - KELVIN_TO_CELSIUS_OFFSET


def get_bengaluru_bbox() -> tuple[float, float, float, float]:
    boundary = resolve_bengaluru_boundary()
    ring = boundary.polygon
    if not ring:
        raise RuntimeError("Canonical Bengaluru boundary polygon is unavailable.")
    lons = [float(pt[0]) for pt in ring]
    lats = [float(pt[1]) for pt in ring]
    return (min(lons), min(lats), max(lons), max(lats))


def resolve_scene_assets(raw_assets: dict[str, Any]) -> dict[str, str]:
    resolved: dict[str, str] = {}
    for canonical_name, aliases in ASSET_KEY_ALIASES.items():
        for alias in aliases:
            asset_obj = raw_assets.get(alias)
            if isinstance(asset_obj, dict) and asset_obj.get("href"):
                resolved[canonical_name] = str(asset_obj["href"])
                break
    return resolved


def parse_stac_item(item: dict[str, Any]) -> LandsatSceneRecord | None:
    scene_id = str(item.get("id") or "").strip()
    props = item.get("properties") or {}
    dt_raw = str(props.get("datetime") or "").strip()
    if not scene_id or not dt_raw:
        return None

    try:
        dt = datetime.fromisoformat(dt_raw.replace("Z", "+00:00"))
    except ValueError:
        return None

    assets = resolve_scene_assets(item.get("assets") or {})
    if not all(key in assets for key in ASSET_KEY_ALIASES):
        return None

    cloud_raw = props.get("eo:cloud_cover")
    cloud_pct = float(cloud_raw) if cloud_raw is not None else None
    self_href = None
    for link in item.get("links") or []:
        if isinstance(link, dict) and link.get("rel") == "self" and link.get("href"):
            self_href = str(link["href"])
            break

    return LandsatSceneRecord(
        scene_id=scene_id,
        acquisition_datetime=dt_raw,
        acquisition_date=dt.strftime("%Y-%m-%d"),
        year=dt.year,
        month=dt.month,
        platform=str(props.get("platform") or "unknown").lower(),
        wrs_path=str(props.get("landsat:wrs_path") or "").zfill(3),
        wrs_row=str(props.get("landsat:wrs_row") or "").zfill(3),
        collection_category=str(props.get("landsat:collection_category") or ""),
        scene_cloud_cover_pct=round(cloud_pct, 2) if cloud_pct is not None else None,
        bbox=list(item["bbox"]) if item.get("bbox") else None,
        assets=assets,
        stac_item_href=self_href,
    )


def discover_bengaluru_landsat_scenes(
    config: LandsatLstConfig,
    *,
    bbox: tuple[float, float, float, float] | None = None,
    http_client: httpx.Client | None = None,
) -> list[LandsatSceneRecord]:
    """Query Planetary Computer STAC for eligible Bengaluru Landsat 8/9 scenes.

    Handles stac-fastapi pagination (both POST body merge and GET next links).
    Scene-level eo:cloud_cover is applied only as an initial discovery filter
    and is never treated as proof of usable Bengaluru pixel coverage.
    """
    search_bbox = list(bbox or get_bengaluru_bbox())
    search_body: dict[str, Any] = {
        "collections": [LANDSAT_COLLECTION],
        "bbox": search_bbox,
        "datetime": f"{config.start_year}-01-01T00:00:00Z/{config.end_year}-12-31T23:59:59Z",
        "limit": 100,
        "query": {
            "platform": {"in": list(config.platforms)},
            "landsat:wrs_path": {"eq": str(config.wrs_path).zfill(3)},
            "landsat:wrs_row": {"eq": str(config.wrs_row).zfill(3)},
            "landsat:collection_category": {"eq": config.collection_category},
            "eo:cloud_cover": {"lte": float(config.max_cloud_cover)},
        },
    }

    allowed_months = set(config.months)
    allowed_platforms = {p.lower() for p in config.platforms}
    target_path = str(config.wrs_path).zfill(3)
    target_row = str(config.wrs_row).zfill(3)

    scenes_by_id: dict[str, LandsatSceneRecord] = {}
    owns_client = http_client is None
    client = http_client or httpx.Client(timeout=config.request_timeout_s)

    try:
        next_method = "POST"
        next_url = config.stac_search_url
        next_body: dict[str, Any] | None = dict(search_body)
        pages_fetched = 0

        while next_url and pages_fetched < config.max_stac_pages:
            if next_method == "GET":
                response = client.get(next_url, timeout=config.request_timeout_s)
            else:
                response = client.post(
                    next_url,
                    json=next_body,
                    timeout=config.request_timeout_s,
                )
            response.raise_for_status()
            payload = response.json()
            pages_fetched += 1

            for item in payload.get("features") or []:
                scene = parse_stac_item(item)
                if scene is None:
                    continue
                if not (config.start_year <= scene.year <= config.end_year):
                    continue
                if scene.month not in allowed_months:
                    continue
                if scene.platform not in allowed_platforms:
                    continue
                if scene.wrs_path != target_path or scene.wrs_row != target_row:
                    continue
                if scene.collection_category != config.collection_category:
                    continue
                if (
                    scene.scene_cloud_cover_pct is not None
                    and scene.scene_cloud_cover_pct > config.max_cloud_cover
                ):
                    continue
                scenes_by_id[scene.scene_id] = scene

            next_link = find_next_link(payload.get("links") or [])
            if next_link is None:
                break

            next_url = str(next_link.get("href") or "")
            next_method = str(next_link.get("method") or "GET").upper()
            if next_method == "POST":
                link_body = next_link.get("body") or {}
                if next_link.get("merge", False) and next_body is not None:
                    next_body = {**next_body, **link_body}
                else:
                    next_body = dict(link_body)
            else:
                next_body = None
    finally:
        if owns_client:
            client.close()

    return sorted(
        scenes_by_id.values(),
        key=lambda rec: (rec.acquisition_date, rec.scene_id),
    )


def find_next_link(links: list[dict[str, Any]]) -> dict[str, Any] | None:
    for link in links:
        if isinstance(link, dict) and link.get("rel") == "next" and link.get("href"):
            return link
    return None


def compute_pixel_quality_mask(
    *,
    st_b10_dn: np.ndarray,
    qa_pixel: np.ndarray,
    st_qa: np.ndarray,
    st_cdist: np.ndarray,
    qa_radsat: np.ndarray,
    config: LandsatLstConfig,
    st_b10_nodata: float | int | None = ST_B10_FILL_DN,
) -> tuple[np.ndarray, np.ndarray, dict[str, int]]:
    """Build explicit quality-control mask and Celsius LST array for a raster window.

    Returns:
        (valid_mask, lst_celsius, rejection_counts)
    """
    dn_arr = np.asarray(st_b10_dn)
    qa_px_arr = np.asarray(qa_pixel, dtype=np.uint16)
    st_qa_arr = np.asarray(st_qa, dtype=np.int32)
    st_cdist_arr = np.asarray(st_cdist, dtype=np.int32)
    qa_radsat_arr = np.asarray(qa_radsat, dtype=np.uint16)

    if np.issubdtype(dn_arr.dtype, np.floating):
        fill_mask = np.isnan(dn_arr) | (dn_arr == ST_B10_FILL_DN)
        if st_b10_nodata is not None and not math.isnan(float(st_b10_nodata)):
            fill_mask |= dn_arr == float(st_b10_nodata)
    else:
        fill_mask = dn_arr == ST_B10_FILL_DN
        if st_b10_nodata is not None:
            fill_mask |= dn_arr == int(round(float(st_b10_nodata)))

    qa_pixel_bad = (qa_px_arr & QA_PIXEL_REJECT_MASK) != 0
    radsat_terrain_occluded = (qa_radsat_arr & QA_RADSAT_REJECT_MASK) != 0

    st_qa_k = st_qa_arr.astype(np.float64) * ST_QA_SCALE_K
    st_qa_bad = (st_qa_arr == ST_QA_NODATA) | (st_qa_arr < 0) | (st_qa_k > config.max_st_qa_k)

    st_cdist_km = st_cdist_arr.astype(np.float64) * ST_CDIST_SCALE_KM
    st_cdist_bad = (
        (st_cdist_arr == ST_CDIST_NODATA)
        | (st_cdist_arr < 0)
        | (st_cdist_km < config.min_st_cdist_km)
    )

    lst_c = st_b10_dn_to_celsius(dn_arr)
    physical_bad = (
        (~np.isfinite(lst_c))
        | (lst_c < config.min_lst_c)
        | (lst_c > config.max_lst_c)
    )

    valid_mask = (
        (~fill_mask)
        & (~qa_pixel_bad)
        & (~radsat_terrain_occluded)
        & (~st_qa_bad)
        & (~st_cdist_bad)
        & (~physical_bad)
    )

    summary = {
        "total_window_pixels": int(dn_arr.size),
        "valid_pixels": int(np.sum(valid_mask)),
        "rejected_fill_or_nodata": int(np.sum(fill_mask)),
        "rejected_qa_pixel_cloud_shadow_cirrus_snow": int(np.sum((~fill_mask) & qa_pixel_bad)),
        "rejected_qa_radsat_terrain_occlusion": int(
            np.sum((~fill_mask) & (~qa_pixel_bad) & radsat_terrain_occluded)
        ),
        "rejected_st_qa_exceeded": int(
            np.sum((~fill_mask) & (~qa_pixel_bad) & (~radsat_terrain_occluded) & st_qa_bad)
        ),
        "rejected_st_cdist_too_close": int(
            np.sum(
                (~fill_mask)
                & (~qa_pixel_bad)
                & (~radsat_terrain_occluded)
                & (~st_qa_bad)
                & st_cdist_bad
            )
        ),
        "rejected_lst_out_of_physical_range": int(
            np.sum(
                (~fill_mask)
                & (~qa_pixel_bad)
                & (~radsat_terrain_occluded)
                & (~st_qa_bad)
                & (~st_cdist_bad)
                & physical_bad
            )
        ),
    }
    return valid_mask, lst_c, summary


def is_auth_or_token_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(
        needle in msg
        for needle in (
            "401",
            "403",
            "unauthorized",
            "forbidden",
            "authenticationfailed",
            "signature did not match",
            "expired",
        )
    )


def gdal_cog_env_options(href: str) -> dict[str, str]:
    if not href.startswith(("http://", "https://")):
        return {}
    return {
        "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
        "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif",
        "GDAL_HTTP_CONNECTTIMEOUT": "15",
        "GDAL_HTTP_TIMEOUT": "60",
        "GDAL_HTTP_MAX_RETRY": "3",
        "GDAL_HTTP_RETRY_DELAY": "2",
        "VSI_CACHE": "TRUE",
        "VSI_CACHE_SIZE": "33554432",
    }


def read_windowed_scene_arrays(
    *,
    scene: LandsatSceneRecord,
    cells: list[UrbanGridCell],
    token_manager: PlanetaryComputerSasTokenManager | None = None,
) -> tuple[
    dict[str, np.ndarray],
    rasterio.Affine,
    str,
    float,
    list[tuple[int, UrbanGridCell, dict[str, Any]]],
    float | int | None,
]:
    """Read only the Bengaluru bounding window from each required Landsat COG asset.

    Never downloads complete satellite scenes. Automatically refreshes an expired
    Planetary Computer SAS token once if a remote COG read encounters 401/403.
    """
    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            if attempt > 0 and token_manager is not None:
                token_manager.get_token(force_refresh=True)
            signed_assets = {
                key: (
                    token_manager.sign_url(href, force_refresh=False)
                    if token_manager is not None
                    else href
                )
                for key, href in scene.assets.items()
            }
            st_href = signed_assets["st_b10"]
            env_opts = gdal_cog_env_options(st_href)

            with rasterio.Env(**env_opts):
                with rasterio.open(st_href) as st_ds:
                    crs_str = st_ds.crs.to_string() if st_ds.crs else "EPSG:4326"
                    is_wgs84 = (not st_ds.crs) or (crs_str == "EPSG:4326")

                    prepared_cells: list[tuple[int, UrbanGridCell, dict[str, Any]]] = []
                    min_xs: list[float] = []
                    min_ys: list[float] = []
                    max_xs: list[float] = []
                    max_ys: list[float] = []

                    for idx, cell in enumerate(cells, start=1):
                        geom: dict[str, Any] = {
                            "type": "Polygon",
                            "coordinates": [cell.polygon],
                        }
                        if not is_wgs84:
                            geom = transform_geom("EPSG:4326", st_ds.crs, geom)
                        ring = geom["coordinates"][0]
                        xs = [float(pt[0]) for pt in ring]
                        ys = [float(pt[1]) for pt in ring]
                        min_xs.append(min(xs))
                        min_ys.append(min(ys))
                        max_xs.append(max(xs))
                        max_ys.append(max(ys))
                        prepared_cells.append((idx, cell, geom))

                    raw_win = from_bounds(
                        min(min_xs),
                        min(min_ys),
                        max(max_xs),
                        max(max_ys),
                        transform=st_ds.transform,
                    )
                    c0 = max(0, math.floor(raw_win.col_off) - 1)
                    r0 = max(0, math.floor(raw_win.row_off) - 1)
                    c1 = min(st_ds.width, math.ceil(raw_win.col_off + raw_win.width) + 1)
                    r1 = min(st_ds.height, math.ceil(raw_win.row_off + raw_win.height) + 1)

                    if c1 <= c0 or r1 <= r0:
                        raise ValueError(
                            f"Scene {scene.scene_id} does not overlap the Bengaluru H3 grid."
                        )

                    read_win = Window(c0, r0, c1 - c0, r1 - r0)
                    win_transform = st_ds.window_transform(read_win)
                    pixel_area_m2 = compute_pixel_area_m2(st_ds)
                    st_nodata = st_ds.nodata
                    arrays: dict[str, np.ndarray] = {
                        "st_b10": st_ds.read(1, window=read_win, masked=False),
                    }

                for band_key in ("qa_pixel", "st_qa", "st_cdist", "qa_radsat"):
                    with rasterio.open(signed_assets[band_key]) as aux_ds:
                        if aux_ds.shape == (st_ds.height, st_ds.width) and aux_ds.transform == st_ds.transform:
                            aux_win = read_win
                        else:
                            aux_raw = from_bounds(
                                min(min_xs),
                                min(min_ys),
                                max(max_xs),
                                max(max_ys),
                                transform=aux_ds.transform,
                            )
                            ac0 = max(0, math.floor(aux_raw.col_off) - 1)
                            ar0 = max(0, math.floor(aux_raw.row_off) - 1)
                            aux_win = Window(ac0, ar0, int(read_win.width), int(read_win.height))
                        arrays[band_key] = aux_ds.read(1, window=aux_win, masked=False)

                return arrays, win_transform, crs_str, pixel_area_m2, prepared_cells, st_nodata

        except (OSError, RuntimeError, ValueError, rasterio.errors.RasterioError) as exc:
            last_exc = exc
            if attempt == 0 and token_manager is not None and is_auth_or_token_error(exc):
                continue
            raise

    assert last_exc is not None
    raise last_exc


def compute_pixel_area_m2(dataset: rasterio.DatasetReader) -> float:
    res_x, res_y = dataset.res
    if dataset.crs and dataset.crs.is_projected:
        return abs(float(res_x) * float(res_y))
    # Approximate WGS84 degree-to-meter conversion at Bengaluru latitude (~12.97 deg N)
    meters_per_deg_lat = 111_132.0
    meters_per_deg_lon = 111_320.0 * math.cos(math.radians(12.97))
    return abs(float(res_x) * meters_per_deg_lon * float(res_y) * meters_per_deg_lat)


def load_water_fractions_by_cell(resolution: int) -> dict[str, float]:
    """Load Stage 1A ESA WorldCover water fractions for terrestrial baseline gating."""
    try:
        env_resp = get_urban_environment("Bengaluru", resolution=resolution)
    except Exception:
        return {}

    if not env_resp.supported:
        return {}

    water_by_cell: dict[str, float] = {}
    for feat in env_resp.cell_features:
        wf = feat.water_fraction
        if wf is not None and not wf.unavailable and wf.value is not None:
            water_by_cell[feat.h3_cell_id] = float(wf.value)
    return water_by_cell


def aggregate_scene_to_h3(
    *,
    scene: LandsatSceneRecord,
    cells: list[UrbanGridCell],
    config: LandsatLstConfig,
    water_fractions_by_cell: dict[str, float] | None = None,
    token_manager: PlanetaryComputerSasTokenManager | None = None,
) -> SceneProcessingResult:
    """Extract Bengaluru windowed Landsat ST_B10, apply QC, and aggregate to H3 cells."""
    started = time.perf_counter()
    water_map = water_fractions_by_cell or {}

    try:
        (
            arrays,
            win_transform,
            crs_str,
            pixel_area_m2,
            prepared_cells,
            st_nodata,
        ) = read_windowed_scene_arrays(
            scene=scene,
            cells=cells,
            token_manager=token_manager,
        )
    except Exception as exc:
        return SceneProcessingResult(
            scene_id=scene.scene_id,
            acquisition_date=scene.acquisition_date,
            platform=scene.platform,
            status="failed",
            accepted_cell_count=0,
            terrestrial_accepted_cell_count=0,
            terrestrial_total_cell_count=0,
            terrestrial_usable_fraction=0.0,
            scene_terrestrial_mean_baseline_c=None,
            scene_terrestrial_median_baseline_c=None,
            processing_time_s=round(time.perf_counter() - started, 3),
            error=f"{type(exc).__name__}: {exc}",
        )

    valid_mask, lst_c, qc_summary = compute_pixel_quality_mask(
        st_b10_dn=arrays["st_b10"],
        qa_pixel=arrays["qa_pixel"],
        st_qa=arrays["st_qa"],
        st_cdist=arrays["st_cdist"],
        qa_radsat=arrays["qa_radsat"],
        config=config,
        st_b10_nodata=st_nodata,
    )

    win_h, win_w = arrays["st_b10"].shape
    shapes = [(geom, idx) for idx, _cell, geom in prepared_cells]
    cell_grid = rasterize(
        shapes,
        out_shape=(win_h, win_w),
        transform=win_transform,
        fill=0,
        all_touched=False,
        dtype=np.int32,
    )

    n_cells = len(prepared_cells)
    total_px_per_cell = np.bincount(cell_grid.ravel(), minlength=n_cells + 1)

    in_cell_and_valid = (cell_grid > 0) & valid_mask
    valid_cell_ids = cell_grid[in_cell_and_valid]
    valid_lst_vals = lst_c[in_cell_and_valid]
    valid_dn_vals = arrays["st_b10"][in_cell_and_valid].astype(np.float64)

    order = np.argsort(valid_cell_ids, kind="mergesort")
    sorted_cids = valid_cell_ids[order]
    sorted_lst = valid_lst_vals[order]
    sorted_dn = valid_dn_vals[order]

    unique_cids, start_indices, counts = np.unique(
        sorted_cids,
        return_index=True,
        return_counts=True,
    )
    slice_by_idx: dict[int, tuple[int, int]] = {
        int(cid): (int(s), int(s + c))
        for cid, s, c in zip(unique_cids.tolist(), start_indices.tolist(), counts.tolist())
    }

    terrestrial_total = 0
    candidate_rows: list[dict[str, Any]] = []

    for idx, cell, _geom in prepared_cells:
        cid = cell.h3_cell_id
        water_frac = water_map.get(cid)
        is_water_heavy = (
            water_frac is not None and water_frac > config.max_terrestrial_water_fraction
        )
        if not is_water_heavy:
            terrestrial_total += 1

        tot_px = int(total_px_per_cell[idx])
        bounds = slice_by_idx.get(idx)
        val_px = (bounds[1] - bounds[0]) if bounds is not None else 0
        valid_frac = (val_px / tot_px) if tot_px > 0 else 0.0

        if tot_px <= 0 or val_px <= 0 or valid_frac < config.min_cell_valid_pixel_fraction:
            continue

        s_i, e_i = bounds  # type: ignore[misc]
        cell_lst = sorted_lst[s_i:e_i]
        cell_dn = sorted_dn[s_i:e_i]

        lst_mean = float(np.mean(cell_lst))
        lst_median = float(np.median(cell_lst))
        lst_std = float(np.std(cell_lst, ddof=0))
        dn_mean = float(np.mean(cell_dn))
        dn_median = float(np.median(cell_dn))
        area_equiv_100m = round(
            (val_px * pixel_area_m2) / NATIVE_THERMAL_FOOTPRINT_AREA_M2,
            2,
        )

        candidate_rows.append(
            {
                "scene_id": scene.scene_id,
                "acquisition_date": scene.acquisition_date,
                "acquisition_datetime": scene.acquisition_datetime,
                "year": scene.year,
                "month": scene.month,
                "platform": scene.platform,
                "wrs_path": scene.wrs_path,
                "wrs_row": scene.wrs_row,
                "collection_category": scene.collection_category,
                "scene_cloud_cover_pct": scene.scene_cloud_cover_pct,
                "h3_cell_id": cid,
                "h3_resolution": cell.resolution,
                "centroid_latitude": cell.centroid_latitude,
                "centroid_longitude": cell.centroid_longitude,
                "is_water_heavy": is_water_heavy,
                "is_terrestrial_baseline_cell": not is_water_heavy,
                "worldcover_water_fraction": (
                    round(water_frac, 6) if water_frac is not None else None
                ),
                "lst_mean_c": round(lst_mean, 4),
                "lst_median_c": round(lst_median, 4),
                "lst_std_c": round(lst_std, 4),
                "st_b10_dn_mean": round(dn_mean, 2),
                "st_b10_dn_median": round(dn_median, 2),
                "valid_pixel_count": val_px,
                "total_pixel_count": tot_px,
                "valid_pixel_fraction": round(valid_frac, 6),
                "approx_native_100m_footprint_count": area_equiv_100m,
                "native_thermal_resolution_note": (
                    "Area-equivalent estimate at ~100m TIRS native resolution "
                    "(resampled 30m pixels are not independent thermal measurements)."
                ),
            },
        )

    terrestrial_candidates = [
        row for row in candidate_rows if row["is_terrestrial_baseline_cell"]
    ]
    terrestrial_accepted_count = len(terrestrial_candidates)
    terrestrial_usable_frac = (
        terrestrial_accepted_count / terrestrial_total if terrestrial_total > 0 else 0.0
    )

    if (
        terrestrial_accepted_count == 0
        or terrestrial_usable_frac < config.min_scene_terrestrial_cell_fraction
    ):
        return SceneProcessingResult(
            scene_id=scene.scene_id,
            acquisition_date=scene.acquisition_date,
            platform=scene.platform,
            status="rejected_low_coverage",
            accepted_cell_count=0,
            terrestrial_accepted_cell_count=terrestrial_accepted_count,
            terrestrial_total_cell_count=terrestrial_total,
            terrestrial_usable_fraction=round(terrestrial_usable_frac, 6),
            scene_terrestrial_mean_baseline_c=None,
            scene_terrestrial_median_baseline_c=None,
            pixel_qc_summary=qc_summary,
            window_shape=(int(win_h), int(win_w)),
            crs=crs_str,
            processing_time_s=round(time.perf_counter() - started, 3),
            records=[],
        )

    # Explicit, consistent scene-level terrestrial baselines:
    # - scene_terrestrial_mean_baseline_c = median(lst_mean_c over accepted terrestrial H3 cells)
    # - scene_terrestrial_median_baseline_c = median(lst_median_c over accepted terrestrial H3 cells)
    mean_baseline_c = round(
        float(np.median([row["lst_mean_c"] for row in terrestrial_candidates])),
        4,
    )
    median_baseline_c = round(
        float(np.median([row["lst_median_c"] for row in terrestrial_candidates])),
        4,
    )

    for row in candidate_rows:
        row["scene_terrestrial_mean_baseline_c"] = mean_baseline_c
        row["scene_terrestrial_median_baseline_c"] = median_baseline_c
        row["delta_lst_mean_c"] = round(row["lst_mean_c"] - mean_baseline_c, 4)
        row["delta_lst_median_c"] = round(row["lst_median_c"] - median_baseline_c, 4)

    return SceneProcessingResult(
        scene_id=scene.scene_id,
        acquisition_date=scene.acquisition_date,
        platform=scene.platform,
        status="accepted",
        accepted_cell_count=len(candidate_rows),
        terrestrial_accepted_cell_count=terrestrial_accepted_count,
        terrestrial_total_cell_count=terrestrial_total,
        terrestrial_usable_fraction=round(terrestrial_usable_frac, 6),
        scene_terrestrial_mean_baseline_c=mean_baseline_c,
        scene_terrestrial_median_baseline_c=median_baseline_c,
        pixel_qc_summary=qc_summary,
        window_shape=(int(win_h), int(win_w)),
        crs=crs_str,
        processing_time_s=round(time.perf_counter() - started, 3),
        records=candidate_rows,
    )


def atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(content, encoding="utf-8")
    os.replace(tmp_path, path)


def scene_meta_path(cache_dir: Path, scene_id: str) -> Path:
    return cache_dir / "scenes" / f"{scene_id}.meta.json"


def scene_records_path(cache_dir: Path, scene_id: str) -> Path:
    return cache_dir / "scenes" / f"{scene_id}.jsonl"


def combined_dataset_path(cache_dir: Path, h3_resolution: int) -> Path:
    return cache_dir / f"bengaluru_landsat_lst_h3_r{h3_resolution}.jsonl"


def manifest_path(cache_dir: Path, h3_resolution: int) -> Path:
    return cache_dir / f"bengaluru_landsat_lst_h3_r{h3_resolution}_manifest.json"


def is_scene_already_processed(cache_dir: Path, scene_id: str) -> tuple[bool, dict[str, Any] | None]:
    m_path = scene_meta_path(cache_dir, scene_id)
    if not m_path.is_file():
        return False, None
    try:
        meta = json.loads(m_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False, None

    status = meta.get("status")
    if status == "accepted":
        return scene_records_path(cache_dir, scene_id).is_file(), meta
    if status == "rejected_low_coverage":
        return True, meta
    return False, meta


def estimate_harvest_scope(
    scenes: list[LandsatSceneRecord],
    *,
    cell_count: int,
) -> dict[str, Any]:
    # Bengaluru UTM window is ~2,450 x 2,260 30m pixels (~5.54M pixels/band).
    # 5 bands of uint16/int16 (~2 bytes/px) uncompressed ~= 55 MB/scene;
    # Deflate-compressed COG range reads average ~12-18 MB/scene.
    est_network_mb_per_scene = 15.0
    est_jsonl_mb_per_accepted_scene = round((cell_count * 680) / (1024 * 1024), 2)
    est_accepted_low = max(0, int(round(len(scenes) * 0.70)))
    est_accepted_high = len(scenes)
    return {
        "discovered_scene_count": len(scenes),
        "h3_cell_count": cell_count,
        "estimated_windowed_network_transfer_mb": round(
            len(scenes) * est_network_mb_per_scene,
            1,
        ),
        "estimated_accepted_scenes_range": [est_accepted_low, est_accepted_high],
        "estimated_observations_range": [
            est_accepted_low * cell_count,
            est_accepted_high * cell_count,
        ],
        "estimated_jsonl_output_mb_range": [
            round(est_accepted_low * est_jsonl_mb_per_accepted_scene, 1),
            round(est_accepted_high * est_jsonl_mb_per_accepted_scene, 1),
        ],
        "estimated_full_scene_download_avoided_gb": round(len(scenes) * 1.1, 2),
    }


def harvest_bengaluru_landsat_lst(
    config: LandsatLstConfig,
    *,
    force: bool = False,
    scenes: list[LandsatSceneRecord] | None = None,
    cells: list[UrbanGridCell] | None = None,
    water_fractions_by_cell: dict[str, float] | None = None,
    token_manager: PlanetaryComputerSasTokenManager | None = None,
    http_client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Resumable Bengaluru Landsat ST_B10 H3 harvesting pipeline.

    Skips scenes already successfully processed unless force=True. Preserves
    failed-scene diagnostics without corrupting completed outputs, and atomically
    rebuilds the consolidated JSONL dataset and JSON manifest.
    """
    started = time.perf_counter()
    if cells is None:
        grid = get_urban_grid("Bengaluru", resolution=config.h3_resolution)
        if not grid.supported or not grid.cells:
            raise RuntimeError("Bengaluru canonical H3 grid is unavailable.")
        grid_cells = grid.cells
    else:
        grid_cells = cells

    discovered = (
        list(scenes)
        if scenes is not None
        else discover_bengaluru_landsat_scenes(config, http_client=http_client)
    )
    water_map = (
        water_fractions_by_cell
        if water_fractions_by_cell is not None
        else load_water_fractions_by_cell(config.h3_resolution)
    )
    sas_mgr = token_manager or PlanetaryComputerSasTokenManager(
        token_url=config.sas_token_url,
        http_client=http_client,
        timeout_s=config.request_timeout_s,
    )

    cache_dir = Path(config.cache_dir)
    (cache_dir / "scenes").mkdir(parents=True, exist_ok=True)

    scene_summaries: list[dict[str, Any]] = []
    skipped_cached_count = 0
    processed_now_count = 0

    for scene in discovered:
        already_done, cached_meta = is_scene_already_processed(cache_dir, scene.scene_id)
        if already_done and not force and cached_meta is not None:
            skipped_cached_count += 1
            scene_summaries.append({**cached_meta, "resumed_from_cache": True})
            continue

        result = aggregate_scene_to_h3(
            scene=scene,
            cells=grid_cells,
            config=config,
            water_fractions_by_cell=water_map,
            token_manager=sas_mgr,
        )
        processed_now_count += 1

        meta_record: dict[str, Any] = {
            "scene_id": result.scene_id,
            "acquisition_date": result.acquisition_date,
            "acquisition_datetime": scene.acquisition_datetime,
            "platform": result.platform,
            "wrs_path": scene.wrs_path,
            "wrs_row": scene.wrs_row,
            "collection_category": scene.collection_category,
            "scene_cloud_cover_pct": scene.scene_cloud_cover_pct,
            "status": result.status,
            "accepted_cell_count": result.accepted_cell_count,
            "terrestrial_accepted_cell_count": result.terrestrial_accepted_cell_count,
            "terrestrial_total_cell_count": result.terrestrial_total_cell_count,
            "terrestrial_usable_fraction": result.terrestrial_usable_fraction,
            "scene_terrestrial_mean_baseline_c": result.scene_terrestrial_mean_baseline_c,
            "scene_terrestrial_median_baseline_c": result.scene_terrestrial_median_baseline_c,
            "pixel_qc_summary": result.pixel_qc_summary,
            "window_shape": list(result.window_shape) if result.window_shape else None,
            "crs": result.crs,
            "processing_time_s": result.processing_time_s,
            "error": result.error,
            "processed_at_utc": datetime.now(timezone.utc).isoformat(),
            "resumed_from_cache": False,
        }

        if result.status == "accepted":
            jsonl_body = "\n".join(
                json.dumps(row, separators=(",", ":")) for row in result.records
            )
            if jsonl_body:
                jsonl_body += "\n"
            atomic_write_text(scene_records_path(cache_dir, scene.scene_id), jsonl_body)
            atomic_write_text(
                scene_meta_path(cache_dir, scene.scene_id),
                json.dumps(meta_record, indent=2),
            )
        else:
            # Never overwrite an existing accepted JSONL on transient failure;
            # remove stale JSONL only when force=True explicitly rejected it.
            if force and result.status == "rejected_low_coverage":
                scene_records_path(cache_dir, scene.scene_id).unlink(missing_ok=True)
            atomic_write_text(
                scene_meta_path(cache_dir, scene.scene_id),
                json.dumps(meta_record, indent=2),
            )

        scene_summaries.append(meta_record)

    # Atomically rebuild consolidated JSONL from all accepted scenes in this scope.
    out_jsonl = combined_dataset_path(cache_dir, config.h3_resolution)
    out_tmp = out_jsonl.with_suffix(".jsonl.tmp")
    total_observations = 0
    accepted_scenes = 0
    rejected_scenes = 0
    failed_scenes = 0

    with out_tmp.open("w", encoding="utf-8") as dst:
        for summary in scene_summaries:
            status = summary.get("status")
            if status == "accepted":
                accepted_scenes += 1
                s_path = scene_records_path(cache_dir, str(summary["scene_id"]))
                if s_path.is_file():
                    with s_path.open("r", encoding="utf-8") as src:
                        for line in src:
                            if line.strip():
                                dst.write(line)
                                total_observations += 1
            elif status == "rejected_low_coverage":
                rejected_scenes += 1
            elif status == "failed":
                failed_scenes += 1

    os.replace(out_tmp, out_jsonl)

    manifest: dict[str, Any] = {
        "schema_version": "bengaluru_landsat_lst_h3_v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "total_runtime_s": round(time.perf_counter() - started, 3),
        "dataset_path": str(out_jsonl),
        "config": {
            "start_year": config.start_year,
            "end_year": config.end_year,
            "months": list(config.months),
            "max_cloud_cover": config.max_cloud_cover,
            "h3_resolution": config.h3_resolution,
            "wrs_path": config.wrs_path,
            "wrs_row": config.wrs_row,
            "collection_category": config.collection_category,
            "platforms": list(config.platforms),
            "max_st_qa_k": config.max_st_qa_k,
            "min_st_cdist_km": config.min_st_cdist_km,
            "min_lst_c": config.min_lst_c,
            "max_lst_c": config.max_lst_c,
            "min_cell_valid_pixel_fraction": config.min_cell_valid_pixel_fraction,
            "min_scene_terrestrial_cell_fraction": config.min_scene_terrestrial_cell_fraction,
            "max_terrestrial_water_fraction": config.max_terrestrial_water_fraction,
        },
        "provenance": {
            "collection": LANDSAT_COLLECTION,
            "stac_endpoint": config.stac_search_url,
            "surface_temperature_formula": "ST(K) = DN * 0.00341802 + 149.0; ST(C) = ST(K) - 273.15",
            "qa_pixel_reject_bits": {
                "bit_0": "fill",
                "bit_1": "dilated_cloud",
                "bit_2": "cirrus",
                "bit_3": "cloud",
                "bit_4": "cloud_shadow",
                "bit_5": "snow",
            },
            "qa_radsat_reject_bits": {
                "bit_11": "terrain_occlusion",
                "note": (
                    "Per official USGS Landsat 8/9 Collection 2 QA_RADSAT documentation, "
                    "TIRS thermal bands are not affected by radiometric saturation. Optical OLI "
                    "saturation bits (0-6: Bands 1-7; 8: Band 9) and unused bits (7, 9-10) are "
                    "intentionally NOT rejected for ST_B10-only extraction."
                ),
            },
            "terrestrial_baseline_definition": (
                "Excludes water-heavy H3 cells (ESA WorldCover water_fraction > "
                f"{config.max_terrestrial_water_fraction}). "
                "scene_terrestrial_mean_baseline_c = median(lst_mean_c) across accepted terrestrial cells; "
                "scene_terrestrial_median_baseline_c = median(lst_median_c) across accepted terrestrial cells. "
                "delta_lst_mean_c = lst_mean_c - scene_terrestrial_mean_baseline_c; "
                "delta_lst_median_c = lst_median_c - scene_terrestrial_median_baseline_c."
            ),
            "spatial_resolution_disclosure": (
                "Landsat TIRS native thermal resolution is approximately 100m, resampled onto a 30m grid. "
                "Resampled 30m pixels are not independent thermal measurements. "
                "approx_native_100m_footprint_count is an area-equivalent estimate, not a count of independent samples."
            ),
            "physical_variable_disclosure": (
                "Observed daytime radiometric Land Surface Temperature (LST, deg C), "
                "not 2m air temperature or UTCI."
            ),
        },
        "summary": {
            "h3_cell_count": len(grid_cells),
            "water_heavy_cell_count": sum(
                1
                for c in grid_cells
                if water_map.get(c.h3_cell_id, 0.0) > config.max_terrestrial_water_fraction
            ),
            "discovered_scenes": len(discovered),
            "accepted_scenes": accepted_scenes,
            "rejected_low_coverage_scenes": rejected_scenes,
            "failed_scenes": failed_scenes,
            "skipped_cached_scenes": skipped_cached_count,
            "processed_this_run": processed_now_count,
            "total_observations": total_observations,
            "sas_token_fetches": sas_mgr.fetch_count,
        },
        "scenes": scene_summaries,
    }
    atomic_write_text(
        manifest_path(cache_dir, config.h3_resolution),
        json.dumps(manifest, indent=2),
    )
    return manifest
