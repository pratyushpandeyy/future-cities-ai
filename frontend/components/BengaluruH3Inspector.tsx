"use client";

import { useState } from "react";
import { Home, Info, Layers, ThermometerSun, X } from "lucide-react";
import type {
  UrbanCellVulnerabilityPackage,
  UrbanH3LayerKey,
  UrbanIntelligenceCellPackage,
  UrbanIntelligenceResponse,
  UrbanVulnerabilityComponentIndex,
  UrbanVulnerabilityResponse,
  UrbanWeatherCellNowcast,
  UrbanWeatherResponse,
} from "@/lib/api/mockClient";
import {
  indexLstPredictionsByH3,
  isLstCellAvailable,
  type LiveEnvironmentCurrentResponse,
  type UrbanLstModelsMetadataResponse,
  type UrbanLstPredictionResponse,
} from "@/lib/api";

export const H3_LAYER_META: Record<
  UrbanH3LayerKey,
  {
    label: string;
    shortLabel: string;
    directionality: "vulnerability" | "resilience";
    nativeResolution: string;
    sourceLabel: string;
    unit: string;
  }
> = {
  adaptation_priority: {
    label: "Adaptation Priority Index (API)",
    shortLabel: "Priority",
    directionality: "vulnerability",
    nativeResolution: "GBA 369-ward H3 r8 aggregate + ~4.5 km CMIP6",
    sourceLabel: "GBA Adaptation Prioritisation Engine",
    unit: "0–100 priority index",
  },
  composite_heat_vulnerability: {
    label: "Composite Thermal Vulnerability",
    shortLabel: "Thermal Vulnerability",
    directionality: "vulnerability",
    nativeResolution: "Multi-resolution join (10m–2.5 arc-min)",
    sourceLabel: "IPCC Hazard × Sensitivity × Adaptive Capacity",
    unit: "0–100 index",
  },
  predicted_lst_anomaly: {
    label: "Predicted Surface Heat Anomaly (ΔLST Track B)",
    shortLabel: "Predicted ΔLST (Track B)",
    directionality: "vulnerability",
    nativeResolution: "~100m Landsat TIRS (30m delivered) → H3 r8",
    sourceLabel: "Frozen CatBoost Track B Static v1 (13 features)",
    unit: "°C daytime ΔLST (not air temp)",
  },
  viirs_day_lst: {
    label: "VIIRS Daytime LST (2021–2025)",
    shortLabel: "VIIRS Day LST",
    directionality: "vulnerability",
    nativeResolution: "~926.6 m native Sinusoidal grid (VNP21A2.002)",
    sourceLabel: "NASA Suomi-NPP VIIRS 8-Day TES (~1:30 PM LST)",
    unit: "°C observed daytime LST (not air temp)",
  },
  viirs_night_lst: {
    label: "VIIRS Nighttime LST (2021–2025)",
    shortLabel: "VIIRS Night LST",
    directionality: "vulnerability",
    nativeResolution: "~926.6 m native Sinusoidal grid (VNP21A2.002)",
    sourceLabel: "NASA Suomi-NPP VIIRS 8-Day TES (~1:30 AM LST)",
    unit: "°C observed nighttime LST (not air temp)",
  },
  viirs_day_night_diff: {
    label: "VIIRS Day–Night LST Diff (2021–2025)",
    shortLabel: "VIIRS Day−Night",
    directionality: "vulnerability",
    nativeResolution: "~926.6 m native Sinusoidal grid (VNP21A2.002)",
    sourceLabel: "NASA VIIRS Day minus Night LST contrast",
    unit: "°C diurnal LST contrast",
  },
  heat_sensitivity_proxy: {
    label: "Surface Heat Sensitivity Proxy",
    shortLabel: "Heat Sensitivity (10m)",
    directionality: "vulnerability",
    nativeResolution: "10m native (ESA WorldCover 2021)",
    sourceLabel: "ESA WorldCover v200 (7-point H3 sample)",
    unit: "0–100 proxy",
  },
  green_cooling_capacity: {
    label: "Green & Blue Cooling Capacity",
    shortLabel: "Green Cooling (10m)",
    directionality: "resilience",
    nativeResolution: "10m WorldCover + OSM Parks",
    sourceLabel: "ESA WorldCover 2021 + OSMnx POIs",
    unit: "0–100 capacity",
  },
  heat_hazard: {
    label: "Future Macro-Climate Heat Hazard",
    shortLabel: "Macro Heat Hazard (2.5m)",
    directionality: "vulnerability",
    nativeResolution: "2.5 arc-minutes (~4.5 km)",
    sourceLabel: "WorldClim v2.1 CMIP6",
    unit: "0–100 hazard",
  },
  network_accessibility: {
    label: "Street & Amenity Accessibility",
    shortLabel: "Street & Hospital Access",
    directionality: "resilience",
    nativeResolution: "Vector street network + geodesic POIs",
    sourceLabel: "OpenStreetMap / OSMnx (persisted GraphML)",
    unit: "0–100 access",
  },
  park_accessibility: {
    label: "Park Accessibility (Walk)",
    shortLabel: "Park Access (H3 r8)",
    directionality: "resilience",
    nativeResolution: "OSM walking graph → H3 r8",
    sourceLabel: "Offline 2026 OSM Parks & Walking Graph",
    unit: "0–100 proximity (2 km cap)",
  },
  healthcare_accessibility: {
    label: "Healthcare Accessibility (Walk)",
    shortLabel: "Hospital Access (H3 r8)",
    directionality: "resilience",
    nativeResolution: "OSM walking graph → H3 r8",
    sourceLabel: "Offline 2026 OSM Hospitals & Walking Graph",
    unit: "0–100 proximity (5 km cap)",
  },
  street_connectivity: {
    label: "Street Connectivity",
    shortLabel: "Street Connectivity (H3 r8)",
    directionality: "resilience",
    nativeResolution: "OSM pedestrian graph → H3 r8",
    sourceLabel: "Offline 2026 OSM Pedestrian Graph",
    unit: "0–100 connectivity",
  },
  population_exposure: {
    label: "Baseline Population Exposure (2020)",
    shortLabel: "Population Exposure (2020)",
    directionality: "vulnerability",
    nativeResolution: "~100m native (WorldPop 2020)",
    sourceLabel: "WorldPop 2020 UN-adjusted count zonal sum",
    unit: "0–100 exposure",
  },
  live_rain_nowcast: {
    label: "Live Hyper-Local Rain Nowcast (Current)",
    shortLabel: "Live Rain Nowcast",
    directionality: "vulnerability",
    nativeResolution: "Live 15-min multi-point nowcast (Open-Meteo)",
    sourceLabel: "Open-Meteo Live Precipitation & Showers",
    unit: "0–100 rain intensity",
  },
  live_temperature_nowcast: {
    label: "Live Air Temperature Nowcast (Current)",
    shortLabel: "Live Temp Nowcast",
    directionality: "vulnerability",
    nativeResolution: "Live 15-min multi-point nowcast (Open-Meteo)",
    sourceLabel: "Open-Meteo Live 2m Temperature",
    unit: "0–100 thermal intensity",
  },
};

