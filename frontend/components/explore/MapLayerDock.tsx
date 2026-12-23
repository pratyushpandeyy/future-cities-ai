"use client";

import { useState } from "react";
import { AlertTriangle, ChevronDown, ChevronUp, Layers, RotateCcw } from "lucide-react";
import type { UrbanH3LayerKey } from "@/lib/api/mockClient";
import {
  DELTA_LST_COLOR_DOMAIN,
  GBA_CORPORATIONS,
  type GbaCorporationName,
  type UrbanLstModelsMetadataResponse,
  type UrbanLstPredictionResponse,
} from "@/lib/api";

type LayerGroupKey = "surface_climate" | "urban_vulnerability" | "infrastructure_access";

interface LayerOption {
  key: UrbanH3LayerKey;
  label: string;
  group: LayerGroupKey;
  nativeResolution: string;
  unit: string;
  note: string;
  dotClass: string;
  rampClass: string;
  lowLabel: string;
  midLabel: string;
  highLabel: string;
}

const LAYER_GROUPS: ReadonlyArray<{ key: LayerGroupKey; title: string }> = [
  { key: "surface_climate", title: "Surface & Climate" },
  { key: "urban_vulnerability", title: "Urban Vulnerability" },
  { key: "infrastructure_access", title: "Infrastructure & Access" },
];

const LAYER_OPTIONS: LayerOption[] = [
  {
    key: "predicted_lst_anomaly",
    label: "Predicted Surface ΔLST (Track B)",
    group: "surface_climate",
    nativeResolution: "~100m Landsat TIRS (30m delivered) → H3 r8",
    unit: "°C scene-relative daytime ΔLST",
    note: "Static CatBoost model (13 features). Daytime surface temperature anomaly (~10:30 AM), not 2m air temperature.",
    dotClass: "bg-amber-400",
    rampClass: "bg-gradient-to-r from-[#0EA5E9] via-[#94A3B8] to-[#B91C1C]",
    lowLabel: `≤ ${DELTA_LST_COLOR_DOMAIN.minC.toFixed(1)} °C`,
    midLabel: "0.0 °C (median)",
    highLabel: `≥ +${DELTA_LST_COLOR_DOMAIN.maxC.toFixed(1)} °C`,
  },
  {
    key: "heat_hazard",
    label: "CMIP6 Macro Heat Hazard",
    group: "surface_climate",
    nativeResolution: "2.5 arc-min (~4.5 km) WorldClim CMIP6",
    unit: "0–100 hazard index",
    note: "Coarse macro-climate projection mapped onto H3 join cells; values repeat across nearby cells.",
    dotClass: "bg-orange-500",
    rampClass: "bg-gradient-to-r from-[#FEF08A] via-[#EA580C] to-[#7F1D1D]",
    lowLabel: "0 (Lower)",
    midLabel: "50",
    highLabel: "100 (Extreme)",
  },
  {
    key: "adaptation_priority",
    label: "Adaptation Priority Index (API)",
    group: "urban_vulnerability",
    nativeResolution: "4-dim GBA ward aggregate (H3 r8 + ~4.5 km CMIP6)",
    unit: "0–100 priority score (Low / Mod / High / Very High)",
    note: "Equal-weight 0.25H + 0.25E + 0.25S + 0.25A (excludes composite vulnerability). Fixed thresholds: ≥70 Very High, 55–70 High, 40–55 Moderate.",
    dotClass: "bg-red-500",
    rampClass: "bg-gradient-to-r from-[#334155] via-[#F59E0B] via-[#EA580C] to-[#DC2626]",
    lowLabel: "<40 Low",
    midLabel: "55 High",
    highLabel: "≥70 Very High",
  },
  {
    key: "composite_heat_vulnerability",
    label: "Composite Thermal Vulnerability",
    group: "urban_vulnerability",
    nativeResolution: "Multi-resolution join (10m – 2.5 arc-min)",
    unit: "0–100 vulnerability index",
    note: "IPCC Hazard × Sensitivity × Adaptive Capacity composite across available layers.",
    dotClass: "bg-rose-500",
    rampClass: "bg-gradient-to-r from-[#334155] via-[#A855F7] to-[#881337]",
    lowLabel: "0 (Low)",
    midLabel: "50",
    highLabel: "100 (High)",
  },
  {
    key: "heat_sensitivity_proxy",
    label: "Surface Heat Sensitivity",
    group: "urban_vulnerability",
    nativeResolution: "10m native (ESA WorldCover 2021)",
    unit: "0–100 sensitivity proxy",
    note: "Land-cover imperviousness and vegetation balance proxy.",
    dotClass: "bg-amber-600",
    rampClass: "bg-gradient-to-r from-[#475569] via-[#D97706] to-[#7C2D12]",
    lowLabel: "0 (Low)",
    midLabel: "50",
    highLabel: "100 (High)",
  },
  {
    key: "green_cooling_capacity",
    label: "Green & Blue Cooling Capacity",
    group: "urban_vulnerability",
    nativeResolution: "10m WorldCover + OSM parks",
    unit: "0–100 cooling capacity",
    note: "Tree canopy and blue-green cooling infrastructure availability.",
    dotClass: "bg-emerald-400",
    rampClass: "bg-gradient-to-r from-[#78350F] via-[#65A30D] to-[#047857]",
    lowLabel: "0 (Lower)",
    midLabel: "50",
    highLabel: "100 (Stronger)",
  },
  {
    key: "population_exposure",
    label: "Population Exposure (2020)",
    group: "urban_vulnerability",
    nativeResolution: "~100m native (WorldPop 2020)",
    unit: "0–100 exposure index",
    note: "Baseline 2020 population count zonal sum, not a future demographic projection.",
    dotClass: "bg-violet-400",
    rampClass: "bg-gradient-to-r from-[#1E293B] via-[#8B5CF6] to-[#F0ABFC]",
    lowLabel: "0 (Low)",
    midLabel: "50",
    highLabel: "100 (Dense)",
  },
  {
    key: "network_accessibility",
    label: "Street & Amenity Access",
    group: "infrastructure_access",
    nativeResolution: "OSM walking graph + parks/hospitals (H3 r8)",
    unit: "0–100 access score",
    note: "Precomputed pedestrian walking-network shortest-path distances (not straight-line) and street connectivity.",
    dotClass: "bg-teal-400",
    rampClass: "bg-gradient-to-r from-[#334155] via-[#06B6D4] to-[#2DD4BF]",
    lowLabel: "0 (Lower)",
    midLabel: "50",
    highLabel: "100 (Higher)",
  },
];

