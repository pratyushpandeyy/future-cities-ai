"use client";

import { useState } from "react";
import {
  AlertTriangle,
  Building2,
  ChevronDown,
  ChevronRight,
  ChevronUp,
  Compass,
  Flame,
  Info,
  Layers,
  Map as MapIcon,
  RotateCcw,
  ShieldAlert,
} from "lucide-react";
import type { UrbanH3LayerKey } from "@/lib/api/mockClient";
import {
  GBA_CORPORATIONS,
  type GbaCorporationName,
  type MetroAdminLevelKey,
  type UrbanLstModelsMetadataResponse,
  type UrbanLstPredictionResponse,
  type ViirsSeasonKey,
} from "@/lib/api";
import {
  BUILDING_HEIGHT_PROVENANCE_DISCLOSURE,
  DEFAULT_CONTEXT_OVERLAYS,
  GIS_ANALYTICAL_LAYERS,
  GIS_CONTEXT_LAYERS,
  GIS_FUTURE_LAYERS,
  GIS_LAYER_GROUPS,
  METRO_ADMIN_OVERLAY_TO_LEVEL,
  TRACK_B_LIMITATION_DISCLOSURE,
  getAnalyticalLayerSpec,
  isLayerCompatibleWithGeography,
  type BasemapMode,
  type ContextOverlayKey,
  type GisLayerGroupKey,
  type MapContextOverlayState,
  type MetroAdminOverlayKey,
} from "@/components/map/mapLayerRegistry";

export interface MetroAdminOverlayStatus {
  loading?: boolean;
  available?: boolean;
  featureCount?: number;
  unavailableReason?: string | null;
  error?: string | null;
}

const ADMIN_OVERLAY_SWATCH: Partial<Record<ContextOverlayKey, string>> = {
  gbaBoundary: "bg-emerald-400",
  municipalityBoundaries: "bg-amber-400",
  gramPanchayatBoundaries: "bg-sky-400",
  villageBoundaries: "bg-violet-400",
  talukBoundaries: "bg-rose-400",
  airQualityStations: "bg-cyan-400",
  airQualityModelGrid: "bg-yellow-400",
};

