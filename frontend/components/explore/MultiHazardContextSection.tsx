"use client";

import { useEffect, useState } from "react";
import { AlertTriangle, Flame, Loader2, Wind } from "lucide-react";
import {
  getWardMultiHazardProfile,
  isIntentionalAbortError,
  type MultiHazardCombinationKey,
  type MultiHazardProfileResponse,
} from "@/lib/api";
import {
  resolveClimateModelParam,
  type Cmip6ScenarioSelection,
} from "@/lib/scenario/scenarioConfig";

interface MultiHazardContextSectionProps {
  wardUid: string;
  scenario: Cmip6ScenarioSelection;
  variant: "compact" | "full";
}

function combinationBadgeClass(key: MultiHazardCombinationKey): string {
  switch (key) {
    case "elevated_heat_and_elevated_aq":
      return "border-rose-500/40 bg-rose-950/40 text-rose-200";
    case "elevated_heat_and_lower_aq":
      return "border-amber-500/40 bg-amber-950/40 text-amber-200";
    case "lower_heat_and_elevated_aq":
      return "border-sky-500/40 bg-sky-950/40 text-sky-200";
    case "neither_elevated":
      return "border-emerald-500/40 bg-emerald-950/40 text-emerald-200";
    default:
      return "border-slate-700 bg-slate-900 text-slate-300";
  }
}

