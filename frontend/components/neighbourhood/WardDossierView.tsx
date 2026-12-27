"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { AlertTriangle, ArrowLeft, RotateCcw } from "lucide-react";
import ClimateAdvisorPanel, {
  type ClimateAdvisorContext,
} from "@/components/advisor/ClimateAdvisorPanel";
import ScenarioSelectors from "@/components/scenario/ScenarioSelectors";
import { useScenario } from "@/lib/scenario/ScenarioContext";
import {
  MODEL_OPTIONS,
  MONTH_OPTIONS,
  PERIOD_OPTIONS,
  SSP_OPTIONS,
  buildAdvisorScenarioKey,
  resolveClimateModelParam,
} from "@/lib/scenario/scenarioConfig";
import {
  fetchAdaptationPriorityWardDetail,
  fetchUrbanWardDetail,
  fetchWardInterventions,
  formatWalkDistanceMeters,
  isIntentionalAbortError,
  type AggregatedMetricValue,
  type UrbanWardDetailResponse,
  type WardAdaptationPriorityDetailResponse,
  type WardCompletenessStatus,
  type WardInterventionsResponse,
} from "@/lib/api";
import WardAdaptationPrioritySection from "@/components/explore/WardAdaptationPrioritySection";
import WardInterventionsSection from "@/components/explore/WardInterventionsSection";
import MultiHazardContextSection from "@/components/explore/MultiHazardContextSection";
import HistoricalDayNightHeatSection from "@/components/explore/HistoricalDayNightHeatSection";
import EvidenceQualityStrip from "@/components/explore/EvidenceQualityStrip";
import WardAttributeProfileSection from "@/components/neighbourhood/WardAttributeProfileSection";
import WardAdaptationDecisionSection from "@/components/neighbourhood/WardAdaptationDecisionSection";

interface WardDossierViewProps {
  wardUid: string;
}

function fmt(val: number | null | undefined, suffix = "", digits = 1): string {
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
      className={`rounded border px-1.5 py-0.5 font-mono text-[10px] uppercase tracking-wider ${styles}`}
    >
      {label}
    </span>
  );
}

function MetricCard({
  label,
  metric,
  formatValue,
}: {
  label: string;
  metric: AggregatedMetricValue | null | undefined;
  formatValue: (v: number) => string;
}) {
  return (
    <div className="rounded border border-slate-800/80 bg-[#0F1622]/70 p-3.5">
      <div className="flex items-start justify-between gap-2">
        <p className="text-xs text-slate-400">{label}</p>
        {metric ? <CompletenessBadge status={metric.completeness_status} /> : null}
      </div>
      <p className="mt-1.5 font-mono text-xl font-semibold tabular-nums text-slate-100">
        {metric && metric.value !== null ? formatValue(metric.value) : "Unavailable"}
      </p>
      {metric ? (
        <p className="mt-1 font-mono text-[10px] text-slate-500 tabular-nums">
          Coverage {fmtPct(metric.valid_area_coverage_fraction)} ·{" "}
          {metric.contributing_cell_count} valid
          {metric.missing_cell_count > 0
            ? ` / ${metric.missing_cell_count} missing`
            : ""}{" "}
          H3 cells
        </p>
      ) : null}
    </div>
  );
}

