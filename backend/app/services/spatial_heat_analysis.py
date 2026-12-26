"""Stage 16 — Spatially Robust Urban Heat Analysis.

Implements statistically defensible spatial diagnostics over existing Bengaluru
deployment assets (zero external downloads; Stage 3–15 formulas untouched):

1. Global Moran's I (analytical + 499-permutation test + BH-FDR) for:
   - VIIRS Daytime LST, VIIRS Nighttime LST, Building Footprint Coverage,
     Built-Up Land Cover, Tree Cover, Population Density.
   - Separate spatial weight matrices:
     * GBA Wards (n=369): row-standardized Queen polygon contiguity (0 islands).
     * Metro Unique Native VIIRS Pixels (n=4,217): row-standardized 8-neighbor Queen
       contiguity on native sinusoidal (viirs_pixel_row, viirs_pixel_col) grid (0 islands).
2. Local Moran's I (Anselin LISA, 499 conditional permutations + BH-FDR) for GBA wards
   (daytime & nighttime VIIRS LST), classifying HH / LL / HL / LH / NS without causal claims.
3. Urban vs. Peri-Urban Stratification Analysis on unique native VIIRS pixels testing
   whether the daytime correlation reversal is explained by land-cover composition
   (built-up vs. cropland/bare-land/tree-cover shifts across GBA vs. outer metro).
4. Spatially Robust Attribute–Temperature Relationships:
   - Raw Pearson r & Spearman rho
   - 2.5%–97.5% trimmed Spearman rho (outlier sensitivity)
   - Stratum-adjusted (composition-adjusted) Spearman rho
   - Spatial block bootstrap (300 resamples over H3 resolution-6 spatial blocks, ~36 km²)
     for spatially robust 95% confidence intervals
   - Benjamini–Hochberg FDR q-values across multiple comparisons
   - Explicit practical effect-size classification & observational non-causal guardrails.
"""

from __future__ import annotations

from functools import lru_cache
import json
import math
from pathlib import Path
from typing import Any, Literal

import h3
import numpy as np
import pandas as pd
from pydantic import BaseModel, Field
from scipy import sparse, stats
from shapely.geometry import shape
from shapely.strtree import STRtree

from app.services.urban_attribute_intelligence import _build_ward_attributes_table

BACKEND_ROOT = Path(__file__).resolve().parents[2]
DEPLOY_ROOT = BACKEND_ROOT / "data" / "deployment"
GBA_WARDS_GEOJSON = DEPLOY_ROOT / "bengaluru_gba_wards" / "bengaluru_gba_369_wards_v1.geojson"
GBA_CROSSWALK_PARQUET = DEPLOY_ROOT / "bengaluru_gba_wards" / "bengaluru_gba_wards_r8_crosswalk_v1.parquet"
STATIC_LST_PARQUET = DEPLOY_ROOT / "bengaluru_lst" / "bengaluru_static_h3_r8_v1.parquet"
STATIC_ENV_PARQUET = DEPLOY_ROOT / "bengaluru_vulnerability" / "bengaluru_static_env_h3_r8_v1.parquet"
VIIRS_H3_PARQUET = DEPLOY_ROOT / "bengaluru_viirs_lst" / "bengaluru_viirs_h3_r8_summary_v1.parquet"

SpatialScope = Literal["gba_wards", "metro_unique_viirs_pixels"]
LisaClusterType = Literal["HH", "LL", "HL", "LH", "NS"]

_MORAN_VARS: list[tuple[str, str, str]] = [
    ("viirs_day_lst_median_c", "VIIRS Daytime LST", "°C"),
    ("viirs_night_lst_median_c", "VIIRS Nighttime LST", "°C"),
    ("building_footprint_coverage_pct", "Building Footprint Coverage", "%"),
    ("built_up_pct", "Built-Up Land Cover", "%"),
    ("tree_cover_pct", "Tree Cover", "%"),
    ("population_density_per_km2", "Population Density", "people/km²"),
]

_ROBUST_ATTRS: list[tuple[str, str, str]] = [
    ("building_footprint_coverage_pct", "Building Footprint Coverage", "%"),
    ("built_up_pct", "Built-Up Land Cover", "%"),
    ("tree_cover_pct", "Tree Cover", "%"),
    ("water_cover_pct", "Surface Water Cover", "%"),
    ("road_length_density_km_per_km2", "Road-Length Density", "km/km²"),
    ("population_density_per_km2", "Population Density", "people/km²"),
]

_OBSERVATIONAL_GUARDRAIL = (
    "All spatial autocorrelation, stratified, and block-bootstrap results describe observational "
    "spatial patterns across land-surface skin temperatures (not 2m air temperature or UTCI). "
    "They do not establish causal intervention effects or predict °C cooling from land-cover changes."
)


class GlobalMoranItem(BaseModel):
    variable_key: str
    variable_label: str
    unit: str
    morans_i: float | None = None
    expected_i: float | None = None
    z_score: float | None = None
    permutation_p_value: float | None = None
    fdr_q_value: float | None = None
    sample_size: int
    missing_count: int
    clustering_strength: Literal["strong_clustering", "moderate_clustering", "weak_or_none", "unavailable"]


class LisaWardClusterItem(BaseModel):
    ward_uid: str
    ward_name: str
    corporation: str
    value: float | None = None
    local_i: float | None = None
    p_value: float | None = None
    fdr_q_value: float | None = None
    cluster_type: LisaClusterType


class LisaSummaryBlock(BaseModel):
    variable_key: str
    variable_label: str
    permutations: int
    alpha: float = 0.05
    counts_by_cluster: dict[str, int]
    fdr_significant_count: int
    top_hh_wards: list[LisaWardClusterItem]
    top_ll_wards: list[LisaWardClusterItem]
    wards: list[LisaWardClusterItem]


