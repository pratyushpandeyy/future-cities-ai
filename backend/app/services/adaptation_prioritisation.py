"""Stage 7 — Bengaluru GBA 369-Ward Adaptation Prioritisation Engine.

Computes an explainable, scenario-aware Adaptation Priority Index (API) across all
369 Greater Bengaluru Authority (GBA) wards and 5 city corporations from four
non-overlapping 0–100 dimensions:

  1. Heat Hazard (H): CMIP6 scenario-aware macro heat hazard (2.5 arc-min / ~4.5 km).
  2. Population Exposure (E): WorldPop 2020 baseline exposure index (0–100).
  3. Heat Sensitivity (S): ESA WorldCover 2021 10m surface heat sensitivity proxy (0–100).
  4. Adaptive Capacity Deficit (A): 0.50 * (100 - Green & Blue Cooling) +
     0.50 * (100 - Street & Amenity Accessibility).

Baseline formula: API = 0.25*H + 0.25*E + 0.25*S + 0.25*A.

Scientific integrity guarantees:
- NEVER uses Composite Thermal Vulnerability as an input (avoids double counting).
- NEVER fabricates a current/baseline air-temperature hazard from future CMIP6 or Track B ΔLST.
- NEVER silently turns missing values into 0.0 or assigns "Low" priority to unavailable wards.
- Uses total ward area as coverage denominator via Stage 6C area-weighted ward metrics.
- Distinguishes data completeness from Monte Carlo ranking robustness and climate-scenario sensitivity.
- Loads persisted 5,000-run Monte Carlo & 4-SSP sensitivity outputs from a checksum-verified
  deployment asset (never executes 5,000 simulations on user HTTP requests).
"""

from __future__ import annotations

from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
import time
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, Field

from app.services.climate_data.ssp_resolution import UnsupportedScenarioError
from app.services.single_flight import SingleFlightCache
from app.services.urban_ward_aggregation import (
    EXPECTED_CORPORATIONS,
    EXPECTED_WARD_COUNT,
    SMALL_WARD_RESOLUTION_WARNING,
    CompletenessStatus,
    UrbanWardGridScoreItem,
    WardNotFoundError,
    get_urban_ward_detail,
    get_urban_ward_grid_scores,
    list_urban_ward_corporations,
)

METHODOLOGY_VERSION = "gba_adaptation_priority_v1.0"
BACKEND_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SENSITIVITY_DIR = (
    BACKEND_ROOT / "data" / "deployment" / "bengaluru_adaptation_priority"
)
SENSITIVITY_ASSET_FILENAME = "bengaluru_gba_adaptation_sensitivity_v1.json"
SENSITIVITY_MANIFEST_FILENAME = "manifest.json"

PriorityCategory = Literal["Very High", "High", "Moderate", "Low", "Unavailable"]
RankingRobustnessLevel = Literal["high", "moderate", "sensitive", "unavailable"]

# Fixed, transparent priority thresholds (0-100 continuous scale)
PRIORITY_THRESHOLDS: dict[str, float] = {
    "Very High": 70.0,
    "High": 55.0,
    "Moderate": 40.0,
    "Low": 0.0,
}

# Level 1 predefined weighting scenarios (sum to 1.00 each)
PREDEFINED_WEIGHT_SCENARIOS: dict[str, dict[str, Any]] = {
    "equal_baseline": {
        "label": "Equal baseline",
        "description": "Equal 25% weights across Hazard, Exposure, Sensitivity, and Adaptive Capacity Deficit.",
        "weights": {"H": 0.25, "E": 0.25, "S": 0.25, "A": 0.25},
    },
    "heat_focused": {
        "label": "Heat-focused",
        "description": "Emphasizes CMIP6 macro heat hazard (40%) with 20% on each remaining dimension.",
        "weights": {"H": 0.40, "E": 0.20, "S": 0.20, "A": 0.20},
    },
    "population_focused": {
        "label": "Population-focused",
        "description": "Emphasizes baseline WorldPop population exposure (40%) with 20% on each remaining dimension.",
        "weights": {"H": 0.20, "E": 0.40, "S": 0.20, "A": 0.20},
    },
    "sensitivity_focused": {
        "label": "Sensitivity-focused",
        "description": "Emphasizes ESA WorldCover surface heat sensitivity (40%) with 20% on each remaining dimension.",
        "weights": {"H": 0.20, "E": 0.20, "S": 0.40, "A": 0.20},
    },
    "capacity_focused": {
        "label": "Capacity-focused",
        "description": "Emphasizes green cooling and walking-network accessibility deficit (40%).",
        "weights": {"H": 0.20, "E": 0.20, "S": 0.20, "A": 0.40},
    },
    "future_risk_focused": {
        "label": "Future-risk-focused",
        "description": "Emphasizes CMIP6 heat hazard (40%) and population exposure (30%), with 15% each on sensitivity and capacity deficit.",
        "weights": {"H": 0.40, "E": 0.30, "S": 0.15, "A": 0.15},
    },
}

DEFAULT_WEIGHTS = PREDEFINED_WEIGHT_SCENARIOS["equal_baseline"]["weights"]
MIN_DIMENSIONS_FOR_PARTIAL_SCORE = 3
SUPPORTED_SSPS = frozenset({"ssp126", "ssp245", "ssp370", "ssp585"})


def _validate_ssp(scenario: str) -> str:
    norm = (scenario or "ssp245").strip().lower()
    if norm not in SUPPORTED_SSPS:
        raise UnsupportedScenarioError(
            f"Unsupported CMIP6 SSP scenario '{scenario}'. Supported: {sorted(SUPPORTED_SSPS)}."
        )
    return norm


# ---------------------------------------------------------------------------
# Pydantic Schemas
# ---------------------------------------------------------------------------


class DimensionScoreDetail(BaseModel):
    dimension_key: Literal["H", "E", "S", "A"]
    label: str
    value: float | None = None
    unit: str = "0-100 index"
    direction: str = "higher_means_higher_priority"
    baseline_weight: float
    effective_weight: float | None = None
    weighted_contribution: float | None = None
    valid_area_coverage_fraction: float = Field(ge=0.0, le=1.0)
    completeness_status: CompletenessStatus
    contributing_cell_count: int | None = None
    missing_cell_count: int | None = None
    missing_subcomponents: list[str] = Field(default_factory=list)
    source_summary: str


class WardAdaptiveCapacityBreakdown(BaseModel):
    adaptive_capacity_deficit: float | None = None
    green_cooling_score: float | None = None
    green_cooling_deficit: float | None = None
    network_accessibility_score: float | None = None
    network_accessibility_deficit: float | None = None
    completeness_status: CompletenessStatus
    missing_subcomponents: list[str] = Field(default_factory=list)
    formula: str = (
        "0.50 * (100 - green_cooling) + 0.50 * (100 - network_accessibility); "
        "when one sub-component is unavailable, uses available sub-component with partial status"
    )


class WardMonteCarloSummary(BaseModel):
    n_simulations: int
    seed: int
    distribution: str = "Dirichlet(1, 1, 1, 1)"
    median_rank: float | None = None
    p10_rank: float | None = None
    p90_rank: float | None = None
    best_rank: int | None = None
    worst_rank: int | None = None
    rank_interval_width: float | None = None
    top20_frequency: float | None = None
    category_frequencies: dict[str, float] = Field(default_factory=dict)
    constrained_median_rank: float | None = None
    constrained_p10_rank: float | None = None
    constrained_p90_rank: float | None = None
    constrained_top20_frequency: float | None = None
    ranking_robustness: RankingRobustnessLevel = "unavailable"
    note: str = (
        "Uniform Dirichlet(1,1,1,1) explores the mathematical weight simplex and does not "
        "imply all weight combinations are equally credible for municipal policy."
    )


