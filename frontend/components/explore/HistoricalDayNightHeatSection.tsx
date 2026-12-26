"use client";

import { useEffect, useState } from "react";
import { AlertTriangle, Moon, Sun } from "lucide-react";
import {
  getHistoricalHeatGridDetail,
  getHistoricalHeatWardDetail,
  isIntentionalAbortError,
  type HistoricalHeatUnitDetailResponse,
} from "@/lib/api";

interface HistoricalDayNightHeatSectionProps {
  scope: "gba_ward" | "h3_r8_cell";
  unitId: string;
  variant?: "compact" | "full";
}

function fmtC(val: number | null | undefined, signed = false): string {
  if (val === null || val === undefined || !Number.isFinite(val)) {
    return "Unavailable";
  }
  return `${signed && val >= 0 ? "+" : ""}${val.toFixed(2)} °C`;
}

function fmtPct(frac: number | null | undefined): string {
  if (frac === null || frac === undefined || !Number.isFinite(frac)) return "—";
  return `${Math.round(frac * 100)}%`;
}

export default function HistoricalDayNightHeatSection({
  scope,
  unitId,
  variant = "compact",
}: HistoricalDayNightHeatSectionProps) {
  const [data, setData] = useState<HistoricalHeatUnitDetailResponse | null>(
    null,
  );
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!unitId) return;
    let cancelled = false;
    const controller = new AbortController();
    setLoading(true);
    setError(null);

    const fetcher =
      scope === "gba_ward"
        ? getHistoricalHeatWardDetail(unitId, { signal: controller.signal })
        : getHistoricalHeatGridDetail(unitId, { signal: controller.signal });

    fetcher
      .then((resp) => {
        if (!cancelled) setData(resp);
      })
      .catch((err: unknown) => {
        if (cancelled || isIntentionalAbortError(err)) return;
        setData(null);
        setError(
          err instanceof Error
            ? err.message
            : "Historical VIIRS day/night LST unavailable",
        );
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [scope, unitId]);

  const isFull = variant === "full";

  return (
    <section
      aria-label="Historical Day/Night Satellite LST (NASA VIIRS)"
      className={isFull ? "mt-8 border-t border-slate-800/80 pt-6" : "py-3.5"}
    >
      <details open={isFull} className="group">
        <summary className="flex cursor-pointer list-none items-center justify-between gap-2">
          <div>
            <p className="font-mono text-[10px] uppercase tracking-wider text-indigo-300/90">
              Stage 13 · Observed Historical Satellite LST (2021–2025)
            </p>
            <h3
              className={
                isFull
                  ? "mt-0.5 text-lg font-medium text-slate-100"
                  : "mt-0.5 text-xs font-semibold uppercase tracking-wider text-slate-200"
              }
            >
              Day / Night Surface Temperature (NASA VIIRS)
            </h3>
          </div>
          <span className="shrink-0 rounded border border-indigo-500/35 bg-indigo-950/35 px-1.5 py-0.5 font-mono text-[9px] text-indigo-200">
            VNP21A2.002 · ~927 m
          </span>
        </summary>

        <div className="mt-3 space-y-3 text-xs">
          {loading ? (
            <p className="text-[11px] text-slate-400">
              Loading 2021–2025 NASA VIIRS VNP21A2.002 day/night observations...
            </p>
          ) : error ? (
            <p className="rounded border border-slate-800 bg-slate-900/60 p-2 text-[11px] text-slate-400">
              {error}
            </p>
          ) : data ? (
            <>
              {/* Resolution caveat for small wards or H3 cells */}
              {data.resolution_warning ? (
                <div className="flex items-start gap-2 rounded border border-amber-500/40 bg-amber-950/30 px-2.5 py-2 text-[10px] leading-4 text-amber-200">
                  <AlertTriangle
                    size={12}
                    className="mt-0.5 shrink-0 text-amber-300"
                  />
                  <span>{data.resolution_warning}</span>
                </div>
              ) : null}

              {/* Core 3 metrics: Daytime, Nighttime, Day-Night Diff */}
              <div className="grid grid-cols-3 gap-2">
                <div className="rounded border border-slate-800 bg-[#090E16] p-2">
                  <p className="flex items-center gap-1 font-mono text-[9px] uppercase text-amber-300">
                    <Sun size={10} />
                    Daytime LST
                  </p>
                  <p className="mt-1 font-mono text-sm font-semibold tabular-nums text-slate-100">
                    {fmtC(data.day_lst_median_c)}
                  </p>
                  <p className="mt-0.5 font-mono text-[9px] text-slate-400">
                    {fmtC(data.day_anomaly_vs_metro_c, true)} vs metro
                  </p>
                </div>

                <div className="rounded border border-slate-800 bg-[#090E16] p-2">
                  <p className="flex items-center gap-1 font-mono text-[9px] uppercase text-indigo-300">
                    <Moon size={10} />
                    Nighttime LST
                  </p>
                  <p className="mt-1 font-mono text-sm font-semibold tabular-nums text-slate-100">
                    {fmtC(data.night_lst_median_c)}
                  </p>
                  <p className="mt-0.5 font-mono text-[9px] text-slate-400">
                    {fmtC(data.night_anomaly_vs_metro_c, true)} vs metro
                  </p>
                </div>

                <div className="rounded border border-slate-800 bg-[#090E16] p-2">
                  <p className="font-mono text-[9px] uppercase text-cyan-300">
                    Day − Night
                  </p>
                  <p className="mt-1 font-mono text-sm font-semibold tabular-nums text-slate-100">
                    {fmtC(data.day_night_diff_c)}
                  </p>
                  <p className="mt-0.5 font-mono text-[9px] text-slate-400">
                    Paired: {fmtC(data.paired_day_night_diff_c)}
                  </p>
                </div>
              </div>

              {/* Persistence & Pattern Tags */}
              <div className="flex flex-wrap gap-1.5">
                {data.persistent_day_and_night_warmth ? (
                  <span className="rounded border border-rose-500/40 bg-rose-950/35 px-2 py-0.5 font-mono text-[9px] text-rose-200">
                    Persistent Day &amp; Night Warmth
                  </span>
                ) : (
                  <>
                    {data.persistent_day_warmth ? (
                      <span className="rounded border border-amber-500/40 bg-amber-950/35 px-2 py-0.5 font-mono text-[9px] text-amber-200">
                        Persistent Daytime Warmth
                      </span>
                    ) : null}
                    {data.persistent_night_warmth ? (
                      <span className="rounded border border-indigo-500/40 bg-indigo-950/35 px-2 py-0.5 font-mono text-[9px] text-indigo-200">
                        Persistent Nighttime Warmth
                      </span>
                    ) : null}
                  </>
                )}
                {data.small_diurnal_cooling_with_warm_night ? (
                  <span className="rounded border border-cyan-500/40 bg-cyan-950/35 px-2 py-0.5 font-mono text-[9px] text-cyan-200">
                    Smaller Day–Night Diff + Warm Night (radiative LST only)
                  </span>
                ) : null}
              </div>

              {/* Observation Coverage & Overpass Metadata */}
              <div className="rounded border border-slate-800/80 bg-[#090E16]/70 px-2.5 py-2 font-mono text-[10px] text-slate-400">
                <div className="flex flex-wrap justify-between gap-2">
                  <span>
                    Valid obs ({data.total_composites} 8-day composites): Day{" "}
                    {Math.round(data.day_obs_count)} ({fmtPct(data.day_valid_fraction)}) ·
                    Night {Math.round(data.night_obs_count)} ({fmtPct(data.night_valid_fraction)})
                  </span>
                  <span>
                    Native pixels: {data.unique_viirs_pixel_count ?? 1}
                    {data.viirs_pixel_id ? ` (${data.viirs_pixel_id})` : ""}
                  </span>
                </div>
                <p className="mt-1 text-[9px] text-slate-500">
                  Cloud-masked: Day {fmtPct(data.day_cloud_masked_fraction)} · Night{" "}
                  {fmtPct(data.night_cloud_masked_fraction)} · Median overpass: ~
                  {data.median_day_overpass_local_hr?.toFixed(1) ?? "13.0"}h / ~
                  {data.median_night_overpass_local_hr?.toFixed(1) ?? "1.4"}h LST ·
                  Interannual SD: Day ±{data.day_interannual_std_c?.toFixed(2) ?? "—"} °C,
                  Night ±{data.night_interannual_std_c?.toFixed(2) ?? "—"} °C
                </p>
              </div>

              {/* Seasonal Breakdown Table */}
              <div className="overflow-hidden rounded border border-slate-800 bg-[#090E16]">
                <table className="w-full text-[10px]">
                  <thead>
                    <tr className="border-b border-slate-800 bg-slate-900/70 font-mono text-slate-400">
                      <th className="px-2 py-1 text-left">Season (2021–2025)</th>
                      <th className="px-2 py-1 text-right">Day</th>
                      <th className="px-2 py-1 text-right">Night</th>
                      <th className="px-2 py-1 text-right">Diff</th>
                      <th className="px-2 py-1 text-right">Valid D/N</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/60 font-mono tabular-nums">
                    {data.seasonal_profiles.map((sp) => (
                      <tr key={sp.season_key}>
                        <td className="px-2 py-1 font-sans text-slate-300">
                          {sp.season_label}
                        </td>
                        <td className="px-2 py-1 text-right text-amber-200">
                          {sp.day_lst_c !== null ? `${sp.day_lst_c.toFixed(1)}°` : "—"}
                        </td>
                        <td className="px-2 py-1 text-right text-indigo-200">
                          {sp.night_lst_c !== null ? `${sp.night_lst_c.toFixed(1)}°` : "—"}
                        </td>
                        <td className="px-2 py-1 text-right text-cyan-200">
                          {sp.day_night_diff_c !== null
                            ? `${sp.day_night_diff_c.toFixed(1)}°`
                            : "—"}
                        </td>
                        <td className="px-2 py-1 text-right text-slate-500">
                          {fmtPct(sp.day_valid_fraction)}/{fmtPct(sp.night_valid_fraction)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {/* Full variant: Annual 2021-2025 table + Temporal Distinction table */}
              {isFull ? (
                <div className="grid gap-3 md:grid-cols-2">
                  <div className="overflow-hidden rounded border border-slate-800 bg-[#090E16]">
                    <p className="border-b border-slate-800 bg-slate-900/70 px-2.5 py-1.5 font-mono text-[10px] uppercase tracking-wider text-slate-400">
                      Annual Median LST (2021–2025)
                    </p>
                    <table className="w-full text-[10px]">
                      <thead>
                        <tr className="border-b border-slate-800 font-mono text-slate-500">
                          <th className="px-2.5 py-1 text-left">Year</th>
                          <th className="px-2 py-1 text-right">Day °C</th>
                          <th className="px-2 py-1 text-right">Night °C</th>
                          <th className="px-2.5 py-1 text-right">Day − Night</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-800/60 font-mono tabular-nums">
                        {data.annual_profiles.map((ap) => (
                          <tr key={ap.year}>
                            <td className="px-2.5 py-1 text-slate-300">{ap.year}</td>
                            <td className="px-2 py-1 text-right text-amber-200">
                              {ap.day_lst_c !== null ? ap.day_lst_c.toFixed(2) : "—"}
                            </td>
                            <td className="px-2 py-1 text-right text-indigo-200">
                              {ap.night_lst_c !== null ? ap.night_lst_c.toFixed(2) : "—"}
                            </td>
                            <td className="px-2.5 py-1 text-right text-cyan-200">
                              {ap.day_night_diff_c !== null
                                ? ap.day_night_diff_c.toFixed(2)
                                : "—"}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>

                  <div className="overflow-hidden rounded border border-slate-800 bg-[#090E16]">
                    <p className="border-b border-slate-800 bg-slate-900/70 px-2.5 py-1.5 font-mono text-[10px] uppercase tracking-wider text-slate-400">
                      Temporal &amp; Sensor Distinction (Never Combined)
                    </p>
                    <table className="w-full text-[10px]">
                      <tbody className="divide-y divide-slate-800/60">
                        {data.temporal_capability_table.map((row) => (
                          <tr key={row.capability}>
                            <td className="px-2.5 py-1.5 font-medium text-slate-200">
                              {row.capability}
                            </td>
                            <td className="px-2.5 py-1.5 text-slate-400">
                              {row.represents}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              ) : null}

              {/* Guardrail footer */}
              <p className="text-[10px] leading-4 text-slate-500">
                Observed NASA VIIRS VNP21A2.002 radiative skin temperature (~926.6 m
                native), NOT 2m air temperature, UTCI, or future projection. Smaller
                day–night LST difference does not establish poor nighttime thermal
                comfort.
              </p>
            </>
          ) : null}
        </div>
      </details>
    </section>
  );
}
