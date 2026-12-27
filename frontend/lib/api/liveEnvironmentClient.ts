/**
 * Typed frontend clients for live environmental intelligence and Bengaluru
 * CMIP6 deployment climate endpoints:
 * - GET /api/environment/current
 * - GET /api/environment/bengaluru/cells
 * - GET /api/urban-climate
 */

import {
  fetchBackendJson,
  type ApiRequestOptions,
} from "./config";
import type {
  BengaluruH3LiveEnvironmentResponse,
  LiveEnvironmentCurrentResponse,
  UrbanAccessibilityGridCellScore,
  UrbanAccessibilityGridScoresResponse,
  UrbanClimateCellFeatures,
  UrbanClimateResponse,
  UrbanGridCell,
  UrbanVulnerabilityGridCellScore,
  UrbanVulnerabilityGridScoresResponse,
} from "./types";

const DEFAULT_LIVE_ENV_TTL_MS = 60 * 1000;
const DEFAULT_URBAN_CLIMATE_TTL_MS = 5 * 60 * 1000;

export interface FetchCurrentEnvironmentParams {
  latitude?: number;
  longitude?: number;
  h3Index?: string;
  neighbourhood?: string;
  forceRefresh?: boolean;
}

export interface FetchBengaluruCellsLiveEnvParams {
  h3Indices?: string[];
  neighbourhood?: string;
  forceRefresh?: boolean;
}

export interface FetchUrbanClimateParams {
  location?: string;
  year: number;
  scenario?: "ssp126" | "ssp245" | "ssp370" | "ssp585" | string;
  model?: string | null;
  warmingLevel?: number;
  season?: string;
  month?: number;
  h3Resolution?: number;
  limit?: number;
  h3Index?: string;
  compact?: boolean;
}

export async function fetchCurrentEnvironment(
  params: FetchCurrentEnvironmentParams,
  options: ApiRequestOptions = {},
): Promise<LiveEnvironmentCurrentResponse> {
  const query = new URLSearchParams();
  if (params.h3Index) {
    query.set("h3_index", params.h3Index);
  } else if (params.neighbourhood) {
    query.set("neighbourhood", params.neighbourhood);
  } else if (params.latitude !== undefined && params.longitude !== undefined) {
    query.set("latitude", String(params.latitude));
    query.set("longitude", String(params.longitude));
  }
  if (params.forceRefresh) {
    query.set("force_refresh", "true");
  }

  return fetchBackendJson<LiveEnvironmentCurrentResponse>(
    `/api/environment/current?${query.toString()}`,
    { method: "GET" },
    {
      cacheTtlMs: params.forceRefresh ? 0 : DEFAULT_LIVE_ENV_TTL_MS,
      bypassCache: Boolean(params.forceRefresh),
      ...options,
    },
  );
}

export async function fetchBengaluruCellsLiveEnvironment(
  params: FetchBengaluruCellsLiveEnvParams,
  options: ApiRequestOptions = {},
): Promise<BengaluruH3LiveEnvironmentResponse> {
  const query = new URLSearchParams();
  if (params.h3Indices && params.h3Indices.length > 0) {
    query.set("h3_indices", params.h3Indices.slice(0, 25).join(","));
  }
  if (params.neighbourhood) {
    query.set("neighbourhood", params.neighbourhood);
  }
  if (params.forceRefresh) {
    query.set("force_refresh", "true");
  }

  return fetchBackendJson<BengaluruH3LiveEnvironmentResponse>(
    `/api/environment/bengaluru/cells?${query.toString()}`,
    { method: "GET" },
    {
      cacheTtlMs: params.forceRefresh ? 0 : DEFAULT_LIVE_ENV_TTL_MS,
      bypassCache: Boolean(params.forceRefresh),
      ...options,
    },
  );
}