class WeightingScenarioWardResult(BaseModel):
    scenario_key: str
    label: str
    weights: dict[str, float]
    score: float | None = None
    rank: int | None = None
    rank_delta_vs_baseline: int | None = None
    priority_category: PriorityCategory


class ClimateScenarioWardSensitivity(BaseModel):
    ssp: str
    ssp_label: str
    score: float | None = None
    rank: int | None = None
    priority_category: PriorityCategory
    heat_hazard_score: float | None = None
    cmip6_tmax_c: float | None = None
    gcm_min_score: float | None = None
    gcm_max_score: float | None = None


class WardAdaptationPriorityItem(BaseModel):
    gba_ward_uid: str
    ward_name: str
    corporation: str
    ward_area_km2: float
    intersecting_h3_cell_count: int
    is_small_ward_sub_h3_r8: bool
    underlying_resolution_warning: str | None = None
    priority_score: float | None = None
    priority_category: PriorityCategory
    baseline_rank: int | None = None
    eligible_ward_count: int
    heat_hazard_score: float | None = None
    population_exposure_score: float | None = None
    heat_sensitivity_score: float | None = None
    adaptive_capacity_deficit_score: float | None = None
    green_cooling_score: float | None = None
    network_accessibility_score: float | None = None
    composite_vulnerability_comparison: float | None = None
    track_b_delta_lst_diagnostic: float | None = None
    dominant_driver: str | None = None
    data_completeness: CompletenessStatus
    min_dimension_coverage_fraction: float
    missing_dimensions: list[str] = Field(default_factory=list)
    effective_weights: dict[str, float] = Field(default_factory=dict)
    ranking_robustness: RankingRobustnessLevel = "unavailable"
    monte_carlo_median_rank: float | None = None
    monte_carlo_p10_rank: float | None = None
    monte_carlo_p90_rank: float | None = None
    monte_carlo_top20_frequency: float | None = None


class AdaptationPriorityWardsResponse(BaseModel):
    city: str = "bengaluru"
    methodology_version: str = METHODOLOGY_VERSION
    administrative_framework: str
    ward_count: int
    eligible_ward_count: int
    complete_ward_count: int
    partial_ward_count: int
    unavailable_ward_count: int
    small_ward_count: int
    category_counts: dict[str, int]
    scenario: str
    resolved_ssp: str | None = None
    ssp_label: str | None = None
    model: str
    year: int
    resolved_climate_period: str | None = None
    month: int | None = None
    climate_native_resolution: str = "2.5 arc-minutes (~4.5 km)"
    corporation_filter: str | None = None
    wards: list[WardAdaptationPriorityItem]
    provenance: dict[str, Any]
    generation_time_ms: float


class WardAdaptationPriorityDetailResponse(BaseModel):
    city: str = "bengaluru"
    methodology_version: str = METHODOLOGY_VERSION
    gba_ward_uid: str
    ward_name: str
    corporation: str
    ward_area_km2: float
    intersecting_h3_cell_count: int
    is_small_ward_sub_h3_r8: bool
    underlying_resolution_warning: str | None = None
    scenario: str
    resolved_ssp: str | None = None
    ssp_label: str | None = None
    model: str
    year: int
    resolved_climate_period: str | None = None
    month: int | None = None
    priority_score: float | None = None
    priority_category: PriorityCategory
    baseline_rank: int | None = None
    eligible_ward_count: int
    corporation_rank: int | None = None
    corporation_eligible_wards: int = 0
    dimensions: dict[str, DimensionScoreDetail]
    adaptive_capacity_breakdown: WardAdaptiveCapacityBreakdown
    worldpop_density_per_km2_context: float | None = None
    composite_vulnerability_comparison: float | None = None
    track_b_delta_lst_diagnostic: float | None = None
    dominant_driver: str | None = None
    driver_summary: str
    data_completeness: CompletenessStatus
    missing_dimensions: list[str] = Field(default_factory=list)
    effective_weights: dict[str, float] = Field(default_factory=dict)
    ranking_robustness: RankingRobustnessLevel = "unavailable"
    sensitivity_summary: WardMonteCarloSummary | None = None
    weighting_scenarios: list[WeightingScenarioWardResult] = Field(default_factory=list)
    climate_scenario_sensitivity: list[ClimateScenarioWardSensitivity] = Field(
        default_factory=list
    )
    provenance: dict[str, Any]
    generation_time_ms: float


class WardSensitivityResponse(BaseModel):
    city: str = "bengaluru"
    methodology_version: str = METHODOLOGY_VERSION
    gba_ward_uid: str
    ward_name: str
    corporation: str
    scenario: str
    resolved_ssp: str | None = None
    ssp_label: str | None = None
    model: str
    year: int
    month: int | None = None
    baseline_score: float | None = None
    baseline_rank: int | None = None
    baseline_category: PriorityCategory
    weighting_scenarios: list[WeightingScenarioWardResult]
    scenario_stability_metrics: dict[str, dict[str, float | int | None]]
    monte_carlo: WardMonteCarloSummary | None = None
    climate_scenario_sensitivity: list[ClimateScenarioWardSensitivity]
    climate_sensitivity_summary: dict[str, Any]
    separate_uncertainty_note: str = (
        "Data completeness, weighting sensitivity (Dirichlet Monte Carlo & predefined "
        "scenarios), and CMIP6 climate-scenario sensitivity are distinct dimensions of "
        "uncertainty and are intentionally never merged into a single score."
    )
    generation_time_ms: float


class CorporationAdaptationPrioritySummary(BaseModel):
    corporation: str
    ward_count: int
    area_km2: float
    small_ward_count: int
    priority_score: float | None = None
    priority_category: PriorityCategory
    heat_hazard_score: float | None = None
    population_exposure_score: float | None = None
    heat_sensitivity_score: float | None = None
    adaptive_capacity_deficit_score: float | None = None
    green_cooling_score: float | None = None
    network_accessibility_score: float | None = None
    composite_vulnerability_comparison: float | None = None
    ward_category_counts: dict[str, int]
    eligible_ward_count: int
    aggregation_method: str = (
        "Direct area-weighted H3-to-corporation component aggregation "
        "(NOT an unweighted mean of ward priority scores)"
    )


class AdaptationPriorityCorporationsResponse(BaseModel):
    city: str = "bengaluru"
    methodology_version: str = METHODOLOGY_VERSION
    scenario: str
    resolved_ssp: str | None = None
    ssp_label: str | None = None
    model: str
    year: int
    resolved_climate_period: str | None = None
    month: int | None = None
    corporations: list[CorporationAdaptationPrioritySummary]
    methodology_note: str
    generation_time_ms: float


# ---------------------------------------------------------------------------
# Pure Mathematical & Classification Helpers
# ---------------------------------------------------------------------------


def classify_priority_category(score: float | None) -> PriorityCategory:
    if score is None or not math.isfinite(score):
        return "Unavailable"
    if score >= PRIORITY_THRESHOLDS["Very High"]:
        return "Very High"
    if score >= PRIORITY_THRESHOLDS["High"]:
        return "High"
    if score >= PRIORITY_THRESHOLDS["Moderate"]:
        return "Moderate"
    return "Low"


def classify_ranking_robustness(
    rank_interval_width: float | None,
) -> RankingRobustnessLevel:
    if rank_interval_width is None or not math.isfinite(rank_interval_width):
        return "unavailable"
    if rank_interval_width <= 25.0:
        return "high"
    if rank_interval_width <= 60.0:
        return "moderate"
    return "sensitive"