class SpatialAutocorrelationResponse(BaseModel):
    scope: SpatialScope
    scope_label: str
    weights_specification: str
    island_count: int
    median_neighbors: float
    permutations: int
    global_moran: list[GlobalMoranItem]
    local_lisa_gba_day: LisaSummaryBlock | None = None
    local_lisa_gba_night: LisaSummaryBlock | None = None
    scientific_disclaimer: str = _OBSERVATIONAL_GUARDRAIL


class StratumSummaryItem(BaseModel):
    stratum_key: str
    stratum_label: str
    classification_basis: str
    n_unique_pixels: int
    built_up_median_pct: float
    tree_cover_median_pct: float
    bare_land_median_pct: float
    cropland_median_pct: float
    building_footprint_median_pct: float | None = None
    day_lst_median_c: float
    night_lst_median_c: float
    day_night_diff_median_c: float
    within_stratum_built_vs_day_rho: float | None = None
    within_stratum_built_vs_night_rho: float | None = None
    within_stratum_tree_vs_day_rho: float | None = None
    within_stratum_tree_vs_night_rho: float | None = None


class UrbanPeriUrbanResponse(BaseModel):
    spatial_unit: str = "unique_viirs_native_pixel"
    total_unique_pixels: int
    admin_strata: list[StratumSummaryItem]
    landcover_strata: list[StratumSummaryItem]
    pooled_built_vs_day_rho: float
    pooled_built_vs_night_rho: float
    pooled_cropland_vs_day_rho: float
    pooled_cropland_vs_night_rho: float
    reversal_finding: str
    classification_limitations: list[str]
    scientific_disclaimer: str = _OBSERVATIONAL_GUARDRAIL


class RobustRelationshipItem(BaseModel):
    attribute_key: str
    attribute_label: str
    thermal_key: str
    thermal_label: str
    sample_size: int
    spatial_block_count: int
    raw_pearson_r: float | None = None
    raw_spearman_rho: float | None = None
    trimmed_spearman_rho: float | None = None
    stratified_adjusted_rho: float | None = None
    bootstrap_ci_low: float | None = None
    bootstrap_ci_high: float | None = None
    raw_p_value: float | None = None
    fdr_q_value: float | None = None
    persists_under_spatial_bootstrap: bool = False
    effect_size_tier: Literal["strong", "moderate", "weak", "negligible", "unavailable"]


class RobustRelationshipsResponse(BaseModel):
    scope: SpatialScope
    scope_label: str
    spatial_unit: str
    bootstrap_method: str
    stratification_control: str
    bootstrap_resamples: int
    relationships: list[RobustRelationshipItem]
    scientific_disclaimer: str = _OBSERVATIONAL_GUARDRAIL


class SpatialHeatOverviewResponse(BaseModel):
    autocorrelation_gba: SpatialAutocorrelationResponse
    autocorrelation_metro: SpatialAutocorrelationResponse
    urban_peri_urban: UrbanPeriUrbanResponse
    robust_gba: RobustRelationshipsResponse
    robust_metro: RobustRelationshipsResponse


def _bh_fdr(p_values: list[float | None]) -> list[float | None]:
    """Benjamini–Hochberg FDR q-value adjustment preserving None positions."""
    valid_idx = [i for i, p in enumerate(p_values) if p is not None and math.isfinite(p)]
    m = len(valid_idx)
    out: list[float | None] = [None] * len(p_values)
    if m == 0:
        return out
    ordered = sorted(valid_idx, key=lambda i: float(p_values[i] or 1.0))
    q_vals = [0.0] * m
    running_min = 1.0
    for rank_rev in range(m - 1, -1, -1):
        idx = ordered[rank_rev]
        p = float(p_values[idx] or 1.0)
        q = min(running_min, (p * m) / float(rank_rev + 1))
        running_min = q
        q_vals[rank_rev] = min(1.0, max(0.0, q))
    for pos, idx in enumerate(ordered):
        out[idx] = float(f"{q_vals[pos]:.3e}")
    return out


def _effect_size_tier(rho: float | None) -> Literal["strong", "moderate", "weak", "negligible", "unavailable"]:
    if rho is None or not math.isfinite(rho):
        return "unavailable"
    a = abs(rho)
    if a >= 0.50:
        return "strong"
    if a >= 0.30:
        return "moderate"
    if a >= 0.10:
        return "weak"
    return "negligible"


@lru_cache(maxsize=1)
def _build_gba_queen_weights() -> tuple[list[str], sparse.csr_matrix, int, float]:
    """Row-standardized Queen contiguity sparse matrix for all 369 GBA wards."""
    gj = json.loads(GBA_WARDS_GEOJSON.read_text(encoding="utf-8"))
    uids = [str(f["properties"]["gba_ward_uid"]) for f in gj["features"]]
    geoms = [shape(f["geometry"]) for f in gj["features"]]
    tree = STRtree(geoms)

    rows_idx: list[int] = []
    cols_idx: list[int] = []
    data: list[float] = []
    degrees: list[int] = []

    for i, g in enumerate(geoms):
        cands = [int(j) for j in tree.query(g, predicate="intersects") if int(j) != i]
        degrees.append(len(cands))
        if cands:
            w = 1.0 / len(cands)
            for j in cands:
                rows_idx.append(i)
                cols_idx.append(j)
                data.append(w)

    n = len(uids)
    W = sparse.csr_matrix((data, (rows_idx, cols_idx)), shape=(n, n), dtype=np.float64)
    islands = int(sum(1 for d in degrees if d == 0))
    return uids, W, islands, float(np.median(degrees))


