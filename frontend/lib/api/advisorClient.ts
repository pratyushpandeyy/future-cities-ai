/**
 * Typed frontend client for the grounded AI Climate Advisor endpoint:
 * - POST /api/advisor/query
 *
 * Strictly mirrors backend Pydantic schemas (`AdvisorQueryRequest`,
 * `AdvisorResponse`, `AdvisorGroundedAnalysis`, `AdvisorEvidenceItem`,
 * `AdvisorAdaptationConsideration`, `AdvisorCitation`) without inventing
 * response fields or duplicating backend scientific logic.
 */

import { fetchBackendJson, type ApiRequestOptions } from "./config";

export type AdvisorRequestedAggregation =
  | "cell"
  | "ward"
  | "admin_unit"
  | "neighbourhood"
  | "city_wide";

export type AdvisorEvidenceCategory =
  | "modelled"
  | "gridded_live_estimate"
  | "projected"
  | "urban_context"
  | "deterministic_screening";

export type AdvisorEvidenceAvailability = "available" | "partial" | "unavailable";

export type AdvisorConfidenceLevel = "high" | "medium" | "low";

export interface AdvisorQueryRequest {
  query_text: string;
  selected_preferences?: string[];
  current_scenario_state?: Record<string, unknown> | null;
  h3_cell_id?: string | null;
  ward_uid?: string | null;
  comparison_ward_uid?: string | null;
  admin_level?: "municipality" | "gram_panchayat" | "village" | "taluk" | null;
  admin_unit_id?: string | null;
  comparison_admin_unit_id?: string | null;
  neighbourhood?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  requested_aggregation?: AdvisorRequestedAggregation;
  ssp_scenario?: string | null;
  climate_model?: string | null;
  target_year?: number | null;
  month?: number | null;
  comparison_scenario?: string | null;
  comparison_year?: number | null;
  comparison_month?: number | null;
  include_live_environment?: boolean;
}

export interface AdvisorEvidenceItem {
  category: AdvisorEvidenceCategory;
  label: string;
  value: string;
  unit?: string | null;
  source: string;
  spatial_resolution: string;
  temporal_coverage?: string | null;
  availability: AdvisorEvidenceAvailability;
}

export interface AdvisorAdaptationConsideration {
  intervention: string;
  rationale: string;
  evidence_basis: string;
  impact_status: "unquantified_requires_local_study";
  caveat: string;
}

export interface AdvisorCitation {
  title: string;
  publisher: string;
  year?: number | string | null;
  url?: string | null;
  source_type: "structured_evidence" | "retrieved_knowledge";
}

export interface AdvisorGroundedAnalysis {
  direct_answer: string;
  key_findings: string[];
  evidence_used: AdvisorEvidenceItem[];
  adaptation_considerations: AdvisorAdaptationConsideration[];
  limitations_and_gaps: string[];
  missing_information?: string[];
  suggested_next_investigations?: string[];
  evidence_epistemic_note?: string | null;
  confidence_level: AdvisorConfidenceLevel;
  confidence_rationale: string;
  citations: AdvisorCitation[];
  reasoning_source: string;
}

export interface AdvisorSystemAudit {
  geocoder_provider?: string | null;
  climate_data_mode: string;
  ml_model_version?: string | null;
  ml_scoring_source: string;
  rag_retrieval_mode: string;
  rag_chunk_count: number;
  recommendation_model: string;
  fallback_notes: string[];
}

export interface AdvisorResponse {
  interpreted_query: string;
  grounded_analysis?: AdvisorGroundedAnalysis | null;
  direct_answer?: string | null;
  key_findings: string[];
  evidence_used: AdvisorEvidenceItem[];
  adaptation_considerations: AdvisorAdaptationConsideration[];
  limitations_and_gaps: string[];
  confidence_level?: AdvisorConfidenceLevel | null;
  citations: AdvisorCitation[];
  structured_evidence?: Record<string, unknown> | null;
  rag_grounding_summary?: string | null;
  recommendation_summary?: string;
  key_risks?: string[];
  confidence_note?: string;
  system_audit?: AdvisorSystemAudit;
}