def compute_adaptive_capacity_deficit(
    *,
    green_cooling: float | None,
    green_completeness: CompletenessStatus,
    network_accessibility: float | None,
    accessibility_completeness: CompletenessStatus,
) -> tuple[float | None, CompletenessStatus, list[str]]:
    """Invert beneficial cooling & accessibility indices into a 0-100 deficit.

    Higher green cooling or accessibility -> lower deficit.
    Missing components are NEVER treated as 0.0.
    """
    missing: list[str] = []
    g_def = (
        max(0.0, min(100.0, 100.0 - float(green_cooling)))
        if green_cooling is not None and math.isfinite(green_cooling)
        else None
    )
    a_def = (
        max(0.0, min(100.0, 100.0 - float(network_accessibility)))
        if network_accessibility is not None and math.isfinite(network_accessibility)
        else None
    )
    if g_def is None:
        missing.append("green_cooling")
    if a_def is None:
        missing.append("network_accessibility")

    if g_def is not None and a_def is not None:
        val = round(0.50 * g_def + 0.50 * a_def, 2)
        status: CompletenessStatus = (
            "complete"
            if green_completeness == "complete"
            and accessibility_completeness == "complete"
            else "partial"
        )
        return val, status, missing
    if g_def is not None:
        return round(g_def, 2), "partial", missing
    if a_def is not None:
        return round(a_def, 2), "partial", missing
    return None, "unavailable", missing


def compute_weighted_priority_score(
    dimensions: dict[str, float | None],
    dimension_statuses: dict[str, CompletenessStatus],
    weights: dict[str, float] | None = None,
) -> tuple[float | None, CompletenessStatus, list[str], dict[str, float]]:
    """Compute weighted 0-100 API score with explicit partial/unavailable handling.

    Rules:
    - All 4 dimensions available & complete -> `complete`, exact baseline weights.
    - >= 3 dimensions available (or 4 available with any partial) -> `partial`,
      weights transparently renormalized over available dimensions.
    - < 3 dimensions available -> `None`, `unavailable` (never coerced to 0).
    """
    w = weights or DEFAULT_WEIGHTS
    available_keys = [
        k for k in ("H", "E", "S", "A")
        if dimensions.get(k) is not None and math.isfinite(float(dimensions[k]))  # type: ignore[arg-type]
    ]
    missing_keys = [k for k in ("H", "E", "S", "A") if k not in available_keys]

    if len(available_keys) < MIN_DIMENSIONS_FOR_PARTIAL_SCORE:
        return None, "unavailable", missing_keys, {}

    weight_sum = sum(float(w[k]) for k in available_keys)
    if weight_sum <= 0.0:
        return None, "unavailable", missing_keys, {}

    eff_weights = {k: round(float(w[k]) / weight_sum, 6) for k in available_keys}
    score = sum(float(dimensions[k]) * eff_weights[k] for k in available_keys)  # type: ignore[arg-type]
    score = round(max(0.0, min(100.0, score)), 2)

    all_complete = len(missing_keys) == 0 and all(
        dimension_statuses.get(k) == "complete" for k in ("H", "E", "S", "A")
    )
    overall_status: CompletenessStatus = "complete" if all_complete else "partial"
    return score, overall_status, missing_keys, eff_weights


def rank_scores_descending(scores: dict[str, float | None]) -> dict[str, int | None]:
    """Standard competition ranking (1 = highest priority score; None stays None)."""
    valid = [
        (uid, float(val))
        for uid, val in scores.items()
        if val is not None and math.isfinite(val)
    ]
    valid.sort(key=lambda pair: (-pair[1], pair[0]))
    ranks: dict[str, int | None] = {uid: None for uid in scores}
    prev_val: float | None = None
    prev_rank = 0
    for idx, (uid, val) in enumerate(valid, start=1):
        if prev_val is not None and abs(val - prev_val) < 1e-9:
            ranks[uid] = prev_rank
        else:
            ranks[uid] = idx
            prev_rank = idx
            prev_val = val
    return ranks


def compute_spearman_correlation(
    ranks_a: dict[str, int | None],
    ranks_b: dict[str, int | None],
) -> float | None:
    common = [
        uid for uid in ranks_a
        if ranks_a.get(uid) is not None and ranks_b.get(uid) is not None
    ]
    if len(common) < 3:
        return None
    arr_a = np.array([float(ranks_a[u]) for u in common], dtype=np.float64)  # type: ignore[arg-type]
    arr_b = np.array([float(ranks_b[u]) for u in common], dtype=np.float64)  # type: ignore[arg-type]
    if np.std(arr_a) == 0.0 or np.std(arr_b) == 0.0:
        return None
    corr = float(np.corrcoef(arr_a, arr_b)[0, 1])
    return round(corr, 4) if math.isfinite(corr) else None


def compute_top_k_overlap_and_jaccard(
    ranks_a: dict[str, int | None],
    ranks_b: dict[str, int | None],
    k: int = 20,
) -> tuple[int, float]:
    """Compute top-k overlap and Jaccard similarity using deterministic fixed-size top-k sets.

    Ranks are sorted deterministically by `(rank, gba_ward_uid)` and sliced to at most `k`
    entries so boundary ties do not silently inflate set size beyond `k`, guaranteeing
    `Jaccard = overlap / (k + k - overlap)` whenever both rankings have >= k eligible wards.
    """
    ordered_a = sorted(
        ((r, uid) for uid, r in ranks_a.items() if r is not None),
        key=lambda pair: (pair[0], pair[1]),
    )[:k]
    ordered_b = sorted(
        ((r, uid) for uid, r in ranks_b.items() if r is not None),
        key=lambda pair: (pair[0], pair[1]),
    )[:k]
    set_a = {uid for _, uid in ordered_a}
    set_b = {uid for _, uid in ordered_b}
    if not set_a and not set_b:
        return 0, 0.0
    inter = len(set_a & set_b)
    union = len(set_a | set_b)
    return inter, round(inter / union, 4) if union > 0 else 0.0


def run_dirichlet_monte_carlo(
    *,
    ward_uids: list[str],
    dim_matrix: np.ndarray,
    n_simulations: int = 5000,
    seed: int = 42,
    alpha: tuple[float, float, float, float] = (1.0, 1.0, 1.0, 1.0),
) -> dict[str, dict[str, Any]]:
    """Run vectorized, reproducible Dirichlet Monte Carlo sensitivity across eligible wards.

    `dim_matrix` has shape `(n_wards, 4)` with columns `[H, E, S, A]` and `NaN` for missing
    dimensions. Only wards with >= 3 finite dimensions are ranked in each simulation.
    """
    n_wards = len(ward_uids)
    if n_wards == 0 or n_simulations <= 0:
        return {}

    rng = np.random.default_rng(seed)
    weights = rng.dirichlet(alpha, size=n_simulations)  # (S, 4), non-negative, sum=1

    finite_mask = np.isfinite(dim_matrix)  # (W, 4)
    valid_ward_mask = finite_mask.sum(axis=1) >= MIN_DIMENSIONS_FOR_PARTIAL_SCORE
    valid_indices = np.where(valid_ward_mask)[0]
    if len(valid_indices) == 0:
        return {}

    sub_matrix = np.where(finite_mask[valid_indices], dim_matrix[valid_indices], 0.0)  # (V, 4)
    sub_mask = finite_mask[valid_indices].astype(np.float64)  # (V, 4)

    # Vectorized weighted scores with exact per-ward renormalization when 1 dim is missing
    numerators = sub_matrix @ weights.T  # (V, S)
    denominators = sub_mask @ weights.T  # (V, S)
    scores = np.divide(
        numerators,
        denominators,
        out=np.full_like(numerators, np.nan),
        where=denominators > 0.0,
    )
    scores = np.clip(scores, 0.0, 100.0)

    # Ranks: 1 = highest score along axis 0 for each simulation column
    # argsort descending twice gives 1-indexed ranks
    order = np.argsort(-scores, axis=0, kind="mergesort")
    ranks = np.empty_like(order, dtype=np.int32)
    row_range = np.arange(1, len(valid_indices) + 1, dtype=np.int32)[:, None]
    col_range = np.arange(n_simulations, dtype=np.int32)[None, :]
    ranks[order, col_range] = row_range

    results: dict[str, dict[str, Any]] = {}
    for local_i, global_i in enumerate(valid_indices):
        uid = ward_uids[int(global_i)]
        w_ranks = ranks[local_i]
        w_scores = scores[local_i]

        p10 = float(np.percentile(w_ranks, 10))
        p50 = float(np.percentile(w_ranks, 50))
        p90 = float(np.percentile(w_ranks, 90))
        width = round(p90 - p10, 2)

        vh = float(np.mean(w_scores >= PRIORITY_THRESHOLDS["Very High"]))
        hi = float(
            np.mean(
                (w_scores >= PRIORITY_THRESHOLDS["High"])
                & (w_scores < PRIORITY_THRESHOLDS["Very High"])
            )
        )
        mod = float(
            np.mean(
                (w_scores >= PRIORITY_THRESHOLDS["Moderate"])
                & (w_scores < PRIORITY_THRESHOLDS["High"])
            )
        )
        lo = float(np.mean(w_scores < PRIORITY_THRESHOLDS["Moderate"]))

        results[uid] = {
            "median_rank": round(p50, 1),
            "p10_rank": round(p10, 1),
            "p90_rank": round(p90, 1),
            "best_rank": int(np.min(w_ranks)),
            "worst_rank": int(np.max(w_ranks)),
            "rank_interval_width": width,
            "top20_frequency": round(float(np.mean(w_ranks <= 20)), 4),
            "category_frequencies": {
                "Very High": round(vh, 4),
                "High": round(hi, 4),
                "Moderate": round(mod, 4),
                "Low": round(lo, 4),
            },
            "ranking_robustness": classify_ranking_robustness(width),
        }
    return results


