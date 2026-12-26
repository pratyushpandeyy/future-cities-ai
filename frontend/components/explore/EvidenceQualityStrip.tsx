"use client";

import { AlertTriangle, ShieldCheck } from "lucide-react";
import type {
  EpistemicClass,
} from "@/components/map/mapLayerRegistry";
import type {
  RankingRobustnessLevel,
  WardCompletenessStatus,
} from "@/lib/api";

export interface EvidenceCategoryCompleteness {
  label: string;
  status: WardCompletenessStatus;
  coverageFraction?: number | null;
  detail?: string;
}

export interface EvidenceQualityStripProps {
  /** Primary epistemic classes represented in this view */
  evidenceTypes: readonly EpistemicClass[];
  /** Area coverage fraction (0..1) where applicable */
  coverageFraction?: number | null;
  completenessStatus?: WardCompletenessStatus | null;
  /** Per-category completeness breakdown so overall partial status is explicitly explained */
  categoryCompleteness?: EvidenceCategoryCompleteness[];
  /** Small-ward (<0.737 km²) H3 r8 spatial smoothing flag */
  isSmallWard?: boolean;
  /** Verified Stage 7.1 Monte Carlo rank sensitivity across 5,000 Dirichlet draws */
  rankingRobustness?: RankingRobustnessLevel | null;
  p10Rank?: number | null;
  p90Rank?: number | null;
  top20Frequency?: number | null;
  /** CMIP6 3-GCM subset spread */
  cmip6TmaxMedian?: number | null;
  cmip6TmaxMin?: number | null;
  cmip6TmaxMax?: number | null;
  cmip6GcmCount?: number | null;
  /** Whether Track B ΔLST limitation note should be included */
  includeTrackBNote?: boolean;
  /** Compact mode for drawers vs. wider strip for full dossier */
  variant?: "compact" | "full";
}

const EPISTEMIC_BADGE_CLASSES: Record<EpistemicClass, string> = {
  "Measured Remote Sensing":
    "border-emerald-500/35 bg-emerald-950/35 text-emerald-200",
  "Modelled ML": "border-amber-500/35 bg-amber-950/35 text-amber-200",
  "Projected Climate": "border-orange-500/35 bg-orange-950/35 text-orange-200",
  Proxy: "border-sky-500/35 bg-sky-950/35 text-sky-200",
  "Normative Index": "border-rose-500/35 bg-rose-950/35 text-rose-200",
  "Vector Basemap": "border-slate-700 bg-slate-900 text-slate-300",
  Administrative: "border-slate-700 bg-slate-900 text-slate-300",
};

function completenessStyle(status: WardCompletenessStatus): string {
  if (status === "complete") {
    return "border-emerald-500/35 bg-emerald-950/35 text-emerald-200";
  }
  if (status === "partial") {
    return "border-amber-500/40 bg-amber-950/40 text-amber-200";
  }
  return "border-slate-700 bg-slate-900 text-slate-400";
}

function robustnessStyle(level: RankingRobustnessLevel): string {
  if (level === "high") {
    return "border-emerald-500/35 bg-emerald-950/35 text-emerald-200";
  }
  if (level === "moderate") {
    return "border-amber-500/40 bg-amber-950/40 text-amber-200";
  }
  if (level === "sensitive") {
    return "border-rose-500/40 bg-rose-950/40 text-rose-200";
  }
  return "border-slate-700 bg-slate-900 text-slate-400";
}

