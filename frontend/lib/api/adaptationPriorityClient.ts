import { fetchBackendJson, type ApiRequestOptions } from "./config";
import type {
  GbaCorporationName,
  WardCompletenessStatus,
} from "./urbanWardsClient";

export type PriorityCategory =
  | "Very High"
  | "High"
  | "Moderate"
  | "Low"
  | "Unavailable";

export type RankingRobustnessLevel =
  | "high"
  | "moderate"
  | "sensitive"
  | "unavailable";

export interface DimensionScoreDetail {
  dimension_key: "H" | "E" | "S" | "A";
  label: string;
  value: number | null;
  unit: string;
  direction: string;
  baseline_weight: number;
  effective_weight: number | null;
  weighted_contribution: number | null;
  valid_area_coverage_fraction: number;
  completeness_status: WardCompletenessStatus;
  contributing_cell_count?: number | null;
  missing_cell_count?: number | null;
  missing_subcomponents: string[];
  source_summary: string;
}

export interface WardAdaptiveCapacityBreakdown {
  adaptive_capacity_deficit: number | null;
  green_cooling_score: number | null;
  green_cooling_deficit: number | null;
  network_accessibility_score: number | null;
  network_accessibility_deficit: number | null;
  completeness_status: WardCompletenessStatus;
  missing_subcomponents: string[];
  formula: string;
}

export interface WardMonteCarloSummary {
  n_simulations: number;
  seed: number;
  distribution: string;
  median_rank: number | null;
  p10_rank: number | null;
  p90_rank: number | null;
  best_rank: number | null;
  worst_rank: number | null;
  rank_interval_width: number | null;
  top20_frequency: number | null;
  category_frequencies: Record<string, number>;
  constrained_median_rank?: number | null;
  constrained_p10_rank?: number | null;
  constrained_p90_rank?: number | null;
  constrained_top20_frequency?: number | null;
  ranking_robustness: RankingRobustnessLevel;
  note: string;
}

export interface WeightingScenarioWardResult {
  scenario_key: string;
  label: string;
  weights: Record<string, number>;
  score: number | null;
  rank: number | null;
  rank_delta_vs_baseline: number | null;
  priority_category: PriorityCategory;
}

export interface ClimateScenarioWardSensitivity {
  ssp: string;
  ssp_label: string;
  score: number | null;
  rank: number | null;
  priority_category: PriorityCategory;
  heat_hazard_score: number | null;
  cmip6_tmax_c: number | null;
  gcm_min_score?: number | null;
  gcm_max_score?: number | null;
}

export interface WardAdaptationPriorityItem {
  gba_ward_uid: string;
  ward_name: string;
  corporation: string;
  ward_area_km2: number;
  intersecting_h3_cell_count: number;
  is_small_ward_sub_h3_r8: boolean;
  underlying_resolution_warning?: string | null;
  priority_score: number | null;
  priority_category: PriorityCategory;
  baseline_rank: number | null;
  eligible_ward_count: number;
  heat_hazard_score: number | null;
  population_exposure_score: number | null;
  heat_sensitivity_score: number | null;
  adaptive_capacity_deficit_score: number | null;
  green_cooling_score: number | null;
  network_accessibility_score: number | null;
  composite_vulnerability_comparison: number | null;
  track_b_delta_lst_diagnostic: number | null;
  dominant_driver?: string | null;
  data_completeness: WardCompletenessStatus;
  min_dimension_coverage_fraction: number;
  missing_dimensions: string[];
  effective_weights: Record<string, number>;
  ranking_robustness: RankingRobustnessLevel;
  monte_carlo_median_rank?: number | null;
  monte_carlo_p10_rank?: number | null;
  monte_carlo_p90_rank?: number | null;
  monte_carlo_top20_frequency?: number | null;
}

export interface AdaptationPriorityWardsResponse {
  city: string;
  methodology_version: string;
  administrative_framework: string;
  ward_count: number;
  eligible_ward_count: number;
  complete_ward_count: number;
  partial_ward_count: number;
  unavailable_ward_count: number;
  small_ward_count: number;
  category_counts: Record<string, number>;
  scenario: string;
  resolved_ssp?: string | null;
  ssp_label?: string | null;
  model: string;
  year: number;
  resolved_climate_period?: string | null;
  month?: number | null;
  climate_native_resolution: string;
  corporation_filter?: string | null;
  wards: WardAdaptationPriorityItem[];
  provenance: Record<string, unknown>;
  generation_time_ms: number;
}

export interface WardAdaptationPriorityDetailResponse {
  city: string;
  methodology_version: string;
  gba_ward_uid: string;
  ward_name: string;
  corporation: string;
  ward_area_km2: number;
  intersecting_h3_cell_count: number;
  is_small_ward_sub_h3_r8: boolean;
  underlying_resolution_warning?: string | null;
  scenario: string;
  resolved_ssp?: string | null;
  ssp_label?: string | null;
  model: string;
  year: number;
  resolved_climate_period?: string | null;
  month?: number | null;
  priority_score: number | null;
  priority_category: PriorityCategory;
  baseline_rank: number | null;
  eligible_ward_count: number;
  corporation_rank: number | null;
  corporation_eligible_wards: number;
  dimensions: Record<string, DimensionScoreDetail>;
  adaptive_capacity_breakdown: WardAdaptiveCapacityBreakdown;
  worldpop_density_per_km2_context?: number | null;
  composite_vulnerability_comparison?: number | null;
  track_b_delta_lst_diagnostic?: number | null;
  dominant_driver?: string | null;
  driver_summary: string;
  data_completeness: WardCompletenessStatus;
  missing_dimensions: string[];
  effective_weights: Record<string, number>;
  ranking_robustness: RankingRobustnessLevel;
  sensitivity_summary?: WardMonteCarloSummary | null;
  weighting_scenarios: WeightingScenarioWardResult[];
  climate_scenario_sensitivity: ClimateScenarioWardSensitivity[];
  provenance: Record<string, unknown>;
  generation_time_ms: number;
}

