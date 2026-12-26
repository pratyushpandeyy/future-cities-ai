import { fetchBackendJson, type ApiRequestOptions } from "./config";
import { normalizeDeltaLstToColorScore } from "./urbanLstClient";

export type WardChoroplethLayerKey =
  | "adaptation_priority"
  | "predicted_lst_anomaly"
  | "heat_hazard"
  | "composite_heat_vulnerability"
  | "heat_sensitivity_proxy"
  | "green_cooling_capacity"
  | "population_exposure"
  | "network_accessibility"
  | "park_accessibility"
  | "healthcare_accessibility"
  | "street_connectivity"
  | "live_rain_nowcast"
  | "live_temperature_nowcast";

export type GbaCorporationName = "Central" | "East" | "North" | "South" | "West";

export const GBA_CORPORATIONS: readonly GbaCorporationName[] = [
  "Central",
  "East",
  "North",
  "South",
  "West",
] as const;

export type WardCompletenessStatus = "complete" | "partial" | "unavailable";

export interface WardMetadata {
  gba_ward_uid: string;
  source_feature_id?: string | null;
  corporation: GbaCorporationName | string;
  corporation_id?: string | null;
  corporation_kn?: string | null;
  ward_no_in_corp: number;
  ward_name: string;
  ward_name_kn?: string | null;
  zone?: string | null;
  zone_name?: string | null;
  assembly_constituency?: string | null;
  assembly_constituency_no?: string | null;
  ro_division?: string | null;
  ward_area_km2: number;
  intersecting_h3_cell_count: number;
  is_small_ward_sub_h3_r8: boolean;
  centroid_latitude: number;
  centroid_longitude: number;
  underlying_resolution_warning?: string | null;
}

export interface AggregatedMetricValue {
  value: number | null;
  unit: string;
  aggregation_method: string;
  valid_area_coverage_fraction: number;
  contributing_cell_count: number;
  missing_cell_count: number;
  completeness_status: WardCompletenessStatus;
}

export interface WardTrackBLstMetrics {
  predicted_delta_lst_c: AggregatedMetricValue;
  model_version?: string | null;
  model_sha256?: string | null;
  target_definition: string;
  tree_cover_fraction?: AggregatedMetricValue | null;
  built_up_fraction?: AggregatedMetricValue | null;
  water_fraction?: AggregatedMetricValue | null;
}

export interface WardVulnerabilityMetrics {
  composite_vulnerability: AggregatedMetricValue;
  heat_hazard: AggregatedMetricValue;
  heat_sensitivity: AggregatedMetricValue;
  green_cooling: AggregatedMetricValue;
  population_exposure: AggregatedMetricValue;
  network_included: boolean;
  note: string;
}

export interface WardAccessibilityMetrics {
  network_accessibility_score: AggregatedMetricValue;
  network_connectivity_score: AggregatedMetricValue;
  nearest_park_walk_m: AggregatedMetricValue;
  nearest_hospital_walk_m: AggregatedMetricValue;
  complete_cell_count: number;
  partial_cell_count: number;
  unavailable_cell_count: number;
  accessibility_completeness_status: WardCompletenessStatus;
  source_snapshot_utc?: string | null;
  note: string;
}

export interface WardPopulationContext {
  population_exposure_index: AggregatedMetricValue;
  worldpop_density_per_km2_estimate?: AggregatedMetricValue | null;
  ward_population_total: null;
  population_total_status: "unavailable_not_invented";
  note: string;
}

export interface WardCmip6VariableMetric {
  value: number | null;
  ensemble_min?: number | null;
  ensemble_max?: number | null;
  unit: string;
  valid_area_coverage_fraction: number;
  contributing_cell_count: number;
  missing_cell_count: number;
  completeness_status: WardCompletenessStatus;
}

export interface WardCmip6Metrics {
  scenario: string;
  resolved_ssp?: string | null;
  ssp_label?: string | null;
  model: string;
  is_ensemble: boolean;
  year: number;
  resolved_climate_period?: string | null;
  month?: number | null;
  native_resolution: string;
  tmax_c: WardCmip6VariableMetric;
  tmin_c: WardCmip6VariableMetric;
  precipitation_mm: WardCmip6VariableMetric;
  provenance_note: string;
}

export interface WardMetricsBundle {
  track_b_lst: WardTrackBLstMetrics;
  vulnerability: WardVulnerabilityMetrics;
  accessibility: WardAccessibilityMetrics;
  population: WardPopulationContext;
  cmip6: WardCmip6Metrics;
}

