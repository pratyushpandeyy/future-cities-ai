"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { ArrowRight, Compass, GitCompare, MapPin, TrendingUp } from "lucide-react";
import ClimateAdvisorPanel, {
  type ClimateAdvisorContext,
} from "@/components/advisor/ClimateAdvisorPanel";
import {
  fetchCurrentEnvironment,
  fetchUrbanClimateDeployment,
  fetchUrbanLstModels,
  type LiveEnvironmentCurrentResponse,
  type UrbanClimateResponse,
  type UrbanLstModelsMetadataResponse,
} from "@/lib/api";
import { BENGALURU_NEIGHBOURHOODS } from "@/components/explore/MapSearchScenarioBar";

function fmt(val: number | null | undefined, suffix = "", digits = 1): string {
  if (val === null || val === undefined || !Number.isFinite(val)) {
    return "Unavailable";
  }
  return `${val.toFixed(digits)}${suffix}`;
}

function formatUtcTimestamp(iso: string | null | undefined): string {
  if (!iso) return "";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return `${parsed.toLocaleString("en-GB", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
    timeZone: "UTC",
  })} UTC`;
}

export default function OverviewPage() {
  const [lstMeta, setLstMeta] = useState<UrbanLstModelsMetadataResponse | null>(null);
  const [liveEnv, setLiveEnv] = useState<LiveEnvironmentCurrentResponse | null>(null);
  const [ssp126Late, setSsp126Late] = useState<UrbanClimateResponse | null>(null);
  const [ssp585Late, setSsp585Late] = useState<UrbanClimateResponse | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [advisorLocality, setAdvisorLocality] = useState<string>("Whitefield");

  useEffect(() => {
    let cancelled = false;
    Promise.all([
      fetchUrbanLstModels().catch(() => null),
      fetchCurrentEnvironment({ neighbourhood: "Bengaluru" }).catch(() => null),
      fetchUrbanClimateDeployment({
        location: "bengaluru",
        year: 2090,
        scenario: "ssp126",
        month: 4,
        h3Resolution: 8,
        limit: 1,
      }).catch(() => null),
      fetchUrbanClimateDeployment({
        location: "bengaluru",
        year: 2090,
        scenario: "ssp585",
        month: 4,
        h3Resolution: 8,
        limit: 1,
      }).catch(() => null),
    ]).then(([meta, env, c126, c585]) => {
      if (cancelled) return;
      setLstMeta(meta);
      setLiveEnv(env);
      setSsp126Late(c126);
      setSsp585Late(c585);
      if (!meta && !env && !c126 && !c585) {
        setLoadError("Unable to reach the Future Cities AI backend API.");
      }
    });
    return () => {
      cancelled = true;
    };
  }, []);

  const tmax126 = ssp126Late?.cell_features[0]?.future_tmax_c?.value ?? null;
  const tmax585 = ssp585Late?.cell_features[0]?.future_tmax_c?.value ?? null;

  const overviewAdvisorContext = useMemo<ClimateAdvisorContext>(
    () => ({
      contextKey: `overview:${advisorLocality}:ssp126:2090:ssp585:2090`,
      contextSummary: `${advisorLocality} Centroid · H3 r8 · SSP1-2.6 vs SSP5-8.5`,
      scopeNote:
        "Evaluates the selected Bengaluru locality's canonical H3 r8 centroid (~0.74 km²) alongside regional CMIP6 scenarios (~4.5 km native). City-wide aggregate indices are not fabricated.",
      requestContext: {
        neighbourhood: advisorLocality,
        requested_aggregation: "cell",
        ssp_scenario: "ssp126",
        target_year: 2090,
        month: 4,
        comparison_scenario: "ssp585",
        comparison_year: 2090,
        comparison_month: 4,
        include_live_environment: true,
      },
      suggestedQuestions: [
        `Summarize surface heat, live weather, and 2081–2100 SSP divergence for ${advisorLocality}.`,
        "What is the difference between Track B daytime ΔLST and 2m air temperature?",
        "How should SSP1-2.6 and SSP5-8.5 be interpreted for Bengaluru planning?",
      ],
    }),
    [advisorLocality],
  );

  return (
    <main className="mx-auto max-w-6xl px-4 py-10 sm:px-6 lg:px-8">
      {/* Editorial Brief Header */}
      <section className="max-w-3xl">
        <p className="font-mono text-xs uppercase tracking-[0.2em] text-slate-400">
          Bengaluru Urban Climate Intelligence Pilot
        </p>
        <h1 className="mt-3 text-3xl font-semibold tracking-tight text-slate-50 sm:text-4xl">
          Spatial heat risk, live atmospheric conditions, and CMIP6 climate scenarios.
        </h1>
        <p className="mt-4 text-sm leading-6 text-slate-400">
          Future Cities AI combines satellite-derived daytime surface temperature anomaly
          modelling (H3 resolution 8), live gridded weather and air-quality observations,
          and WorldClim v2.1 CMIP6 climate projections across all four IPCC SSP pathways.
        </p>

        <div className="mt-6 flex flex-wrap items-center gap-3">
          <Link
            href="/explore"
            className="inline-flex items-center gap-2 rounded bg-slate-100 px-4 py-2.5 text-xs font-semibold text-slate-950 transition-colors hover:bg-white"
          >
            <Compass size={14} />
            Open Explore Map
            <ArrowRight size={14} />
          </Link>
          <Link
            href="/neighbourhood?name=Whitefield"
            className="inline-flex items-center gap-2 rounded border border-slate-700 bg-[#0F1622] px-4 py-2.5 text-xs font-medium text-slate-200 transition-colors hover:border-slate-500 hover:text-white"
          >
            <MapPin size={14} />
            Inspect Cell Dossier
          </Link>
          <Link
            href="/compare?mode=showcase"
            className="inline-flex items-center gap-2 rounded border border-emerald-500/40 bg-emerald-950/30 px-4 py-2.5 text-xs font-medium text-emerald-200 transition-colors hover:border-emerald-400 hover:text-white"
          >
            <GitCompare size={14} />
            3-Ward Product Demo
          </Link>
          <Link
            href="/compare"
            className="inline-flex items-center gap-2 rounded border border-slate-800 px-4 py-2.5 text-xs font-medium text-slate-300 transition-colors hover:border-slate-600 hover:text-white"
          >
            <GitCompare size={14} />
            Compare Scenarios
          </Link>
          <Link
            href="/insights"
            className="inline-flex items-center gap-2 rounded border border-slate-800 px-4 py-2.5 text-xs font-medium text-slate-300 transition-colors hover:border-slate-600 hover:text-white"
          >
            <TrendingUp size={14} />
            Spatial Insights
          </Link>
        </div>

        {loadError ? (
          <p className="mt-4 text-xs text-rose-300">{loadError}</p>
        ) : null}
      </section>

      {/* Three Distinct Scientific Pillars — Clean Hairline Columns */}
      <section className="mt-12 grid grid-cols-1 gap-8 border-t border-slate-800/80 pt-8 md:grid-cols-3">
        {/* 1. Modelled Surface Heat */}
        <div>
          <p className="font-mono text-[11px] uppercase tracking-wider text-amber-300/80">
            01 · Modelled Surface Heat
          </p>
          <h2 className="mt-1.5 text-base font-medium text-slate-100">
            Track B Daytime ΔLST Baseline
          </h2>
          <p className="mt-2 font-mono text-2xl font-semibold tabular-nums text-slate-50">
            {lstMeta ? `${lstMeta.eligible_terrestrial_cells.toLocaleString()} cells` : "—"}
          </p>
          <p className="mt-1 text-xs text-slate-400">
            Eligible Bengaluru terrestrial H3 r8 cells
            {lstMeta ? ` (${lstMeta.water_heavy_cells_excluded} water-heavy excluded)` : ""}.
          </p>
          <p className="mt-3 text-xs leading-5 text-slate-500">
            Frozen CatBoost model trained on 2021–2025 pre-monsoon Landsat 8/9 thermal
            observations (~100m native TIRS). Measures daytime surface temperature anomaly
            relative to the Bengaluru terrestrial median, not 2m air temperature.
          </p>
        </div>

        {/* 2. Live Atmospheric Context */}
        <div>
          <p className="font-mono text-[11px] uppercase tracking-wider text-sky-300/80">
            02 · Live Atmospheric Feed
          </p>
          <h2 className="mt-1.5 text-base font-medium text-slate-100">
            Bengaluru Weather & Air Quality
          </h2>
          <p className="mt-2 font-mono text-2xl font-semibold tabular-nums text-slate-50">
            {liveEnv ? fmt(liveEnv.weather.temperature_2m_c, " °C") : "—"}
          </p>
          <p className="mt-1 font-mono text-xs text-slate-400 tabular-nums">
            {liveEnv
              ? `US AQI ${fmt(liveEnv.air_quality.us_aqi, "", 0)} · EU AQI ${fmt(liveEnv.air_quality.european_aqi, "", 0)} · PM2.5 ${fmt(liveEnv.air_quality.pm2_5_ug_m3, " µg/m³")}`
              : "Live feed unavailable"}
          </p>
          <p className="mt-3 text-xs leading-5 text-slate-500">
            Gridded atmospheric model estimates from Open-Meteo & CAMS
            {liveEnv?.weather.observation_time_utc
              ? ` (observed ${formatUtcTimestamp(liveEnv.weather.observation_time_utc)})`
              : ""}
            . Reported with explicit timestamps and separate US/European AQI scales.
          </p>
        </div>

        {/* 3. CMIP6 Macro-Climate Scenarios */}
        <div>
          <p className="font-mono text-[11px] uppercase tracking-wider text-emerald-300/80">
            03 · CMIP6 Climate Scenarios
          </p>
          <h2 className="mt-1.5 text-base font-medium text-slate-100">
            All Four SSPs · 3-GCM Ensemble
          </h2>
          <p className="mt-2 font-mono text-2xl font-semibold tabular-nums text-slate-50">
            {tmax126 !== null && tmax585 !== null
              ? `${tmax126.toFixed(1)} → ${tmax585.toFixed(1)} °C`
              : "—"}
          </p>
          <p className="mt-1 text-xs text-slate-400">
            April 2081–2100 projected Tmax (SSP1-2.6 vs. SSP5-8.5 median).
          </p>
          <p className="mt-3 text-xs leading-5 text-slate-500">
            WorldClim v2.1 downscaled climatologies (2.5 arc-min ≈ 4.5 km native) across
            MPI-ESM1-2-HR, MIROC6, and CNRM-CM6-1. Regional projections remain separate
            from Track B urban surface ΔLST.
          </p>
        </div>
      </section>

      {/* Quick Locality Entry Points */}
      <section className="mt-12 border-t border-slate-800/80 pt-8">
        <div className="flex items-baseline justify-between gap-4">
          <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
            Inspect Bengaluru Locality Centroids
          </h2>
          <Link
            href="/explore"
            className="text-xs text-slate-400 hover:text-slate-100"
          >
            View all on map →
          </Link>
        </div>

        <div className="mt-4 grid grid-cols-2 gap-x-6 gap-y-2 sm:grid-cols-5">
          {BENGALURU_NEIGHBOURHOODS.map((n) => (
            <Link
              key={n.name}
              href={`/neighbourhood?name=${encodeURIComponent(n.name)}`}
              className="group flex items-center justify-between border-b border-slate-800/70 py-2.5 text-xs text-slate-300 transition-colors hover:border-slate-600 hover:text-slate-50"
            >
              <span>{n.name}</span>
              <ArrowRight
                size={12}
                className="text-slate-600 transition-colors group-hover:text-slate-200"
              />
            </Link>
          ))}
        </div>
      </section>

      {/* Grounded Bengaluru Locality Advisor (only shown when backend evidence is reachable) */}
      {!loadError ? (
        <section className="mt-12 border-t border-slate-800/80 pt-8">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
                Bengaluru Evidence-Grounded Advisor
              </h2>
              <p className="mt-1 text-xs text-slate-400">
                Ask a climate or urban-heat question anchored to a Bengaluru locality centroid.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <MapPin size={13} className="text-slate-500" />
              <select
                id="overview-advisor-locality"
                name="overview_advisor_locality"
                value={advisorLocality}
                onChange={(e) => setAdvisorLocality(e.target.value)}
                aria-label="Select locality centroid for Overview Advisor"
                className="rounded border border-slate-800 bg-[#0F1622] px-2.5 py-1.5 text-xs text-slate-100 focus:border-slate-600 focus:outline-none"
              >
                {BENGALURU_NEIGHBOURHOODS.map((n) => (
                  <option key={n.name} value={n.name}>
                    {n.name}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <ClimateAdvisorPanel
            title="Bengaluru Climate Intelligence Advisor"
            subtitle="Grounded in Track B H3 r8 surface-heat predictions, live Open-Meteo/CAMS feeds, and 4-SSP WorldClim CMIP6 scenarios."
            variant="editorial"
            context={overviewAdvisorContext}
          />
        </section>
      ) : null}
    </main>
  );
}
