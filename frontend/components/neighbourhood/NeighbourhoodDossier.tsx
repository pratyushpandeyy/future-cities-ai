"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { ArrowLeft, MapPin } from "lucide-react";
import ClimateAdvisorPanel, {
  type ClimateAdvisorContext,
} from "@/components/advisor/ClimateAdvisorPanel";
import WardDossierView from "@/components/neighbourhood/WardDossierView";
import ScenarioSelectors from "@/components/scenario/ScenarioSelectors";
import { useScenario } from "@/lib/scenario/ScenarioContext";
import {
  BENGALURU_NEIGHBOURHOODS,
  MODEL_OPTIONS,
  MONTH_OPTIONS,
  PERIOD_OPTIONS,
  SSP_OPTIONS,
  buildAdvisorScenarioKey,
  monthToSeason,
  resolveClimateModelParam,
} from "@/lib/scenario/scenarioConfig";
import {
  fetchCurrentEnvironment,
  fetchUrbanAccessibilityGridScores,
  fetchUrbanClimateDeployment,
  fetchUrbanLstPredictions,
  fetchUrbanVulnerabilityGridScores,
  formatWalkDistanceMeters,
  indexAccessibilityGridScoresByH3,
  indexVulnerabilityGridScoresByH3,
  isLstCellAvailable,
  type LiveEnvironmentCurrentResponse,
  type UrbanAccessibilityGridScoresResponse,
  type UrbanClimateResponse,
  type UrbanLstCellPrediction,
  type UrbanLstPredictionResponse,
  type UrbanVulnerabilityGridScoresResponse,
} from "@/lib/api";

function fmt(val: number | null | undefined, suffix = "", digits = 1): string {
  if (val === null || val === undefined || !Number.isFinite(val)) {
    return "Unavailable";
  }
  return `${val.toFixed(digits)}${suffix}`;
}