export default function WardDossierView({ wardUid }: WardDossierViewProps) {
  const { scenario, setScenario } = useScenario();
  const [detail, setDetail] = useState<UrbanWardDetailResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [retryCount, setRetryCount] = useState(0);

  const [priorityDetail, setPriorityDetail] =
    useState<WardAdaptationPriorityDetailResponse | null>(null);
  const [priorityLoading, setPriorityLoading] = useState(false);

  const [interventionsData, setInterventionsData] =
    useState<WardInterventionsResponse | null>(null);
  const [interventionsLoading, setInterventionsLoading] = useState(false);

  const [sspDetails, setSspDetails] = useState<
    Record<string, UrbanWardDetailResponse | null>
  >({});
  const [sspLoading, setSspLoading] = useState(false);

  const loadWardDetail = useCallback(() => {
    setRetryCount((n) => n + 1);
  }, []);

  // Fetch active-scenario ward detail
  useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();
    setLoading(true);
    setError(null);

    fetchUrbanWardDetail(
      wardUid,
      {
        year: scenario.year,
        scenario: scenario.ssp,
        model: resolveClimateModelParam(scenario.model),
        month: scenario.month,
      },
      {
        ...(retryCount > 0 ? { bypassCache: true } : {}),
        signal: controller.signal,
      },
    )
      .then((resp) => {
        if (!cancelled) {
          setDetail(resp);
        }
      })
      .catch((err: unknown) => {
        if (cancelled || isIntentionalAbortError(err)) return;
        setDetail(null);
        setError(
          err instanceof Error ? err.message : "Failed to load GBA ward dossier.",
        );
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [wardUid, scenario, retryCount]);

  // Fetch Adaptation Priority Index + sensitivity analysis for this ward
  useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();
    setPriorityLoading(true);
    fetchAdaptationPriorityWardDetail(
      wardUid,
      {
        year: scenario.year,
        scenario: scenario.ssp,
        model: resolveClimateModelParam(scenario.model),
        month: scenario.month,
      },
      {
        ...(retryCount > 0 ? { bypassCache: true } : {}),
        signal: controller.signal,
      },
    )
      .then((resp) => {
        if (!cancelled) setPriorityDetail(resp);
      })
      .catch((err: unknown) => {
        if (cancelled || isIntentionalAbortError(err)) return;
        setPriorityDetail(null);
      })
      .finally(() => {
        if (!cancelled) setPriorityLoading(false);
      });
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [wardUid, scenario, retryCount]);

  // Fetch Stage 8 Intervention Intelligence for this ward
  useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();
    setInterventionsLoading(true);
    fetchWardInterventions(
      wardUid,
      {
        year: scenario.year,
        scenario: scenario.ssp,
        model: resolveClimateModelParam(scenario.model),
        month: scenario.month,
      },
      {
        ...(retryCount > 0 ? { bypassCache: true } : {}),
        signal: controller.signal,
      },
    )
      .then((resp) => {
        if (!cancelled) setInterventionsData(resp);
      })
      .catch((err: unknown) => {
        if (cancelled || isIntentionalAbortError(err)) return;
        setInterventionsData(null);
      })
      .finally(() => {
        if (!cancelled) setInterventionsLoading(false);
      });
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [wardUid, scenario, retryCount]);

  // Fetch all 4 CMIP6 SSP pathways for this ward
  useEffect(() => {
    let cancelled = false;
    setSspLoading(true);
    const modelParam = resolveClimateModelParam(scenario.model);

    Promise.all(
      SSP_OPTIONS.map((opt) =>
        fetchUrbanWardDetail(wardUid, {
          year: scenario.year,
          scenario: opt.value,
          model: modelParam,
          month: scenario.month,
        })
          .then((r) => [opt.value, r] as const)
          .catch(() => [opt.value, null] as const),
      ),
    )
      .then((entries) => {
        if (!cancelled) {
          setSspDetails(Object.fromEntries(entries));
        }
      })
      .finally(() => {
        if (!cancelled) setSspLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [wardUid, scenario.year, scenario.month, scenario.model, retryCount]);

  const ward = detail?.ward ?? null;
  const metrics = detail?.metrics ?? null;
  const wardName = ward?.ward_name ?? wardUid;
  const corporation = ward?.corporation ?? "GBA";
  const isSmallWard = ward?.is_small_ward_sub_h3_r8 ?? false;
  const resolutionWarning =
    detail?.underlying_resolution_warning ?? ward?.underlying_resolution_warning ?? null;

  const activePeriodLabel =
    PERIOD_OPTIONS.find((o) => o.year === scenario.year)?.label ?? String(scenario.year);
  const activeMonthLabel =
    MONTH_OPTIONS.find((o) => o.month === scenario.month)?.label ?? `Month ${scenario.month}`;
  const activeModelLabel =
    MODEL_OPTIONS.find((o) => o.value === scenario.model)?.label ?? scenario.model;
  const comparisonSsp = scenario.ssp === "ssp585" ? "ssp126" : "ssp585";

  const advisorContext = useMemo<ClimateAdvisorContext>(
    () => ({
      contextKey: buildAdvisorScenarioKey(
        "ward-dossier",
        wardUid,
        scenario,
        { ...scenario, ssp: comparisonSsp },
      ),
      contextSummary: `${wardName} (${corporation}) · ${scenario.ssp.toUpperCase()} vs ${comparisonSsp.toUpperCase()} · ${scenario.year} · M${scenario.month}`,
      scopeNote:
        "Bound to this GBA administrative ward via exact area-weighted H3 r8 aggregation, including direct area-weighted corporation comparisons.",
      requestContext: {
        ward_uid: wardUid,
        requested_aggregation: "ward",
        ssp_scenario: scenario.ssp,
        climate_model: resolveClimateModelParam(scenario.model),
        target_year: scenario.year,
        month: scenario.month,
        comparison_scenario: comparisonSsp,
        comparison_year: scenario.year,
        comparison_month: scenario.month,
        include_live_environment: true,
      },
      suggestedQuestions: [
        `Why is ${wardName} prioritised, and which interventions are most suitable here?`,
        `Compare cool roofs and urban tree planting for ${wardName}.`,
        `What information is missing before recommending interventions for ${wardName}?`,
        `How do ${scenario.ssp.toUpperCase()} and ${comparisonSsp.toUpperCase()} affect ${wardName}'s priority and suitability?`,
      ],
      followUpQuestions: [
        `Compare shaded pedestrian corridors and neighbourhood parks for ${wardName}.`,
        `What information is missing before recommending interventions for ${wardName}?`,
        `How does ${wardName} compare with the rest of ${corporation} Corporation?`,
      ],
    }),
    [wardUid, wardName, corporation, scenario, comparisonSsp],
  );

  return (
    <main className="mx-auto max-w-5xl px-4 py-8 sm:px-6 lg:px-8">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-800/80 pb-6">
        <div>
          <Link
            href="/explore"
            className="inline-flex items-center gap-1.5 text-xs text-slate-400 hover:text-slate-100"
          >
            <ArrowLeft size={13} />
            Back to Explore Map
          </Link>
          <p className="mt-2 font-mono text-[11px] uppercase tracking-wider text-sky-300/80">
            GBA Administrative Ward Dossier · {corporation} Corporation
          </p>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight text-slate-50">
            {wardName}
          </h1>
          <p className="mt-1 font-mono text-xs text-slate-400 tabular-nums">
            {wardUid}
            {ward ? ` · ${ward.ward_area_km2.toFixed(2)} km²` : ""}
            {ward ? ` · ${ward.intersecting_h3_cell_count} intersecting H3 r8 cells` : ""}
            {ward?.assembly_constituency ? ` · ${ward.assembly_constituency}` : ""}
          </p>
        </div>

        <ScenarioSelectors
          value={scenario}
          onChange={setScenario}
          layout="inline"
          ariaPrefix="Ward dossier CMIP6"
        />
      </div>

      {/* Explicit Spatial Scope Disclosure */}
      <div className="mt-5 border-l-2 border-sky-500/60 pl-3.5 text-xs leading-5 text-slate-400">
        <strong className="font-medium text-slate-200">Spatial scope note:</strong>{" "}
        This dossier presents area-weighted GBA ward aggregates computed from exact
        EPSG:32643 intersections with canonical H3 resolution-8 cells (~0.74 km²). It is
        an administrative aggregation of H3 analytical layers, not independent sub-ward
        measurements.
      </div>

      {/* Small-ward resolution warning */}
      {isSmallWard && resolutionWarning ? (
        <div
          role="note"
          className="mt-4 flex items-start gap-2.5 rounded border border-amber-500/40 bg-amber-950/30 px-3.5 py-2.5 text-xs leading-5 text-amber-200"
        >
          <AlertTriangle size={15} className="mt-0.5 shrink-0 text-amber-300" />
          <span>{resolutionWarning}</span>
        </div>
      ) : null}

      {/* Error State */}
      {error ? (
        <div
          role="alert"
          className="mt-6 flex items-center justify-between gap-3 rounded border border-rose-900/60 bg-rose-950/30 px-4 py-3 text-xs text-rose-200"
        >
          <div className="flex items-center gap-2">
            <AlertTriangle size={14} className="shrink-0 text-rose-400" />
            <span>Failed to load ward dossier: {error}</span>
          </div>
          <button
            type="button"
            onClick={loadWardDetail}
            className="inline-flex shrink-0 items-center gap-1 rounded border border-rose-800/70 px-2.5 py-1 text-[11px] font-medium text-rose-100 hover:bg-rose-900/40"
          >
            <RotateCcw size={11} />
            Retry
          </button>
        </div>
      ) : null}

      {loading && !metrics ? (
        <p className="mt-8 text-xs text-slate-400">Loading GBA ward metrics...</p>
      ) : metrics ? (
        <>
          {/* Evidence Quality & Uncertainty Strip */}
          <EvidenceQualityStrip
            evidenceTypes={[
              "Normative Index",
              "Projected Climate",
              "Modelled ML",
              "Measured Remote Sensing",
              "Proxy",
            ]}
            coverageFraction={Math.min(
              metrics.track_b_lst.built_up_fraction?.valid_area_coverage_fraction ?? 1,
              metrics.track_b_lst.predicted_delta_lst_c.valid_area_coverage_fraction,
              metrics.cmip6.tmax_c.valid_area_coverage_fraction,
              metrics.vulnerability.composite_vulnerability.valid_area_coverage_fraction,
              metrics.accessibility.network_accessibility_score.valid_area_coverage_fraction,
            )}
            completenessStatus={
              priorityDetail?.data_completeness ??
              (metrics.accessibility.accessibility_completeness_status === "partial"
                ? "partial"
                : metrics.vulnerability.composite_vulnerability.completeness_status)
            }
            categoryCompleteness={[
              {
                label: "Physical",
                status:
                  metrics.track_b_lst.built_up_fraction?.completeness_status ?? "complete",
                coverageFraction:
                  metrics.track_b_lst.built_up_fraction?.valid_area_coverage_fraction ?? 1,
              },
              {
                label: "Thermal",
                status: metrics.track_b_lst.predicted_delta_lst_c.completeness_status,
                coverageFraction:
                  metrics.track_b_lst.predicted_delta_lst_c.valid_area_coverage_fraction,
              },
              {
                label: "Climate",
                status: metrics.cmip6.tmax_c.completeness_status,
                coverageFraction: metrics.cmip6.tmax_c.valid_area_coverage_fraction,
              },
              {
                label: "Vulnerability",
                status: metrics.vulnerability.composite_vulnerability.completeness_status,
                coverageFraction:
                  metrics.vulnerability.composite_vulnerability.valid_area_coverage_fraction,
              },
              {
                label: "Accessibility",
                status: metrics.accessibility.accessibility_completeness_status,
                coverageFraction:
                  metrics.accessibility.network_accessibility_score
                    .valid_area_coverage_fraction,
                detail: `${metrics.accessibility.complete_cell_count} complete, ${metrics.accessibility.partial_cell_count} partial, ${metrics.accessibility.unavailable_cell_count} unavailable H3 cells`,
              },
              {
                label: "Interventions",
                status: interventionsData ? "complete" : "partial",
              },
            ]}
            isSmallWard={Boolean(ward?.is_small_ward_sub_h3_r8)}
            rankingRobustness={
              priorityDetail?.sensitivity_summary?.ranking_robustness ?? null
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
            variant="full"
          />

          {/* Section 0: Adaptation Priority Index & Sensitivity Analysis */}
          <WardAdaptationPrioritySection
            detail={priorityDetail}
            loading={priorityLoading}
            variant="full"
          />

          {/* Section 0b: Evidence-Backed Intervention Intelligence */}
          <WardInterventionsSection
            data={interventionsData}
            loading={interventionsLoading}
            variant="full"
          />

          {/* Section 0c: Integrated Heat & Air-Quality Context (Stage 12.8) */}
          <MultiHazardContextSection
            wardUid={wardUid}
            scenario={scenario}
            variant="full"
          />

          {/* Section 0d: Historical Day/Night Satellite LST (Stage 13 — NASA VIIRS VNP21A2.002) */}
          <HistoricalDayNightHeatSection
            scope="gba_ward"
            unitId={wardUid}
            variant="full"
          />

          {/* Section 1: Track B Daytime Surface ΔLST */}
          <section className="mt-8 border-t border-slate-800/80 pt-6">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <div>
                <p className="font-mono text-[11px] uppercase tracking-wider text-amber-300/80">
                  Modelled · Static Structural Baseline
                </p>
                <h2 className="mt-1 text-lg font-medium text-slate-100">
                  Daytime Surface Temperature Anomaly (Track B ΔLST)
                </h2>
              </div>
              {metrics.track_b_lst.model_version ? (
                <span className="font-mono text-xs text-slate-500">
                  {metrics.track_b_lst.model_version}
                  {metrics.track_b_lst.model_sha256
                    ? ` · SHA ${metrics.track_b_lst.model_sha256.slice(0, 12)}`
                    : ""}
                </span>
              ) : null}
            </div>

            <div className="mt-4 grid gap-3 sm:grid-cols-4">
              <MetricCard
                label="Track B Daytime ΔLST"
                metric={metrics.track_b_lst.predicted_delta_lst_c}
                formatValue={(v) => `${v >= 0 ? "+" : ""}${v.toFixed(2)} °C`}
              />
              <MetricCard
                label="Tree Canopy (WorldCover)"
                metric={metrics.track_b_lst.tree_cover_fraction}
                formatValue={(v) => `${(v * 100).toFixed(1)}%`}
              />
              <MetricCard
                label="Built-Up Surface"
                metric={metrics.track_b_lst.built_up_fraction}
                formatValue={(v) => `${(v * 100).toFixed(1)}%`}
              />
              <MetricCard
                label="Water Surface"
                metric={metrics.track_b_lst.water_fraction}
                formatValue={(v) => `${(v * 100).toFixed(1)}%`}
              />
            </div>
            <p className="mt-2.5 text-[11px] leading-4 text-slate-500">
              Scene-relative daytime Landsat surface-temperature anomaly (~10:30 AM local
              solar time, referenced to Bengaluru&apos;s terrestrial median). Static
              2021–2025 baseline independent of CMIP6 SSP controls; distinct from 2m air
              temperature.
            </p>
          </section>

          {/* Stage 17: Integrated Adaptation Decision Intelligence */}
          <WardAdaptationDecisionSection wardUid={wardUid} />

          {/* Stage 15: Ward Physical Attribute Profile (separated from vulnerability scores) */}
          <WardAttributeProfileSection wardUid={wardUid} />

          {/* Section 2: Vulnerability Indices & Population Density Context */}
          <section className="mt-8 border-t border-slate-800/80 pt-6">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <div>
                <p className="font-mono text-[11px] uppercase tracking-wider text-slate-400">
                  Area-Weighted H3 Vulnerability Indices (0–100)
                </p>
                <h2 className="mt-1 text-lg font-medium text-slate-100">
                  Thermal Vulnerability &amp; Population Exposure
                </h2>
              </div>
              <span className="font-mono text-xs text-slate-500">
                {scenario.ssp.toUpperCase()} · {activePeriodLabel} · {activeMonthLabel}
              </span>
            </div>

            <div className="mt-4 grid gap-3 sm:grid-cols-3">
              <MetricCard
                label="Composite Thermal Vulnerability"
                metric={metrics.vulnerability.composite_vulnerability}
                formatValue={(v) => `${v.toFixed(1)} / 100`}
              />
              <MetricCard
                label="CMIP6 Macro Heat Hazard"
                metric={metrics.vulnerability.heat_hazard}
                formatValue={(v) => `${v.toFixed(1)} / 100`}
              />
              <MetricCard
                label="Surface Heat Sensitivity"
                metric={metrics.vulnerability.heat_sensitivity}
                formatValue={(v) => `${v.toFixed(1)} / 100`}
              />
              <MetricCard
                label="Green & Blue Cooling Capacity"
                metric={metrics.vulnerability.green_cooling}
                formatValue={(v) => `${v.toFixed(1)} / 100`}
              />
              <MetricCard
                label="Population Exposure (2020)"
                metric={metrics.vulnerability.population_exposure}
                formatValue={(v) => `${v.toFixed(1)} / 100`}
              />
              <MetricCard
                label="WorldPop Density Est. (2020)"
                metric={metrics.population.worldpop_density_per_km2_estimate}
                formatValue={(v) => `${Math.round(v).toLocaleString()} /km²`}
              />
            </div>
            <p className="mt-2.5 text-[11px] leading-4 text-slate-500">
              Population density is an area-weighted WorldPop 2020 baseline density
              estimate (people/km²), not an official census ward headcount.
            </p>
          </section>

          {/* Section 3: Street & Amenity Accessibility */}
          <section className="mt-8 border-t border-slate-800/80 pt-6">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <div>
                <p className="font-mono text-[11px] uppercase tracking-wider text-slate-400">
                  Offline OSM Walking-Network Accessibility
                </p>
                <h2 className="mt-1 text-lg font-medium text-slate-100">
                  Street Connectivity &amp; Amenity Access
                </h2>
              </div>
              <CompletenessBadge
                status={metrics.accessibility.accessibility_completeness_status}
              />
            </div>

            <div className="mt-4 grid gap-3 sm:grid-cols-4">
              <MetricCard
                label="Accessibility Score"
                metric={metrics.accessibility.network_accessibility_score}
                formatValue={(v) => `${v.toFixed(1)} / 100`}
              />
              <MetricCard
                label="Street Connectivity"
                metric={metrics.accessibility.network_connectivity_score}
                formatValue={(v) => `${v.toFixed(1)} / 100`}
              />
              <MetricCard
                label="Nearest Park / Rec (Walk)"
                metric={metrics.accessibility.nearest_park_walk_m}
                formatValue={(v) => formatWalkDistanceMeters(v)}
              />
              <MetricCard
                label="Nearest Hospital (Walk)"
                metric={metrics.accessibility.nearest_hospital_walk_m}
                formatValue={(v) => formatWalkDistanceMeters(v)}
              />
            </div>
            <p className="mt-2.5 font-mono text-[11px] text-slate-500 tabular-nums">
              Underlying H3 cells: {metrics.accessibility.complete_cell_count} complete ·{" "}
              {metrics.accessibility.partial_cell_count} partial ·{" "}
              {metrics.accessibility.unavailable_cell_count} unavailable.
            </p>
          </section>

          {/* Section 4: 4-SSP CMIP6 Macro-Climate Comparison */}
          <section className="mt-8 border-t border-slate-800/80 pt-6">
            <div className="flex flex-wrap items-end justify-between gap-4">
              <div>
                <p className="font-mono text-[11px] uppercase tracking-wider text-emerald-300/80">
                  Projected · Native ~4.5 km Regional Climatology
                </p>
                <h2 className="mt-1 text-lg font-medium text-slate-100">
                  CMIP6 Four-SSP Scenario Comparison ({activePeriodLabel}, {activeMonthLabel})
                </h2>
                <p className="mt-0.5 font-mono text-[11px] text-slate-400">
                  Model: {activeModelLabel}
                </p>
              </div>
            </div>

            <div className="mt-4 overflow-x-auto">
              <table className="w-full border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-800 text-[11px] uppercase tracking-wider text-slate-400">
                    <th className="py-2.5 pr-4 font-medium">Pathway</th>
                    <th className="py-2.5 pr-4 font-medium">
                      Tmax ({scenario.model === "ensemble_median" ? "3-GCM Median" : scenario.model})
                    </th>
                    <th className="py-2.5 pr-4 font-medium">Tmax 3-GCM Range</th>
                    <th className="py-2.5 pr-4 font-medium">Tmin</th>
                    <th className="py-2.5 font-medium">Monthly Precip</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/70 font-mono tabular-nums">
                  {SSP_OPTIONS.map((opt) => {
                    const rowDetail = sspDetails[opt.value];
                    const cmip6 = rowDetail?.metrics.cmip6 ?? null;
                    const tmax = cmip6?.tmax_c;
                    const tmin = cmip6?.tmin_c;
                    const prec = cmip6?.precipitation_mm;
                    const isActiveSsp = opt.value === scenario.ssp;
                    return (
                      <tr
                        key={opt.value}
                        className={
                          isActiveSsp
                            ? "bg-emerald-950/20 text-slate-100"
                            : "text-slate-200"
                        }
                      >
                        <td className="py-2.5 pr-4 font-semibold text-slate-100">
                          <button
                            type="button"
                            onClick={() => setScenario({ ...scenario, ssp: opt.value })}
                            className="inline-flex items-center gap-2 text-left hover:text-emerald-200"
                            title={`Set ${opt.label} as active shared pathway`}
                          >
                            <span>{opt.label}</span>
                            {isActiveSsp ? (
                              <span className="rounded border border-emerald-500/40 bg-emerald-950/50 px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wider text-emerald-300">
                                Active
                              </span>
                            ) : null}
                          </button>
                        </td>
                        <td className="py-2.5 pr-4">
                          {sspLoading ? "..." : fmt(tmax?.value, " °C")}
                        </td>
                        <td className="py-2.5 pr-4 text-slate-400">
                          {cmip6?.is_ensemble &&
                          tmax?.ensemble_min != null &&
                          tmax?.ensemble_max != null
                            ? `${tmax.ensemble_min.toFixed(1)} – ${tmax.ensemble_max.toFixed(1)} °C`
                            : "—"}
                        </td>
                        <td className="py-2.5 pr-4">
                          {sspLoading ? "..." : fmt(tmin?.value, " °C")}
                        </td>
                        <td className="py-2.5">
                          {sspLoading ? "..." : fmt(prec?.value, " mm", 0)}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <p className="mt-3 text-[11px] leading-4 text-slate-500">
              Native 2.5 arc-minute (~4.5 km) WorldClim v2.1 CMIP6 three-GCM subset
              ensemble. Ward aggregation summarizes overlapping regional climate pixels
              and does not create sub-4.5 km climate resolution.
            </p>
          </section>
        </>
      ) : null}

      {/* Section 5: Ward-Bound Grounded Climate Intelligence Advisor */}
      <section className="mt-10 border-t border-slate-800/80 pt-6">
        <ClimateAdvisorPanel
          title="Ward Climate Intelligence Advisor"
          subtitle={`Synthesizes ${wardName}'s area-weighted H3 r8 metrics, ${corporation} Corporation benchmark, and CMIP6 ${scenario.ssp.toUpperCase()} vs. ${comparisonSsp.toUpperCase()} (${activePeriodLabel}, ${activeMonthLabel}) projections.`}
          variant="editorial"
          context={advisorContext}
          placeholder={`Ask why ${wardName} has its vulnerability score or how it compares to ${corporation}...`}
        />
      </section>
    </main>
  );
}
