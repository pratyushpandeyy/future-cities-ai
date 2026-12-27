"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { ArrowLeftRight, ExternalLink, Info } from "lucide-react";
import { useScenario } from "@/lib/scenario/ScenarioContext";
import { resolveClimateModelParam } from "@/lib/scenario/scenarioConfig";
import {
  fetchUrbanWardsCatalog,
  fetchWardComparison,
  fetchWardDecisionComparison,
  isIntentionalAbortError,
  type ComparisonGroupKey,
  type UrbanWardCatalogItem,
  type WardComparisonMetricRow,
  type WardComparisonResponse,
  type WardDecisionComparisonResponse,
} from "@/lib/api";

interface WardComparisonPanelProps {
  wardA: string;
  wardB: string;
  onChangeWards: (nextA: string, nextB: string) => void;
}

const GROUP_META: Array<{
  key: ComparisonGroupKey;
  title: string;
  subtitle: string;
}> = [
  {
    key: "urban_form",
    title: "Urban Form & Morphology",
    subtitle: "OSM footprints/roads and ESA WorldCover built-up land cover (distinct definitions)",
  },
  {
    key: "natural_environment",
    title: "Natural Environment",
    subtitle: "ESA WorldCover v200 (2021, 10 m) area-weighted land-cover fractions",
  },
  {
    key: "terrain_and_population",
    title: "Terrain & Population Context",
    subtitle: "Copernicus GLO-30 terrain & WorldPop 2020 linear residential density",
  },
  {
    key: "thermal_context",
    title: "Historical Surface Thermal Context",
    subtitle: "Landsat Track B daytime ΔLST & NASA VIIRS 2021–2025 day/night skin temperature",
  },
  {
    key: "vulnerability_and_accessibility",
    title: "Vulnerability & Walking-Network Accessibility",
    subtitle: "Existing Stage 3/6C indices & OSM pedestrian walking distances",
  },
];

function formatVal(val: number | null, unit: string): string {
  if (val === null || !Number.isFinite(val)) return "Unavailable";
  if (unit === "people/km²") return `${Math.round(val).toLocaleString()} /km²`;
  if (unit === "°C (ΔLST)") return `${val > 0 ? "+" : ""}${val.toFixed(2)} °C`;
  if (unit === "%") return `${val.toFixed(1)}%`;
  if (unit === "0–100") return `${val.toFixed(1)} / 100`;
  if (unit === "m") return `${Math.round(val).toLocaleString()} m`;
  return `${val.toFixed(2)} ${unit}`;
}

function formatDiff(row: WardComparisonMetricRow): string {
  if (!row.comparable || row.absolute_diff === null) return "Not comparable";
  const sign = row.absolute_diff > 0 ? "+" : "";
  const absStr =
    row.unit === "people/km²"
      ? `${sign}${Math.round(row.absolute_diff).toLocaleString()} /km²`
      : row.unit === "%"
        ? `${sign}${row.absolute_diff.toFixed(1)} pp`
        : row.unit === "0–100"
          ? `${sign}${row.absolute_diff.toFixed(1)} pts (0–100)`
          : row.unit === "°C (ΔLST)" || row.unit === "°C"
            ? `${sign}${row.absolute_diff.toFixed(2)} °C`
            : row.unit === "m"
              ? `${sign}${Math.round(row.absolute_diff).toLocaleString()} m`
              : `${sign}${row.absolute_diff.toFixed(1)} ${row.unit}`;
  if (row.relative_diff_pct !== null && Number.isFinite(row.relative_diff_pct)) {
    const rSign = row.relative_diff_pct > 0 ? "+" : "";
    return `${absStr} (${rSign}${row.relative_diff_pct.toFixed(1)}% rel.)`;
  }
  return absStr;
}

function barPct(val: number | null, min: number, max: number): number {
  if (val === null || !Number.isFinite(val) || max <= min) return 0;
  return Math.max(2, Math.min(100, ((val - min) / (max - min)) * 100));
}

