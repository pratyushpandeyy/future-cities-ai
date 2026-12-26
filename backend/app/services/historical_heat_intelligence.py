"""Stage 13 — Historical Day/Night Urban Heat Intelligence Service (NASA VIIRS VNP21A2.002).

Serves precomputed, quality-filtered 2021-2025 NASA Suomi-NPP VIIRS 8-Day 1 km Day/Night
Land Surface Temperature (VNP21A2 Version 2, DOI: 10.5067/VIIRS/VNP21A2.002) deployment
assets for Bengaluru's 4,752 H3 r8 cells and 369 official GBA wards.

Scientific guardrails:
- Observational historical satellite LST (~926.6 m native Sinusoidal pixels, ~13:00-13:30
  and ~01:00-01:30 LST), NOT 2m air temperature, UTCI, indoor temperature, or future projection.
- Never upsamples native 1 km VIIRS pixels; discloses exact unique native pixel support and
  small-ward (<0.86 km²) resolution caveats.
- Preserves missing/cloud-masked observations strictly as None (never coerced to 0.0).
- Does not combine Landsat Track B, VIIRS daytime/nighttime, and CMIP6 into a single score.
"""

from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import pandas as pd
from pydantic import BaseModel, Field

BACKEND_ROOT = Path(__file__).resolve().parents[2]
DEPLOY_DIR = BACKEND_ROOT / "data" / "deployment" / "bengaluru_viirs_lst"
H3_PARQUET = DEPLOY_DIR / "bengaluru_viirs_h3_r8_summary_v1.parquet"
WARD_PARQUET = DEPLOY_DIR / "bengaluru_viirs_gba_wards_summary_v1.parquet"
ANALYSIS_JSON = DEPLOY_DIR / "bengaluru_viirs_analysis_v1.json"
MANIFEST_JSON = DEPLOY_DIR / "manifest.json"

SeasonKey = Literal["all", "winter", "pre_monsoon", "monsoon", "post_monsoon"]
SEASON_LABELS: dict[str, str] = {
    "all": "Full 5-Year Record (2021–2025)",
    "winter": "Winter (Dec–Feb)",
    "pre_monsoon": "Pre-Monsoon (Mar–May)",
    "monsoon": "Monsoon (Jun–Sep)",
    "post_monsoon": "Post-Monsoon (Oct–Nov)",
}
VALID_YEARS = (2021, 2022, 2023, 2024, 2025)

TEMPORAL_CAPABILITY_TABLE: list[dict[str, str]] = [
    {
        "capability": "Landsat Track B",
        "represents": "Historical daytime (~10:30 AM LST) scene-relative LST anomaly (2021–2025, ~100 m native TIRS)",
        "temporal_type": "Historical modelled baseline (static)",
    },
    {
        "capability": "VIIRS Daytime (VNP21A2.002)",
        "represents": "Historical daytime (~1:00–1:30 PM LST) satellite LST (2021–2025, ~926.6 m native TES)",
        "temporal_type": "Historical observed satellite LST",
    },
    {
        "capability": "VIIRS Nighttime (VNP21A2.002)",
        "represents": "Historical nighttime (~1:00–1:30 AM LST) satellite LST (2021–2025, ~926.6 m native TES)",
        "temporal_type": "Historical observed satellite LST",
    },
    {
        "capability": "CMIP6 (WorldClim)",
        "represents": "Future 20-year regional climate projections (Tmax, Tmin, Precip; ~4.5 km native)",
        "temporal_type": "Future climate projection",
    },
]

HISTORICAL_HEAT_DISCLAIMERS: list[str] = [
    "VIIRS VNP21A2.002 measures radiative land-surface skin temperature (~926.6 m native Sinusoidal grid), NOT 2m air temperature, UTCI, indoor temperature, or human thermal comfort.",
    "This is an observational historical satellite record (2021–2025), NOT a future urban-temperature prediction model.",
    "A smaller day–night LST difference does not by itself establish poor nighttime thermal comfort or physiological heat stress.",
    "Native ~926.6 m VIIRS pixels are never upsampled; wards smaller than ~0.86 km² are smaller than a single VIIRS pixel and reflect spatially smoothed surrounding thermal conditions.",
    "Landsat Track B (~100 m TIRS, ~10:30 AM scene-relative ΔLST), VIIRS (~1 km TES, ~1:30 PM / ~1:30 AM), and CMIP6 (~4.5 km future climate) are distinct evidence layers and are never combined into a single score.",
]


