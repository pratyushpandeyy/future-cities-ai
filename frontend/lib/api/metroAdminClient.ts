import { fetchBackendJson } from "./config";

export type MetroAdminLevelKey =
  | "municipality"
  | "gram_panchayat"
  | "village"
  | "taluk";

export type AdminLevelKey = "gba_ward" | MetroAdminLevelKey;

export interface AdminLevelCatalogItem {
  level: AdminLevelKey;
  label: string;
  available: boolean;
  status: "ok" | "unavailable";
  unavailable_reason: string | null;
  feature_count: number;
  study_extent_coverage_pct: number | null;
  study_extent_covered_km2: number | null;
  publisher: string | null;
  distributor: string | null;
  source_url: string | null;
  license_status: string | null;
  reference_note: string | null;
}

export interface AdminLevelsCatalogResponse {
  schema_version: string;
  analytical_study_extent: {
    source_file?: string;
    source_tag?: string;
    description?: string;
    polygon_area_km2?: number;
    gba_municipal_area_km2?: number;
  };
  levels: AdminLevelCatalogItem[];
}

export interface AdminUnitProperties {
  admin_id: string;
  name: string;
  admin_level: AdminLevelKey;
  admin_level_label: string;
  subtype?: string | null;
  parent_district?: string | null;
  parent_taluk?: string | null;
  parent_block?: string | null;
  source_code?: string | null;
  source_name: string;
  reference_date: string;
  area_km2?: number | null;
  intersects_gba?: boolean;
  outside_gba?: boolean;
  centroid_lon?: number | null;
  centroid_lat?: number | null;
}

export interface AdminBoundaryFeature {
  type: "Feature";
  properties: AdminUnitProperties;
  geometry: GeoJSON.Polygon | GeoJSON.MultiPolygon;
}

export interface AdminBoundariesResponse {
  status: "ok" | "unavailable";
  available: boolean;
  unavailable_reason: string | null;
  admin_level: AdminLevelKey;
  admin_level_label: string;
  feature_count: number;
  total_level_features: number;
  bbox_applied: number[] | null;
  outside_gba_only: boolean;
  study_extent_coverage_pct: number | null;
  provenance: Record<string, unknown>;
  geojson: {
    type: "FeatureCollection";
    features: AdminBoundaryFeature[];
  };
}

let cachedCatalog: AdminLevelsCatalogResponse | null = null;
const cachedBoundariesByKey = new Map<string, AdminBoundariesResponse>();

export async function getAdminLevelsCatalog(
  options?: { signal?: AbortSignal },
): Promise<AdminLevelsCatalogResponse> {
  if (cachedCatalog) {
    return cachedCatalog;
  }
  const data = await fetchBackendJson<AdminLevelsCatalogResponse>(
    "/api/admin-geography/levels",
    { signal: options?.signal },
  );
  cachedCatalog = data;
  return data;
}

export async function getAdminBoundaries(
  level: AdminLevelKey,
  options?: {
    bbox?: string;
    outsideGbaOnly?: boolean;
    signal?: AbortSignal;
  },
): Promise<AdminBoundariesResponse> {
  const params = new URLSearchParams({ level });
  if (options?.bbox) {
    params.set("bbox", options.bbox);
  }
  if (options?.outsideGbaOnly) {
    params.set("outside_gba_only", "true");
  }
  const cacheKey = params.toString();
  const cached = cachedBoundariesByKey.get(cacheKey);
  if (cached) {
    return cached;
  }
  const data = await fetchBackendJson<AdminBoundariesResponse>(
    `/api/admin-geography/boundaries?${params.toString()}`,
    { signal: options?.signal },
  );
  cachedBoundariesByKey.set(cacheKey, data);
  return data;
}

export function clearMetroAdminCache(): void {
  cachedCatalog = null;
  cachedBoundariesByKey.clear();
  cachedAnalyticsLevels = null;
  cachedProfileByKey.clear();
  cachedLevelScoresByKey.clear();
}

