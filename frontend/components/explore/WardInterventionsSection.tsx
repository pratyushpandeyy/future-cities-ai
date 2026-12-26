"use client";

import { useState } from "react";
import { AlertTriangle, ExternalLink } from "lucide-react";
import {
  formatTimeHorizonLabel,
  type EvidenceQuality,
  type SuitabilityCategory,
  type WardInterventionsResponse,
} from "@/lib/api/interventionsClient";

interface WardInterventionsSectionProps {
  data: WardInterventionsResponse | null;
  loading: boolean;
  variant: "compact" | "full";
}

function suitabilityBadgeClass(cat: SuitabilityCategory): string {
  switch (cat) {
    case "Strong candidate":
      return "border-emerald-500/40 bg-emerald-950/40 text-emerald-200";
    case "Potential candidate":
      return "border-sky-500/40 bg-sky-950/40 text-sky-200";
    case "Limited suitability":
      return "border-slate-700 bg-slate-900 text-slate-400";
    default:
      return "border-amber-500/40 bg-amber-950/40 text-amber-200";
  }
}

function evidenceBadgeClass(quality: EvidenceQuality): string {
  switch (quality) {
    case "high":
      return "text-emerald-300";
    case "moderate":
      return "text-sky-300";
    default:
      return "text-amber-300";
  }
}

function formatIndicatorValue(val: number | null, unit: string): string {
  if (val === null || !Number.isFinite(val)) return "Unavailable";
  if (unit.includes("fraction")) return `${(val * 100).toFixed(1)}%`;
  if (unit.includes("metres")) return `${Math.round(val)} m`;
  if (unit.includes("°C")) return `${val >= 0 ? "+" : ""}${val.toFixed(2)} °C`;
  return val.toFixed(1);
}