class HistoricalHeatNotFoundError(KeyError):
    """Raised when a requested ward UID or H3 index is not found in the VIIRS asset."""


class HistoricalHeatAssetUnavailableError(RuntimeError):
    """Raised when precomputed VIIRS deployment assets are missing."""


def _clean_float(val: Any) -> float | None:
    if val is None:
        return None
    try:
        f = float(val)
        return None if (math.isnan(f) or math.isinf(f)) else round(f, 3)
    except (TypeError, ValueError):
        return None


@lru_cache(maxsize=1)
def _load_manifest() -> dict[str, Any]:
    if not MANIFEST_JSON.exists():
        raise HistoricalHeatAssetUnavailableError(f"VIIRS manifest not found at {MANIFEST_JSON}")
    return json.loads(MANIFEST_JSON.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _load_analysis() -> dict[str, Any]:
    if not ANALYSIS_JSON.exists():
        raise HistoricalHeatAssetUnavailableError(f"VIIRS analysis summary not found at {ANALYSIS_JSON}")
    return json.loads(ANALYSIS_JSON.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _load_h3_df() -> pd.DataFrame:
    if not H3_PARQUET.exists():
        raise HistoricalHeatAssetUnavailableError(f"VIIRS H3 parquet not found at {H3_PARQUET}")
    return pd.read_parquet(H3_PARQUET)


@lru_cache(maxsize=1)
def _load_ward_df() -> pd.DataFrame:
    if not WARD_PARQUET.exists():
        raise HistoricalHeatAssetUnavailableError(f"VIIRS ward parquet not found at {WARD_PARQUET}")
    return pd.read_parquet(WARD_PARQUET)


def clear_historical_heat_caches() -> None:
    _load_manifest.cache_clear()
    _load_analysis.cache_clear()
    _load_h3_df.cache_clear()
    _load_ward_df.cache_clear()


class SeasonalHeatProfile(BaseModel):
    season_key: str
    season_label: str
    day_lst_c: float | None = None
    night_lst_c: float | None = None
    day_night_diff_c: float | None = None
    paired_day_night_diff_c: float | None = None
    day_valid_fraction: float | None = None
    night_valid_fraction: float | None = None


class AnnualHeatProfile(BaseModel):
    year: int
    day_lst_c: float | None = None
    night_lst_c: float | None = None
    day_night_diff_c: float | None = None


class HistoricalHeatOverviewResponse(BaseModel):
    city: str = "bengaluru"
    product: dict[str, Any]
    temporal_coverage: dict[str, Any]
    qc_filtering: dict[str, Any]
    spatial_aggregation: dict[str, Any]
    metro_summary: dict[str, Any]
    gba_ward_summary: dict[str, Any]
    seasonal_summary: list[dict[str, Any]]
    descriptive_correlations_h3_r8: dict[str, Any]
    top_night_lst_wards: list[dict[str, Any]]
    top_day_lst_wards: list[dict[str, Any]]
    smallest_diurnal_diff_warm_night_wards: list[dict[str, Any]]
    temporal_capability_table: list[dict[str, str]] = Field(
        default_factory=lambda: list(TEMPORAL_CAPABILITY_TABLE)
    )
    scientific_disclaimers: list[str] = Field(
        default_factory=lambda: list(HISTORICAL_HEAT_DISCLAIMERS)
    )


class HistoricalHeatGridScoreItem(BaseModel):
    h3_index: str
    viirs_pixel_id: str
    day_lst_c: float | None = None
    night_lst_c: float | None = None
    day_night_diff_c: float | None = None
    day_anomaly_vs_metro_c: float | None = None
    night_anomaly_vs_metro_c: float | None = None
    day_valid_fraction: float | None = None
    night_valid_fraction: float | None = None
    persistent_day_warmth: bool = False
    persistent_night_warmth: bool = False
    persistent_day_and_night_warmth: bool = False
    small_diurnal_cooling_with_warm_night: bool = False


class HistoricalHeatGridScoresResponse(BaseModel):
    city: str = "bengaluru"
    season: str
    season_label: str
    year: int | None = None
    cell_count: int
    unique_viirs_pixels: int
    native_resolution_m: float
    product_short_name: str = "VNP21A2.002"
    doi_url: str = "https://doi.org/10.5067/VIIRS/VNP21A2.002"
    cells: list[HistoricalHeatGridScoreItem]
    scientific_disclaimers: list[str] = Field(
        default_factory=lambda: list(HISTORICAL_HEAT_DISCLAIMERS)
    )


class HistoricalHeatWardScoreItem(BaseModel):
    gba_ward_uid: str
    ward_name: str
    corporation: str
    ward_area_km2: float
    intersecting_h3_cell_count: int
    unique_viirs_pixel_count: int
    is_small_ward_sub_viirs_1km: bool
    valid_area_coverage_fraction: float
    completeness_status: str
    day_lst_c: float | None = None
    night_lst_c: float | None = None
    day_night_diff_c: float | None = None
    day_anomaly_vs_metro_c: float | None = None
    night_anomaly_vs_metro_c: float | None = None
    day_valid_fraction: float | None = None
    night_valid_fraction: float | None = None
    persistent_day_warmth: bool = False
    persistent_night_warmth: bool = False
    persistent_day_and_night_warmth: bool = False
    small_diurnal_cooling_with_warm_night: bool = False


class HistoricalHeatWardScoresResponse(BaseModel):
    city: str = "bengaluru"
    season: str
    season_label: str
    year: int | None = None
    corporation_filter: str | None = None
    ward_count: int
    small_wards_sub_viirs_1km_count: int
    native_resolution_m: float
    product_short_name: str = "VNP21A2.002"
    doi_url: str = "https://doi.org/10.5067/VIIRS/VNP21A2.002"
    wards: list[HistoricalHeatWardScoreItem]
    scientific_disclaimers: list[str] = Field(
        default_factory=lambda: list(HISTORICAL_HEAT_DISCLAIMERS)
    )


class HistoricalHeatUnitDetailResponse(BaseModel):
    city: str = "bengaluru"
    geography_scope: Literal["gba_ward", "h3_r8_cell"]
    unit_id: str
    unit_name: str
    corporation: str | None = None
    area_km2: float | None = None
    product_short_name: str = "VNP21A2.002"
    doi_url: str = "https://doi.org/10.5067/VIIRS/VNP21A2.002"
    native_resolution_m: float = 926.625
    temporal_window: str = "2021–2025 (8-day composites)"
    total_composites: int
    day_obs_count: float
    night_obs_count: float
    paired_obs_count: float
    day_valid_fraction: float | None = None
    night_valid_fraction: float | None = None
    day_cloud_masked_fraction: float | None = None
    night_cloud_masked_fraction: float | None = None
    median_day_overpass_local_hr: float | None = None
    median_night_overpass_local_hr: float | None = None
    day_lst_median_c: float | None = None
    day_lst_mean_c: float | None = None
    day_lst_iqr_c: float | None = None
    day_interannual_std_c: float | None = None
    day_anomaly_vs_metro_c: float | None = None
    night_lst_median_c: float | None = None
    night_lst_mean_c: float | None = None
    night_lst_iqr_c: float | None = None
    night_interannual_std_c: float | None = None
    night_anomaly_vs_metro_c: float | None = None
    day_night_diff_c: float | None = None
    paired_day_night_diff_c: float | None = None
    persistent_day_warmth: bool = False
    persistent_night_warmth: bool = False
    persistent_day_and_night_warmth: bool = False
    small_diurnal_cooling_with_warm_night: bool = False
    intersecting_h3_cell_count: int | None = None
    unique_viirs_pixel_count: int | None = None
    viirs_pixel_id: str | None = None
    valid_area_coverage_fraction: float | None = None
    completeness_status: str = "complete"
    is_small_ward_sub_viirs_1km: bool = False
    resolution_warning: str | None = None
    seasonal_profiles: list[SeasonalHeatProfile]
    annual_profiles: list[AnnualHeatProfile]
    temporal_capability_table: list[dict[str, str]] = Field(
        default_factory=lambda: list(TEMPORAL_CAPABILITY_TABLE)
    )
    scientific_disclaimers: list[str] = Field(
        default_factory=lambda: list(HISTORICAL_HEAT_DISCLAIMERS)
    )


class HistoricalHeatComparisonResponse(BaseModel):
    city: str = "bengaluru"
    scope: Literal["gba_ward", "h3_r8_cell"]
    unit_a: HistoricalHeatUnitDetailResponse
    unit_b: HistoricalHeatUnitDetailResponse
    day_lst_diff_a_minus_b_c: float | None = None
    night_lst_diff_a_minus_b_c: float | None = None
    diurnal_range_diff_a_minus_b_c: float | None = None
    shared_viirs_pixel: bool | None = None
    spatial_support_note: str
    scientific_disclaimers: list[str] = Field(
        default_factory=lambda: list(HISTORICAL_HEAT_DISCLAIMERS)
    )


def _validate_season_year(season: str, year: int | None) -> tuple[str, int | None]:
    norm_s = (season or "all").strip().lower()
    if norm_s not in SEASON_LABELS:
        raise ValueError(f"Unsupported season '{season}'. Must be one of {list(SEASON_LABELS.keys())}.")
    if year is not None and year not in VALID_YEARS:
        raise ValueError(f"Unsupported year {year}. Available historical VIIRS years: {list(VALID_YEARS)}.")
    return norm_s, year


def _resolve_day_night_cols(season: str, year: int | None) -> tuple[str, str, str | None]:
    if year is not None:
        return (f"day_lst_{year}_c", f"night_lst_{year}_c", None)
    if season != "all":
        return (f"day_lst_{season}_c", f"night_lst_{season}_c", f"day_night_diff_{season}_c")
    return ("day_lst_median_c", "night_lst_median_c", "day_night_diff_c")


def get_historical_heat_overview() -> HistoricalHeatOverviewResponse:
    manifest = _load_manifest()
    analysis = _load_analysis()
    return HistoricalHeatOverviewResponse(
        product=manifest["product"],
        temporal_coverage=manifest["temporal_coverage"],
        qc_filtering=manifest["qc_filtering"],
        spatial_aggregation=manifest["spatial_aggregation"],
        metro_summary=analysis["metro_summary"],
        gba_ward_summary=analysis["gba_ward_summary"],
        seasonal_summary=analysis["seasonal_summary"],
        descriptive_correlations_h3_r8=analysis["descriptive_correlations_h3_r8"],
        top_night_lst_wards=analysis["top_night_lst_wards"],
        top_day_lst_wards=analysis["top_day_lst_wards"],
        smallest_diurnal_diff_warm_night_wards=analysis["smallest_diurnal_diff_warm_night_wards"],
    )


def get_historical_heat_grid_scores(
    *,
    season: str = "all",
    year: int | None = None,
) -> HistoricalHeatGridScoresResponse:
    norm_s, norm_y = _validate_season_year(season, year)
    df = _load_h3_df()
    manifest = _load_manifest()
    d_col, n_col, diff_col = _resolve_day_night_cols(norm_s, norm_y)
    d_frac_col = f"day_valid_frac_{norm_s}" if (norm_y is None and norm_s != "all") else "day_valid_fraction"
    n_frac_col = f"night_valid_frac_{norm_s}" if (norm_y is None and norm_s != "all") else "night_valid_fraction"

    d_med_metro = float(df[d_col].median()) if df[d_col].notna().any() else None
    n_med_metro = float(df[n_col].median()) if df[n_col].notna().any() else None

    items: list[HistoricalHeatGridScoreItem] = []
    for row in df.itertuples(index=False):
        d_val = _clean_float(getattr(row, d_col))
        n_val = _clean_float(getattr(row, n_col))
        if diff_col:
            diff_val = _clean_float(getattr(row, diff_col))
        else:
            diff_val = round(d_val - n_val, 3) if (d_val is not None and n_val is not None) else None
        d_anom = (
            _clean_float(getattr(row, "day_anomaly_vs_metro_c"))
            if (norm_s == "all" and norm_y is None)
            else (round(d_val - d_med_metro, 3) if (d_val is not None and d_med_metro is not None) else None)
        )
        n_anom = (
            _clean_float(getattr(row, "night_anomaly_vs_metro_c"))
            if (norm_s == "all" and norm_y is None)
            else (round(n_val - n_med_metro, 3) if (n_val is not None and n_med_metro is not None) else None)
        )
        items.append(
            HistoricalHeatGridScoreItem(
                h3_index=str(row.h3_index),
                viirs_pixel_id=str(row.viirs_pixel_id),
                day_lst_c=d_val,
                night_lst_c=n_val,
                day_night_diff_c=diff_val,
                day_anomaly_vs_metro_c=d_anom,
                night_anomaly_vs_metro_c=n_anom,
                day_valid_fraction=_clean_float(getattr(row, d_frac_col)),
                night_valid_fraction=_clean_float(getattr(row, n_frac_col)),
                persistent_day_warmth=bool(row.persistent_day_warmth),
                persistent_night_warmth=bool(row.persistent_night_warmth),
                persistent_day_and_night_warmth=bool(row.persistent_day_and_night_warmth),
                small_diurnal_cooling_with_warm_night=bool(row.small_diurnal_cooling_with_warm_night),
            )
        )

    return HistoricalHeatGridScoresResponse(
        season=norm_s,
        season_label=f"Year {norm_y}" if norm_y is not None else SEASON_LABELS[norm_s],
        year=norm_y,
        cell_count=len(items),
        unique_viirs_pixels=int(df["viirs_pixel_id"].nunique()),
        native_resolution_m=float(manifest["product"]["native_pixel_resolution_m"]),
        cells=items,
    )


def get_historical_heat_ward_scores(
    *,
    season: str = "all",
    year: int | None = None,
    corporation: str | None = None,
) -> HistoricalHeatWardScoresResponse:
    norm_s, norm_y = _validate_season_year(season, year)
    df = _load_ward_df()
    manifest = _load_manifest()
    if corporation:
        norm_c = corporation.strip().lower()
        df = df[df["corporation"].str.lower() == norm_c]

    d_col, n_col, diff_col = _resolve_day_night_cols(norm_s, norm_y)
    d_frac_col = f"day_valid_frac_{norm_s}" if (norm_y is None and norm_s != "all") else "day_valid_fraction"
    n_frac_col = f"night_valid_frac_{norm_s}" if (norm_y is None and norm_s != "all") else "night_valid_fraction"

    h3_df = _load_h3_df()
    d_med_metro = float(h3_df[d_col].median()) if h3_df[d_col].notna().any() else None
    n_med_metro = float(h3_df[n_col].median()) if h3_df[n_col].notna().any() else None

    items: list[HistoricalHeatWardScoreItem] = []
    for row in df.itertuples(index=False):
        d_val = _clean_float(getattr(row, d_col))
        n_val = _clean_float(getattr(row, n_col))
        if diff_col:
            diff_val = _clean_float(getattr(row, diff_col))
        else:
            diff_val = round(d_val - n_val, 3) if (d_val is not None and n_val is not None) else None
        d_anom = (
            _clean_float(getattr(row, "day_anomaly_vs_metro_c"))
            if (norm_s == "all" and norm_y is None)
            else (round(d_val - d_med_metro, 3) if (d_val is not None and d_med_metro is not None) else None)
        )
        n_anom = (
            _clean_float(getattr(row, "night_anomaly_vs_metro_c"))
            if (norm_s == "all" and norm_y is None)
            else (round(n_val - n_med_metro, 3) if (n_val is not None and n_med_metro is not None) else None)
        )
        items.append(
            HistoricalHeatWardScoreItem(
                gba_ward_uid=str(row.gba_ward_uid),
                ward_name=str(row.ward_name),
                corporation=str(row.corporation),
                ward_area_km2=float(row.ward_area_km2),
                intersecting_h3_cell_count=int(row.intersecting_h3_cell_count),
                unique_viirs_pixel_count=int(row.unique_viirs_pixel_count),
                is_small_ward_sub_viirs_1km=bool(row.is_small_ward_sub_viirs_1km),
                valid_area_coverage_fraction=float(row.valid_area_coverage_fraction),
                completeness_status=str(row.completeness_status),
                day_lst_c=d_val,
                night_lst_c=n_val,
                day_night_diff_c=diff_val,
                day_anomaly_vs_metro_c=d_anom,
                night_anomaly_vs_metro_c=n_anom,
                day_valid_fraction=_clean_float(getattr(row, d_frac_col)),
                night_valid_fraction=_clean_float(getattr(row, n_frac_col)),
                persistent_day_warmth=bool(row.persistent_day_warmth),
                persistent_night_warmth=bool(row.persistent_night_warmth),
                persistent_day_and_night_warmth=bool(row.persistent_day_and_night_warmth),
                small_diurnal_cooling_with_warm_night=bool(row.small_diurnal_cooling_with_warm_night),
            )
        )

    return HistoricalHeatWardScoresResponse(
        season=norm_s,
        season_label=f"Year {norm_y}" if norm_y is not None else SEASON_LABELS[norm_s],
        year=norm_y,
        corporation_filter=corporation,
        ward_count=len(items),
        small_wards_sub_viirs_1km_count=sum(1 for w in items if w.is_small_ward_sub_viirs_1km),
        native_resolution_m=float(manifest["product"]["native_pixel_resolution_m"]),
        wards=items,
    )


def _build_seasonal_profiles(row: pd.Series) -> list[SeasonalHeatProfile]:
    out: list[SeasonalHeatProfile] = []
    for sk in ("winter", "pre_monsoon", "monsoon", "post_monsoon"):
        out.append(
            SeasonalHeatProfile(
                season_key=sk,
                season_label=SEASON_LABELS[sk],
                day_lst_c=_clean_float(row.get(f"day_lst_{sk}_c")),
                night_lst_c=_clean_float(row.get(f"night_lst_{sk}_c")),
                day_night_diff_c=_clean_float(row.get(f"day_night_diff_{sk}_c")),
                paired_day_night_diff_c=_clean_float(row.get(f"paired_diff_{sk}_c")),
                day_valid_fraction=_clean_float(row.get(f"day_valid_frac_{sk}")),
                night_valid_fraction=_clean_float(row.get(f"night_valid_frac_{sk}")),
            )
        )
    return out


def _build_annual_profiles(row: pd.Series) -> list[AnnualHeatProfile]:
    out: list[AnnualHeatProfile] = []
    for yr in VALID_YEARS:
        d = _clean_float(row.get(f"day_lst_{yr}_c"))
        n = _clean_float(row.get(f"night_lst_{yr}_c"))
        out.append(
            AnnualHeatProfile(
                year=yr,
                day_lst_c=d,
                night_lst_c=n,
                day_night_diff_c=round(d - n, 3) if (d is not None and n is not None) else None,
            )
        )
    return out


def get_historical_heat_ward_detail(ward_uid: str) -> HistoricalHeatUnitDetailResponse:
    df = _load_ward_df()
    norm = ward_uid.strip().lower()
    match = df[df["gba_ward_uid"].str.lower() == norm]
    if match.empty:
        raise HistoricalHeatNotFoundError(f"GBA ward '{ward_uid}' not found in VIIRS historical heat dataset.")
    row = match.iloc[0]
    is_small = bool(row["is_small_ward_sub_viirs_1km"])
    area = float(row["ward_area_km2"])
    n_pix = int(row["unique_viirs_pixel_count"])
    warning = (
        f"Small-ward resolution caveat: {row['ward_name']} ({area:.2f} km²) is smaller than a single "
        f"native ~926.6 m VIIRS pixel (~0.86 km²; {n_pix} native pixel(s) sampled). Values reflect spatially "
        "smoothed surrounding surface temperatures, not sub-ward microclimate measurements."
        if is_small
        else None
    )
    return HistoricalHeatUnitDetailResponse(
        geography_scope="gba_ward",
        unit_id=str(row["gba_ward_uid"]),
        unit_name=str(row["ward_name"]),
        corporation=str(row["corporation"]),
        area_km2=area,
        total_composites=int(row["total_composites"]),
        day_obs_count=float(row["day_obs_count_mean"]),
        night_obs_count=float(row["night_obs_count_mean"]),
        paired_obs_count=float(row["paired_obs_count_mean"]),
        day_valid_fraction=_clean_float(row["day_valid_fraction"]),
        night_valid_fraction=_clean_float(row["night_valid_fraction"]),
        day_cloud_masked_fraction=_clean_float(row["day_cloud_masked_fraction"]),
        night_cloud_masked_fraction=_clean_float(row["night_cloud_masked_fraction"]),
        median_day_overpass_local_hr=_clean_float(row["median_day_overpass_local_hr"]),
        median_night_overpass_local_hr=_clean_float(row["median_night_overpass_local_hr"]),
        day_lst_median_c=_clean_float(row["day_lst_median_c"]),
        day_lst_mean_c=_clean_float(row["day_lst_mean_c"]),
        day_lst_iqr_c=_clean_float(row["day_lst_iqr_c"]),
        day_interannual_std_c=_clean_float(row["day_interannual_std_c"]),
        day_anomaly_vs_metro_c=_clean_float(row["day_anomaly_vs_metro_c"]),
        night_lst_median_c=_clean_float(row["night_lst_median_c"]),
        night_lst_mean_c=_clean_float(row["night_lst_mean_c"]),
        night_lst_iqr_c=_clean_float(row["night_lst_iqr_c"]),
        night_interannual_std_c=_clean_float(row["night_interannual_std_c"]),
        night_anomaly_vs_metro_c=_clean_float(row["night_anomaly_vs_metro_c"]),
        day_night_diff_c=_clean_float(row["day_night_diff_c"]),
        paired_day_night_diff_c=_clean_float(row["paired_day_night_diff_c"]),
        persistent_day_warmth=bool(row["persistent_day_warmth"]),
        persistent_night_warmth=bool(row["persistent_night_warmth"]),
        persistent_day_and_night_warmth=bool(row["persistent_day_and_night_warmth"]),
        small_diurnal_cooling_with_warm_night=bool(row["small_diurnal_cooling_with_warm_night"]),
        intersecting_h3_cell_count=int(row["intersecting_h3_cell_count"]),
        unique_viirs_pixel_count=n_pix,
        valid_area_coverage_fraction=float(row["valid_area_coverage_fraction"]),
        completeness_status=str(row["completeness_status"]),
        is_small_ward_sub_viirs_1km=is_small,
        resolution_warning=warning,
        seasonal_profiles=_build_seasonal_profiles(row),
        annual_profiles=_build_annual_profiles(row),
    )


def get_historical_heat_grid_cell_detail(h3_index: str) -> HistoricalHeatUnitDetailResponse:
    df = _load_h3_df()
    norm = h3_index.strip().lower()
    match = df[df["h3_index"].str.lower() == norm]
    if match.empty:
        raise HistoricalHeatNotFoundError(f"H3 r8 cell '{h3_index}' not found in VIIRS historical heat dataset.")
    row = match.iloc[0]
    pix_id = str(row["viirs_pixel_id"])
    return HistoricalHeatUnitDetailResponse(
        geography_scope="h3_r8_cell",
        unit_id=str(row["h3_index"]),
        unit_name=f"H3 r8 {row['h3_index']}",
        area_km2=0.737,
        total_composites=int(row["total_composites"]),
        day_obs_count=float(row["day_obs_count"]),
        night_obs_count=float(row["night_obs_count"]),
        paired_obs_count=float(row["paired_obs_count"]),
        day_valid_fraction=_clean_float(row["day_valid_fraction"]),
        night_valid_fraction=_clean_float(row["night_valid_fraction"]),
        day_cloud_masked_fraction=_clean_float(row["day_cloud_masked_fraction"]),
        night_cloud_masked_fraction=_clean_float(row["night_cloud_masked_fraction"]),
        median_day_overpass_local_hr=_clean_float(row["median_day_overpass_local_hr"]),
        median_night_overpass_local_hr=_clean_float(row["median_night_overpass_local_hr"]),
        day_lst_median_c=_clean_float(row["day_lst_median_c"]),
        day_lst_mean_c=_clean_float(row["day_lst_mean_c"]),
        day_lst_iqr_c=_clean_float(row["day_lst_iqr_c"]),
        day_interannual_std_c=_clean_float(row["day_interannual_std_c"]),
        day_anomaly_vs_metro_c=_clean_float(row["day_anomaly_vs_metro_c"]),
        night_lst_median_c=_clean_float(row["night_lst_median_c"]),
        night_lst_mean_c=_clean_float(row["night_lst_mean_c"]),
        night_lst_iqr_c=_clean_float(row["night_lst_iqr_c"]),
        night_interannual_std_c=_clean_float(row["night_interannual_std_c"]),
        night_anomaly_vs_metro_c=_clean_float(row["night_anomaly_vs_metro_c"]),
        day_night_diff_c=_clean_float(row["day_night_diff_c"]),
        paired_day_night_diff_c=_clean_float(row["paired_day_night_diff_c"]),
        persistent_day_warmth=bool(row["persistent_day_warmth"]),
        persistent_night_warmth=bool(row["persistent_night_warmth"]),
        persistent_day_and_night_warmth=bool(row["persistent_day_and_night_warmth"]),
        small_diurnal_cooling_with_warm_night=bool(row["small_diurnal_cooling_with_warm_night"]),
        unique_viirs_pixel_count=1,
        viirs_pixel_id=pix_id,
        valid_area_coverage_fraction=1.0 if row["day_lst_median_c"] is not None else 0.0,
        completeness_status="complete" if (row["day_lst_median_c"] is not None and row["night_lst_median_c"] is not None) else "unavailable",
        resolution_warning=(
            f"Native VIIRS pixel {pix_id} (~926.6 m, ~0.86 km²) is slightly coarser than an H3 r8 hexagon (~0.74 km²); "
            "neighbouring H3 cells can map to the same native pixel without upsampling."
        ),
        seasonal_profiles=_build_seasonal_profiles(row),
        annual_profiles=_build_annual_profiles(row),
    )


def compare_historical_heat_units(
    scope: Literal["gba_ward", "h3_r8_cell"],
    unit_a_id: str,
    unit_b_id: str,
) -> HistoricalHeatComparisonResponse:
    if scope == "gba_ward":
        ua = get_historical_heat_ward_detail(unit_a_id)
        ub = get_historical_heat_ward_detail(unit_b_id)
        shared_pix = None
        note = (
            f"GBA ward comparison: {ua.unit_name} ({ua.unique_viirs_pixel_count} native ~926.6 m VIIRS pixels) vs. "
            f"{ub.unit_name} ({ub.unique_viirs_pixel_count} native VIIRS pixels). Small wards (<0.86 km²) are smoothed by native ~1 km pixel support."
        )
    else:
        ua = get_historical_heat_grid_cell_detail(unit_a_id)
        ub = get_historical_heat_grid_cell_detail(unit_b_id)
        shared_pix = bool(ua.viirs_pixel_id and ua.viirs_pixel_id == ub.viirs_pixel_id)
        note = (
            f"Shared native VIIRS pixel ({ua.viirs_pixel_id}): both H3 r8 cells fall inside the SAME ~926.6 m pixel and cannot be distinguished thermally."
            if shared_pix
            else f"Distinct native VIIRS pixels: {ua.viirs_pixel_id} vs. {ub.viirs_pixel_id} (~926.6 m native Sinusoidal grid)."
        )

    def _diff(a: float | None, b: float | None) -> float | None:
        return round(a - b, 3) if (a is not None and b is not None) else None

    return HistoricalHeatComparisonResponse(
        scope=scope,
        unit_a=ua,
        unit_b=ub,
        day_lst_diff_a_minus_b_c=_diff(ua.day_lst_median_c, ub.day_lst_median_c),
        night_lst_diff_a_minus_b_c=_diff(ua.night_lst_median_c, ub.night_lst_median_c),
        diurnal_range_diff_a_minus_b_c=_diff(ua.day_night_diff_c, ub.day_night_diff_c),
        shared_viirs_pixel=shared_pix,
        spatial_support_note=note,
    )