export default function EvidenceQualityStrip({
  evidenceTypes,
  coverageFraction = null,
  completenessStatus = null,
  categoryCompleteness,
  isSmallWard = false,
  rankingRobustness = null,
  p10Rank = null,
  p90Rank = null,
  top20Frequency = null,
  cmip6TmaxMedian = null,
  cmip6TmaxMin = null,
  cmip6TmaxMax = null,
  cmip6GcmCount = null,
  includeTrackBNote = false,
  variant = "compact",
}: EvidenceQualityStripProps) {
  const hasMcInterval =
    p10Rank !== null &&
    p90Rank !== null &&
    Number.isFinite(p10Rank) &&
    Number.isFinite(p90Rank);

  const hasCmip6Spread =
    cmip6TmaxMin !== null &&
    cmip6TmaxMax !== null &&
    Number.isFinite(cmip6TmaxMin) &&
    Number.isFinite(cmip6TmaxMax);

  return (
    <section
      aria-label="Evidence quality and uncertainty summary"
      className={
        variant === "full"
          ? "mt-6 rounded border border-slate-800/90 bg-[#0B111A]/90 p-4"
          : "rounded border border-slate-800/80 bg-[#0B111A]/85 p-3"
      }
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1.5">
          <ShieldCheck size={13} className="text-emerald-400" />
          <h3 className="font-mono text-[10px] font-semibold uppercase tracking-wider text-slate-200">
            Evidence Quality &amp; Uncertainty
          </h3>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {coverageFraction !== null && Number.isFinite(coverageFraction) ? (
            <span className="font-mono text-[10px] tabular-nums text-slate-400">
              {categoryCompleteness && categoryCompleteness.length > 0
                ? `Min. category coverage ${Math.round(coverageFraction * 100)}%`
                : `Coverage ${Math.round(coverageFraction * 100)}%`}
            </span>
          ) : null}
          {completenessStatus ? (
            <span
              className={`rounded border px-1.5 py-0.5 font-mono text-[9px] uppercase tracking-wider ${completenessStyle(
                completenessStatus,
              )}`}
            >
              Overall: {completenessStatus}
            </span>
          ) : null}
        </div>
      </div>

      {/* Category-level completeness breakdown (prevents apparent 100% vs PARTIAL contradiction) */}
      {categoryCompleteness && categoryCompleteness.length > 0 ? (
        <div className="mt-2.5 flex flex-wrap gap-1.5">
          {categoryCompleteness.map((cat) => (
            <span
              key={cat.label}
              title={cat.detail}
              className={`rounded border px-1.5 py-0.5 font-mono text-[9px] tabular-nums ${completenessStyle(
                cat.status,
              )}`}
            >
              {cat.label}: {cat.status}
              {cat.coverageFraction !== null &&
              cat.coverageFraction !== undefined &&
              Number.isFinite(cat.coverageFraction)
                ? ` (${Math.round(cat.coverageFraction * 100)}%)`
                : ""}
            </span>
          ))}
        </div>
      ) : null}

      {/* Epistemic classification pills */}
      <div className="mt-2 flex flex-wrap gap-1">
        {evidenceTypes.map((etype) => (
          <span
            key={etype}
            className={`rounded border px-1.5 py-0.5 font-mono text-[9px] ${EPISTEMIC_BADGE_CLASSES[etype]}`}
          >
            {etype}
          </span>
        ))}
      </div>

      {/* Quantitative uncertainty details */}
      <div
        className={
          variant === "full"
            ? "mt-3 grid gap-2.5 sm:grid-cols-2"
            : "mt-2.5 space-y-2"
        }
      >
        {hasMcInterval ? (
          <div className="rounded border border-slate-800/70 bg-[#090E16]/80 px-2.5 py-2 text-[10px]">
            <div className="flex items-center justify-between gap-2">
              <span className="text-slate-400">API Rank Sensitivity</span>
              {rankingRobustness ? (
                <span
                  className={`rounded border px-1.5 py-0.5 font-mono text-[9px] uppercase ${robustnessStyle(
                    rankingRobustness,
                  )}`}
                >
                  {rankingRobustness}
                </span>
              ) : null}
            </div>
            <p className="mt-1 font-mono text-[11px] font-medium tabular-nums text-slate-100">
              P10–P90 rank #{Math.round(p10Rank!)} – #{Math.round(p90Rank!)}
              {top20Frequency !== null && Number.isFinite(top20Frequency)
                ? ` · Top-20: ${(top20Frequency * 100).toFixed(0)}%`
                : ""}
            </p>
            <p className="mt-0.5 leading-4 text-slate-500">
              Weight-sensitivity rank interval across 5,000 Dirichlet weight draws.
            </p>
          </div>
        ) : null}

        {hasCmip6Spread ? (
          <div className="rounded border border-slate-800/70 bg-[#090E16]/80 px-2.5 py-2 text-[10px]">
            <div className="flex items-center justify-between gap-2">
              <span className="text-slate-400">CMIP6 3-GCM Spread (Tmax)</span>
              <span className="font-mono text-[9px] text-orange-300/80">
                {cmip6GcmCount ?? 3} GCMs
              </span>
            </div>
            <p className="mt-1 font-mono text-[11px] font-medium tabular-nums text-slate-100">
              {cmip6TmaxMedian !== null && Number.isFinite(cmip6TmaxMedian)
                ? `${cmip6TmaxMedian.toFixed(1)} °C median `
                : ""}
              [{cmip6TmaxMin!.toFixed(1)}–{cmip6TmaxMax!.toFixed(1)} °C]
            </p>
            <p className="mt-0.5 leading-4 text-slate-500">
              Range reflects the selected 3-GCM subset (MPI-ESM1-2-HR, MIROC6,
              CNRM-CM6-1), not the full CMIP6 model universe.
            </p>
          </div>
        ) : null}
      </div>

      {isSmallWard ? (
        <div className="mt-2 flex items-start gap-1.5 rounded border border-amber-500/30 bg-amber-950/25 px-2.5 py-1.5 text-[10px] leading-4 text-amber-200/90">
          <AlertTriangle size={11} className="mt-0.5 shrink-0 text-amber-400" />
          <span>
            Sub-H3-r8 ward (&lt;0.74 km²): area-weighted metrics are spatially
            smoothed by underlying H3 r8 cells.
          </span>
        </div>
      ) : null}

      {includeTrackBNote ? (
        <p className="mt-2 text-[10px] leading-4 text-slate-500">
          Track B ΔLST is a static daytime (~10:30 AM) Landsat surface-temperature
          anomaly (combined 2025 deployment reference R² ≈ 0.20), not 2m air
          temperature, UTCI, or a future climate projection.
        </p>
      ) : null}
    </section>
  );
}