# ---------------------------------------------------------------------------
# Persisted Sensitivity Asset Loader (Checksum-Verified)
# ---------------------------------------------------------------------------


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


@lru_cache(maxsize=1)
def load_persisted_sensitivity_asset(
    deployment_dir: str = str(DEFAULT_SENSITIVITY_DIR),
) -> dict[str, Any] | None:
    """Load and SHA-256 verify the precomputed Stage 7 sensitivity asset if present."""
    base = Path(deployment_dir)
    manifest_path = base / SENSITIVITY_MANIFEST_FILENAME
    asset_path = base / SENSITIVITY_ASSET_FILENAME
    if not manifest_path.is_file() or not asset_path.is_file():
        return None
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        expected_sha = str((manifest.get("asset") or {}).get("sha256") or "")
        if expected_sha:
            actual_sha = _sha256_file(asset_path)
            if actual_sha.lower() != expected_sha.lower():
                return None
        return json.loads(asset_path.read_text(encoding="utf-8"))
    except Exception:
        return None


def clear_adaptation_priority_caches() -> None:
    load_persisted_sensitivity_asset.cache_clear()
    _compute_all_wards_priority_cached.cache_clear()


# ---------------------------------------------------------------------------
# Core Runtime Calculation
# ---------------------------------------------------------------------------


def _extract_ward_dimensions_from_grid_item(
    item: UrbanWardGridScoreItem,
) -> tuple[dict[str, float | None], dict[str, CompletenessStatus], list[str]]:
    a_val, a_status, a_missing = compute_adaptive_capacity_deficit(
        green_cooling=item.green_cooling_score,
        green_completeness=item.vulnerability_completeness,
        network_accessibility=item.network_accessibility_score,
        accessibility_completeness=item.accessibility_completeness,
    )
    dims: dict[str, float | None] = {
        "H": item.heat_hazard_score,
        "E": item.population_exposure_score,
        "S": item.heat_sensitivity_score,
        "A": a_val,
    }
    statuses: dict[str, CompletenessStatus] = {
        "H": item.vulnerability_completeness if item.heat_hazard_score is not None else "unavailable",
        "E": item.vulnerability_completeness if item.population_exposure_score is not None else "unavailable",
        "S": item.vulnerability_completeness if item.heat_sensitivity_score is not None else "unavailable",
        "A": a_status,
    }
    return dims, statuses, a_missing


def _dominant_driver_label(
    dims: dict[str, float | None],
    eff_weights: dict[str, float],
) -> str | None:
    labels = {
        "H": "CMIP6 Heat Hazard",
        "E": "Population Exposure",
        "S": "Surface Heat Sensitivity",
        "A": "Adaptive Capacity Deficit",
    }
    best_k: str | None = None
    best_contrib = -1.0
    for k in ("H", "E", "S", "A"):
        val = dims.get(k)
        w = eff_weights.get(k)
        if val is not None and w is not None:
            c = val * w
            if c > best_contrib:
                best_contrib = c
                best_k = k
    return labels[best_k] if best_k else None


_PRIORITY_SCENARIO_CACHE: SingleFlightCache[
    tuple[int, str, str | None, int],
    tuple[
        AdaptationPriorityWardsResponse,
        dict[str, dict[str, WeightingScenarioWardResult]],
        dict[str, dict[str, float | int | None]],
    ],
] = SingleFlightCache(maxsize=32)


def _compute_all_wards_priority_cached(
    year: int,
    scenario: str,
    model: str | None,
    month: int,
) -> tuple[
    AdaptationPriorityWardsResponse,
    dict[str, dict[str, WeightingScenarioWardResult]],
    dict[str, dict[str, float | int | None]],
]:
    return _PRIORITY_SCENARIO_CACHE.get_or_compute(
        (year, scenario, model, month),
        lambda: _compute_all_wards_priority_impl(year, scenario, model, month),
    )


