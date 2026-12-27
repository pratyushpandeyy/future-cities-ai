"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { AlertTriangle, RotateCcw, Sparkles, X } from "lucide-react";
import ClimateAdvisorPanel, {
  type ClimateAdvisorContext,
} from "@/components/advisor/ClimateAdvisorPanel";
import ScenarioSelectors from "@/components/scenario/ScenarioSelectors";
import MapboxView, { type SyncedMapView } from "@/components/MapboxView";
import WardComparisonPanel from "@/components/compare/WardComparisonPanel";
import ThreeWardShowcasePanel from "@/components/compare/ThreeWardShowcasePanel";
import {
  buildAdvisorScenarioKey,
  resolveClimateModelParam,
  type Cmip6ScenarioSelection,
} from "@/lib/scenario/scenarioConfig";
import { knownCityNodes } from "@/lib/api/mockData";
import {
  fetchUrbanClimateDeployment,
  fetchUrbanGrid,
  type UrbanClimateResponse,
  type UrbanGridCell,
} from "@/lib/api";

const BENGALURU_CITY =
  knownCityNodes.find((c) => c.name.toLowerCase().includes("bangalore")) ??
  knownCityNodes[0];

const COMPARE_CITIES = [BENGALURU_CITY];
const EMPTY_CLIMATE_OVERLAYS: never[] = [];
const EMPTY_H3_CELLS: never[] = [];
const NOOP = () => {};

function ScenarioControlRow({
  label,
  value,
  onChange,
}: {
  label: string;
  value: Cmip6ScenarioSelection;
  onChange: (next: Cmip6ScenarioSelection) => void;
}) {
  return (
    <div className="flex flex-wrap items-center gap-2 border-b border-slate-800 bg-[#0F1622] px-3 py-2 text-xs">
      <span className="font-mono text-[11px] font-semibold uppercase tracking-wider text-slate-200">
        {label}
      </span>
      <ScenarioSelectors
        value={value}
        onChange={onChange}
        layout="inline"
        ariaPrefix={label}
      />
    </div>
  );
}

