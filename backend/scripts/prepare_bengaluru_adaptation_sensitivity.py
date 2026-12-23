"""Offline preprocessing script for Stage 7 Adaptation Prioritisation sensitivity analysis.

Generates checksum-verified deployment assets under:
  backend/data/deployment/bengaluru_adaptation_priority/
    - bengaluru_gba_adaptation_sensitivity_v1.json
    - manifest.json

Runs:
  - Level 1: 6 predefined weighting scenarios + Spearman, top-20 overlap, top-20 Jaccard.
  - Level 2: 5,000 reproducible Dirichlet(1,1,1,1) Monte Carlo simulations (seed=42)
             plus 5,000 constrained Dirichlet(10,10,10,10) simulations (seed=142).
  - Level 3: 4-SSP climate-scenario sensitivity (ssp126, ssp245, ssp370, ssp585) at
             2050 Month 4 (3-GCM ensemble median + individual GCM min/max score bounds).
  - Scientific sanity diagnostics printed to stdout and stored in summary_stats.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time
from typing import Any

import numpy as np

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.services.adaptation_prioritisation import (  # noqa: E402
    DEFAULT_SENSITIVITY_DIR,
    DEFAULT_WEIGHTS,
    METHODOLOGY_VERSION,
    PREDEFINED_WEIGHT_SCENARIOS,
    SENSITIVITY_ASSET_FILENAME,
    SENSITIVITY_MANIFEST_FILENAME,
    _extract_ward_dimensions_from_grid_item,
    classify_priority_category,
    compute_spearman_correlation,
    compute_top_k_overlap_and_jaccard,
    compute_weighted_priority_score,
    rank_scores_descending,
    run_dirichlet_monte_carlo,
)
from app.services.urban_ward_aggregation import (  # noqa: E402
    get_urban_ward_grid_scores,
)

SSPS = ("ssp126", "ssp245", "ssp370", "ssp585")
SSP_LABELS = {
    "ssp126": "SSP1-2.6",
    "ssp245": "SSP2-4.5",
    "ssp370": "SSP3-7.0",
    "ssp585": "SSP5-8.5",
}
GCMS = ("MPI-ESM1-2-HR", "MIROC6", "CNRM-CM6-1")
REF_YEAR = 2050
REF_MONTH = 4
REF_SSP = "ssp245"
N_SIMULATIONS = 5000
SEED_UNIFORM = 42
SEED_CONSTRAINED = 142


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_sensitivity_asset(
    output_dir: Path = DEFAULT_SENSITIVITY_DIR,
) -> dict[str, Any]:
    started = time.perf_counter()
    output_dir.mkdir(parents=True, exist_ok=True)

    # 1. Reference scenario (SSP2-4.5, 2050, April, 3-GCM ensemble median)
    ref_grid = get_urban_ward_grid_scores(
        year=REF_YEAR,
        scenario=REF_SSP,
        model=None,
        month=REF_MONTH,
        corporation=None,
    )
    ward_uids = [w.gba_ward_uid for w in ref_grid.wards]
    ward_meta = {w.gba_ward_uid: w for w in ref_grid.wards}

    dim_rows: list[list[float]] = []
    dims_by_uid: dict[str, dict[str, float | None]] = {}
    statuses_by_uid: dict[str, dict[str, str]] = {}
    baseline_scores: dict[str, float | None] = {}
    completeness_by_uid: dict[str, str] = {}

    for item in ref_grid.wards:
        dims, statuses, _ = _extract_ward_dimensions_from_grid_item(item)
        score, comp_status, _, _ = compute_weighted_priority_score(
            dims, statuses, DEFAULT_WEIGHTS
        )
        dims_by_uid[item.gba_ward_uid] = dims
        statuses_by_uid[item.gba_ward_uid] = statuses
        baseline_scores[item.gba_ward_uid] = score
        completeness_by_uid[item.gba_ward_uid] = comp_status
        dim_rows.append(
            [
                float(dims["H"]) if dims["H"] is not None else float("nan"),
                float(dims["E"]) if dims["E"] is not None else float("nan"),
                float(dims["S"]) if dims["S"] is not None else float("nan"),
                float(dims["A"]) if dims["A"] is not None else float("nan"),
            ]
        )

    dim_matrix = np.array(dim_rows, dtype=np.float64)
    baseline_ranks = rank_scores_descending(baseline_scores)

    # 2. Level 1: 6 predefined weighting scenarios
    level1_stability: dict[str, dict[str, Any]] = {}
    for scen_key, scen_def in PREDEFINED_WEIGHT_SCENARIOS.items():
        s_scores: dict[str, float | None] = {}
        for uid in ward_uids:
            val, _, _, _ = compute_weighted_priority_score(
                dims_by_uid[uid], statuses_by_uid[uid], scen_def["weights"]  # type: ignore[arg-type]
            )
            s_scores[uid] = val
        s_ranks = rank_scores_descending(s_scores)
        sp = compute_spearman_correlation(baseline_ranks, s_ranks)
        ov, jac = compute_top_k_overlap_and_jaccard(baseline_ranks, s_ranks, k=20)
        level1_stability[scen_key] = {
            "label": scen_def["label"],
            "weights": scen_def["weights"],
            "spearman_vs_baseline": sp,
            "top20_overlap": ov,
            "top20_jaccard": jac,
        }

    # 3. Level 2: 5,000-run Dirichlet Monte Carlo (uniform + constrained)
    mc_t0 = time.perf_counter()
    mc_uniform = run_dirichlet_monte_carlo(
        ward_uids=ward_uids,
        dim_matrix=dim_matrix,
        n_simulations=N_SIMULATIONS,
        seed=SEED_UNIFORM,
        alpha=(1.0, 1.0, 1.0, 1.0),
    )
    mc_constrained = run_dirichlet_monte_carlo(
        ward_uids=ward_uids,
        dim_matrix=dim_matrix,
        n_simulations=N_SIMULATIONS,
        seed=SEED_CONSTRAINED,
        alpha=(10.0, 10.0, 10.0, 10.0),
    )
    mc_elapsed_ms = round((time.perf_counter() - mc_t0) * 1000.0, 1)

    # 4. Level 3: 4-SSP + 3-GCM climate-scenario sensitivity
    clim_per_ward: dict[str, list[dict[str, Any]]] = {uid: [] for uid in ward_uids}
    ssp_ranks_map: dict[str, dict[str, int | None]] = {}
    ssp_scores_map: dict[str, dict[str, float | None]] = {}
    gcm_max_spread_list: list[float] = []

    for ssp in SSPS:
        ens_grid = get_urban_ward_grid_scores(
            year=REF_YEAR, scenario=ssp, model=None, month=REF_MONTH, corporation=None
        )
        gcm_grids = [
            get_urban_ward_grid_scores(
                year=REF_YEAR, scenario=ssp, model=gcm, month=REF_MONTH, corporation=None
            )
            for gcm in GCMS
        ]
        gcm_scores_by_uid: dict[str, list[float]] = {uid: [] for uid in ward_uids}
        for gg in gcm_grids:
            for item in gg.wards:
                dims, statuses, _ = _extract_ward_dimensions_from_grid_item(item)
                sc, _, _, _ = compute_weighted_priority_score(
                    dims, statuses, DEFAULT_WEIGHTS
                )
                if sc is not None:
                    gcm_scores_by_uid[item.gba_ward_uid].append(sc)

        ens_scores: dict[str, float | None] = {}
        ens_items_by_uid = {w.gba_ward_uid: w for w in ens_grid.wards}
        for item in ens_grid.wards:
            dims, statuses, _ = _extract_ward_dimensions_from_grid_item(item)
            sc, _, _, _ = compute_weighted_priority_score(
                dims, statuses, DEFAULT_WEIGHTS
            )
            ens_scores[item.gba_ward_uid] = sc
        ens_ranks = rank_scores_descending(ens_scores)
        ssp_scores_map[ssp] = ens_scores
        ssp_ranks_map[ssp] = ens_ranks

        for uid in ward_uids:
            item = ens_items_by_uid[uid]
            g_list = gcm_scores_by_uid[uid]
            g_min = round(min(g_list), 2) if g_list else None
            g_max = round(max(g_list), 2) if g_list else None
            if g_min is not None and g_max is not None:
                gcm_max_spread_list.append(round(g_max - g_min, 2))
            clim_per_ward[uid].append(
                {
                    "ssp": ssp,
                    "ssp_label": SSP_LABELS[ssp],
                    "score": ens_scores[uid],
                    "rank": ens_ranks[uid],
                    "priority_category": classify_priority_category(ens_scores[uid]),
                    "heat_hazard_score": item.heat_hazard_score,
                    "cmip6_tmax_c": item.cmip6_tmax_c,
                    "gcm_min_score": g_min,
                    "gcm_max_score": g_max,
                }
            )

    ward_clim_summaries: dict[str, dict[str, Any]] = {}
    consistently_high: list[str] = []
    risers: list[tuple[float, str]] = []
    rank_shifters: list[tuple[int, str]] = []

    for uid in ward_uids:
        rows = clim_per_ward[uid]
        scores_valid = [r["score"] for r in rows if r["score"] is not None]
        ranks_valid = [r["rank"] for r in rows if r["rank"] is not None]
        cats = [r["priority_category"] for r in rows]
        s126 = ssp_scores_map["ssp126"].get(uid)
        s585 = ssp_scores_map["ssp585"].get(uid)
        delta_585_126 = (
            round(s585 - s126, 2) if s126 is not None and s585 is not None else None
        )
        rank_span = (max(ranks_valid) - min(ranks_valid)) if ranks_valid else None
        is_cons_high = bool(cats) and all(c in ("Very High", "High") for c in cats)
        if is_cons_high:
            consistently_high.append(uid)
        if delta_585_126 is not None:
            risers.append((delta_585_126, uid))
        if rank_span is not None:
            rank_shifters.append((rank_span, uid))

        ward_clim_summaries[uid] = {
            "score_delta_ssp585_vs_ssp126": delta_585_126,
            "rank_span_across_ssps": rank_span,
            "consistently_high_or_very_high": is_cons_high,
            "min_ssp_score": min(scores_valid) if scores_valid else None,
            "max_ssp_score": max(scores_valid) if scores_valid else None,
        }

    risers.sort(key=lambda t: (-t[0], t[1]))
    rank_shifters.sort(key=lambda t: (-t[0], t[1]))

    # 5. Scientific sanity checks
    valid_scores = [v for v in baseline_scores.values() if v is not None]
    small_scores = [
        baseline_scores[u]
        for u in ward_uids
        if ward_meta[u].is_small_ward_sub_h3_r8 and baseline_scores[u] is not None
    ]
    normal_scores = [
        baseline_scores[u]
        for u in ward_uids
        if not ward_meta[u].is_small_ward_sub_h3_r8 and baseline_scores[u] is not None
    ]
    complete_scores = [
        baseline_scores[u]
        for u in ward_uids
        if completeness_by_uid[u] == "complete" and baseline_scores[u] is not None
    ]
    partial_scores = [
        baseline_scores[u]
        for u in ward_uids
        if completeness_by_uid[u] == "partial" and baseline_scores[u] is not None
    ]

    # Component correlations with baseline API
    comp_corrs: dict[str, float | None] = {}
    for idx, dim_k in enumerate(("H", "E", "S", "A")):
        xs = []
        ys = []
        for i, uid in enumerate(ward_uids):
            if baseline_scores[uid] is not None and np.isfinite(dim_matrix[i, idx]):
                xs.append(float(dim_matrix[i, idx]))
                ys.append(float(baseline_scores[uid]))  # type: ignore[arg-type]
        if len(xs) >= 3 and np.std(xs) > 0 and np.std(ys) > 0:
            comp_corrs[dim_k] = round(float(np.corrcoef(xs, ys)[0, 1]), 4)
        else:
            comp_corrs[dim_k] = None

    robustness_counts = {"high": 0, "moderate": 0, "sensitive": 0}
    for w_mc in mc_uniform.values():
        robustness_counts[w_mc["ranking_robustness"]] += 1

    cat_counts = {"Very High": 0, "High": 0, "Moderate": 0, "Low": 0, "Unavailable": 0}
    for v in baseline_scores.values():
        cat_counts[classify_priority_category(v)] += 1

    ssp_spearman_585_vs_126 = compute_spearman_correlation(
        ssp_ranks_map["ssp126"], ssp_ranks_map["ssp585"]
    )
    ssp_ov, ssp_jac = compute_top_k_overlap_and_jaccard(
        ssp_ranks_map["ssp126"], ssp_ranks_map["ssp585"], k=20
    )

    summary_stats = {
        "ward_count": len(ward_uids),
        "eligible_ward_count": len(valid_scores),
        "complete_ward_count": len(complete_scores),
        "partial_ward_count": len(partial_scores),
        "unavailable_ward_count": len(ward_uids) - len(valid_scores),
        "category_counts": cat_counts,
        "score_distribution": {
            "min": round(min(valid_scores), 2),
            "p25": round(float(np.percentile(valid_scores, 25)), 2),
            "median": round(float(np.median(valid_scores)), 2),
            "mean": round(float(np.mean(valid_scores)), 2),
            "p75": round(float(np.percentile(valid_scores, 75)), 2),
            "max": round(max(valid_scores), 2),
            "std": round(float(np.std(valid_scores)), 2),
        },
        "component_correlations_with_api": comp_corrs,
        "small_vs_normal_mean_score": {
            "small_ward_mean": round(float(np.mean(small_scores)), 2) if small_scores else None,
            "small_ward_count": len(small_scores),
            "normal_ward_mean": round(float(np.mean(normal_scores)), 2) if normal_scores else None,
            "normal_ward_count": len(normal_scores),
        },
        "complete_vs_partial_mean_score": {
            "complete_mean": round(float(np.mean(complete_scores)), 2) if complete_scores else None,
            "partial_mean": round(float(np.mean(partial_scores)), 2) if partial_scores else None,
        },
        "monte_carlo_robustness_counts": robustness_counts,
        "monte_carlo_runtime_ms": mc_elapsed_ms,
        "climate_scenario_summary": {
            "ssp126_vs_ssp585_spearman": ssp_spearman_585_vs_126,
            "ssp126_vs_ssp585_top20_overlap": ssp_ov,
            "ssp126_vs_ssp585_top20_jaccard": ssp_jac,
            "consistently_high_or_very_high_count": len(consistently_high),
            "mean_gcm_score_spread": round(float(np.mean(gcm_max_spread_list)), 2)
            if gcm_max_spread_list
            else None,
            "max_gcm_score_spread": round(max(gcm_max_spread_list), 2)
            if gcm_max_spread_list
            else None,
            "top_5_ssp585_risers": [
                {"gba_ward_uid": u, "ward_name": ward_meta[u].ward_name, "score_delta": d}
                for d, u in risers[:5]
            ],
            "top_5_rank_shifters": [
                {"gba_ward_uid": u, "ward_name": ward_meta[u].ward_name, "rank_span": sp}
                for sp, u in rank_shifters[:5]
            ],
        },
    }

    generated_at = datetime.now(timezone.utc).isoformat()
    payload: dict[str, Any] = {
        "methodology_version": METHODOLOGY_VERSION,
        "generated_at_utc": generated_at,
        "reference_scenario": {
            "ssp": REF_SSP,
            "year": REF_YEAR,
            "month": REF_MONTH,
            "model": "ensemble_median",
        },
        "level1_predefined_stability": level1_stability,
        "monte_carlo_uniform": {
            "n_simulations": N_SIMULATIONS,
            "seed": SEED_UNIFORM,
            "distribution": "Dirichlet(1, 1, 1, 1)",
            "per_ward": mc_uniform,
        },
        "monte_carlo_constrained": {
            "n_simulations": N_SIMULATIONS,
            "seed": SEED_CONSTRAINED,
            "distribution": "Dirichlet(10, 10, 10, 10)",
            "per_ward": mc_constrained,
        },
        "climate_scenario_sensitivity": {
            "year": REF_YEAR,
            "month": REF_MONTH,
            "ssps": list(SSPS),
            "gcms": list(GCMS),
            "per_ward": clim_per_ward,
            "ward_summaries": ward_clim_summaries,
        },
        "summary_stats": summary_stats,
    }

    asset_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    asset_sha = _sha256_bytes(asset_bytes)
    asset_path = output_dir / SENSITIVITY_ASSET_FILENAME
    asset_path.write_bytes(asset_bytes)

    manifest = {
        "methodology_version": METHODOLOGY_VERSION,
        "generated_at_utc": generated_at,
        "asset": {
            "filename": SENSITIVITY_ASSET_FILENAME,
            "sha256": asset_sha,
            "size_bytes": len(asset_bytes),
        },
        "n_simulations": N_SIMULATIONS,
        "seed_uniform": SEED_UNIFORM,
        "seed_constrained": SEED_CONSTRAINED,
        "summary_stats": summary_stats,
    }
    manifest_path = output_dir / SENSITIVITY_MANIFEST_FILENAME
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    total_ms = round((time.perf_counter() - started) * 1000.0, 1)
    print(f"[OK] Wrote {asset_path} ({len(asset_bytes) / 1024:.1f} KB, sha256={asset_sha[:12]}...) in {total_ms} ms")
    print(json.dumps(summary_stats, indent=2))
    print("\nLevel 1 Stability vs Equal Baseline:")
    print(json.dumps(level1_stability, indent=2))
    return payload


if __name__ == "__main__":
    build_sensitivity_asset()