def _compute_all_wards_priority_impl(
    year: int,
    scenario: str,
    model: str | None,
    month: int,
) -> tuple[
    AdaptationPriorityWardsResponse,
    dict[str, dict[str, WeightingScenarioWardResult]],
    dict[str, dict[str, float | int | None]],
]:
    started = time.perf_counter()
    grid_resp = get_urban_ward_grid_scores(
        year=year,
        scenario=scenario,
        model=model,
        month=month,
        corporation=None,
    )
    persisted = load_persisted_sensitivity_asset()
    mc_by_ward: dict[str, Any] = (
        (persisted.get("monte_carlo_uniform") or {}).get("per_ward") or {}
        if persisted
        else {}
    )

    raw_rows: list[tuple[UrbanWardGridScoreItem, dict[str, float | None], dict[str, CompletenessStatus]]] = []
    baseline_scores: dict[str, float | None] = {}
    meta_by_uid: dict[str, tuple[CompletenessStatus, list[str], dict[str, float]]] = {}

    for item in grid_resp.wards:
        dims, statuses, _ = _extract_ward_dimensions_from_grid_item(item)
        score, comp_status, missing_dims, eff_weights = compute_weighted_priority_score(
            dims, statuses, DEFAULT_WEIGHTS
        )
        raw_rows.append((item, dims, statuses))
        baseline_scores[item.gba_ward_uid] = score
        meta_by_uid[item.gba_ward_uid] = (comp_status, missing_dims, eff_weights)

    baseline_ranks = rank_scores_descending(baseline_scores)
    eligible_count = sum(1 for v in baseline_scores.values() if v is not None)

    # Level 1: compute all 6 predefined weighting scenarios for the active CMIP6 scenario
    scenario_results_by_ward: dict[str, dict[str, WeightingScenarioWardResult]] = {
        item.gba_ward_uid: {} for item, _, _ in raw_rows
    }
    stability_metrics: dict[str, dict[str, float | int | None]] = {}

    for scen_key, scen_def in PREDEFINED_WEIGHT_SCENARIOS.items():
        scen_weights = scen_def["weights"]
        scen_scores: dict[str, float | None] = {}
        for item, dims, statuses in raw_rows:
            s_val, _, _, _ = compute_weighted_priority_score(dims, statuses, scen_weights)
            scen_scores[item.gba_ward_uid] = s_val
        scen_ranks = rank_scores_descending(scen_scores)
        spearman = compute_spearman_correlation(baseline_ranks, scen_ranks)
        top20_overlap, top20_jaccard = compute_top_k_overlap_and_jaccard(
            baseline_ranks, scen_ranks, k=20
        )
        stability_metrics[scen_key] = {
            "spearman_vs_baseline": spearman,
            "top20_overlap": top20_overlap,
            "top20_jaccard": top20_jaccard,
        }
        for item, _, _ in raw_rows:
            uid = item.gba_ward_uid
            b_rank = baseline_ranks.get(uid)
            s_rank = scen_ranks.get(uid)
            scenario_results_by_ward[uid][scen_key] = WeightingScenarioWardResult(
                scenario_key=scen_key,
                label=scen_def["label"],
                weights=dict(scen_weights),
                score=scen_scores[uid],
                rank=s_rank,
                rank_delta_vs_baseline=(
                    (b_rank - s_rank) if b_rank is not None and s_rank is not None else None
                ),
                priority_category=classify_priority_category(scen_scores[uid]),
            )

    category_counts = {"Very High": 0, "High": 0, "Moderate": 0, "Low": 0, "Unavailable": 0}
    complete_cnt = 0
    partial_cnt = 0
    unavail_cnt = 0
    wards_out: list[WardAdaptationPriorityItem] = []

    for item, dims, _ in raw_rows:
        uid = item.gba_ward_uid
        score = baseline_scores[uid]
        cat = classify_priority_category(score)
        category_counts[cat] += 1
        comp_status, missing_dims, eff_weights = meta_by_uid[uid]
        if comp_status == "complete":
            complete_cnt += 1
        elif comp_status == "partial":
            partial_cnt += 1
        else:
            unavail_cnt += 1

        mc = mc_by_ward.get(uid) or {}
        min_cov = min(item.vulnerability_coverage_fraction, item.accessibility_coverage_fraction)

        wards_out.append(
            WardAdaptationPriorityItem(
                gba_ward_uid=uid,
                ward_name=item.ward_name,
                corporation=item.corporation,
                ward_area_km2=item.ward_area_km2,
                intersecting_h3_cell_count=item.intersecting_h3_cell_count,
                is_small_ward_sub_h3_r8=item.is_small_ward_sub_h3_r8,
                underlying_resolution_warning=item.underlying_resolution_warning,
                priority_score=score,
                priority_category=cat,
                baseline_rank=baseline_ranks.get(uid),
                eligible_ward_count=eligible_count,
                heat_hazard_score=dims["H"],
                population_exposure_score=dims["E"],
                heat_sensitivity_score=dims["S"],
                adaptive_capacity_deficit_score=dims["A"],
                green_cooling_score=item.green_cooling_score,
                network_accessibility_score=item.network_accessibility_score,
                composite_vulnerability_comparison=item.composite_vulnerability_score,
                track_b_delta_lst_diagnostic=item.predicted_delta_lst_c,
                dominant_driver=_dominant_driver_label(dims, eff_weights),
                data_completeness=comp_status,
                min_dimension_coverage_fraction=round(min_cov, 4),
                missing_dimensions=missing_dims,
                effective_weights=eff_weights,
                ranking_robustness=mc.get("ranking_robustness", "unavailable"),
                monte_carlo_median_rank=mc.get("median_rank"),
                monte_carlo_p10_rank=mc.get("p10_rank"),
                monte_carlo_p90_rank=mc.get("p90_rank"),
                monte_carlo_top20_frequency=mc.get("top20_frequency"),
            )
        )

    # Sort descending by priority score (None last), then ward UID
    wards_out.sort(
        key=lambda w: (
            w.priority_score is None,
            -(w.priority_score or 0.0),
            w.gba_ward_uid,
        )
    )

    resp = AdaptationPriorityWardsResponse(
        administrative_framework=grid_resp.administrative_framework,
        ward_count=len(wards_out),
        eligible_ward_count=eligible_count,
        complete_ward_count=complete_cnt,
        partial_ward_count=partial_cnt,
        unavailable_ward_count=unavail_cnt,
        small_ward_count=grid_resp.small_ward_count,
        category_counts=category_counts,
        scenario=grid_resp.scenario,
        resolved_ssp=grid_resp.resolved_ssp,
        ssp_label=grid_resp.ssp_label,
        model=grid_resp.model,
        year=grid_resp.year,
        resolved_climate_period=grid_resp.resolved_climate_period,
        month=grid_resp.month,
        climate_native_resolution=grid_resp.climate_native_resolution,
        corporation_filter=None,
        wards=wards_out,
        provenance={
            "methodology_version": METHODOLOGY_VERSION,
            "baseline_formula": "API = 0.25*H + 0.25*E + 0.25*S + 0.25*A",
            "double_counting_guard": "Composite Thermal Vulnerability is strictly excluded as an input.",
            "sensitivity_asset_loaded": persisted is not None,
            "sensitivity_reference_scenario": (
                persisted.get("reference_scenario") if persisted else None
            ),
        },
        generation_time_ms=round((time.perf_counter() - started) * 1000.0, 2),
    )
    return resp, scenario_results_by_ward, stability_metrics


# ---------------------------------------------------------------------------
# Public Service Entrypoints
# ---------------------------------------------------------------------------


def get_adaptation_priority_wards(
    *,
    year: int = 2050,
    scenario: str = "ssp245",
    model: str | None = None,
    month: int = 4,
    corporation: str | None = None,
) -> AdaptationPriorityWardsResponse:
    started = time.perf_counter()
    norm_scen = _validate_ssp(scenario)
    norm_mod = (model or "").strip() or None
    base_resp, _, _ = _compute_all_wards_priority_cached(
        int(year), norm_scen, norm_mod, int(month)
    )

    if not corporation:
        return base_resp.model_copy(
            update={"generation_time_ms": round((time.perf_counter() - started) * 1000.0, 2)}
        )

    norm_corp = corporation.strip().lower()
    filtered = [w for w in base_resp.wards if w.corporation.lower() == norm_corp]
    cat_counts = {"Very High": 0, "High": 0, "Moderate": 0, "Low": 0, "Unavailable": 0}
    for w in filtered:
        cat_counts[w.priority_category] += 1

    return base_resp.model_copy(
        update={
            "corporation_filter": corporation.strip(),
            "ward_count": len(filtered),
            "eligible_ward_count": sum(1 for w in filtered if w.priority_score is not None),
            "complete_ward_count": sum(1 for w in filtered if w.data_completeness == "complete"),
            "partial_ward_count": sum(1 for w in filtered if w.data_completeness == "partial"),
            "unavailable_ward_count": sum(1 for w in filtered if w.data_completeness == "unavailable"),
            "small_ward_count": sum(1 for w in filtered if w.is_small_ward_sub_h3_r8),
            "category_counts": cat_counts,
            "wards": filtered,
            "generation_time_ms": round((time.perf_counter() - started) * 1000.0, 2),
        }
    )