export default function CompareWorkspace() {
  const [compareMode, setCompareMode] = useState<"scenarios" | "wards" | "showcase" | null>(null);
  const [wardA, setWardA] = useState<string>("central_033");
  const [wardB, setWardB] = useState<string>("east_010");

  // Hydrate mode & ward selections from URL on mount and browser back/forward (popstate)
  useEffect(() => {
    if (typeof window === "undefined") return;
    const syncFromUrl = () => {
      const params = new URLSearchParams(window.location.search);
      const rawMode = params.get("mode");
      const nextMode =
        rawMode === "wards" ? "wards" : rawMode === "showcase" ? "showcase" : "scenarios";
      setCompareMode(nextMode);
      const wa = params.get("wardA");
      const wb = params.get("wardB");
      if (wa) setWardA(wa);
      if (wb) {
        setWardB(wb);
      } else if (wa) {
        setWardB(wa === "east_010" ? "central_033" : "east_010");
      }
    };
    syncFromUrl();
    window.addEventListener("popstate", syncFromUrl);
    return () => window.removeEventListener("popstate", syncFromUrl);
  }, []);

  const handleModeChange = useCallback(
    (nextMode: "scenarios" | "wards" | "showcase") => {
      setCompareMode(nextMode);
      if (typeof window === "undefined") return;
      const params = new URLSearchParams(window.location.search);
      if (nextMode === "wards") {
        params.set("mode", "wards");
        params.set("wardA", wardA);
        params.set("wardB", wardB);
      } else if (nextMode === "showcase") {
        params.set("mode", "showcase");
        params.delete("wardA");
        params.delete("wardB");
      } else {
        params.delete("mode");
        params.delete("wardA");
        params.delete("wardB");
      }
      const qs = params.toString();
      const nextUrl = `${window.location.pathname}${qs ? `?${qs}` : ""}${window.location.hash}`;
      window.history.pushState(window.history.state, "", nextUrl);
    },
    [wardA, wardB],
  );

  const handleWardsChange = useCallback((nextA: string, nextB: string) => {
    setWardA(nextA);
    setWardB(nextB);
    if (typeof window === "undefined") return;
    const params = new URLSearchParams(window.location.search);
    params.set("mode", "wards");
    params.set("wardA", nextA);
    params.set("wardB", nextB);
    const nextUrl = `${window.location.pathname}?${params.toString()}${window.location.hash}`;
    window.history.replaceState(window.history.state, "", nextUrl);
  }, []);

  const [scenarioA, setScenarioA] = useState<Cmip6ScenarioSelection>({
    ssp: "ssp126",
    model: "ensemble_median",
    year: 2050,
    month: 4,
  });
  const [scenarioB, setScenarioB] = useState<Cmip6ScenarioSelection>({
    ssp: "ssp585",
    model: "ensemble_median",
    year: 2090,
    month: 4,
  });

  const [syncedView, setSyncedView] = useState<SyncedMapView | null>(null);
  const [selectedCellId, setSelectedCellId] = useState<string | null>(null);
  const [advisorOpen, setAdvisorOpen] = useState(false);

  const [urbanGridCells, setUrbanGridCells] = useState<UrbanGridCell[]>([]);
  const [gridLoading, setGridLoading] = useState(false);
  const [gridError, setGridError] = useState<string | null>(null);
  const [gridRetryToken, setGridRetryToken] = useState(0);

  const [climateA, setClimateA] = useState<UrbanClimateResponse | null>(null);
  const [loadingA, setLoadingA] = useState(false);
  const [errorA, setErrorA] = useState<string | null>(null);
  const [retryTokenA, setRetryTokenA] = useState(0);

  const [climateB, setClimateB] = useState<UrbanClimateResponse | null>(null);
  const [loadingB, setLoadingB] = useState(false);
  const [errorB, setErrorB] = useState<string | null>(null);
  const [retryTokenB, setRetryTokenB] = useState(0);

  const syncCamera = useCallback((view: SyncedMapView) => {
    setSyncedView(view);
  }, []);

  // Load canonical Bengaluru H3 r8 polygon grid once ONLY when CMIP6 Scenarios mode is active
  useEffect(() => {
    if (compareMode !== "scenarios") return;
    let cancelled = false;
    const requestOptions =
      gridRetryToken > 0 ? { bypassCache: true } : undefined;
    setGridLoading(true);
    setGridError(null);
    fetchUrbanGrid({ location: "bengaluru", resolution: 8 }, requestOptions)
      .then((resp) => {
        if (!cancelled) {
          if (resp.supported) {
            setUrbanGridCells(resp.cells);
          } else {
            setUrbanGridCells([]);
            setGridError("Bengaluru H3 r8 grid is unavailable.");
          }
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setUrbanGridCells([]);
          setGridError(
            err instanceof Error ? err.message : "Failed to load Bengaluru H3 grid",
          );
        }
      })
      .finally(() => {
        if (!cancelled) setGridLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [compareMode, gridRetryToken]);

  // Load Scenario A full-grid CMIP6 projections ONLY when CMIP6 Scenarios mode is active
  useEffect(() => {
    if (compareMode !== "scenarios") return;
    let cancelled = false;
    const requestOptions =
      retryTokenA > 0 ? { bypassCache: true } : undefined;
    setLoadingA(true);
    setErrorA(null);
    fetchUrbanClimateDeployment(
      {
        location: "bengaluru",
        year: scenarioA.year,
        scenario: scenarioA.ssp,
        model: resolveClimateModelParam(scenarioA.model),
        month: scenarioA.month,
        h3Resolution: 8,
        limit: 5000,
      },
      requestOptions,
    )
      .then((resp) => {
        if (!cancelled) {
          if (resp.supported) {
            setClimateA(resp);
          } else {
            setClimateA(null);
            setErrorA("Scenario A CMIP6 projections unavailable.");
          }
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setClimateA(null);
          setErrorA(
            err instanceof Error
              ? err.message
              : "Failed to load Scenario A CMIP6 projections",
          );
        }
      })
      .finally(() => {
        if (!cancelled) setLoadingA(false);
      });

    return () => {
      cancelled = true;
    };
  }, [compareMode, scenarioA, retryTokenA]);

  // Load Scenario B full-grid CMIP6 projections ONLY when CMIP6 Scenarios mode is active
  useEffect(() => {
    if (compareMode !== "scenarios") return;
    let cancelled = false;
    const requestOptions =
      retryTokenB > 0 ? { bypassCache: true } : undefined;
    setLoadingB(true);
    setErrorB(null);
    fetchUrbanClimateDeployment(
      {
        location: "bengaluru",
        year: scenarioB.year,
        scenario: scenarioB.ssp,
        model: resolveClimateModelParam(scenarioB.model),
        month: scenarioB.month,
        h3Resolution: 8,
        limit: 5000,
      },
      requestOptions,
    )
      .then((resp) => {
        if (!cancelled) {
          if (resp.supported) {
            setClimateB(resp);
          } else {
            setClimateB(null);
            setErrorB("Scenario B CMIP6 projections unavailable.");
          }
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setClimateB(null);
          setErrorB(
            err instanceof Error
              ? err.message
              : "Failed to load Scenario B CMIP6 projections",
          );
        }
      })
      .finally(() => {
        if (!cancelled) setLoadingB(false);
      });

    return () => {
      cancelled = true;
    };
  }, [compareMode, scenarioB, retryTokenB]);

  const cellA =
    climateA?.cell_features.find((c) => c.h3_cell_id === selectedCellId) ??
    climateA?.cell_features[0] ??
    null;
  const cellB =
    climateB?.cell_features.find((c) => c.h3_cell_id === selectedCellId) ??
    climateB?.cell_features[0] ??
    null;

  const tmaxA = cellA?.future_tmax_c?.value ?? null;
  const tmaxB = cellB?.future_tmax_c?.value ?? null;
  const tminA = cellA?.future_tmin_c?.value ?? null;
  const tminB = cellB?.future_tmin_c?.value ?? null;
  const precA = cellA?.future_precipitation_mm?.value ?? null;
  const precB = cellB?.future_precipitation_mm?.value ?? null;

  const advisorContext = useMemo<ClimateAdvisorContext>(
    () => ({
      contextKey: buildAdvisorScenarioKey(
        "compare",
        selectedCellId ?? "Bengaluru Central",
        scenarioA,
        scenarioB,
      ),
      contextSummary: `${scenarioA.ssp.toUpperCase()} (${scenarioA.year}) vs ${scenarioB.ssp.toUpperCase()} (${scenarioB.year})`,
      scopeNote: selectedCellId
        ? `Comparing backend CMIP6 projections for selected H3 cell ${selectedCellId} (~4.5 km native climate resolution).`
        : "No specific H3 cell selected; comparing Bengaluru Central centroid (~4.5 km native climate resolution). Click any cell on either map to bind a specific location.",
      requestContext: {
        h3_cell_id: selectedCellId ?? undefined,
        neighbourhood: selectedCellId ? undefined : "Bengaluru Central",
        requested_aggregation: "cell",
        ssp_scenario: scenarioA.ssp,
        climate_model: resolveClimateModelParam(scenarioA.model),
        target_year: scenarioA.year,
        month: scenarioA.month,
        comparison_scenario: scenarioB.ssp,
        comparison_year: scenarioB.year,
        comparison_month: scenarioB.month,
        include_live_environment: false,
      },
      suggestedQuestions: [
        `Compare ${scenarioA.ssp.toUpperCase()} (${scenarioA.year}) against ${scenarioB.ssp.toUpperCase()} (${scenarioB.year}) for this location.`,
        "Why does Track B surface ΔLST remain unchanged across these two SSP pathways?",
        "How should the 3-GCM ensemble spread be interpreted when comparing these scenarios?",
      ],
    }),
    [selectedCellId, scenarioA, scenarioB],
  );

  return (
    <main className="flex min-h-[calc(100vh-3.5rem)] flex-col bg-[#090E16]">
      {/* Mode Switcher + Quantitative Scenario Delta Strip */}
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-800 bg-[#0B111A] px-4 py-2.5 text-xs">
        <div className="flex flex-wrap items-center gap-3">
          <div
            className="inline-flex rounded-md border border-slate-800 bg-[#0F1622] p-0.5"
            role="group"
            aria-label="Comparison mode"
          >
            <button
              type="button"
              onClick={() => handleModeChange("scenarios")}
              aria-pressed={compareMode === "scenarios"}
              className={`rounded px-2.5 py-1 font-mono text-[11px] transition ${
                compareMode === "scenarios"
                  ? "bg-sky-600/30 text-sky-100"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              CMIP6 Scenarios
            </button>
            <button
              type="button"
              onClick={() => handleModeChange("wards")}
              aria-pressed={compareMode === "wards"}
              className={`rounded px-2.5 py-1 font-mono text-[11px] transition ${
                compareMode === "wards"
                  ? "bg-sky-600/30 text-sky-100"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              GBA Ward Comparison
            </button>
            <button
              type="button"
              onClick={() => handleModeChange("showcase")}
              aria-pressed={compareMode === "showcase"}
              className={`rounded px-2.5 py-1 font-mono text-[11px] transition ${
                compareMode === "showcase"
                  ? "bg-emerald-600/30 text-emerald-100"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              3-Ward Showcase
            </button>
          </div>

          {compareMode === "scenarios" ? (
            <div>
              <span className="font-medium text-slate-100">
                Side-by-Side CMIP6 Macro-Climate Comparison
              </span>
              <span className="ml-2 text-slate-400">
                WorldClim v2.1 (2.5 arc-min ≈ 4.5 km native) · Synchronized viewports
              </span>
            </div>
          ) : compareMode === "showcase" ? (
            <div>
              <span className="font-medium text-slate-100">
                Three-Ward Product Demonstration
              </span>
              <span className="ml-2 text-slate-400">
                Dharmaraya Swamy Temple Ward · Sadashiva Nagara · Basavanapura
              </span>
            </div>
          ) : (
            <div>
              <span className="font-medium text-slate-100">
                GBA Ward-to-Ward Physical &amp; Thermal Comparison
              </span>
              <span className="ml-2 text-slate-400">
                Compare urban form, land cover, terrain, population, historical heat &amp; vulnerability
              </span>
            </div>
          )}
        </div>

        {compareMode === "scenarios" ? (
          <div className="flex flex-wrap items-center gap-5 font-mono text-xs tabular-nums">
          <span>
            <span className="text-slate-500">ΔTmax (B−A): </span>
            <span className="font-semibold text-amber-300">
              {tmaxA !== null && tmaxB !== null
                ? `${tmaxB - tmaxA >= 0 ? "+" : ""}${(tmaxB - tmaxA).toFixed(2)} °C`
                : "—"}
            </span>
          </span>
          <span>
            <span className="text-slate-500">ΔTmin (B−A): </span>
            <span className="font-semibold text-slate-200">
              {tminA !== null && tminB !== null
                ? `${tminB - tminA >= 0 ? "+" : ""}${(tminB - tminA).toFixed(2)} °C`
                : "—"}
            </span>
          </span>
          <span>
            <span className="text-slate-500">ΔPrecip (B−A): </span>
            <span className="font-semibold text-sky-300">
              {precA !== null && precB !== null
                ? `${precB - precA >= 0 ? "+" : ""}${(precB - precA).toFixed(1)} mm`
                : "—"}
            </span>
          </span>
          <button
            type="button"
            onClick={() => setAdvisorOpen((prev) => !prev)}
            aria-expanded={advisorOpen}
            className={`inline-flex items-center gap-1.5 rounded border px-2.5 py-1 font-sans text-[11px] font-medium transition-colors ${
              advisorOpen
                ? "border-amber-500/60 bg-amber-950/30 text-amber-200"
                : "border-slate-700 bg-[#0F1622] text-slate-200 hover:border-slate-500 hover:text-white"
            }`}
          >
            <Sparkles size={12} className="text-amber-300/80" />
            {advisorOpen ? "Hide Advisor" : "Interpret Scenarios"}
          </button>
        </div>
        ) : null}
      </div>

      {compareMode === null ? (
        <div className="flex flex-1 items-center justify-center px-4 py-12 text-xs text-slate-400">
          Initializing comparison workspace...
        </div>
      ) : compareMode === "showcase" ? (
        <div className="flex-1 overflow-y-auto">
          <ThreeWardShowcasePanel />
        </div>
      ) : compareMode === "wards" ? (
        <div className="flex-1 overflow-y-auto">
          <WardComparisonPanel
            wardA={wardA}
            wardB={wardB}
            onChangeWards={handleWardsChange}
          />
        </div>
      ) : (
        <div className="flex h-[calc(100vh-6.75rem)] flex-col">
      {/* Collapsible Scenario Comparison Advisor Drawer */}
      {advisorOpen ? (
        <div className="max-h-[45vh] overflow-y-auto border-b border-slate-800 bg-[#0D131E] px-4 py-3.5">
          <div className="mx-auto max-w-5xl">
            <div className="mb-2 flex items-center justify-end">
              <button
                type="button"
                onClick={() => setAdvisorOpen(false)}
                className="inline-flex items-center gap-1 text-[11px] text-slate-400 hover:text-slate-100"
                aria-label="Close scenario advisor"
              >
                <X size={13} />
                Close
              </button>
            </div>
            <ClimateAdvisorPanel
              title="Scenario Comparison Advisor"
              variant="compact"
              context={advisorContext}
              placeholder="Ask how Scenario A and Scenario B differ..."
            />
          </div>
        </div>
      ) : null}

      {/* Grid-level Error Banner */}
      {gridError ? (
        <div
          role="alert"
          className="flex items-center justify-between gap-3 border-b border-rose-500/30 bg-rose-950/30 px-4 py-2 text-xs text-rose-200"
        >
          <span className="inline-flex items-center gap-1.5">
            <AlertTriangle size={13} className="shrink-0 text-rose-300" />
            <span>{gridError}</span>
          </span>
          <button
            type="button"
            onClick={() => setGridRetryToken((n) => n + 1)}
            className="inline-flex items-center gap-1 rounded border border-rose-500/40 bg-rose-950/60 px-2 py-0.5 text-[11px] font-medium text-rose-100 hover:bg-rose-900/60"
          >
            <RotateCcw size={11} />
            Retry grid
          </button>
        </div>
      ) : null}

      {/* Synchronized Split Maps */}
      <div className="grid flex-1 grid-cols-1 divide-y divide-slate-800 md:grid-cols-2 md:divide-x md:divide-y-0">
        <div className="flex min-h-[360px] flex-col">
          <ScenarioControlRow
            label="Scenario A"
            value={scenarioA}
            onChange={setScenarioA}
          />
          {errorA ? (
            <div
              role="alert"
              className="flex items-center justify-between gap-2 border-b border-rose-500/30 bg-rose-950/30 px-3 py-1.5 text-[11px] text-rose-200"
            >
              <span className="inline-flex items-center gap-1.5">
                <AlertTriangle size={12} className="shrink-0 text-rose-300" />
                <span>{errorA}</span>
              </span>
              <button
                type="button"
                onClick={() => setRetryTokenA((n) => n + 1)}
                className="inline-flex items-center gap-1 rounded border border-rose-500/40 bg-rose-950/60 px-2 py-0.5 text-[10px] font-medium text-rose-100 hover:bg-rose-900/60"
              >
                <RotateCcw size={10} />
                Retry
              </button>
            </div>
          ) : null}
          <div className="relative flex-1">
            {gridLoading || loadingA ? (
              <div className="pointer-events-none absolute right-3 top-3 z-20 rounded border border-slate-700/80 bg-[#0B111A]/90 px-2 py-1 text-[10px] text-slate-300">
                Updating Scenario A…
              </div>
            ) : null}
            <MapboxView
              mapId="compare-a"
              cities={COMPARE_CITIES}
              selectedCityName={BENGALURU_CITY.name}
              focusedCityName={BENGALURU_CITY.name}
              focusRequestId={0}
              areaRisk={null}
              regionalMapping={null}
              regionBoundary={null}
              localUrbanCell={null}
              climateOverlayEnabled={false}
              climateOverlays={EMPTY_CLIMATE_OVERLAYS}
              syncedView={syncedView}
              onViewChange={syncCamera}
              urbanH3Enabled={true}
              urbanH3Cells={EMPTY_H3_CELLS}
              urbanGridCells={urbanGridCells}
              urbanClimateResponse={climateA}
              urbanH3Layer="heat_hazard"
              urbanH3Opacity={0.74}
              selectedUrbanH3CellId={selectedCellId}
              onSelectUrbanH3Cell={setSelectedCellId}
              onSelectCity={NOOP}
              onInspectArea={NOOP}
            />
          </div>
        </div>

        <div className="flex min-h-[360px] flex-col">
          <ScenarioControlRow
            label="Scenario B"
            value={scenarioB}
            onChange={setScenarioB}
          />
          {errorB ? (
            <div
              role="alert"
              className="flex items-center justify-between gap-2 border-b border-rose-500/30 bg-rose-950/30 px-3 py-1.5 text-[11px] text-rose-200"
            >
              <span className="inline-flex items-center gap-1.5">
                <AlertTriangle size={12} className="shrink-0 text-rose-300" />
                <span>{errorB}</span>
              </span>
              <button
                type="button"
                onClick={() => setRetryTokenB((n) => n + 1)}
                className="inline-flex items-center gap-1 rounded border border-rose-500/40 bg-rose-950/60 px-2 py-0.5 text-[10px] font-medium text-rose-100 hover:bg-rose-900/60"
              >
                <RotateCcw size={10} />
                Retry
              </button>
            </div>
          ) : null}
          <div className="relative flex-1">
            {gridLoading || loadingB ? (
              <div className="pointer-events-none absolute right-3 top-3 z-20 rounded border border-slate-700/80 bg-[#0B111A]/90 px-2 py-1 text-[10px] text-slate-300">
                Updating Scenario B…
              </div>
            ) : null}
            <MapboxView
              mapId="compare-b"
              cities={COMPARE_CITIES}
              selectedCityName={BENGALURU_CITY.name}
              focusedCityName={BENGALURU_CITY.name}
              focusRequestId={0}
              areaRisk={null}
              regionalMapping={null}
              regionBoundary={null}
              localUrbanCell={null}
              climateOverlayEnabled={false}
              climateOverlays={EMPTY_CLIMATE_OVERLAYS}
              syncedView={syncedView}
              onViewChange={syncCamera}
              urbanH3Enabled={true}
              urbanH3Cells={EMPTY_H3_CELLS}
              urbanGridCells={urbanGridCells}
              urbanClimateResponse={climateB}
              urbanH3Layer="heat_hazard"
              urbanH3Opacity={0.74}
              selectedUrbanH3CellId={selectedCellId}
              onSelectUrbanH3Cell={setSelectedCellId}
              onSelectCity={NOOP}
              onInspectArea={NOOP}
            />
          </div>
        </div>
      </div>
        </div>
      )}
    </main>
  );
}
