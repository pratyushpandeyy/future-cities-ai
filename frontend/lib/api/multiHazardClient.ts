import { fetchBackendJson } from "./config";
import type {
  CamsGridNodeSnapshot,
  HistoricalAirQualitySummary,
  MonitoringStationRecord,
} from "./airQualityClient";
import type { WardCompletenessStatus } from "./urbanWardsClient";
import type { MetroAdminLevelKey } from "./metroAdminClient";

export type MultiHazardCombinationKey =
  | "elevated_heat_and_elevated_aq"
  | "elevated_heat_and_lower_aq"
  | "lower_heat_and_elevated_aq"
  | "neither_elevated"
  | "insufficient_evidence";

export interface HeatDimensionEvidence {
  geography_scope: "gba_ward" | "metro_admin_unit";
  scenario: string;
  resolved_ssp: string | null;
  ssp_label: string | null;
  model: string;
  year: number;
  resolved_climate_period: string | null;
  month: number;
  heat_hazard_score: number | null;
  composite_vulnerability_score: number | null;
  heat_sensitivity_score: number | null;
  green_cooling_score: number | null;
  population_exposure_score: number | null;
  predicted_delta_lst_c: number | null;
  delta_lst_note: string;
  adaptation_priority_score: number | null;
  adaptation_priority_category: string | null;
  adaptation_priority_status: "available_gba_ward" | "not_available_gba_wards_only";
  spatial_resolution: string;
  temporal_basis: string;
  completeness_status: WardCompletenessStatus;
  is_elevated_heat_hazard: boolean | null;
  is_elevated_adaptation_priority: boolean | null;
  heat_vulnerability_context: string;
  is_elevated_heat: boolean | null;
  elevation_basis: string;
}

export interface AirQualityDimensionEvidence {
  cams_grid_node_id: string;
  cams_grid_latitude: number;
  cams_grid_longitude: number;
  cams_native_resolution: string;
  shared_gba_ward_count_on_node: number | null;
  shared_spatial_support_disclosure: string;
  averaging_period_note: string;
  cams_snapshot: CamsGridNodeSnapshot;
  rolling_one_year_archive: HistoricalAirQualitySummary;
  nearest_monitoring_stations: MonitoringStationRecord[];
  station_representativeness_note: string;
  dominant_pollutant_note: string | null;
  completeness_status: WardCompletenessStatus;
  is_elevated_aq: boolean | null;
  elevation_basis: string;
}

export interface MultiHazardCombinationAssessment {
  combination_key: MultiHazardCombinationKey;
  combination_label: string;
  is_contextual_only: boolean;
  spatial_compatibility: "mismatched_coarse_cams_vs_local_heat";
  spatial_compatibility_note: string;
  temporal_compatibility: "contextual_non_contemporaneous";
  temporal_compatibility_note: string;
  combined_multi_hazard_score: null;
  combined_score_status: "not_implemented_scientifically_unsupported";
  combined_score_rationale: string;
  evidence_confidence: "moderate" | "low";
  evidence_confidence_rationale: string;
  missing_information: string[];
}

export interface MultiHazardProfileResponse {
  city: string;
  geography_scope: "gba_ward" | "metro_admin_unit";
  admin_level: string;
  unit_id: string;
  unit_name: string;
  parent_jurisdiction: string | null;
  area_km2: number;
  centroid_latitude: number;
  centroid_longitude: number;
  heat: HeatDimensionEvidence;
  air_quality: AirQualityDimensionEvidence;
  combined_interpretation: MultiHazardCombinationAssessment;
  source_attribution_disclaimer: string;
  scientific_guardrails: string[];
}

export interface MultiHazardComparisonResponse {
  city: string;
  scope: string;
  unit_a: MultiHazardProfileResponse;
  unit_b: MultiHazardProfileResponse;
  shared_cams_grid_cell: boolean;
  heat_comparison_note: string;
  air_quality_comparison_note: string;
  scientific_guardrails: string[];
}

export interface MultiHazardScenarioParams {
  year?: number;
  scenario?: string;
  model?: string | null;
  month?: number;
  includeHistorical?: boolean;
}

const cachedProfiles = new Map<string, MultiHazardProfileResponse>();
const cachedComparisons = new Map<string, MultiHazardComparisonResponse>();

function buildParams(params?: MultiHazardScenarioParams): URLSearchParams {
  const qs = new URLSearchParams();
  if (params?.year !== undefined) qs.set("year", String(params.year));
  if (params?.scenario) qs.set("scenario", params.scenario);
  if (params?.model) qs.set("model", params.model);
  if (params?.month !== undefined) qs.set("month", String(params.month));
  if (params?.includeHistorical !== undefined) {
    qs.set("include_historical", String(params.includeHistorical));
  }
  return qs;
}

export async function getWardMultiHazardProfile(
  wardUid: string,
  params?: MultiHazardScenarioParams,
  options?: { signal?: AbortSignal },
): Promise<MultiHazardProfileResponse> {
  const qs = buildParams(params);
  const key = `ward|${wardUid}|${qs.toString()}`;
  const cached = cachedProfiles.get(key);
  if (cached) return cached;
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  const data = await fetchBackendJson<MultiHazardProfileResponse>(
    `/api/multi-hazard/ward/${encodeURIComponent(wardUid)}${suffix}`,
    { signal: options?.signal },
    { timeoutMs: 30000 },
  );
  cachedProfiles.set(key, data);
  return data;
}

export async function getAdminUnitMultiHazardProfile(
  level: MetroAdminLevelKey,
  unitId: string,
  params?: MultiHazardScenarioParams,
  options?: { signal?: AbortSignal },
): Promise<MultiHazardProfileResponse> {
  const qs = buildParams(params);
  const key = `admin|${level}|${unitId}|${qs.toString()}`;
  const cached = cachedProfiles.get(key);
  if (cached) return cached;
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  const data = await fetchBackendJson<MultiHazardProfileResponse>(
    `/api/multi-hazard/admin/${level}/${encodeURIComponent(unitId)}${suffix}`,
    { signal: options?.signal },
    { timeoutMs: 30000 },
  );
  cachedProfiles.set(key, data);
  return data;
}

export async function compareMultiHazardUnits(
  scope: "gba_ward" | MetroAdminLevelKey,
  unitA: string,
  unitB: string,
  params?: MultiHazardScenarioParams,
  options?: { signal?: AbortSignal },
): Promise<MultiHazardComparisonResponse> {
  const qs = buildParams(params);
  qs.set("scope", scope);
  qs.set("unit_a", unitA);
  qs.set("unit_b", unitB);
  const key = qs.toString();
  const cached = cachedComparisons.get(key);
  if (cached) return cached;
  const data = await fetchBackendJson<MultiHazardComparisonResponse>(
    `/api/multi-hazard/compare?${qs.toString()}`,
    { signal: options?.signal },
    { timeoutMs: 30000 },
  );
  cachedComparisons.set(key, data);
  return data;
}