interface BengaluruH3InspectorProps {
  enabled: boolean;
  onToggleEnabled: () => void;
  activeLayer: UrbanH3LayerKey;
  onSelectLayer: (layer: UrbanH3LayerKey) => void;
  h3Resolution: number;
  onSelectResolution: (resolution: number) => void;
  loading: boolean;
  vulnerabilityResponse: UrbanVulnerabilityResponse | null;
  intelligenceResponse: UrbanIntelligenceResponse | null;
  weatherResponse?: UrbanWeatherResponse | null;
  lstResponse?: UrbanLstPredictionResponse | null;
  lstModelsMetadata?: UrbanLstModelsMetadataResponse | null;
  lstLoading?: boolean;
  lstError?: string | null;
  liveEnvResponse?: LiveEnvironmentCurrentResponse | null;
  liveEnvLoading?: boolean;
  liveEnvError?: string | null;
  selectedCellId: string | null;
  onSelectCellId: (cellId: string | null) => void;
}

function formatMetric(value: number | string | null | undefined, suffix = ""): string {
  if (value === null || value === undefined) {
    return "Unavailable";
  }
  if (typeof value === "number") {
    return `${Number.isInteger(value) ? value : value.toFixed(2)}${suffix}`;
  }
  return `${value}${suffix}`;
}

function ComponentBadge({
  item,
}: {
  item: UrbanVulnerabilityComponentIndex;
}) {
  const unavailable = Boolean(item.unavailable || item.score === null || item.score === undefined);
  const badgeColor = unavailable
    ? "border-slate-400/25 bg-slate-500/15 text-slate-300"
    : item.directionality === "higher_is_more_resilient"
      ? (item.score ?? 0) >= 55
        ? "border-emerald-300/35 bg-emerald-400/15 text-emerald-100"
        : "border-amber-300/35 bg-amber-400/15 text-amber-100"
      : (item.score ?? 0) >= 65
        ? "border-rose-300/40 bg-rose-500/20 text-rose-100"
        : (item.score ?? 0) >= 45
          ? "border-amber-300/35 bg-amber-400/15 text-amber-100"
          : "border-cyan-300/35 bg-cyan-400/15 text-cyan-100";

  return (
    <div className="rounded-lg border border-white/10 bg-white/[0.035] p-2.5">
      <div className="flex items-start justify-between gap-2">
        <div>
          <p className="text-[11px] uppercase tracking-[0.16em] text-white/45">
            {item.ipcc_dimension.replace(/_/g, " ")}
            {item.is_proxy ? " • proxy" : ""}
          </p>
          <p className="mt-0.5 text-xs font-medium text-white/90">{item.title}</p>
        </div>
        <span
          className={`shrink-0 rounded-full border px-2 py-0.5 text-[11px] font-semibold ${badgeColor}`}
        >
          {unavailable ? "Unavailable" : `${item.score?.toFixed(1)} (${item.label})`}
        </span>
      </div>
      {item.native_spatial_resolution ? (
        <p className="mt-1.5 text-[11px] text-cyan-100/55">
          Native res: {item.native_spatial_resolution}
          {item.reference_period_or_year ? ` • Ref: ${item.reference_period_or_year}` : ""}
        </p>
      ) : null}
      {item.caveats[0] ? (
        <p className="mt-1 text-[11px] leading-4 text-white/45">{item.caveats[0]}</p>
      ) : null}
    </div>
  );
}

