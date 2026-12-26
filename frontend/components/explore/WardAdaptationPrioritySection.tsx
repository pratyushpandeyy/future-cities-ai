"use client";

import type {
  PriorityCategory,
  RankingRobustnessLevel,
  WardAdaptationPriorityDetailResponse,
} from "@/lib/api/adaptationPriorityClient";

interface WardAdaptationPrioritySectionProps {
  detail: WardAdaptationPriorityDetailResponse | null;
  loading: boolean;
  variant: "compact" | "full";
}

function categoryBadgeClass(cat: PriorityCategory): string {
  switch (cat) {
    case "Very High":
      return "border-rose-500/40 bg-rose-950/40 text-rose-200";
    case "High":
      return "border-orange-500/40 bg-orange-950/40 text-orange-200";
    case "Moderate":
      return "border-amber-500/40 bg-amber-950/40 text-amber-200";
    case "Low":
      return "border-slate-600 bg-slate-800/70 text-slate-200";
    default:
      return "border-slate-700 bg-slate-900 text-slate-400";
  }
}

function robustnessBadgeClass(level: RankingRobustnessLevel): string {
  switch (level) {
    case "high":
      return "border-emerald-500/30 bg-emerald-950/30 text-emerald-200";
    case "moderate":
      return "border-amber-500/40 bg-amber-950/40 text-amber-200";
    case "sensitive":
      return "border-rose-500/40 bg-rose-950/40 text-rose-200";
    default:
      return "border-slate-700 bg-slate-900 text-slate-400";
  }
}

const DIM_BAR_COLORS: Record<string, string> = {
  H: "bg-rose-500",
  E: "bg-violet-500",
  S: "bg-amber-500",
  A: "bg-teal-500",
};