export const ADVISOR_EVIDENCE_CATEGORY_META: Record<
  AdvisorEvidenceCategory,
  { label: string; shortLabel: string; accentClass: string }
> = {
  modelled: {
    label: "Modelled Surface Heat",
    shortLabel: "Modelled",
    accentClass: "text-amber-300",
  },
  gridded_live_estimate: {
    label: "Gridded Live Estimates",
    shortLabel: "Gridded Live",
    accentClass: "text-sky-300",
  },
  projected: {
    label: "CMIP6 Climate Projections",
    shortLabel: "Projected",
    accentClass: "text-emerald-300",
  },
  urban_context: {
    label: "Urban & Environmental Context",
    shortLabel: "Urban Context",
    accentClass: "text-slate-300",
  },
  deterministic_screening: {
    label: "Deterministic Intervention Screening",
    shortLabel: "Screening",
    accentClass: "text-teal-300",
  },
};

const DEFAULT_ADVISOR_TIMEOUT_MS = 45_000;

/**
 * Submit a grounded climate intelligence query to POST /api/advisor/query.
 */
export async function queryClimateAdvisor(
  payload: AdvisorQueryRequest,
  options: ApiRequestOptions = {},
): Promise<AdvisorResponse> {
  const trimmed = payload.query_text.trim();
  if (!trimmed) {
    throw new Error("Advisor query_text must not be empty.");
  }

  const normalizedPayload: AdvisorQueryRequest = {
    ...payload,
    query_text: trimmed,
    include_live_environment: payload.include_live_environment ?? true,
  };

  return fetchBackendJson<AdvisorResponse>(
    "/api/advisor/query",
    {
      method: "POST",
      body: JSON.stringify(normalizedPayload),
    },
    {
      bypassCache: true,
      timeoutMs: DEFAULT_ADVISOR_TIMEOUT_MS,
      ...options,
    },
  );
}

/**
 * Resolve the structured grounded analysis object from an AdvisorResponse,
 * reading either `grounded_analysis` or the top-level mirrored fields.
 * Never fabricates fields when absent.
 */
export function resolveGroundedAnalysis(
  response: AdvisorResponse | null | undefined,
): AdvisorGroundedAnalysis | null {
  if (!response) {
    return null;
  }
  if (response.grounded_analysis) {
    return response.grounded_analysis;
  }
  if (!response.direct_answer) {
    return null;
  }
  return {
    direct_answer: response.direct_answer,
    key_findings: response.key_findings ?? [],
    evidence_used: response.evidence_used ?? [],
    adaptation_considerations: response.adaptation_considerations ?? [],
    limitations_and_gaps: response.limitations_and_gaps ?? [],
    confidence_level: response.confidence_level ?? "medium",
    confidence_rationale: response.confidence_note ?? "",
    citations: response.citations ?? [],
    reasoning_source: "backend_advisor",
  };
}

/**
 * Group evidence items into the four canonical scientific categories,
 * preserving backend ordering and omitting empty categories.
 */
export function groupAdvisorEvidence(
  items: AdvisorEvidenceItem[],
): Array<{ category: AdvisorEvidenceCategory; items: AdvisorEvidenceItem[] }> {
  const order: AdvisorEvidenceCategory[] = [
    "modelled",
    "gridded_live_estimate",
    "projected",
    "urban_context",
    "deterministic_screening",
  ];
  const buckets = new Map<AdvisorEvidenceCategory, AdvisorEvidenceItem[]>();
  for (const item of items) {
    const existing = buckets.get(item.category);
    if (existing) {
      existing.push(item);
    } else {
      buckets.set(item.category, [item]);
    }
  }
  return order
    .filter((category) => (buckets.get(category)?.length ?? 0) > 0)
    .map((category) => ({
      category,
      items: buckets.get(category) ?? [],
    }));
}