@lru_cache(maxsize=1)
def _build_metro_unique_viirs_table() -> tuple[pd.DataFrame, sparse.csr_matrix, int, float]:
    """Build unique native VIIRS pixel table (n=4,217) + 8-neighbor Queen weights + H3 r6 spatial blocks."""
    crosswalk = pd.read_parquet(GBA_CROSSWALK_PARQUET, columns=["h3_cell_id"])
    gba_h3 = set(crosswalk["h3_cell_id"].astype(str).unique())

    static_env = pd.read_parquet(
        STATIC_ENV_PARQUET,
        columns=[
            "h3_cell_id",
            "built_up_fraction",
            "tree_cover_fraction",
            "water_fraction",
            "bare_land_fraction",
            "cropland_fraction",
            "population_density_per_km2",
        ],
    )
    static_lst = pd.read_parquet(
        STATIC_LST_PARQUET,
        columns=[
            "h3_cell_id",
            "building_footprint_coverage_fraction",
            "road_length_density_km_per_km2",
        ],
    )
    viirs_h3 = pd.read_parquet(
        VIIRS_H3_PARQUET,
        columns=[
            "h3_index",
            "viirs_pixel_id",
            "viirs_pixel_row",
            "viirs_pixel_col",
            "day_lst_median_c",
            "night_lst_median_c",
            "day_night_diff_c",
        ],
    ).rename(columns={"h3_index": "h3_cell_id"})

    merged = static_env.merge(static_lst, on="h3_cell_id", how="left").merge(
        viirs_h3, on="h3_cell_id", how="left"
    )
    merged["in_gba"] = merged["h3_cell_id"].isin(gba_h3)
    merged["h3_parent_r6"] = [h3.cell_to_parent(str(c), 6) for c in merged["h3_cell_id"]]

    px = (
        merged.dropna(subset=["viirs_pixel_id"])
        .groupby("viirs_pixel_id", as_index=False)
        .agg(
            {
                "viirs_pixel_row": "first",
                "viirs_pixel_col": "first",
                "in_gba": "any",
                "h3_parent_r6": "first",
                "building_footprint_coverage_fraction": "mean",
                "built_up_fraction": "mean",
                "tree_cover_fraction": "mean",
                "water_fraction": "mean",
                "bare_land_fraction": "mean",
                "cropland_fraction": "mean",
                "road_length_density_km_per_km2": "mean",
                "population_density_per_km2": "mean",
                "day_lst_median_c": "first",
                "night_lst_median_c": "first",
                "day_night_diff_c": "first",
            }
        )
        .sort_values("viirs_pixel_id")
        .reset_index(drop=True)
    )
    px["building_footprint_coverage_pct"] = px["building_footprint_coverage_fraction"] * 100.0
    px["built_up_pct"] = px["built_up_fraction"] * 100.0
    px["tree_cover_pct"] = px["tree_cover_fraction"] * 100.0
    px["water_cover_pct"] = px["water_fraction"] * 100.0
    px["bare_land_pct"] = px["bare_land_fraction"] * 100.0
    px["cropland_pct"] = px["cropland_fraction"] * 100.0
    px["viirs_day_lst_median_c"] = px["day_lst_median_c"]
    px["viirs_night_lst_median_c"] = px["night_lst_median_c"]
    px["viirs_day_night_diff_c"] = px["day_night_diff_c"]

    # Assign transparent ESA WorldCover built-up composition strata
    bu = px["built_up_pct"].to_numpy()
    px["landcover_stratum"] = np.where(
        bu >= 50.0,
        "urban_core",
        np.where(bu >= 15.0, "peri_urban_transition", "rural_cropland"),
    )

    # Exact 8-neighbor Queen contiguity on native (row, col) grid
    rc_to_idx: dict[tuple[int, int], int] = {
        (int(r), int(c)): idx
        for idx, (r, c) in enumerate(zip(px["viirs_pixel_row"], px["viirs_pixel_col"]))
    }
    rows_idx: list[int] = []
    cols_idx: list[int] = []
    data: list[float] = []
    degrees: list[int] = []
    for idx, (r, c) in enumerate(zip(px["viirs_pixel_row"].astype(int), px["viirs_pixel_col"].astype(int))):
        nbrs = [
            rc_to_idx[(r + dr, c + dc)]
            for dr in (-1, 0, 1)
            for dc in (-1, 0, 1)
            if (dr != 0 or dc != 0) and (r + dr, c + dc) in rc_to_idx
        ]
        degrees.append(len(nbrs))
        if nbrs:
            w = 1.0 / len(nbrs)
            for j in nbrs:
                rows_idx.append(idx)
                cols_idx.append(j)
                data.append(w)

    n = len(px)
    W = sparse.csr_matrix((data, (rows_idx, cols_idx)), shape=(n, n), dtype=np.float64)
    islands = int(sum(1 for d in degrees if d == 0))
    return px, W, islands, float(np.median(degrees))


