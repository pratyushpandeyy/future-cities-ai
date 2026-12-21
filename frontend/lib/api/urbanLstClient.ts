/**
 * Typed frontend client for frozen Bengaluru Landsat ΔLST serving endpoints:
 * - GET  /api/urban-lst/models
 * - GET  /api/urban-lst/predictions
 * - POST /api/urban-lst/predict-scene
 */

import {
  fetchBackendJson,
  type ApiRequestOptions,
} from "./config";
import type {
  IncomingScenePredictionRequest,
  ModelTrackLiteral,
  UrbanGridCell,
  UrbanGridResponse,
  UrbanLstCellPrediction,
  UrbanLstModelsMetadataResponse,
  UrbanLstPredictionResponse,
} from "./types";

const DEFAULT_LST_MODELS_TTL_MS = 5 * 60 * 1000;
const DEFAULT_LST_PREDICTIONS_TTL_MS = 2 * 60 * 1000;
const DEFAULT_URBAN_GRID_TTL_MS = 30 * 60 * 1000;

export interface FetchUrbanLstPredictionsParams {
  location?: string;
  track?: ModelTrackLiteral;
  sceneId?: string | null;
  h3Indices?: string[];
  bbox?: [number, number, number, number];
  limit?: number;
  includeDescriptiveMorphology?: boolean;
  allowFallback?: boolean;
}

export async function fetchUrbanLstModels(
  options: ApiRequestOptions = {},
): Promise<UrbanLstModelsMetadataResponse> {
  return fetchBackendJson<UrbanLstModelsMetadataResponse>(
    "/api/urban-lst/models",
    { method: "GET" },
    {
      cacheTtlMs: DEFAULT_LST_MODELS_TTL_MS,
      ...options,
    },
  );
}

export async function fetchUrbanLstPredictions(
  params: FetchUrbanLstPredictionsParams = {},
  options: ApiRequestOptions = {},
): Promise<UrbanLstPredictionResponse> {
  const query = new URLSearchParams();
  query.set("location", params.location ?? "bengaluru");
  query.set("track", params.track ?? "track_b_static_v1");

  if (params.sceneId) {
    query.set("scene_id", params.sceneId);
  }
  if (params.h3Indices && params.h3Indices.length > 0) {
    query.set("h3_indices", params.h3Indices.join(","));
  }
  if (params.bbox) {
    const [minLon, minLat, maxLon, maxLat] = params.bbox;
    query.set("min_lon", String(minLon));
    query.set("min_lat", String(minLat));
    query.set("max_lon", String(maxLon));
    query.set("max_lat", String(maxLat));
  }
  if (params.limit !== undefined) {
    query.set("limit", String(params.limit));
  }
  if (params.includeDescriptiveMorphology !== undefined) {
    query.set(
      "include_descriptive_morphology",
      String(params.includeDescriptiveMorphology),
    );
  }
  if (params.allowFallback !== undefined) {
    query.set("allow_fallback", String(params.allowFallback));
  }

  return fetchBackendJson<UrbanLstPredictionResponse>(
    `/api/urban-lst/predictions?${query.toString()}`,
    { method: "GET" },
    {
      cacheTtlMs: DEFAULT_LST_PREDICTIONS_TTL_MS,
      ...options,
    },
  );
}

export async function submitUrbanLstScenePrediction(
  payload: IncomingScenePredictionRequest,
  options: ApiRequestOptions = {},
): Promise<UrbanLstPredictionResponse> {
  return fetchBackendJson<UrbanLstPredictionResponse>(
    "/api/urban-lst/predict-scene",
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
    {
      bypassCache: true,
      ...options,
    },
  );
}

/**
 * Index LST predictions by exact H3 cell ID for O(1) join with map cells.
 */
export function indexLstPredictionsByH3(
  response: UrbanLstPredictionResponse | null | undefined,
): Map<string, UrbanLstCellPrediction> {
  const map = new Map<string, UrbanLstCellPrediction>();
  if (!response?.predictions) {
    return map;
  }
  for (const pred of response.predictions) {
    if (pred.h3_index) {
      map.set(pred.h3_index, pred);
    }
  }
  return map;
}

/**
 * Empirically grounded diverging color scale for Bengaluru Track B ΔLST (°C)
 * based on the full 4,702-cell distribution (p02 = -4.60 °C, median = +0.01 °C,
 * p98 = +2.74 °C, max = +4.33 °C). Centered strictly at 0.0 °C (terrestrial median).
 */
