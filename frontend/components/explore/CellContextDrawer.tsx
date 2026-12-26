"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { ArrowUpRight, Sparkles, X } from "lucide-react";
import ClimateAdvisorPanel, {
  type ClimateAdvisorContext,
} from "@/components/advisor/ClimateAdvisorPanel";
import EvidenceQualityStrip from "@/components/explore/EvidenceQualityStrip";
import HistoricalDayNightHeatSection from "@/components/explore/HistoricalDayNightHeatSection";
import {
  buildAdvisorScenarioKey,
  resolveClimateModelParam,
  type Cmip6ScenarioSelection,
} from "@/lib/scenario/scenarioConfig";
import type { UrbanCellVulnerabilityPackage } from "@/lib/api/mockClient";
import {
  formatWalkDistanceMeters,
  isLstCellAvailable,
  type LiveEnvironmentCurrentResponse,
  type UrbanAccessibilityGridCellScore,
  type UrbanAccessibilityGridScoresResponse,
  type UrbanClimateCellFeatures,
  type UrbanClimateResponse,
  type UrbanLstCellPrediction,
  type UrbanLstPredictionResponse,
  type UrbanVulnerabilityGridCellScore,
} from "@/lib/api";

interface CellContextDrawerProps {
  cellId: string;
  scenario: Cmip6ScenarioSelection;
  vulnCell: UrbanCellVulnerabilityPackage | null;
  vulnGridCell?: UrbanVulnerabilityGridCellScore | null;
  accessibilityCell?: UrbanAccessibilityGridCellScore | null;
  accessibilityResponse?: UrbanAccessibilityGridScoresResponse | null;
  lstCell: UrbanLstCellPrediction | null;
  lstResponse: UrbanLstPredictionResponse | null;
  lstError: string | null;
  liveEnv: LiveEnvironmentCurrentResponse | null;
  liveEnvLoading: boolean;
  liveEnvError: string | null;
  climateResponse: UrbanClimateResponse | null;
  climateCell: UrbanClimateCellFeatures | null;
  onClose: () => void;
}