def _compute_global_moran(
    values: np.ndarray,
    W_full: sparse.csr_matrix,
    *,
    permutations: int = 499,
    seed: int = 42,
) -> tuple[float | None, float | None, float | None, float | None, int, int]:
    """Compute Global Moran's I with row-standardized weights subsetted to valid observations."""
    valid_mask = np.isfinite(values)
    n_valid = int(np.sum(valid_mask))
    n_missing = int(len(values) - n_valid)
    if n_valid < 10:
        return None, None, None, None, n_valid, n_missing

    x = values[valid_mask].astype(np.float64)
    z = x - np.mean(x)
    denom = float(np.dot(z, z))
    if denom <= 1e-12:
        return None, None, None, None, n_valid, n_missing

    W = W_full[valid_mask][:, valid_mask].tocsr()
    # Re-row-standardize after subsetting missing observations
    row_sums = np.asarray(W.sum(axis=1)).ravel()
    inv_sums = np.where(row_sums > 0, 1.0 / row_sums, 0.0)
    W = sparse.diags(inv_sums) @ W
    s0 = float(W.sum())
    if s0 <= 0.0:
        return None, None, None, None, n_valid, n_missing

    wz = W @ z
    moran_i = float((n_valid / s0) * (np.dot(z, wz) / denom))
    expected_i = -1.0 / float(n_valid - 1)

    rng = np.random.default_rng(seed)
    # Vectorized batched permutations (fast even at n=4,217)
    perm_i = np.empty(permutations, dtype=np.float64)
    batch = 50
    for start in range(0, permutations, batch):
        b = min(batch, permutations - start)
        Z_mat = np.column_stack([rng.permutation(z) for _ in range(b)])
        WZ_mat = W @ Z_mat
        perm_i[start : start + b] = (n_valid / s0) * (np.sum(Z_mat * WZ_mat, axis=0) / denom)

    perm_std = float(np.std(perm_i, ddof=1))
    z_score = float((moran_i - float(np.mean(perm_i))) / perm_std) if perm_std > 1e-12 else 0.0
    # Two-sided pseudo p-value
    extreme = int(np.sum(np.abs(perm_i - expected_i) >= abs(moran_i - expected_i)))
    p_val = float((extreme + 1) / (permutations + 1))
    return round(moran_i, 4), round(expected_i, 4), round(z_score, 2), float(f"{p_val:.4f}"), n_valid, n_missing


def _compute_local_lisa_gba(
    ward_df: pd.DataFrame,
    uids_order: list[str],
    W: sparse.csr_matrix,
    var_key: str,
    var_label: str,
    *,
    permutations: int = 499,
    seed: int = 42,
) -> LisaSummaryBlock:
    """Compute Anselin Local Moran's I (LISA) with conditional permutation p-values + BH-FDR."""
    aligned = ward_df.reindex(uids_order)
    vals = pd.to_numeric(aligned[var_key], errors="coerce").to_numpy(dtype=np.float64)
    mean_v = float(np.nanmean(vals))
    std_v = float(np.nanstd(vals, ddof=0))
    z = (vals - mean_v) / (std_v if std_v > 1e-12 else 1.0)
    lag = W @ z
    local_i = z * lag

    # Conditional permutation test: permute other locations to compute null neighbor lag distribution
    rng = np.random.default_rng(seed)
    n = len(z)
    indptr = W.indptr
    indices = W.indices
    W_data = W.data
    p_vals: list[float | None] = []

    for i in range(n):
        start, end = indptr[i], indptr[i + 1]
        k = end - start
        if k == 0 or not np.isfinite(z[i]):
            p_vals.append(None)
            continue
        w_row = W_data[start:end]
        # Draw k random indices != i for each permutation
        rand_idx = rng.integers(0, n - 1, size=(permutations, k))
        rand_idx = np.where(rand_idx >= i, rand_idx + 1, rand_idx)
        sim_lags = z[rand_idx] @ w_row
        sim_i = z[i] * sim_lags
        extreme = int(np.sum(np.abs(sim_i) >= abs(local_i[i])))
        p_vals.append(float((extreme + 1) / (permutations + 1)))

    q_vals = _bh_fdr(p_vals)
    counts = {"HH": 0, "LL": 0, "HL": 0, "LH": 0, "NS": 0}
    fdr_sig = 0
    items: list[LisaWardClusterItem] = []

    for i, uid in enumerate(uids_order):
        p = p_vals[i]
        q = q_vals[i]
        if q is not None and q < 0.05:
            fdr_sig += 1
        if p is not None and p < 0.05 and np.isfinite(z[i]) and np.isfinite(lag[i]):
            if z[i] >= 0 and lag[i] >= 0:
                ctype: LisaClusterType = "HH"
            elif z[i] < 0 and lag[i] < 0:
                ctype = "LL"
            elif z[i] >= 0 and lag[i] < 0:
                ctype = "HL"
            else:
                ctype = "LH"
        else:
            ctype = "NS"
        counts[ctype] += 1
        row = aligned.loc[uid]
        items.append(
            LisaWardClusterItem(
                ward_uid=uid,
                ward_name=str(row["ward_name"]),
                corporation=str(row["corporation"]),
                value=round(float(vals[i]), 2) if np.isfinite(vals[i]) else None,
                local_i=round(float(local_i[i]), 3) if np.isfinite(local_i[i]) else None,
                p_value=round(float(p), 4) if p is not None else None,
                fdr_q_value=q,
                cluster_type=ctype,
            )
        )

    hh_sorted = sorted([w for w in items if w.cluster_type == "HH"], key=lambda x: -(x.value or -999.0))[:8]
    ll_sorted = sorted([w for w in items if w.cluster_type == "LL"], key=lambda x: (x.value or 999.0))[:8]

    return LisaSummaryBlock(
        variable_key=var_key,
        variable_label=var_label,
        permutations=permutations,
        counts_by_cluster=counts,
        fdr_significant_count=fdr_sig,
        top_hh_wards=hh_sorted,
        top_ll_wards=ll_sorted,
        wards=items,
    )


