"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { ArrowUpRight } from "lucide-react";
import ScenarioSelectors from "@/components/scenario/ScenarioSelectors";
import HeatAttributeAnalysisSection from "@/components/insights/HeatAttributeAnalysisSection";
import SpatialHeatIntelligenceSection from "@/components/insights/SpatialHeatIntelligenceSection";
import { useScenario } from "@/lib/scenario/ScenarioContext";
import {
  MONTH_OPTIONS,
  PERIOD_OPTIONS,
  SSP_OPTIONS,
  resolveClimateModelParam,
} from "@/lib/scenario/scenarioConfig";
import {
  fetchUrbanClimateDeployment,
  fetchUrbanLstPredictions,
  isLstCellAvailable,
  type UrbanClimateResponse,
  type UrbanLstCellPrediction,
  type UrbanLstPredictionResponse,
} from "@/lib/api";

function percentile(sorted: number[], p: number): number {
  if (sorted.length === 0) return 0;
  const idx = Math.min(
    sorted.length - 1,
    Math.max(0, Math.floor((p / 100) * (sorted.length - 1))),
  );
  return sorted[idx];
}

export default function InsightsWorkspace() {
  const [lstResponse, setLstResponse] =
    useState<UrbanLstPredictionResponse | null>(null);
  const [lstLoading, setLstLoading] = useState(true);
  const [lstError, setLstError] = useState<string | null>(null);

  const { scenario, setScenario } = useScenario();
  const [sspMatrix, setSspMatrix] = useState<
    Record<string, UrbanClimateResponse | null>
  >({});
  const [matrixLoading, setMatrixLoading] = useState(true);

  // Fetch ALL 4,702 eligible terrestrial Track B predictions (limit=5000, zero truncation)
  useEffect(() => {
    let cancelled = false;
    setLstLoading(true);
    setLstError(null);
    fetchUrbanLstPredictions({
      location: "bengaluru",
      track: "track_b_static_v1",
      limit: 5000,
    })
      .then((resp) => {
        if (!cancelled) setLstResponse(resp);
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setLstError(
            err instanceof Error ? err.message : "Failed to load full Bengaluru LST dataset",
          );
        }
      })
      .finally(() => {
        if (!cancelled) setLstLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  // Fetch 4 SSP × 4 Period CMIP6 Tmax for selected month & model
  useEffect(() => {
    let cancelled = false;
    setMatrixLoading(true);
    const modelParam = resolveClimateModelParam(scenario.model);
    const jobs = SSP_OPTIONS.flatMap((ssp) =>
      PERIOD_OPTIONS.map((period) =>
        fetchUrbanClimateDeployment({
          location: "bengaluru",
          year: period.year,
          scenario: ssp.value,
          model: modelParam,
          month: scenario.month,
          h3Resolution: 8,
          limit: 5,
        })
          .then((resp) => [`${ssp.value}:${period.year}`, resp] as const)
          .catch(() => [`${ssp.value}:${period.year}`, null] as const),
      ),
    );
    Promise.all(jobs)
      .then((entries) => {
        if (!cancelled) setSspMatrix(Object.fromEntries(entries));
      })
      .finally(() => {
        if (!cancelled) setMatrixLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [scenario.month, scenario.model]);

  const stats = useMemo(() => {
    if (!lstResponse) return null;
    const valid = lstResponse.predictions.filter(isLstCellAvailable);
    if (valid.length === 0) return null;

    const values = valid
      .map((c) => c.predicted_delta_lst_c as number)
      .sort((a, b) => a - b);

    const bySorted = [...valid].sort(
      (a, b) => (b.predicted_delta_lst_c ?? 0) - (a.predicted_delta_lst_c ?? 0),
    );

    const byCover = new Map<string, number[]>();
    for (const cell of valid) {
      const key = cell.dominant_land_cover || "unspecified";
      const arr = byCover.get(key) ?? [];
      arr.push(cell.predicted_delta_lst_c as number);
      byCover.set(key, arr);
    }

    const landCoverSummary = Array.from(byCover.entries())
      .map(([cover, arr]) => ({
        cover,
        count: arr.length,
        meanC: arr.reduce((s, v) => s + v, 0) / arr.length,
      }))
      .sort((a, b) => b.meanC - a.meanC);

    return {
      validCount: valid.length,
      unavailableCount: lstResponse.unavailable_cells,
      minC: values[0],
      p05C: percentile(values, 5),
      medianC: percentile(values, 50),
      p95C: percentile(values, 95),
      maxC: values[values.length - 1],
      warmest: bySorted.slice(0, 8) as UrbanLstCellPrediction[],
      coolest: bySorted.slice(-8).reverse() as UrbanLstCellPrediction[],
      landCoverSummary,
    };
  }, [lstResponse]);

  const monthLabel =
    MONTH_OPTIONS.find((m) => m.month === scenario.month)?.label ??
    `M${scenario.month}`;

  return (
    <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6 lg:px-8">
      <header className="max-w-3xl border-b border-slate-800/80 pb-6">
        <p className="font-mono text-xs uppercase tracking-[0.2em] text-slate-400">
          Bengaluru Spatial & Scenario Insights
        </p>
        <h1 className="mt-2 text-2xl font-semibold tracking-tight text-slate-50">
          Verified City-Wide Surface Heat Patterns & CMIP6 Pathways
        </h1>
        <p className="mt-2 text-xs leading-5 text-slate-400">
          All statistics below are computed directly from the complete Bengaluru Track B
          prediction set and the packaged WorldClim v2.1 CMIP6 deployment asset. Surface
          heat anomalies (ΔLST) and regional climate projections are reported separately.
        </p>
        <nav
          aria-label="Insights sections"
          className="mt-4 flex flex-wrap items-center gap-2 font-mono text-[11px]"
        >
          <a
            href="#surface-lst"
            className="rounded border border-slate-800 bg-[#0F1622] px-2.5 py-1 text-slate-300 transition hover:border-slate-600 hover:text-white"
          >
            1. Surface ΔLST
          </a>
          <a
            href="#cmip6-pathways"
            className="rounded border border-slate-800 bg-[#0F1622] px-2.5 py-1 text-slate-300 transition hover:border-slate-600 hover:text-white"
          >
            2. CMIP6 Pathways
          </a>
          <a
            href="#heat-attribute-analysis"
            className="rounded border border-sky-500/40 bg-sky-950/30 px-2.5 py-1 text-sky-200 transition hover:border-sky-400"
          >
            3. Heat-Attribute Analysis (Stage 15)
          </a>
          <a
            href="#spatial-heat-intelligence"
            className="rounded border border-violet-500/40 bg-violet-950/30 px-2.5 py-1 text-violet-200 transition hover:border-violet-400"
          >
            4. Spatial Heat Intelligence (Stage 16)
          </a>
        </nav>
      </header>

      {/* Section 1: Complete 4,702-cell Track B Surface Heat Distribution */}
      <section id="surface-lst" className="mt-8 scroll-mt-16">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <div>
            <p className="font-mono text-[11px] uppercase tracking-wider text-amber-300/80">
              Complete Bengaluru H3 r8 Distribution · Static Track B
            </p>
            <h2 className="mt-1 text-lg font-medium text-slate-100">
              Predicted Daytime Surface Temperature Anomaly (ΔLST)
            </h2>
          </div>
          {stats ? (
            <span className="font-mono text-xs text-slate-400 tabular-nums">
              n = {stats.validCount.toLocaleString()} valid / {stats.unavailableCount} excluded
            </span>
          ) : null}
        </div>

        {lstLoading ? (
          <p className="mt-4 text-xs text-slate-400">
            Loading all 4,702 Bengaluru H3 r8 predictions...
          </p>
        ) : lstError ? (
          <p className="mt-4 text-xs text-rose-300">{lstError}</p>
        ) : stats ? (
          <>
            <dl className="mt-5 grid grid-cols-2 gap-6 border-y border-slate-800/80 py-4 text-xs sm:grid-cols-5 tabular-nums">
              <div>
                <dt className="text-slate-500">Minimum</dt>
                <dd className="mt-1 font-mono text-lg text-sky-300">
                  {stats.minC.toFixed(2)} °C
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">5th Percentile</dt>
                <dd className="mt-1 font-mono text-lg text-sky-200">
                  {stats.p05C.toFixed(2)} °C
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Median</dt>
                <dd className="mt-1 font-mono text-lg text-slate-100">
                  {stats.medianC >= 0 ? "+" : ""}
                  {stats.medianC.toFixed(2)} °C
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">95th Percentile</dt>
                <dd className="mt-1 font-mono text-lg text-amber-300">
                  +{stats.p95C.toFixed(2)} °C
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Maximum</dt>
                <dd className="mt-1 font-mono text-lg text-rose-400">
                  +{stats.maxC.toFixed(2)} °C
                </dd>
              </div>
            </dl>

            {/* Land cover association table (strictly observational association, not causation) */}
            <div className="mt-8 grid grid-cols-1 gap-8 lg:grid-cols-3">
              <div>
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                  Mean ΔLST by Dominant Land Cover
                </h3>
                <p className="mt-1 text-[11px] text-slate-500">
                  Observational association across all {stats.validCount.toLocaleString()} cells
                  (not causal intervention estimates).
                </p>
                <table className="mt-3 w-full border-collapse text-xs">
                  <thead>
                    <tr className="border-b border-slate-800 text-[11px] text-slate-400">
                      <th className="py-1.5 text-left font-medium">Land Cover</th>
                      <th className="py-1.5 text-right font-medium">Cells</th>
                      <th className="py-1.5 text-right font-medium">Mean ΔLST</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/60 font-mono tabular-nums">
                    {stats.landCoverSummary.map((row) => (
                      <tr key={row.cover}>
                        <td className="py-2 font-sans text-slate-200">
                          {row.cover.replace(/_/g, " ")}
                        </td>
                        <td className="py-2 text-right text-slate-400">
                          {row.count.toLocaleString()}
                        </td>
                        <td
                          className={`py-2 text-right ${
                            row.meanC >= 0 ? "text-amber-300" : "text-sky-300"
                          }`}
                        >
                          {row.meanC >= 0 ? "+" : ""}
                          {row.meanC.toFixed(2)} °C
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {/* Highest ΔLST cells */}
              <div>
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                  Highest Predicted Surface ΔLST (H3 r8)
                </h3>
                <table className="mt-3 w-full border-collapse text-xs">
                  <thead>
                    <tr className="border-b border-slate-800 text-[11px] text-slate-400">
                      <th className="py-1.5 text-left font-medium">H3 Cell</th>
                      <th className="py-1.5 text-right font-medium">ΔLST</th>
                      <th className="py-1.5 text-right font-medium">Inspect</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/60 font-mono tabular-nums">
                    {stats.warmest.map((c) => (
                      <tr key={c.h3_index}>
                        <td className="py-2 text-slate-300">{c.h3_index}</td>
                        <td className="py-2 text-right text-rose-300">
                          +{(c.predicted_delta_lst_c ?? 0).toFixed(2)} °C
                        </td>
                        <td className="py-2 text-right">
                          <Link
                            href={`/neighbourhood?cell=${encodeURIComponent(c.h3_index)}`}
                            className="inline-flex items-center gap-0.5 font-sans text-slate-400 hover:text-slate-100"
                          >
                            Dossier <ArrowUpRight size={11} />
                          </Link>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {/* Lowest ΔLST cells */}
              <div>
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                  Lowest Predicted Surface ΔLST (H3 r8)
                </h3>
                <table className="mt-3 w-full border-collapse text-xs">
                  <thead>
                    <tr className="border-b border-slate-800 text-[11px] text-slate-400">
                      <th className="py-1.5 text-left font-medium">H3 Cell</th>
                      <th className="py-1.5 text-right font-medium">ΔLST</th>
                      <th className="py-1.5 text-right font-medium">Inspect</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/60 font-mono tabular-nums">
                    {stats.coolest.map((c) => (
                      <tr key={c.h3_index}>
                        <td className="py-2 text-slate-300">{c.h3_index}</td>
                        <td className="py-2 text-right text-sky-300">
                          {(c.predicted_delta_lst_c ?? 0).toFixed(2)} °C
                        </td>
                        <td className="py-2 text-right">
                          <Link
                            href={`/neighbourhood?cell=${encodeURIComponent(c.h3_index)}`}
                            className="inline-flex items-center gap-0.5 font-sans text-slate-400 hover:text-slate-100"
                          >
                            Dossier <ArrowUpRight size={11} />
                          </Link>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </>
        ) : null}
      </section>

      {/* Section 2: CMIP6 4-SSP × 4-Period Regional Tmax Comparison */}
      <section id="cmip6-pathways" className="mt-12 scroll-mt-16 border-t border-slate-800/80 pt-8">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <p className="font-mono text-[11px] uppercase tracking-wider text-emerald-300/80">
              Projected Macro-Climate · WorldClim v2.1 CMIP6 (2.5 arc-min ≈ 4.5 km)
            </p>
            <h2 className="mt-1 text-lg font-medium text-slate-100">
              Bengaluru Projected Monthly Tmax Across SSP Pathways ({monthLabel})
            </h2>
          </div>

          <ScenarioSelectors
            value={scenario}
            onChange={setScenario}
            showSsp={false}
            showPeriod={false}
            layout="inline"
            ariaPrefix="Insights CMIP6"
          />
        </div>

        <div className="mt-4 overflow-x-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-slate-800 text-[11px] uppercase tracking-wider text-slate-400">
                <th className="py-2.5 pr-4 font-medium">SSP Pathway</th>
                {PERIOD_OPTIONS.map((p) => (
                  <th key={p.year} className="py-2.5 pr-4 font-medium">
                    {p.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70 font-mono tabular-nums">
              {SSP_OPTIONS.map((ssp) => (
                <tr key={ssp.value}>
                  <td className="py-2.5 pr-4 font-semibold text-slate-100">
                    {ssp.label}
                  </td>
                  {PERIOD_OPTIONS.map((p) => {
                    const resp = sspMatrix[`${ssp.value}:${p.year}`];
                    const tmax = resp?.cell_features[0]?.future_tmax_c;
                    return (
                      <td key={p.year} className="py-2.5 pr-4 text-slate-200">
                        {matrixLoading
                          ? "..."
                          : tmax && tmax.value !== null
                            ? `${tmax.value.toFixed(1)} °C`
                            : "—"}
                        {tmax?.ensemble_min !== null &&
                        tmax?.ensemble_min !== undefined &&
                        tmax?.ensemble_max !== null &&
                        tmax?.ensemble_max !== undefined ? (
                          <span className="ml-1.5 text-[10px] text-slate-500">
                            ({tmax.ensemble_min.toFixed(1)}–{tmax.ensemble_max.toFixed(1)})
                          </span>
                        ) : null}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="mt-3 text-[11px] leading-4 text-slate-500">
          Variable: Monthly mean daily maximum 2m air temperature (Tmax, °C) for {monthLabel}
          ,{" "}
          {scenario.model === "ensemble_median"
            ? "3-GCM WorldClim CMIP6 subset ensemble median (min–max spread in parentheses)."
            : `single GCM (${scenario.model}).`}{" "}
          These are regional climate scenarios at ~4.5 km native resolution, not future urban
          surface-temperature (LST) predictions.
        </p>
      </section>

      {/* Stage 15: Descriptive Heat-Attribute Analysis */}
      <div id="heat-attribute-analysis" className="scroll-mt-16">
        <HeatAttributeAnalysisSection />
      </div>

      {/* Stage 16: Spatially Robust Urban Heat Analysis */}
      <div id="spatial-heat-intelligence" className="scroll-mt-16">
        <SpatialHeatIntelligenceSection />
      </div>
    </main>
  );
}