function hydrateCompactClimateResponse(resp: UrbanClimateResponse): UrbanClimateResponse {
  if (!resp.compact || !resp.compact_cells || resp.cell_features.length > 0) {
    return resp;
  }
  const prov = resp.metric_provenance ?? {};
  const makeFeature = (
    cellId: string,
    key: string,
    val: number | null | undefined,
    unavailSet: Set<string>,
    ensMin?: number | null,
    ensMax?: number | null,
  ) => {
    const base = (prov[key] ?? {}) as Record<string, unknown>;
    const unavailable = unavailSet.has(key) || val === null || val === undefined;
    return {
      provider: String(base.provider ?? "worldclim"),
      dataset: (base.dataset as string | null) ?? null,
      variable: String(base.variable ?? key),
      unit: (base.unit as string | null) ?? null,
      scenario: (base.scenario as string | null) ?? resp.resolved_ssp ?? null,
      model: (base.model as string | null) ?? resp.model ?? null,
      requested_year: Number(base.requested_year ?? resp.year ?? 2050),
      resolved_climate_period:
        (base.resolved_climate_period as string | null) ?? resp.resolved_climate_period ?? null,
      climatological_period:
        (base.climatological_period as string | null) ?? resp.resolved_climate_period ?? null,
      month: (base.month as number | null) ?? resp.month ?? null,
      native_spatial_resolution:
        (base.native_spatial_resolution as string | null) ??
        resp.climate_native_resolution ??
        null,
      h3_resolution: Number(base.h3_resolution ?? resp.h3_resolution ?? 8),
      grid_cell_id: cellId,
      source_path: (base.source_path as string | null) ?? null,
      retrieval_mode: String(base.retrieval_mode ?? "deployment_asset"),
      sampling_method: String(base.sampling_method ?? resp.climate_sampling_method ?? "h3_centroid"),
      confidence: String(base.confidence ?? "medium"),
      fallback: Boolean(base.fallback ?? false),
      method: (base.method as string | null) ?? null,
      is_ensemble: Boolean(base.is_ensemble ?? false),
      gcm_count: (base.gcm_count as number | null) ?? null,
      models_used: (base.models_used as string[] | undefined) ?? [],
      ensemble_label: (base.ensemble_label as string | null) ?? null,
      value: unavailable ? null : val,
      unavailable,
      ...(ensMin !== undefined ? { ensemble_min: ensMin } : {}),
      ...(ensMax !== undefined ? { ensemble_max: ensMax } : {}),
      ...(Boolean(base.is_ensemble) && !unavailable ? { ensemble_median: val } : {}),
    };
  };

  const hydrated: UrbanClimateCellFeatures[] = resp.compact_cells.map((c) => {
    const unavail = new Set(c.unavailable_metrics ?? []);
    return {
      h3_cell_id: c.h3_cell_id,
      centroid_latitude: c.centroid_latitude,
      centroid_longitude: c.centroid_longitude,
      future_tmax_c: makeFeature(c.h3_cell_id, "future_tmax_c", c.future_tmax_c, unavail, c.tmax_ensemble_min, c.tmax_ensemble_max),
      future_tmin_c: makeFeature(c.h3_cell_id, "future_tmin_c", c.future_tmin_c, unavail, c.tmin_ensemble_min, c.tmin_ensemble_max),
      future_precipitation_mm: makeFeature(c.h3_cell_id, "future_precipitation_mm", c.future_precipitation_mm, unavail, c.prec_ensemble_min, c.prec_ensemble_max),
      daytime_heat_exposure: makeFeature(c.h3_cell_id, "daytime_heat_exposure", c.daytime_heat_exposure, unavail),
      nighttime_heat_exposure: makeFeature(c.h3_cell_id, "nighttime_heat_exposure", c.nighttime_heat_exposure, unavail),
      thermal_range: makeFeature(c.h3_cell_id, "thermal_range", c.thermal_range, unavail),
      precipitation_exposure: makeFeature(c.h3_cell_id, "precipitation_exposure", c.precipitation_exposure, unavail),
      precipitation_change_pct: makeFeature(c.h3_cell_id, "precipitation_change_pct", c.precipitation_change_pct, unavail),
    };
  });

  return {
    ...resp,
    cell_features: hydrated,
  };
}