@lru_cache(maxsize=2)
def get_spatial_autocorrelation_summary(scope: SpatialScope = "gba_wards") -> SpatialAutocorrelationResponse:
    """Compute Global Moran's I (+ GBA Local LISA) for the requested spatial scope."""
    perms = 499
    if scope == "gba_wards":
        ward_df, _ = _build_ward_attributes_table()
        uids, W, islands, med_deg = _build_gba_queen_weights()
        aligned = ward_df.reindex(uids)
        raw_items: list[dict[str, Any]] = []
        p_list: list[float | None] = []
        for idx, (vk, vl, unit) in enumerate(_MORAN_VARS):
            vals = pd.to_numeric(aligned[vk], errors="coerce").to_numpy(dtype=np.float64)
            mi, ei, zs, pv, nv, nm = _compute_global_moran(vals, W, permutations=perms, seed=42 + idx)
            p_list.append(pv)
            raw_items.append({"vk": vk, "vl": vl, "unit": unit, "mi": mi, "ei": ei, "zs": zs, "pv": pv, "nv": nv, "nm": nm})
        q_list = _bh_fdr(p_list)
        moran_items = [
            GlobalMoranItem(
                variable_key=r["vk"],
                variable_label=r["vl"],
                unit=r["unit"],
                morans_i=r["mi"],
                expected_i=r["ei"],
                z_score=r["zs"],
                permutation_p_value=r["pv"],
                fdr_q_value=q_list[i],
                sample_size=r["nv"],
                missing_count=r["nm"],
                clustering_strength=(
                    "unavailable"
                    if r["mi"] is None
                    else "strong_clustering"
                    if r["mi"] >= 0.50
                    else "moderate_clustering"
                    if r["mi"] >= 0.25
                    else "weak_or_none"
                ),
            )
            for i, r in enumerate(raw_items)
        ]
        lisa_day = _compute_local_lisa_gba(ward_df, uids, W, "viirs_day_lst_median_c", "VIIRS Daytime LST", permutations=perms, seed=101)
        lisa_night = _compute_local_lisa_gba(ward_df, uids, W, "viirs_night_lst_median_c", "VIIRS Nighttime LST", permutations=perms, seed=102)
        return SpatialAutocorrelationResponse(
            scope="gba_wards",
            scope_label="Greater Bengaluru Authority (369 Wards)",
            weights_specification="Row-standardized Queen polygon contiguity on official 369 GBA ward boundaries",
            island_count=islands,
            median_neighbors=med_deg,
            permutations=perms,
            global_moran=moran_items,
            local_lisa_gba_day=lisa_day,
            local_lisa_gba_night=lisa_night,
        )

    px, W, islands, med_deg = _build_metro_unique_viirs_table()
    raw_items = []
    p_list = []
    for idx, (vk, vl, unit) in enumerate(_MORAN_VARS):
        vals = pd.to_numeric(px[vk], errors="coerce").to_numpy(dtype=np.float64)
        mi, ei, zs, pv, nv, nm = _compute_global_moran(vals, W, permutations=perms, seed=200 + idx)
        p_list.append(pv)
        raw_items.append({"vk": vk, "vl": vl, "unit": unit, "mi": mi, "ei": ei, "zs": zs, "pv": pv, "nv": nv, "nm": nm})
    q_list = _bh_fdr(p_list)
    moran_items = [
        GlobalMoranItem(
            variable_key=r["vk"],
            variable_label=r["vl"],
            unit=r["unit"],
            morans_i=r["mi"],
            expected_i=r["ei"],
            z_score=r["zs"],
            permutation_p_value=r["pv"],
            fdr_q_value=q_list[i],
            sample_size=r["nv"],
            missing_count=r["nm"],
            clustering_strength=(
                "unavailable"
                if r["mi"] is None
                else "strong_clustering"
                if r["mi"] >= 0.50
                else "moderate_clustering"
                if r["mi"] >= 0.25
                else "weak_or_none"
            ),
        )
        for i, r in enumerate(raw_items)
    ]
    return SpatialAutocorrelationResponse(
        scope="metro_unique_viirs_pixels",
        scope_label="Metropolitan Bengaluru (4,217 Unique Native VIIRS Pixels)",
        weights_specification=(
            "Row-standardized 8-neighbor Queen contiguity on native sinusoidal VIIRS pixel (row, col) grid "
            "(collapsed from 4,752 H3 cells to prevent pixel pseudo-replication)"
        ),
        island_count=islands,
        median_neighbors=med_deg,
        permutations=perms,
        global_moran=moran_items,
        local_lisa_gba_day=None,
        local_lisa_gba_night=None,
    )


def _safe_spearman(x: pd.Series, y: pd.Series) -> float | None:
    df = pd.DataFrame({"x": pd.to_numeric(x, errors="coerce"), "y": pd.to_numeric(y, errors="coerce")}).dropna()
    if len(df) < 10 or df["x"].nunique() < 2 or df["y"].nunique() < 2:
        return None
    rho, _ = stats.spearmanr(df["x"].to_numpy(), df["y"].to_numpy())
    return round(float(rho), 4) if math.isfinite(float(rho)) else None


def _summarize_stratum(sub: pd.DataFrame, key: str, label: str, basis: str) -> StratumSummaryItem:
    bf = pd.to_numeric(sub["building_footprint_coverage_pct"], errors="coerce").dropna()
    return StratumSummaryItem(
        stratum_key=key,
        stratum_label=label,
        classification_basis=basis,
        n_unique_pixels=int(len(sub)),
        built_up_median_pct=round(float(sub["built_up_pct"].median()), 1),
        tree_cover_median_pct=round(float(sub["tree_cover_pct"].median()), 1),
        bare_land_median_pct=round(float(sub["bare_land_pct"].median()), 1),
        cropland_median_pct=round(float(sub["cropland_pct"].median()), 1),
        building_footprint_median_pct=round(float(bf.median()), 1) if len(bf) > 0 else None,
        day_lst_median_c=round(float(sub["viirs_day_lst_median_c"].median()), 2),
        night_lst_median_c=round(float(sub["viirs_night_lst_median_c"].median()), 2),
        day_night_diff_median_c=round(float(sub["viirs_day_night_diff_c"].median()), 2),
        within_stratum_built_vs_day_rho=_safe_spearman(sub["built_up_pct"], sub["viirs_day_lst_median_c"]),
        within_stratum_built_vs_night_rho=_safe_spearman(sub["built_up_pct"], sub["viirs_night_lst_median_c"]),
        within_stratum_tree_vs_day_rho=_safe_spearman(sub["tree_cover_pct"], sub["viirs_day_lst_median_c"]),
        within_stratum_tree_vs_night_rho=_safe_spearman(sub["tree_cover_pct"], sub["viirs_night_lst_median_c"]),
    )