export default function BengaluruH3Inspector({
  enabled,
  onToggleEnabled,
  activeLayer,
  onSelectLayer,
  h3Resolution,
  onSelectResolution,
  loading,
  vulnerabilityResponse,
  intelligenceResponse,
  weatherResponse = null,
  lstResponse = null,
  lstModelsMetadata = null,
  lstLoading = false,
  lstError = null,
  liveEnvResponse = null,
  liveEnvLoading = false,
  liveEnvError = null,
  selectedCellId,
  onSelectCellId,
}: BengaluruH3InspectorProps) {
  const [selectedArchetypeKey, setSelectedArchetypeKey] = useState<string>(
    "top_floor_uninsulated_rcc",
  );
  const layerMeta = H3_LAYER_META[activeLayer];

  const selectedVulnCell: UrbanCellVulnerabilityPackage | null =
    vulnerabilityResponse?.cells.find((c) => c.h3_cell_id === selectedCellId) ??
    null;
  const selectedIntelCell: UrbanIntelligenceCellPackage | null =
    intelligenceResponse?.cells.find((c) => c.h3_cell_id === selectedCellId) ??
    null;
  const selectedWeatherCell: UrbanWeatherCellNowcast | null =
    weatherResponse?.cells.find((c) => c.h3_cell_id === selectedCellId) ?? null;
  const lstById = indexLstPredictionsByH3(lstResponse);
  const selectedLstCell = selectedCellId ? (lstById.get(selectedCellId) ?? null) : null;

  return (
    <>
      {/* Bottom-left H3 Pilot Control & Legend Dock */}
      <div className="pointer-events-auto absolute bottom-5 left-5 z-30 w-[min(430px,calc(100%-2.5rem))] rounded-lg border border-cyan-200/20 bg-slate-950/88 p-3.5 text-white shadow-[0_22px_70px_rgba(0,0,0,0.65)] backdrop-blur-2xl">
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <span className="rounded-md border border-cyan-300/30 bg-cyan-400/15 p-1.5 text-cyan-200">
              <Layers size={15} />
            </span>
            <div>
              <p className="text-[10px] font-semibold uppercase tracking-[0.22em] text-cyan-200/75">
                Bengaluru High-Resolution H3 Pilot
              </p>
              <p className="text-xs font-medium text-white/90">
                {vulnerabilityResponse
                  ? `${vulnerabilityResponse.cell_count} H3 cells • ${
                      vulnerabilityResponse.resolved_climate_period ?? "2041-2060"
                    } (${vulnerabilityResponse.scenario?.toUpperCase() ?? "SSP245"})`
                  : loading
                    ? "Loading Bengaluru H3 intelligence..."
                    : "Neighborhood H3 Analytical Grid"}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-1.5">
            {([6, 7] as const).map((res) => (
              <button
                key={res}
                type="button"
                onClick={() => onSelectResolution(res)}
                className={`rounded border px-2 py-1 text-[11px] font-medium transition ${
                  h3Resolution === res
                    ? "border-cyan-200/45 bg-cyan-300/20 text-cyan-50"
                    : "border-white/10 bg-white/[0.04] text-white/50 hover:text-white"
                }`}
                title={`Switch H3 grid to resolution ${res}`}
              >
                H3 r{res}
              </button>
            ))}
            <button
              type="button"
              onClick={onToggleEnabled}
              className={`rounded-full border px-2.5 py-1 text-[11px] font-semibold uppercase tracking-[0.14em] transition ${
                enabled
                  ? "border-cyan-200/50 bg-cyan-300/20 text-cyan-50"
                  : "border-white/15 bg-white/[0.05] text-white/50 hover:text-white"
              }`}
            >
              {enabled ? "H3 On" : "H3 Off"}
            </button>
          </div>
        </div>

        {enabled ? (
          <>
            <div className="mt-3 grid grid-cols-2 gap-1.5 sm:grid-cols-3">
              {(Object.keys(H3_LAYER_META) as UrbanH3LayerKey[]).map((key) => {
                const meta = H3_LAYER_META[key];
                const isActive = key === activeLayer;
                return (
                  <button
                    key={key}
                    type="button"
                    onClick={() => onSelectLayer(key)}
                    className={`rounded border px-2 py-1.5 text-left text-[11px] leading-tight transition ${
                      isActive
                        ? "border-cyan-200/50 bg-cyan-300/20 font-medium text-white"
                        : "border-white/10 bg-white/[0.03] text-white/55 hover:border-white/20 hover:text-white/85"
                    }`}
                  >
                    {meta.shortLabel}
                  </button>
                );
              })}
            </div>

            {/* Legend & Resolution Honesty Bar */}
            <div className="mt-3 rounded border border-white/10 bg-black/40 p-2.5 text-[11px]">
              <div className="flex items-center justify-between gap-2 text-white/80">
                <span className="font-medium">{layerMeta.label}</span>
                <span className="text-white/50">{layerMeta.unit}</span>
              </div>

              <div className="mt-2 flex items-center gap-2">
                <span className="text-[10px] text-white/50">
                  {activeLayer === "predicted_lst_anomaly"
                    ? "Cooler (-5°C)"
                    : layerMeta.directionality === "resilience"
                      ? "Weak (0)"
                      : "Low (0)"}
                </span>
                <div
                  className={`h-2 flex-1 rounded-full ${
                    layerMeta.directionality === "resilience"
                      ? "bg-gradient-to-r from-rose-500/80 via-amber-300/80 to-emerald-400/90"
                      : "bg-gradient-to-r from-sky-400/75 via-amber-300/85 to-rose-600/90"
                  }`}
                />
                <span className="text-[10px] text-white/50">
                  {activeLayer === "predicted_lst_anomaly"
                    ? "Hotter (+5°C)"
                    : layerMeta.directionality === "resilience"
                      ? "Strong (100)"
                      : "High (100)"}
                </span>
                <span className="ml-1 inline-flex items-center gap-1 rounded border border-slate-400/30 bg-slate-500/25 px-1.5 py-0.5 text-[10px] text-slate-200">
                  <span className="h-2 w-2 rounded-full bg-slate-400/60" />
                  Unavailable
                </span>
              </div>

              {activeLayer === "predicted_lst_anomaly" ? (
                <div className="mt-2 rounded border border-orange-300/25 bg-orange-500/10 px-2 py-1.5 text-[10px] leading-4 text-orange-100/90">
                  {h3Resolution !== 8 ? (
                    <p>
                      Frozen Track B LST predictions are defined at H3 r8 (
                      {lstModelsMetadata?.eligible_terrestrial_cells ?? 4702} eligible terrestrial cells).
                      Switch to H3 r8 to display cell-level ΔLST predictions.
                    </p>
                  ) : lstLoading ? (
                    <p>Loading frozen Bengaluru Track B ΔLST predictions...</p>
                  ) : lstError ? (
                    <p className="text-rose-200">LST service unavailable: {lstError}</p>
                  ) : lstResponse ? (
                    <p>
                      {lstResponse.model_track} ({lstResponse.model_version}) •{" "}
                      {lstResponse.valid_predictions} valid / {lstResponse.unavailable_cells} unavailable cells.
                      Daytime surface temperature anomaly (ΔLST), not 2m air temperature.
                    </p>
                  ) : (
                    <p>Track B ΔLST predictions unavailable.</p>
                  )}
                </div>
              ) : null}

              <div className="mt-2 flex flex-wrap items-center justify-between gap-1 text-[10px] text-cyan-100/65">
                <span>Display grid: H3 r{h3Resolution}</span>
                <span>•</span>
                <span>Native: {layerMeta.nativeResolution}</span>
              </div>
              {weatherResponse?.summary?.spatial_rain_divergence_note ? (
                <p className="mt-1.5 rounded border border-sky-300/20 bg-sky-400/10 px-2 py-1 text-[10px] text-sky-100/90">
                  Live Nowcast: {weatherResponse.summary.spatial_rain_divergence_note}
                </p>
              ) : null}
              <p className="mt-1 text-[10px] text-white/45">
                Click any H3 hexagon on the map to inspect its raw measurements, formulas, and provenance.
              </p>
            </div>
          </>
        ) : null}
      </div>

      {/* Selected H3 Cell Inspector Floating Drawer */}
      {enabled && selectedVulnCell ? (
        <div className="pointer-events-auto absolute right-4 top-36 z-40 max-h-[calc(100%-10rem)] w-[min(390px,calc(100%-2rem))] overflow-y-auto rounded-lg border border-cyan-200/25 bg-slate-950/92 p-4 text-white shadow-[0_26px_90px_rgba(0,0,0,0.75)] backdrop-blur-2xl">
          <div className="flex items-start justify-between gap-3">
            <div>
              <p className="text-[10px] font-semibold uppercase tracking-[0.22em] text-cyan-200/75">
                H3 Cell Evidence Inspector
              </p>
              <h3 className="mt-0.5 font-mono text-sm font-semibold text-white">
                {selectedVulnCell.h3_cell_id}
              </h3>
              <p className="mt-0.5 text-[11px] text-white/55">
                Centroid: {selectedVulnCell.centroid_latitude.toFixed(4)}°N,{" "}
                {selectedVulnCell.centroid_longitude.toFixed(4)}°E • H3 r
                {selectedVulnCell.resolution}
              </p>
            </div>
            <button
              type="button"
              onClick={() => onSelectCellId(null)}
              className="rounded-full border border-white/10 bg-white/[0.05] p-1.5 text-white/60 transition hover:text-white"
              aria-label="Close H3 cell inspector"
            >
              <X size={14} />
            </button>
          </div>

          {/* Composite Score & Completeness Banner */}
          <div className="mt-3 rounded-lg border border-cyan-200/20 bg-cyan-400/10 p-3">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-medium text-cyan-50">
                Composite Thermal Vulnerability
              </span>
              <span className="rounded-full border border-cyan-200/35 bg-black/40 px-2.5 py-0.5 text-xs font-semibold text-white">
                {selectedVulnCell.composite_heat_vulnerability.unavailable ||
                selectedVulnCell.composite_heat_vulnerability.score === null ||
                selectedVulnCell.composite_heat_vulnerability.score === undefined
                  ? "Unavailable"
                  : `${selectedVulnCell.composite_heat_vulnerability.score.toFixed(1)} / 100 (${selectedVulnCell.composite_heat_vulnerability.label})`}
              </span>
            </div>
            <p className="mt-1.5 text-[11px] leading-4 text-cyan-50/75">
              Completeness: {selectedVulnCell.completeness.available_layer_count}/
              {selectedVulnCell.completeness.total_layer_count} layers active • Confidence:{" "}
              {selectedVulnCell.composite_heat_vulnerability.confidence}
            </p>
            {selectedVulnCell.composite_heat_vulnerability.omitted_dimensions.length > 0 ? (
              <p className="mt-1 text-[11px] text-amber-200/85">
                Omitted unavailable:{" "}
                {selectedVulnCell.composite_heat_vulnerability.omitted_dimensions.join(", ")}{" "}
                (weights renormalized)
              </p>
            ) : null}
          </div>

          {/* Frozen Bengaluru Track B Surface Temperature Anomaly (ΔLST) */}
          <div className="mt-3 rounded-lg border border-orange-300/25 bg-orange-500/[0.08] p-3">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[11px] font-semibold uppercase tracking-[0.16em] text-orange-100/90">
                Predicted Surface ΔLST (Track B)
              </span>
              <span className="rounded-full border border-orange-200/35 bg-black/40 px-2 py-0.5 text-[11px] font-semibold text-orange-100">
                {h3Resolution !== 8
                  ? "H3 r8 only"
                  : lstLoading
                    ? "Loading..."
                    : isLstCellAvailable(selectedLstCell)
                      ? `${(selectedLstCell!.predicted_delta_lst_c ?? 0) >= 0 ? "+" : ""}${selectedLstCell!.predicted_delta_lst_c!.toFixed(2)} °C`
                      : "Unavailable"}
              </span>
            </div>
            {lstError ? (
              <p className="mt-1.5 text-[11px] text-rose-200/90">
                LST backend error: {lstError}
              </p>
            ) : h3Resolution !== 8 ? (
              <p className="mt-1.5 text-[11px] text-white/60">
                Switch to H3 r8 to inspect frozen Track B daytime Landsat ΔLST predictions.
              </p>
            ) : selectedLstCell ? (
              <div className="mt-1.5 space-y-1 text-[11px] text-white/75">
                <p>
                  Model: <span className="font-mono text-white/90">{selectedLstCell.model_track}</span>{" "}
                  ({selectedLstCell.model_version}) • Status: {selectedLstCell.status}
                </p>
                {selectedLstCell.dominant_land_cover ? (
                  <p>Dominant land cover: {selectedLstCell.dominant_land_cover}</p>
                ) : null}
                {selectedLstCell.fallback_reason ? (
                  <p className="text-amber-200/85">Note: {selectedLstCell.fallback_reason}</p>
                ) : null}
                {lstResponse?.prediction_timestamp_utc ? (
                  <p className="text-[10px] text-white/50">
                    Computed: {lstResponse.prediction_timestamp_utc}
                  </p>
                ) : null}
                <p className="text-[10px] leading-4 text-orange-100/65">
                  Scene-relative daytime Landsat surface temperature anomaly (~10:30 AM local solar time,
                  ~100m native TIRS). Not 2m air temperature, UTCI, or a causal intervention estimate.
                </p>
              </div>
            ) : (
              <p className="mt-1.5 text-[11px] text-white/55">
                This H3 cell is excluded or unavailable in the Bengaluru terrestrial static feature store.
              </p>
            )}
          </div>

          {/* Live Weather & Air Quality (Open-Meteo Gridded Backend Service) */}
          <div className="mt-3 rounded-lg border border-sky-300/25 bg-sky-500/[0.08] p-3">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[11px] font-semibold uppercase tracking-[0.16em] text-sky-100/90">
                Live Weather & Air Quality
              </span>
              <span className="rounded-full border border-sky-200/30 bg-black/40 px-2 py-0.5 text-[10px] font-medium uppercase text-sky-100">
                {liveEnvLoading
                  ? "Loading..."
                  : liveEnvError
                    ? "Error"
                    : liveEnvResponse?.freshness.overall_status ?? "Unavailable"}
              </span>
            </div>
            {liveEnvError ? (
              <p className="mt-1.5 text-[11px] text-rose-200/90">
                Live environment service unavailable: {liveEnvError}
              </p>
            ) : liveEnvResponse ? (
              <div className="mt-2 space-y-2 text-[11px]">
                <div className="grid grid-cols-3 gap-1.5 text-center">
                  <div className="rounded border border-white/10 bg-black/30 px-1.5 py-1">
                    <p className="text-[10px] text-white/50">2m Air Temp</p>
                    <p className="mt-0.5 font-semibold text-white">
                      {formatMetric(liveEnvResponse.weather.temperature_2m_c, " °C")}
                    </p>
                  </div>
                  <div className="rounded border border-white/10 bg-black/30 px-1.5 py-1">
                    <p className="text-[10px] text-white/50">Feels Like</p>
                    <p className="mt-0.5 font-semibold text-white">
                      {formatMetric(liveEnvResponse.weather.apparent_temperature_c, " °C")}
                    </p>
                  </div>
                  <div className="rounded border border-white/10 bg-black/30 px-1.5 py-1">
                    <p className="text-[10px] text-white/50">Humidity</p>
                    <p className="mt-0.5 font-semibold text-white">
                      {formatMetric(liveEnvResponse.weather.relative_humidity_pct, "%")}
                    </p>
                  </div>
                </div>
                <div className="grid grid-cols-3 gap-1.5 text-center">
                  <div className="rounded border border-white/10 bg-black/30 px-1.5 py-1">
                    <p className="text-[10px] text-white/50">US AQI</p>
                    <p className="mt-0.5 font-semibold text-white">
                      {formatMetric(liveEnvResponse.air_quality.us_aqi)}
                    </p>
                  </div>
                  <div className="rounded border border-white/10 bg-black/30 px-1.5 py-1">
                    <p className="text-[10px] text-white/50">EU AQI</p>
                    <p className="mt-0.5 font-semibold text-white">
                      {formatMetric(liveEnvResponse.air_quality.european_aqi)}
                    </p>
                  </div>
                  <div className="rounded border border-white/10 bg-black/30 px-1.5 py-1">
                    <p className="text-[10px] text-white/50">PM2.5</p>
                    <p className="mt-0.5 font-semibold text-white">
                      {formatMetric(liveEnvResponse.air_quality.pm2_5_ug_m3, " µg/m³")}
                    </p>
                  </div>
                </div>
                <p className="text-[10px] leading-4 text-sky-100/65">
                  Source: {liveEnvResponse.weather.provider} & {liveEnvResponse.air_quality.provider}
                  {liveEnvResponse.weather.observation_time_utc
                    ? ` • Observed: ${liveEnvResponse.weather.observation_time_utc}`
                    : ""}
                  {` • Retrieved: ${liveEnvResponse.freshness.retrieved_at_utc}`}
                  {liveEnvResponse.freshness.cache_hit
                    ? ` (cached ${Math.round(liveEnvResponse.freshness.cache_age_seconds)}s ago)`
                    : ""}
                </p>
                {(liveEnvResponse.weather.error || liveEnvResponse.air_quality.error) ? (
                  <p className="text-[10px] text-amber-200/85">
                    Partial reading:{" "}
                    {[liveEnvResponse.weather.error, liveEnvResponse.air_quality.error]
                      .filter(Boolean)
                      .join(" | ")}
                  </p>
                ) : null}
                <p className="text-[10px] leading-4 text-white/45">
                  Gridded atmospheric model estimates (~1–11 km weather, ~10–40 km AQ), not in-situ H3 cell sensors.
                </p>
              </div>
            ) : (
              <p className="mt-1.5 text-[11px] text-white/55">
                Live environmental readings unavailable for this location.
              </p>
            )}
          </div>

          {/* Outdoor Biometeorology (UTCI & Wet-Bulb °C) */}
          {selectedVulnCell.biometeorology &&
          !selectedVulnCell.biometeorology.unavailable ? (
            <div className="mt-3 rounded-lg border border-amber-200/20 bg-amber-400/[0.08] p-3">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-[0.16em] text-amber-200/85">
                  <ThermometerSun size={13} />
                  Outdoor Biometeorology (UTCI)
                </div>
                <span className="rounded-full border border-amber-200/35 bg-black/40 px-2 py-0.5 text-[11px] font-semibold text-amber-100">
                  {formatMetric(
                    selectedVulnCell.biometeorology.utci_cell_effective_c,
                    " °C",
                  )}
                </span>
              </div>
              <p className="mt-1 text-[11px] font-medium text-white/90">
                {selectedVulnCell.biometeorology.utci_stress_category}
              </p>
              <div className="mt-2 grid grid-cols-3 gap-1.5 text-center text-[11px]">
                <div className="rounded border border-rose-300/20 bg-rose-500/10 px-1.5 py-1">
                  <p className="text-[10px] text-rose-100/70">Sun Canyon UTCI</p>
                  <p className="mt-0.5 font-semibold text-rose-100">
                    {formatMetric(
                      selectedVulnCell.biometeorology.utci_unshaded_c,
                      "°C",
                    )}
                  </p>
                </div>
                <div className="rounded border border-emerald-300/20 bg-emerald-500/10 px-1.5 py-1">
                  <p className="text-[10px] text-emerald-100/70">Tree-Shaded UTCI</p>
                  <p className="mt-0.5 font-semibold text-emerald-100">
                    {formatMetric(
                      selectedVulnCell.biometeorology.utci_tree_shaded_c,
                      "°C",
                    )}
                  </p>
                </div>
                <div className="rounded border border-cyan-300/20 bg-cyan-500/10 px-1.5 py-1">
                  <p className="text-[10px] text-cyan-100/70">Wet-Bulb (Tw)</p>
                  <p className="mt-0.5 font-semibold text-cyan-100">
                    {formatMetric(
                      selectedVulnCell.biometeorology.wet_bulb_temperature_c,
                      "°C",
                    )}
                  </p>
                </div>
              </div>
              <p className="mt-1.5 text-[10px] leading-4 text-white/55">
                Canopy shade saves{" "}
                <span className="font-semibold text-emerald-200">
                  -{formatMetric(
                    selectedVulnCell.biometeorology.canopy_cooling_delta_utci_c,
                    "°C",
                  )}{" "}
                  UTCI
                </span>{" "}
                • Nocturnal UHI:{" "}
                <span className="font-semibold text-amber-200">
                  +{formatMetric(
                    selectedVulnCell.biometeorology.nocturnal_uhi_increment_c,
                    "°C",
                  )}
                </span>{" "}
                (RH {selectedVulnCell.biometeorology.assumed_relative_humidity_pct}
                %)
              </p>
            </div>
          ) : null}

          {/* "Living Room" Indoor Overheating & Cool-Roof Simulator */}
          {selectedVulnCell.living_room_simulation &&
          !selectedVulnCell.living_room_simulation.unavailable ? (
            <div className="mt-3 rounded-lg border border-cyan-200/20 bg-slate-900/80 p-3">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-[0.16em] text-cyan-200/85">
                  <Home size={13} />
                  Living-Room Overheating Simulator
                </div>
                <span className="rounded border border-emerald-300/30 bg-emerald-400/15 px-1.5 py-0.5 text-[10px] font-medium text-emerald-100">
                  Cool Roof: -
                  {formatMetric(
                    selectedVulnCell.living_room_simulation.cool_roof_savings_c,
                    "°C",
                  )}
                </span>
              </div>

              <div className="mt-2 grid grid-cols-2 gap-1">
                {[
                  {
                    key: "top_floor_uninsulated_rcc",
                    short: "Top-Floor RCC Flat",
                  },
                  {
                    key: "metal_sheet_informal_roof",
                    short: "Metal / Tin Roof",
                  },
                  {
                    key: "shaded_middle_floor_masonry",
                    short: "Middle-Floor Shaded",
                  },
                  {
                    key: "bcarp_cool_roof_retrofit",
                    short: "BCARP Cool Roof",
                  },
                ].map((tab) => {
                  const active = selectedArchetypeKey === tab.key;
                  return (
                    <button
                      key={tab.key}
                      type="button"
                      onClick={() => setSelectedArchetypeKey(tab.key)}
                      className={`rounded border px-2 py-1 text-left text-[10px] font-medium transition ${
                        active
                          ? "border-cyan-200/50 bg-cyan-300/20 text-white"
                          : "border-white/10 bg-white/[0.03] text-white/55 hover:text-white/85"
                      }`}
                    >
                      {tab.short}
                    </button>
                  );
                })}
              </div>

              {(() => {
                const arch =
                  selectedVulnCell.living_room_simulation.archetypes[
                    selectedArchetypeKey
                  ] ??
                  selectedVulnCell.living_room_simulation.archetypes[
                    selectedVulnCell.living_room_simulation.default_archetype_key
                  ];
                if (!arch) return null;
                return (
                  <div className="mt-2.5 rounded border border-white/10 bg-black/40 p-2.5 text-[11px]">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-medium text-white/90">
                        {arch.archetype_label}
                      </span>
                      <span className="shrink-0 text-[10px] text-white/45">
                        Albedo α={arch.roof_albedo.toFixed(2)}
                      </span>
                    </div>
                    <div className="mt-2 grid grid-cols-3 gap-1.5 text-center">
                      <div className="rounded border border-white/10 bg-white/[0.03] px-1.5 py-1">
                        <p className="text-[10px] text-white/45">
                          Peak Indoor (No AC)
                        </p>
                        <p className="mt-0.5 font-semibold text-amber-100">
                          {formatMetric(arch.peak_indoor_operative_temp_c, "°C")}
                        </p>
                      </div>
                      <div className="rounded border border-white/10 bg-white/[0.03] px-1.5 py-1">
                        <p className="text-[10px] text-white/45">
                          Night Indoor Temp
                        </p>
                        <p className="mt-0.5 font-semibold text-cyan-100">
                          {formatMetric(arch.nighttime_indoor_temp_c, "°C")}
                        </p>
                      </div>
                      <div className="rounded border border-white/10 bg-white/[0.03] px-1.5 py-1">
                        <p className="text-[10px] text-white/45">
                          Sleep &gt;26°C
                        </p>
                        <p className="mt-0.5 font-semibold text-rose-100">
                          {formatMetric(
                            arch.sleep_disruption_hours_above_26c,
                            " hrs",
                          )}
                        </p>
                      </div>
                    </div>
                    <p className="mt-1.5 text-[10px] text-white/60">
                      Status:{" "}
                      <span className="font-medium text-white/90">
                        {arch.indoor_heat_stress_label}
                      </span>{" "}
                      • Cool roof + street trees save up to{" "}
                      <span className="font-semibold text-emerald-200">
                        -
                        {formatMetric(
                          selectedVulnCell.living_room_simulation
                            .canopy_plus_cool_roof_savings_c,
                          "°C",
                        )}
                      </span>
                    </p>
                  </div>
                );
              })()}
            </div>
          ) : null}

          {/* Weight Sensitivity Regimes */}
          {selectedVulnCell.composite_heat_vulnerability.sensitivity_regimes.length > 0 ? (
            <div className="mt-3 rounded-lg border border-white/10 bg-black/35 p-2.5">
              <div className="flex items-center justify-between text-[11px] text-white/70">
                <span className="font-medium">Weight Sensitivity Analysis</span>
                <span>
                  Spread: ±
                  {(
                    (selectedVulnCell.composite_heat_vulnerability
                      .sensitivity_score_spread ?? 0) / 2
                  ).toFixed(1)}{" "}
                  pts
                </span>
              </div>
              <div className="mt-2 grid grid-cols-3 gap-1.5 text-center text-[11px]">
                {selectedVulnCell.composite_heat_vulnerability.sensitivity_regimes.map(
                  (regime) => (
                    <div
                      key={regime.regime_key}
                      className="rounded border border-white/10 bg-white/[0.03] px-1.5 py-1"
                    >
                      <p className="truncate text-[10px] text-white/45">
                        {regime.regime_key.replace(/_/g, " ")}
                      </p>
                      <p className="mt-0.5 font-semibold text-white/90">
                        {regime.score !== null && regime.score !== undefined
                          ? regime.score.toFixed(1)
                          : "N/A"}
                      </p>
                    </div>
                  ),
                )}
              </div>
            </div>
          ) : null}

          {/* IPCC Component Indices */}
          <div className="mt-3 space-y-2">
            <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-white/45">
              IPCC Component Indices
            </p>
            <ComponentBadge item={selectedVulnCell.heat_hazard_index} />
            <ComponentBadge item={selectedVulnCell.heat_sensitivity_proxy_index} />
            <ComponentBadge item={selectedVulnCell.green_cooling_capacity_index} />
            <ComponentBadge item={selectedVulnCell.network_accessibility_index} />
            <ComponentBadge item={selectedVulnCell.population_exposure_index} />
            <ComponentBadge item={selectedVulnCell.flood_hazard_index} />
          </div>

          {/* Raw Physical Measurements & Provenance */}
          {selectedIntelCell ? (
            <div className="mt-3 rounded-lg border border-white/10 bg-black/35 p-3 text-xs">
              <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-[0.18em] text-white/50">
                <Info size={13} />
                Raw Measurements & Provenance
              </div>
              <div className="mt-2 space-y-1.5 text-[11px]">
                <div className="flex justify-between gap-2">
                  <span className="text-white/50">
                    Future Tmax (WorldClim 2.5m):
                  </span>
                  <span className="font-medium text-white/90">
                    {formatMetric(
                      selectedIntelCell.climate?.future_tmax_c?.value,
                      " °C",
                    )}
                  </span>
                </div>
                <div className="flex justify-between gap-2">
                  <span className="text-white/50">
                    Future Tmin (WorldClim 2.5m):
                  </span>
                  <span className="font-medium text-white/90">
                    {formatMetric(
                      selectedIntelCell.climate?.future_tmin_c?.value,
                      " °C",
                    )}
                  </span>
                </div>
                <div className="flex justify-between gap-2">
                  <span className="text-white/50">
                    Future Precip (WorldClim 2.5m):
                  </span>
                  <span className="font-medium text-white/90">
                    {formatMetric(
                      selectedIntelCell.climate?.future_precipitation_mm?.value,
                      " mm",
                    )}
                  </span>
                </div>
                <div className="flex justify-between gap-2">
                  <span className="text-white/50">
                    Green Cover (ESA WorldCover 10m):
                  </span>
                  <span className="font-medium text-white/90">
                    {typeof selectedIntelCell.environment?.green_cover_fraction
                      ?.value === "number"
                      ? `${Math.round(
                          Number(
                            selectedIntelCell.environment.green_cover_fraction.value,
                          ) * 100,
                        )}%`
                      : "Unavailable"}
                  </span>
                </div>
                <div className="flex justify-between gap-2">
                  <span className="text-white/50">
                    Built-Up (ESA WorldCover 10m):
                  </span>
                  <span className="font-medium text-white/90">
                    {typeof selectedIntelCell.environment?.built_up_fraction
                      ?.value === "number"
                      ? `${Math.round(
                          Number(
                            selectedIntelCell.environment.built_up_fraction.value,
                          ) * 100,
                        )}%`
                      : "Unavailable"}
                  </span>
                </div>
                <div className="flex justify-between gap-2">
                  <span className="text-white/50">Dominant Land Cover:</span>
                  <span className="font-medium text-white/90">
                    {formatMetric(
                      selectedIntelCell.environment?.dominant_land_cover?.value,
                    )}
                  </span>
                </div>
                <div className="flex justify-between gap-2">
                  <span className="text-white/50">OSM Road Density:</span>
                  <span className="font-medium text-white/90">
                    {formatMetric(
                      selectedIntelCell.network?.road_density,
                      " m/km²",
                    )}
                  </span>
                </div>
                <div className="flex justify-between gap-2">
                  <span className="text-white/50">
                    Nearest Hospital ({selectedIntelCell.network?.distance_method ?? "geodesic"}):
                  </span>
                  <span className="font-medium text-white/90">
                    {formatMetric(
                      selectedIntelCell.network?.nearest_hospital_distance_m,
                      " m",
                    )}
                  </span>
                </div>
                <div className="flex justify-between gap-2">
                  <span className="text-white/50">
                    Nearest Park ({selectedIntelCell.network?.distance_method ?? "geodesic"}):
                  </span>
                  <span className="font-medium text-white/90">
                    {formatMetric(
                      selectedIntelCell.network?.nearest_park_distance_m,
                      " m",
                    )}
                  </span>
                </div>
                <div className="flex justify-between gap-2">
                  <span className="text-white/50">
                    WorldPop 2020 Density (~100m):
                  </span>
                  <span className="font-medium text-white/90">
                    {selectedIntelCell.population?.population_density_per_km2
                      ?.unavailable
                      ? "Unavailable (raster not cached)"
                      : formatMetric(
                          selectedIntelCell.population?.population_density_per_km2
                            ?.value,
                          " /km²",
                        )}
                  </span>
                </div>
                {selectedWeatherCell && !selectedWeatherCell.unavailable ? (
                  <>
                    <div className="mt-2 border-t border-white/10 pt-2 text-[10px] font-semibold uppercase tracking-[0.16em] text-sky-200/75">
                      Live Nowcast (Open-Meteo 15-min)
                    </div>
                    <div className="flex justify-between gap-2">
                      <span className="text-white/50">Current Condition:</span>
                      <span className="font-medium text-sky-100">
                        {selectedWeatherCell.weather_label ?? "Clear"}
                      </span>
                    </div>
                    <div className="flex justify-between gap-2">
                      <span className="text-white/50">Live Air Temp (2m):</span>
                      <span className="font-medium text-white/90">
                        {formatMetric(selectedWeatherCell.temperature_2m_c, " °C")}
                      </span>
                    </div>
                    <div className="flex justify-between gap-2">
                      <span className="text-white/50">Live Rain / Showers:</span>
                      <span className="font-medium text-white/90">
                        {formatMetric(selectedWeatherCell.precipitation_mm, " mm")}
                      </span>
                    </div>
                    <div className="flex justify-between gap-2">
                      <span className="text-white/50">Relative Humidity:</span>
                      <span className="font-medium text-white/90">
                        {formatMetric(
                          selectedWeatherCell.relative_humidity_pct,
                          "%",
                        )}
                      </span>
                    </div>
                  </>
                ) : null}
              </div>
            </div>
          ) : null}
        </div>
      ) : null}
    </>
  );
}