def _build_mc_summary_for_ward(
    ward_uid: str,
    persisted: dict[str, Any] | None,
) -> WardMonteCarloSummary | None:
    if not persisted:
        return None
    mc_block = persisted.get("monte_carlo_uniform") or {}
    w_mc = (mc_block.get("per_ward") or {}).get(ward_uid)
    if not w_mc:
        return None
    const_block = persisted.get("monte_carlo_constrained") or {}
    w_const = (const_block.get("per_ward") or {}).get(ward_uid) or {}
    return WardMonteCarloSummary(
        n_simulations=int(mc_block.get("n_simulations", 5000)),
        seed=int(mc_block.get("seed", 42)),
        distribution=str(mc_block.get("distribution", "Dirichlet(1, 1, 1, 1)")),
        median_rank=w_mc.get("median_rank"),
        p10_rank=w_mc.get("p10_rank"),
        p90_rank=w_mc.get("p90_rank"),
        best_rank=w_mc.get("best_rank"),
        worst_rank=w_mc.get("worst_rank"),
        rank_interval_width=w_mc.get("rank_interval_width"),
        top20_frequency=w_mc.get("top20_frequency"),
        category_frequencies=w_mc.get("category_frequencies") or {},
        constrained_median_rank=w_const.get("median_rank"),
        constrained_p10_rank=w_const.get("p10_rank"),
        constrained_p90_rank=w_const.get("p90_rank"),
        constrained_top20_frequency=w_const.get("top20_frequency"),
        ranking_robustness=w_mc.get("ranking_robustness", "unavailable"),
    )


def _build_climate_sensitivity_for_ward(
    ward_uid: str,
    persisted: dict[str, Any] | None,
) -> list[ClimateScenarioWardSensitivity]:
    if not persisted:
        return []
    clim_block = (persisted.get("climate_scenario_sensitivity") or {}).get("per_ward") or {}
    rows = clim_block.get(ward_uid) or []
    return [ClimateScenarioWardSensitivity(**r) for r in rows]


def get_adaptation_priority_ward_detail(
    ward_uid: str,
    *,
    year: int = 2050,
    scenario: str = "ssp245",
    model: str | None = None,
    month: int = 4,
) -> WardAdaptationPriorityDetailResponse:
    started = time.perf_counter()
    norm_uid = ward_uid.strip().lower()
    norm_scen = _validate_ssp(scenario)
    norm_mod = (model or "").strip() or None

    ward_detail = get_urban_ward_detail(
        norm_uid, year=year, scenario=norm_scen, model=norm_mod, month=month
    )
    all_resp, scen_by_ward, _ = _compute_all_wards_priority_cached(
        int(year), norm_scen, norm_mod, int(month)
    )
    ward_item = next((w for w in all_resp.wards if w.gba_ward_uid == norm_uid), None)
    if ward_item is None:
        raise WardNotFoundError(ward_uid)

    # Intra-corporation rank
    corp_wards = [
        w for w in all_resp.wards
        if w.corporation == ward_item.corporation and w.priority_score is not None
    ]
    corp_wards.sort(key=lambda w: (-(w.priority_score or 0.0), w.gba_ward_uid))
    corp_rank = next(
        (idx for idx, w in enumerate(corp_wards, start=1) if w.gba_ward_uid == norm_uid),
        None,
    )

    m = ward_detail.metrics
    a_val, a_status, a_missing = compute_adaptive_capacity_deficit(
        green_cooling=m.vulnerability.green_cooling.value,
        green_completeness=m.vulnerability.green_cooling.completeness_status,
        network_accessibility=m.accessibility.network_accessibility_score.value,
        accessibility_completeness=m.accessibility.network_accessibility_score.completeness_status,
    )
    eff = ward_item.effective_weights

    def _contrib(val: float | None, key: str) -> float | None:
        if val is None or key not in eff:
            return None
        return round(val * eff[key], 2)

    dimensions: dict[str, DimensionScoreDetail] = {
        "H": DimensionScoreDetail(
            dimension_key="H",
            label="Heat Hazard (CMIP6)",
            value=m.vulnerability.heat_hazard.value,
            baseline_weight=0.25,
            effective_weight=eff.get("H"),
            weighted_contribution=_contrib(m.vulnerability.heat_hazard.value, "H"),
            valid_area_coverage_fraction=m.vulnerability.heat_hazard.valid_area_coverage_fraction,
            completeness_status=m.vulnerability.heat_hazard.completeness_status,
            contributing_cell_count=m.vulnerability.heat_hazard.contributing_cell_count,
            missing_cell_count=m.vulnerability.heat_hazard.missing_cell_count,
            source_summary=f"WorldClim v2.1 CMIP6 ({m.cmip6.ssp_label or norm_scen.upper()}, {m.cmip6.resolved_climate_period}, M{month}, native ~4.5 km)",
        ),
        "E": DimensionScoreDetail(
            dimension_key="E",
            label="Population Exposure",
            value=m.vulnerability.population_exposure.value,
            baseline_weight=0.25,
            effective_weight=eff.get("E"),
            weighted_contribution=_contrib(m.vulnerability.population_exposure.value, "E"),
            valid_area_coverage_fraction=m.vulnerability.population_exposure.valid_area_coverage_fraction,
            completeness_status=m.vulnerability.population_exposure.completeness_status,
            contributing_cell_count=m.vulnerability.population_exposure.contributing_cell_count,
            missing_cell_count=m.vulnerability.population_exposure.missing_cell_count,
            source_summary="WorldPop 2020 baseline density index (~100m native; not a headcount or future projection)",
        ),
        "S": DimensionScoreDetail(
            dimension_key="S",
            label="Surface Heat Sensitivity",
            value=m.vulnerability.heat_sensitivity.value,
            baseline_weight=0.25,
            effective_weight=eff.get("S"),
            weighted_contribution=_contrib(m.vulnerability.heat_sensitivity.value, "S"),
            valid_area_coverage_fraction=m.vulnerability.heat_sensitivity.valid_area_coverage_fraction,
            completeness_status=m.vulnerability.heat_sensitivity.completeness_status,
            contributing_cell_count=m.vulnerability.heat_sensitivity.contributing_cell_count,
            missing_cell_count=m.vulnerability.heat_sensitivity.missing_cell_count,
            source_summary="ESA WorldCover 2021 10m zonal land-cover heat-retention proxy",
        ),
        "A": DimensionScoreDetail(
            dimension_key="A",
            label="Adaptive Capacity Deficit",
            value=a_val,
            baseline_weight=0.25,
            effective_weight=eff.get("A"),
            weighted_contribution=_contrib(a_val, "A"),
            valid_area_coverage_fraction=min(
                m.vulnerability.green_cooling.valid_area_coverage_fraction,
                m.accessibility.network_accessibility_score.valid_area_coverage_fraction,
            ),
            completeness_status=a_status,
            contributing_cell_count=m.accessibility.network_accessibility_score.contributing_cell_count,
            missing_cell_count=m.accessibility.network_accessibility_score.missing_cell_count,
            missing_subcomponents=a_missing,
            source_summary="0.50*(100 - Green & Blue Cooling) + 0.50*(100 - OSM Walking-Network Accessibility)",
        ),
    }

    green_val = m.vulnerability.green_cooling.value
    acc_val = m.accessibility.network_accessibility_score.value
    ac_breakdown = WardAdaptiveCapacityBreakdown(
        adaptive_capacity_deficit=a_val,
        green_cooling_score=green_val,
        green_cooling_deficit=round(100.0 - green_val, 2) if green_val is not None else None,
        network_accessibility_score=acc_val,
        network_accessibility_deficit=round(100.0 - acc_val, 2) if acc_val is not None else None,
        completeness_status=a_status,
        missing_subcomponents=a_missing,
    )

    persisted = load_persisted_sensitivity_asset()
    mc_summary = _build_mc_summary_for_ward(norm_uid, persisted)
    clim_sens = _build_climate_sensitivity_for_ward(norm_uid, persisted)
    weighting_list = list((scen_by_ward.get(norm_uid) or {}).values())

    # Explain top drivers concisely
    ranked_dims = sorted(
        [(d.label, d.value, d.weighted_contribution) for d in dimensions.values() if d.value is not None],
        key=lambda t: -(t[1] or 0.0),
    )
    if ward_item.priority_score is not None and ranked_dims:
        top_names = ", ".join(f"{lbl} ({val:.1f}/100)" for lbl, val, _ in ranked_dims[:2])
        driver_summary = (
            f"{ward_item.ward_name} scores {ward_item.priority_score:.1f}/100 "
            f"({ward_item.priority_category} priority, rank {ward_item.baseline_rank}/{ward_item.eligible_ward_count}), "
            f"driven primarily by {top_names}."
        )
    else:
        driver_summary = (
            f"Adaptation Priority Index is unavailable for {ward_item.ward_name} due to "
            f"missing dimensions: {', '.join(ward_item.missing_dimensions)}."
        )

    return WardAdaptationPriorityDetailResponse(
        gba_ward_uid=ward_item.gba_ward_uid,
        ward_name=ward_item.ward_name,
        corporation=ward_item.corporation,
        ward_area_km2=ward_item.ward_area_km2,
        intersecting_h3_cell_count=ward_item.intersecting_h3_cell_count,
        is_small_ward_sub_h3_r8=ward_item.is_small_ward_sub_h3_r8,
        underlying_resolution_warning=ward_item.underlying_resolution_warning,
        scenario=all_resp.scenario,
        resolved_ssp=all_resp.resolved_ssp,
        ssp_label=all_resp.ssp_label,
        model=all_resp.model,
        year=all_resp.year,
        resolved_climate_period=all_resp.resolved_climate_period,
        month=all_resp.month,
        priority_score=ward_item.priority_score,
        priority_category=ward_item.priority_category,
        baseline_rank=ward_item.baseline_rank,
        eligible_ward_count=ward_item.eligible_ward_count,
        corporation_rank=corp_rank,
        corporation_eligible_wards=len(corp_wards),
        dimensions=dimensions,
        adaptive_capacity_breakdown=ac_breakdown,
        worldpop_density_per_km2_context=(
            m.population.worldpop_density_per_km2_estimate.value
            if m.population.worldpop_density_per_km2_estimate
            else None
        ),
        composite_vulnerability_comparison=ward_item.composite_vulnerability_comparison,
        track_b_delta_lst_diagnostic=ward_item.track_b_delta_lst_diagnostic,
        dominant_driver=ward_item.dominant_driver,
        driver_summary=driver_summary,
        data_completeness=ward_item.data_completeness,
        missing_dimensions=ward_item.missing_dimensions,
        effective_weights=ward_item.effective_weights,
        ranking_robustness=ward_item.ranking_robustness,
        sensitivity_summary=mc_summary,
        weighting_scenarios=weighting_list,
        climate_scenario_sensitivity=clim_sens,
        provenance=all_resp.provenance,
        generation_time_ms=round((time.perf_counter() - started) * 1000.0, 2),
    )