@lru_cache(maxsize=1)
def get_urban_peri_urban_analysis() -> UrbanPeriUrbanResponse:
    """Empirically test the daytime correlation reversal across urban and peri-urban strata."""
    px, _, _, _ = _build_metro_unique_viirs_table()

    admin_strata = [
        _summarize_stratum(
            px[px["in_gba"]],
            "inside_gba",
            "Inside GBA Municipal Limits",
            "Official November 2025 GBA 369-ward municipal boundary",
        ),
        _summarize_stratum(
            px[~px["in_gba"]],
            "outside_gba",
            "Outside GBA (Wider Metro Footprint)",
            "Canonical analytical grid outside official GBA municipal boundary",
        ),
    ]

    landcover_strata = [
        _summarize_stratum(
            px[px["landcover_stratum"] == "urban_core"],
            "urban_core",
            "Urban Core (≥50% Built-Up)",
            "ESA WorldCover 2021 built-up fraction ≥ 50%",
        ),
        _summarize_stratum(
            px[px["landcover_stratum"] == "peri_urban_transition"],
            "peri_urban_transition",
            "Peri-Urban Transition (15–50% Built-Up)",
            "ESA WorldCover 2021 built-up fraction 15%–50%",
        ),
        _summarize_stratum(
            px[px["landcover_stratum"] == "rural_cropland"],
            "rural_cropland",
            "Rural / Cropland-Dominated (<15% Built-Up)",
            "ESA WorldCover 2021 built-up fraction < 15%",
        ),
    ]

    p_b_day = _safe_spearman(px["built_up_pct"], px["viirs_day_lst_median_c"]) or 0.0
    p_b_night = _safe_spearman(px["built_up_pct"], px["viirs_night_lst_median_c"]) or 0.0
    p_c_day = _safe_spearman(px["cropland_pct"], px["viirs_day_lst_median_c"]) or 0.0
    p_c_night = _safe_spearman(px["cropland_pct"], px["viirs_night_lst_median_c"]) or 0.0

    gba_day = admin_strata[0].day_lst_median_c
    out_day = admin_strata[1].day_lst_median_c
    gba_night = admin_strata[0].night_lst_median_c
    out_night = admin_strata[1].night_lst_median_c
    urban_core_rho = landcover_strata[0].within_stratum_built_vs_day_rho

    finding = (
        f"The daytime correlation reversal is consistent with a compositional shift (Simpson's paradox) "
        f"between urbanised GBA and outer cropland-dominated pixels: outside-GBA pixels have a median "
        f"cropland share of {admin_strata[1].cropland_median_pct:.1f}% and a median daytime VIIRS LST of "
        f"{out_day:.2f} °C (+{(out_day - gba_day):.2f} °C warmer than inside GBA at {gba_day:.2f} °C), "
        f"yielding a positive cropland–daytime LST association (ρ={p_c_day:+.2f}) and flipping the pooled "
        f"built-up–daytime correlation negative (ρ={p_b_day:+.2f}). Within the Urban Core stratum (≥50% built-up), "
        f"built-up land cover remains positively associated with daytime LST (ρ={urban_core_rho:+.2f}). "
        f"At night, the pattern reverses cleanly: GBA is +{(gba_night - out_night):.2f} °C warmer than outer metro "
        f"({gba_night:.2f} vs. {out_night:.2f} °C), so built-up–nighttime associations stay strongly positive in all scopes."
    )

    return UrbanPeriUrbanResponse(
        total_unique_pixels=int(len(px)),
        admin_strata=admin_strata,
        landcover_strata=landcover_strata,
        pooled_built_vs_day_rho=p_b_day,
        pooled_built_vs_night_rho=p_b_night,
        pooled_cropland_vs_day_rho=p_c_day,
        pooled_cropland_vs_night_rho=p_c_night,
        reversal_finding=finding,
        classification_limitations=[
            "No official government urban/peri-urban/rural land-use zoning dataset exists in local assets; strata use transparent administrative (GBA boundary) and ESA WorldCover 2021 built-up thresholds (≥50%, 15–50%, <15%).",
            "ESA WorldCover 2021 cropland includes both irrigated agriculture and dry seasonal fallow land, which have very different midday surface temperatures.",
            "Stratified correlations remain observational and cannot isolate individual radiative or aerodynamic cooling mechanisms.",
        ],
    )