// ---------------------------------------------------------------------------
// Stage 12.5: Metropolitan Administrative Climate Analytics Client
// ---------------------------------------------------------------------------

import type {
  AggregatedMetricValue,
  WardAccessibilityMetrics,
  WardCmip6Metrics,
  WardCompletenessStatus,
  WardPopulationContext,
  WardTrackBLstMetrics,
  WardVulnerabilityMetrics,
} from "./urbanWardsClient";

export interface AdminLandCoverMetrics {
  tree_cover_fraction: AggregatedMetricValue;
  built_up_fraction: AggregatedMetricValue;
  water_fraction: AggregatedMetricValue;
  source: string;
  aggregation_method: string;
  note: string;
}

export interface AirQualityIntegrationAssessment {
  aggregation_status: "not_aggregated_live_gridded_model";
  available_live_variables: string[];
  provider: string;
  native_resolution: string;
  live_endpoint: string;
  reason_not_aggregated: string;
}

export interface AdminUnitAnalyticalMetadata {
  admin_id: string;
  name: string;
  admin_level: MetroAdminLevelKey;
  admin_level_label: string;
  subtype?: string | null;
  parent_district?: string | null;
  parent_taluk?: string | null;
  parent_block?: string | null;
  source_code?: string | null;
  source_name: string;
  reference_date: string;
  area_km2: number;
  intersects_gba: boolean;
  outside_gba: boolean;
  centroid_lon?: number | null;
  centroid_lat?: number | null;
  intersecting_h3_cell_count: number;
  h3_covered_area_km2: number;
  h3_coverage_fraction: number;
  is_sub_h3_r8_unit: boolean;
}

export interface AdminUnitMetricsBundle {
  cmip6: WardCmip6Metrics;
  track_b_lst: WardTrackBLstMetrics;
  land_cover: AdminLandCoverMetrics;
  vulnerability: WardVulnerabilityMetrics;
  population: WardPopulationContext;
  accessibility: WardAccessibilityMetrics;
}

export interface AdminUnitProfileResponse {
  city: string;
  geography_scope: "metropolitan_admin_aggregated";
  unit: AdminUnitAnalyticalMetadata;
  metrics: AdminUnitMetricsBundle;
  overall_completeness: WardCompletenessStatus;
  underlying_resolution_warning: string | null;
  adaptation_priority_status: "not_available_gba_wards_only";
  adaptation_priority_note: string;
  air_quality_assessment: AirQualityIntegrationAssessment;
  methodology: Record<string, unknown>;
  provenance: Record<string, unknown>;
  generation_time_ms: number;
}

export interface AdminLevelScoreItem {
  admin_id: string;
  name: string;
  admin_level: MetroAdminLevelKey;
  parent_district?: string | null;
  parent_taluk?: string | null;
  area_km2: number;
  intersecting_h3_cell_count: number;
  h3_coverage_fraction: number;
  is_sub_h3_r8_unit: boolean;
  completeness_status: WardCompletenessStatus;
  predicted_delta_lst_c: number | null;
  cmip6_tmax_c: number | null;
  cmip6_tmin_c: number | null;
  cmip6_precipitation_mm: number | null;
  heat_hazard: number | null;
  composite_vulnerability: number | null;
  heat_sensitivity: number | null;
  green_cooling: number | null;
  population_exposure: number | null;
  tree_cover_fraction: number | null;
  built_up_fraction: number | null;
  water_fraction: number | null;
  network_accessibility: number | null;
  network_connectivity_score: number | null;
  nearest_park_walk_m: number | null;
  nearest_hospital_walk_m: number | null;
}

export interface AdminLevelScoresResponse {
  city: string;
  admin_level: MetroAdminLevelKey;
  admin_level_label: string;
  total_units: number;
  complete_units: number;
  partial_units: number;
  unavailable_units: number;
  scenario: string;
  resolved_ssp: string | null;
  ssp_label: string | null;
  model: string;
  is_ensemble: boolean;
  year: number;
  resolved_climate_period: string | null;
  month: number | null;
  requested_metric: string | null;
  units: AdminLevelScoreItem[];
  provenance: Record<string, unknown>;
  generation_time_ms: number;
}