export async function fetchUrbanClimateDeployment(
  params: FetchUrbanClimateParams,
  options: ApiRequestOptions = {},
): Promise<UrbanClimateResponse> {
  const query = new URLSearchParams();
  query.set("location", params.location ?? "bengaluru");
  query.set("year", String(params.year));
  if (params.scenario) {
    query.set("scenario", params.scenario);
  }
  if (params.model) {
    query.set("model", params.model);
  }
  if (params.warmingLevel !== undefined) {
    query.set("warming_level", String(params.warmingLevel));
  }
  if (params.season) {
    query.set("season", params.season);
  }
  if (params.month !== undefined) {
    query.set("month", String(params.month));
  }
  if (params.h3Resolution !== undefined) {
    query.set("h3_resolution", String(params.h3Resolution));
  }
  if (params.h3Index) {
    query.set("h3_index", params.h3Index);
  } else if (params.limit !== undefined) {
    query.set("limit", String(params.limit));
  }
  // Automatically use compact wire format for bulk multi-cell requests unless explicitly disabled
  const useCompact =
    params.compact !== undefined
      ? params.compact
      : !params.h3Index && (params.limit === undefined || params.limit > 1);
  if (useCompact) {
    query.set("compact", "true");
  }

  const raw = await fetchBackendJson<UrbanClimateResponse>(
    `/api/urban-climate?${query.toString()}`,
    { method: "GET" },
    {
      cacheTtlMs: DEFAULT_URBAN_CLIMATE_TTL_MS,
      ...options,
    },
  );
  return hydrateCompactClimateResponse(raw);
}

const TMAX_NORM_MIN_C = 24.0;
const TMAX_NORM_MAX_C = 44.0;
const TMIN_NORM_MIN_C = 14.0;
const TMIN_NORM_MAX_C = 30.0;

function linearNormClamped(value: number, lo: number, hi: number): number {
  if (hi <= lo) return 0;
  return Math.max(0, Math.min(1, (value - lo) / (hi - lo)));
}

/**
 * Exact client-side equivalent of backend `compute_heat_hazard_index()`
 * (`urban_vulnerability.py`):
 *   100 * (0.60 * norm(future_tmax_c, 24.0, 44.0) + 0.40 * norm(future_tmin_c, 14.0, 30.0))
 * Renormalizes over available input if only one of Tmax/Tmin is present;
 * returns `{ score: null, unavailable: true }` when neither is available (never 0).
 */
export function computeCmip6HeatHazardScore(
  cell: UrbanClimateCellFeatures | null | undefined,
): { score: number | null; unavailable: boolean } {
  const tmaxFeat = cell?.future_tmax_c;
  const tminFeat = cell?.future_tmin_c;

  const tmaxVal =
    tmaxFeat &&
    !tmaxFeat.unavailable &&
    tmaxFeat.value !== null &&
    tmaxFeat.value !== undefined &&
    Number.isFinite(tmaxFeat.value)
      ? tmaxFeat.value
      : null;

  const tminVal =
    tminFeat &&
    !tminFeat.unavailable &&
    tminFeat.value !== null &&
    tminFeat.value !== undefined &&
    Number.isFinite(tminFeat.value)
      ? tminFeat.value
      : null;

  if (tmaxVal === null && tminVal === null) {
    return { score: null, unavailable: true };
  }

  let weightedSum = 0;
  let weightTotal = 0;
  if (tmaxVal !== null) {
    weightedSum += 0.6 * linearNormClamped(tmaxVal, TMAX_NORM_MIN_C, TMAX_NORM_MAX_C);
    weightTotal += 0.6;
  }
  if (tminVal !== null) {
    weightedSum += 0.4 * linearNormClamped(tminVal, TMIN_NORM_MIN_C, TMIN_NORM_MAX_C);
    weightTotal += 0.4;
  }

  const normalized = Math.max(0, Math.min(1, weightedSum / weightTotal));
  return {
    score: Math.round(normalized * 10000) / 100,
    unavailable: false,
  };
}

export interface JoinedClimateHazardPolygonRecord {
  h3_cell_id: string;
  polygon: [number, number][];
  score: number;
  unavailable: boolean;
  future_tmax_c: number | null;
  future_tmin_c: number | null;
}

/**
 * Join the canonical Bengaluru H3 grid polygons to `/api/urban-climate` features
 * strictly by exact `h3_cell_id`. Missing or unavailable cells are explicitly
 * marked `unavailable: true` and never turned into 0.0.
 */