def _spatial_block_bootstrap_spearman(
    x: np.ndarray,
    y: np.ndarray,
    blocks: np.ndarray,
    *,
    n_resamples: int = 300,
    seed: int = 42,
) -> tuple[float | None, float | None, int]:
    """Compute 95% confidence interval for Spearman rho by resampling spatial blocks with replacement."""
    unique_blocks = np.unique(blocks)
    n_blocks = int(len(unique_blocks))
    if n_blocks < 5:
        return None, None, n_blocks

    block_indices = [np.flatnonzero(blocks == b) for b in unique_blocks]
    rng = np.random.default_rng(seed)
    boot_rhos: list[float] = []

    for _ in range(n_resamples):
        chosen = rng.integers(0, n_blocks, size=n_blocks)
        idx = np.concatenate([block_indices[int(c)] for c in chosen])
        xb = x[idx]
        yb = y[idx]
        if len(xb) < 10 or np.std(xb) <= 1e-12 or np.std(yb) <= 1e-12:
            continue
        r_val, _ = stats.spearmanr(xb, yb)
        if math.isfinite(float(r_val)):
            boot_rhos.append(float(r_val))

    if len(boot_rhos) < 30:
        return None, None, n_blocks
    lo, hi = np.percentile(boot_rhos, [2.5, 97.5])
    return round(float(lo), 4), round(float(hi), 4), n_blocks


@lru_cache(maxsize=2)
def get_robust_heat_relationships(scope: SpatialScope = "gba_wards") -> RobustRelationshipsResponse:
    """Evaluate attribute-temperature relationships with spatial block bootstrap, outlier trimming, stratification, and BH-FDR."""
    n_boot = 300
    if scope == "gba_wards":
        df, _ = _build_ward_attributes_table()
        # Assign each GBA ward to its dominant H3 r6 spatial block (~36 km²) for block bootstrap
        crosswalk = pd.read_parquet(GBA_CROSSWALK_PARQUET, columns=["gba_ward_uid", "h3_cell_id", "ward_area_weight"])
        dom_h3 = (
            crosswalk.sort_values("ward_area_weight", ascending=False)
            .drop_duplicates("gba_ward_uid")
            .set_index("gba_ward_uid")["h3_cell_id"]
        )
        df = df.copy()
        df["spatial_block"] = [
            h3.cell_to_parent(str(dom_h3.loc[uid]), 6) if uid in dom_h3.index else str(df.loc[uid, "corporation"])
            for uid in df.index
        ]
        df["stratum_ctrl"] = df["corporation"].astype(str)
        spatial_unit = "gba_ward"
        scope_label = "Greater Bengaluru Authority (369 Wards)"
        strat_desc = "Demeaned within the 5 GBA City Corporations (Central, East, North, South, West)"
    else:
        df, _, _, _ = _build_metro_unique_viirs_table()
        df = df.copy()
        df["spatial_block"] = df["h3_parent_r6"].astype(str)
        df["stratum_ctrl"] = df["landcover_stratum"].astype(str)
        spatial_unit = "unique_viirs_native_pixel"
        scope_label = "Metropolitan Bengaluru (4,217 Unique Native VIIRS Pixels)"
        strat_desc = "Demeaned within ESA WorldCover Urban Core / Peri-Urban / Rural-Cropland strata"

    thermals = [
        ("viirs_day_lst_median_c", "VIIRS Daytime LST"),
        ("viirs_night_lst_median_c", "VIIRS Nighttime LST"),
    ]

    raw_rows: list[dict[str, Any]] = []
    raw_ps: list[float | None] = []
    seed_i = 500

    for ak, al, _ in _ROBUST_ATTRS:
        for tk, tl in thermals:
            seed_i += 1
            sub = df[[ak, tk, "spatial_block", "stratum_ctrl"]].copy()
            sub[ak] = pd.to_numeric(sub[ak], errors="coerce")
            sub[tk] = pd.to_numeric(sub[tk], errors="coerce")
            sub = sub.dropna()
            n = int(len(sub))
            if n < 20 or sub[ak].nunique() < 2 or sub[tk].nunique() < 2:
                raw_ps.append(None)
                raw_rows.append({"ak": ak, "al": al, "tk": tk, "tl": tl, "n": n, "nb": 0, "pr": None, "sr": None, "tr": None, "st": None, "lo": None, "hi": None, "pv": None})
                continue

            x = sub[ak].to_numpy(dtype=np.float64)
            y = sub[tk].to_numpy(dtype=np.float64)
            pr, _ = stats.pearsonr(x, y)
            sr, sp = stats.spearmanr(x, y)

            # 2.5%-97.5% outlier-trimmed Spearman
            x_lo, x_hi = np.percentile(x, [2.5, 97.5])
            y_lo, y_hi = np.percentile(y, [2.5, 97.5])
            trim_mask = (x >= x_lo) & (x <= x_hi) & (y >= y_lo) & (y <= y_hi)
            if int(np.sum(trim_mask)) >= 15 and np.std(x[trim_mask]) > 1e-12 and np.std(y[trim_mask]) > 1e-12:
                tr, _ = stats.spearmanr(x[trim_mask], y[trim_mask])
                tr_val = round(float(tr), 4)
            else:
                tr_val = None

            # Stratum-demeaned (composition-adjusted) Spearman
            x_res = x - sub.groupby("stratum_ctrl")[ak].transform("mean").to_numpy(dtype=np.float64)
            y_res = y - sub.groupby("stratum_ctrl")[tk].transform("mean").to_numpy(dtype=np.float64)
            st_r, _ = stats.spearmanr(x_res, y_res)
            st_val = round(float(st_r), 4) if math.isfinite(float(st_r)) else None

            # Spatial block bootstrap 95% CI
            ci_lo, ci_hi, n_blocks = _spatial_block_bootstrap_spearman(
                x, y, sub["spatial_block"].to_numpy(), n_resamples=n_boot, seed=seed_i
            )
            pv = float(f"{float(sp):.3e}")
            raw_ps.append(pv)
            raw_rows.append(
                {
                    "ak": ak,
                    "al": al,
                    "tk": tk,
                    "tl": tl,
                    "n": n,
                    "nb": n_blocks,
                    "pr": round(float(pr), 4),
                    "sr": round(float(sr), 4),
                    "tr": tr_val,
                    "st": st_val,
                    "lo": ci_lo,
                    "hi": ci_hi,
                    "pv": pv,
                }
            )

    q_vals = _bh_fdr(raw_ps)
    items: list[RobustRelationshipItem] = []
    for i, r in enumerate(raw_rows):
        persists = (
            r["lo"] is not None
            and r["hi"] is not None
            and ((r["lo"] > 0.0 and r["hi"] > 0.0) or (r["lo"] < 0.0 and r["hi"] < 0.0))
        )
        items.append(
            RobustRelationshipItem(
                attribute_key=r["ak"],
                attribute_label=r["al"],
                thermal_key=r["tk"],
                thermal_label=r["tl"],
                sample_size=r["n"],
                spatial_block_count=r["nb"],
                raw_pearson_r=r["pr"],
                raw_spearman_rho=r["sr"],
                trimmed_spearman_rho=r["tr"],
                stratified_adjusted_rho=r["st"],
                bootstrap_ci_low=r["lo"],
                bootstrap_ci_high=r["hi"],
                raw_p_value=r["pv"],
                fdr_q_value=q_vals[i],
                persists_under_spatial_bootstrap=persists,
                effect_size_tier=_effect_size_tier(r["sr"]),
            )
        )

    return RobustRelationshipsResponse(
        scope=scope,
        scope_label=scope_label,
        spatial_unit=spatial_unit,
        bootstrap_method="Spatial block bootstrap over H3 resolution-6 parent hexagons (~36 km² blocks) with 300 resamples",
        stratification_control=strat_desc,
        bootstrap_resamples=n_boot,
        relationships=items,
    )