export default function WardInterventionsSection({
  data,
  loading,
  variant,
}: WardInterventionsSectionProps) {
  const [showAll, setShowAll] = useState(variant === "full");

  if (loading && !data) {
    return (
      <section
        className={
          variant === "compact"
            ? "py-3.5"
            : "mt-8 border-t border-slate-800/80 pt-6"
        }
      >
        <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
          Intervention Intelligence
        </h3>
        <p className="mt-2 text-xs text-slate-400">
          Screening evidence-backed adaptation candidates...
        </p>
      </section>
    );
  }

  if (!data) return null;

  const visibleItems =
    variant === "compact" && !showAll
      ? data.interventions.slice(0, 5)
      : data.interventions;

  return (
    <section
      aria-label="Ward Intervention Intelligence"
      className={
        variant === "compact"
          ? "py-3.5"
          : "mt-8 border-t border-slate-800/80 pt-6"
      }
    >
      {/* Header */}
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          {variant === "full" ? (
            <p className="font-mono text-[11px] uppercase tracking-wider text-emerald-300/80">
              Evidence-Backed Screening · {data.library_version}
            </p>
          ) : null}
          <h3
            className={
              variant === "full"
                ? "mt-1 text-lg font-medium text-slate-100"
                : "text-xs font-semibold uppercase tracking-wider text-slate-300"
            }
          >
            Intervention Intelligence
          </h3>
        </div>
        <span className="font-mono text-[10px] text-slate-400 tabular-nums">
          {data.suitability_counts["Strong candidate"] ?? 0} strong ·{" "}
          {data.suitability_counts["Potential candidate"] ?? 0} potential
        </span>
      </div>

      {/* Explicit Suitability vs Effectiveness vs Feasibility Disclosure */}
      <div className="mt-2 rounded border border-slate-800 bg-[#0B111A]/85 px-2.5 py-2 text-[10px] leading-4 text-slate-400">
        <strong className="text-slate-200">Screening only:</strong>{" "}
        <span className="text-emerald-200/90">Suitability</span> measures alignment with
        observed ward indicators — it does <strong className="text-slate-300">not</strong>{" "}
        quantify cooling effectiveness (°C reduction) or confirm engineering/land feasibility.
      </div>

      {/* Partial-data / small-ward reminders */}
      {data.ward_data_completeness === "partial" || data.is_small_ward_sub_h3_r8 ? (
        <div className="mt-2 flex items-start gap-2 rounded border border-amber-500/35 bg-amber-950/25 px-2.5 py-1.5 text-[10px] leading-4 text-amber-200/90">
          <AlertTriangle size={12} className="mt-0.5 shrink-0 text-amber-300" />
          <span>
            {data.is_small_ward_sub_h3_r8
              ? "Small ward (<0.737 km²): H3 r8 indicators are spatially smoothed. "
              : ""}
            {data.ward_data_completeness === "partial"
              ? "Partial H3 coverage in this ward: verify local conditions before shortlisting."
              : ""}
          </span>
        </div>
      ) : null}

      {/* Scannable Intervention List with Progressive Disclosure */}
      <div className="mt-3 divide-y divide-slate-800/70 rounded border border-slate-800/80 bg-[#0B111A]/60">
        {visibleItems.map((item) => {
          const primaryReason =
            item.reasons_for_suitability[0] ??
            item.reasons_against_suitability[0] ??
            item.problem_addressed;
          return (
            <details key={item.intervention_id} className="group px-3 py-2.5">
              <summary className="cursor-pointer list-none">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0 flex-1">
                    <p className="text-xs font-medium text-slate-100 group-hover:text-white">
                      {item.name}
                    </p>
                    <p className="mt-0.5 font-mono text-[10px] text-slate-400">
                      {item.category} · {formatTimeHorizonLabel(item.indicative_time_horizon)} (indicative) ·{" "}
                      <span className={evidenceBadgeClass(item.evidence_quality)}>
                        Confidence: {item.evidence_confidence ?? item.evidence_quality}
                      </span>
                      {" · "}
                      <span className="text-amber-300/80">
                        Feasibility: Unverified
                      </span>
                    </p>
                  </div>
                  <div className="flex shrink-0 items-center gap-1.5">
                    {typeof item.suitability_score === "number" ? (
                      <span
                        title={item.suitability_score_note}
                        className="rounded border border-slate-700 bg-slate-900/90 px-1.5 py-0.5 font-mono text-[10px] font-semibold tabular-nums text-slate-100"
                      >
                        {item.suitability_score.toFixed(1)}
                      </span>
                    ) : null}
                    <span
                      className={`rounded border px-1.5 py-0.5 font-mono text-[9px] font-medium uppercase tracking-wider ${suitabilityBadgeClass(
                        item.suitability_category,
                      )}`}
                    >
                      {item.suitability_category}
                    </span>
                  </div>
                </div>
                <p className="mt-1.5 text-[11px] leading-4 text-slate-300">
                  {primaryReason}
                </p>
                {item.lower_rank_explanation ? (
                  <p className="mt-1 text-[10px] leading-4 text-slate-400">
                    {item.lower_rank_explanation}
                  </p>
                ) : null}
                <p className="mt-1 font-mono text-[10px] text-slate-500 group-open:hidden">
                  Click to inspect score breakdown, constraints &amp; missing feasibility data →
                </p>
              </summary>

              {/* Expanded Evidence & Implementation Details */}
              <div className="mt-3 space-y-2.5 border-t border-slate-800/70 pt-2.5 text-[11px] leading-4">
                {/* Explicit Separation: Confidence & Feasibility */}
                {item.evidence_confidence_rationale ? (
                  <div className="rounded border border-slate-800 bg-slate-950/70 px-2.5 py-1.5 text-[10px] text-slate-300">
                    <p>
                      <strong className="text-slate-100">Evidence confidence ({item.evidence_confidence}):</strong>{" "}
                      {item.evidence_confidence_rationale}
                    </p>
                    <p className="mt-0.5 text-amber-200/85">
                      <strong>Implementation feasibility:</strong> Unverified — requires local site, tenure, and engineering audits.
                    </p>
                  </div>
                ) : null}

                {/* Transparent Intervention-Specific Score Breakdown */}
                {item.scoring_breakdown && item.scoring_breakdown.length > 0 ? (
                  <div>
                    <p className="font-mono text-[10px] uppercase tracking-wider text-slate-500">
                      Intervention-Specific Score Breakdown
                    </p>
                    <ul className="mt-1 space-y-1 text-[10px]">
                      {item.scoring_breakdown.map((f, idx) => (
                        <li
                          key={`${f.indicator_key}-${idx}`}
                          className="flex items-start justify-between gap-2 rounded bg-slate-950/60 px-2 py-1"
                        >
                          <span className="text-slate-300">{f.rationale}</span>
                          <span
                            className={`shrink-0 font-mono font-semibold tabular-nums ${
                              f.direction === "negative_penalty"
                                ? "text-rose-300"
                                : "text-emerald-300"
                            }`}
                          >
                            {f.contribution >= 0 ? `+${f.contribution.toFixed(1)}` : f.contribution.toFixed(1)}
                          </span>
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}

                {/* Supporting Ward Indicators */}
                <div>
                  <p className="font-mono text-[10px] uppercase tracking-wider text-slate-400">
                    Supporting Ward Indicators
                  </p>
                  <div className="mt-1 flex flex-wrap gap-1.5">
                    {item.supporting_indicators.map((ind) => (
                      <span
                        key={ind.indicator_key}
                        className="rounded border border-slate-800 bg-[#0F1622] px-2 py-0.5 font-mono text-[10px] text-slate-200 tabular-nums"
                      >
                        {ind.label}: {formatIndicatorValue(ind.value, ind.unit)}
                      </span>
                    ))}
                  </div>
                </div>

                {/* Reasons For & Against */}
                {item.reasons_for_suitability.length > 0 ? (
                  <div>
                    <p className="font-mono text-[10px] uppercase tracking-wider text-emerald-300/80">
                      Why Suitable Here
                    </p>
                    <ul className="mt-1 list-disc space-y-0.5 pl-4 text-slate-300">
                      {item.reasons_for_suitability.map((r, idx) => (
                        <li key={idx}>{r}</li>
                      ))}
                    </ul>
                  </div>
                ) : null}

                {item.reasons_against_suitability.length > 0 ? (
                  <div>
                    <p className="font-mono text-[10px] uppercase tracking-wider text-amber-300/80">
                      Constraints &amp; Caveats
                    </p>
                    <ul className="mt-1 list-disc space-y-0.5 pl-4 text-slate-400">
                      {item.reasons_against_suitability.map((r, idx) => (
                        <li key={idx}>{r}</li>
                      ))}
                    </ul>
                  </div>
                ) : null}

                {/* Implementation Considerations */}
                <div className="grid gap-2 rounded border border-slate-800/70 bg-[#0F1622]/70 p-2 text-[10px] text-slate-300 sm:grid-cols-2">
                  <div>
                    <p className="font-semibold text-slate-200">Land &amp; Space</p>
                    <p className="mt-0.5 text-slate-400">
                      {item.implementation_considerations.land_and_space_requirements}
                    </p>
                  </div>
                  <div>
                    <p className="font-semibold text-slate-200">Co-benefits &amp; Trade-offs</p>
                    <p className="mt-0.5 text-slate-400">
                      {(item.implementation_considerations.potential_co_benefits ?? [])[0]}
                    </p>
                    {(item.implementation_considerations.potential_trade_offs ?? [])[0] ? (
                      <p className="mt-1 text-amber-200/80">
                        Trade-off:{" "}
                        {(item.implementation_considerations.potential_trade_offs ?? [])[0]}
                      </p>
                    ) : null}
                  </div>
                </div>

                {/* Missing Information Required Before Decision */}
                <div>
                  <p className="font-mono text-[10px] uppercase tracking-wider text-rose-300/80">
                    Missing Information Required Before Decision
                  </p>
                  <ul className="mt-1 list-disc space-y-0.5 pl-4 text-slate-400">
                    {item.missing_information.map((m, idx) => (
                      <li key={idx}>{m}</li>
                    ))}
                  </ul>
                </div>

                {/* Institutional Evidence Sources */}
                <div>
                  <p className="font-mono text-[10px] uppercase tracking-wider text-slate-400">
                    Evidence Provenance ({item.evidence_sources.length} sources)
                  </p>
                  <ul className="mt-1 space-y-1">
                    {item.evidence_sources.map((src, idx) => (
                      <li key={idx} className="text-[10px] text-slate-400">
                        <a
                          href={src.url_or_doi}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 font-medium text-sky-300 hover:underline"
                        >
                          <span>
                            {src.publisher_or_authors} ({src.publication_year}) — {src.title}
                          </span>
                          <ExternalLink size={10} className="shrink-0" />
                        </a>
                        <p className="mt-0.5 text-slate-500">
                          {src.what_evidence_establishes}
                        </p>
                      </li>
                    ))}
                  </ul>
                </div>
              </div>
            </details>
          );
        })}
      </div>

      {variant === "compact" && data.interventions.length > 5 ? (
        <button
          type="button"
          onClick={() => setShowAll((v) => !v)}
          className="mt-2 w-full rounded border border-slate-800 bg-[#0B111A] py-1.5 text-[11px] font-medium text-slate-300 hover:border-slate-700 hover:text-slate-100"
        >
          {showAll
            ? "Show top 5 candidates"
            : `Show all ${data.interventions.length} screened interventions`}
        </button>
      ) : null}
    </section>
  );
}