export function joinUrbanGridWithClimateHeatHazard(
  gridCells: UrbanGridCell[],
  climateResponse: UrbanClimateResponse | null | undefined,
): {
  records: JoinedClimateHazardPolygonRecord[];
  totalPolygons: number;
  validRendered: number;
  unavailableRendered: number;
  unmatchedClimateCells: number;
} {
  const climateById = new Map<string, UrbanClimateCellFeatures>();
  if (climateResponse?.cell_features) {
    for (const cf of climateResponse.cell_features) {
      if (cf.h3_cell_id) {
        climateById.set(cf.h3_cell_id, cf);
      }
    }
  }

  const seenGridIds = new Set<string>();
  const records: JoinedClimateHazardPolygonRecord[] = [];
  let validRendered = 0;
  let unavailableRendered = 0;

  for (const cell of gridCells) {
    if (seenGridIds.has(cell.h3_cell_id)) {
      continue;
    }
    seenGridIds.add(cell.h3_cell_id);

    const cf = climateById.get(cell.h3_cell_id);
    const evaluated = computeCmip6HeatHazardScore(cf);
    if (!evaluated.unavailable && evaluated.score !== null) {
      validRendered += 1;
      records.push({
        h3_cell_id: cell.h3_cell_id,
        polygon: cell.polygon,
        score: evaluated.score,
        unavailable: false,
        future_tmax_c:
          cf?.future_tmax_c && !cf.future_tmax_c.unavailable
            ? (cf.future_tmax_c.value ?? null)
            : null,
        future_tmin_c:
          cf?.future_tmin_c && !cf.future_tmin_c.unavailable
            ? (cf.future_tmin_c.value ?? null)
            : null,
      });
    } else {
      unavailableRendered += 1;
      records.push({
        h3_cell_id: cell.h3_cell_id,
        polygon: cell.polygon,
        score: 0,
        unavailable: true,
        future_tmax_c: null,
        future_tmin_c: null,
      });
    }
  }

  let unmatchedClimateCells = 0;
  for (const h3Id of climateById.keys()) {
    if (!seenGridIds.has(h3Id)) {
      unmatchedClimateCells += 1;
    }
  }

  return {
    records,
    totalPolygons: records.length,
    validRendered,
    unavailableRendered,
    unmatchedClimateCells,
  };
}

export type FullGridVulnerabilityLayerKey =
  | "composite_heat_vulnerability"
  | "heat_sensitivity_proxy"
  | "green_cooling_capacity"
  | "population_exposure";

export interface FetchUrbanVulnerabilityGridScoresParams {
  location?: string;
  year: number;
  scenario?: "ssp126" | "ssp245" | "ssp370" | "ssp585" | string;
  model?: string | null;
  month?: number;
  season?: string;
  h3Resolution?: number;
  limit?: number;
  h3Index?: string;
}

export async function fetchUrbanVulnerabilityGridScores(
  params: FetchUrbanVulnerabilityGridScoresParams,
  options: ApiRequestOptions = {},
): Promise<UrbanVulnerabilityGridScoresResponse> {
  const query = new URLSearchParams();
  query.set("location", params.location ?? "bengaluru");
  query.set("year", String(params.year));
  if (params.scenario) {
    query.set("scenario", params.scenario);
  }
  if (params.model) {
    query.set("model", params.model);
  }
  if (params.month !== undefined) {
    query.set("month", String(params.month));
  }
  if (params.season) {
    query.set("season", params.season);
  }
  if (params.h3Resolution !== undefined) {
    query.set("h3_resolution", String(params.h3Resolution));
  }
  if (params.h3Index) {
    query.set("h3_index", params.h3Index);
  } else if (params.limit !== undefined) {
    query.set("limit", String(params.limit));
  }

  return fetchBackendJson<UrbanVulnerabilityGridScoresResponse>(
    `/api/urban-vulnerability/grid-scores?${query.toString()}`,
    { method: "GET" },
    {
      cacheTtlMs: DEFAULT_URBAN_CLIMATE_TTL_MS,
      ...options,
    },
  );
}

export function indexVulnerabilityGridScoresByH3(
  response: UrbanVulnerabilityGridScoresResponse | null | undefined,
): Map<string, UrbanVulnerabilityGridCellScore> {
  const map = new Map<string, UrbanVulnerabilityGridCellScore>();
  if (!response?.cells) {
    return map;
  }
  for (const cell of response.cells) {
    if (cell.h3_cell_id) {
      map.set(cell.h3_cell_id, cell);
    }
  }
  return map;
}

export interface JoinedVulnerabilityPolygonRecord {
  h3_cell_id: string;
  polygon: [number, number][];
  score: number;
  unavailable: boolean;
}

/**
 * Join canonical H3 grid polygons to compact vulnerability grid-scores strictly
 * by exact `h3_cell_id`. Missing or null layer scores remain explicitly
 * `unavailable: true` and are never converted to 0.0.
 */
