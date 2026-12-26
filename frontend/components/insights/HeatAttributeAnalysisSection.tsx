"use client";

import { useEffect, useMemo, useState } from "react";
import { AlertCircle } from "lucide-react";
import {
  fetchHeatAttributeCorrelations,
  isIntentionalAbortError,
  type HeatAttributeAnalysisResponse,
  type HeatAttributeCorrelationItem,
  type HeatCorrelationScope,
} from "@/lib/api";

const THERMAL_COLUMNS: Array<{ key: string; shortLabel: string; subLabel: string }> = [
  {
    key: "viirs_day_lst_median_c",
    shortLabel: "VIIRS Daytime LST",
    subLabel: "2021–2025 (~1:30 PM)",
  },
  {
    key: "viirs_night_lst_median_c",
    shortLabel: "VIIRS Nighttime LST",
    subLabel: "2021–2025 (~1:30 AM)",
  },
  {
    key: "landsat_track_b_delta_lst_c",
    shortLabel: "Landsat Track B ΔLST",
    subLabel: "Daytime anomaly (~10:30 AM)",
  },
];

function CorrCell({ item }: { item: HeatAttributeCorrelationItem | undefined }) {
  if (!item || item.spearman_rho === null || item.pearson_r === null) {
    return <span className="font-mono text-[11px] text-slate-500">Unavailable</span>;
  }
  const rho = item.spearman_rho;
  const r = item.pearson_r;
  const mag = Math.min(100, Math.round(Math.abs(rho) * 100));
  const color =
    Math.abs(rho) < 0.1
      ? "bg-slate-600 text-slate-300"
      : rho > 0
        ? "bg-rose-500/80 text-rose-200"
        : "bg-emerald-500/80 text-emerald-200";
  const textColor =
    Math.abs(rho) < 0.1 ? "text-slate-400" : rho > 0 ? "text-rose-300" : "text-emerald-300";

  return (
    <div className="space-y-1">
      <div className="flex items-baseline justify-between gap-2 font-mono text-xs tabular-nums">
        <span className={`font-semibold ${textColor}`}>
          ρ {rho >= 0 ? "+" : ""}
          {rho.toFixed(2)}
        </span>
        <span className="text-[11px] text-slate-400">
          r {r >= 0 ? "+" : ""}
          {r.toFixed(2)}
        </span>
      </div>
      <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-900">
        <div className={`h-full rounded-full ${color.split(" ")[0]}`} style={{ width: `${mag}%` }} />
      </div>
      <p className="font-mono text-[10px] text-slate-500 tabular-nums">
        n={item.sample_size.toLocaleString()} ({Math.round(item.coverage_fraction * 100)}%)
      </p>
    </div>
  );
}

export default function HeatAttributeAnalysisSection() {
  const [scope, setScope] = useState<HeatCorrelationScope>("gba_wards");
  const [data, setData] = useState<HeatAttributeAnalysisResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    fetchHeatAttributeCorrelations(scope, { signal: controller.signal })
      .then((res) => setData(res))
      .catch((err: unknown) => {
        if (controller.signal.aborted || isIntentionalAbortError(err)) return;
        setError(err instanceof Error ? err.message : "Failed to load heat-attribute analysis.");
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [scope]);

  const rowsByAttr = useMemo(() => {
    if (!data) return [];
    const seen = new Map<
      string,
      {
        key: string;
        label: string;
        unit: string;
        byThermal: Record<string, HeatAttributeCorrelationItem>;
      }
    >();
    for (const item of data.correlations) {
      let entry = seen.get(item.attribute_key);
      if (!entry) {
        entry = {
          key: item.attribute_key,
          label: item.attribute_label,
          unit: item.attribute_unit,
          byThermal: {},
        };
        seen.set(item.attribute_key, entry);
      }
      entry.byThermal[item.thermal_key] = item;
    }
    return Array.from(seen.values());
  }, [data]);

  return (
    <section className="mt-10 border-t border-slate-800/80 pt-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="font-mono text-[11px] uppercase tracking-wider text-sky-300/80">
            Stage 15 · Observational Cross-Sectional Analysis
          </p>
          <h2 className="mt-1 text-lg font-medium text-slate-100">
            Urban Attributes &amp; Observed Surface Heat Associations
          </h2>
          <p className="mt-0.5 text-xs text-slate-400">
            Spearman rank (ρ) and Pearson linear (r) correlations between physical urban attributes
            and observed daytime/nighttime surface temperatures.
          </p>
        </div>

        <div
          className="inline-flex rounded-md border border-slate-800 bg-[#0F1622] p-0.5 text-xs"
          role="group"
          aria-label="Correlation spatial support scope"
        >
          <button
            type="button"
            onClick={() => setScope("gba_wards")}
            className={`rounded px-2.5 py-1 font-mono text-[11px] transition ${
              scope === "gba_wards"
                ? "bg-sky-600/30 text-sky-100"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            GBA Wards (369)
          </button>
          <button
            type="button"
            onClick={() => setScope("metro_unique_viirs_pixels")}
            className={`rounded px-2.5 py-1 font-mono text-[11px] transition ${
              scope === "metro_unique_viirs_pixels"
                ? "bg-sky-600/30 text-sky-100"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            Metro Unique VIIRS Pixels
          </button>
        </div>
      </div>

      {loading ? (
        <div className="mt-4 rounded border border-slate-800 bg-[#0F1622]/70 p-4 text-xs text-slate-400">
          Computing descriptive heat-attribute correlations...
        </div>
      ) : error ? (
        <div className="mt-4 rounded border border-rose-500/30 bg-rose-950/20 p-4 text-xs text-rose-200">
          {error}
        </div>
      ) : data ? (
        <>
          <p className="mt-3 font-mono text-[11px] text-slate-400">
            Spatial support: {data.spatial_support_summary}
          </p>

          <div className="mt-4 overflow-x-auto rounded-lg border border-slate-800/90 bg-[#0F1622]/75">
            <table className="w-full min-w-[680px] border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-slate-800 text-[11px] text-slate-400">
                  <th className="px-4 py-3 font-medium">Urban Attribute</th>
                  {THERMAL_COLUMNS.map((col) => (
                    <th key={col.key} className="px-4 py-3 font-medium">
                      <span className="block text-slate-200">{col.shortLabel}</span>
                      <span className="block font-mono text-[10px] font-normal text-slate-500">
                        {col.subLabel}
                      </span>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {rowsByAttr.map((row) => (
                  <tr key={row.key} className="hover:bg-slate-900/40">
                    <td className="px-4 py-3">
                      <span className="block font-medium text-slate-100">{row.label}</span>
                      <span className="font-mono text-[10px] text-slate-500">{row.unit}</span>
                    </td>
                    {THERMAL_COLUMNS.map((col) => (
                      <td key={col.key} className="px-4 py-3 align-top">
                        <CorrCell item={row.byThermal[col.key]} />
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="mt-3 flex items-start gap-2 rounded border border-amber-500/30 bg-amber-950/15 px-3 py-2.5 text-[11px] leading-4 text-amber-200/90">
            <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-400" />
            <span>{data.observational_disclaimer}</span>
          </div>
        </>
      ) : null}
    </section>
  );
}