export interface UrbanWardDetailResponse {
  city: string;
  ward: WardMetadata;
  metrics: WardMetricsBundle;
  underlying_resolution_warning?: string | null;
  provenance: Record<string, unknown>;
  generation_time_ms: number;
}

export interface UrbanWardGridScoreItem {
  gba_ward_uid: string;
  ward_name: string;
  corporation: string;
  ward_area_km2: number;
  intersecting_h3_cell_count: number;
  is_small_ward_sub_h3_r8: boolean;
  underlying_resolution_warning?: string | null;
  predicted_delta_lst_c: number | null;
  lst_coverage_fraction: number;
  lst_completeness: WardCompletenessStatus;
  composite_vulnerability_score: number | null;
  heat_hazard_score: number | null;
  heat_sensitivity_score: number | null;
  green_cooling_score: number | null;
  population_exposure_score: number | null;
  vulnerability_coverage_fraction: number;
  vulnerability_completeness: WardCompletenessStatus;
  network_accessibility_score: number | null;
  network_connectivity_score?: number | null;
  nearest_park_walk_m?: number | null;
  nearest_hospital_walk_m?: number | null;
  accessibility_coverage_fraction: number;
  accessibility_completeness: WardCompletenessStatus;
  cmip6_tmax_c: number | null;
  cmip6_tmin_c: number | null;
  cmip6_precipitation_mm: number | null;
}

export interface UrbanWardGridScoresResponse {
  city: string;
  administrative_framework: string;
  ward_count: number;
  small_ward_count: number;
  scenario: string;
  resolved_ssp?: string | null;
  ssp_label?: string | null;
  model: string;
  year: number;
  resolved_climate_period?: string | null;
  month?: number | null;
  climate_native_resolution: string;
  geometry_asset_note: string;
  wards: UrbanWardGridScoreItem[];
  provenance: Record<string, unknown>;
  generation_time_ms: number;
}

export interface UrbanWardBoundariesResponse {
  city: string;
  administrative_framework: string;
  wards_geojson: GeoJSON.FeatureCollection;
  corporations_geojson: GeoJSON.FeatureCollection;
  provenance: Record<string, unknown>;
}

export interface FetchUrbanWardScenarioParams {
  year?: number;
  scenario?: string;
  model?: string;
  month?: number;
  corporation?: string;
}

const WARD_BOUNDARIES_TTL_MS = 30 * 60 * 1000;
const WARD_SCORES_TTL_MS = 5 * 60 * 1000;
const WARD_BOUNDARIES_TIMEOUT_MS = 45_000;
const WARD_SCENARIO_TIMEOUT_MS = 60_000;

export async function fetchUrbanWardBoundaries(
  options: ApiRequestOptions = {},
): Promise<UrbanWardBoundariesResponse> {
  return fetchBackendJson<UrbanWardBoundariesResponse>(
    "/api/urban-wards/boundaries",
    { method: "GET" },
    {
      cacheTtlMs: WARD_BOUNDARIES_TTL_MS,
      timeoutMs: WARD_BOUNDARIES_TIMEOUT_MS,
      ...options,
    },
  );
}

export async function fetchUrbanWardGridScores(
  params: FetchUrbanWardScenarioParams = {},
  options: ApiRequestOptions = {},
): Promise<UrbanWardGridScoresResponse> {
  const query = new URLSearchParams();
  if (params.year !== undefined) query.set("year", String(params.year));
  if (params.scenario) query.set("scenario", params.scenario);
  if (params.model) query.set("model", params.model);
  if (params.month !== undefined) query.set("month", String(params.month));
  if (params.corporation) query.set("corporation", params.corporation);

  const qs = query.toString();
  return fetchBackendJson<UrbanWardGridScoresResponse>(
    `/api/urban-wards/grid-scores${qs ? `?${qs}` : ""}`,
    { method: "GET" },
    {
      cacheTtlMs: WARD_SCORES_TTL_MS,
      timeoutMs: WARD_SCENARIO_TIMEOUT_MS,
      ...options,
    },
  );
}