export function joinUrbanGridWithVulnerabilityScores(
  gridCells: UrbanGridCell[],
  gridScoresResponse: UrbanVulnerabilityGridScoresResponse | null | undefined,
  layer: FullGridVulnerabilityLayerKey,
): {
  records: JoinedVulnerabilityPolygonRecord[];
  directionality: "vulnerability" | "resilience";
  totalPolygons: number;
  validRendered: number;
  unavailableRendered: number;
  unmatchedScoreCells: number;
} {
  const scoresById = indexVulnerabilityGridScoresByH3(gridScoresResponse);
  const directionality: "vulnerability" | "resilience" =
    layer === "green_cooling_capacity" ? "resilience" : "vulnerability";

  const seenGridIds = new Set<string>();
  const records: JoinedVulnerabilityPolygonRecord[] = [];
  let validRendered = 0;
  let unavailableRendered = 0;

  for (const cell of gridCells) {
    if (seenGridIds.has(cell.h3_cell_id)) {
      continue;
    }
    seenGridIds.add(cell.h3_cell_id);

    const rec = scoresById.get(cell.h3_cell_id);
    let rawScore: number | null = null;
    if (rec) {
      if (layer === "composite_heat_vulnerability") {
        rawScore = rec.composite_vulnerability_score;
      } else if (layer === "heat_sensitivity_proxy") {
        rawScore = rec.heat_sensitivity_score;
      } else if (layer === "green_cooling_capacity") {
        rawScore = rec.green_cooling_score;
      } else if (layer === "population_exposure") {
        rawScore = rec.population_exposure_score;
      }
    }

    if (rawScore !== null && rawScore !== undefined && Number.isFinite(rawScore)) {
      validRendered += 1;
      records.push({
        h3_cell_id: cell.h3_cell_id,
        polygon: cell.polygon,
        score: rawScore,
        unavailable: false,
      });
    } else {
      unavailableRendered += 1;
      records.push({
        h3_cell_id: cell.h3_cell_id,
        polygon: cell.polygon,
        score: 0,
        unavailable: true,
      });
    }
  }

  let unmatchedScoreCells = 0;
  for (const h3Id of scoresById.keys()) {
    if (!seenGridIds.has(h3Id)) {
      unmatchedScoreCells += 1;
    }
  }

  return {
    records,
    directionality,
    totalPolygons: records.length,
    validRendered,
    unavailableRendered,
    unmatchedScoreCells,
  };
}

const DEFAULT_ACCESSIBILITY_TTL_MS = 10 * 60 * 1000;

export interface FetchUrbanAccessibilityGridScoresParams {
  location?: string;
  h3Resolution?: number;
  limit?: number;
  h3Index?: string;
}

export async function fetchUrbanAccessibilityGridScores(
  params: FetchUrbanAccessibilityGridScoresParams = {},
  options: ApiRequestOptions = {},
): Promise<UrbanAccessibilityGridScoresResponse> {
  const query = new URLSearchParams();
  query.set("location", params.location ?? "bengaluru");
  query.set("h3_resolution", String(params.h3Resolution ?? 8));
  if (params.h3Index) {
    query.set("h3_index", params.h3Index);
  } else if (params.limit !== undefined) {
    query.set("limit", String(params.limit));
  }

  return fetchBackendJson<UrbanAccessibilityGridScoresResponse>(
    `/api/urban-accessibility/grid-scores?${query.toString()}`,
    { method: "GET" },
    {
      cacheTtlMs: DEFAULT_ACCESSIBILITY_TTL_MS,
      ...options,
    },
  );
}

export function indexAccessibilityGridScoresByH3(
  response: UrbanAccessibilityGridScoresResponse | null | undefined,
): Map<string, UrbanAccessibilityGridCellScore> {
  const map = new Map<string, UrbanAccessibilityGridCellScore>();
  if (!response?.cells) {
    return map;
  }
  for (const cell of response.cells) {
    if (cell.h3_cell_id) {
      map.set(cell.h3_cell_id, cell);
    }
  }
  return map;
}

export type AccessibilitySublayerKey =
  | "overall"
  | "park"
  | "healthcare"
  | "connectivity";

export interface JoinedAccessibilityPolygonRecord {
  h3_cell_id: string;
  polygon: [number, number][];
  score: number;
  unavailable: boolean;
  status: string;
  score_completeness: "complete" | "partial" | "unavailable";
  raw_walk_m?: number | null;
}