def get_adaptation_priority_ward_sensitivity(
    ward_uid: str,
    *,
    year: int = 2050,
    scenario: str = "ssp245",
    model: str | None = None,
    month: int = 4,
) -> WardSensitivityResponse:
    started = time.perf_counter()
    norm_uid = ward_uid.strip().lower()
    norm_scen = _validate_ssp(scenario)
    norm_mod = (model or "").strip() or None

    all_resp, scen_by_ward, stability_metrics = _compute_all_wards_priority_cached(
        int(year), norm_scen, norm_mod, int(month)
    )
    ward_item = next((w for w in all_resp.wards if w.gba_ward_uid == norm_uid), None)
    if ward_item is None:
        raise WardNotFoundError(ward_uid)

    persisted = load_persisted_sensitivity_asset()
    mc_summary = _build_mc_summary_for_ward(norm_uid, persisted)
    clim_sens = _build_climate_sensitivity_for_ward(norm_uid, persisted)
    clim_summary = (
        ((persisted.get("climate_scenario_sensitivity") or {}).get("ward_summaries") or {}).get(
            norm_uid
        )
        or {}
        if persisted
        else {}
    )

    return WardSensitivityResponse(
        gba_ward_uid=ward_item.gba_ward_uid,
        ward_name=ward_item.ward_name,
        corporation=ward_item.corporation,
        scenario=all_resp.scenario,
        resolved_ssp=all_resp.resolved_ssp,
        ssp_label=all_resp.ssp_label,
        model=all_resp.model,
        year=all_resp.year,
        month=all_resp.month,
        baseline_score=ward_item.priority_score,
        baseline_rank=ward_item.baseline_rank,
        baseline_category=ward_item.priority_category,
        weighting_scenarios=list((scen_by_ward.get(norm_uid) or {}).values()),
        scenario_stability_metrics=stability_metrics,
        monte_carlo=mc_summary,
        climate_scenario_sensitivity=clim_sens,
        climate_sensitivity_summary=clim_summary,
        generation_time_ms=round((time.perf_counter() - started) * 1000.0, 2),
    )


def get_adaptation_priority_corporations(
    *,
    year: int = 2050,
    scenario: str = "ssp245",
    model: str | None = None,
    month: int = 4,
) -> AdaptationPriorityCorporationsResponse:
    """Compute corporation-level Adaptation Priority directly from underlying H3 aggregates."""
    started = time.perf_counter()
    norm_scen = _validate_ssp(scenario)
    norm_mod = (model or "").strip() or None

    corps_resp = list_urban_ward_corporations(
        year=year, scenario=norm_scen, model=norm_mod, month=month
    )
    all_wards_resp, _, _ = _compute_all_wards_priority_cached(
        int(year), norm_scen, norm_mod, int(month)
    )

    corps_out: list[CorporationAdaptationPrioritySummary] = []
    for c in corps_resp.corporations:
        a_val, a_status, _ = compute_adaptive_capacity_deficit(
            green_cooling=c.green_cooling.value,
            green_completeness=c.green_cooling.completeness_status,
            network_accessibility=c.network_accessibility.value,
            accessibility_completeness=c.network_accessibility.completeness_status,
        )
        dims = {
            "H": c.heat_hazard.value,
            "E": c.population_exposure.value,
            "S": c.heat_sensitivity.value,
            "A": a_val,
        }
        statuses = {
            "H": c.heat_hazard.completeness_status,
            "E": c.population_exposure.completeness_status,
            "S": c.heat_sensitivity.completeness_status,
            "A": a_status,
        }
        score, _, _, _ = compute_weighted_priority_score(dims, statuses, DEFAULT_WEIGHTS)

        c_wards = [w for w in all_wards_resp.wards if w.corporation == c.corporation]
        w_cats = {"Very High": 0, "High": 0, "Moderate": 0, "Low": 0, "Unavailable": 0}
        for w in c_wards:
            w_cats[w.priority_category] += 1

        corps_out.append(
            CorporationAdaptationPrioritySummary(
                corporation=c.corporation,
                ward_count=c.ward_count,
                area_km2=c.area_km2,
                small_ward_count=c.small_ward_count,
                priority_score=score,
                priority_category=classify_priority_category(score),
                heat_hazard_score=dims["H"],
                population_exposure_score=dims["E"],
                heat_sensitivity_score=dims["S"],
                adaptive_capacity_deficit_score=dims["A"],
                green_cooling_score=c.green_cooling.value,
                network_accessibility_score=c.network_accessibility.value,
                composite_vulnerability_comparison=c.composite_vulnerability.value,
                ward_category_counts=w_cats,
                eligible_ward_count=sum(1 for w in c_wards if w.priority_score is not None),
            )
        )

    corps_out.sort(key=lambda x: (x.priority_score is None, -(x.priority_score or 0.0)))

    return AdaptationPriorityCorporationsResponse(
        scenario=corps_resp.scenario,
        resolved_ssp=corps_resp.resolved_ssp,
        ssp_label=corps_resp.ssp_label,
        model=corps_resp.model,
        year=corps_resp.year,
        resolved_climate_period=corps_resp.resolved_climate_period,
        month=corps_resp.month,
        corporations=corps_out,
        methodology_note=(
            "Corporation-level Adaptation Priority scores are calculated directly from "
            "each corporation's area-weighted H3-to-corporation component aggregates "
            "(H, E, S, A), rather than taking an unweighted average of ward priority scores."
        ),
        generation_time_ms=round((time.perf_counter() - started) * 1000.0, 2),
    )