function formatUtcTimestamp(iso: string | null | undefined): string {
  if (!iso) return "Unavailable";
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

export default function NeighbourhoodDossier() {
  const searchParams = useSearchParams();
  const wardParam = searchParams.get("ward");
  if (wardParam && wardParam.trim().length > 0) {
    return <WardDossierView wardUid={wardParam.trim()} />;
  }
  return <CellNeighbourhoodDossier />;
}

function CellNeighbourhoodDossier() {
  const searchParams = useSearchParams();
  const cellParam = searchParams.get("cell");
  const nameParam = searchParams.get("name");

  const [activeNeighbourhood, setActiveNeighbourhood] = useState(
    nameParam || "Whitefield",
  );
  const [activeCellId, setActiveCellId] = useState<string | null>(cellParam);
  const { scenario, setScenario } = useScenario();

  const [lstResponse, setLstResponse] =
    useState<UrbanLstPredictionResponse | null>(null);
  const [lstCell, setLstCell] = useState<UrbanLstCellPrediction | null>(null);
  const [lstLoading, setLstLoading] = useState(false);
  const [lstError, setLstError] = useState<string | null>(null);

  const [liveEnv, setLiveEnv] = useState<LiveEnvironmentCurrentResponse | null>(
    null,
  );
  const [liveEnvLoading, setLiveEnvLoading] = useState(false);
  const [liveEnvError, setLiveEnvError] = useState<string | null>(null);

  const [sspProjections, setSspProjections] = useState<
    Record<string, UrbanClimateResponse | null>
  >({});
  const [climateLoading, setClimateLoading] = useState(false);

  const [vulnGridScores, setVulnGridScores] =
    useState<UrbanVulnerabilityGridScoresResponse | null>(null);
  const [vulnLoading, setVulnLoading] = useState(false);

  const [accessibilityResponse, setAccessibilityResponse] =
    useState<UrbanAccessibilityGridScoresResponse | null>(null);
  const [accessibilityLoading, setAccessibilityLoading] = useState(false);

  // Track auto-resolved cell ID to prevent duplicate /api/environment/current calls
  const resolvedCellFromNameRef = useRef<string | null>(null);

  // Resolve live environment first (handles both exact h3_index and neighbourhood name)
  useEffect(() => {
    if (activeCellId && resolvedCellFromNameRef.current === activeCellId) {
      return;
    }
    let cancelled = false;
    setLiveEnvLoading(true);
    setLiveEnvError(null);

    const query = activeCellId
      ? { h3Index: activeCellId }
      : { neighbourhood: activeNeighbourhood };

    fetchCurrentEnvironment(query)
      .then((resp) => {
        if (!cancelled) {
          setLiveEnv(resp);
          if (!activeCellId && resp.spatial.h3_index) {
            resolvedCellFromNameRef.current = resp.spatial.h3_index;
            setActiveCellId(resp.spatial.h3_index);
          }
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setLiveEnv(null);
          setLiveEnvError(
            err instanceof Error ? err.message : "Live atmospheric data unavailable",
          );
        }
      })
      .finally(() => {
        if (!cancelled) setLiveEnvLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [activeCellId, activeNeighbourhood]);

  // Fetch exact Track B LST prediction + descriptive morphology for the resolved H3 r8 cell
  useEffect(() => {
    if (!activeCellId) return;
    let cancelled = false;
    setLstLoading(true);
    setLstError(null);

    fetchUrbanLstPredictions({
      location: "bengaluru",
      track: "track_b_static_v1",
      h3Indices: [activeCellId],
      limit: 1,
      includeDescriptiveMorphology: true,
    })
      .then((resp) => {
        if (!cancelled) {
          setLstResponse(resp);
          setLstCell(resp.predictions[0] ?? null);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setLstResponse(null);
          setLstCell(null);
          setLstError(
            err instanceof Error ? err.message : "Track B LST service unavailable",
          );
        }
      })
      .finally(() => {
        if (!cancelled) setLstLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [activeCellId]);

  // Fetch all 4 CMIP6 SSP pathways for this single resolved H3 cell (exact h3_index filter)
  useEffect(() => {
    if (!activeCellId) return;
    let cancelled = false;
    setClimateLoading(true);
    const modelParam = resolveClimateModelParam(scenario.model);
    Promise.all(
      SSP_OPTIONS.map((opt) =>
        fetchUrbanClimateDeployment({
          location: "bengaluru",
          year: scenario.year,
          scenario: opt.value,
          model: modelParam,
          month: scenario.month,
          h3Resolution: 8,
          h3Index: activeCellId,
        })
          .then((r) => [opt.value, r] as const)
          .catch(() => [opt.value, null] as const),
      ),
    )
      .then((entries) => {
        if (!cancelled) {
          setSspProjections(Object.fromEntries(entries));
        }
      })
      .finally(() => {
        if (!cancelled) setClimateLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [activeCellId, scenario.year, scenario.month, scenario.model]);

  // Fetch single-cell vulnerability score for active scenario (exact h3_index filter)
  useEffect(() => {
    if (!activeCellId) return;
    let cancelled = false;
    setVulnLoading(true);
    fetchUrbanVulnerabilityGridScores({
      location: "bengaluru",
      year: scenario.year,
      scenario: scenario.ssp,
      model: resolveClimateModelParam(scenario.model),
      month: scenario.month,
      season: monthToSeason(scenario.month),
      h3Resolution: 8,
      h3Index: activeCellId,
    })
      .then((resp) => {
        if (!cancelled) {
          setVulnGridScores(resp.supported ? resp : null);
        }
      })
      .catch(() => {
        if (!cancelled) setVulnGridScores(null);
      })
      .finally(() => {
        if (!cancelled) setVulnLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [activeCellId, scenario]);

  // Fetch single-cell precomputed walking-network accessibility (exact h3_index filter)
  useEffect(() => {
    if (!activeCellId) return;
    let cancelled = false;
    setAccessibilityLoading(true);
    fetchUrbanAccessibilityGridScores({
      location: "bengaluru",
      h3Resolution: 8,
      h3Index: activeCellId,
    })
      .then((resp) => {
        if (!cancelled) {
          setAccessibilityResponse(resp.supported ? resp : null);
        }
      })
      .catch(() => {
        if (!cancelled) setAccessibilityResponse(null);
      })
      .finally(() => {
        if (!cancelled) setAccessibilityLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [activeCellId]);

  const vulnGridCell = useMemo(() => {
    if (!activeCellId || !vulnGridScores) return null;
    return indexVulnerabilityGridScoresByH3(vulnGridScores).get(activeCellId) ?? null;
  }, [activeCellId, vulnGridScores]);

  const accessibilityCell = useMemo(() => {
    if (!activeCellId || !accessibilityResponse) return null;
    return indexAccessibilityGridScoresByH3(accessibilityResponse).get(activeCellId) ?? null;
  }, [activeCellId, accessibilityResponse]);

  const activeSspLabel =
    SSP_OPTIONS.find((o) => o.value === scenario.ssp)?.label ?? scenario.ssp.toUpperCase();
  const activePeriodLabel =
    PERIOD_OPTIONS.find((o) => o.year === scenario.year)?.label ?? String(scenario.year);
  const activeMonthLabel =
    MONTH_OPTIONS.find((o) => o.month === scenario.month)?.label ?? `Month ${scenario.month}`;
  const activeModelLabel =
    MODEL_OPTIONS.find((o) => o.value === scenario.model)?.label ?? scenario.model;

  const isExplicitCell = Boolean(cellParam);
  const morph = lstCell?.descriptive_morphology ?? null;
  const comparisonSsp = scenario.ssp === "ssp585" ? "ssp126" : "ssp585";

  const advisorContext = useMemo<ClimateAdvisorContext>(
    () => ({
      contextKey: buildAdvisorScenarioKey(
        "neighbourhood",
        activeCellId ?? activeNeighbourhood,
        scenario,
        { ...scenario, ssp: comparisonSsp },
      ),
      contextSummary: activeCellId
        ? `H3 r8 ${activeCellId.slice(0, 10)}… · ${scenario.ssp.toUpperCase()} vs ${comparisonSsp.toUpperCase()} · ${scenario.year} · M${scenario.month}`
        : `${activeNeighbourhood} Centroid · ${scenario.ssp.toUpperCase()} vs ${comparisonSsp.toUpperCase()} · ${scenario.year} · M${scenario.month}`,
      scopeNote:
        "Bound to this single H3 resolution-8 centroid cell (~0.74 km²), not an aggregated administrative ward boundary.",
      requestContext: {
        h3_cell_id: activeCellId ?? undefined,
        neighbourhood: activeCellId ? undefined : activeNeighbourhood,
        requested_aggregation: "cell",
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
        "Explain the Track B daytime ΔLST and land-cover profile for this cell.",
        `How do ${scenario.ssp.toUpperCase()} and ${comparisonSsp.toUpperCase()} diverge here, and what is the 3-GCM spread?`,
        "What cooling interventions are plausible here, and what cannot be quantified?",
      ],
    }),
    [activeCellId, activeNeighbourhood, scenario, comparisonSsp],
  );

  return (
    <main className="mx-auto max-w-5xl px-4 py-8 sm:px-6 lg:px-8">
      {/* Top breadcrumb & locality selector */}
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-800/80 pb-6">
        <div>
          <Link
            href={activeCellId ? `/explore?cell=${encodeURIComponent(activeCellId)}` : "/explore"}
            className="inline-flex items-center gap-1.5 text-xs text-slate-400 hover:text-slate-100"
          >
            <ArrowLeft size={13} />
            Back to Explore Map
          </Link>
          <h1 className="mt-2 text-2xl font-semibold tracking-tight text-slate-50">
            {isExplicitCell ? "H3 Cell Intelligence Dossier" : `${activeNeighbourhood} — Centroid Cell Dossier`}
          </h1>
          <p className="mt-1 font-mono text-xs text-slate-400 tabular-nums">
            {activeCellId ? `H3 r8: ${activeCellId}` : "Resolving H3 cell..."}
            {liveEnv
              ? ` · ${liveEnv.spatial.latitude.toFixed(4)}°N, ${liveEnv.spatial.longitude.toFixed(4)}°E`
              : ""}
          </p>
        </div>

        <div className="flex items-center gap-2">
          <MapPin size={14} className="text-slate-500" />
          <select
            id="neighbourhood-locality-select"
            name="neighbourhood_locality"
            value={activeNeighbourhood}
            onChange={(e) => {
              setActiveNeighbourhood(e.target.value);
              setActiveCellId(null);
            }}
            className="rounded border border-slate-800 bg-[#0F1622] px-3 py-1.5 text-xs text-slate-100 focus:border-slate-600 focus:outline-none"
            aria-label="Select Bengaluru locality centroid"
          >
            {BENGALURU_NEIGHBOURHOODS.map((n) => (
              <option key={n.name} value={n.name}>
                {n.name}
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* Explicit spatial scope disclosure */}
      <div className="mt-5 border-l-2 border-slate-600 pl-3.5 text-xs leading-5 text-slate-400">
        <strong className="font-medium text-slate-200">Spatial scope note:</strong>{" "}
        This dossier presents intelligence for a single H3 resolution-8 hexagon (~0.74 km²).
        When a locality name is selected, it resolves to that locality&apos;s canonical centroid
        cell rather than an aggregated administrative ward boundary.
      </div>

      {/* Section 1: Modelled Surface Heat (Track B ΔLST) */}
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
          {lstResponse ? (
            <span className="font-mono text-xs text-slate-500">
              {lstResponse.model_version} · SHA {lstResponse.model_sha256?.slice(0, 12)}
            </span>
          ) : null}
        </div>

        {lstLoading ? (
          <p className="mt-4 text-xs text-slate-400">Loading Track B prediction...</p>
        ) : lstError ? (
          <p className="mt-4 text-xs text-rose-300">{lstError}</p>
        ) : lstCell ? (
          <div className="mt-5 grid grid-cols-1 gap-8 md:grid-cols-3">
            <div>
              <p className="text-xs text-slate-400">Predicted ΔLST (vs. terrestrial median)</p>
              <p className="mt-1 font-mono text-3xl font-semibold tabular-nums text-amber-300">
                {isLstCellAvailable(lstCell)
                  ? `${(lstCell.predicted_delta_lst_c ?? 0) >= 0 ? "+" : ""}${lstCell.predicted_delta_lst_c!.toFixed(2)} °C`
                  : "Unavailable"}
              </p>
              <p className="mt-1.5 text-xs text-slate-400">
                Status: <span className="font-mono text-slate-200">{lstCell.status}</span>
                {lstCell.dominant_land_cover
                  ? ` · Dominant cover: ${lstCell.dominant_land_cover}`
                  : ""}
              </p>
            </div>

            <div className="md:col-span-2">
              <p className="text-xs font-medium text-slate-300">
                Descriptive 2D Urban Morphology Context (Excluded from Track B ML Inputs)
              </p>
              {morph ? (
                <dl className="mt-2.5 grid grid-cols-2 gap-x-6 gap-y-2 text-xs sm:grid-cols-3">
                  <div>
                    <dt className="text-slate-500">Building Coverage</dt>
                    <dd className="mt-0.5 font-mono text-slate-100 tabular-nums">
                      {morph.building_footprint_coverage_fraction !== null
                        ? `${(morph.building_footprint_coverage_fraction * 100).toFixed(1)}%`
                        : "Unavailable"}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Building Density</dt>
                    <dd className="mt-0.5 font-mono text-slate-100 tabular-nums">
                      {fmt(morph.building_count_density_per_km2, " /km²", 0)}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Road Density</dt>
                    <dd className="mt-0.5 font-mono text-slate-100 tabular-nums">
                      {fmt(morph.road_length_density_km_per_km2, " km/km²", 1)}
                    </dd>
                  </div>
                </dl>
              ) : (
                <p className="mt-2 text-xs text-slate-500">
                  Descriptive morphology unavailable for this cell.
                </p>
              )}
              <p className="mt-3 text-[11px] leading-4 text-slate-500">
                Target definition: Scene-relative daytime Landsat 8/9 surface temperature
                anomaly (~10:30 AM local solar time, ~100m native TIRS resampled to 30m and
                aggregated to H3 r8). Does not represent 2m air temperature, UTCI, or causal
                intervention effects.
              </p>
            </div>
          </div>
        ) : (
          <p className="mt-4 text-xs text-slate-400">
            No Track B prediction available for this cell.
          </p>
        )}
      </section>

      {/* Section 2: Observed / Live Atmospheric Conditions */}
      <section className="mt-10 border-t border-slate-800/80 pt-6">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <div>
            <p className="font-mono text-[11px] uppercase tracking-wider text-sky-300/80">
              Live Gridded Atmospheric Estimate
            </p>
            <h2 className="mt-1 text-lg font-medium text-slate-100">
              Current Weather & Air Quality
            </h2>
          </div>
          {liveEnv ? (
            <span className="font-mono text-xs text-slate-500">
              Retrieved {formatUtcTimestamp(liveEnv.freshness.retrieved_at_utc)}
            </span>
          ) : null}
        </div>

        {liveEnvLoading ? (
          <p className="mt-4 text-xs text-slate-400">Fetching live readings...</p>
        ) : liveEnvError ? (
          <p className="mt-4 text-xs text-rose-300">{liveEnvError}</p>
        ) : liveEnv ? (
          <>
            <dl className="mt-5 grid grid-cols-2 gap-x-6 gap-y-4 text-xs sm:grid-cols-4">
              <div>
                <dt className="text-slate-500">2m Air Temperature</dt>
                <dd className="mt-1 font-mono text-lg font-medium text-slate-100 tabular-nums">
                  {fmt(liveEnv.weather.temperature_2m_c, " °C")}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Apparent Temperature</dt>
                <dd className="mt-1 font-mono text-lg font-medium text-slate-100 tabular-nums">
                  {fmt(liveEnv.weather.apparent_temperature_c, " °C")}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Relative Humidity</dt>
                <dd className="mt-1 font-mono text-lg font-medium text-slate-100 tabular-nums">
                  {fmt(liveEnv.weather.relative_humidity_pct, "%", 0)}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Wind (10m)</dt>
                <dd className="mt-1 font-mono text-lg font-medium text-slate-100 tabular-nums">
                  {fmt(liveEnv.weather.wind_speed_10m_kmh, " km/h")}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">US AQI (EPA 0–500)</dt>
                <dd className="mt-1 font-mono text-lg font-medium text-slate-100 tabular-nums">
                  {fmt(liveEnv.air_quality.us_aqi, "", 0)}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">European AQI (EEA)</dt>
                <dd className="mt-1 font-mono text-lg font-medium text-slate-100 tabular-nums">
                  {fmt(liveEnv.air_quality.european_aqi, "", 0)}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">PM2.5 / PM10</dt>
                <dd className="mt-1 font-mono text-base font-medium text-slate-100 tabular-nums">
                  {fmt(liveEnv.air_quality.pm2_5_ug_m3, "")} /{" "}
                  {fmt(liveEnv.air_quality.pm10_ug_m3, " µg/m³")}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">NO₂ / Ozone</dt>
                <dd className="mt-1 font-mono text-base font-medium text-slate-100 tabular-nums">
                  {fmt(liveEnv.air_quality.nitrogen_dioxide_ug_m3, "")} /{" "}
                  {fmt(liveEnv.air_quality.ozone_ug_m3, " µg/m³")}
                </dd>
              </div>
            </dl>
            <p className="mt-4 text-[11px] leading-4 text-slate-500">
              {liveEnv.spatial.spatial_limitations}
            </p>
          </>
        ) : null}
      </section>

      {/* Section 2b: Urban Vulnerability & Street/Amenity Accessibility (Full Data Parity with Explore) */}
      <section className="mt-10 border-t border-slate-800/80 pt-6">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <div>
            <p className="font-mono text-[11px] uppercase tracking-wider text-violet-300/80">
              Multi-Layer Cell Indices · H3 r8
            </p>
            <h2 className="mt-1 text-lg font-medium text-slate-100">
              Vulnerability Indices &amp; Street/Amenity Access
            </h2>
          </div>
          <span className="font-mono text-[11px] text-slate-400">
            Active scenario: {activeSspLabel} · {activePeriodLabel} · {activeMonthLabel}
          </span>
        </div>

        <div className="mt-5 grid grid-cols-1 gap-6 md:grid-cols-2">
          {/* Vulnerability Indices */}
          <div className="rounded border border-slate-800/90 bg-[#0D1420] p-4">
            <div className="flex items-baseline justify-between gap-2">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
                Vulnerability Indices
              </h3>
              <span className="rounded border border-slate-700/80 bg-slate-900 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
                Projected + Static
              </span>
            </div>

            {vulnLoading && !vulnGridCell ? (
              <p className="mt-3 text-xs text-slate-400">Loading vulnerability indices...</p>
            ) : vulnGridCell ? (
              <>
                <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2 text-xs tabular-nums">
                  <dt className="text-slate-400">Composite Thermal Vulnerability</dt>
                  <dd className="text-right font-mono font-medium text-slate-100">
                    {vulnGridCell.composite_vulnerability_score === null
                      ? "Unavailable"
                      : `${fmt(vulnGridCell.composite_vulnerability_score)} (${vulnGridCell.composite_label})`}
                  </dd>
                  <dt className="text-slate-400">CMIP6 Heat Hazard</dt>
                  <dd className="text-right font-mono text-slate-200">
                    {fmt(vulnGridCell.heat_hazard_score, " / 100")}
                  </dd>
                  <dt className="text-slate-400">Surface Heat Sensitivity</dt>
                  <dd className="text-right font-mono text-slate-200">
                    {fmt(vulnGridCell.heat_sensitivity_score, " / 100")}
                  </dd>
                  <dt className="text-slate-400">Green &amp; Blue Cooling Capacity</dt>
                  <dd className="text-right font-mono text-slate-200">
                    {fmt(vulnGridCell.green_cooling_score, " / 100")}
                  </dd>
                  <dt className="text-slate-400">Population Exposure (2020)</dt>
                  <dd className="text-right font-mono text-slate-200">
                    {fmt(vulnGridCell.population_exposure_score, " / 100")}
                  </dd>
                </dl>
                {vulnGridCell.omitted_composite_dimensions.length > 0 ? (
                  <p className="mt-2.5 text-[11px] text-amber-300/90">
                    Composite weights renormalized without:{" "}
                    {vulnGridCell.omitted_composite_dimensions.join(", ")}.
                  </p>
                ) : null}
              </>
            ) : (
              <p className="mt-3 text-xs text-slate-400">
                Vulnerability grid indices unavailable for this cell.
              </p>
            )}
          </div>

          {/* Street & Amenity Accessibility */}
          <div className="rounded border border-slate-800/90 bg-[#0D1420] p-4">
            <div className="flex items-baseline justify-between gap-2">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
                Street &amp; Amenity Accessibility
              </h3>
              <span
                className={`rounded border px-1.5 py-0.5 font-mono text-[10px] ${
                  accessibilityCell?.score_completeness === "partial"
                    ? "border-amber-500/40 bg-amber-950/40 text-amber-300"
                    : accessibilityCell && accessibilityCell.status !== "ok"
                      ? "border-slate-700 bg-slate-900 text-slate-400"
                      : "border-cyan-500/30 bg-cyan-950/30 text-cyan-200"
                }`}
              >
                {accessibilityCell?.score_completeness === "partial"
                  ? "Partial (2/3)"
                  : accessibilityCell
                    ? accessibilityCell.status === "ok"
                      ? "Walking Network"
                      : accessibilityCell.status.replace(/_/g, " ")
                    : "Walking Network"}
              </span>
            </div>

            {accessibilityLoading && !accessibilityCell ? (
              <p className="mt-3 text-xs text-slate-400">Loading accessibility metrics...</p>
            ) : accessibilityCell ? (
              <>
                <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2 text-xs tabular-nums">
                  <dt className="text-slate-400">Accessibility Score</dt>
                  <dd className="text-right font-mono font-medium text-slate-100">
                    {accessibilityCell.status === "ok"
                      ? fmt(accessibilityCell.network_accessibility_score, " / 100")
                      : "Unavailable"}
                  </dd>
                  <dt className="text-slate-400">Score Completeness</dt>
                  <dd className="text-right font-mono text-slate-200">
                    {accessibilityCell.score_completeness === "complete"
                      ? "Complete (3/3)"
                      : accessibilityCell.score_completeness === "partial"
                        ? "Partial (2/3)"
                        : `Unavailable (${accessibilityCell.status.replace(/_/g, " ")})`}
                  </dd>
                  <dt className="text-slate-400">Street Connectivity</dt>
                  <dd className="text-right font-mono text-slate-200">
                    {fmt(accessibilityCell.network_connectivity_score, " / 100")}
                  </dd>
                  <dt className="text-slate-400">Nearest Park / Recreation (Walk)</dt>
                  <dd className="text-right font-mono text-slate-200">
                    {accessibilityCell.park_available
                      ? formatWalkDistanceMeters(accessibilityCell.nearest_park_walk_m)
                      : "Unreachable"}
                  </dd>
                  <dt className="text-slate-400">Nearest Hospital (Walk)</dt>
                  <dd className="text-right font-mono text-slate-200">
                    {accessibilityCell.hospital_available
                      ? formatWalkDistanceMeters(accessibilityCell.nearest_hospital_walk_m)
                      : "Unreachable"}
                  </dd>
                </dl>
                {accessibilityCell.score_completeness === "partial" ? (
                  <p className="mt-2.5 text-[11px] leading-4 text-amber-300/90">
                    Partial score (2/3 components) — unavailable:{" "}
                    {[
                      accessibilityCell.network_connectivity_score === null
                        ? "street connectivity"
                        : null,
                      !accessibilityCell.park_available
                        ? "park/recreation walk distance"
                        : null,
                      !accessibilityCell.hospital_available
                        ? "hospital walk distance"
                        : null,
                    ]
                      .filter(Boolean)
                      .join(", ")}
                    .
                  </p>
                ) : null}
              </>
            ) : (
              <p className="mt-3 text-xs text-slate-400">
                Walking-network accessibility unavailable for this cell.
              </p>
            )}
          </div>
        </div>

        <details className="mt-3 text-[11px] text-slate-500">
          <summary className="cursor-pointer select-none text-slate-400 hover:text-slate-200">
            Methodology &amp; provenance notes
          </summary>
          <p className="mt-1.5 leading-4">
            Vulnerability indices combine WorldClim CMIP6 heat hazard (~4.5 km native), ESA
            WorldCover 2021 land cover (10m native), and WorldPop 2020 baseline population (~100m
            native) on the canonical H3 r8 grid without runtime OSMnx queries. Street &amp; amenity
            accessibility uses precomputed pedestrian shortest-path distances (not geodesic) from{" "}
            {accessibilityResponse?.generated_at_utc
              ? `OSM snapshot ${accessibilityResponse.generated_at_utc.slice(0, 10)}`
              : "2026 OSM snapshot"}
            . Values describe this single H3 r8 cell, not an administrative ward average.
          </p>
        </details>
      </section>

      {/* Section 3: Projected Macro-Climate Scenarios (CMIP6 4-SSP Comparison) */}
      <section className="mt-10 border-t border-slate-800/80 pt-6">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <p className="font-mono text-[11px] uppercase tracking-wider text-emerald-300/80">
              Projected · WorldClim v2.1 CMIP6 (2.5 arc-min ≈ 4.5 km Native)
            </p>
            <h2 className="mt-1 text-lg font-medium text-slate-100">
              Macro-Climate Scenarios Across All Four SSP Pathways
            </h2>
            <p className="mt-1 text-xs text-slate-400">
              Comparing all four pathways for{" "}
              <span className="font-mono text-slate-200">
                {activePeriodLabel} · {activeMonthLabel} · {activeModelLabel}
              </span>
              . Active shared pathway for indices &amp; Advisor:{" "}
              <span className="font-mono font-medium text-emerald-300">
                {activeSspLabel}
              </span>
              .
            </p>
          </div>

          <ScenarioSelectors
            value={scenario}
            onChange={setScenario}
            showSsp={false}
            layout="inline"
            ariaPrefix="Neighbourhood CMIP6"
          />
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
                <th className="py-2.5 pr-4 font-medium">
                  Tmin ({scenario.model === "ensemble_median" ? "Median" : scenario.model})
                </th>
                <th className="py-2.5 font-medium">Monthly Precip</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70 font-mono tabular-nums">
              {SSP_OPTIONS.map((opt) => {
                const resp = sspProjections[opt.value];
                const cell =
                  (activeCellId
                    ? resp?.cell_features.find((c) => c.h3_cell_id === activeCellId)
                    : null) ??
                  resp?.cell_features[0] ??
                  null;
                const tmax = cell?.future_tmax_c;
                const tmin = cell?.future_tmin_c;
                const prec = cell?.future_precipitation_mm;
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
                      {climateLoading ? "..." : fmt(tmax?.value, " °C")}
                    </td>
                    <td className="py-2.5 pr-4 text-slate-400">
                      {tmax?.ensemble_min !== null &&
                      tmax?.ensemble_min !== undefined &&
                      tmax?.ensemble_max !== null &&
                      tmax?.ensemble_max !== undefined
                        ? `${tmax.ensemble_min.toFixed(1)} – ${tmax.ensemble_max.toFixed(1)} °C`
                        : "—"}
                    </td>
                    <td className="py-2.5 pr-4">
                      {climateLoading ? "..." : fmt(tmin?.value, " °C")}
                    </td>
                    <td className="py-2.5">
                      {climateLoading ? "..." : fmt(prec?.value, " mm", 0)}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <p className="mt-3 text-[11px] leading-4 text-slate-500">
          Three-GCM WorldClim CMIP6 subset ensemble (MPI-ESM1-2-HR, MIROC6, CNRM-CM6-1), not
          the full CMIP6 multi-model ensemble. Represents 20-year regional climatology (~4.5 km
          native resolution), distinct from Track B daytime urban surface ΔLST.
        </p>
      </section>

      {/* Section 4: Grounded Climate Intelligence Advisor */}
      <section className="mt-10 border-t border-slate-800/80 pt-6">
        <ClimateAdvisorPanel
          title="Contextual Climate Advisor"
          subtitle={`Synthesizes this H3 cell's Track B surface heat baseline, live Open-Meteo/CAMS conditions, and CMIP6 ${scenario.ssp.toUpperCase()} vs. ${comparisonSsp.toUpperCase()} (${activePeriodLabel}, ${activeMonthLabel}) projections.`}
          variant="editorial"
          context={advisorContext}
        />
      </section>
    </main>
  );
}
