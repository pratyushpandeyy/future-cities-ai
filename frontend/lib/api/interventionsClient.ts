import { fetchBackendJson, type ApiRequestOptions } from "./config";
import type { GbaCorporationName, WardCompletenessStatus } from "./urbanWardsClient";

export type InterventionCategory =
  | "Urban greening"
  | "Built environment"
  | "Public realm and mobility"
  | "Blue-green infrastructure"
  | "Community and public-health adaptation";

export type SuitabilityCategory =
  | "Strong candidate"
  | "Potential candidate"
  | "Limited suitability"
  | "Insufficient data";

export type EvidenceQuality = "high" | "moderate" | "limited";
export type EvidenceConfidence = "high" | "moderate" | "low";
export type TimeHorizon = "short_term" | "medium_term" | "long_term";

export interface InterventionScoreFactor {
  indicator_key: string;
  label: string;
  value: number | null;
  unit: string;
  weight: number;
  direction: "positive" | "negative_penalty";
  contribution: number;
  rationale: string;
}

export interface InterventionEvidenceSource {
  title: string;
  publisher_or_authors: string;
  publication_year: number;
  url_or_doi: string;
  evidence_summary: string;
  what_evidence_establishes: string;
  limitations_and_applicability: string;
}

export interface SupportingIndicatorEvidence {
  indicator_key: string;
  label: string;
  value: number | null;
  unit: string;
  valid_area_coverage_fraction?: number | null;
  completeness_status?: WardCompletenessStatus | null;
}

export interface WardInterventionAssessment {
  intervention_id: string;
  name: string;
  category: InterventionCategory;
  suitability_category: SuitabilityCategory;
  suitability_score?: number | null;
  suitability_score_note?: string;
  evidence_quality: EvidenceQuality;
  evidence_confidence?: EvidenceConfidence;
  evidence_confidence_rationale?: string;
  implementation_feasibility_status?: "unverified_requires_site_audit";
  implementation_feasibility_note?: string;
  indicative_time_horizon: TimeHorizon;
  indicative_complexity: string;
  problem_addressed: string;
  supporting_indicators: SupportingIndicatorEvidence[];
  scoring_breakdown?: InterventionScoreFactor[];
  reasons_for_suitability: string[];
  reasons_against_suitability: string[];
  lower_rank_explanation?: string | null;
  missing_information: string[];
  implementation_considerations: {
    implementation_requirements?: string[];
    land_and_space_requirements?: string;
    infrastructure_dependencies?: string[];
    maintenance_requirements?: string[];
    potential_co_benefits?: string[];
    potential_trade_offs?: string[];
    equity_considerations?: string[];
    indicative_horizon_note?: string;
  };
  evidence_sources: InterventionEvidenceSource[];
  suitability_vs_effectiveness_note: string;
}

export interface WardInterventionsResponse {
  city: string;
  library_version: string;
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
  month: number;
  ward_data_completeness: WardCompletenessStatus;
  adaptation_priority_context: Record<string, unknown>;
  suitability_counts: Record<string, number>;
  interventions: WardInterventionAssessment[];
  scientific_guardrails: string[];
  generation_time_ms: number;
}

export interface FetchWardInterventionsParams {
  year?: number;
  scenario?: string;
  model?: string;
  month?: number;
}

export async function fetchWardInterventions(
  wardUid: string,
  params: FetchWardInterventionsParams = {},
  options: ApiRequestOptions = {},
): Promise<WardInterventionsResponse> {
  const qs = new URLSearchParams();
  if (params.year !== undefined) qs.set("year", String(params.year));
  if (params.scenario) qs.set("scenario", params.scenario);
  if (params.model) qs.set("model", params.model);
  if (params.month !== undefined) qs.set("month", String(params.month));
  const query = qs.toString();
  return fetchBackendJson<WardInterventionsResponse>(
    `/api/interventions/wards/${encodeURIComponent(wardUid)}${query ? `?${query}` : ""}`,
    { method: "GET" },
    { cacheTtlMs: 300_000, timeoutMs: 60_000, ...options },
  );
}

export interface CrossWardInterventionComparisonResponse {
  city: string;
  library_version: string;
  intervention_id: string;
  intervention_name: string;
  category: InterventionCategory;
  scenario: string;
  resolved_ssp?: string | null;
  year: number;
  month: number;
  corporation_filter?: string | null;
  ward_count: number;
  suitability_counts: Record<string, number>;
  wards: Array<{
    gba_ward_uid: string;
    ward_name: string;
    corporation: string;
    is_small_ward_sub_h3_r8: boolean;
    ward_data_completeness: WardCompletenessStatus;
    suitability_category: SuitabilityCategory;
    primary_reason: string;
    priority_category_context: string;
  }>;
  scientific_guardrails: string[];
  generation_time_ms: number;
}

export async function fetchCrossWardInterventionComparison(
  interventionId: string,
  params: FetchWardInterventionsParams & { corporation?: GbaCorporationName | null } = {},
  options: ApiRequestOptions = {},
): Promise<CrossWardInterventionComparisonResponse> {
  const qs = new URLSearchParams();
  qs.set("intervention_id", interventionId);
  if (params.year !== undefined) qs.set("year", String(params.year));
  if (params.scenario) qs.set("scenario", params.scenario);
  if (params.model) qs.set("model", params.model);
  if (params.month !== undefined) qs.set("month", String(params.month));
  if (params.corporation) qs.set("corporation", params.corporation);
  return fetchBackendJson<CrossWardInterventionComparisonResponse>(
    `/api/interventions/compare?${qs.toString()}`,
    { method: "GET" },
    { cacheTtlMs: 300_000, timeoutMs: 60_000, ...options },
  );
}

export function formatTimeHorizonLabel(horizon: TimeHorizon): string {
  switch (horizon) {
    case "short_term":
      return "Short-term";
    case "medium_term":
      return "Medium-term";
    case "long_term":
      return "Long-term";
    default:
      return horizon;
  }
}