const GROUP_ICONS: Record<GisLayerGroupKey, typeof Flame> = {
  climate: Flame,
  vulnerability: ShieldAlert,
  urban_morphology: Building2,
  accessibility: Compass,
  administrative: MapIcon,
};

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
  basemapMode?: BasemapMode;
  contextOverlays?: MapContextOverlayState;
  onToggleContextOverlay?: (key: ContextOverlayKey) => void;
  metroAdminStatus?: Partial<Record<MetroAdminLevelKey, MetroAdminOverlayStatus>>;
  viirsSeason?: ViirsSeasonKey;
  onViirsSeasonChange?: (season: ViirsSeasonKey) => void;
  viirsYear?: number | null;
  onViirsYearChange?: (year: number | null) => void;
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
  basemapMode = "dark",
  contextOverlays = DEFAULT_CONTEXT_OVERLAYS,
  onToggleContextOverlay,
  metroAdminStatus = {},
  viirsSeason = "all",
  onViirsSeasonChange,
  viirsYear = null,
  onViirsYearChange,
}: MapLayerDockProps) {
  const [expanded, setExpanded] = useState(true);
  const [showProvenance, setShowProvenance] = useState(false);
  const [openGroups, setOpenGroups] = useState<Record<GisLayerGroupKey, boolean>>(
    () =>
      GIS_LAYER_GROUPS.reduce(
        (acc, g) => ({ ...acc, [g.key]: g.defaultExpanded }),
        {} as Record<GisLayerGroupKey, boolean>,
      ),
  );

  const current = getAnalyticalLayerSpec(activeLayer);
  const isLst = activeLayer === "predicted_lst_anomaly";
  const isApiLayer = activeLayer === "adaptation_priority"; // Adaptation Priority Index (API) — GBA ward-level only
  const isCurrentLayerCompatible = isLayerCompatibleWithGeography(
    activeLayer,
    geographyMode,
  );

  const toggleGroup = (key: GisLayerGroupKey) => {
    setOpenGroups((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  return (
    <div
      aria-label="GIS Map Layer Manager"
      className="pointer-events-auto absolute bottom-10 left-4 z-30 flex max-h-[calc(100vh-9.5rem)] w-[min(352px,calc(100vw-2rem))] flex-col overflow-hidden rounded border border-slate-800 bg-[#0B111A]/95 text-slate-200 shadow-2xl"
    >
      {/* Header */}
      <div className="flex items-center justify-between gap-2 px-3.5 py-2.5">
        <div className="flex items-center gap-2">
          <Layers size={14} className="text-emerald-400" />
          <span className="text-xs font-medium text-slate-100">Map Layers</span>
          {loading ? (
            <span className="font-mono text-[10px] text-emerald-300/80">
              Syncing...
            </span>
          ) : null}
        </div>
        <div className="flex items-center gap-1.5">
          {geographyMode === "wards" ? (
            <span
              className="rounded border border-emerald-500/30 bg-emerald-950/40 px-1.5 py-0.5 font-mono text-[10px] text-emerald-200"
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
                    ? "border border-emerald-500/40 bg-emerald-950/50 text-emerald-200"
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
        <div className="flex flex-1 flex-col overflow-hidden border-t border-slate-800/80">
          {/* Explicit Independent Geography Selector: Metropolitan H3 vs GBA Municipal Wards */}
          {onGeographyModeChange ? (
            <div className="space-y-2 border-b border-slate-800/80 px-3.5 py-2.5">
              <div
                role="tablist"
                aria-label="Map geography mode"
                className="grid grid-cols-2 gap-1.5 rounded bg-[#090E16] p-1"
              >
                <button
                  type="button"
                  role="tab"
                  aria-selected={geographyMode === "h3"}
                  onClick={() => onGeographyModeChange("h3")}
                  className={`rounded px-2 py-1.5 text-left transition-colors ${
                    geographyMode === "h3"
                      ? "bg-emerald-950/60 text-emerald-100 ring-1 ring-emerald-500/40"
                      : "text-slate-400 hover:bg-slate-800/40 hover:text-slate-200"
                  }`}
                >
                  <span className="block text-[11px] font-semibold">
                    Metropolitan
                  </span>
                  <span className="block font-mono text-[9px] text-slate-400">
                    4,752 H3 cells · ~3,502 km²
                  </span>
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={geographyMode === "wards"}
                  onClick={() => onGeographyModeChange("wards")}
                  className={`rounded px-2 py-1.5 text-left transition-colors ${
                    geographyMode === "wards"
                      ? "bg-emerald-950/60 text-emerald-100 ring-1 ring-emerald-500/40"
                      : "text-slate-400 hover:bg-slate-800/40 hover:text-slate-200"
                  }`}
                >
                  <span className="block text-[11px] font-semibold">
                    GBA Wards
                  </span>
                  <span className="block font-mono text-[9px] text-slate-400">
                    369 official wards · 717 km²
                  </span>
                </button>
              </div>

              <p className="text-[10px] leading-4 text-slate-400">
                {geographyMode === "h3"
                  ? "Explore climate and urban vulnerability across the wider Bengaluru metropolitan analytical grid."
                  : "Explore official municipal wards, ward-level vulnerability and adaptation priorities."}
              </p>

              {geographyMode === "h3" ? (
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded border border-slate-800/70 bg-[#090E16]/80 px-2 py-1.5 text-[9px] text-slate-400">
                  <span className="inline-flex items-center gap-1.5 text-emerald-200">
                    <span className="h-0.5 w-3 rounded bg-emerald-400" />
                    GBA Municipal Boundary
                  </span>
                  <span className="font-mono text-slate-400">
                    Inside GBA (1,043)
                  </span>
                  <span className="font-mono text-slate-500">
                    Outside GBA / Metro (3,709)
                  </span>
                </div>
              ) : null}

              {!isCurrentLayerCompatible && isApiLayer ? (
                <div
                  role="status"
                  className="rounded border border-amber-500/40 bg-amber-950/35 px-2.5 py-2 text-[10px] text-amber-100"
                >
                  <p className="font-medium text-amber-200">
                    Adaptation Priority Index is GBA Wards Only
                  </p>
                  <p className="mt-0.5 leading-4 text-amber-100/80">
                    This index and its Monte Carlo sensitivity rankings are defined only for the 369 official GBA municipal wards (not extrapolated to H3 cells).
                  </p>
                  <button
                    type="button"
                    onClick={() => onGeographyModeChange("wards")}
                    className="mt-1.5 rounded border border-emerald-500/50 bg-emerald-950/60 px-2 py-0.5 font-medium text-emerald-200 hover:bg-emerald-900/60"
                  >
                    Switch to GBA Wards
                  </button>
                </div>
              ) : null}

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
                          ? "border-emerald-500/40 bg-emerald-950/40 text-emerald-200"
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
                            ? "border-emerald-500/40 bg-emerald-950/40 text-emerald-200"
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

          {/* Scrollable 5-Group GIS Layer Tree */}
          <div className="flex-1 space-y-1 overflow-y-auto px-2.5 py-2">
            {GIS_LAYER_GROUPS.map((group) => {
              const Icon = GROUP_ICONS[group.key];
              const isOpen = openGroups[group.key];
              const analyticalItems = GIS_ANALYTICAL_LAYERS.filter(
                (l) => l.group === group.key,
              );
              const contextItems = GIS_CONTEXT_LAYERS.filter(
                (l) => l.group === group.key,
              );
              const futureItems = GIS_FUTURE_LAYERS.filter(
                (l) => l.group === group.key,
              );
              const hasActiveAnalytical = analyticalItems.some(
                (l) => l.key === activeLayer,
              );

              return (
                <div
                  key={group.key}
                  className="rounded border border-slate-800/60 bg-[#090E16]/60"
                >
                  <button
                    type="button"
                    onClick={() => toggleGroup(group.key)}
                    aria-expanded={isOpen}
                    className="flex w-full items-center justify-between gap-2 px-2.5 py-1.5 text-left transition-colors hover:bg-slate-800/40"
                  >
                    <span className="flex items-center gap-2">
                      <Icon
                        size={12}
                        className={
                          hasActiveAnalytical
                            ? "text-emerald-400"
                            : "text-slate-500"
                        }
                      />
                      <span className="font-mono text-[10px] font-medium uppercase tracking-wider text-slate-300">
                        {group.title}
                      </span>
                    </span>
                    <span className="flex items-center gap-1.5">
                      {hasActiveAnalytical ? (
                        <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
                      ) : null}
                      {isOpen ? (
                        <ChevronDown size={12} className="text-slate-500" />
                      ) : (
                        <ChevronRight size={12} className="text-slate-500" />
                      )}
                    </span>
                  </button>

                  {isOpen ? (
                    <div className="space-y-0.5 border-t border-slate-800/50 px-1.5 py-1.5">
                      {/* Primary Analytical Choropleths (mutually exclusive radio) */}
                      {analyticalItems.map((opt) => {
                        const selected = opt.key === activeLayer;
                        const scopeTag =
                          !opt.h3Supported && opt.wardSupported
                            ? "GBA Wards Only"
                            : !opt.wardSupported && opt.h3Supported
                              ? "H3 r8 Only"
                              : opt.key === "predicted_lst_anomaly"
                                ? "Static"
                                : null;
                        return (
                          <button
                            key={opt.key}
                            type="button"
                            onClick={() => onSelectLayer(opt.key)}
                            className={`flex w-full items-center justify-between gap-2 rounded px-2 py-1 text-left text-[11px] transition-colors ${
                              selected
                                ? "bg-emerald-950/45 font-medium text-slate-50 ring-1 ring-emerald-500/35"
                                : "text-slate-400 hover:bg-slate-800/40 hover:text-slate-200"
                            }`}
                          >
                            <span className="flex min-w-0 items-center gap-2">
                              <span
                                className={`h-2 w-2 shrink-0 rounded-full ${
                                  selected ? opt.dotClass : "bg-slate-700"
                                }`}
                              />
                              <span className="truncate">{opt.label}</span>
                            </span>
                            {scopeTag ? (
                              <span className="shrink-0 font-mono text-[9px] text-slate-500">
                                {scopeTag}
                              </span>
                            ) : null}
                          </button>
                        );
                      })}

                      {/* Stackable Contextual Overlays (checkbox toggles) */}
                      {contextItems.map((ctx) => {
                        const checked =
                          ctx.key === "buildings3d"
                            ? contextOverlays.buildings3d || basemapMode === "3d"
                            : contextOverlays[ctx.key];
                        const metroLevel =
                          ctx.key in METRO_ADMIN_OVERLAY_TO_LEVEL
                            ? METRO_ADMIN_OVERLAY_TO_LEVEL[
                                ctx.key as MetroAdminOverlayKey
                              ]
                            : null;
                        const levelStatus = metroLevel
                          ? metroAdminStatus[metroLevel]
                          : undefined;
                        const swatchClass = ADMIN_OVERLAY_SWATCH[ctx.key];
                        const isUnavailable = levelStatus?.available === false;
                        return (
                          <div key={ctx.key}>
                            <label
                              title={ctx.note}
                              className="flex cursor-pointer items-center justify-between gap-2 rounded px-2 py-1 text-[11px] text-slate-300 transition-colors hover:bg-slate-800/40"
                            >
                              <span className="flex min-w-0 items-center gap-2">
                                <input
                                  type="checkbox"
                                  checked={checked}
                                  onChange={() =>
                                    onToggleContextOverlay?.(ctx.key)
                                  }
                                  className="h-3 w-3 rounded border-slate-600 bg-slate-900 accent-emerald-500"
                                />
                                {swatchClass ? (
                                  <span
                                    className={`h-2 w-2 shrink-0 rounded-sm ${swatchClass}`}
                                  />
                                ) : null}
                                <span className="truncate">{ctx.label}</span>
                              </span>
                              <span className="shrink-0 font-mono text-[9px] text-slate-500">
                                {levelStatus?.loading ? (
                                  <span className="text-emerald-300">
                                    Loading...
                                  </span>
                                ) : isUnavailable ? (
                                  <span className="rounded border border-amber-500/40 bg-amber-950/50 px-1 text-amber-200">
                                    Unavailable
                                  </span>
                                ) : checked &&
                                  typeof levelStatus?.featureCount ===
                                    "number" ? (
                                  <span className="text-slate-300">
                                    {levelStatus.featureCount.toLocaleString()}
                                  </span>
                                ) : (
                                  ctx.zoomRange
                                )}
                              </span>
                            </label>
                            {checked &&
                            (isUnavailable || levelStatus?.error) ? (
                              <p className="mx-2 mb-1 rounded border border-amber-500/35 bg-amber-950/35 px-2 py-1 text-[10px] leading-4 text-amber-200">
                                {levelStatus.unavailableReason ??
                                  levelStatus.error ??
                                  "Administrative boundary data unavailable for this level."}
                              </p>
                            ) : null}
                          </div>
                        );
                      })}

                      {/* Stage 12.8: Subtle 1-click Contextual Heat + AQ View toggle in Climate group */}
                      {group.key === "climate" && onToggleContextOverlay ? (
                        <div className="mt-1 border-t border-slate-800/60 pt-1.5">
                          <button
                            type="button"
                            onClick={() => {
                              const bothOn =
                                contextOverlays.airQualityModelGrid &&
                                contextOverlays.airQualityStations;
                              if (bothOn) {
                                onToggleContextOverlay("airQualityModelGrid");
                                onToggleContextOverlay("airQualityStations");
                              } else {
                                if (!contextOverlays.airQualityModelGrid) {
                                  onToggleContextOverlay("airQualityModelGrid");
                                }
                                if (!contextOverlays.airQualityStations) {
                                  onToggleContextOverlay("airQualityStations");
                                }
                              }
                            }}
                            aria-pressed={
                              contextOverlays.airQualityModelGrid &&
                              contextOverlays.airQualityStations
                            }
                            title="Overlay coarse ~40 km CAMS atmospheric grid and CPCB/KSPCB monitoring stations on top of the active Heat layer without manufacturing a ward-level AQ choropleth."
                            className={`flex w-full items-center justify-between gap-2 rounded border px-2 py-1.5 text-left text-[10px] transition-colors ${
                              contextOverlays.airQualityModelGrid &&
                              contextOverlays.airQualityStations
                                ? "border-cyan-500/50 bg-cyan-950/40 text-cyan-100"
                                : "border-slate-800 bg-slate-900/60 text-slate-300 hover:border-slate-700 hover:text-slate-100"
                            }`}
                          >
                            <span className="font-medium">
                              Contextual Heat + AQ View
                            </span>
                            <span className="font-mono text-[9px] uppercase">
                              {contextOverlays.airQualityModelGrid &&
                              contextOverlays.airQualityStations
                                ? "ON"
                                : "OFF"}
                            </span>
                          </button>
                          <p className="mt-1 px-1 text-[9px] leading-3.5 text-slate-500">
                            Overlays ~40 km CAMS grid + CAAQMS stations on Heat
                            (no ward-level AQ heatmap).
                          </p>
                        </div>
                      ) : null}

                      {/* Future / Planned / Drawer-only entries */}
                      {futureItems.map((fut) => (
                        <div
                          key={fut.key}
                          title={fut.note}
                          className="flex items-center justify-between gap-2 rounded px-2 py-1 text-[11px] text-slate-500"
                        >
                          <span className="truncate">{fut.label}</span>
                          <span className="shrink-0 rounded border border-slate-800 bg-slate-900/70 px-1 py-0.2 font-mono text-[9px] text-slate-500">
                            {fut.statusLabel}
                          </span>
                        </div>
                      ))}
                    </div>
                  ) : null}
                </div>
              );
            })}
          </div>

          {/* Active Layer Legend, Opacity & Compact Provenance */}
          <div className="border-t border-slate-800/80 bg-[#0B111A] px-3.5 py-2.5">
            {(activeLayer === "viirs_day_lst" ||
              activeLayer === "viirs_night_lst" ||
              activeLayer === "viirs_day_night_diff") &&
            onViirsSeasonChange ? (
              <div className="mb-2.5 space-y-1.5 rounded border border-indigo-500/30 bg-indigo-950/25 p-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-[9px] uppercase tracking-wider text-indigo-200">
                    VIIRS Historical Window
                  </span>
                  {onViirsYearChange ? (
                    <select
                      aria-label="VIIRS historical year"
                      value={viirsYear ?? ""}
                      onChange={(e) =>
                        onViirsYearChange(
                          e.target.value ? Number(e.target.value) : null,
                        )
                      }
                      className="rounded border border-slate-700 bg-[#090E16] px-1.5 py-0.5 font-mono text-[9px] text-slate-200"
                    >
                      <option value="">2021–2025 (All)</option>
                      {[2021, 2022, 2023, 2024, 2025].map((y) => (
                        <option key={y} value={y}>
                          {y}
                        </option>
                      ))}
                    </select>
                  ) : null}
                </div>
                {!viirsYear ? (
                  <div className="flex flex-wrap gap-1">
                    {(
                      [
                        ["all", "All"],
                        ["winter", "Winter"],
                        ["pre_monsoon", "Pre-Mon"],
                        ["monsoon", "Monsoon"],
                        ["post_monsoon", "Post-Mon"],
                      ] as const
                    ).map(([k, lbl]) => (
                      <button
                        key={k}
                        type="button"
                        onClick={() => onViirsSeasonChange(k)}
                        className={`rounded border px-1.5 py-0.5 font-mono text-[9px] transition-colors ${
                          viirsSeason === k
                            ? "border-indigo-400/60 bg-indigo-900/50 text-indigo-100"
                            : "border-slate-800 bg-[#090E16] text-slate-400 hover:text-slate-200"
                        }`}
                      >
                        {lbl}
                      </button>
                    ))}
                  </div>
                ) : null}
              </div>
            ) : null}
            <div className="flex items-center justify-between gap-2 text-[11px]">
              <span className="truncate font-medium text-slate-100">
                {current.label}
              </span>
              <button
                type="button"
                onClick={() => setShowProvenance((v) => !v)}
                aria-expanded={showProvenance}
                className="inline-flex shrink-0 items-center gap-1 rounded border border-slate-800 px-1.5 py-0.5 font-mono text-[9px] text-slate-400 hover:border-emerald-500/40 hover:text-emerald-200"
              >
                <Info size={10} />
                <span>Info</span>
              </button>
            </div>

            <div className="mt-1.5">
              <div className={`h-2 w-full rounded-sm ${current.rampClass}`} />
              <div className="mt-1 flex items-center justify-between font-mono text-[10px] text-slate-400 tabular-nums">
                <span>{current.lowLabel}</span>
                <span className={isLst ? "text-slate-200" : undefined}>
                  {current.midLabel}
                </span>
                <span>{current.highLabel}</span>
              </div>
            </div>

            <div className="mt-2 flex items-center justify-between gap-2 text-[10px] text-slate-400">
              <div className="flex flex-wrap items-center gap-2">
                <span className="inline-flex items-center gap-1">
                  <span className="h-2 w-2 rounded-xs border border-slate-600 bg-slate-700/60" />
                  Unavailable
                </span>
                {geographyMode === "wards" ? (
                  <span className="inline-flex items-center gap-1 text-amber-200/80">
                    <span className="h-2 w-2 rounded-xs border border-dashed border-amber-400 bg-amber-950/30" />
                    Partial
                    {partialWardCountInView !== null &&
                    partialWardCountInView > 0
                      ? ` (${partialWardCountInView})`
                      : ""}
                  </span>
                ) : null}
              </div>
              <label
                htmlFor="map-layer-opacity"
                className="flex items-center gap-1.5"
              >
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
                  className="w-16 accent-emerald-400"
                />
              </label>
            </div>

            {showProvenance ? (
              <div className="mt-2 space-y-1 rounded border border-slate-800/90 bg-[#090E16] p-2 text-[10px] leading-4 text-slate-300">
                <div className="flex flex-wrap items-center justify-between gap-1">
                  <span className="rounded border border-emerald-500/30 bg-emerald-950/40 px-1.5 py-0.5 font-mono text-[9px] text-emerald-200">
                    {current.epistemicClass}
                  </span>
                  <span className="font-mono text-[9px] text-slate-400">
                    {current.referenceYear}
                  </span>
                </div>
                <p className="text-slate-400">
                  <strong className="text-slate-200">Source:</strong>{" "}
                  {current.source}
                </p>
                <p className="text-slate-400">
                  <strong className="text-slate-200">Resolution:</strong>{" "}
                  {current.nativeResolution}
                </p>
                <p className="text-slate-400">
                  {isLst ? TRACK_B_LIMITATION_DISCLOSURE : current.note}
                </p>
                {(contextOverlays.buildings3d || basemapMode === "3d") ? (
                  <p className="border-t border-slate-800/70 pt-1 text-slate-400">
                    <strong className="text-slate-200">3D Heights:</strong>{" "}
                    {BUILDING_HEIGHT_PROVENANCE_DISCLOSURE}
                  </p>
                ) : null}
              </div>
            ) : (
              <p className="mt-1.5 truncate font-mono text-[9px] text-slate-500">
                {current.epistemicClass} · {current.nativeResolution}
                {!current.scenarioDependent ? " · Static layer" : ""}
              </p>
            )}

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
                    <span>Retry</span>
                  </button>
                ) : null}
              </div>
            ) : null}

            {isLst && lstError && !activeLayerError ? (
              <p className="mt-1.5 text-[10px] text-amber-300/90">
                Track B unavailable: {lstError}
              </p>
            ) : null}
            {isLst && lstResponse && !lstError ? (
              <p className="mt-1 font-mono text-[9px] text-slate-500 tabular-nums">
                {lstResponse.valid_predictions.toLocaleString()} valid ·{" "}
                {lstResponse.unavailable_cells} excluded ·{" "}
                {lstModels?.tracks?.[1]?.model_version ?? lstResponse.model_version}
              </p>
            ) : null}
          </div>
        </div>
      ) : null}
    </div>
  );
}
