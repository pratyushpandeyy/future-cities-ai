/**
 * Stage 17 — Typed Frontend API Client for Urban Adaptation Decision Intelligence.
 */

import { fetchBackendJson, type ApiRequestOptions } from "./config";

export interface EvidenceAttributeSnapshot {
  key: string;
  label: string;
  value: number | null;
  unit: string;
  city_ward_median: number | null;
  source: string;
  data_period: string;
  native_resolution: string;
  valid_area_coverage_fraction: number | null;
  completeness_status: string;
  epistemic_class:
    | "observed_or_mapped"
    | "model_derived"
    | "projected_climatology"
    | "normative_index";
  limitation_note: string;
}

export interface SpatialClusterContext {
  daytime_cluster: string;
  daytime_local_i: number | null;
  daytime_p_value: number | null;
  daytime_fdr_q_value: number | null;
  nighttime_cluster: string;
  nighttime_local_i: number | null;
  nighttime_p_value: number | null;
  nighttime_fdr_q_value: number | null;
  dominant_thermal_regime: string;
  cluster_note: string;
}

export interface InfrastructureContextSummary {
  network_accessibility_score: number | null;
  nearest_park_walk_m: number | null;
  nearest_hospital_walk_m: number | null;
  accessibility_completeness: string;
  parks_inside_ward: number;
  healthcare_inside_ward: number;
  aq_stations_inside_ward: number;
  inventory_backend: string;
  distance_distinction_note: string;
}

export interface EvidenceMatchedIntervention {
  intervention_id: string;
  name: string;
  category: string;
  suitability_category: string;
  suitability_score: number | null;
  evidence_confidence: string;
  evidence_confidence_rationale: string;
  feasibility_proxy_status: string;
  feasibility_proxy_note: string;
  indicative_time_horizon: string;
  indicative_complexity: string;
  relevance_summary: string;
  supporting_observed_attributes: EvidenceAttributeSnapshot[];
  supporting_thermal_evidence: string[];
  relevant_vulnerability_dimensions: string[];
  cautions_and_missing_info: string[];
  hypothesis_note: string;
}

export interface WardAdaptationDecisionResponse {
  ward_uid: string;
  ward_name: string;
  corporation: string;
  ward_area_km2: number;
  intersecting_h3_cell_count: number;
  scenario_context: {
    year: number;
    scenario: string;
    model: string;
    month: number | null;
  };
  adaptation_priority_summary: {
    adaptation_priority_score: number | null;
    priority_category: string | null;
    city_rank: number | null;
    corporation_rank: number | null;
    ranking_robustness: string | null;
    note: string;
  };
  climate_and_thermal_context: EvidenceAttributeSnapshot[];
  urban_characteristics: EvidenceAttributeSnapshot[];
  dominant_environmental_characteristics: string[];
  spatial_cluster_context: SpatialClusterContext;
  infrastructure_context: InfrastructureContextSummary;
  matched_interventions: EvidenceMatchedIntervention[];
  data_confidence_summary: {
    missing_physical_attributes: string[];
    morphology_gap_area_fraction: number;
    accessibility_completeness: string;
    small_ward_resolution_caveat: boolean;
  };
  key_limitations_and_unresolved_questions: string[];
  epistemic_guardrails: string[];
}

export interface DecisionComparisonSide {
  ward_uid: string;
  ward_name: string;
  corporation: string;
  ward_area_km2: number;
  adaptation_priority_score: number | null;
  adaptation_priority_category: string | null;
  cmip6_heat_hazard_score: number | null;
  viirs_day_lst_c: number | null;
  viirs_night_lst_c: number | null;
  landsat_track_b_delta_lst_c: number | null;
  building_footprint_pct: number | null;
  built_up_pct: number | null;
  tree_cover_pct: number | null;
  bare_land_pct: number | null;
  population_exposure_score: number | null;
  network_accessibility_score: number | null;
  nearest_park_walk_m: number | null;
  parks_inside_ward: number;
  healthcare_inside_ward: number;
  daytime_lisa_cluster: string;
  nighttime_lisa_cluster: string;
  leading_interventions: string[];
}

export interface InterventionComparisonRow {
  intervention_id: string;
  name: string;
  category: string;
  ward_a_suitability: string;
  ward_a_score: number | null;
  ward_b_suitability: string;
  ward_b_score: number | null;
  score_diff_a_minus_b: number | null;
  ward_a_confidence: string;
  ward_b_confidence: string;
}

export interface WardDecisionComparisonResponse {
  ward_a: DecisionComparisonSide;
  ward_b: DecisionComparisonSide;
  scenario_context: {
    year: number;
    scenario: string;
    model: string;
    month: number | null;
  };
  why_leading_options_differ: string[];
  intervention_comparison: InterventionComparisonRow[];
  comparability_and_missing_data_notes: string[];
  epistemic_guardrails: string[];
}

export async function fetchWardAdaptationDecision(
  params: {
    wardUid: string;
    year?: number;
    scenario?: string;
    model?: string;
    month?: number;
  },
  options?: ApiRequestOptions,
): Promise<WardAdaptationDecisionResponse> {
  const qs = new URLSearchParams({
    year: String(params.year ?? 2050),
    scenario: params.scenario ?? "ssp245",
    month: String(params.month ?? 4),
  });
  if (params.model) qs.set("model", params.model);
  return fetchBackendJson<WardAdaptationDecisionResponse>(
    `/api/adaptation-decision/wards/${encodeURIComponent(params.wardUid)}?${qs.toString()}`,
    { method: "GET" },
    {
      cacheTtlMs: 5 * 60 * 1000,
      timeoutMs: 60_000,
      ...options,
    },
  );
}

