"use client";

import {
  Suspense,
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { usePathname, useSearchParams } from "next/navigation";
import {
  DEFAULT_CMIP6_SCENARIO,
  mergeScenarioIntoSearchParams,
  parseScenarioFromSearchParams,
  scenariosEqual,
  type Cmip6ScenarioSelection,
} from "./scenarioConfig";

export interface ScenarioContextValue {
  scenario: Cmip6ScenarioSelection;
  setScenario: (next: Cmip6ScenarioSelection) => void;
  updateScenario: (patch: Partial<Cmip6ScenarioSelection>) => void;
  resetScenario: () => void;
}

const ScenarioContext = createContext<ScenarioContextValue | null>(null);

const SCENARIO_SYNCED_ROUTES = new Set([
  "/explore",
  "/neighbourhood",
  "/insights",
]);

function ScenarioUrlSynchronizer({
  scenario,
  onHydrateFromUrl,
}: {
  scenario: Cmip6ScenarioSelection;
  onHydrateFromUrl: (next: Cmip6ScenarioSelection) => void;
}) {
  const pathname = usePathname();
  const searchParams = useSearchParams();
  // Track Next.js searchParams hydration separately from window.history.replaceState
  // so rapid consecutive control clicks never revert to a stale useSearchParams() snapshot.
  const lastHydratedSearchParamsRef = useRef<string | null>(null);
  const scenarioRef = useRef<Cmip6ScenarioSelection>(scenario);
  scenarioRef.current = scenario;

  // 1. Hydrate shared state ONLY when Next.js route searchParams actually change
  useEffect(() => {
    const queryStr = searchParams.toString();
    if (queryStr === lastHydratedSearchParamsRef.current) {
      return;
    }
    lastHydratedSearchParamsRef.current = queryStr;
    const { scenario: parsed, hasAnyScenarioParam } =
      parseScenarioFromSearchParams(searchParams, scenarioRef.current);
    if (hasAnyScenarioParam && !scenariosEqual(parsed, scenarioRef.current)) {
      onHydrateFromUrl(parsed);
    }
  }, [searchParams, onHydrateFromUrl]);

  // 2. Support browser back/forward navigation (popstate) cleanly
  useEffect(() => {
    if (typeof window === "undefined") return;
    const handlePopState = () => {
      const urlParams = new URLSearchParams(window.location.search);
      const { scenario: parsed, hasAnyScenarioParam } =
        parseScenarioFromSearchParams(urlParams, scenarioRef.current);
      if (hasAnyScenarioParam && !scenariosEqual(parsed, scenarioRef.current)) {
        onHydrateFromUrl(parsed);
      }
    };
    window.addEventListener("popstate", handlePopState);
    return () => window.removeEventListener("popstate", handlePopState);
  }, [onHydrateFromUrl]);

  // 3. Keep URL query params synchronized on scenario-aware routes without full reload
  useEffect(() => {
    if (typeof window === "undefined") return;
    if (!SCENARIO_SYNCED_ROUTES.has(pathname)) return;

    const current = new URLSearchParams(window.location.search);
    const merged = mergeScenarioIntoSearchParams(current, scenario);
    const nextSearch = merged.toString();
    const currentSearch = current.toString();

    if (nextSearch !== currentSearch) {
      const nextUrl = `${pathname}${nextSearch ? `?${nextSearch}` : ""}${window.location.hash}`;
      window.history.replaceState(window.history.state, "", nextUrl);
    }
  }, [pathname, scenario]);

  return null;
}

export function ScenarioProvider({
  children,
  initialScenario = DEFAULT_CMIP6_SCENARIO,
}: {
  children: ReactNode;
  initialScenario?: Cmip6ScenarioSelection;
}) {
  const [scenario, setScenarioState] =
    useState<Cmip6ScenarioSelection>(initialScenario);

  const setScenario = useCallback((next: Cmip6ScenarioSelection) => {
    setScenarioState((prev) => (scenariosEqual(prev, next) ? prev : next));
  }, []);

  const updateScenario = useCallback(
    (patch: Partial<Cmip6ScenarioSelection>) => {
      setScenarioState((prev) => {
        const next = { ...prev, ...patch };
        return scenariosEqual(prev, next) ? prev : next;
      });
    },
    [],
  );

  const resetScenario = useCallback(() => {
    setScenarioState(DEFAULT_CMIP6_SCENARIO);
  }, []);

  const value = useMemo<ScenarioContextValue>(
    () => ({
      scenario,
      setScenario,
      updateScenario,
      resetScenario,
    }),
    [scenario, setScenario, updateScenario, resetScenario],
  );

  return (
    <ScenarioContext.Provider value={value}>
      <Suspense fallback={null}>
        <ScenarioUrlSynchronizer
          scenario={scenario}
          onHydrateFromUrl={setScenario}
        />
      </Suspense>
      {children}
    </ScenarioContext.Provider>
  );
}

export function useScenario(): ScenarioContextValue {
  const ctx = useContext(ScenarioContext);
  if (!ctx) {
    throw new Error("useScenario must be used within a ScenarioProvider");
  }
  return ctx;
}
