"use client";

import { useState } from "react";
import { Search, SlidersHorizontal, X } from "lucide-react";
import ScenarioSelectors from "@/components/scenario/ScenarioSelectors";
import {
  BENGALURU_NEIGHBOURHOODS,
  MODEL_OPTIONS,
  MONTH_OPTIONS,
  PERIOD_OPTIONS,
  SSP_OPTIONS,
  type Cmip6Model,
  type Cmip6ScenarioSelection,
  type Cmip6Ssp,
} from "@/lib/scenario/scenarioConfig";

export {
  BENGALURU_NEIGHBOURHOODS,
  MODEL_OPTIONS,
  MONTH_OPTIONS,
  PERIOD_OPTIONS,
  SSP_OPTIONS,
  type Cmip6Model,
  type Cmip6ScenarioSelection,
  type Cmip6Ssp,
};

interface MapSearchScenarioBarProps {
  selectedNeighbourhood: string;
  onSelectNeighbourhood: (name: string, lat: number, lon: number) => void;
  scenario: Cmip6ScenarioSelection;
  onScenarioChange: (next: Cmip6ScenarioSelection) => void;
  isStaticLstLayerActive: boolean;
}

export default function MapSearchScenarioBar({
  selectedNeighbourhood,
  onSelectNeighbourhood,
  scenario,
  onScenarioChange,
  isStaticLstLayerActive,
}: MapSearchScenarioBarProps) {
  const [query, setQuery] = useState("");
  const [dropdownOpen, setDropdownOpen] = useState(false);
  const [scenarioOpen, setScenarioOpen] = useState(false);

  const matches = BENGALURU_NEIGHBOURHOODS.filter((n) =>
    n.name.toLowerCase().includes(query.trim().toLowerCase()),
  );

  return (
    <div className="pointer-events-auto absolute left-4 top-4 z-40 flex max-w-[calc(100%-2rem)] flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2">
        {/* Neighbourhood search */}
        <div className="relative w-64 sm:w-72">
          <div className="flex items-center gap-2 rounded border border-slate-800 bg-[#0B111A]/95 px-3 py-2 text-xs text-slate-200">
            <Search size={14} className="shrink-0 text-slate-500" />
            <input
              type="text"
              value={query}
              onFocus={() => setDropdownOpen(true)}
              onChange={(e) => {
                setQuery(e.target.value);
                setDropdownOpen(true);
              }}
              placeholder={selectedNeighbourhood || "Search Bengaluru locality..."}
              className="w-full bg-transparent text-xs text-slate-100 placeholder:text-slate-500 focus:outline-none"
              aria-label="Search Bengaluru neighbourhood"
            />
            {query ? (
              <button
                type="button"
                onClick={() => setQuery("")}
                className="text-slate-500 hover:text-slate-200"
                aria-label="Clear search"
              >
                <X size={13} />
              </button>
            ) : null}
          </div>

          {dropdownOpen ? (
            <div className="absolute left-0 right-0 top-full z-40 mt-1 max-h-56 overflow-y-auto rounded border border-slate-800 bg-[#0F1622] py-1 shadow-xl">
              {matches.length > 0 ? (
                matches.map((item) => (
                  <button
                    key={item.name}
                    type="button"
                    onClick={() => {
                      onSelectNeighbourhood(item.name, item.lat, item.lon);
                      setQuery(item.name);
                      setDropdownOpen(false);
                    }}
                    className="flex w-full items-center justify-between px-3 py-1.5 text-left text-xs text-slate-300 hover:bg-slate-800/70 hover:text-slate-50"
                  >
                    <span>{item.name}</span>
                    <span className="font-mono text-[10px] text-slate-500 tabular-nums">
                      {item.lat.toFixed(2)}°N, {item.lon.toFixed(2)}°E
                    </span>
                  </button>
                ))
              ) : (
                <p className="px-3 py-2 text-xs text-slate-500">
                  No matching Bengaluru locality.
                </p>
              )}
            </div>
          ) : null}
        </div>

        {/* Toggle CMIP6 Climate Scenario Bar */}
        <button
          type="button"
          onClick={() => setScenarioOpen((v) => !v)}
          className={`flex items-center gap-2 rounded border px-3 py-2 text-xs font-medium transition-colors ${
            scenarioOpen
              ? "border-slate-600 bg-[#151F2E] text-slate-100"
              : "border-slate-800 bg-[#0B111A]/95 text-slate-300 hover:border-slate-700 hover:text-slate-100"
          }`}
        >
          <SlidersHorizontal size={13} className="text-slate-400" />
          <span className="font-mono tabular-nums">
            CMIP6: {SSP_OPTIONS.find((s) => s.value === scenario.ssp)?.label} ·{" "}
            {PERIOD_OPTIONS.find((p) => p.year === scenario.year)?.label} ·{" "}
            {MONTH_OPTIONS.find((m) => m.month === scenario.month)?.label}
          </span>
        </button>
      </div>

      {/* Expandable CMIP6 Climate Scenario Controls */}
      {scenarioOpen ? (
        <div className="w-[min(560px,calc(100vw-2rem))] rounded border border-slate-800 bg-[#0F1622]/96 p-3.5 text-xs text-slate-200 shadow-xl">
          <div className="flex items-center justify-between gap-2 pb-2.5">
            <div>
              <p className="font-medium text-slate-100">
                CMIP6 Macro-Climate Scenario Controls
              </p>
              <p className="mt-0.5 text-[11px] text-slate-400">
                WorldClim v2.1 downscaled projections (2.5 arc-min ≈ 4.5 km native).
                Scenarios are not deterministic forecasts.
              </p>
            </div>
            <button
              type="button"
              onClick={() => setScenarioOpen(false)}
              className="text-slate-500 hover:text-slate-200"
              aria-label="Close scenario controls"
            >
              <X size={14} />
            </button>
          </div>

          <div className="border-t border-slate-800/80 pt-3">
            <ScenarioSelectors
              value={scenario}
              onChange={onScenarioChange}
              layout="grid"
              ariaPrefix="Explore CMIP6"
            />
          </div>

          {isStaticLstLayerActive ? (
            <p className="mt-3 border-t border-slate-800/80 pt-2.5 text-[11px] text-amber-200/80">
              Note: Changing SSP or GCM updates CMIP6 macro-climate projections in the
              inspector and Macro Heat Hazard layer. The static Track B ΔLST map layer
              reflects 2021–2025 daytime surface-temperature anomaly and does not vary by SSP.
            </p>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