/**
 * Join canonical H3 grid polygons to precomputed walking-network accessibility
 * scores (or individual sub-metrics: park walk, healthcare walk, street connectivity)
 * strictly by exact `h3_cell_id`. Unmapped or disconnected cells remain explicitly
 * `unavailable: true` and are never converted to 0.0.
 */
export function joinUrbanGridWithAccessibilityScores(
  gridCells: UrbanGridCell[],
  accessibilityResponse: UrbanAccessibilityGridScoresResponse | null | undefined,
  sublayer: AccessibilitySublayerKey = "overall",
): {
  records: JoinedAccessibilityPolygonRecord[];
  directionality: "resilience";
  totalPolygons: number;
  validRendered: number;
  unavailableRendered: number;
  unmatchedAccessibilityCells: number;
} {
  const byId = indexAccessibilityGridScoresByH3(accessibilityResponse);
  const seenGridIds = new Set<string>();
  const records: JoinedAccessibilityPolygonRecord[] = [];
  let validRendered = 0;
  let unavailableRendered = 0;

  for (const cell of gridCells) {
    if (seenGridIds.has(cell.h3_cell_id)) {
      continue;
    }
    seenGridIds.add(cell.h3_cell_id);

    const rec = byId.get(cell.h3_cell_id);
    let resolvedScore: number | null = null;
    let rawWalkM: number | null = null;

    if (rec) {
      if (sublayer === "overall") {
        if (
          rec.status === "ok" &&
          rec.network_accessibility_score !== null &&
          Number.isFinite(rec.network_accessibility_score)
        ) {
          resolvedScore = rec.network_accessibility_score;
        }
      } else if (sublayer === "connectivity") {
        if (
          rec.network_connectivity_score !== null &&
          Number.isFinite(rec.network_connectivity_score)
        ) {
          resolvedScore = rec.network_connectivity_score;
        }
      } else if (sublayer === "park") {
        if (
          rec.park_available &&
          rec.nearest_park_walk_m !== null &&
          Number.isFinite(rec.nearest_park_walk_m)
        ) {
          rawWalkM = rec.nearest_park_walk_m;
          // Reuse existing 2,000 m park proximity cap (higher score = nearer)
          const clamped = Math.max(0, Math.min(2000, rawWalkM));
          resolvedScore = Math.round((1 - clamped / 2000) * 10000) / 100;
        }
      } else if (sublayer === "healthcare") {
        if (
          rec.hospital_available &&
          rec.nearest_hospital_walk_m !== null &&
          Number.isFinite(rec.nearest_hospital_walk_m)
        ) {
          rawWalkM = rec.nearest_hospital_walk_m;
          // Reuse existing 5,000 m hospital proximity cap (higher score = nearer)
          const clamped = Math.max(0, Math.min(5000, rawWalkM));
          resolvedScore = Math.round((1 - clamped / 5000) * 10000) / 100;
        }
      }
    }

    if (resolvedScore !== null && Number.isFinite(resolvedScore)) {
      validRendered += 1;
      records.push({
        h3_cell_id: cell.h3_cell_id,
        polygon: cell.polygon,
        score: resolvedScore,
        unavailable: false,
        status: rec?.status ?? "ok",
        score_completeness: rec?.score_completeness ?? "complete",
        raw_walk_m: rawWalkM,
      });
    } else {
      unavailableRendered += 1;
      records.push({
        h3_cell_id: cell.h3_cell_id,
        polygon: cell.polygon,
        score: 0,
        unavailable: true,
        status: rec?.status ?? "not_in_accessibility_store",
        score_completeness: rec?.score_completeness ?? "unavailable",
        raw_walk_m: null,
      });
    }
  }

  let unmatchedAccessibilityCells = 0;
  for (const h3Id of byId.keys()) {
    if (!seenGridIds.has(h3Id)) {
      unmatchedAccessibilityCells += 1;
    }
  }

  return {
    records,
    directionality: "resilience",
    totalPolygons: records.length,
    validRendered,
    unavailableRendered,
    unmatchedAccessibilityCells,
  };
}

export function formatWalkDistanceMeters(
  meters: number | null | undefined,
): string {
  if (meters === null || meters === undefined || !Number.isFinite(meters)) {
    return "Unavailable";
  }
  if (meters >= 1000) {
    return `${(meters / 1000).toFixed(2)} km`;
  }
  return `${Math.round(meters)} m`;
}