interface MapLayerDockProps {
  activeLayer: UrbanH3LayerKey;
  onSelectLayer: (layer: UrbanH3LayerKey) => void;
  opacity: number;
  onOpacityChange: (opacity: number) => void;
  h3Resolution: number;
  onResolutionChange: (res: number) => void;
  loading: boolean;
  lstResponse: UrbanLstPredictionResponse | null;
  lstModels: UrbanLstModelsMetadataResponse | null;
  lstError: string | null;
  activeLayerError?: string | null;
  onRetryActiveLayer?: (() => void) | null;
  geographyMode?: "h3" | "wards";
  onGeographyModeChange?: (mode: "h3" | "wards") => void;
  corporationFilter?: GbaCorporationName | null;
  onCorporationFilterChange?: (corp: GbaCorporationName | null) => void;
  wardCountInView?: number | null;
  partialWardCountInView?: number | null;
}

export default function MapLayerDock({
  activeLayer,
  onSelectLayer,
  opacity,
  onOpacityChange,
  h3Resolution,
  onResolutionChange,
  loading,
  lstResponse,
  lstModels,
  lstError,
  activeLayerError = null,
  onRetryActiveLayer = null,
  geographyMode = "h3",
  onGeographyModeChange,
  corporationFilter = null,
  onCorporationFilterChange,
  wardCountInView = null,
  partialWardCountInView = null,
}: MapLayerDockProps) {
  const [expanded, setExpanded] = useState(true);
  const current =
    LAYER_OPTIONS.find((item) => item.key === activeLayer) ?? LAYER_OPTIONS[0];
  const isLst = activeLayer === "predicted_lst_anomaly";

  return (
    <div className="pointer-events-auto absolute bottom-10 left-4 z-30 w-[min(360px,calc(100vw-2rem))] rounded border border-slate-800 bg-[#0B111A]/95 text-slate-200 shadow-xl">
      <div className="flex items-center justify-between gap-2 px-3.5 py-2.5">
        <div className="flex items-center gap-2">
          <Layers size={14} className="text-slate-400" />
          <span className="text-xs font-medium text-slate-100">Map Layers</span>
          {loading ? (
            <span className="font-mono text-[10px] text-slate-400">
              Syncing...
            </span>
          ) : null}
        </div>
        <div className="flex items-center gap-1.5">
          {geographyMode === "wards" ? (
            <span
              className="rounded border border-slate-700/80 bg-slate-900 px-1.5 py-0.5 font-mono text-[10px] text-slate-300"
              title="Ward values are area-weighted aggregates of underlying H3 r8 cells"
            >
              H3 r8 → Wards
            </span>
          ) : (
            [6, 7, 8].map((res) => (
              <button
                key={res}
                type="button"
                onClick={() => onResolutionChange(res)}
                className={`rounded px-1.5 py-0.5 font-mono text-[10px] transition-colors ${
                  h3Resolution === res
                    ? "bg-slate-700 text-slate-50"
                    : "text-slate-500 hover:text-slate-300"
                }`}
                title={`H3 resolution ${res}`}
              >
                r{res}
              </button>
            ))
          )}
          <button
            type="button"
            onClick={() => setExpanded((v) => !v)}
            className="ml-1 text-slate-400 hover:text-slate-100"
            aria-label={expanded ? "Collapse layer dock" : "Expand layer dock"}
          >
            {expanded ? <ChevronDown size={14} /> : <ChevronUp size={14} />}
          </button>
        </div>
      </div>

      {expanded ? (
        <div className="border-t border-slate-800/80 px-3.5 py-3">
          {/* Geography selector: H3 Cells vs GBA 369 Wards */}
          {onGeographyModeChange ? (
            <div className="mb-3 space-y-2 border-b border-slate-800/80 pb-2.5">
              <div
                role="tablist"
                aria-label="Map geography mode"
                className="grid grid-cols-2 gap-1 rounded bg-[#090E16] p-0.5"
              >
                <button
                  type="button"
                  role="tab"
                  aria-selected={geographyMode === "h3"}
                  onClick={() => onGeographyModeChange("h3")}
                  className={`rounded px-2 py-1 text-[11px] font-medium transition-colors ${
                    geographyMode === "h3"
                      ? "bg-slate-800 text-slate-50"
                      : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  H3 Cells
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={geographyMode === "wards"}
                  onClick={() => onGeographyModeChange("wards")}
                  className={`rounded px-2 py-1 text-[11px] font-medium transition-colors ${
                    geographyMode === "wards"
                      ? "bg-slate-800 text-slate-50"
                      : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  GBA Wards
                </button>
              </div>

              {geographyMode === "wards" && onCorporationFilterChange ? (
                <div>
                  <div className="flex items-center justify-between text-[10px] text-slate-400">
                    <span className="font-mono uppercase tracking-wider text-slate-500">
                      GBA Corporation
                    </span>
                    {wardCountInView !== null ? (
                      <span className="font-mono tabular-nums text-slate-400">
                        {wardCountInView} wards · H3 r8 base
                      </span>
                    ) : null}
                  </div>
                  <div className="mt-1 flex flex-wrap gap-1">
                    <button
                      type="button"
                      onClick={() => onCorporationFilterChange(null)}
                      className={`rounded border px-1.5 py-0.5 text-[10px] transition-colors ${
                        corporationFilter === null
                          ? "border-slate-500 bg-slate-800 text-slate-50"
                          : "border-slate-800 bg-[#090E16] text-slate-400 hover:text-slate-200"
                      }`}
                    >
                      All (369)
                    </button>
                    {GBA_CORPORATIONS.map((corp) => (
                      <button
                        key={corp}
                        type="button"
                        onClick={() => onCorporationFilterChange(corp)}
                        className={`rounded border px-1.5 py-0.5 text-[10px] transition-colors ${
                          corporationFilter === corp
                            ? "border-slate-500 bg-slate-800 text-slate-50"
                            : "border-slate-800 bg-[#090E16] text-slate-400 hover:text-slate-200"
                        }`}
                      >
                        {corp}
                      </button>
                    ))}
                  </div>
                </div>
              ) : null}
            </div>
          ) : null}

          {/* Grouped layer list */}
          <div className="space-y-2.5">
            {LAYER_GROUPS.map((group) => {
              const items = LAYER_OPTIONS.filter(
                (opt) =>
                  opt.group === group.key &&
                  (opt.key !== "adaptation_priority" || geographyMode === "wards"),
              );
              return (
                <div key={group.key}>
                  <p className="px-2 pb-1 font-mono text-[10px] font-medium uppercase tracking-wider text-slate-500">
                    {group.title}
                  </p>
                  <div className="space-y-0.5">
                    {items.map((opt) => {
                      const selected = opt.key === activeLayer;
                      return (
                        <button
                          key={opt.key}
                          type="button"
                          onClick={() => onSelectLayer(opt.key)}
                          className={`flex w-full items-center justify-between rounded px-2 py-1 text-left text-xs transition-colors ${
                            selected
                              ? "bg-[#151F2E] font-medium text-slate-50"
                              : "text-slate-400 hover:bg-slate-800/40 hover:text-slate-200"
                          }`}
                        >
                          <span className="flex items-center gap-2">
                            <span
                              className={`h-1.5 w-1.5 rounded-full ${
                                selected ? opt.dotClass : "bg-slate-700"
                              }`}
                            />
                            {opt.label}
                          </span>
                          {opt.key === "predicted_lst_anomaly" ? (
                            <span className="font-mono text-[10px] text-amber-300/80">
                              H3 r8
                            </span>
                          ) : null}
                        </button>
                      );
                    })}
                  </div>
                </div>
              );
            })}
          </div>

          {/* Legend */}
          <div className="mt-3 border-t border-slate-800/80 pt-3">
            <div className="flex items-baseline justify-between gap-2 text-[11px]">
              <span className="font-medium text-slate-200">{current.label}</span>
              <span className="font-mono text-[10px] text-slate-400">
                {current.unit}
              </span>
            </div>

            <div className="mt-2">
              <div className={`h-2 w-full rounded-sm ${current.rampClass}`} />
              <div className="mt-1 flex items-center justify-between font-mono text-[10px] text-slate-400 tabular-nums">
                <span>{current.lowLabel}</span>
                <span className={isLst ? "text-slate-200" : undefined}>
                  {current.midLabel}
                </span>
                <span>{current.highLabel}</span>
              </div>
              {isLst ? (
                <p className="mt-1 text-[10px] text-slate-500">
                  Colour scale clipped at ±4.0 °C around 0.0 °C terrestrial median; exact °C
                  shown on hover and cell inspection.
                </p>
              ) : null}
            </div>

            <div className="mt-2 flex items-center justify-between gap-2 text-[10px] text-slate-400">
              <div className="flex flex-wrap items-center gap-2.5">
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-2 w-2 rounded-xs border border-slate-600 bg-slate-700/60" />
                  Unavailable
                </span>
                {geographyMode === "wards" ? (
                  <span className="inline-flex items-center gap-1.5 text-amber-200/80">
                    <span className="h-2 w-2 rounded-xs border border-dashed border-amber-400 bg-amber-950/30" />
                    Partial
                    {partialWardCountInView !== null && partialWardCountInView > 0
                      ? ` (${partialWardCountInView})`
                      : ""}
                  </span>
                ) : null}
              </div>
              <label htmlFor="map-layer-opacity" className="flex items-center gap-1.5">
                <span>Opacity</span>
                <input
                  id="map-layer-opacity"
                  name="map_layer_opacity"
                  type="range"
                  min={0.2}
                  max={0.95}
                  step={0.05}
                  value={opacity}
                  onChange={(e) => onOpacityChange(Number(e.target.value))}
                  className="w-16 accent-slate-300"
                />
              </label>
            </div>

            <p className="mt-2 text-[10px] leading-4 text-slate-400">
              Native: {current.nativeResolution}. {current.note}
            </p>

            {activeLayerError ? (
              <div
                role="alert"
                className="mt-2 flex items-start justify-between gap-2 rounded border border-rose-900/60 bg-rose-950/30 px-2.5 py-2 text-[10px] text-rose-200"
              >
                <div className="flex items-start gap-1.5">
                  <AlertTriangle
                    size={12}
                    className="mt-0.5 shrink-0 text-rose-400"
                  />
                  <span className="leading-4">
                    Layer request failed: {activeLayerError}
                  </span>
                </div>
                {onRetryActiveLayer ? (
                  <button
                    type="button"
                    onClick={onRetryActiveLayer}
                    className="inline-flex shrink-0 items-center gap-1 rounded border border-rose-800/70 px-1.5 py-0.5 font-medium text-rose-100 hover:bg-rose-900/40"
                  >
                    <RotateCcw size={10} />
                    Retry
                  </button>
                ) : null}
              </div>
            ) : null}

            {isLst ? (
              <div className="mt-1.5 font-mono text-[10px] text-slate-400">
                {lstError ? null : h3Resolution !== 8 ? (
                  <span className="text-amber-300">
                    Switch to H3 r8 to render Track B predictions (
                    {lstModels?.eligible_terrestrial_cells ?? 4702} eligible cells).
                  </span>
                ) : lstResponse ? (
                  <span>
                    {lstResponse.model_version} · {lstResponse.valid_predictions} valid /{" "}
                    {lstResponse.unavailable_cells} excluded in view
                  </span>
                ) : null}
              </div>
            ) : null}
          </div>
        </div>
      ) : null}
    </div>
  );
}