def get_adaptation_priority_methodology() -> dict[str, Any]:
    persisted = load_persisted_sensitivity_asset()
    return {
        "methodology_version": METHODOLOGY_VERSION,
        "title": "Bengaluru GBA 369-Ward Adaptation Priority Index (API)",
        "purpose": (
            "Explainable, scenario-aware decision-support index identifying which GBA wards "
            "warrant greater attention for heat-adaptation planning. Not a prediction of "
            "health outcomes or an objectively optimal municipal funding formula."
        ),
        "baseline_formula": "API = 0.25*H + 0.25*E + 0.25*S + 0.25*A",
        "baseline_weights": DEFAULT_WEIGHTS,
        "weight_selection_policy": {
            "basis": "Initial transparent normative equal-weighting assumption (25% per dimension).",
            "empirically_calibrated": False,
            "monte_carlo_role": (
                "Monte Carlo simulations test sensitivity to alternative weighting assumptions; "
                "they do NOT discover objectively correct weights."
            ),
            "future_calibration_path": (
                "Future recalibration should rely on structured expert elicitation, municipal "
                "stakeholder input, and validated ward-level observed heat-health or infrastructure outcomes."
            ),
        },
        "double_counting_policy": (
            "Existing Composite Thermal Vulnerability is strictly excluded as an input "
            "and retained only as an independent comparison metric."
        ),
        "current_vs_future_policy": (
            "No historical baseline air-temperature heat-hazard raster exists in the deployment "
            "store; therefore API combines future CMIP6 scenario-dependent Heat Hazard (H) with "
            "current static environmental/exposure/capacity baselines (E, S, A). Track B daytime "
            "ΔLST is preserved as a separate current surface-heat diagnostic and is never "
            "substituted for CMIP6 air temperature. The index is future-scenario decision support, "
            "not a current heat-health risk prediction."
        ),
        "dimensions": {
            "H": {
                "name": "Heat Hazard",
                "scale": "0-100 (higher = greater heat hazard)",
                "source": "WorldClim v2.1 CMIP6 macro heat hazard (2.5 arc-min / ~4.5 km native)",
                "scenario_dependent": True,
                "caveat": (
                    "CMIP6 native resolution (~4.5 km) does not create independent H3 r8 climate "
                    "information; SSPs are plausible climate pathways, not deterministic predictions."
                ),
            },
            "E": {
                "name": "Population Exposure",
                "scale": "0-100 (higher = greater baseline population density exposure)",
                "source": "WorldPop 2020 UN-adjusted baseline (~100m native; density, not ward headcount)",
                "scenario_dependent": False,
                "caveat": (
                    "WorldPop density is contextual exposure information; log-transformed density "
                    "must not be interpreted as raw population headcount, and ward population totals "
                    "are not claimed from this index."
                ),
            },
            "S": {
                "name": "Surface Heat Sensitivity",
                "scale": "0-100 (higher = greater surface heat retention sensitivity)",
                "source": "ESA WorldCover 2021 10m zonal land-cover proxy",
                "scenario_dependent": False,
            },
            "A": {
                "name": "Adaptive Capacity Deficit",
                "scale": "0-100 (higher = greater deficit / lower adaptive capacity)",
                "formula": "0.50 * (100 - Green & Blue Cooling) + 0.50 * (100 - Street & Amenity Accessibility)",
                "source": "ESA WorldCover 2021 10m + offline 2026 OSM walking-network accessibility",
                "scenario_dependent": False,
                "caveat": (
                    "Uses Green & Blue Cooling and Street & Amenity Accessibility as proxy indicators. "
                    "Accessibility is not a direct measurement of heat coping capacity, and these proxies "
                    "do not constitute a complete measurement of adaptive capacity (e.g. indoor cooling, "
                    "income, healthcare capacity, or housing quality are unmeasured)."
                ),
            },
        },
        "priority_thresholds": {
            "Very High": ">= 70.0",
            "High": "55.0 to < 70.0",
            "Moderate": "40.0 to < 55.0",
            "Low": "< 40.0",
            "status": "initial_operational_thresholds_not_empirically_validated",
            "reference_scenario_category_counts": (
                (persisted.get("summary_stats") or {}).get("category_counts")
                if persisted
                else None
            ),
            "note": (
                "Initial operational fixed thresholds (not empirically validated intervention thresholds) "
                "avoid forcing arbitrary equal-count quantiles. Wards near a boundary (e.g. 69.8 vs 70.2) "
                "should not be interpreted as qualitatively different; always inspect continuous scores, "
                "component values, and ranking robustness."
            ),
        },
        "correlation_interpretation_note": (
            "Correlations between the composite Adaptation Priority Index and its own components "
            "(H, E, S, A) are mechanically influenced by the additive index formula and component "
            "variances; they must NOT be interpreted as independent feature importance or causal effects."
        ),
        "missing_data_rules": {
            "coverage_denominator": "Total ward area (EPSG:32643), never only observed cells.",
            "complete_rule": "All 4 dimensions available with complete underlying H3 coverage.",
            "partial_rule": "At least 3 of 4 dimensions available (weights transparently renormalized; disclosed via effective_weights and missing_dimensions).",
            "unavailable_rule": "Fewer than 3 dimensions available; marked Unavailable, never coerced to 0 or Low priority.",
        },
        "sensitivity_analysis": {
            "level_1_predefined_scenarios": PREDEFINED_WEIGHT_SCENARIOS,
            "level_2_monte_carlo": {
                "n_simulations": 5000,
                "seed": 42,
                "distribution": "Dirichlet(1, 1, 1, 1)",
                "uniform_role": "Broad uniform exploration of the weight simplex (not a formal worst-case optimisation).",
                "constrained_experiment": "Dirichlet(10, 10, 10, 10)",
                "constrained_seed": 142,
                "constrained_role": "Narrower perturbation concentrated around equal weighting (not a formal worst-case optimisation).",
                "caveat": (
                    "Dirichlet(1,1,1,1) is a broad uniform exploration of the weight simplex, and "
                    "Dirichlet(10,10,10,10) is a narrower perturbation concentrated around equal weighting; "
                    "neither is a formal worst-case optimisation or proof of objectively credible policy weights."
                ),
            },
            "level_3_climate_scenarios": {
                "ssps": ["ssp126", "ssp245", "ssp370", "ssp585"],
                "gcms": ["MPI-ESM1-2-HR", "MIROC6", "CNRM-CM6-1"],
                "caveat": "SSPs are exploratory climate pathways, not deterministic forecasts.",
            },
            "persisted_asset_summary": (
                {
                    "generated_at_utc": persisted.get("generated_at_utc"),
                    "reference_scenario": persisted.get("reference_scenario"),
                    "summary_stats": persisted.get("summary_stats"),
                }
                if persisted
                else None
            ),
        },
        "limitations": [
            "Decision-support index only; does not predict heat mortality, morbidity, or optimal municipal budgets.",
            "124 of 369 GBA wards are smaller than a typical H3 r8 cell (~0.737 km²) and carry an explicit resolution warning.",
            "CMIP6 native resolution (~4.5 km) does not provide independent ward-scale climate projections.",
            "WorldPop 2020 reflects baseline population density, not future demographic growth or census headcounts.",
            "Sensitivity analysis measures mathematical robustness to assumptions, not objective truth.",
        ],
    }
