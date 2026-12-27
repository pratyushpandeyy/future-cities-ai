/**
 * Stage 15 — Typed Frontend API Client for Urban Attribute Intelligence,
 * Ward-to-Ward Comparison, and Descriptive Heat-Attribute Analysis.
 */

import { fetchBackendJson, type ApiRequestOptions } from "./config";
import type { WardCompletenessStatus } from "./urbanWardsClient";

export type AttributeSectionKey =
  | "urban_form"
  | "natural_environment"
  | "terrain_and_population"
  | "thermal_context";

export type ComparisonGroupKey =
  | AttributeSectionKey
  | "vulnerability_and_accessibility";

export type HeatCorrelationScope = "gba_wards" | "metro_unique_viirs_pixels";

export interface AttributeMetricItem {
  key: string;
  label: string;
  section: AttributeSectionKey;
  value: number | null;
  unit: string;
  source: string;
  data_period: string;
  native_resolution: string;
  aggregation_method: string;
  valid_area_coverage_fraction: number | null;
  contributing_cell_count: number;
  missing_cell_count: number;
  completeness_status: WardCompletenessStatus;
  city_ward_median: number | null;
  limitation_note: string;
}

export interface WardAttributeProfileResponse {
  ward_uid: string;
  ward_name: string;
  corporation: string;
  ward_area_km2: number;
  intersecting_h3_cell_count: number;
  morphology_gap_area_fraction: number;
  urban_form: AttributeMetricItem[];
  natural_environment: AttributeMetricItem[];
  terrain_and_population: AttributeMetricItem[];
  thermal_context: AttributeMetricItem[];
  scientific_disclosures: string[];
}

export interface WardComparisonSummarySide {
  ward_uid: string;
  ward_name: string;
  corporation: string;
  ward_area_km2: number;
  intersecting_h3_cell_count: number;
  morphology_gap_area_fraction: number;
}

export interface WardComparisonMetricRow {
  key: string;
  label: string;
  group: ComparisonGroupKey;
  unit: string;
  ward_a_value: number | null;
  ward_b_value: number | null;
  absolute_diff: number | null;
  relative_diff_pct: number | null;
  ward_a_available: boolean;
  ward_b_available: boolean;
  comparable: boolean;
  scale_min: number;
  scale_max: number;
  source: string;
  data_period: string;
  note: string | null;
}

export interface WardComparisonResponse {
  ward_a: WardComparisonSummarySide;
  ward_b: WardComparisonSummarySide;
  scenario_context: {
    year: number;
    scenario: string;
    model: string;
    month: number | null;
  };
  key_differences: string[];
  rows: WardComparisonMetricRow[];
  scientific_disclosures: string[];
}

export interface HeatAttributeCorrelationItem {
  attribute_key: string;
  attribute_label: string;
  attribute_unit: string;
  thermal_key: string;
  thermal_label: string;
  thermal_unit: string;
  pearson_r: number | null;
  pearson_p: number | null;
  spearman_rho: number | null;
  spearman_p: number | null;
  sample_size: number;
  total_units_in_scope: number;
  coverage_fraction: number;
  spatial_unit: string;
  spatial_support_note: string;
  direction: "positive" | "negative" | "negligible" | "unavailable";
}

export interface HeatAttributeAnalysisResponse {
  scope: HeatCorrelationScope;
  scope_label: string;
  spatial_support_summary: string;
  observational_disclaimer: string;
  correlations: HeatAttributeCorrelationItem[];
}

export async function fetchWardAttributeProfile(
  wardUid: string,
  options?: ApiRequestOptions,
): Promise<WardAttributeProfileResponse> {
  return fetchBackendJson<WardAttributeProfileResponse>(
    `/api/urban-attributes/wards/${encodeURIComponent(wardUid)}`,
    { method: "GET" },
    {
      cacheTtlMs: 15 * 60 * 1000,
      timeoutMs: 30_000,
      ...options,
    },
  );
}

export async function fetchWardComparison(
  params: {
    wardA: string;
    wardB: string;
    year?: number;
    scenario?: string;
    model?: string;
    month?: number;
  },
  options?: ApiRequestOptions,
): Promise<WardComparisonResponse> {
  const qs = new URLSearchParams({
    ward_a: params.wardA,
    ward_b: params.wardB,
    year: String(params.year ?? 2050),
    scenario: params.scenario ?? "ssp245",
    month: String(params.month ?? 4),
  });
  if (params.model) {
    qs.set("model", params.model);
  }
  return fetchBackendJson<WardComparisonResponse>(
    `/api/urban-attributes/compare?${qs.toString()}`,
    { method: "GET" },
    {
      cacheTtlMs: 5 * 60 * 1000,
      timeoutMs: 60_000,
      ...options,
    },
  );
}

export interface UrbanWardCatalogItem {
  gba_ward_uid: string;
  ward_name: string;
  corporation: string;
  ward_area_km2: number;
}

export interface UrbanWardCatalogResponse {
  wards: UrbanWardCatalogItem[];
}

export async function fetchUrbanWardsCatalog(
  options?: ApiRequestOptions,
): Promise<UrbanWardCatalogResponse> {
  return fetchBackendJson<UrbanWardCatalogResponse>(
    "/api/urban-wards",
    { method: "GET" },
    {
      cacheTtlMs: 30 * 60 * 1000,
      timeoutMs: 20_000,
      ...options,
    },
  );
}

export async function fetchHeatAttributeCorrelations(
  scope: HeatCorrelationScope = "gba_wards",
  options?: ApiRequestOptions,
): Promise<HeatAttributeAnalysisResponse> {
  const qs = new URLSearchParams({ scope });
  return fetchBackendJson<HeatAttributeAnalysisResponse>(
    `/api/urban-attributes/heat-correlations?${qs.toString()}`,
    { method: "GET" },
    {
      cacheTtlMs: 15 * 60 * 1000,
      timeoutMs: 30_000,
      ...options,
    },
  );
}
