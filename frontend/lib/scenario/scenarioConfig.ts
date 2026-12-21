/**
 * Canonical CMIP6 climate scenario types, option tables, validation,
 * URL query-parameter helpers, and API parameter mappers shared across
 * Future Cities AI routes.
 */

export type Cmip6Ssp = "ssp126" | "ssp245" | "ssp370" | "ssp585";
export type Cmip6Model =
  | "ensemble_median"
  | "MPI-ESM1-2-HR"
  | "MIROC6"
  | "CNRM-CM6-1";

export interface Cmip6ScenarioSelection {
  ssp: Cmip6Ssp;
  model: Cmip6Model;
  year: number;
  month: number;
}

export const BENGALURU_NEIGHBOURHOODS = [
  { name: "Bengaluru Central", lat: 12.9716, lon: 77.5946 },
  { name: "Whitefield", lat: 12.9698, lon: 77.7499 },
  { name: "Koramangala", lat: 12.9352, lon: 77.6245 },
  { name: "Indiranagar", lat: 12.9784, lon: 77.6408 },
  { name: "Jayanagar", lat: 12.9308, lon: 77.5838 },
  { name: "Hebbal", lat: 13.0358, lon: 77.597 },
  { name: "Electronic City", lat: 12.8399, lon: 77.677 },
  { name: "Yelahanka", lat: 13.1007, lon: 77.5963 },
  { name: "Bellandur", lat: 12.9259, lon: 77.6762 },
  { name: "Malleshwaram", lat: 13.0031, lon: 77.5643 },
] as const;

export const SSP_OPTIONS: { value: Cmip6Ssp; label: string }[] = [
  { value: "ssp126", label: "SSP1-2.6" },
  { value: "ssp245", label: "SSP2-4.5" },
  { value: "ssp370", label: "SSP3-7.0" },
  { value: "ssp585", label: "SSP5-8.5" },
];

export const MODEL_OPTIONS: { value: Cmip6Model; label: string }[] = [
  { value: "ensemble_median", label: "3-GCM Ensemble Median" },
  { value: "MPI-ESM1-2-HR", label: "MPI-ESM1-2-HR" },
  { value: "MIROC6", label: "MIROC6" },
  { value: "CNRM-CM6-1", label: "CNRM-CM6-1" },
];

export const PERIOD_OPTIONS = [
  { year: 2030, label: "2021–2040" },
  { year: 2050, label: "2041–2060" },
  { year: 2070, label: "2061–2080" },
  { year: 2090, label: "2081–2100" },
] as const;

export const MONTH_OPTIONS = [
  { month: 1, label: "Jan" },
  { month: 2, label: "Feb" },
  { month: 3, label: "Mar" },
  { month: 4, label: "Apr" },
  { month: 5, label: "May" },
  { month: 6, label: "Jun" },
  { month: 7, label: "Jul" },
  { month: 8, label: "Aug" },
  { month: 9, label: "Sep" },
  { month: 10, label: "Oct" },
  { month: 11, label: "Nov" },
  { month: 12, label: "Dec" },
] as const;

export const DEFAULT_CMIP6_SCENARIO: Cmip6ScenarioSelection = {
  ssp: "ssp245",
  model: "ensemble_median",
  year: 2050,
  month: 4,
};

const VALID_SSPS = new Set<string>(SSP_OPTIONS.map((o) => o.value));
const VALID_MODELS = new Set<string>(MODEL_OPTIONS.map((o) => o.value));
const VALID_YEARS = new Set<number>(PERIOD_OPTIONS.map((o) => o.year));

export function monthToSeason(
  month: number,
): "Spring" | "Summer" | "Monsoon" | "Winter" {
  if (month >= 3 && month <= 5) return "Spring";
  if (month >= 6 && month <= 9) return "Monsoon";
  if (month === 12 || month <= 2) return "Winter";
  return "Summer";
}

export function sspToWarming(ssp: Cmip6Ssp): number {
  if (ssp === "ssp126") return 1.7;
  if (ssp === "ssp245") return 2.4;
  if (ssp === "ssp370") return 3.1;
  return 3.8;
}

/**
 * Convert UI climate-model selection to the backend API parameter.
 * `"ensemble_median"` maps to `undefined` so the backend returns the
 * 3-GCM subset ensemble median and spread.
 */
export function resolveClimateModelParam(
  model: Cmip6Model,
): string | undefined {
  return model === "ensemble_median" ? undefined : model;
}

/**
 * Parse and strictly validate CMIP6 scenario fields from URL query parameters.
 * Any missing or invalid parameter falls back to `fallback` (defaulting to
 * `DEFAULT_CMIP6_SCENARIO`).
 */
export function parseScenarioFromSearchParams(
  params: Pick<URLSearchParams, "get">,
  fallback: Cmip6ScenarioSelection = DEFAULT_CMIP6_SCENARIO,
): {
  scenario: Cmip6ScenarioSelection;
  hasAnyScenarioParam: boolean;
} {
  const rawSsp = params.get("ssp");
  const rawModel = params.get("model");
  const rawYear = params.get("year");
  const rawMonth = params.get("month");

  const hasAnyScenarioParam =
    rawSsp !== null ||
    rawModel !== null ||
    rawYear !== null ||
    rawMonth !== null;

  const normalizedSsp = rawSsp?.trim().toLowerCase() ?? "";
  const ssp: Cmip6Ssp = VALID_SSPS.has(normalizedSsp)
    ? (normalizedSsp as Cmip6Ssp)
    : fallback.ssp;

  const trimmedModel = rawModel?.trim() ?? "";
  const model: Cmip6Model = VALID_MODELS.has(trimmedModel)
    ? (trimmedModel as Cmip6Model)
    : fallback.model;

  const parsedYear = rawYear !== null ? Number(rawYear) : Number.NaN;
  const year =
    Number.isInteger(parsedYear) && VALID_YEARS.has(parsedYear)
      ? parsedYear
      : fallback.year;

  const parsedMonth = rawMonth !== null ? Number(rawMonth) : Number.NaN;
  const month =
    Number.isInteger(parsedMonth) && parsedMonth >= 1 && parsedMonth <= 12
      ? parsedMonth
      : fallback.month;

  return {
    scenario: { ssp, model, year, month },
    hasAnyScenarioParam,
  };
}

/**
 * Merge a validated scenario into existing URLSearchParams while preserving
 * unrelated route parameters (e.g. `cell`, `name`).
 */
export function mergeScenarioIntoSearchParams(
  existing: URLSearchParams | string,
  scenario: Cmip6ScenarioSelection,
): URLSearchParams {
  const next = new URLSearchParams(
    typeof existing === "string" ? existing : existing.toString(),
  );
  next.set("ssp", scenario.ssp);
  next.set("model", scenario.model);
  next.set("year", String(scenario.year));
  next.set("month", String(scenario.month));
  return next;
}

export function scenariosEqual(
  a: Cmip6ScenarioSelection,
  b: Cmip6ScenarioSelection,
): boolean {
  return (
    a.ssp === b.ssp &&
    a.model === b.model &&
    a.year === b.year &&
    a.month === b.month
  );
}

export function buildAdvisorScenarioKey(
  route: string,
  scopeId: string,
  primary: Cmip6ScenarioSelection,
  comparison?: Cmip6ScenarioSelection | null,
): string {
  const base = `${route}:${scopeId}:${primary.ssp}:${primary.model}:${primary.year}:${primary.month}`;
  if (!comparison) {
    return base;
  }
  return `${base}:vs:${comparison.ssp}:${comparison.model}:${comparison.year}:${comparison.month}`;
}