export default function WardAdaptationPrioritySection({
  detail,
  loading,
  variant,
}: WardAdaptationPrioritySectionProps) {
  if (loading && !detail) {
    return (
      <section className={variant === "compact" ? "py-3.5" : "mt-8 border-t border-slate-800/80 pt-6"}>
        <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
          Adaptation Priority Index
        </h3>
        <p className="mt-2 text-xs text-slate-400">
          Loading 4-dimension priority &amp; sensitivity analysis...
        </p>
      </section>
    );
  }

  if (!detail) {
    return null;
  }

  const mc = detail.sensitivity_summary ?? null;
  const dimsOrder: Array<"H" | "E" | "S" | "A"> = ["H", "E", "S", "A"];
  const eligible = Math.max(detail.eligible_ward_count, 1);

  return (
    <section
      aria-label="Adaptation Priority Index and Sensitivity Analysis"
      className={variant === "compact" ? "py-3.5" : "mt-8 border-t border-slate-800/80 pt-6"}
    >
      {/* Header */}
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          {variant === "full" ? (
            <p className="font-mono text-[11px] uppercase tracking-wider text-rose-300/80">
              Decision-Support Index · 4 Non-Overlapping Dimensions
            </p>
          ) : null}
          <h3
            className={
              variant === "full"
                ? "mt-1 text-lg font-medium text-slate-100"
                : "text-xs font-semibold uppercase tracking-wider text-slate-300"
            }
          >
            Adaptation Priority Index (API)
          </h3>
        </div>
        <span
          className={`rounded border px-2 py-0.5 font-mono text-[10px] font-medium uppercase tracking-wider ${categoryBadgeClass(
            detail.priority_category,
          )}`}
        >
          {detail.priority_category}
        </span>
      </div>

      {/* Headline score + rank + completeness vs robustness */}
      <div className="mt-2.5 flex flex-wrap items-baseline justify-between gap-2">
        <div className="flex items-baseline gap-2">
          <span className="font-mono text-2xl font-semibold tabular-nums text-slate-50">
            {detail.priority_score !== null ? detail.priority_score.toFixed(1) : "Unavailable"}
          </span>
          {detail.priority_score !== null ? (
            <span className="font-mono text-xs text-slate-400">/ 100</span>
          ) : null}
        </div>
        {detail.baseline_rank !== null ? (
          <div className="text-right">
            <span className="block font-mono text-[11px] tabular-nums text-slate-300">
              Rank #{detail.baseline_rank}/{detail.eligible_ward_count} GBA
              {detail.corporation_rank !== null
                ? ` · #${detail.corporation_rank}/${detail.corporation_eligible_wards} ${detail.corporation}`
                : ""}
            </span>
            <span className="block font-mono text-[9px] text-slate-500">
              #1 = highest priority · Category uses fixed score bands (≥70 / 55–70 / 40–55 / &lt;40)
            </span>
          </div>
        ) : null}
      </div>

      <p className="mt-1.5 text-[11px] leading-4 text-slate-400">
        {detail.driver_summary}
      </p>

      {/* Separate Completeness vs Ranking Robustness Badges */}
      <div className="mt-2.5 flex flex-wrap items-center gap-2 font-mono text-[10px]">
        <span
          className={`rounded border px-1.5 py-0.5 uppercase tracking-wider ${
            detail.data_completeness === "complete"
              ? "border-emerald-500/30 bg-emerald-950/30 text-emerald-200"
              : detail.data_completeness === "partial"
                ? "border-amber-500/40 bg-amber-950/40 text-amber-200"
                : "border-slate-700 bg-slate-900 text-slate-400"
          }`}
        >
          Data: {detail.data_completeness}
        </span>
        <span
          className={`rounded border px-1.5 py-0.5 uppercase tracking-wider ${robustnessBadgeClass(
            detail.ranking_robustness,
          )}`}
        >
          Rank Stability: {detail.ranking_robustness}
        </span>
      </div>

      {detail.missing_dimensions.length > 0 ? (
        <p className="mt-1.5 text-[10px] text-amber-300/90">
          Missing dimensions: {detail.missing_dimensions.join(", ")}. Weights transparently
          renormalized over available dimensions.
        </p>
      ) : null}

      {/* 4 Dimension Bars & Contributions */}
      <div className="mt-3 space-y-2">
        {dimsOrder.map((k) => {
          const d = detail.dimensions[k];
          if (!d) return null;
          const pct = d.value !== null ? Math.max(0, Math.min(100, d.value)) : 0;
          return (
            <div key={k}>
              <div className="flex items-baseline justify-between gap-2 text-[11px]">
                <span className="text-slate-300">
                  <span className="font-mono text-slate-400">{k}</span> · {d.label}
                </span>
                <span className="font-mono tabular-nums text-slate-200">
                  {d.value !== null ? `${d.value.toFixed(1)}` : "Unavailable"}
                  {d.weighted_contribution !== null ? (
                    <span className="ml-1 text-[10px] text-slate-500">
                      (+{d.weighted_contribution.toFixed(1)})
                    </span>
                  ) : null}
                </span>
              </div>
              <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-slate-800/90">
                <div
                  className={`h-full rounded-full ${DIM_BAR_COLORS[k] ?? "bg-slate-400"}`}
                  style={{ width: `${pct}%` }}
                />
              </div>
            </div>
          );
        })}
      </div>

      {/* Adaptive Capacity Deficit Sub-components */}
      <div className="mt-2.5 rounded border border-slate-800/70 bg-[#0B111A]/80 px-2.5 py-2 text-[10px] text-slate-400">
        <span className="font-medium text-slate-300">Adaptive Capacity Deficit (A):</span>{" "}
        50% Green Cooling Deficit (
        {detail.adaptive_capacity_breakdown.green_cooling_deficit !== null
          ? detail.adaptive_capacity_breakdown.green_cooling_deficit.toFixed(1)
          : "N/A"}
        ) + 50% Walking Access Deficit (
        {detail.adaptive_capacity_breakdown.network_accessibility_deficit !== null
          ? detail.adaptive_capacity_breakdown.network_accessibility_deficit.toFixed(1)
          : "N/A"}
        ).
      </div>

      {/* Sensitivity Analysis Block */}
      <div className="mt-3.5 space-y-3 border-t border-slate-800/70 pt-3">
        <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-300">
          Sensitivity &amp; Robustness
        </p>

        {/* Monte Carlo Rank Distribution */}
        {mc && mc.median_rank !== null ? (
          <div className="rounded border border-slate-800/80 bg-[#0B111A]/80 p-2.5">
            <div className="flex flex-wrap items-baseline justify-between gap-2 text-[11px]">
              <span className="text-slate-300">
                Monte Carlo ({mc.n_simulations.toLocaleString()} Dirichlet runs)
              </span>
              <span className="font-mono text-[10px] tabular-nums text-slate-400">
                Top-20 freq:{" "}
                <strong className="text-slate-100">
                  {mc.top20_frequency !== null
                    ? `${Math.round(mc.top20_frequency * 100)}%`
                    : "—"}
                </strong>
              </span>
            </div>
            <div className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1 font-mono text-[10px] tabular-nums text-slate-400">
              <span>
                Median: <strong className="text-slate-100">#{mc.median_rank}</strong>
              </span>
              <span>
                P10–P90:{" "}
                <strong className="text-slate-100">
                  #{mc.p10_rank}–#{mc.p90_rank}
                </strong>
              </span>
              <span>
                Range: #{mc.best_rank}–#{mc.worst_rank}
              </span>
            </div>
            {/* Compact rank interval bar (rank 1 on left, rank 369 on right) */}
            {mc.p10_rank !== null && mc.p90_rank !== null ? (
              <div className="mt-2">
                <div className="relative h-2 w-full rounded-full bg-slate-800">
                  <div
                    className="absolute top-0 h-2 rounded-full bg-sky-500/60"
                    style={{
                      left: `${((mc.p10_rank - 1) / eligible) * 100}%`,
                      width: `${Math.max(
                        2,
                        ((mc.p90_rank - mc.p10_rank) / eligible) * 100,
                      )}%`,
                    }}
                  />
                  {detail.baseline_rank !== null ? (
                    <div
                      className="absolute -top-0.5 h-3 w-1 rounded bg-amber-300"
                      style={{
                        left: `${((detail.baseline_rank - 1) / eligible) * 100}%`,
                      }}
                      title={`Baseline rank #${detail.baseline_rank}`}
                    />
                  ) : null}
                </div>
                <div className="mt-0.5 flex justify-between font-mono text-[9px] text-slate-500">
                  <span>#1 (Highest)</span>
                  <span>P10–P90 interval · amber = baseline</span>
                  <span>#{eligible}</span>
                </div>
              </div>
            ) : null}
          </div>
        ) : null}

        {/* Level 1: 6 Predefined Weighting Scenarios */}
        {detail.weighting_scenarios.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-[10px] tabular-nums">
              <thead>
                <tr className="border-b border-slate-800 text-slate-400">
                  <th className="py-1 pr-2 font-medium">Weighting Scenario</th>
                  <th className="py-1 pr-2 text-right font-medium">Score</th>
                  <th className="py-1 pr-2 text-right font-medium">Rank</th>
                  <th className="py-1 text-right font-medium">Category</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60 font-mono">
                {detail.weighting_scenarios.map((s) => (
                  <tr
                    key={s.scenario_key}
                    className={
                      s.scenario_key === "equal_baseline"
                        ? "bg-slate-800/35 text-slate-100"
                        : "text-slate-300"
                    }
                  >
                    <td className="py-1 pr-2 font-sans">{s.label}</td>
                    <td className="py-1 pr-2 text-right">
                      {s.score !== null ? s.score.toFixed(1) : "—"}
                    </td>
                    <td className="py-1 pr-2 text-right">
                      {s.rank !== null ? `#${s.rank}` : "—"}
                      {s.rank_delta_vs_baseline !== null &&
                      s.scenario_key !== "equal_baseline" ? (
                        <span className="ml-1 text-slate-500">
                          ({s.rank_delta_vs_baseline >= 0 ? "+" : ""}
                          {s.rank_delta_vs_baseline})
                        </span>
                      ) : null}
                    </td>
                    <td className="py-1 text-right">{s.priority_category}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}

        {/* Level 3: 4-SSP Climate Scenario Sensitivity */}
        {detail.climate_scenario_sensitivity.length > 0 ? (
          <div className="overflow-x-auto">
            <p className="mb-1 text-[10px] font-medium uppercase tracking-wider text-slate-400">
              CMIP6 Pathway Sensitivity (2050 Apr · 3-GCM Range)
            </p>
            <table className="w-full border-collapse text-left text-[10px] tabular-nums">
              <thead>
                <tr className="border-b border-slate-800 text-slate-400">
                  <th className="py-1 pr-2 font-medium">SSP</th>
                  <th className="py-1 pr-2 text-right font-medium">API</th>
                  <th className="py-1 pr-2 text-right font-medium">3-GCM Range</th>
                  <th className="py-1 text-right font-medium">Rank</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60 font-mono">
                {detail.climate_scenario_sensitivity.map((c) => {
                  const isActive = c.ssp === (detail.resolved_ssp ?? detail.scenario);
                  return (
                    <tr
                      key={c.ssp}
                      className={
                        isActive ? "bg-emerald-950/25 text-slate-100" : "text-slate-300"
                      }
                    >
                      <td className="py-1 pr-2">{c.ssp_label}</td>
                      <td className="py-1 pr-2 text-right">
                        {c.score !== null ? c.score.toFixed(1) : "—"}
                      </td>
                      <td className="py-1 pr-2 text-right text-slate-400">
                        {c.gcm_min_score != null && c.gcm_max_score != null
                          ? `${c.gcm_min_score.toFixed(1)}–${c.gcm_max_score.toFixed(1)}`
                          : "—"}
                      </td>
                      <td className="py-1 text-right">
                        {c.rank !== null ? `#${c.rank}` : "—"}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : null}

        {/* Progressive Disclosure Methodology */}
        <details className="text-[10px] leading-4 text-slate-400">
          <summary className="cursor-pointer select-none font-medium text-slate-300 hover:text-slate-100">
            API methodology &amp; uncertainty notes
          </summary>
          <div className="mt-1.5 space-y-1.5">
            <p>
              <strong className="text-slate-300">Normative equal baseline:</strong>{" "}
              <code className="text-slate-300">0.25H + 0.25E + 0.25S + 0.25A</code> is an
              initial uncalibrated assumption (not empirically calibrated). Composite
              Thermal Vulnerability is excluded to prevent double counting.
            </p>
            <p>
              <strong className="text-slate-300">Proxies &amp; scope:</strong> Adaptive
              Capacity Deficit uses Green Cooling and OSM Walking Accessibility proxies
              (not direct heat-coping capacity). WorldPop density is contextual (not ward
              headcount). CMIP6 (~4.5 km) scenarios are future pathways, not deterministic
              or current heat-health predictions.
            </p>
            <p>
              <strong className="text-slate-300">Operational thresholds:</strong> Very High
              ≥ 70, High 55–70, Moderate 40–55, Low &lt; 40 (not empirically validated
              intervention cutoffs). Always inspect continuous scores and ranking
              robustness alongside category labels.
            </p>
            <p>
              <strong className="text-slate-300">Sensitivity caveats:</strong>{" "}
              Dirichlet(1,1,1,1) is a broad uniform exploration of the weight simplex and
              Dirichlet(10,10,10,10) is a narrower perturbation concentrated around equal
              weighting (neither is a formal worst-case optimisation or discovers
              objectively correct weights). Weighting sensitivity and CMIP6 scenario
              sensitivity are reported separately.
            </p>
          </div>
        </details>
      </div>
    </section>
  );
}
