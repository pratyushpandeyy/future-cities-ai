"use client";

import { useEffect, useState } from "react";
import { AlertCircle, ChevronDown, ChevronUp, Info } from "lucide-react";
import { useScenario } from "@/lib/scenario/ScenarioContext";
import { resolveClimateModelParam } from "@/lib/scenario/scenarioConfig";
import {
  fetchWardAdaptationDecision,
  isIntentionalAbortError,
  type WardAdaptationDecisionResponse,
} from "@/lib/api";

interface WardAdaptationDecisionSectionProps {
  wardUid: string;
}

function clusterBadge(cluster: string) {
  const cls =
    cluster === "HH"
      ? "border-rose-500/40 bg-rose-950/40 text-rose-200"
      : cluster === "LL"
        ? "border-sky-500/40 bg-sky-950/40 text-sky-200"
        : cluster === "HL" || cluster === "LH"
          ? "border-amber-500/40 bg-amber-950/40 text-amber-200"
          : "border-slate-700 bg-slate-900 text-slate-400";
  return (
    <span className={`rounded border px-1.5 py-0.5 font-mono text-[10px] ${cls}`}>
      {cluster}
    </span>
  );
}

export default function WardAdaptationDecisionSection({
  wardUid,
}: WardAdaptationDecisionSectionProps) {
  const { scenario } = useScenario();
  const [data, setData] = useState<WardAdaptationDecisionResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    fetchWardAdaptationDecision(
      {
        wardUid,
        year: scenario.year,
        scenario: scenario.ssp,
        model: resolveClimateModelParam(scenario.model),
        month: scenario.month,
      },
      { signal: controller.signal },
    )
      .then((res) => setData(res))
      .catch((err: unknown) => {
        if (controller.signal.aborted || isIntentionalAbortError(err)) return;
        setError(err instanceof Error ? err.message : "Failed to load adaptation decision synthesis.");
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [wardUid, scenario.year, scenario.ssp, scenario.model, scenario.month]);

  const visibleInterventions = data
    ? showAll
      ? data.matched_interventions
      : data.matched_interventions.slice(0, 4)
    : [];

  return (
    <section className="mt-8 border-t border-slate-800/80 pt-6">
      <div>
        <p className="font-mono text-[11px] uppercase tracking-wider text-emerald-300/80">
          Stage 17 · Integrated Adaptation Decision Intelligence
        </p>
        <h2 className="mt-1 text-lg font-medium text-slate-100">
          Evidence-Linked Adaptation Decision Brief
        </h2>
        <p className="mt-0.5 text-xs text-slate-400">
          Connects climate hazard, day/night satellite LST, spatial LISA cluster context, physical
          attributes, infrastructure inventory, and Stage 12.7 intervention screening — keeping
          suitability, confidence, and feasibility strictly separate.
        </p>
      </div>

      {loading ? (
        <div className="mt-4 rounded border border-slate-800 bg-[#0F1622]/70 p-4 text-xs text-slate-400">
          Synthesizing unified ward adaptation evidence...
        </div>
      ) : error ? (
        <div className="mt-4 rounded border border-rose-500/30 bg-rose-950/20 p-4 text-xs text-rose-200">
          {error}
        </div>
      ) : data ? (
        <>
          {/* Thermal Regime, LISA Cluster & Infrastructure Context Strip */}
          <div className="mt-4 grid gap-3 lg:grid-cols-3">
            <div className="rounded-lg border border-slate-800/90 bg-[#0F1622]/80 p-3.5">
              <p className="font-mono text-[10px] uppercase tracking-wider text-amber-300/80">
                Thermal Regime &amp; LISA Spatial Cluster
              </p>
              <p className="mt-1.5 text-xs font-medium text-slate-100">
                {data.spatial_cluster_context.dominant_thermal_regime}
              </p>
              <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px] text-slate-400">
                <span>Day LISA: {clusterBadge(data.spatial_cluster_context.daytime_cluster)}</span>
                <span>Night LISA: {clusterBadge(data.spatial_cluster_context.nighttime_cluster)}</span>
              </div>
            </div>

            <div className="rounded-lg border border-slate-800/90 bg-[#0F1622]/80 p-3.5">
              <p className="font-mono text-[10px] uppercase tracking-wider text-sky-300/80">
                Dominant Physical Characteristics
              </p>
              {data.dominant_environmental_characteristics.length > 0 ? (
                <ul className="mt-1.5 list-disc space-y-1 pl-4 text-[11px] leading-4 text-slate-300">
                  {data.dominant_environmental_characteristics.slice(0, 3).map((c, i) => (
                    <li key={i}>{c}</li>
                  ))}
                </ul>
              ) : (
                <p className="mt-1.5 text-xs text-slate-400">
                  Physical attributes are close to the GBA 369-ward median.
                </p>
              )}
            </div>

            <div className="rounded-lg border border-slate-800/90 bg-[#0F1622]/80 p-3.5">
              <p className="font-mono text-[10px] uppercase tracking-wider text-emerald-300/80">
                Ward Infrastructure &amp; Walking Access
              </p>
              <div className="mt-1.5 grid grid-cols-2 gap-2 font-mono text-xs tabular-nums">
                <div>
                  <span className="block text-[10px] text-slate-500">Parks inside ward</span>
                  <span className="font-semibold text-slate-100">
                    {data.infrastructure_context.parks_inside_ward}
                  </span>
                </div>
                <div>
                  <span className="block text-[10px] text-slate-500">Healthcare inside</span>
                  <span className="font-semibold text-slate-100">
                    {data.infrastructure_context.healthcare_inside_ward}
                  </span>
                </div>
                <div>
                  <span className="block text-[10px] text-slate-500">Nearest Park (Walk)</span>
                  <span className="text-slate-200">
                    {data.infrastructure_context.nearest_park_walk_m !== null
                      ? `${Math.round(data.infrastructure_context.nearest_park_walk_m).toLocaleString()} m`
                      : "Unavailable"}
                  </span>
                </div>
                <div>
                  <span className="block text-[10px] text-slate-500">Nearest Hospital (Walk)</span>
                  <span className="text-slate-200">
                    {data.infrastructure_context.nearest_hospital_walk_m !== null
                      ? `${Math.round(data.infrastructure_context.nearest_hospital_walk_m).toLocaleString()} m`
                      : "Unavailable"}
                  </span>
                </div>
              </div>
            </div>
          </div>

          {/* Evidence-Matched Adaptation Options */}
          <div className="mt-5 space-y-3">
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-sm font-semibold text-slate-100">
                Evidence-Matched Adaptation Options (Screening Hypotheses)
              </h3>
              <button
                type="button"
                onClick={() => setShowAll((v) => !v)}
                className="inline-flex items-center gap-1 font-mono text-[11px] text-sky-300 hover:text-sky-200"
              >
                {showAll ? (
                  <>
                    Show top 4 <ChevronUp className="h-3.5 w-3.5" />
                  </>
                ) : (
                  <>
                    Show all {data.matched_interventions.length} <ChevronDown className="h-3.5 w-3.5" />
                  </>
                )}
              </button>
            </div>

            {visibleInterventions.map((iv) => (
              <div
                key={iv.intervention_id}
                className="rounded-lg border border-slate-800/90 bg-[#0F1622]/75 p-4"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <h4 className="text-sm font-semibold text-slate-100">{iv.name}</h4>
                    <p className="mt-0.5 text-xs text-slate-300">{iv.relevance_summary}</p>
                  </div>
                  {/* Strictly Separate Suitability, Confidence, and Feasibility Pills */}
                  <div className="flex flex-wrap items-center gap-1.5 font-mono text-[10px]">
                    <span className="rounded border border-emerald-500/40 bg-emerald-950/30 px-2 py-0.5 text-emerald-200">
                      Suitability: {iv.suitability_category}
                      {iv.suitability_score !== null ? ` (${iv.suitability_score.toFixed(0)}/100)` : ""}
                    </span>
                    <span className="rounded border border-sky-500/40 bg-sky-950/30 px-2 py-0.5 text-sky-200">
                      Confidence: {iv.evidence_confidence}
                    </span>
                    <span className="rounded border border-amber-500/40 bg-amber-950/30 px-2 py-0.5 text-amber-200">
                      Feasibility: site audit required
                    </span>
                  </div>
                </div>

                <div className="mt-3 grid gap-3 border-t border-slate-800/70 pt-3 text-[11px] md:grid-cols-3">
                  <div>
                    <p className="font-mono text-[10px] uppercase tracking-wider text-slate-400">
                      Supporting Observed Attributes
                    </p>
                    <ul className="mt-1 space-y-0.5 text-slate-300">
                      {iv.supporting_observed_attributes.map((a) => (
                        <li key={a.key}>
                          {a.label}:{" "}
                          <span className="font-mono text-slate-100">
                            {a.value !== null ? `${a.value} ${a.unit}` : "Unavailable"}
                          </span>
                        </li>
                      ))}
                    </ul>
                  </div>

                  <div>
                    <p className="font-mono text-[10px] uppercase tracking-wider text-slate-400">
                      Thermal &amp; Vulnerability Context
                    </p>
                    <ul className="mt-1 space-y-0.5 text-slate-300">
                      {iv.supporting_thermal_evidence.slice(0, 2).map((t, i) => (
                        <li key={i}>{t}</li>
                      ))}
                      {iv.relevant_vulnerability_dimensions.slice(0, 2).map((v, i) => (
                        <li key={`v-${i}`} className="text-slate-400">
                          {v}
                        </li>
                      ))}
                    </ul>
                  </div>

                  <div>
                    <p className="font-mono text-[10px] uppercase tracking-wider text-amber-300/80">
                      Cautions &amp; Missing Info
                    </p>
                    <ul className="mt-1 list-disc space-y-0.5 pl-3.5 text-slate-400">
                      {iv.cautions_and_missing_info.slice(0, 2).map((c, i) => (
                        <li key={i}>{c}</li>
                      ))}
                    </ul>
                  </div>
                </div>
              </div>
            ))}
          </div>

          {/* Unresolved Questions & Epistemic Guardrails */}
          <div className="mt-4 grid gap-3 md:grid-cols-2">
            <div className="rounded border border-slate-800 bg-[#0B1019] p-3 text-[11px] leading-4 text-slate-400">
              <p className="flex items-center gap-1.5 font-mono text-[10px] uppercase tracking-wider text-slate-300">
                <Info className="h-3.5 w-3.5" /> Unresolved Questions &amp; Site Data Needed
              </p>
              <ul className="mt-1.5 list-disc space-y-1 pl-4">
                {data.key_limitations_and_unresolved_questions.map((q, i) => (
                  <li key={i}>{q}</li>
                ))}
              </ul>
            </div>

            <div className="rounded border border-amber-500/30 bg-amber-950/15 p-3 text-[11px] leading-4 text-amber-200/90">
              <p className="flex items-center gap-1.5 font-mono text-[10px] uppercase tracking-wider text-amber-300">
                <AlertCircle className="h-3.5 w-3.5" /> Scientific &amp; Epistemic Guardrails
              </p>
              <ul className="mt-1.5 list-disc space-y-1 pl-4">
                {data.epistemic_guardrails.slice(0, 3).map((g, i) => (
                  <li key={i}>{g}</li>
                ))}
              </ul>
            </div>
          </div>
        </>
      ) : null}
    </section>
  );
}