export async function fetchUrbanWardDetail(
  wardUid: string,
  params: Omit<FetchUrbanWardScenarioParams, "corporation"> = {},
  options: ApiRequestOptions = {},
): Promise<UrbanWardDetailResponse> {
  const query = new URLSearchParams();
  if (params.year !== undefined) query.set("year", String(params.year));
  if (params.scenario) query.set("scenario", params.scenario);
  if (params.model) query.set("model", params.model);
  if (params.month !== undefined) query.set("month", String(params.month));

  const qs = query.toString();
  return fetchBackendJson<UrbanWardDetailResponse>(
    `/api/urban-wards/${encodeURIComponent(wardUid)}${qs ? `?${qs}` : ""}`,
    { method: "GET" },
    {
      cacheTtlMs: WARD_SCORES_TTL_MS,
      timeoutMs: WARD_SCENARIO_TIMEOUT_MS,
      ...options,
    },
  );
}

export function indexWardGridScoresByUid(
  response: UrbanWardGridScoresResponse | null | undefined,
): Map<string, UrbanWardGridScoreItem> {
  const map = new Map<string, UrbanWardGridScoreItem>();
  if (!response?.wards) return map;
  for (const item of response.wards) {
    if (item.gba_ward_uid) {
      map.set(item.gba_ward_uid, item);
    }
  }
  return map;
}

const WARD_LAYER_LABELS: Record<WardChoroplethLayerKey, string> = {
  adaptation_priority: "Ward Adaptation Priority (API)",
  predicted_lst_anomaly: "Ward ΔLST (Track B)",
  heat_hazard: "Ward CMIP6 Heat Hazard",
  composite_heat_vulnerability: "Ward Composite Vulnerability",
  heat_sensitivity_proxy: "Ward Heat Sensitivity",
  green_cooling_capacity: "Ward Green & Blue Cooling",
  population_exposure: "Ward Population Exposure",
  network_accessibility: "Ward Street & Amenity Access",
  park_accessibility: "Ward Park Accessibility",
  healthcare_accessibility: "Ward Healthcare Accessibility",
  street_connectivity: "Ward Street Connectivity",
  live_rain_nowcast: "Live Rain",
  live_temperature_nowcast: "Live Temp",
};

/**
 * Join verified Stage 6B 369-ward GeoJSON features strictly by `gba_ward_uid`
 * against `/api/urban-wards/grid-scores` and apply optional client-side
 * corporation filtering without triggering any additional backend requests.
 */