function fmt(val: number | null | undefined, unit = "", digits = 1): string {
  if (val === null || val === undefined || !Number.isFinite(val)) {
    return "Unavailable";
  }
  return `${val.toFixed(digits)}${unit}`;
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

export default function CellContextDrawer({
  cellId,
  scenario,
  vulnCell,
  vulnGridCell = null,
  accessibilityCell = null,
  accessibilityResponse = null,
  lstCell,
  lstResponse,
  lstError,
  liveEnv,
  liveEnvLoading,
  liveEnvError,
  climateResponse,
  climateCell,
  onClose,
}: CellContextDrawerProps) {
  const [activeTab, setActiveTab] = useState<"telemetry" | "advisor">("telemetry");
  const [advisorMounted, setAdvisorMounted] = useState(false);
  const lat = vulnCell?.centroid_latitude ?? lstCell?.centroid_latitude ?? null;
  const lon = vulnCell?.centroid_longitude ?? lstCell?.centroid_longitude ?? null;
  const lstAvailable = isLstCellAvailable(lstCell);

  const handleSelectTab = (tab: "telemetry" | "advisor") => {
    setActiveTab(tab);
    if (tab === "advisor") {
      setAdvisorMounted(true);
    }
  };

  const advisorContext = useMemo<ClimateAdvisorContext>(
    () => ({
      contextKey: buildAdvisorScenarioKey("explore", cellId, scenario),
      contextSummary: `H3 r8 · ${scenario.ssp.toUpperCase()} · ${scenario.year} · M${scenario.month}`,
      requestContext: {
        h3_cell_id: cellId,
        requested_aggregation: "cell",
        ssp_scenario: scenario.ssp,
        climate_model: resolveClimateModelParam(scenario.model),
        target_year: scenario.year,
        month: scenario.month,
        include_live_environment: true,
      },
      suggestedQuestions: [
        "Why does this cell have its Track B daytime ΔLST anomaly?",
        "How do live conditions compare with the active CMIP6 scenario?",
        "What adaptation options apply here, and what cannot be quantified?",
      ],
    }),
    [cellId, scenario],
  );

  return (
    <aside
      aria-label="Selected H3 cell context"
      className="pointer-events-auto absolute bottom-4 right-4 top-4 z-30 flex w-[min(380px,calc(100vw-2rem))] flex-col overflow-hidden rounded border border-slate-800 bg-[#0F1622]/96 text-slate-100 shadow-2xl"
    >
      {/* Header */}
      <div className="border-b border-slate-800 px-4 pb-3 pt-3.5">
        <div className="flex items-start justify-between gap-3">
          <div>
            <p className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
              Single H3 Cell · r{vulnCell?.resolution ?? 8} (~0.74 km²)
            </p>
            <h2 className="mt-0.5 font-mono text-sm font-semibold text-slate-50">
              {cellId}
            </h2>
            {lat !== null && lon !== null ? (
              <p className="mt-0.5 font-mono text-[11px] text-slate-400 tabular-nums">
                {lat.toFixed(4)}°N, {lon.toFixed(4)}°E
              </p>
            ) : null}
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-100"
            aria-label="Close cell drawer"
          >
            <X size={16} />
          </button>
        </div>

        {/* Compact Header-Level Telemetry / Advisor Tabs */}
        <div
          role="tablist"
          aria-label="Cell inspector view"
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

      {/* Scrollable body — Telemetry & Advisor kept mounted to preserve in-progress Advisor responses */}
      <div className="flex-1 overflow-y-auto px-4">
        <div
          role="tabpanel"
          className={activeTab === "telemetry" ? "divide-y divide-slate-800/80" : "hidden"}
        >
          {/* 0. Evidence Quality & Uncertainty Strip */}
          <div className="py-3">
            <EvidenceQualityStrip
              evidenceTypes={[
                "Modelled ML",
                "Projected Climate",
                "Measured Remote Sensing",
                "Proxy",
              ]}
              completenessStatus={
                accessibilityCell?.score_completeness ??
                (lstAvailable ? "complete" : "partial")
              }
              cmip6TmaxMedian={climateCell?.future_tmax_c?.value ?? null}
              cmip6TmaxMin={climateCell?.future_tmax_c?.ensemble_min ?? null}
              cmip6TmaxMax={climateCell?.future_tmax_c?.ensemble_max ?? null}
              cmip6GcmCount={climateCell?.future_tmax_c?.gcm_count ?? null}
              includeTrackBNote={true}
              variant="compact"
            />
          </div>

          {/* 1. Modelled Surface Heat (Track B ΔLST) */}
          <section className="py-3.5">
            <div className="flex items-baseline justify-between gap-2">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                Surface Heat Anomaly (ΔLST)
              </h3>
              <span className="rounded border border-amber-500/30 bg-amber-950/30 px-1.5 py-0.5 font-mono text-[10px] text-amber-200">
                Modelled
              </span>
            </div>

          {lstError ? (
            <p className="mt-2 text-xs text-rose-300">{lstError}</p>
          ) : lstAvailable ? (
            <div className="mt-2">
              <div className="flex items-baseline justify-between">
                <span className="font-mono text-2xl font-semibold tabular-nums text-amber-300">
                  {(lstCell!.predicted_delta_lst_c ?? 0) >= 0 ? "+" : ""}
                  {lstCell!.predicted_delta_lst_c!.toFixed(2)} °C
                </span>
                <span className="text-xs text-slate-400">
                  vs. Bengaluru terrestrial median
                </span>
              </div>
              <dl className="mt-2.5 grid grid-cols-2 gap-x-4 gap-y-1 text-xs">
                <dt className="text-slate-500">Dominant cover</dt>
                <dd className="text-right text-slate-200">
                  {lstCell?.dominant_land_cover ?? "—"}
                </dd>
                <dt className="text-slate-500">Model</dt>
                <dd className="text-right font-mono text-[11px] text-slate-300">
                  {lstResponse?.model_version ?? lstCell?.model_version}
                </dd>
              </dl>
            </div>
          ) : (
            <p className="mt-2 text-xs text-slate-400">
              Unavailable for this cell
              {lstCell?.status ? ` (${lstCell.status})` : " (requires H3 r8 terrestrial cell)"}.
            </p>
          )}
          <p className="mt-2 text-[11px] leading-4 text-slate-500">
            Daytime Landsat surface temperature anomaly (~10:30 AM local solar time,
            ~100m native TIRS). Not 2m air temperature or UTCI.
          </p>
        </section>

        {/* 1b. Historical Day/Night Satellite LST (Stage 13 — NASA VIIRS VNP21A2.002) */}
        <HistoricalDayNightHeatSection
          scope="h3_r8_cell"
          unitId={cellId}
          variant="compact"
        />

        {/* 2. Live Atmospheric Conditions (Open-Meteo) */}
        <section className="py-3.5">
            <div className="flex items-baseline justify-between gap-2">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                Live Weather &amp; Air Quality
              </h3>
              <span className="rounded border border-sky-500/30 bg-sky-950/30 px-1.5 py-0.5 font-mono text-[10px] text-sky-200">
                {liveEnvLoading
                  ? "Loading"
                  : liveEnvError
                    ? "Error"
                    : "Gridded Live Estimate"}
              </span>
            </div>

          {liveEnvError ? (
            <p className="mt-2 text-xs text-rose-300">{liveEnvError}</p>
          ) : liveEnv ? (
            <>
              <dl className="mt-2.5 grid grid-cols-2 gap-x-4 gap-y-1.5 text-xs tabular-nums">
                <dt className="text-slate-500">2m Air Temp</dt>
                <dd className="text-right font-mono text-slate-100">
                  {fmt(liveEnv.weather.temperature_2m_c, " °C")}
                </dd>
                <dt className="text-slate-500">Apparent Temp</dt>
                <dd className="text-right font-mono text-slate-200">
                  {fmt(liveEnv.weather.apparent_temperature_c, " °C")}
                </dd>
                <dt className="text-slate-500">Humidity / Wind</dt>
                <dd className="text-right font-mono text-slate-200">
                  {fmt(liveEnv.weather.relative_humidity_pct, "%", 0)} ·{" "}
                  {fmt(liveEnv.weather.wind_speed_10m_kmh, " km/h")}
                </dd>
                <dt className="text-slate-500">US AQI / EU AQI</dt>
                <dd className="text-right font-mono text-slate-100">
                  {fmt(liveEnv.air_quality.us_aqi, "", 0)} /{" "}
                  {fmt(liveEnv.air_quality.european_aqi, "", 0)}
                </dd>
                <dt className="text-slate-500">PM2.5 / PM10</dt>
                <dd className="text-right font-mono text-slate-200">
                  {fmt(liveEnv.air_quality.pm2_5_ug_m3, "")} /{" "}
                  {fmt(liveEnv.air_quality.pm10_ug_m3, " µg/m³")}
                </dd>
              </dl>
              <p className="mt-2 text-[10px] leading-4 text-slate-500">
                {liveEnv.weather.provider} &amp; {liveEnv.air_quality.provider}
                {liveEnv.weather.observation_time_utc
                  ? ` · ${formatUtcTimestamp(liveEnv.weather.observation_time_utc)}`
                  : ""}
                . Gridded model estimates (~1–11 km weather, ~10–40 km AQ), not in-situ
                H3 sensors.
              </p>
            </>
          ) : (
            <p className="mt-2 text-xs text-slate-400">Live atmospheric data unavailable.</p>
          )}
        </section>

        {/* 3. CMIP6 Macro-Climate Projection (Distinct from Track B ΔLST) */}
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
            {climateResponse?.ssp_label ?? scenario.ssp.toUpperCase()} ·{" "}
            {climateResponse?.resolved_climate_period ?? "—"}
          </p>

          {climateCell?.future_tmax_c && !climateCell.future_tmax_c.unavailable ? (
            <>
              <dl className="mt-2.5 grid grid-cols-2 gap-x-4 gap-y-1.5 text-xs tabular-nums">
                <dt className="text-slate-500">Projected Tmax</dt>
                <dd className="text-right font-mono text-slate-100">
                  {fmt(climateCell.future_tmax_c.value, " °C")}
                  {climateCell.future_tmax_c.is_ensemble &&
                  climateCell.future_tmax_c.ensemble_min != null &&
                  climateCell.future_tmax_c.ensemble_max != null ? (
                    <span className="ml-1 text-[10px] text-slate-400">
                      ({climateCell.future_tmax_c.ensemble_min.toFixed(1)}–
                      {climateCell.future_tmax_c.ensemble_max.toFixed(1)})
                    </span>
                  ) : null}
                </dd>
                <dt className="text-slate-500">Projected Tmin</dt>
                <dd className="text-right font-mono text-slate-200">
                  {fmt(climateCell.future_tmin_c?.value, " °C")}
                </dd>
                <dt className="text-slate-500">Monthly Precip</dt>
                <dd className="text-right font-mono text-slate-200">
                  {fmt(climateCell.future_precipitation_mm?.value, " mm", 0)}
                </dd>
                <dt className="text-slate-500">Model</dt>
                <dd className="text-right font-mono text-[11px] text-slate-300">
                  {climateResponse?.model === "ensemble_median"
                    ? `3-GCM Median (n=${climateCell.future_tmax_c.gcm_count ?? 3})`
                    : climateResponse?.model ?? "—"}
                </dd>
              </dl>
              <p className="mt-2 text-[10px] leading-4 text-slate-500">
                WorldClim v2.1 CMIP6 (2.5 arc-min ≈ 4.5 km native, Month{" "}
                {climateResponse?.month}). Coarse regional climate scenario, separate from
                Track B urban surface ΔLST.
              </p>
            </>
          ) : (
            <p className="mt-2 text-xs text-slate-400">
              CMIP6 projection unavailable for this cell/scenario.
            </p>
          )}
        </section>

        {/* 4. Composite Vulnerability Summary (full-grid scores or legacy 350-cell fallback) */}
        {vulnGridCell || vulnCell ? (
          <section className="py-3.5">
            <div className="flex items-baseline justify-between gap-2">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                Vulnerability Indices
              </h3>
              <span className="font-mono text-[10px] text-slate-400">
                {vulnCell
                  ? `${vulnCell.completeness.available_layer_count}/${vulnCell.completeness.total_layer_count} layers`
                  : "4-layer grid score"}
              </span>
            </div>
            <dl className="mt-2.5 grid grid-cols-2 gap-x-4 gap-y-1.5 text-xs tabular-nums">
              <dt className="text-slate-500">Composite Thermal</dt>
              <dd className="text-right font-mono text-slate-100">
                {vulnGridCell
                  ? vulnGridCell.composite_vulnerability_score === null
                    ? "Unavailable"
                    : `${fmt(vulnGridCell.composite_vulnerability_score)} (${vulnGridCell.composite_label})`
                  : vulnCell!.composite_heat_vulnerability.unavailable
                    ? "Unavailable"
                    : `${fmt(vulnCell!.composite_heat_vulnerability.score)} (${vulnCell!.composite_heat_vulnerability.label})`}
              </dd>
              <dt className="text-slate-500">CMIP6 Heat Hazard</dt>
              <dd className="text-right font-mono text-slate-200">
                {vulnGridCell
                  ? fmt(vulnGridCell.heat_hazard_score)
                  : vulnCell!.heat_hazard_index.unavailable
                    ? "Unavailable"
                    : fmt(vulnCell!.heat_hazard_index.score)}
              </dd>
              <dt className="text-slate-500">Heat Sensitivity</dt>
              <dd className="text-right font-mono text-slate-200">
                {vulnGridCell
                  ? fmt(vulnGridCell.heat_sensitivity_score)
                  : vulnCell!.heat_sensitivity_proxy_index.unavailable
                    ? "Unavailable"
                    : fmt(vulnCell!.heat_sensitivity_proxy_index.score)}
              </dd>
              <dt className="text-slate-500">Green Cooling</dt>
              <dd className="text-right font-mono text-slate-200">
                {vulnGridCell
                  ? fmt(vulnGridCell.green_cooling_score)
                  : vulnCell!.green_cooling_capacity_index.unavailable
                    ? "Unavailable"
                    : fmt(vulnCell!.green_cooling_capacity_index.score)}
              </dd>
              <dt className="text-slate-500">Population Exposure</dt>
              <dd className="text-right font-mono text-slate-200">
                {vulnGridCell
                  ? fmt(vulnGridCell.population_exposure_score)
                  : vulnCell!.population_exposure_index.unavailable
                    ? "Unavailable"
                    : fmt(vulnCell!.population_exposure_index.score)}
              </dd>
            </dl>
            {vulnGridCell && vulnGridCell.omitted_composite_dimensions.length > 0 ? (
              <p className="mt-1.5 text-[10px] leading-4 text-slate-500">
                Composite weights renormalized without:{" "}
                {vulnGridCell.omitted_composite_dimensions.join(", ")}.
              </p>
            ) : null}
          </section>
        ) : null}

        {/* 4b. Street & Amenity Access (Precomputed Walking-Network Shortest Path) */}
        {accessibilityCell ? (
          <section className="py-3.5">
            <div className="flex items-baseline justify-between gap-2">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                Street & Amenity Access
              </h3>
              <span
                className={`rounded border px-1.5 py-0.5 font-mono text-[10px] ${
                  accessibilityCell.score_completeness === "partial"
                    ? "border-amber-500/40 bg-amber-950/40 text-amber-300"
                    : accessibilityCell.status === "ok"
                      ? "border-cyan-500/30 bg-cyan-950/30 text-cyan-200"
                      : "border-slate-700 bg-slate-900 text-slate-400"
                }`}
              >
                {accessibilityCell.score_completeness === "partial"
                  ? "Partial (2/3)"
                  : accessibilityCell.status === "ok"
                    ? "Walking Network"
                    : accessibilityCell.status.replace(/_/g, " ")}
              </span>
            </div>
            <dl className="mt-2.5 grid grid-cols-2 gap-x-4 gap-y-1.5 text-xs tabular-nums">
              <dt className="text-slate-500">Accessibility Score</dt>
              <dd className="text-right font-mono text-slate-100">
                {accessibilityCell.status === "ok"
                  ? fmt(accessibilityCell.network_accessibility_score, " / 100")
                  : "Unavailable"}
              </dd>
              <dt className="text-slate-500">Street Connectivity</dt>
              <dd className="text-right font-mono text-slate-200">
                {fmt(accessibilityCell.network_connectivity_score, " / 100")}
              </dd>
              <dt className="text-slate-500">Nearest Park / Recreation (Walk)</dt>
              <dd className="text-right font-mono text-slate-200">
                {accessibilityCell.park_available
                  ? formatWalkDistanceMeters(accessibilityCell.nearest_park_walk_m)
                  : "Unreachable"}
              </dd>
              <dt className="text-slate-500">Nearest Hospital (Walk)</dt>
              <dd className="text-right font-mono text-slate-200">
                {accessibilityCell.hospital_available
                  ? formatWalkDistanceMeters(
                      accessibilityCell.nearest_hospital_walk_m,
                    )
                  : "Unreachable"}
              </dd>
            </dl>
            {accessibilityCell.score_completeness === "partial" ? (
              <p className="mt-1.5 text-[10px] leading-4 text-amber-300/90">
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
                . Weights renormalized over available components.
              </p>
            ) : null}
            <p className="mt-2 text-[10px] leading-4 text-slate-500">
              Walking-network shortest-path distances (not straight-line) from{" "}
              {accessibilityResponse?.generated_at_utc
                ? `OSM snapshot ${accessibilityResponse.generated_at_utc.slice(0, 10)}`
                : "2026 OSM snapshot"}
              . Proximity does not measure healthcare affordability, capacity, or park quality.
            </p>
          </section>
        ) : null}

        </div>

        {/* Advisor Tab Panel (mounted on first open and kept alive across tab switches) */}
        <div
          role="tabpanel"
          className={activeTab === "advisor" ? "py-3.5" : "hidden"}
        >
          {advisorMounted ? (
            <ClimateAdvisorPanel
              title="Cell Intelligence"
              variant="compact"
              context={advisorContext}
              placeholder="Ask about this H3 cell's heat, AQI, or scenario..."
            />
          ) : null}
        </div>
      </div>

      {/* Footer CTA to full Neighbourhood Intelligence dossier */}
      <div className="border-t border-slate-800 px-4 py-3">
        <Link
          href={`/neighbourhood?cell=${encodeURIComponent(cellId)}`}
          className="flex w-full items-center justify-center gap-1.5 rounded bg-slate-100 px-3 py-2 text-xs font-semibold text-slate-950 transition-colors hover:bg-white"
        >
          Open Full Cell Dossier
          <ArrowUpRight size={14} />
        </Link>
      </div>
    </aside>
  );
}