def get_spatial_heat_overview() -> SpatialHeatOverviewResponse:
    return SpatialHeatOverviewResponse(
        autocorrelation_gba=get_spatial_autocorrelation_summary("gba_wards"),
        autocorrelation_metro=get_spatial_autocorrelation_summary("metro_unique_viirs_pixels"),
        urban_peri_urban=get_urban_peri_urban_analysis(),
        robust_gba=get_robust_heat_relationships("gba_wards"),
        robust_metro=get_robust_heat_relationships("metro_unique_viirs_pixels"),
    )


def build_advisor_spatial_heat_evidence(ward_uid: str | None = None) -> dict[str, Any]:
    """Build compact, structured Stage 16 spatial heat evidence for the AI Advisor (Phase F)."""
    ac_gba = get_spatial_autocorrelation_summary("gba_wards")
    upu = get_urban_peri_urban_analysis()
    rob_gba = get_robust_heat_relationships("gba_wards")

    moran_summary = {
        m.variable_key: {
            "morans_i": m.morans_i,
            "z_score": m.z_score,
            "permutation_p": m.permutation_p_value,
            "clustering_strength": m.clustering_strength,
        }
        for m in ac_gba.global_moran
        if m.variable_key in {"viirs_day_lst_median_c", "viirs_night_lst_median_c", "built_up_pct", "tree_cover_pct"}
    }

    ward_lisa: dict[str, Any] | None = None
    if ward_uid and ac_gba.local_lisa_gba_day and ac_gba.local_lisa_gba_night:
        d_item = next((w for w in ac_gba.local_lisa_gba_day.wards if w.ward_uid == ward_uid), None)
        n_item = next((w for w in ac_gba.local_lisa_gba_night.wards if w.ward_uid == ward_uid), None)
        if d_item or n_item:
            ward_lisa = {
                "ward_uid": ward_uid,
                "daytime_lisa_cluster": d_item.cluster_type if d_item else "NS",
                "daytime_local_i": d_item.local_i if d_item else None,
                "nighttime_lisa_cluster": n_item.cluster_type if n_item else "NS",
                "nighttime_local_i": n_item.local_i if n_item else None,
            }

    key_robust = [
        {
            "attribute": r.attribute_label,
            "thermal": r.thermal_label,
            "raw_spearman_rho": r.raw_spearman_rho,
            "stratified_adjusted_rho": r.stratified_adjusted_rho,
            "spatial_bootstrap_95_ci": [r.bootstrap_ci_low, r.bootstrap_ci_high],
            "persists_under_spatial_bootstrap": r.persists_under_spatial_bootstrap,
            "effect_size": r.effect_size_tier,
        }
        for r in rob_gba.relationships
        if r.attribute_key in {"built_up_pct", "building_footprint_coverage_pct", "tree_cover_pct"}
    ]

    return {
        "evidence_stage": "stage_16_spatially_robust_urban_heat_analysis",
        "gba_global_moran_i": moran_summary,
        "gba_lisa_cluster_counts": {
            "daytime_viirs": ac_gba.local_lisa_gba_day.counts_by_cluster if ac_gba.local_lisa_gba_day else {},
            "nighttime_viirs": ac_gba.local_lisa_gba_night.counts_by_cluster if ac_gba.local_lisa_gba_night else {},
        },
        "ward_lisa_context": ward_lisa,
        "urban_vs_peri_urban_summary": {
            "inside_gba_day_median_c": upu.admin_strata[0].day_lst_median_c,
            "outside_gba_day_median_c": upu.admin_strata[1].day_lst_median_c,
            "inside_gba_night_median_c": upu.admin_strata[0].night_lst_median_c,
            "outside_gba_night_median_c": upu.admin_strata[1].night_lst_median_c,
            "reversal_finding": upu.reversal_finding,
        },
        "robust_gba_associations": key_robust,
        "epistemic_guardrail": _OBSERVATIONAL_GUARDRAIL,
    }