export interface EvidenceMatrixRow {
  ward_uid: string;
  ward_name: string;
  category: string;
  attribute: string;
  value: number | null;
  unit: string;
  source: string;
  source_year: string;
  coverage_fraction: number | null;
  completeness_status: string;
  qualification: string;
}

export interface DemoWardPlanningBrief {
  ward_uid: string;
  ward_name: string;
  context_tag: string;
  main_environmental_characteristics: string[];
  thermal_context: string[];
  exposure_and_vulnerability: string[];
  potential_adaptation_priorities: string[];
  evidence_gaps: string[];
}

export interface DemoWardNarrativeProfile {
  ward_uid: string;
  ward_name: string;
  corporation: string;
  context_tag: string;
  summary_points: string[];
}

export interface DemoWardInterventionItem {
  intervention_id: string;
  name: string;
  category: string;
  suitability_category: string;
  suitability_score: number | null;
  evidence_confidence: string;
  feasibility_proxy_status: string;
  relevance_summary: string;
}

export interface DemoWardRecord {
  ward_uid: string;
  ward_name: string;
  corporation: string;
  context_tag: string;
  ward_area_km2: number;
  intersecting_h3_cell_count: number;
  is_small_ward_sub_h3_r8: boolean;
  morphology_gap_area_fraction: number;
  building_footprint_pct: number | null;
  built_up_pct: number | null;
  road_length_density_km_per_km2: number | null;
  intersection_density_per_km2: number | null;
  tree_cover_pct: number | null;
  water_cover_pct: number | null;
  bare_land_pct: number | null;
  cropland_pct: number | null;
  elevation_m: number | null;
  slope_deg: number | null;
  population_density_per_km2: number | null;
  landsat_track_b_delta_lst_c: number | null;
  landsat_track_b_coverage: number | null;
  viirs_day_lst_c: number | null;
  viirs_night_lst_c: number | null;
  viirs_day_night_diff_c: number | null;
  viirs_pre_monsoon_day_c: number | null;
  viirs_pre_monsoon_night_c: number | null;
  viirs_unique_pixels: number;
  lisa_day_cluster: string;
  lisa_day_p: number | null;
  lisa_day_q: number | null;
  lisa_night_cluster: string;
  lisa_night_p: number | null;
  lisa_night_q: number | null;
  heat_hazard_score: number | null;
  population_exposure_score: number | null;
  heat_sensitivity_score: number | null;
  adaptive_capacity_deficit_score: number | null;
  green_cooling_score: number | null;
  adaptation_priority_score: number | null;
  priority_category: string | null;
  gba_rank: number | null;
  corp_rank: number | null;
  corp_total: number | null;
  api_data_completeness: string;
  ranking_robustness: string | null;
  network_accessibility_score: number | null;
  network_connectivity_score: number | null;
  nearest_park_walk_m: number | null;
  nearest_hospital_walk_m: number | null;
  accessibility_completeness: string;
  accessibility_coverage: number | null;
  parks_inside_ward: number;
  healthcare_inside_ward: number;
  interventions: DemoWardInterventionItem[];
}

export interface ThreeWardDemonstrationResponse {
  scenario_context: {
    year: number;
    scenario: string;
    model: string;
    month: number | null;
  };
  wards: DemoWardRecord[];
  evidence_matrix: EvidenceMatrixRow[];
  why_neighbourhoods_differ: {
    ward_profiles: DemoWardNarrativeProfile[];
    comparative_analysis: {
      most_pronounced_differences: string[];
      attributes_associated_with_thermal_patterns: string[];
      cross_dataset_consistencies: string[];
      where_datasets_disagree: string[];
      remaining_uncertainties: string[];
    };
  };
  adaptation_planning_summary: DemoWardPlanningBrief[];
  scientific_qualifications: string[];
}

export async function fetchThreeWardDemonstration(
  params?: {
    year?: number;
    scenario?: string;
    model?: string;
    month?: number;
  },
  options?: ApiRequestOptions,
): Promise<ThreeWardDemonstrationResponse> {
  const qs = new URLSearchParams({
    year: String(params?.year ?? 2050),
    scenario: params?.scenario ?? "ssp245",
    month: String(params?.month ?? 4),
  });
  if (params?.model) qs.set("model", params.model);
  return fetchBackendJson<ThreeWardDemonstrationResponse>(
    `/api/adaptation-decision/demonstration?${qs.toString()}`,
    { method: "GET" },
    {
      cacheTtlMs: 10 * 60 * 1000,
      timeoutMs: 60_000,
      ...options,
    },
  );
}

export async function fetchWardDecisionComparison(
  params: {
    wardA: string;
    wardB: string;
    year?: number;
    scenario?: string;
    model?: string;
    month?: number;
  },
  options?: ApiRequestOptions,
): Promise<WardDecisionComparisonResponse> {
  const qs = new URLSearchParams({
    ward_a: params.wardA,
    ward_b: params.wardB,
    year: String(params.year ?? 2050),
    scenario: params.scenario ?? "ssp245",
    month: String(params.month ?? 4),
  });
  if (params.model) qs.set("model", params.model);
  return fetchBackendJson<WardDecisionComparisonResponse>(
    `/api/adaptation-decision/compare?${qs.toString()}`,
    { method: "GET" },
    {
      cacheTtlMs: 5 * 60 * 1000,
      timeoutMs: 60_000,
      ...options,
    },
  );
}
