"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { AlertTriangle, ArrowUpRight, RotateCcw, Sparkles, X } from "lucide-react";
import ClimateAdvisorPanel, {
  type ClimateAdvisorContext,
} from "@/components/advisor/ClimateAdvisorPanel";
import {
  buildAdvisorScenarioKey,
  resolveClimateModelParam,
  type Cmip6ScenarioSelection,
} from "@/lib/scenario/scenarioConfig";
import {
  formatWalkDistanceMeters,
  type AggregatedMetricValue,
  type UrbanWardDetailResponse,
  type UrbanWardGridScoreItem,
  type WardAdaptationPriorityDetailResponse,
  type WardCompletenessStatus,
  type WardInterventionsResponse,
} from "@/lib/api";
import WardAdaptationPrioritySection from "@/components/explore/WardAdaptationPrioritySection";
import WardInterventionsSection from "@/components/explore/WardInterventionsSection";
import MultiHazardContextSection from "@/components/explore/MultiHazardContextSection";
import HistoricalDayNightHeatSection from "@/components/explore/HistoricalDayNightHeatSection";
import EvidenceQualityStrip from "@/components/explore/EvidenceQualityStrip";

interface WardContextDrawerProps {
  wardUid: string;
  scenario: Cmip6ScenarioSelection;
  summaryItem: UrbanWardGridScoreItem | null;
  detail: UrbanWardDetailResponse | null;
  priorityDetail?: WardAdaptationPriorityDetailResponse | null;
  priorityLoading?: boolean;
  interventionsData?: WardInterventionsResponse | null;
  interventionsLoading?: boolean;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  onClose: () => void;
}

function fmtNum(val: number | null | undefined, suffix = "", digits = 1): string {
  if (val === null || val === undefined || !Number.isFinite(val)) {
    return "Unavailable";
  }
  return `${val.toFixed(digits)}${suffix}`;
}

function fmtPct(fraction: number | null | undefined): string {
  if (fraction === null || fraction === undefined || !Number.isFinite(fraction)) {
    return "—";
  }
  return `${Math.round(fraction * 100)}%`;
}

function CompletenessBadge({ status }: { status: WardCompletenessStatus }) {
  const styles =
    status === "complete"
      ? "border-emerald-500/30 bg-emerald-950/30 text-emerald-200"
      : status === "partial"
        ? "border-amber-500/40 bg-amber-950/40 text-amber-200"
        : "border-slate-700 bg-slate-900 text-slate-400";
  const label =
    status === "complete"
      ? "Complete"
      : status === "partial"
        ? "Partial"
        : "Unavailable";
  return (
    <span
      className={`rounded border px-1.5 py-0.5 font-mono text-[9px] uppercase tracking-wider ${styles}`}
    >
      {label}
    </span>
  );
}

function MetricQualityRow({
  label,
  metric,
  formatValue,
}: {
  label: string;
  metric: AggregatedMetricValue | null | undefined;
  formatValue: (val: number) => string;
}) {
  if (!metric) {
    return (
      <div className="flex items-baseline justify-between gap-2 py-1 text-xs">
        <span className="text-slate-400">{label}</span>
        <span className="font-mono text-slate-500">Unavailable</span>
      </div>
    );
  }
  return (
    <div className="py-1.5">
      <div className="flex items-baseline justify-between gap-2 text-xs">
        <span className="text-slate-300">{label}</span>
        <span className="font-mono font-medium tabular-nums text-slate-100">
          {metric.value !== null ? formatValue(metric.value) : "Unavailable"}
        </span>
      </div>
      <div className="mt-0.5 flex items-center justify-between gap-2 font-mono text-[10px] text-slate-500 tabular-nums">
        <span>
          Coverage {fmtPct(metric.valid_area_coverage_fraction)} ·{" "}
          {metric.contributing_cell_count} valid
          {metric.missing_cell_count > 0
            ? ` / ${metric.missing_cell_count} missing`
            : ""}{" "}
          H3 cells
        </span>
        <CompletenessBadge status={metric.completeness_status} />
      </div>
    </div>
  );
}