export interface FetchAdaptationPriorityParams {
  year?: number;
  scenario?: string;
  model?: string;
  month?: number;
  corporation?: GbaCorporationName | null;
}

export async function fetchAdaptationPriorityWards(
  params: FetchAdaptationPriorityParams = {},
  options: ApiRequestOptions = {},
): Promise<AdaptationPriorityWardsResponse> {
  const qs = new URLSearchParams();
  if (params.year !== undefined) qs.set("year", String(params.year));
  if (params.scenario) qs.set("scenario", params.scenario);
  if (params.model) qs.set("model", params.model);
  if (params.month !== undefined) qs.set("month", String(params.month));
  if (params.corporation) qs.set("corporation", params.corporation);
  const query = qs.toString();
  return fetchBackendJson<AdaptationPriorityWardsResponse>(
    `/api/adaptation-priority/wards${query ? `?${query}` : ""}`,
    { method: "GET" },
    { cacheTtlMs: 300_000, timeoutMs: 60_000, ...options },
  );
}

export async function fetchAdaptationPriorityWardDetail(
  wardUid: string,
  params: Omit<FetchAdaptationPriorityParams, "corporation"> = {},
  options: ApiRequestOptions = {},
): Promise<WardAdaptationPriorityDetailResponse> {
  const qs = new URLSearchParams();
  if (params.year !== undefined) qs.set("year", String(params.year));
  if (params.scenario) qs.set("scenario", params.scenario);
  if (params.model) qs.set("model", params.model);
  if (params.month !== undefined) qs.set("month", String(params.month));
  const query = qs.toString();
  return fetchBackendJson<WardAdaptationPriorityDetailResponse>(
    `/api/adaptation-priority/wards/${encodeURIComponent(wardUid)}${query ? `?${query}` : ""}`,
    { method: "GET" },
    { cacheTtlMs: 300_000, timeoutMs: 60_000, ...options },
  );
}

export interface JoinedAdaptationPriorityGeoJson {
  geojson: GeoJSON.FeatureCollection;
  renderedWards: number;
  validWards: number;
  partialWards: number;
  unavailableWards: number;
}

export function buildAdaptationPriorityGeoJson(
  boundaries: GeoJSON.FeatureCollection,
  priorityResp: AdaptationPriorityWardsResponse | null,
  selectedWardUid: string | null,
  corporationFilter: GbaCorporationName | null,
): JoinedAdaptationPriorityGeoJson {
  const byUid = new Map<string, WardAdaptationPriorityItem>();
  if (priorityResp) {
    for (const w of priorityResp.wards) {
      byUid.set(w.gba_ward_uid, w);
    }
  }

  let validWards = 0;
  let partialWards = 0;
  let unavailableWards = 0;
  const features: GeoJSON.Feature[] = [];

  for (const feat of boundaries.features) {
    const props = (feat.properties ?? {}) as Record<string, unknown>;
    const uid = String(props.gba_ward_uid ?? "");
    const corp = String(props.corporation ?? "");
    if (!uid) continue;
    if (corporationFilter && corp !== corporationFilter) continue;

    const item = byUid.get(uid) ?? null;
    const score = item?.priority_score ?? null;
    const unavailable = score === null || !Number.isFinite(score);
    const completeness = item?.data_completeness ?? "unavailable";
    const partial = !unavailable && completeness === "partial";

    if (unavailable) {
      unavailableWards += 1;
    } else {
      validWards += 1;
      if (partial) partialWards += 1;
    }

    const hoverValue = unavailable
      ? "Unavailable"
      : `${score.toFixed(1)} / 100 · ${item?.priority_category} (#${item?.baseline_rank ?? "—"})`;
    const hoverSublabel = unavailable
      ? "Insufficient dimension coverage"
      : `${item?.dominant_driver ? `Driver: ${item.dominant_driver}` : "4-dim API"} · ${
          partial ? "Partial coverage" : "Complete"
        }`;

    features.push({
      type: "Feature",
      geometry: feat.geometry,
      properties: {
        gba_ward_uid: uid,
        ward_name: item?.ward_name ?? String(props.ward_name ?? uid),
        corporation: item?.corporation ?? corp,
        ward_area_km2: item?.ward_area_km2 ?? Number(props.ward_area_km2 ?? 0),
        intersecting_h3_cell_count:
          item?.intersecting_h3_cell_count ??
          Number(props.intersecting_h3_cell_count ?? 0),
        is_small_ward_sub_h3_r8: Boolean(
          item?.is_small_ward_sub_h3_r8 ?? props.is_small_ward_sub_h3_r8,
        ),
        score: unavailable ? null : score,
        unavailable,
        partial,
        completeness_status: completeness,
        coverage_fraction: item?.min_dimension_coverage_fraction ?? 0,
        priority_category: item?.priority_category ?? "Unavailable",
        hover_value: hoverValue,
        hover_sublabel: hoverSublabel,
        selected: selectedWardUid === uid,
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