export const DELTA_LST_COLOR_DOMAIN = {
  minC: -4.0,
  centerC: 0.0,
  maxC: 4.0,
} as const;

/**
 * Convert a scene-relative ΔLST (°C) prediction into a 0–100 map color scale
 * (-4 °C -> 0, 0 °C -> 50, +4 °C -> 100) without altering the underlying °C value.
 */
export function normalizeDeltaLstToColorScore(
  deltaLstC: number | null | undefined,
): number | null {
  if (deltaLstC === null || deltaLstC === undefined || !Number.isFinite(deltaLstC)) {
    return null;
  }
  const { minC, maxC } = DELTA_LST_COLOR_DOMAIN;
  const clamped = Math.max(minC, Math.min(maxC, deltaLstC));
  return Math.round(((clamped - minC) / (maxC - minC)) * 1000) / 10;
}

export async function fetchUrbanGrid(
  params: { location?: string; resolution?: number } = {},
  options: ApiRequestOptions = {},
): Promise<UrbanGridResponse> {
  const query = new URLSearchParams();
  query.set("location", params.location ?? "bengaluru");
  query.set("resolution", String(params.resolution ?? 8));

  return fetchBackendJson<UrbanGridResponse>(
    `/api/urban-grid?${query.toString()}`,
    { method: "GET" },
    {
      cacheTtlMs: DEFAULT_URBAN_GRID_TTL_MS,
      ...options,
    },
  );
}

export interface JoinedLstPolygonRecord {
  h3_cell_id: string;
  polygon: [number, number][];
  score: number;
  unavailable: boolean;
  predicted_delta_lst_c: number | null;
  status: string;
}

/**
 * Join full Bengaluru H3 grid polygons to Track B predictions strictly by exact H3 ID.
 * Preserves every polygon (marking water-heavy or missing cells explicitly unavailable)
 * and reports coverage counts for verification.
 */
export function joinUrbanGridWithLstPredictions(
  gridCells: UrbanGridCell[],
  lstResponse: UrbanLstPredictionResponse | null | undefined,
): {
  records: JoinedLstPolygonRecord[];
  totalPolygons: number;
  validRendered: number;
  unavailableRendered: number;
  unmatchedValidPredictions: number;
} {
  const lstById = indexLstPredictionsByH3(lstResponse);
  const seenGridIds = new Set<string>();
  const records: JoinedLstPolygonRecord[] = [];
  let validRendered = 0;
  let unavailableRendered = 0;

  for (const cell of gridCells) {
    if (seenGridIds.has(cell.h3_cell_id)) {
      continue;
    }
    seenGridIds.add(cell.h3_cell_id);
    const pred = lstById.get(cell.h3_cell_id);
    if (isLstCellAvailable(pred)) {
      const score = normalizeDeltaLstToColorScore(pred!.predicted_delta_lst_c);
      validRendered += 1;
      records.push({
        h3_cell_id: cell.h3_cell_id,
        polygon: cell.polygon,
        score: score ?? 50,
        unavailable: false,
        predicted_delta_lst_c: pred!.predicted_delta_lst_c,
        status: pred!.status,
      });
    } else {
      unavailableRendered += 1;
      records.push({
        h3_cell_id: cell.h3_cell_id,
        polygon: cell.polygon,
        score: 0,
        unavailable: true,
        predicted_delta_lst_c: null,
        status: pred?.status ?? "not_in_lst_store",
      });
    }
  }

  let unmatchedValidPredictions = 0;
  for (const [h3Id, pred] of lstById.entries()) {
    if (isLstCellAvailable(pred) && !seenGridIds.has(h3Id)) {
      unmatchedValidPredictions += 1;
    }
  }

  return {
    records,
    totalPolygons: records.length,
    validRendered,
    unavailableRendered,
    unmatchedValidPredictions,
  };
}

export function isLstCellAvailable(
  prediction: UrbanLstCellPrediction | null | undefined,
): boolean {
  return Boolean(
    prediction &&
      prediction.status === "ok" &&
      prediction.predicted_delta_lst_c !== null &&
      prediction.predicted_delta_lst_c !== undefined &&
      Number.isFinite(prediction.predicted_delta_lst_c),
  );
}
