"use client";

import { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  ArrowLeftRight,
  BarChart3,
  Loader2,
  MapPin,
  RotateCcw,
  Sparkles,
  Wind,
  X,
} from "lucide-react";
import ClimateAdvisorPanel, {
  type ClimateAdvisorContext,
} from "@/components/advisor/ClimateAdvisorPanel";
import {
  compareMultiHazardUnits,
  formatWalkDistanceMeters,
  getAdminLevelScores,
  getAdminUnitAirQualityProfile,
  getAdminUnitProfile,
  isIntentionalAbortError,
  type AdminLevelScoreItem,
  type AdminLevelScoresResponse,
  type AdminUnitAirQualityProfileResponse,
  type AdminUnitProfileResponse,
  type AdminUnitProperties,
  type MetroAdminLevelKey,
  type MultiHazardComparisonResponse,
  type WardCompletenessStatus,
} from "@/lib/api";
import {
  resolveClimateModelParam,
  type Cmip6ScenarioSelection,
} from "@/lib/scenario/scenarioConfig";

interface AdminReferenceCardProps {
  unit: AdminUnitProperties;
  scenario: Cmip6ScenarioSelection;
  onClose: () => void;
}

const LEVEL_BADGE_STYLES: Record<string, string> = {
  municipality: "border-amber-500/40 bg-amber-950/50 text-amber-200",
  gram_panchayat: "border-sky-500/40 bg-sky-950/50 text-sky-200",
  village: "border-violet-500/40 bg-violet-950/50 text-violet-200",
  taluk: "border-rose-500/40 bg-rose-950/50 text-rose-200",
  gba_ward: "border-emerald-500/40 bg-emerald-950/50 text-emerald-200",
};

const COMPLETENESS_STYLES: Record<WardCompletenessStatus, string> = {
  complete: "border-emerald-500/40 bg-emerald-950/50 text-emerald-200",
  partial: "border-amber-500/40 bg-amber-950/50 text-amber-200",
  unavailable: "border-slate-600 bg-slate-800/80 text-slate-300",
};

const MONTH_NAMES = [
  "",
  "Jan",
  "Feb",
  "Mar",
  "Apr",
  "May",
  "Jun",
  "Jul",
  "Aug",
  "Sep",
  "Oct",
  "Nov",
  "Dec",
];

function fmtVal(
  val: number | null | undefined,
  suffix = "",
  digits = 1,
): string {
  if (val === null || val === undefined || !Number.isFinite(val)) {
    return "Unavailable";
  }
  return `${val.toFixed(digits)}${suffix}`;
}

function fmtPct(frac: number | null | undefined): string {
  if (frac === null || frac === undefined || !Number.isFinite(frac)) {
    return "Unavailable";
  }
  return `${(frac * 100).toFixed(1)}%`;
}

