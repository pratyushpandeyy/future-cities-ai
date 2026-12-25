"use client";

import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { Loader2, MapPin, Search, SlidersHorizontal, X } from "lucide-react";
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
import {
  searchBengaluruLocations,
  type BengaluruSearchResult,
  type BengaluruSearchResultType,
} from "@/lib/api";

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

const RESULT_TYPE_BADGE: Record<BengaluruSearchResultType, string> = {
  ward: "GBA Ward",
  locality: "Locality",
  street: "Street",
  landmark: "Landmark",
  geocoded: "Location",
};

interface MapSearchScenarioBarProps {
  selectedNeighbourhood: string;
  onSelectNeighbourhood: (
    name: string,
    lat: number,
    lon: number,
    meta?: {
      resultType?: BengaluruSearchResultType;
      wardUid?: string | null;
      zoom?: number;
      subtitle?: string;
    },
  ) => void;
  scenario: Cmip6ScenarioSelection;
  onScenarioChange: (next: Cmip6ScenarioSelection) => void;
  isStaticLstLayerActive: boolean;
  searchMatchNote?: string | null;
}

export default function MapSearchScenarioBar({
  selectedNeighbourhood,
  onSelectNeighbourhood,
  scenario,
  onScenarioChange,
  isStaticLstLayerActive,
  searchMatchNote = null,
}: MapSearchScenarioBarProps) {
  const [query, setQuery] = useState("");
  const [dropdownOpen, setDropdownOpen] = useState(false);
  const [scenarioOpen, setScenarioOpen] = useState(false);
  const [remoteResults, setRemoteResults] = useState<BengaluruSearchResult[]>([]);
  const [searching, setSearching] = useState(false);
  const [hasSearchedRemote, setHasSearchedRemote] = useState(false);
  const [highlightedIndex, setHighlightedIndex] = useState<number>(-1);
  const containerRef = useRef<HTMLDivElement | null>(null);

  const trimmed = query.trim();

  // Close dropdown on outside click
  useEffect(() => {
    const handleOutside = (e: MouseEvent) => {
      if (
        containerRef.current &&
        !containerRef.current.contains(e.target as Node)
      ) {
        setDropdownOpen(false);
      }
    };
    document.addEventListener("mousedown", handleOutside);
    return () => document.removeEventListener("mousedown", handleOutside);
  }, []);

  // Debounced multi-source search for arbitrary Bengaluru localities, wards, streets, landmarks
  useEffect(() => {
    if (trimmed.length < 2) {
      setRemoteResults([]);
      setSearching(false);
      setHasSearchedRemote(false);
      setHighlightedIndex(-1);
      return;
    }

    let cancelled = false;
    const controller = new AbortController();
    setSearching(true);

    const timer = window.setTimeout(() => {
      searchBengaluruLocations(trimmed, { signal: controller.signal })
        .then((items) => {
          if (cancelled) return;
          setRemoteResults(items);
          setHasSearchedRemote(true);
          setHighlightedIndex(items.length > 0 ? 0 : -1);
        })
        .catch(() => {
          if (cancelled) return;
          setRemoteResults([]);
          setHasSearchedRemote(true);
          setHighlightedIndex(-1);
        })
        .finally(() => {
          if (!cancelled) setSearching(false);
        });
    }, 200);

    return () => {
      cancelled = true;
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [trimmed]);

  // Quick suggestions shown when input is empty or <2 chars (never a whitelist!)
  const quickSuggestions: BengaluruSearchResult[] = BENGALURU_NEIGHBOURHOODS.filter(
    (n) => !trimmed || n.name.toLowerCase().includes(trimmed.toLowerCase()),
  ).map((n) => ({
    id: `quick:${n.name}`,
    name: n.name,
    subtitle: "Quick suggestion · Bengaluru",
    latitude: n.lat,
    longitude: n.lon,
    resultType: "locality" as const,
    provider: "quick_suggestion" as const,
    zoom: 13.5,
  }));

  const displayedItems: BengaluruSearchResult[] =
    trimmed.length >= 2
      ? remoteResults.length > 0
        ? remoteResults
        : !searching && hasSearchedRemote
          ? quickSuggestions
          : quickSuggestions
      : quickSuggestions;

  const commitSelection = (item: BengaluruSearchResult) => {
    onSelectNeighbourhood(item.name, item.latitude, item.longitude, {
      resultType: item.resultType,
      wardUid: item.wardUid ?? null,
      zoom: item.zoom,
      subtitle: item.subtitle,
    });
    setQuery(item.name);
    setDropdownOpen(false);
    setHighlightedIndex(-1);
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (!dropdownOpen && (e.key === "ArrowDown" || e.key === "Enter")) {
      setDropdownOpen(true);
      return;
    }
    if (e.key === "Escape") {
      setDropdownOpen(false);
      return;
    }
    if (e.key === "ArrowDown") {
      e.preventDefault();
      if (displayedItems.length > 0) {
        setHighlightedIndex((prev) => (prev + 1) % displayedItems.length);
      }
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      if (displayedItems.length > 0) {
        setHighlightedIndex((prev) =>
          prev <= 0 ? displayedItems.length - 1 : prev - 1,
        );
      }
    } else if (e.key === "Enter") {
      e.preventDefault();
      const target =
        highlightedIndex >= 0 && highlightedIndex < displayedItems.length
          ? displayedItems[highlightedIndex]
          : displayedItems[0];
      if (target) {
        commitSelection(target);
      }
    }
  };

  return (
    <div className="pointer-events-auto absolute left-4 top-4 z-40 flex max-w-[calc(100%-2rem)] flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2">
        {/* Arbitrary Bengaluru locality, ward, street & landmark search */}
        <div ref={containerRef} className="relative w-72 sm:w-80">
          <div className="flex items-center gap-2 rounded border border-slate-800 bg-[#0B111A]/95 px-3 py-2 text-xs text-slate-200 focus-within:border-emerald-500/50">
            {searching ? (
              <Loader2 size={14} className="shrink-0 animate-spin text-emerald-400" />
            ) : (
              <Search size={14} className="shrink-0 text-slate-500" />
            )}
            <input
              type="text"
              value={query}
              onFocus={() => setDropdownOpen(true)}
              onChange={(e) => {
                setQuery(e.target.value);
                setDropdownOpen(true);
              }}
              onKeyDown={handleKeyDown}
              placeholder={
                selectedNeighbourhood ||
                "Search any Bengaluru locality, ward, road..."
              }
              className="w-full bg-transparent text-xs text-slate-100 placeholder:text-slate-500 focus:outline-none"
              aria-label="Search Bengaluru locality, ward, or street"
              aria-expanded={dropdownOpen}
              aria-autocomplete="list"
            />
            {query ? (
              <button
                type="button"
                onClick={() => {
                  setQuery("");
                  setRemoteResults([]);
                  setHasSearchedRemote(false);
                }}
                className="text-slate-500 hover:text-slate-200"
                aria-label="Clear search"
              >
                <X size={13} />
              </button>
            ) : null}
          </div>

          {dropdownOpen ? (
            <div
              role="listbox"
              aria-label="Bengaluru search results"
              className="absolute left-0 right-0 top-full z-40 mt-1 max-h-72 overflow-y-auto rounded border border-slate-800 bg-[#0F1622] py-1 shadow-2xl"
            >
              {trimmed.length < 2 ? (
                <p className="px-3 py-1 font-mono text-[9px] uppercase tracking-wider text-slate-500">
                  Quick Suggestions · Type any Bengaluru locality
                </p>
              ) : searching && displayedItems.length === 0 ? (
                <p className="px-3 py-2 text-xs text-slate-400">
                  Searching Bengaluru wards &amp; geocoder...
                </p>
              ) : null}

              {displayedItems.length > 0 ? (
                displayedItems.map((item, idx) => (
                  <button
                    key={item.id}
                    type="button"
                    role="option"
                    aria-selected={idx === highlightedIndex}
                    onClick={() => commitSelection(item)}
                    className={`flex w-full items-start justify-between gap-2 px-3 py-2 text-left text-xs transition-colors ${
                      idx === highlightedIndex
                        ? "bg-emerald-950/50 text-slate-50"
                        : "text-slate-300 hover:bg-slate-800/70 hover:text-slate-50"
                    }`}
                  >
                    <span className="flex min-w-0 items-start gap-2">
                      <MapPin
                        size={12}
                        className="mt-0.5 shrink-0 text-emerald-400/80"
                      />
                      <span className="min-w-0">
                        <span className="block truncate font-medium text-slate-100">
                          {item.name}
                        </span>
                        <span className="block truncate text-[10px] text-slate-400">
                          {item.subtitle}
                        </span>
                      </span>
                    </span>
                    <span className="shrink-0 text-right">
                      <span className="block rounded border border-slate-700/80 bg-slate-900 px-1.5 py-0.5 font-mono text-[9px] text-emerald-300/90">
                        {RESULT_TYPE_BADGE[item.resultType]}
                      </span>
                      <span className="mt-0.5 block font-mono text-[9px] tabular-nums text-slate-500">
                        {item.latitude.toFixed(3)}°N, {item.longitude.toFixed(3)}°E
                      </span>
                    </span>
                  </button>
                ))
              ) : !searching && trimmed.length >= 2 ? (
                <p className="px-3 py-2.5 text-xs text-slate-400">
                  No matching Bengaluru location found for &ldquo;{trimmed}&rdquo;.
                </p>
              ) : null}
            </div>
          ) : null}
        </div>

        {/* Toggle CMIP6 Climate Scenario Bar */}
        <button
          type="button"
          onClick={() => setScenarioOpen((v) => !v)}
          className={`flex items-center gap-2 rounded border px-3 py-2 text-xs font-medium transition-colors ${
            scenarioOpen
              ? "border-emerald-500/40 bg-[#151F2E] text-slate-100"
              : "border-slate-800 bg-[#0B111A]/95 text-slate-300 hover:border-slate-700 hover:text-slate-100"
          }`}
        >
          <SlidersHorizontal size={13} className="text-emerald-400/80" />
          <span className="font-mono tabular-nums">
            CMIP6: {SSP_OPTIONS.find((s) => s.value === scenario.ssp)?.label} ·{" "}
            {PERIOD_OPTIONS.find((p) => p.year === scenario.year)?.label} ·{" "}
            {MONTH_OPTIONS.find((m) => m.month === scenario.month)?.label}
          </span>
        </button>
      </div>

      {searchMatchNote ? (
        <div className="inline-flex w-fit items-center gap-1.5 rounded border border-emerald-500/25 bg-[#0B111A]/90 px-2.5 py-1 text-[10px] text-emerald-200/90">
          <MapPin size={10} className="text-emerald-400" />
          <span>{searchMatchNote}</span>
        </div>
      ) : null}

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