export default function WardComparisonPanel({
  wardA,
  wardB,
  onChangeWards,
}: WardComparisonPanelProps) {
  const { scenario } = useScenario();
  const [wards, setWards] = useState<UrbanWardCatalogItem[]>([]);
  const [comparison, setComparison] = useState<WardComparisonResponse | null>(null);
  const [decisionComp, setDecisionComp] = useState<WardDecisionComparisonResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    fetchUrbanWardsCatalog({ signal: controller.signal })
      .then((res) => setWards(res.wards))
      .catch(() => {});
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (!wardA || !wardB || wardA === wardB) return;
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    Promise.all([
      fetchWardComparison(
        {
          wardA,
          wardB,
          year: scenario.year,
          scenario: scenario.ssp,
          model: resolveClimateModelParam(scenario.model),
          month: scenario.month,
        },
        { signal: controller.signal },
      ),
      fetchWardDecisionComparison(
        {
          wardA,
          wardB,
          year: scenario.year,
          scenario: scenario.ssp,
          model: resolveClimateModelParam(scenario.model),
          month: scenario.month,
        },
        { signal: controller.signal },
      ).catch(() => null),
    ])
      .then(([res, decRes]) => {
        setComparison(res);
        setDecisionComp(decRes);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted || isIntentionalAbortError(err)) return;
        setError(err instanceof Error ? err.message : "Failed to compare wards.");
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [wardA, wardB, scenario.year, scenario.ssp, scenario.model, scenario.month]);

  const groupedRows = useMemo(() => {
    if (!comparison) return new Map<ComparisonGroupKey, WardComparisonMetricRow[]>();
    const map = new Map<ComparisonGroupKey, WardComparisonMetricRow[]>();
    for (const row of comparison.rows) {
      const list = map.get(row.group) ?? [];
      list.push(row);
      map.set(row.group, list);
    }
    return map;
  }, [comparison]);

  const handleSwap = () => {
    onChangeWards(wardB, wardA);
  };

  return (
    <div className="mx-auto max-w-6xl px-4 py-5 sm:px-6">
      {/* Ward Selector Bar */}
      <div className="rounded-lg border border-slate-800 bg-[#0F1622] p-4">
        <div className="grid gap-3 md:grid-cols-[1fr_auto_1fr] md:items-end">
          <div>
            <label
              htmlFor="compare-ward-a"
              className="block font-mono text-[10px] uppercase tracking-wider text-sky-300"
            >
              Ward A (Primary)
            </label>
            <select
              id="compare-ward-a"
              value={wardA}
              onChange={(e) => onChangeWards(e.target.value, wardB)}
              className="mt-1 w-full rounded border border-slate-700 bg-[#0B1019] px-3 py-2 text-xs text-slate-100 focus:border-sky-500 focus:outline-none"
            >
              {wards.length === 0 ? (
                <option value={wardA}>{wardA}</option>
              ) : (
                wards.map((w) => (
                  <option key={w.gba_ward_uid} value={w.gba_ward_uid}>
                    {w.ward_name} ({w.corporation} · {w.gba_ward_uid})
                  </option>
                ))
              )}
            </select>
          </div>

          <button
            type="button"
            onClick={handleSwap}
            className="inline-flex h-9 items-center justify-center gap-1.5 rounded border border-slate-700 bg-slate-900 px-3 text-xs text-slate-200 transition hover:border-slate-500 hover:bg-slate-800"
            title="Swap Ward A and Ward B"
          >
            <ArrowLeftRight className="h-3.5 w-3.5" />
            Swap
          </button>

          <div>
            <label
              htmlFor="compare-ward-b"
              className="block font-mono text-[10px] uppercase tracking-wider text-amber-300"
            >
              Ward B (Comparison)
            </label>
            <select
              id="compare-ward-b"
              value={wardB}
              onChange={(e) => onChangeWards(wardA, e.target.value)}
              className="mt-1 w-full rounded border border-slate-700 bg-[#0B1019] px-3 py-2 text-xs text-slate-100 focus:border-amber-500 focus:outline-none"
            >
              {wards.length === 0 ? (
                <option value={wardB}>{wardB}</option>
              ) : (
                wards.map((w) => (
                  <option key={w.gba_ward_uid} value={w.gba_ward_uid}>
                    {w.ward_name} ({w.corporation} · {w.gba_ward_uid})
                  </option>
                ))
              )}
            </select>
          </div>
        </div>

        {wardA === wardB ? (
          <p className="mt-3 text-xs text-amber-300">
            Select two distinct GBA wards to compare their physical characteristics and heat
            profiles.
          </p>
        ) : null}
      </div>

      {loading ? (
        <div className="mt-4 rounded border border-slate-800 bg-[#0F1622]/70 p-6 text-center text-xs text-slate-400">
          Computing ward-to-ward physical and thermal comparison...
        </div>
      ) : error ? (
        <div className="mt-4 rounded border border-rose-500/30 bg-rose-950/20 p-4 text-xs text-rose-200">
          {error}
        </div>
      ) : comparison ? (
        <>
          {/* Summary Header + Key Differences */}
          <div className="mt-4 grid gap-3 md:grid-cols-2">
            {[
              { side: comparison.ward_a, tag: "Ward A", accent: "text-sky-300 border-sky-500/30" },
              { side: comparison.ward_b, tag: "Ward B", accent: "text-amber-300 border-amber-500/30" },
            ].map(({ side, tag, accent }) => (
              <div
                key={side.ward_uid}
                className={`rounded-lg border bg-[#0F1622]/80 p-3.5 ${accent}`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <p className="font-mono text-[10px] uppercase tracking-wider">{tag}</p>
                    <h2 className="mt-0.5 text-base font-semibold text-slate-100">
                      {side.ward_name}
                    </h2>
                    <p className="mt-0.5 font-mono text-[11px] text-slate-400">
                      {side.corporation} Corp · {side.ward_area_km2.toFixed(2)} km² ·{" "}
                      {side.intersecting_h3_cell_count} H3 cells
                    </p>
                  </div>
                  <Link
                    href={`/neighbourhood?ward=${encodeURIComponent(side.ward_uid)}`}
                    className="inline-flex items-center gap-1 rounded border border-slate-700 px-2 py-1 text-[11px] text-slate-300 hover:border-slate-500 hover:text-white"
                  >
                    Dossier
                    <ExternalLink className="h-3 w-3" />
                  </Link>
                </div>
              </div>
            ))}
          </div>

          {comparison.key_differences.length > 0 ? (
            <div className="mt-4 rounded-lg border border-slate-800 bg-[#0B1019] p-4">
              <p className="font-mono text-[10px] uppercase tracking-wider text-slate-300">
                Key Observed Physical &amp; Thermal Differences (Descriptive Only)
              </p>
              <ul className="mt-2 list-disc space-y-1 pl-4 text-xs text-slate-200">
                {comparison.key_differences.map((d, i) => (
                  <li key={i}>{d}</li>
                ))}
              </ul>
            </div>
          ) : null}

          {/* Grouped Comparison Tables with Aligned Horizontal Bars */}
          {GROUP_META.map((group) => {
            const rows = groupedRows.get(group.key) ?? [];
            if (rows.length === 0) return null;
            return (
              <section
                key={group.key}
                className="mt-6 rounded-lg border border-slate-800/90 bg-[#0F1622]/75 p-4"
              >
                <div className="border-b border-slate-800 pb-2.5">
                  <h3 className="text-sm font-semibold text-slate-100">{group.title}</h3>
                  <p className="mt-0.5 text-[11px] text-slate-400">{group.subtitle}</p>
                </div>

                <div className="mt-3 divide-y divide-slate-800/60">
                  {rows.map((row) => (
                    <div
                      key={row.key}
                      className="grid gap-3 py-3 md:grid-cols-[210px_1fr_185px] md:items-center"
                    >
                      <div>
                        <p className="text-xs font-medium text-slate-200">{row.label}</p>
                        <p className="font-mono text-[10px] text-slate-500">
                          {row.unit} · {row.data_period}
                        </p>
                      </div>

                      {/* Aligned Horizontal Dual Bars */}
                      <div className="space-y-1.5">
                        <div className="flex items-center gap-2">
                          <span className="w-8 font-mono text-[10px] text-sky-300">A</span>
                          <div className="h-2.5 flex-1 overflow-hidden rounded-sm bg-slate-900">
                            {row.ward_a_available ? (
                              <div
                                className="h-full rounded-sm bg-sky-500/80"
                                style={{
                                  width: `${barPct(row.ward_a_value, row.scale_min, row.scale_max)}%`,
                                }}
                              />
                            ) : null}
                          </div>
                          <span className="w-24 text-right font-mono text-[11px] tabular-nums text-slate-200">
                            {formatVal(row.ward_a_value, row.unit)}
                          </span>
                        </div>
                        <div className="flex items-center gap-2">
                          <span className="w-8 font-mono text-[10px] text-amber-300">B</span>
                          <div className="h-2.5 flex-1 overflow-hidden rounded-sm bg-slate-900">
                            {row.ward_b_available ? (
                              <div
                                className="h-full rounded-sm bg-amber-500/80"
                                style={{
                                  width: `${barPct(row.ward_b_value, row.scale_min, row.scale_max)}%`,
                                }}
                              />
                            ) : null}
                          </div>
                          <span className="w-24 text-right font-mono text-[11px] tabular-nums text-slate-200">
                            {formatVal(row.ward_b_value, row.unit)}
                          </span>
                        </div>
                      </div>

                      {/* Difference Column */}
                      <div className="md:text-right">
                        <p
                          className={`font-mono text-xs font-semibold tabular-nums ${
                            !row.comparable
                              ? "text-slate-500"
                              : (row.absolute_diff ?? 0) > 0
                                ? "text-sky-300"
                                : (row.absolute_diff ?? 0) < 0
                                  ? "text-amber-300"
                                  : "text-slate-400"
                          }`}
                        >
                          {formatDiff(row)}
                        </p>
                        <p className="font-mono text-[10px] text-slate-500">
                          {row.comparable ? "A minus B" : "Missing data"}
                        </p>
                      </div>
                    </div>
                  ))}
                </div>
              </section>
            );
          })}

          {/* Stage 17: Adaptation Decision Comparison (LISA Clusters & Intervention Suitability) */}
          {decisionComp ? (
            <section className="mt-6 rounded-lg border border-emerald-500/30 bg-[#0F1622]/80 p-4">
              <div className="border-b border-slate-800 pb-2.5">
                <p className="font-mono text-[10px] uppercase tracking-wider text-emerald-300/80">
                  Stage 17 · Adaptation Decision Comparison
                </p>
                <h3 className="mt-0.5 text-sm font-semibold text-slate-100">
                  Spatial Cluster Context &amp; Intervention Suitability Comparison
                </h3>
              </div>

              <div className="mt-3 grid gap-3 md:grid-cols-2">
                <div className="rounded border border-slate-800 bg-[#0B1019] p-3 text-xs">
                  <p className="font-mono text-[10px] uppercase text-sky-300">
                    {decisionComp.ward_a.ward_name} · LISA &amp; Priority
                  </p>
                  <p className="mt-1 text-slate-300">
                    API:{" "}
                    <span className="font-mono text-slate-100">
                      {decisionComp.ward_a.adaptation_priority_score?.toFixed(1) ?? "Unavailable"} (
                      {decisionComp.ward_a.adaptation_priority_category ?? "—"})
                    </span>{" "}
                    · LISA Day: <span className="font-mono">{decisionComp.ward_a.daytime_lisa_cluster}</span>{" "}
                    · Night: <span className="font-mono">{decisionComp.ward_a.nighttime_lisa_cluster}</span>
                  </p>
                  <p className="mt-1 text-[11px] text-slate-400">
                    Parks inside: {decisionComp.ward_a.parks_inside_ward} · Healthcare inside:{" "}
                    {decisionComp.ward_a.healthcare_inside_ward}
                  </p>
                </div>
                <div className="rounded border border-slate-800 bg-[#0B1019] p-3 text-xs">
                  <p className="font-mono text-[10px] uppercase text-amber-300">
                    {decisionComp.ward_b.ward_name} · LISA &amp; Priority
                  </p>
                  <p className="mt-1 text-slate-300">
                    API:{" "}
                    <span className="font-mono text-slate-100">
                      {decisionComp.ward_b.adaptation_priority_score?.toFixed(1) ?? "Unavailable"} (
                      {decisionComp.ward_b.adaptation_priority_category ?? "—"})
                    </span>{" "}
                    · LISA Day: <span className="font-mono">{decisionComp.ward_b.daytime_lisa_cluster}</span>{" "}
                    · Night: <span className="font-mono">{decisionComp.ward_b.nighttime_lisa_cluster}</span>
                  </p>
                  <p className="mt-1 text-[11px] text-slate-400">
                    Parks inside: {decisionComp.ward_b.parks_inside_ward} · Healthcare inside:{" "}
                    {decisionComp.ward_b.healthcare_inside_ward}
                  </p>
                </div>
              </div>

              {decisionComp.why_leading_options_differ.length > 0 ? (
                <div className="mt-3 rounded border border-slate-800 bg-[#0B1019] p-3 text-xs text-slate-200">
                  <p className="font-mono text-[10px] uppercase tracking-wider text-emerald-300/90">
                    Why Leading Adaptation Screening Options Differ
                  </p>
                  <ul className="mt-1.5 list-disc space-y-1 pl-4 text-slate-300">
                    {decisionComp.why_leading_options_differ.map((r, i) => (
                      <li key={i}>{r}</li>
                    ))}
                  </ul>
                </div>
              ) : null}

              <div className="mt-3 overflow-x-auto">
                <table className="w-full min-w-[640px] border-collapse text-left text-xs">
                  <thead>
                    <tr className="border-b border-slate-800 text-[11px] text-slate-400">
                      <th className="py-2 pr-3 font-medium">Intervention (Stage 12.7)</th>
                      <th className="py-2 pr-3 font-medium text-sky-300">
                        {decisionComp.ward_a.ward_name}
                      </th>
                      <th className="py-2 pr-3 font-medium text-amber-300">
                        {decisionComp.ward_b.ward_name}
                      </th>
                      <th className="py-2 font-medium text-right">Score Δ (A−B)</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/60 font-mono tabular-nums">
                    {decisionComp.intervention_comparison.map((row) => (
                      <tr key={row.intervention_id}>
                        <td className="py-2 pr-3 font-sans text-slate-200">{row.name}</td>
                        <td className="py-2 pr-3 text-slate-300">
                          {row.ward_a_score !== null ? `${row.ward_a_score.toFixed(1)}` : "—"}{" "}
                          <span className="text-[10px] text-slate-500">({row.ward_a_suitability})</span>
                        </td>
                        <td className="py-2 pr-3 text-slate-300">
                          {row.ward_b_score !== null ? `${row.ward_b_score.toFixed(1)}` : "—"}{" "}
                          <span className="text-[10px] text-slate-500">({row.ward_b_suitability})</span>
                        </td>
                        <td className="py-2 text-right text-slate-200">
                          {row.score_diff_a_minus_b !== null
                            ? `${row.score_diff_a_minus_b >= 0 ? "+" : ""}${row.score_diff_a_minus_b.toFixed(1)}`
                            : "—"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          ) : null}

          {/* Scientific Disclosures */}
          <div className="mt-5 flex items-start gap-2 rounded border border-slate-800 bg-[#0B1019] p-3 text-[11px] leading-4 text-slate-400">
            <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-400" />
            <ul className="list-disc space-y-1 pl-4">
              {comparison.scientific_disclosures.map((d, i) => (
                <li key={i}>{d}</li>
              ))}
              <li>
                Large population-density contrasts between dense historic core wards and
                outer peri-urban wards reflect the 2020 WorldPop UN-adjusted constrained
                ~100 m baseline and may not capture post-2020 residential construction.
              </li>
            </ul>
          </div>
        </>
      ) : null}
    </div>
  );
}