export interface AdminAnalyticsLevelSummary {
  level: AdminLevelKey;
  label: string;
  analytical_engine: "dedicated_gba_ward_pipeline" | "metro_admin_h3_aggregation";
  available: boolean;
  total_units: number;
  units_with_h3_overlap: number;
  units_with_ge_95pct_h3_coverage: number;
  units_with_partial_h3_coverage: number;
  sub_h3_r8_units: number;
  supported_metric_groups: string[];
  unsupported_metrics: string[];
  endpoint_hint: string;
}

export interface AdminAnalyticsLevelsResponse {
  city: string;
  schema_version: string;
  h3_resolution: number;
  projection_crs_for_areas: string;
  air_quality_assessment: AirQualityIntegrationAssessment;
  levels: AdminAnalyticsLevelSummary[];
}

export interface AdminAnalyticsScenarioParams {
  year?: number;
  scenario?: string;
  model?: string | null;
  month?: number | null;
  metric?: string | null;
}

let cachedAnalyticsLevels: AdminAnalyticsLevelsResponse | null = null;
const cachedProfileByKey = new Map<string, AdminUnitProfileResponse>();
const cachedLevelScoresByKey = new Map<string, AdminLevelScoresResponse>();

function buildScenarioQuery(params?: AdminAnalyticsScenarioParams): URLSearchParams {
  const qs = new URLSearchParams();
  if (params?.year != null) qs.set("year", String(params.year));
  if (params?.scenario) qs.set("scenario", params.scenario);
  if (params?.model) qs.set("model", params.model);
  if (params?.month != null) qs.set("month", String(params.month));
  if (params?.metric) qs.set("metric", params.metric);
  return qs;
}

export async function getAdminAnalyticsLevels(options?: {
  signal?: AbortSignal;
}): Promise<AdminAnalyticsLevelsResponse> {
  if (cachedAnalyticsLevels) return cachedAnalyticsLevels;
  const data = await fetchBackendJson<AdminAnalyticsLevelsResponse>(
    "/api/admin-analytics/levels",
    { signal: options?.signal },
  );
  cachedAnalyticsLevels = data;
  return data;
}

export async function getAdminUnitProfile(
  level: MetroAdminLevelKey,
  unitId: string,
  params?: AdminAnalyticsScenarioParams,
  options?: { signal?: AbortSignal; bypassCache?: boolean },
): Promise<AdminUnitProfileResponse> {
  const qs = buildScenarioQuery(params);
  const cacheKey = `${level}|${unitId}|${qs.toString()}`;
  if (!options?.bypassCache) {
    const cached = cachedProfileByKey.get(cacheKey);
    if (cached) return cached;
  }
  const encodedId = encodeURIComponent(unitId);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  const data = await fetchBackendJson<AdminUnitProfileResponse>(
    `/api/admin-analytics/${level}/${encodedId}${suffix}`,
    { signal: options?.signal },
    { timeoutMs: 60000 },
  );
  cachedProfileByKey.set(cacheKey, data);
  return data;
}

export async function getAdminLevelScores(
  level: MetroAdminLevelKey,
  params?: AdminAnalyticsScenarioParams,
  options?: { signal?: AbortSignal; bypassCache?: boolean },
): Promise<AdminLevelScoresResponse> {
  const qs = buildScenarioQuery(params);
  const cacheKey = `${level}|${qs.toString()}`;
  if (!options?.bypassCache) {
    const cached = cachedLevelScoresByKey.get(cacheKey);
    if (cached) return cached;
  }
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  const data = await fetchBackendJson<AdminLevelScoresResponse>(
    `/api/admin-analytics/${level}/scores${suffix}`,
    { signal: options?.signal },
    { timeoutMs: 60000 },
  );
  cachedLevelScoresByKey.set(cacheKey, data);
  return data;
}