export default function WardContextDrawer({
  wardUid,
  scenario,
  summaryItem,
  detail,
  priorityDetail = null,
  priorityLoading = false,
  interventionsData = null,
  interventionsLoading = false,
  loading,
  error,
  onRetry,
  onClose,
}: WardContextDrawerProps) {
  const [activeTab, setActiveTab] = useState<"telemetry" | "advisor">("telemetry");
  const [advisorMounted, setAdvisorMounted] = useState(false);

  const ward = detail?.ward ?? null;
  const metrics = detail?.metrics ?? null;
  const wardName = ward?.ward_name ?? summaryItem?.ward_name ?? wardUid;
  const corporation = ward?.corporation ?? summaryItem?.corporation ?? "GBA";
  const areaKm2 = ward?.ward_area_km2 ?? summaryItem?.ward_area_km2 ?? null;
  const h3Count =
    ward?.intersecting_h3_cell_count ??
    summaryItem?.intersecting_h3_cell_count ??
    null;
  const isSmallWard =
    ward?.is_small_ward_sub_h3_r8 ??
    summaryItem?.is_small_ward_sub_h3_r8 ??
    false;
  const resolutionWarning =
    detail?.underlying_resolution_warning ??
    ward?.underlying_resolution_warning ??
    summaryItem?.underlying_resolution_warning ??
    null;

  const handleSelectTab = (tab: "telemetry" | "advisor") => {
    setActiveTab(tab);
    if (tab === "advisor") {
      setAdvisorMounted(true);
    }
  };

  const advisorContext = useMemo<ClimateAdvisorContext>(
    () => ({
      contextKey: buildAdvisorScenarioKey("ward-explore", wardUid, scenario),
      contextSummary: `${wardName} (${corporation}) · ${scenario.ssp.toUpperCase()} · ${scenario.year} · M${scenario.month}`,
      requestContext: {
        ward_uid: wardUid,
        requested_aggregation: "ward",
        ssp_scenario: scenario.ssp,
        climate_model: resolveClimateModelParam(scenario.model),
        target_year: scenario.year,
        month: scenario.month,
        include_live_environment: true,
      },
      suggestedQuestions: [
        `Why is ${wardName} prioritised, and which interventions are most suitable here?`,
        `Compare cool roofs and urban tree planting for ${wardName}.`,
        `What information is missing before recommending interventions for ${wardName}?`,
        `How does ${wardName} compare with ${corporation} Corporation, and does SSP5-8.5 change its priority?`,
      ],
      followUpQuestions: [
        `Compare cool roofs and urban tree planting for ${wardName}.`,
        `What information is missing before recommending interventions for ${wardName}?`,
        `Compare shaded pedestrian corridors and neighbourhood parks for ${wardName}.`,
      ],
    }),
    [wardUid, wardName, corporation, scenario],
  );

  return (
    <aside
      aria-label="Selected GBA ward dossier"
      className="pointer-events-auto absolute bottom-4 right-4 top-4 z-30 flex w-[min(392px,calc(100vw-2rem))] flex-col overflow-hidden rounded border border-slate-800 bg-[#0F1622]/96 text-slate-100 shadow-2xl"
    >
      {/* Header: Ward Identity */}
      <div className="border-b border-slate-800 px-4 pb-3 pt-3.5">
        <div className="flex items-start justify-between gap-3">
          <div>
            <p className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
              GBA Ward · {corporation} Corporation
            </p>
            <h2 className="mt-0.5 text-base font-semibold text-slate-50">
              {wardName}
            </h2>
            <p className="mt-0.5 font-mono text-[11px] text-slate-400 tabular-nums">
              {wardUid}
              {areaKm2 !== null ? ` · ${areaKm2.toFixed(2)} km²` : ""}
              {h3Count !== null ? ` · ${h3Count} H3 r8 cells` : ""}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-100"
            aria-label="Close ward drawer"
          >
            <X size={16} />
          </button>
        </div>

        {/* Underlying analytical resolution note */}
        <p className="mt-2 text-[10px] leading-4 text-slate-400">
          Area-weighted ward aggregate of underlying H3 resolution-8 analytical data
          (~0.74 km² cells), not independent sub-ward measurements.
        </p>

        {/* Small-ward resolution warning */}
        {isSmallWard && resolutionWarning ? (
          <div
            role="note"
            className="mt-2 flex items-start gap-2 rounded border border-amber-500/40 bg-amber-950/30 px-2.5 py-2 text-[11px] leading-4 text-amber-200"
          >
            <AlertTriangle size={13} className="mt-0.5 shrink-0 text-amber-300" />
            <span>{resolutionWarning}</span>
          </div>
        ) : null}

        {/* Compact Header-Level Telemetry / Advisor Tabs */}
        <div
          role="tablist"
          aria-label="Ward inspector view"
          className="mt-3 grid grid-cols-2 gap-1 rounded bg-[#090E16] p-1"
        >
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "telemetry"}
            onClick={() => handleSelectTab("telemetry")}
            className={`rounded px-2.5 py-1 text-xs font-medium transition-colors ${
              activeTab === "telemetry"
                ? "bg-slate-800 text-slate-50"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            Telemetry
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "advisor"}
            onClick={() => handleSelectTab("advisor")}
            className={`inline-flex items-center justify-center gap-1.5 rounded px-2.5 py-1 text-xs font-medium transition-colors ${
              activeTab === "advisor"
                ? "bg-slate-800 text-amber-200"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <Sparkles size={12} className="text-amber-300/80" />
            Advisor
          </button>
        </div>
      </div>

      {/* Scrollable Body — Telemetry & Advisor kept mounted across tab switches */}
      <div className="flex-1 overflow-y-auto px-4">
        <div
          role="tabpanel"
          className={
            activeTab === "telemetry" ? "divide-y divide-slate-800/80" : "hidden"
          }
        >
        {error ? (
          <div
            role="alert"
            className="my-3.5 flex items-start justify-between gap-2 rounded border border-rose-900/60 bg-rose-950/30 px-3 py-2.5 text-xs text-rose-200"
          >
            <div className="flex items-start gap-2">
              <AlertTriangle size={13} className="mt-0.5 shrink-0 text-rose-400" />
              <span>Failed to load ward metrics: {error}</span>
            </div>
            <button
              type="button"
              onClick={onRetry}
              className="inline-flex shrink-0 items-center gap-1 rounded border border-rose-800/70 px-2 py-0.5 text-[11px] font-medium text-rose-100 hover:bg-rose-900/40"
            >
              <RotateCcw size={11} />
              Retry
            </button>
          </div>
        ) : null}

        {loading && !metrics ? (
          <p className="py-5 text-xs text-slate-400">
            Loading ward-level H3 aggregates...
          </p>
        ) : metrics ? (
          <>
            {/* Evidence Quality & Uncertainty Strip */}
            <div className="py-3">
              <EvidenceQualityStrip
                evidenceTypes={[
                  "Normative Index",
                  "Projected Climate",
                  "Modelled ML",
                  "Measured Remote Sensing",
                  "Proxy",
                ]}
                coverageFraction={
                  metrics.vulnerability.composite_vulnerability
                    .valid_area_coverage_fraction
                }
                completenessStatus={
                  priorityDetail?.data_completeness ??
                  metrics.vulnerability.composite_vulnerability
                    .completeness_status
                }
                isSmallWard={isSmallWard}
                rankingRobustness={
                  priorityDetail?.sensitivity_summary?.ranking_robustness ??
                  null
                }
                p10Rank={priorityDetail?.sensitivity_summary?.p10_rank ?? null}
                p90Rank={priorityDetail?.sensitivity_summary?.p90_rank ?? null}
                top20Frequency={
                  priorityDetail?.sensitivity_summary?.top20_frequency ?? null
                }
                cmip6TmaxMedian={metrics.cmip6.tmax_c.value}
                cmip6TmaxMin={metrics.cmip6.tmax_c.ensemble_min ?? null}
                cmip6TmaxMax={metrics.cmip6.tmax_c.ensemble_max ?? null}
                cmip6GcmCount={metrics.cmip6.is_ensemble ? 3 : 1}
                includeTrackBNote={true}
                variant="compact"
              />
            </div>

            {/* 0. Adaptation Priority Index & Sensitivity Analysis */}
            <WardAdaptationPrioritySection
              detail={priorityDetail}
              loading={priorityLoading}
              variant="compact"
            />

            {/* 0b. Intervention Intelligence */}
            <WardInterventionsSection
              data={interventionsData}
              loading={interventionsLoading}
              variant="compact"
            />

            {/* 0c. Integrated Heat & Air-Quality Context (Stage 12.8) */}
            <MultiHazardContextSection
              wardUid={wardUid}
              scenario={scenario}
              variant="compact"
            />

            {/* 0d. Historical Day/Night Satellite LST (Stage 13 — NASA VIIRS VNP21A2.002) */}
            <HistoricalDayNightHeatSection
              scope="gba_ward"
              unitId={wardUid}
              variant="compact"
            />

            {/* 1. Track B Surface Heat (ΔLST) */}
            <section className="py-3.5">
              <div className="flex items-baseline justify-between gap-2">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                  Surface Heat Anomaly (ΔLST)
                </h3>
                <span className="rounded border border-amber-500/30 bg-amber-950/30 px-1.5 py-0.5 font-mono text-[10px] text-amber-200">
                  Modelled
                </span>
              </div>

              <div className="mt-2">
                <MetricQualityRow
                  label="Track B Daytime ΔLST"
                  metric={metrics.track_b_lst.predicted_delta_lst_c}
                  formatValue={(v) => `${v >= 0 ? "+" : ""}${v.toFixed(2)} °C`}
                />
              </div>

              <dl className="mt-2 grid grid-cols-3 gap-2 border-t border-slate-800/60 pt-2 text-[11px] tabular-nums">
                <div>
                  <dt className="text-slate-500">Tree Cover</dt>
                  <dd className="font-mono text-slate-200">
                    {metrics.track_b_lst.tree_cover_fraction?.value !== null &&
                    metrics.track_b_lst.tree_cover_fraction?.value !== undefined
                      ? `${(metrics.track_b_lst.tree_cover_fraction.value * 100).toFixed(1)}%`
                      : "Unavailable"}
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">Built-up</dt>
                  <dd className="font-mono text-slate-200">
                    {metrics.track_b_lst.built_up_fraction?.value !== null &&
                    metrics.track_b_lst.built_up_fraction?.value !== undefined
                      ? `${(metrics.track_b_lst.built_up_fraction.value * 100).toFixed(1)}%`
                      : "Unavailable"}
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">Water</dt>
                  <dd className="font-mono text-slate-200">
                    {metrics.track_b_lst.water_fraction?.value !== null &&
                    metrics.track_b_lst.water_fraction?.value !== undefined
                      ? `${(metrics.track_b_lst.water_fraction.value * 100).toFixed(1)}%`
                      : "Unavailable"}
                  </dd>
                </div>
              </dl>
            </section>

            {/* 2. CMIP6 Macro-Climate Scenario */}
            <section className="py-3.5">
              <div className="flex items-baseline justify-between gap-2">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                  CMIP6 Macro-Climate Scenario
                </h3>
                <span className="rounded border border-emerald-500/30 bg-emerald-950/30 px-1.5 py-0.5 font-mono text-[10px] text-emerald-200">
                  Projected
                </span>
              </div>
              <p className="mt-1 font-mono text-[10px] text-slate-400">
                {metrics.cmip6.ssp_label ?? scenario.ssp.toUpperCase()} ·{" "}
                {metrics.cmip6.resolved_climate_period ?? scenario.year} · M
                {metrics.cmip6.month ?? scenario.month} ·{" "}
                {metrics.cmip6.is_ensemble ? "3-GCM Median" : metrics.cmip6.model}
              </p>

              <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1.5 text-xs tabular-nums">
                <dt className="text-slate-400">Projected Tmax</dt>
                <dd className="text-right font-mono text-slate-100">
                  {fmtNum(metrics.cmip6.tmax_c.value, " °C")}
                  {metrics.cmip6.is_ensemble &&
                  metrics.cmip6.tmax_c.ensemble_min != null &&
                  metrics.cmip6.tmax_c.ensemble_max != null ? (
                    <span className="ml-1 text-[10px] text-slate-400">
                      ({metrics.cmip6.tmax_c.ensemble_min.toFixed(1)}–
                      {metrics.cmip6.tmax_c.ensemble_max.toFixed(1)})
                    </span>
                  ) : null}
                </dd>
                <dt className="text-slate-400">Projected Tmin</dt>
                <dd className="text-right font-mono text-slate-200">
                  {fmtNum(metrics.cmip6.tmin_c.value, " °C")}
                </dd>
                <dt className="text-slate-400">Monthly Precip</dt>
                <dd className="text-right font-mono text-slate-200">
                  {fmtNum(metrics.cmip6.precipitation_mm.value, " mm", 0)}
                </dd>
              </dl>
              <p className="mt-1.5 text-[10px] leading-4 text-slate-500">
                Native {metrics.cmip6.native_resolution}. Ward aggregation summarizes
                overlapping regional climate pixels and does not create sub-4.5 km
                climate resolution.
              </p>
            </section>

            {/* 3. Vulnerability Indices & Population Density Context */}
            <section className="py-3.5">
              <div className="flex items-baseline justify-between gap-2">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                  Vulnerability Indices
                </h3>
                <span className="font-mono text-[10px] text-slate-400">
                  0–100 area-weighted
                </span>
              </div>

              <div className="mt-1.5 divide-y divide-slate-800/50">
                <MetricQualityRow
                  label="Composite Thermal Vulnerability"
                  metric={metrics.vulnerability.composite_vulnerability}
                  formatValue={(v) => `${v.toFixed(1)} / 100`}
                />
                <MetricQualityRow
                  label="CMIP6 Macro Heat Hazard"
                  metric={metrics.vulnerability.heat_hazard}
                  formatValue={(v) => `${v.toFixed(1)} / 100`}
                />
                <MetricQualityRow
                  label="Surface Heat Sensitivity"
                  metric={metrics.vulnerability.heat_sensitivity}
                  formatValue={(v) => `${v.toFixed(1)} / 100`}
                />
                <MetricQualityRow
                  label="Green & Blue Cooling Capacity"
                  metric={metrics.vulnerability.green_cooling}
                  formatValue={(v) => `${v.toFixed(1)} / 100`}
                />
                <MetricQualityRow
                  label="Population Exposure (2020)"
                  metric={metrics.vulnerability.population_exposure}
                  formatValue={(v) => `${v.toFixed(1)} / 100`}
                />
                {metrics.population.worldpop_density_per_km2_estimate ? (
                  <MetricQualityRow
                    label="WorldPop Density Est. (2020)"
                    metric={metrics.population.worldpop_density_per_km2_estimate}
                    formatValue={(v) => `${Math.round(v).toLocaleString()} /km²`}
                  />
                ) : null}
              </div>
              <p className="mt-1.5 text-[10px] leading-4 text-slate-500">
                Population density is a 2020 WorldPop area-weighted density estimate;
                ward headcount totals are not invented.
              </p>
            </section>

            {/* 4. Street & Amenity Accessibility */}
            <section className="py-3.5">
              <div className="flex items-baseline justify-between gap-2">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                  Street &amp; Amenity Access
                </h3>
                <CompletenessBadge
                  status={metrics.accessibility.accessibility_completeness_status}
                />
              </div>

              <div className="mt-1.5 divide-y divide-slate-800/50">
                <MetricQualityRow
                  label="Accessibility Score"
                  metric={metrics.accessibility.network_accessibility_score}
                  formatValue={(v) => `${v.toFixed(1)} / 100`}
                />
                <MetricQualityRow
                  label="Street Connectivity"
                  metric={metrics.accessibility.network_connectivity_score}
                  formatValue={(v) => `${v.toFixed(1)} / 100`}
                />
                <MetricQualityRow
                  label="Nearest Park / Rec (Walk)"
                  metric={metrics.accessibility.nearest_park_walk_m}
                  formatValue={(v) => formatWalkDistanceMeters(v)}
                />
                <MetricQualityRow
                  label="Nearest Hospital (Walk)"
                  metric={metrics.accessibility.nearest_hospital_walk_m}
                  formatValue={(v) => formatWalkDistanceMeters(v)}
                />
              </div>
              <p className="mt-1.5 font-mono text-[10px] text-slate-500 tabular-nums">
                H3 cells: {metrics.accessibility.complete_cell_count} complete ·{" "}
                {metrics.accessibility.partial_cell_count} partial ·{" "}
                {metrics.accessibility.unavailable_cell_count} unavailable
              </p>
            </section>

            {/* 5. Progressive Disclosure: Methodology & Provenance */}
            <section className="py-3.5">
              <details className="text-[11px] text-slate-400">
                <summary className="cursor-pointer select-none font-medium text-slate-300 hover:text-slate-100">
                  Methodology, provenance &amp; limitations
                </summary>
                <div className="mt-2 space-y-2 text-[10px] leading-4 text-slate-400">
                  <p>
                    <strong className="text-slate-300">Aggregation:</strong> Exact
                    EPSG:32643 polygon intersection (ward ∩ H3 r8 cell) area-weighted
                    mean. Valid coverage is calculated against complete ward area;
                    missing H3 cells are excluded from the denominator and never
                    converted to zero.
                  </p>
                  <p>
                    <strong className="text-slate-300">Boundary source:</strong>{" "}
                    Greater Bengaluru Authority (GBA) 369-ward final delimitation
                    (Government of Karnataka UDD Gazette, Nov 19 / Dec 1, 2025) across
                    5 city corporations, via OpenCity / Oorvani Foundation &amp;
                    BharAtlas.
                  </p>
                  {metrics.track_b_lst.model_version ? (
                    <p>
                      <strong className="text-slate-300">Track B model:</strong>{" "}
                      {metrics.track_b_lst.model_version}
                      {metrics.track_b_lst.model_sha256
                        ? ` (SHA ${metrics.track_b_lst.model_sha256.slice(0, 12)})`
                        : ""}
                      . Static 2021–2025 daytime Landsat surface anomaly (~10:30 AM);
                      independent of CMIP6 SSP controls.
                    </p>
                  ) : null}
                  {ward?.assembly_constituency ? (
                    <p>
                      <strong className="text-slate-300">Constituency / Zone:</strong>{" "}
                      {ward.assembly_constituency}
                      {ward.zone_name ? ` · ${ward.zone_name}` : ""}
                    </p>
                  ) : null}
                </div>
              </details>
            </section>
          </>
        ) : null}
        </div>

        {/* Advisor Tab Panel (mounted on first open and kept alive across tab switches) */}
        <div
          role="tabpanel"
          className={activeTab === "advisor" ? "py-3.5" : "hidden"}
        >
          {advisorMounted ? (
            <ClimateAdvisorPanel
              title="Ward Intelligence"
              variant="compact"
              context={advisorContext}
              placeholder={`Ask about ${wardName}'s heat, vulnerability, or ${corporation} comparison...`}
            />
          ) : null}
        </div>
      </div>

      {/* Footer CTA to full Neighbourhood / Ward Dossier */}
      <div className="border-t border-slate-800 px-4 py-3">
        <Link
          href={`/neighbourhood?ward=${encodeURIComponent(wardUid)}`}
          className="flex w-full items-center justify-center gap-1.5 rounded bg-slate-100 px-3 py-2 text-xs font-semibold text-slate-950 transition-colors hover:bg-white"
        >
          Open Full Ward Dossier
          <ArrowUpRight size={14} />
        </Link>
      </div>
    </aside>
  );
}
