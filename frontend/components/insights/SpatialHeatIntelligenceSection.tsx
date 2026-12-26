"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { AlertCircle, CheckCircle2, Info } from "lucide-react";
import GbaLisaClusterMap from "@/components/insights/GbaLisaClusterMap";
import {
  fetchRobustHeatRelationships,
  fetchSpatialHeatAutocorrelation,
  fetchUrbanPeriUrbanAnalysis,
  isIntentionalAbortError,
  type LisaSummaryBlock,
  type RobustRelationshipsResponse,
  type SpatialAutocorrelationResponse,
  type SpatialHeatScope,
  type UrbanPeriUrbanResponse,
} from "@/lib/api";

function fmtSigned(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "—";
  return `${v >= 0 ? "+" : ""}${v.toFixed(digits)}`;
}

function LisaClusterCard({ block, title }: { block: LisaSummaryBlock; title: string }) {
  const c = block.counts_by_cluster;
  return (
    <div className="rounded-lg border border-slate-800/90 bg-[#0F1622]/80 p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h4 className="text-sm font-medium text-slate-100">{title}</h4>
        <span className="font-mono text-[10px] text-slate-400">
          {block.permutations} cond. perms · {block.fdr_significant_count} BH-FDR sig. (q&lt;0.05)
        </span>
      </div>

      <div className="mt-3 grid grid-cols-5 gap-2 text-center font-mono text-xs">
        <div className="rounded border border-rose-500/40 bg-rose-950/30 p-2">
          <div className="text-[10px] text-rose-300">HH (Hot)</div>
          <div className="mt-0.5 text-base font-semibold text-rose-200">{c.HH ?? 0}</div>
        </div>
        <div className="rounded border border-sky-500/40 bg-sky-950/30 p-2">
          <div className="text-[10px] text-sky-300">LL (Cool)</div>
          <div className="mt-0.5 text-base font-semibold text-sky-200">{c.LL ?? 0}</div>
        </div>
        <div className="rounded border border-amber-500/30 bg-amber-950/20 p-2">
          <div className="text-[10px] text-amber-300">HL Outlier</div>
          <div className="mt-0.5 text-base font-semibold text-amber-200">{c.HL ?? 0}</div>
        </div>
        <div className="rounded border border-emerald-500/30 bg-emerald-950/20 p-2">
          <div className="text-[10px] text-emerald-300">LH Outlier</div>
          <div className="mt-0.5 text-base font-semibold text-emerald-200">{c.LH ?? 0}</div>
        </div>
        <div className="rounded border border-slate-700 bg-slate-900/70 p-2">
          <div className="text-[10px] text-slate-400">NS</div>
          <div className="mt-0.5 text-base font-semibold text-slate-300">{c.NS ?? 0}</div>
        </div>
      </div>

      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        <div>
          <p className="font-mono text-[10px] uppercase tracking-wider text-rose-300/90">
            Representative High-High Cluster Wards
          </p>
          <ul className="mt-1 space-y-1 text-xs">
            {block.top_hh_wards.slice(0, 5).map((w) => (
              <li key={w.ward_uid} className="flex items-center justify-between gap-2">
                <Link
                  href={`/neighbourhood?ward=${encodeURIComponent(w.ward_uid)}`}
                  className="truncate text-slate-200 hover:text-rose-200"
                >
                  {w.ward_name}
                </Link>
                <span className="shrink-0 font-mono text-[11px] text-rose-300 tabular-nums">
                  {w.value?.toFixed(2)} °C
                </span>
              </li>
            ))}
          </ul>
        </div>
        <div>
          <p className="font-mono text-[10px] uppercase tracking-wider text-sky-300/90">
            Representative Low-Low Cluster Wards
          </p>
          <ul className="mt-1 space-y-1 text-xs">
            {block.top_ll_wards.slice(0, 5).map((w) => (
              <li key={w.ward_uid} className="flex items-center justify-between gap-2">
                <Link
                  href={`/neighbourhood?ward=${encodeURIComponent(w.ward_uid)}`}
                  className="truncate text-slate-200 hover:text-sky-200"
                >
                  {w.ward_name}
                </Link>
                <span className="shrink-0 font-mono text-[11px] text-sky-300 tabular-nums">
                  {w.value?.toFixed(2)} °C
                </span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </div>
  );
}

export default function SpatialHeatIntelligenceSection() {
  const [scope, setScope] = useState<SpatialHeatScope>("gba_wards");
  const [autocorr, setAutocorr] = useState<SpatialAutocorrelationResponse | null>(null);
  const [urbanPeri, setUrbanPeri] = useState<UrbanPeriUrbanResponse | null>(null);
  const [robust, setRobust] = useState<RobustRelationshipsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    fetchUrbanPeriUrbanAnalysis({ signal: controller.signal })
      .then((res) => setUrbanPeri(res))
      .catch(() => {});
    return () => controller.abort();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    Promise.all([
      fetchSpatialHeatAutocorrelation(scope, { signal: controller.signal }),
      fetchRobustHeatRelationships(scope, { signal: controller.signal }),
    ])
      .then(([acRes, robRes]) => {
        setAutocorr(acRes);
        setRobust(robRes);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted || isIntentionalAbortError(err)) return;
        setError(err instanceof Error ? err.message : "Failed to load spatial heat analysis.");
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [scope]);

  return (
    <section className="mt-12 border-t border-slate-800/80 pt-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="font-mono text-[11px] uppercase tracking-wider text-violet-300/80">
            Stage 16 · Spatially Robust Urban Heat Analysis
          </p>
          <h2 className="mt-1 text-lg font-medium text-slate-100">
            Spatial Autocorrelation, Urban vs. Peri-Urban Shifts &amp; Block-Bootstrapped Associations
          </h2>
          <p className="mt-0.5 text-xs text-slate-400">
            Tests spatial clustering (Global &amp; Local Moran&apos;s I), evaluates the daytime
            correlation reversal across urban/peri-urban strata, and validates relationships via
            spatial block bootstrap and BH-FDR correction.
          </p>
        </div>

        <div
          className="inline-flex rounded-md border border-slate-800 bg-[#0F1622] p-0.5 text-xs"
          role="group"
          aria-label="Spatial analysis scope"
        >
          <button
            type="button"
            onClick={() => setScope("gba_wards")}
            className={`rounded px-2.5 py-1 font-mono text-[11px] transition ${
              scope === "gba_wards"
                ? "bg-violet-600/30 text-violet-100"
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
                ? "bg-violet-600/30 text-violet-100"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            Metro Unique VIIRS Pixels (4,217)
          </button>
        </div>
      </div>

      {loading ? (
        <div className="mt-4 rounded border border-slate-800 bg-[#0F1622]/70 p-4 text-xs text-slate-400">
          Computing spatial autocorrelation and block-bootstrapped relationships...
        </div>
      ) : error ? (
        <div className="mt-4 rounded border border-rose-500/30 bg-rose-950/20 p-4 text-xs text-rose-200">
          {error}
        </div>
      ) : null}

      {/* 1. Global Spatial Autocorrelation (Moran's I) */}
      {autocorr ? (
        <div className="mt-6">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h3 className="text-sm font-semibold text-slate-100">
              1. Global Spatial Autocorrelation (Moran&apos;s I)
            </h3>
            <span className="font-mono text-[10px] text-slate-400">
              {autocorr.weights_specification} · Islands: {autocorr.island_count} · Median neighbors:{" "}
              {autocorr.median_neighbors}
            </span>
          </div>

          <div className="mt-3 overflow-x-auto rounded-lg border border-slate-800/90 bg-[#0F1622]/75">
            <table className="w-full min-w-[640px] border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-slate-800 text-[11px] text-slate-400">
                  <th className="px-4 py-2.5 font-medium">Variable</th>
                  <th className="px-4 py-2.5 font-medium">Moran&apos;s I</th>
                  <th className="px-4 py-2.5 font-medium">z-score</th>
                  <th className="px-4 py-2.5 font-medium">Perm. p</th>
                  <th className="px-4 py-2.5 font-medium">BH-FDR q</th>
                  <th className="px-4 py-2.5 font-medium">Sample (n)</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70 font-mono tabular-nums">
                {autocorr.global_moran.map((m) => (
                  <tr key={m.variable_key} className="hover:bg-slate-900/40">
                    <td className="px-4 py-2.5 font-sans text-slate-200">
                      {m.variable_label}{" "}
                      <span className="font-mono text-[10px] text-slate-500">({m.unit})</span>
                    </td>
                    <td className="px-4 py-2.5 font-semibold text-violet-200">
                      {fmtSigned(m.morans_i, 4)}
                    </td>
                    <td className="px-4 py-2.5 text-slate-300">{fmtSigned(m.z_score, 2)}</td>
                    <td className="px-4 py-2.5 text-slate-300">
                      {m.permutation_p_value !== null ? m.permutation_p_value.toFixed(4) : "—"}
                    </td>
                    <td className="px-4 py-2.5 text-slate-400">
                      {m.fdr_q_value !== null ? m.fdr_q_value : "—"}
                    </td>
                    <td className="px-4 py-2.5 text-slate-400">
                      {m.sample_size.toLocaleString()}
                      {m.missing_count > 0 ? ` (${m.missing_count} miss)` : ""}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {/* 2. Local LISA Clusters (GBA Wards Daytime vs Nighttime) */}
          {autocorr.local_lisa_gba_day && autocorr.local_lisa_gba_night ? (
            <div className="mt-6">
              <h3 className="text-sm font-semibold text-slate-100">
                2. Local Spatial Heat Clusters (GBA 369 Wards — Anselin LISA)
              </h3>
              <p className="mt-0.5 text-xs text-slate-400">
                Identifies spatially contiguous warm clusters (HH) and cool clusters (LL) using 499
                conditional permutations. Local clusters are descriptive spatial patterns, not
                causal proof.
              </p>
              <div className="mt-3 grid gap-4 lg:grid-cols-2">
                <LisaClusterCard
                  block={autocorr.local_lisa_gba_day}
                  title="VIIRS Daytime LST (~1:30 PM)"
                />
                <LisaClusterCard
                  block={autocorr.local_lisa_gba_night}
                  title="VIIRS Nighttime LST (~1:30 AM)"
                />
              </div>
              <GbaLisaClusterMap
                dayBlock={autocorr.local_lisa_gba_day}
                nightBlock={autocorr.local_lisa_gba_night}
              />
            </div>
          ) : null}
        </div>
      ) : null}

      {/* 3. Urban vs Peri-Urban Comparison */}
      {urbanPeri ? (
        <div className="mt-8">
          <h3 className="text-sm font-semibold text-slate-100">
            3. Urban vs. Peri-Urban Composition &amp; Daytime Reversal Analysis (
            {urbanPeri.total_unique_pixels.toLocaleString()} Unique Native VIIRS Pixels)
          </h3>
          <p className="mt-1.5 rounded-lg border border-sky-500/30 bg-sky-950/20 p-3 text-xs leading-5 text-sky-100">
            {urbanPeri.reversal_finding}
          </p>

          <div className="mt-3 overflow-x-auto rounded-lg border border-slate-800/90 bg-[#0F1622]/75">
            <table className="w-full min-w-[760px] border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-slate-800 text-[11px] text-slate-400">
                  <th className="px-3.5 py-2.5 font-medium">Stratum</th>
                  <th className="px-3.5 py-2.5 font-medium">Unique Pixels</th>
                  <th className="px-3.5 py-2.5 font-medium">Built-Up</th>
                  <th className="px-3.5 py-2.5 font-medium">Cropland</th>
                  <th className="px-3.5 py-2.5 font-medium">Tree</th>
                  <th className="px-3.5 py-2.5 font-medium">Day LST</th>
                  <th className="px-3.5 py-2.5 font-medium">Night LST</th>
                  <th className="px-3.5 py-2.5 font-medium">Built↔Day ρ</th>
                  <th className="px-3.5 py-2.5 font-medium">Tree↔Day ρ</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70 font-mono tabular-nums">
                {[...urbanPeri.admin_strata, ...urbanPeri.landcover_strata].map((s) => (
                  <tr key={s.stratum_key} className="hover:bg-slate-900/40">
                    <td className="px-3.5 py-2.5 font-sans text-slate-200">{s.stratum_label}</td>
                    <td className="px-3.5 py-2.5 text-slate-300">
                      {s.n_unique_pixels.toLocaleString()}
                    </td>
                    <td className="px-3.5 py-2.5 text-slate-300">{s.built_up_median_pct}%</td>
                    <td className="px-3.5 py-2.5 text-slate-300">{s.cropland_median_pct}%</td>
                    <td className="px-3.5 py-2.5 text-emerald-300">{s.tree_cover_median_pct}%</td>
                    <td className="px-3.5 py-2.5 text-amber-200">
                      {s.day_lst_median_c.toFixed(2)} °C
                    </td>
                    <td className="px-3.5 py-2.5 text-rose-200">
                      {s.night_lst_median_c.toFixed(2)} °C
                    </td>
                    <td className="px-3.5 py-2.5 text-slate-300">
                      {fmtSigned(s.within_stratum_built_vs_day_rho, 2)}
                    </td>
                    <td className="px-3.5 py-2.5 text-emerald-300">
                      {fmtSigned(s.within_stratum_tree_vs_day_rho, 2)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="mt-2.5 flex items-start gap-2 rounded border border-slate-800 bg-[#0B1019] p-2.5 text-[11px] text-slate-400">
            <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-400" />
            <ul className="list-disc space-y-0.5 pl-4">
              {urbanPeri.classification_limitations.map((l, i) => (
                <li key={i}>{l}</li>
              ))}
            </ul>
          </div>
        </div>
      ) : null}

      {/* 4. Spatially Block-Bootstrapped & Stratified Relationships */}
      {robust ? (
        <div className="mt-8">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h3 className="text-sm font-semibold text-slate-100">
              4. Spatially Robust Attribute–Temperature Relationships
            </h3>
            <span className="font-mono text-[10px] text-slate-400">
              {robust.bootstrap_method} · Control: {robust.stratification_control}
            </span>
          </div>

          <div className="mt-3 overflow-x-auto rounded-lg border border-slate-800/90 bg-[#0F1622]/75">
            <table className="w-full min-w-[800px] border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-slate-800 text-[11px] text-slate-400">
                  <th className="px-3.5 py-2.5 font-medium">Attribute</th>
                  <th className="px-3.5 py-2.5 font-medium">Thermal Target</th>
                  <th className="px-3.5 py-2.5 font-medium">Raw ρ</th>
                  <th className="px-3.5 py-2.5 font-medium">Trimmed ρ</th>
                  <th className="px-3.5 py-2.5 font-medium">Stratified ρ</th>
                  <th className="px-3.5 py-2.5 font-medium">Spatial Block 95% CI</th>
                  <th className="px-3.5 py-2.5 font-medium">Effect Size</th>
                  <th className="px-3.5 py-2.5 font-medium">Persists?</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70 font-mono tabular-nums">
                {robust.relationships.map((r) => (
                  <tr
                    key={`${r.attribute_key}:${r.thermal_key}`}
                    className="hover:bg-slate-900/40"
                  >
                    <td className="px-3.5 py-2.5 font-sans text-slate-200">{r.attribute_label}</td>
                    <td className="px-3.5 py-2.5 font-sans text-slate-300">{r.thermal_label}</td>
                    <td className="px-3.5 py-2.5 text-slate-100">
                      {fmtSigned(r.raw_spearman_rho, 3)}
                    </td>
                    <td className="px-3.5 py-2.5 text-slate-300">
                      {fmtSigned(r.trimmed_spearman_rho, 3)}
                    </td>
                    <td className="px-3.5 py-2.5 text-sky-200">
                      {fmtSigned(r.stratified_adjusted_rho, 3)}
                    </td>
                    <td className="px-3.5 py-2.5 text-slate-300">
                      {r.bootstrap_ci_low !== null && r.bootstrap_ci_high !== null
                        ? `[${fmtSigned(r.bootstrap_ci_low, 3)}, ${fmtSigned(r.bootstrap_ci_high, 3)}]`
                        : "—"}
                    </td>
                    <td className="px-3.5 py-2.5 capitalize text-slate-300">
                      {r.effect_size_tier}
                    </td>
                    <td className="px-3.5 py-2.5">
                      {r.persists_under_spatial_bootstrap ? (
                        <span className="inline-flex items-center gap-1 text-emerald-300">
                          <CheckCircle2 className="h-3.5 w-3.5" /> Yes
                        </span>
                      ) : (
                        <span className="text-slate-500">No</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="mt-3 flex items-start gap-2 rounded border border-amber-500/30 bg-amber-950/15 px-3 py-2.5 text-[11px] leading-4 text-amber-200/90">
            <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-400" />
            <span>{robust.scientific_disclaimer}</span>
          </div>
        </div>
      ) : null}
    </section>
  );
}