export default function AdminReferenceCard({
  unit,
  scenario,
  onClose,
}: AdminReferenceCardProps) {
  const [activeTab, setActiveTab] = useState<
    "profile" | "air_quality" | "compare" | "advisor"
  >("profile");
  const [profile, setProfile] = useState<AdminUnitProfileResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [retryToken, setRetryToken] = useState(0);

  const [aqProfile, setAqProfile] =
    useState<AdminUnitAirQualityProfileResponse | null>(null);
  const [aqLoading, setAqLoading] = useState(false);
  const [aqError, setAqError] = useState<string | null>(null);

  const [levelScores, setLevelScores] =
    useState<AdminLevelScoresResponse | null>(null);
  const [levelScoresLoading, setLevelScoresLoading] = useState(false);
  const [compareUnitId, setCompareUnitId] = useState<string>("");
  const [multiHazardCompare, setMultiHazardCompare] =
    useState<MultiHazardComparisonResponse | null>(null);
  const [multiHazardCompareLoading, setMultiHazardCompareLoading] =
    useState(false);

  const isMetroLevel = unit.admin_level !== "gba_ward";
  const metroLevel = unit.admin_level as MetroAdminLevelKey;
  const resolvedModel = resolveClimateModelParam(scenario.model);

  // Reset comparison selection when switching administrative level
  useEffect(() => {
    setCompareUnitId("");
  }, [unit.admin_level, unit.admin_id]);

  // Fetch full scenario-aware administrative climate profile
  useEffect(() => {
    if (!isMetroLevel) return;
    let cancelled = false;
    const controller = new AbortController();
    setLoading(true);
    setError(null);

    getAdminUnitProfile(
      metroLevel,
      unit.admin_id,
      {
        year: scenario.year,
        scenario: scenario.ssp,
        model: resolvedModel,
        month: scenario.month,
      },
      {
        signal: controller.signal,
        bypassCache: retryToken > 0,
      },
    )
      .then((resp) => {
        if (!cancelled) setProfile(resp);
      })
      .catch((err: unknown) => {
        if (cancelled || isIntentionalAbortError(err)) return;
        setProfile(null);
        setError(
          err instanceof Error
            ? err.message
            : "Failed to load administrative climate profile",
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
    isMetroLevel,
    metroLevel,
    unit.admin_id,
    scenario.year,
    scenario.ssp,
    resolvedModel,
    scenario.month,
    retryToken,
  ]);

  // Lazy-load Stage 12.6 Air Quality profile when Air Quality tab is opened
  useEffect(() => {
    if (!isMetroLevel || activeTab !== "air_quality") return;
    let cancelled = false;
    const controller = new AbortController();
    setAqLoading(true);
    setAqError(null);

    getAdminUnitAirQualityProfile(metroLevel, unit.admin_id, {
      signal: controller.signal,
      includeHistorical: true,
    })
      .then((resp) => {
        if (!cancelled) setAqProfile(resp);
      })
      .catch((err: unknown) => {
        if (cancelled || isIntentionalAbortError(err)) return;
        setAqProfile(null);
        setAqError(
          err instanceof Error
            ? err.message
            : "Air quality profile unavailable",
        );
      })
      .finally(() => {
        if (!cancelled) setAqLoading(false);
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [isMetroLevel, activeTab, metroLevel, unit.admin_id]);

  // Lazy-load same-level scores when Compare tab is opened
  useEffect(() => {
    if (!isMetroLevel || activeTab !== "compare") return;
    let cancelled = false;
    const controller = new AbortController();
    setLevelScoresLoading(true);

    getAdminLevelScores(
      metroLevel,
      {
        year: scenario.year,
        scenario: scenario.ssp,
        model: resolvedModel,
        month: scenario.month,
      },
      { signal: controller.signal },
    )
      .then((resp) => {
        if (!cancelled) setLevelScores(resp);
      })
      .catch(() => {
        if (!cancelled) setLevelScores(null);
      })
      .finally(() => {
        if (!cancelled) setLevelScoresLoading(false);
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [
    isMetroLevel,
    activeTab,
    metroLevel,
    scenario.year,
    scenario.ssp,
    resolvedModel,
    scenario.month,
  ]);

  // Lazy-load Stage 12.8 multi-hazard comparison (shared CAMS grid disclosure)
  useEffect(() => {
    if (!isMetroLevel || activeTab !== "compare" || !compareUnitId) {
      setMultiHazardCompare(null);
      return;
    }
    let cancelled = false;
    const controller = new AbortController();
    setMultiHazardCompareLoading(true);

    compareMultiHazardUnits(
      metroLevel,
      unit.admin_id,
      compareUnitId,
      {
        year: scenario.year,
        scenario: scenario.ssp,
        model: resolvedModel,
        month: scenario.month,
      },
      { signal: controller.signal },
    )
      .then((resp) => {
        if (!cancelled) setMultiHazardCompare(resp);
      })
      .catch(() => {
        if (!cancelled) setMultiHazardCompare(null);
      })
      .finally(() => {
        if (!cancelled) setMultiHazardCompareLoading(false);
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [
    isMetroLevel,
    activeTab,
    metroLevel,
    unit.admin_id,
    compareUnitId,
    scenario.year,
    scenario.ssp,
    resolvedModel,
    scenario.month,
  ]);

  const primaryScoreItem: AdminLevelScoreItem | null = useMemo(() => {
    if (!levelScores) return null;
    return (
      levelScores.units.find((u) => u.admin_id === unit.admin_id) ?? null
    );
  }, [levelScores, unit.admin_id]);

  const compareScoreItem: AdminLevelScoreItem | null = useMemo(() => {
    if (!levelScores || !compareUnitId) return null;
    return (
      levelScores.units.find((u) => u.admin_id === compareUnitId) ?? null
    );
  }, [levelScores, compareUnitId]);

  const advisorContext: ClimateAdvisorContext = useMemo(() => {
    const sspLabel = scenario.ssp.toUpperCase();
    const monthName = MONTH_NAMES[scenario.month] || `Month ${scenario.month}`;
    const compName = compareScoreItem?.name;
    const baseSuggestions = [
      `What are the major heat-risk drivers in ${unit.name} (${unit.admin_level_label})?`,
      `How does projected heat hazard in ${unit.name} change under SSP245 versus SSP585?`,
      `What data is missing or partial before an adaptation decision can be made for ${unit.name}?`,
    ];
    if (compName) {
      baseSuggestions.unshift(
        `How does ${unit.name} compare with ${compName} (${unit.admin_level_label})?`,
      );
    }
    return {
      contextKey: `admin:${unit.admin_level}:${unit.admin_id}:${compareUnitId}:${scenario.ssp}:${scenario.year}:${scenario.month}:${scenario.model}`,
      contextSummary: `${unit.name} (${unit.admin_level_label}) · ${sspLabel} · ${scenario.year} · ${monthName}`,
      scopeNote:
        "Area-weighted H3 r8 aggregate (EPSG:32643). Distinct from GBA-only Adaptation Priority Index; live CAMS air quality is not statically aggregated.",
      requestContext: {
        admin_level: isMetroLevel ? metroLevel : null,
        admin_unit_id: isMetroLevel ? unit.admin_id : null,
        comparison_admin_unit_id:
          isMetroLevel && compareUnitId ? compareUnitId : null,
        requested_aggregation: "admin_unit",
        ssp_scenario: scenario.ssp,
        climate_model: resolvedModel ?? null,
        target_year: scenario.year,
        month: scenario.month,
        include_live_environment: true,
      },
      suggestedQuestions: baseSuggestions,
    };
  }, [
    unit.admin_id,
    unit.admin_level,
    unit.admin_level_label,
    unit.name,
    compareUnitId,
    compareScoreItem?.name,
    scenario.ssp,
    scenario.year,
    scenario.month,
    scenario.model,
    resolvedModel,
    isMetroLevel,
    metroLevel,
  ]);

  const badgeClass =
    LEVEL_BADGE_STYLES[unit.admin_level] ??
    "border-slate-600 bg-slate-800 text-slate-200";

  const metrics = profile?.metrics;
  const meta = profile?.unit;

  return (
    <aside
      aria-label="Metropolitan administrative climate profile"
      className="pointer-events-auto absolute right-4 top-20 z-30 flex max-h-[calc(100vh-7.5rem)] w-[min(410px,calc(100vw-2rem))] flex-col overflow-hidden rounded border border-slate-700/90 bg-[#0B111A]/95 text-slate-200 shadow-2xl backdrop-blur"
    >
      {/* Header */}
      <div className="border-b border-slate-800/80 px-4 py-3">
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-1.5">
              <span
                className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 font-mono text-[10px] font-medium ${badgeClass}`}
              >
                <MapPin size={10} />
                {unit.admin_level_label}
              </span>
              <span className="rounded border border-slate-700 bg-slate-900/90 px-1.5 py-0.5 font-mono text-[9px] text-slate-300">
                Metro Admin · H3 r8 Base
              </span>
              {profile ? (
                <span
                  className={`rounded border px-1.5 py-0.5 font-mono text-[9px] uppercase ${COMPLETENESS_STYLES[profile.overall_completeness]}`}
                >
                  {profile.overall_completeness}
                </span>
              ) : null}
            </div>
            <h3 className="mt-1.5 truncate text-sm font-semibold text-slate-100">
              {unit.name}
            </h3>
            <p className="mt-0.5 text-[11px] text-slate-400">
              {[
                unit.parent_district,
                unit.parent_taluk,
                unit.parent_block,
                typeof unit.area_km2 === "number"
                  ? `${unit.area_km2.toFixed(2)} km²`
                  : null,
              ]
                .filter(Boolean)
                .join(" · ")}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-100"
            aria-label="Close administrative profile"
          >
            <X size={15} />
          </button>
        </div>

        {/* Navigation Tabs */}
        <div
          role="tablist"
          aria-label="Administrative profile tabs"
          className="mt-2.5 grid grid-cols-4 gap-1 rounded bg-[#090E16] p-1"
        >
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "profile"}
            onClick={() => setActiveTab("profile")}
            className={`inline-flex items-center justify-center gap-1 rounded py-1 text-[10px] font-medium transition-colors ${
              activeTab === "profile"
                ? "bg-emerald-950/60 text-emerald-100 ring-1 ring-emerald-500/40"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <BarChart3 size={11} />
            Profile
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "air_quality"}
            onClick={() => setActiveTab("air_quality")}
            className={`inline-flex items-center justify-center gap-1 rounded py-1 text-[10px] font-medium transition-colors ${
              activeTab === "air_quality"
                ? "bg-emerald-950/60 text-emerald-100 ring-1 ring-emerald-500/40"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <Wind size={11} />
            Air Quality
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "compare"}
            onClick={() => setActiveTab("compare")}
            className={`inline-flex items-center justify-center gap-1 rounded py-1 text-[10px] font-medium transition-colors ${
              activeTab === "compare"
                ? "bg-emerald-950/60 text-emerald-100 ring-1 ring-emerald-500/40"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <ArrowLeftRight size={11} />
            Compare
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "advisor"}
            onClick={() => setActiveTab("advisor")}
            className={`inline-flex items-center justify-center gap-1 rounded py-1 text-[10px] font-medium transition-colors ${
              activeTab === "advisor"
                ? "bg-emerald-950/60 text-emerald-100 ring-1 ring-emerald-500/40"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <Sparkles size={11} />
            Advisor
          </button>
        </div>
      </div>

      {/* Body */}
      <div className="flex-1 space-y-3 overflow-y-auto px-4 py-3 text-xs">
        {loading ? (
          <div className="flex items-center gap-2 rounded border border-slate-800 bg-[#090E16] px-3 py-4 text-slate-300">
            <Loader2 size={14} className="animate-spin text-emerald-400" />
            <span>
              Aggregating H3 r8 climate &amp; environmental indicators...
            </span>
          </div>
        ) : error ? (
          <div className="rounded border border-rose-500/40 bg-rose-950/35 p-3 text-rose-100">
            <p className="font-medium">Profile unavailable</p>
            <p className="mt-0.5 text-[11px] text-rose-200/80">{error}</p>
            <button
              type="button"
              onClick={() => setRetryToken((n) => n + 1)}
              className="mt-2 inline-flex items-center gap-1 rounded border border-rose-400/50 bg-rose-950/60 px-2 py-0.5 text-[11px] text-rose-100 hover:bg-rose-900/60"
            >
              <RotateCcw size={11} />
              Retry
            </button>
          </div>
        ) : activeTab === "profile" && profile && metrics && meta ? (
          <>
            {/* Resolution / Coverage Warning */}
            {profile.underlying_resolution_warning ? (
              <div className="flex items-start gap-2 rounded border border-amber-500/40 bg-amber-950/30 p-2.5 text-[11px] leading-4 text-amber-100">
                <AlertTriangle
                  size={14}
                  className="mt-0.5 shrink-0 text-amber-400"
                />
                <span>{profile.underlying_resolution_warning}</span>
              </div>
            ) : null}

            {/* Spatial Coverage Bar */}
            <div className="rounded border border-slate-800/80 bg-[#090E16] p-2.5 text-[11px]">
              <div className="flex items-center justify-between text-slate-400">
                <span className="font-mono text-[10px] uppercase tracking-wider text-slate-500">
                  H3 r8 Spatial Coverage (EPSG:32643)
                </span>
                <span className="font-mono text-slate-200">
                  {meta.intersecting_h3_cell_count} cells ·{" "}
                  {(meta.h3_coverage_fraction * 100).toFixed(1)}%
                </span>
              </div>
              <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded bg-slate-800">
                <div
                  className="h-full rounded bg-emerald-500/80"
                  style={{
                    width: `${Math.min(100, Math.max(0, meta.h3_coverage_fraction * 100))}%`,
                  }}
                />
              </div>
              <p className="mt-1 text-[10px] text-slate-500">
                {meta.h3_covered_area_km2.toFixed(2)} km² of{" "}
                {meta.area_km2.toFixed(2)} km² covered by canonical Bengaluru H3
                r8 grid.
              </p>
            </div>

            {/* 1. CMIP6 Climate Projections */}
            <section className="rounded border border-slate-800/80 bg-[#090E16]/80 p-2.5">
              <div className="flex items-center justify-between">
                <h4 className="font-mono text-[10px] uppercase tracking-wider text-orange-300">
                  CMIP6 Macro-Climate ({metrics.cmip6.resolved_ssp?.toUpperCase() ?? scenario.ssp.toUpperCase()} ·{" "}
                  {metrics.cmip6.resolved_climate_period ?? scenario.year} ·{" "}
                  {MONTH_NAMES[metrics.cmip6.month ?? scenario.month]})
                </h4>
                <span className="font-mono text-[9px] text-slate-500">
                  ~4.5 km native
                </span>
              </div>
              <dl className="mt-2 grid grid-cols-3 gap-2">
                <div>
                  <dt className="text-[10px] text-slate-500">Tmax</dt>
                  <dd className="font-mono text-xs font-semibold text-slate-100">
                    {fmtVal(metrics.cmip6.tmax_c.value, " °C", 2)}
                  </dd>
                </div>
                <div>
                  <dt className="text-[10px] text-slate-500">Tmin</dt>
                  <dd className="font-mono text-xs font-semibold text-slate-100">
                    {fmtVal(metrics.cmip6.tmin_c.value, " °C", 2)}
                  </dd>
                </div>
                <div>
                  <dt className="text-[10px] text-slate-500">Precip</dt>
                  <dd className="font-mono text-xs font-semibold text-slate-100">
                    {fmtVal(metrics.cmip6.precipitation_mm.value, " mm", 1)}
                  </dd>
                </div>
              </dl>
              <p className="mt-1.5 text-[10px] text-slate-500">
                Model: {metrics.cmip6.model} · Coverage:{" "}
                {(metrics.cmip6.tmax_c.valid_area_coverage_fraction * 100).toFixed(1)}
                % ({metrics.cmip6.tmax_c.completeness_status})
              </p>
            </section>

            {/* 2. Surface Temperature (Track B ΔLST) */}
            <section className="rounded border border-slate-800/80 bg-[#090E16]/80 p-2.5">
              <div className="flex items-center justify-between">
                <h4 className="font-mono text-[10px] uppercase tracking-wider text-amber-300">
                  Daytime Surface ΔLST (Track B)
                </h4>
                <span className="font-mono text-[9px] text-slate-500">
                  Static 2021–2025
                </span>
              </div>
              <div className="mt-1.5 flex items-baseline justify-between">
                <span className="font-mono text-sm font-semibold text-slate-100">
                  {metrics.track_b_lst.predicted_delta_lst_c.value !== null
                    ? `${metrics.track_b_lst.predicted_delta_lst_c.value >= 0 ? "+" : ""}${metrics.track_b_lst.predicted_delta_lst_c.value.toFixed(2)} °C`
                    : "Unavailable"}
                </span>
                <span className="font-mono text-[10px] text-slate-400">
                  {metrics.track_b_lst.predicted_delta_lst_c.contributing_cell_count}{" "}
                  cells ·{" "}
                  {(
                    metrics.track_b_lst.predicted_delta_lst_c
                      .valid_area_coverage_fraction * 100
                  ).toFixed(1)}
                  %
                </span>
              </div>
              <p className="mt-1 text-[10px] leading-4 text-slate-500">
                Scene-relative daytime (~10:30 AM) Landsat surface temperature
                anomaly; not 2m air temperature or UTCI.
              </p>
            </section>

            {/* 3. Vulnerability & Cooling Indices */}
            <section className="rounded border border-slate-800/80 bg-[#090E16]/80 p-2.5">
              <h4 className="font-mono text-[10px] uppercase tracking-wider text-rose-300">
                Thermal Vulnerability &amp; Cooling (0–100)
              </h4>
              <dl className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1.5 text-[11px]">
                <div className="flex justify-between">
                  <dt className="text-slate-400">Composite Vuln.</dt>
                  <dd className="font-mono text-slate-100">
                    {fmtVal(metrics.vulnerability.composite_vulnerability.value)}
                  </dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-slate-400">Heat Hazard</dt>
                  <dd className="font-mono text-slate-100">
                    {fmtVal(metrics.vulnerability.heat_hazard.value)}
                  </dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-slate-400">Heat Sensitivity</dt>
                  <dd className="font-mono text-slate-100">
                    {fmtVal(metrics.vulnerability.heat_sensitivity.value)}
                  </dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-slate-400">Green Cooling</dt>
                  <dd className="font-mono text-emerald-300">
                    {fmtVal(metrics.vulnerability.green_cooling.value)}
                  </dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-slate-400">Pop. Exposure</dt>
                  <dd className="font-mono text-violet-300">
                    {fmtVal(metrics.vulnerability.population_exposure.value)}
                  </dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-slate-400">WorldPop Density</dt>
                  <dd className="font-mono text-slate-200">
                    {fmtVal(
                      metrics.population.worldpop_density_per_km2_estimate?.value,
                      " /km²",
                      0,
                    )}
                  </dd>
                </div>
              </dl>
              <p className="mt-1.5 text-[10px] text-slate-500">
                WorldPop 2020 density estimate only; population headcount totals
                are not invented.
              </p>
            </section>

            {/* 4. Land Cover (ESA WorldCover 2021) */}
            <section className="rounded border border-slate-800/80 bg-[#090E16]/80 p-2.5">
              <h4 className="font-mono text-[10px] uppercase tracking-wider text-emerald-300">
                Land Cover (ESA WorldCover 2021)
              </h4>
              <dl className="mt-2 grid grid-cols-3 gap-2">
                <div>
                  <dt className="text-[10px] text-slate-500">Tree Cover</dt>
                  <dd className="font-mono text-xs text-emerald-200">
                    {fmtPct(metrics.land_cover.tree_cover_fraction.value)}
                  </dd>
                </div>
                <div>
                  <dt className="text-[10px] text-slate-500">Built-Up</dt>
                  <dd className="font-mono text-xs text-amber-200">
                    {fmtPct(metrics.land_cover.built_up_fraction.value)}
                  </dd>
                </div>
                <div>
                  <dt className="text-[10px] text-slate-500">Water</dt>
                  <dd className="font-mono text-xs text-sky-200">
                    {fmtPct(metrics.land_cover.water_fraction.value)}
                  </dd>
                </div>
              </dl>
            </section>

            {/* 5. Accessibility (2026 OSM Walking Network) */}
            <section className="rounded border border-slate-800/80 bg-[#090E16]/80 p-2.5">
              <div className="flex items-center justify-between">
                <h4 className="font-mono text-[10px] uppercase tracking-wider text-teal-300">
                  Street &amp; Amenity Access (OSM 2026)
                </h4>
                <span className="font-mono text-[9px] uppercase text-slate-400">
                  {metrics.accessibility.accessibility_completeness_status}
                </span>
              </div>
              <dl className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1.5 text-[11px]">
                <div className="flex justify-between">
                  <dt className="text-slate-400">Access Score</dt>
                  <dd className="font-mono text-slate-100">
                    {fmtVal(
                      metrics.accessibility.network_accessibility_score.value,
                    )}
                  </dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-slate-400">Connectivity</dt>
                  <dd className="font-mono text-slate-100">
                    {fmtVal(
                      metrics.accessibility.network_connectivity_score.value,
                    )}
                  </dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-slate-400">Nearest Park</dt>
                  <dd className="font-mono text-slate-200">
                    {formatWalkDistanceMeters(
                      metrics.accessibility.nearest_park_walk_m.value,
                    )}
                  </dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-slate-400">Nearest Hosp.</dt>
                  <dd className="font-mono text-slate-200">
                    {formatWalkDistanceMeters(
                      metrics.accessibility.nearest_hospital_walk_m.value,
                    )}
                  </dd>
                </div>
              </dl>
              <p className="mt-1.5 text-[10px] text-slate-500">
                Cells: {metrics.accessibility.complete_cell_count} complete ·{" "}
                {metrics.accessibility.partial_cell_count} partial ·{" "}
                {metrics.accessibility.unavailable_cell_count} unavailable.
              </p>
            </section>

            {/* 6. Explicit Unsupported & Provenance Disclosures */}
            <section className="space-y-1.5 rounded border border-slate-800/80 bg-[#090E16]/60 p-2.5 text-[10px] leading-4 text-slate-400">
              <p>
                <strong className="text-slate-300">
                  Adaptation Priority Index:
                </strong>{" "}
                Not available outside GBA ({profile.adaptation_priority_note})
              </p>
              <p>
                <strong className="text-slate-300">
                  Air Quality (CAMS ~10–40 km):
                </strong>{" "}
                Retained as a separate live atmospheric feed (not statically
                aggregated to administrative polygons).
              </p>
              <p className="border-t border-slate-800 pt-1.5 text-slate-500">
                Boundary: {unit.source_name} ({unit.reference_date}). Code:{" "}
                {unit.source_code ?? "N/A"}.
              </p>
            </section>
          </>
        ) : activeTab === "air_quality" ? (
          <div className="space-y-3">
            {aqLoading ? (
              <div className="flex items-center gap-2 rounded border border-slate-800 bg-[#090E16] px-3 py-4 text-slate-300">
                <Loader2 size={14} className="animate-spin text-cyan-400" />
                <span>Loading CAMS model grid, seasonal archive &amp; CAAQMS stations...</span>
              </div>
            ) : aqError ? (
              <div className="rounded border border-amber-500/40 bg-amber-950/30 p-3 text-[11px] text-amber-100">
                {aqError}
              </div>
            ) : aqProfile ? (
              <>
                {/* Atmospheric Model Disclosure */}
                <div className="rounded border border-yellow-500/35 bg-yellow-950/25 p-2.5 text-[10px] leading-4 text-yellow-100">
                  <p className="font-mono text-[9px] uppercase tracking-wider text-yellow-300">
                    Atmospheric Model Estimate · {aqProfile.cams_grid_node.grid_node_id}
                  </p>
                  <p className="mt-1">{aqProfile.shared_spatial_support_disclosure}</p>
                </div>

                {/* Live Pollutants (CAMS) */}
                <section className="rounded border border-slate-800/80 bg-[#090E16]/80 p-2.5">
                  <div className="flex items-center justify-between">
                    <h4 className="font-mono text-[10px] uppercase tracking-wider text-yellow-300">
                      Live Pollutants (CAMS Global)
                    </h4>
                    <span className="font-mono text-[9px] text-slate-500">
                      {aqProfile.cams_grid_node.observation_time_utc ?? "Live UTC"}
                    </span>
                  </div>
                  <dl className="mt-2 grid grid-cols-2 gap-2 text-[11px]">
                    {(
                      [
                        ["PM2.5", aqProfile.cams_grid_node.pollutants.pm2_5?.value],
                        ["PM10", aqProfile.cams_grid_node.pollutants.pm10?.value],
                        ["NO₂", aqProfile.cams_grid_node.pollutants.nitrogen_dioxide?.value],
                        ["O₃", aqProfile.cams_grid_node.pollutants.ozone?.value],
                      ] as Array<[string, number | null | undefined]>
                    ).map(([lbl, val]) => (
                      <div
                        key={lbl}
                        className="flex items-center justify-between rounded border border-slate-800/70 bg-slate-950/60 px-2 py-1"
                      >
                        <dt className="text-slate-400">{lbl}</dt>
                        <dd className="font-mono text-slate-100">
                          {fmtVal(val, " µg/m³", 1)}
                        </dd>
                      </div>
                    ))}
                  </dl>
                </section>

                {/* Separate AQI Scales (NEVER mixed) */}
                <section className="rounded border border-slate-800/80 bg-[#090E16]/80 p-2.5">
                  <h4 className="font-mono text-[10px] uppercase tracking-wider text-cyan-300">
                    AQI Scales (Reported Separately)
                  </h4>
                  <div className="mt-2 space-y-1.5">
                    {aqProfile.cams_grid_node.aqi_readings.map((a) => (
                      <div
                        key={a.system}
                        className="flex items-center justify-between rounded border border-slate-800/70 bg-slate-950/60 px-2 py-1.5 text-[11px]"
                      >
                        <div className="min-w-0">
                          <p className="font-medium text-slate-200">{a.label}</p>
                          <p className="font-mono text-[9px] text-slate-500">
                            {a.measurement_category === "derived_estimate"
                              ? "Derived (24h/8h CAMS)"
                              : "Model-provided"}
                            {a.category ? ` · ${a.category}` : ""}
                          </p>
                        </div>
                        <span className="font-mono text-xs font-semibold text-slate-100">
                          {fmtVal(a.value, "", 0)}
                        </span>
                      </div>
                    ))}
                  </div>
                </section>

                {/* Rolling 1-Year Retrospective CAMS Archive Summary */}
                <section className="rounded border border-slate-800/80 bg-[#090E16]/80 p-2.5">
                  <div className="flex items-center justify-between">
                    <h4 className="font-mono text-[10px] uppercase tracking-wider text-emerald-300">
                      Rolling 1-Year Seasonal Pattern (CAMS Archive)
                    </h4>
                    <span className="font-mono text-[9px] text-slate-500">
                      {aqProfile.historical_summary.status}
                    </span>
                  </div>
                  <p className="mt-1 font-mono text-[9px] text-slate-500">
                    Window: {aqProfile.historical_summary.start_date} to{" "}
                    {aqProfile.historical_summary.end_date} (inclusive) ·{" "}
                    {(aqProfile.historical_summary.overall_completeness_fraction * 100).toFixed(1)}% complete · Rolling 1-year model archive (not multi-year ground monitoring)
                  </p>
                  {aqProfile.historical_summary.seasonal_stats.length > 0 ? (
                    <>
                      <table className="mt-2 w-full text-[10px]">
                        <thead>
                          <tr className="border-b border-slate-800 font-mono text-slate-500">
                            <th className="py-1 text-left">Season</th>
                            <th className="py-1 text-right">PM2.5</th>
                            <th className="py-1 text-right">PM10</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-800/60 font-mono">
                          {aqProfile.historical_summary.seasonal_stats.map((s) => (
                            <tr key={s.season}>
                              <td className="py-1 font-sans text-slate-300">
                                {s.season}
                              </td>
                              <td className="py-1 text-right text-slate-100">
                                {fmtVal(s.pm2_5_mean_ug_m3, "", 1)}
                              </td>
                              <td className="py-1 text-right text-slate-100">
                                {fmtVal(s.pm10_mean_ug_m3, "", 1)}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                      <p className="mt-1.5 font-mono text-[9px] text-slate-400">
                        Episodes ({aqProfile.historical_summary.total_days_analysed}d):{" "}
                        {aqProfile.historical_summary.high_pm25_episode_days_gt_60}d PM2.5 &gt;60 ·{" "}
                        {aqProfile.historical_summary.high_pm10_episode_days_gt_100}d PM10 &gt;100 µg/m³
                      </p>
                    </>
                  ) : (
                    <p className="mt-1 text-[10px] text-slate-500">
                      {aqProfile.historical_summary.unavailable_reason ??
                        "Historical seasonal archive unavailable; showing live snapshot only."}
                    </p>
                  )}
                </section>

                {/* Nearest Ground Monitoring Stations (CPCB / KSPCB) */}
                <section className="rounded border border-slate-800/80 bg-[#090E16]/80 p-2.5">
                  <h4 className="font-mono text-[10px] uppercase tracking-wider text-cyan-300">
                    Nearest CPCB / KSPCB Ground Stations
                  </h4>
                  <p className="mt-1 text-[10px] leading-4 text-slate-400">
                    {aqProfile.station_representativeness_note}
                  </p>
                  <ul className="mt-2 space-y-1.5 text-[10px]">
                    {aqProfile.nearest_monitoring_stations.map((st) => (
                      <li
                        key={st.station_id}
                        className="flex items-center justify-between rounded border border-slate-800/70 bg-slate-950/60 px-2 py-1"
                      >
                        <div className="min-w-0">
                          <p className="truncate font-medium text-slate-200">
                            {st.name} ({st.operator})
                          </p>
                          <p className="text-[9px] text-slate-500">
                            {st.zone_context} · Live: {st.observation_status === "available" ? "Available" : "API key required"}
                          </p>
                        </div>
                        <span className="ml-2 shrink-0 font-mono text-cyan-200">
                          {st.distance_km !== null ? `${st.distance_km} km` : "—"}
                        </span>
                      </li>
                    ))}
                  </ul>
                </section>

                {/* Source Attribution & Urban Context Disclaimer */}
                <section className="rounded border border-slate-800/80 bg-[#090E16]/60 p-2.5 text-[10px] leading-4 text-slate-400">
                  <p>{aqProfile.source_attribution_disclaimer}</p>
                  <p className="mt-1 text-slate-500">
                    {aqProfile.urban_context_association_note}
                  </p>
                </section>
              </>
            ) : null}
          </div>
        ) : activeTab === "compare" ? (
          <div className="space-y-3">
            <div>
              <label
                htmlFor="admin-compare-select"
                className="block font-mono text-[10px] uppercase tracking-wider text-slate-400"
              >
                Compare {unit.name} with another {unit.admin_level_label}
              </label>
              <select
                id="admin-compare-select"
                value={compareUnitId}
                onChange={(e) => setCompareUnitId(e.target.value)}
                disabled={levelScoresLoading || !levelScores}
                className="mt-1 w-full rounded border border-slate-700 bg-[#090E16] px-2.5 py-1.5 text-xs text-slate-100 focus:border-emerald-500 focus:outline-none"
              >
                <option value="">
                  {levelScoresLoading
                    ? `Loading ${unit.admin_level_label} units...`
                    : `Select a ${unit.admin_level_label} to compare...`}
                </option>
                {(levelScores?.units ?? [])
                  .filter((u) => u.admin_id !== unit.admin_id)
                  .map((u) => (
                    <option key={u.admin_id} value={u.admin_id}>
                      {u.name}
                      {u.parent_district ? ` (${u.parent_district})` : ""} —{" "}
                      {(u.h3_coverage_fraction * 100).toFixed(0)}% cov
                    </option>
                  ))}
              </select>
            </div>

            {primaryScoreItem && compareScoreItem ? (
              <>
                {primaryScoreItem.completeness_status !==
                  compareScoreItem.completeness_status ||
                Math.abs(
                  primaryScoreItem.h3_coverage_fraction -
                    compareScoreItem.h3_coverage_fraction,
                ) > 0.15 ? (
                  <div className="flex items-start gap-2 rounded border border-amber-500/40 bg-amber-950/30 p-2 text-[10px] leading-4 text-amber-100">
                    <AlertTriangle
                      size={13}
                      className="mt-0.5 shrink-0 text-amber-400"
                    />
                    <span>
                      Coverage difference disclosure: {primaryScoreItem.name}{" "}
                      has {(primaryScoreItem.h3_coverage_fraction * 100).toFixed(1)}
                      % H3 coverage ({primaryScoreItem.completeness_status}),
                      whereas {compareScoreItem.name} has{" "}
                      {(compareScoreItem.h3_coverage_fraction * 100).toFixed(1)}%
                      ({compareScoreItem.completeness_status}). Interpret
                      differences with caution.
                    </span>
                  </div>
                ) : null}

                <div className="overflow-hidden rounded border border-slate-800 bg-[#090E16]">
                  <table className="w-full border-collapse text-[11px]">
                    <thead>
                      <tr className="border-b border-slate-800 bg-slate-900/70 text-left font-mono text-[10px] text-slate-400">
                        <th className="px-2.5 py-1.5">Metric</th>
                        <th className="px-2 py-1.5 text-right text-emerald-200">
                          {primaryScoreItem.name.slice(0, 14)}
                        </th>
                        <th className="px-2 py-1.5 text-right text-sky-200">
                          {compareScoreItem.name.slice(0, 14)}
                        </th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/70 font-mono">
                      {[
                        [
                          "H3 Coverage",
                          fmtPct(primaryScoreItem.h3_coverage_fraction),
                          fmtPct(compareScoreItem.h3_coverage_fraction),
                        ],
                        [
                          "CMIP6 Tmax",
                          fmtVal(primaryScoreItem.cmip6_tmax_c, "°C", 2),
                          fmtVal(compareScoreItem.cmip6_tmax_c, "°C", 2),
                        ],
                        [
                          "Track B ΔLST",
                          fmtVal(primaryScoreItem.predicted_delta_lst_c, "°C", 2),
                          fmtVal(compareScoreItem.predicted_delta_lst_c, "°C", 2),
                        ],
                        [
                          "Heat Hazard",
                          fmtVal(primaryScoreItem.heat_hazard),
                          fmtVal(compareScoreItem.heat_hazard),
                        ],
                        [
                          "Composite Vuln.",
                          fmtVal(primaryScoreItem.composite_vulnerability),
                          fmtVal(compareScoreItem.composite_vulnerability),
                        ],
                        [
                          "Green Cooling",
                          fmtVal(primaryScoreItem.green_cooling),
                          fmtVal(compareScoreItem.green_cooling),
                        ],
                        [
                          "Tree Cover",
                          fmtPct(primaryScoreItem.tree_cover_fraction),
                          fmtPct(compareScoreItem.tree_cover_fraction),
                        ],
                        [
                          "Built-Up",
                          fmtPct(primaryScoreItem.built_up_fraction),
                          fmtPct(compareScoreItem.built_up_fraction),
                        ],
                        [
                          "Pop. Exposure",
                          fmtVal(primaryScoreItem.population_exposure),
                          fmtVal(compareScoreItem.population_exposure),
                        ],
                        [
                          "OSM Access",
                          fmtVal(primaryScoreItem.network_accessibility),
                          fmtVal(compareScoreItem.network_accessibility),
                        ],
                      ].map(([label, a, b]) => (
                        <tr key={label}>
                          <td className="px-2.5 py-1.5 font-sans text-slate-400">
                            {label}
                          </td>
                          <td className="px-2 py-1.5 text-right text-slate-100">
                            {a}
                          </td>
                          <td className="px-2 py-1.5 text-right text-slate-100">
                            {b}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                {/* Stage 12.8: Regional Air-Quality & Shared CAMS Grid Support */}
                <div className="rounded border border-slate-800/90 bg-[#090E16]/90 p-2.5 text-[10px]">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono uppercase tracking-wider text-cyan-300">
                      Heat &amp; Regional AQ Context
                    </span>
                    <span className="rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 font-mono text-[9px] text-slate-300">
                      No Combined Score
                    </span>
                  </div>
                  {multiHazardCompareLoading ? (
                    <p className="mt-1.5 text-slate-400">
                      Checking CAMS regional air-quality grid support...
                    </p>
                  ) : multiHazardCompare ? (
                    <div className="mt-1.5 space-y-1.5">
                      <div className="grid grid-cols-2 gap-1.5 font-mono text-[9px]">
                        <div className="rounded border border-slate-800 bg-slate-950/60 p-1.5">
                          <p className="truncate font-sans text-emerald-200">
                            {multiHazardCompare.unit_a.unit_name}
                          </p>
                          <p className="text-slate-400">
                            CAMS:{" "}
                            {multiHazardCompare.unit_a.air_quality
                              .cams_grid_node_id ?? "Unavailable"}
                          </p>
                          <p className="text-slate-300">
                            {multiHazardCompare.unit_a.combined_interpretation.combination_label}
                          </p>
                        </div>
                        <div className="rounded border border-slate-800 bg-slate-950/60 p-1.5">
                          <p className="truncate font-sans text-sky-200">
                            {multiHazardCompare.unit_b.unit_name}
                          </p>
                          <p className="text-slate-400">
                            CAMS:{" "}
                            {multiHazardCompare.unit_b.air_quality
                              .cams_grid_node_id ?? "Unavailable"}
                          </p>
                          <p className="text-slate-300">
                            {multiHazardCompare.unit_b.combined_interpretation.combination_label}
                          </p>
                        </div>
                      </div>
                      <div
                        className={`rounded border px-2 py-1.5 leading-4 ${
                          multiHazardCompare.shared_cams_grid_cell
                            ? "border-amber-500/40 bg-amber-950/30 text-amber-100"
                            : "border-cyan-500/30 bg-cyan-950/20 text-cyan-100"
                        }`}
                      >
                        {multiHazardCompare.air_quality_comparison_note}
                      </div>
                    </div>
                  ) : (
                    <p className="mt-1.5 text-slate-500">
                      Regional CAMS air-quality comparison unavailable.
                    </p>
                  )}
                </div>
              </>
            ) : (
              <p className="rounded border border-slate-800/70 bg-[#090E16] p-3 text-[11px] text-slate-400">
                Select another {unit.admin_level_label} above to compare
                scenario-aware climate, surface heat, land cover, exposure, and
                accessibility indicators side by side.
              </p>
            )}
          </div>
        ) : activeTab === "advisor" ? (
          <ClimateAdvisorPanel
            title={`${unit.name} — Climate Advisor`}
            subtitle={`Grounded in Stage 12.5 area-weighted H3 r8 aggregates for ${unit.admin_level_label}.`}
            context={advisorContext}
            variant="compact"
            placeholder={`Ask about heat drivers, SSP245 vs SSP585, or data gaps in ${unit.name}...`}
          />
        ) : null}
      </div>
    </aside>
  );
}