export default function MultiHazardContextSection({
  wardUid,
  scenario,
  variant,
}: MultiHazardContextSectionProps) {
  const [open, setOpen] = useState(variant === "full");
  const [data, setData] = useState<MultiHazardProfileResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const resolvedModel = resolveClimateModelParam(scenario.model);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    const controller = new AbortController();
    setLoading(true);
    setError(null);

    getWardMultiHazardProfile(
      wardUid,
      {
        year: scenario.year,
        scenario: scenario.ssp,
        model: resolvedModel,
        month: scenario.month,
        includeHistorical: true,
      },
      { signal: controller.signal },
    )
      .then((resp) => {
        if (!cancelled) setData(resp);
      })
      .catch((err: unknown) => {
        if (cancelled || isIntentionalAbortError(err)) return;
        setData(null);
        setError(
          err instanceof Error
            ? err.message
            : "Multi-hazard context unavailable",
        );
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [
    open,
    wardUid,
    scenario.year,
    scenario.ssp,
    resolvedModel,
    scenario.month,
  ]);

  return (
    <section
      aria-label="Integrated Heat and Air Quality Context"
      className={
        variant === "compact"
          ? "py-3.5"
          : "mt-8 border-t border-slate-800/80 pt-6"
      }
    >
      <details
        open={open}
        onToggle={(e) => setOpen((e.currentTarget as HTMLDetailsElement).open)}
        className="group"
      >
        <summary className="flex cursor-pointer list-none items-center justify-between gap-2">
          <div>
            {variant === "full" ? (
              <p className="font-mono text-[11px] uppercase tracking-wider text-cyan-300/80">
                Stage 12.8 · Contextual Multi-Hazard Evidence
              </p>
            ) : null}
            <h3
              className={
                variant === "full"
                  ? "mt-1 text-lg font-medium text-slate-100"
                  : "text-xs font-semibold uppercase tracking-wider text-slate-300"
              }
            >
              Heat &amp; Air-Quality Context
            </h3>
          </div>
          <span className="font-mono text-[10px] text-slate-400">
            {open ? "Hide" : "Inspect →"}
          </span>
        </summary>

        <div className="mt-2.5 space-y-2.5 text-[11px] leading-4">
          {loading && !data ? (
            <div className="flex items-center gap-2 rounded border border-slate-800 bg-[#0B111A] px-3 py-3 text-slate-300">
              <Loader2 size={13} className="animate-spin text-cyan-400" />
              <span>Loading regional CAMS air quality &amp; heat context...</span>
            </div>
          ) : error ? (
            <div className="rounded border border-amber-500/40 bg-amber-950/25 p-2.5 text-amber-200">
              {error}
            </div>
          ) : data ? (
            <>
              {/* Combined Descriptive Combination (NO composite numerical score) */}
              <div className="rounded border border-slate-800 bg-[#0B111A]/90 p-2.5">
                <div className="flex flex-wrap items-center justify-between gap-1.5">
                  <span
                    className={`rounded border px-2 py-0.5 font-mono text-[10px] font-medium ${combinationBadgeClass(
                      data.combined_interpretation.combination_key,
                    )}`}
                  >
                    {data.combined_interpretation.combination_label}
                  </span>
                  <span className="font-mono text-[9px] uppercase text-slate-400">
                    Contextual Only · No Combined Score
                  </span>
                </div>
                <p className="mt-1.5 text-[10px] text-slate-400">
                  {data.combined_interpretation.spatial_compatibility_note}
                </p>
                <p className="mt-1 text-[10px] text-slate-500">
                  {data.combined_interpretation.temporal_compatibility_note}
                </p>
              </div>

              {/* Heat vs Regional Air Quality Side-by-Side Summary */}
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                {/* Heat Dimension */}
                <div className="rounded border border-slate-800/80 bg-[#090E16]/85 p-2.5">
                  <p className="flex items-center gap-1 font-mono text-[10px] uppercase tracking-wider text-orange-300">
                    <Flame size={11} />
                    Heat Dimension (Ward)
                  </p>
                  <p className="mt-1 text-[11px] text-slate-200">
                    {data.heat.elevation_basis}
                  </p>
                  <p className="mt-1 font-mono text-[9px] text-slate-500">
                    {data.heat.spatial_resolution}
                  </p>
                </div>

                {/* Regional Air Quality Dimension */}
                <div className="rounded border border-slate-800/80 bg-[#090E16]/85 p-2.5">
                  <p className="flex items-center gap-1 font-mono text-[10px] uppercase tracking-wider text-cyan-300">
                    <Wind size={11} />
                    Regional Air Quality ({data.air_quality.cams_grid_node_id})
                  </p>
                  <p className="mt-1 text-[11px] text-slate-200">
                    {data.air_quality.elevation_basis}
                  </p>
                  {data.air_quality.dominant_pollutant_note ? (
                    <p className="mt-1 font-mono text-[9px] text-cyan-200/85">
                      {data.air_quality.dominant_pollutant_note}
                    </p>
                  ) : null}
                  <p className="mt-1 font-mono text-[9px] text-slate-500">
                    {data.air_quality.shared_spatial_support_disclosure}
                  </p>
                </div>
              </div>

              {/* Separate AQI Scales */}
              <div className="rounded border border-slate-800/80 bg-[#090E16]/80 p-2.5">
                <p className="font-mono text-[10px] uppercase tracking-wider text-slate-400">
                  Regional CAMS AQI Scales (Reported Separately)
                </p>
                <div className="mt-1.5 grid grid-cols-1 gap-1.5 sm:grid-cols-3">
                  {data.air_quality.cams_snapshot.aqi_readings.map((a) => (
                    <div
                      key={a.system}
                      className="rounded border border-slate-800 bg-slate-950/60 px-2 py-1"
                    >
                      <p className="text-[9px] text-slate-400">{a.label}</p>
                      <p className="font-mono text-xs font-semibold text-slate-100">
                        {a.value !== null ? Math.round(a.value) : "Unavailable"}
                        {a.category ? (
                          <span className="ml-1 text-[9px] font-normal text-slate-400">
                            ({a.category})
                          </span>
                        ) : null}
                      </p>
                    </div>
                  ))}
                </div>
              </div>

              {/* Confidence & Scientific Guardrail */}
              <div className="flex items-start gap-2 rounded border border-amber-500/35 bg-amber-950/20 p-2 text-[10px] leading-4 text-amber-100/90">
                <AlertTriangle
                  size={12}
                  className="mt-0.5 shrink-0 text-amber-400"
                />
                <div>
                  <p>
                    <strong>
                      Confidence ({data.combined_interpretation.evidence_confidence}):
                    </strong>{" "}
                    {data.combined_interpretation.evidence_confidence_rationale}
                  </p>
                  <p className="mt-0.5 text-slate-400">
                    {data.air_quality.station_representativeness_note}
                  </p>
                </div>
              </div>
            </>
          ) : null}
        </div>
      </details>
    </section>
  );
}