export function buildWardChoroplethGeoJson(
  wardsGeoJson: GeoJSON.FeatureCollection | null | undefined,
  gridScores: UrbanWardGridScoresResponse | null | undefined,
  activeLayer: WardChoroplethLayerKey,
  selectedWardUid: string | null | undefined,
  corporationFilter: GbaCorporationName | null = null,
): {
  geojson: GeoJSON.FeatureCollection;
  renderedWards: number;
  validWards: number;
  partialWards: number;
  unavailableWards: number;
} {
  const byUid = indexWardGridScoresByUid(gridScores);
  const features: GeoJSON.Feature[] = [];
  let validWards = 0;
  let partialWards = 0;
  let unavailableWards = 0;
  const hoverLayer = WARD_LAYER_LABELS[activeLayer] ?? activeLayer;

  for (const feat of wardsGeoJson?.features ?? []) {
    const props = (feat.properties ?? {}) as Record<string, unknown>;
    const uid = String(props.gba_ward_uid ?? "");
    const corp = String(props.corporation ?? "");
    if (!uid) continue;
    if (corporationFilter && corp.toLowerCase() !== corporationFilter.toLowerCase()) {
      continue;
    }

    const rec = byUid.get(uid);
    let score = 0;
    let unavailable = true;
    let partial = false;
    let hoverValue = "Unavailable";

    if (rec) {
      if (activeLayer === "predicted_lst_anomaly") {
        const norm = normalizeDeltaLstToColorScore(rec.predicted_delta_lst_c);
        if (norm !== null && rec.predicted_delta_lst_c !== null) {
          score = norm;
          unavailable = false;
          partial = rec.lst_completeness === "partial";
          const sign = rec.predicted_delta_lst_c >= 0 ? "+" : "";
          hoverValue = `${sign}${rec.predicted_delta_lst_c.toFixed(2)} °C${partial ? " (partial)" : ""}`;
        }
      } else if (activeLayer === "heat_hazard") {
        if (rec.heat_hazard_score !== null) {
          score = rec.heat_hazard_score;
          unavailable = false;
          partial = rec.vulnerability_completeness === "partial";
          const tmaxStr =
            rec.cmip6_tmax_c !== null ? ` · ${rec.cmip6_tmax_c.toFixed(1)} °C Tmax` : "";
          hoverValue = `${rec.heat_hazard_score.toFixed(1)} / 100${tmaxStr}`;
        }
      } else if (activeLayer === "composite_heat_vulnerability") {
        if (rec.composite_vulnerability_score !== null) {
          score = rec.composite_vulnerability_score;
          unavailable = false;
          partial = rec.vulnerability_completeness === "partial";
          hoverValue = `${rec.composite_vulnerability_score.toFixed(1)} / 100${partial ? " (partial)" : ""}`;
        }
      } else if (activeLayer === "heat_sensitivity_proxy") {
        if (rec.heat_sensitivity_score !== null) {
          score = rec.heat_sensitivity_score;
          unavailable = false;
          partial = rec.vulnerability_completeness === "partial";
          hoverValue = `${rec.heat_sensitivity_score.toFixed(1)} / 100${partial ? " (partial)" : ""}`;
        }
      } else if (activeLayer === "green_cooling_capacity") {
        if (rec.green_cooling_score !== null) {
          score = rec.green_cooling_score;
          unavailable = false;
          partial = rec.vulnerability_completeness === "partial";
          hoverValue = `${rec.green_cooling_score.toFixed(1)} / 100${partial ? " (partial)" : ""}`;
        }
      } else if (activeLayer === "population_exposure") {
        if (rec.population_exposure_score !== null) {
          score = rec.population_exposure_score;
          unavailable = false;
          partial = rec.vulnerability_completeness === "partial";
          hoverValue = `${rec.population_exposure_score.toFixed(1)} / 100${partial ? " (partial)" : ""}`;
        }
      } else if (activeLayer === "network_accessibility") {
        if (rec.network_accessibility_score !== null) {
          score = rec.network_accessibility_score;
          unavailable = false;
          partial = rec.accessibility_completeness === "partial";
          hoverValue = `${rec.network_accessibility_score.toFixed(1)} / 100${partial ? " (partial)" : ""}`;
        }
      } else if (activeLayer === "street_connectivity") {
        const conn = rec.network_connectivity_score ?? null;
        if (conn !== null && Number.isFinite(conn)) {
          score = conn;
          unavailable = false;
          partial = rec.accessibility_completeness === "partial";
          hoverValue = `${conn.toFixed(1)} / 100${partial ? " (partial)" : ""}`;
        }
      } else if (activeLayer === "park_accessibility") {
        const parkM = rec.nearest_park_walk_m ?? null;
        if (parkM !== null && Number.isFinite(parkM)) {
          const clamped = Math.max(0, Math.min(2000, parkM));
          score = Math.round((1 - clamped / 2000) * 10000) / 100;
          unavailable = false;
          partial = rec.accessibility_completeness === "partial";
          const distLabel = parkM >= 1000 ? `${(parkM / 1000).toFixed(2)} km` : `${Math.round(parkM)} m`;
          hoverValue = `${distLabel} walk · ${score.toFixed(0)}/100${partial ? " (partial)" : ""}`;
        }
      } else if (activeLayer === "healthcare_accessibility") {
        const hospM = rec.nearest_hospital_walk_m ?? null;
        if (hospM !== null && Number.isFinite(hospM)) {
          const clamped = Math.max(0, Math.min(5000, hospM));
          score = Math.round((1 - clamped / 5000) * 10000) / 100;
          unavailable = false;
          partial = rec.accessibility_completeness === "partial";
          const distLabel = hospM >= 1000 ? `${(hospM / 1000).toFixed(2)} km` : `${Math.round(hospM)} m`;
          hoverValue = `${distLabel} walk · ${score.toFixed(0)}/100${partial ? " (partial)" : ""}`;
        }
      }
    }

    if (unavailable) {
      unavailableWards += 1;
    } else {
      validWards += 1;
      if (partial) partialWards += 1;
    }

    features.push({
      type: "Feature",
      geometry: feat.geometry,
      properties: {
        gba_ward_uid: uid,
        ward_name: String(props.ward_name ?? rec?.ward_name ?? uid),
        corporation: corp,
        is_small_ward_sub_h3_r8: Boolean(props.is_small_ward_sub_h3_r8),
        score,
        unavailable,
        partial,
        selected: uid === selectedWardUid,
        hover_layer: hoverLayer,
        hover_value: hoverValue,
      },
    });
  }

  return {
    geojson: { type: "FeatureCollection", features },
    renderedWards: features.length,
    validWards,
    partialWards,
    unavailableWards,
  };
}
