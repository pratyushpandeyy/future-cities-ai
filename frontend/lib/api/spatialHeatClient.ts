/**
 * Stage 16 — Typed Frontend API Client for Spatially Robust Urban Heat Analysis.
 */

import { fetchBackendJson, type ApiRequestOptions } from "./config";

export type SpatialHeatScope = "gba_wards" | "metro_unique_viirs_pixels";
export type LisaClusterType = "HH" | "LL" | "HL" | "LH" | "NS";

export interface GlobalMoranItem {
  variable_key: string;
  variable_label: string;
  unit: string;
  morans_i: number | null;
  expected_i: number | null;
  z_score: number | null;
  permutation_p_value: number | null;
  fdr_q_value: number | null;
  sample_size: number;
  missing_count: number;
  clustering_strength:
    | "strong_clustering"
    | "moderate_clustering"
    | "weak_or_none"
    | "unavailable";
}

export interface LisaWardClusterItem {
  ward_uid: string;
  ward_name: string;
  corporation: string;
  value: number | null;
  local_i: number | null;
  p_value: number | null;
  fdr_q_value: number | null;
  cluster_type: LisaClusterType;
}

export interface LisaSummaryBlock {
  variable_key: string;
  variable_label: string;
  permutations: number;
  alpha: number;
  counts_by_cluster: Record<string, number>;
  fdr_significant_count: number;
  top_hh_wards: LisaWardClusterItem[];
  top_ll_wards: LisaWardClusterItem[];
  wards: LisaWardClusterItem[];
}

export interface SpatialAutocorrelationResponse {
  scope: SpatialHeatScope;
  scope_label: string;
  weights_specification: string;
  island_count: number;
  median_neighbors: number;
  permutations: number;
  global_moran: GlobalMoranItem[];
  local_lisa_gba_day: LisaSummaryBlock | null;
  local_lisa_gba_night: LisaSummaryBlock | null;
  scientific_disclaimer: string;
}

export interface StratumSummaryItem {
  stratum_key: string;
  stratum_label: string;
  classification_basis: string;
  n_unique_pixels: number;
  built_up_median_pct: number;
  tree_cover_median_pct: number;
  bare_land_median_pct: number;
  cropland_median_pct: number;
  building_footprint_median_pct: number | null;
  day_lst_median_c: number;
  night_lst_median_c: number;
  day_night_diff_median_c: number;
  within_stratum_built_vs_day_rho: number | null;
  within_stratum_built_vs_night_rho: number | null;
  within_stratum_tree_vs_day_rho: number | null;
  within_stratum_tree_vs_night_rho: number | null;
}

export interface UrbanPeriUrbanResponse {
  spatial_unit: string;
  total_unique_pixels: number;
  admin_strata: StratumSummaryItem[];
  landcover_strata: StratumSummaryItem[];
  pooled_built_vs_day_rho: number;
  pooled_built_vs_night_rho: number;
  pooled_cropland_vs_day_rho: number;
  pooled_cropland_vs_night_rho: number;
  reversal_finding: string;
  classification_limitations: string[];
  scientific_disclaimer: string;
}

export interface RobustRelationshipItem {
  attribute_key: string;
  attribute_label: string;
  thermal_key: string;
  thermal_label: string;
  sample_size: number;
  spatial_block_count: number;
  raw_pearson_r: number | null;
  raw_spearman_rho: number | null;
  trimmed_spearman_rho: number | null;
  stratified_adjusted_rho: number | null;
  bootstrap_ci_low: number | null;
  bootstrap_ci_high: number | null;
  raw_p_value: number | null;
  fdr_q_value: number | null;
  persists_under_spatial_bootstrap: boolean;
  effect_size_tier: "strong" | "moderate" | "weak" | "negligible" | "unavailable";
}

export interface RobustRelationshipsResponse {
  scope: SpatialHeatScope;
  scope_label: string;
  spatial_unit: string;
  bootstrap_method: string;
  stratification_control: string;
  bootstrap_resamples: number;
  relationships: RobustRelationshipItem[];
  scientific_disclaimer: string;
}

export async function fetchSpatialHeatAutocorrelation(
  scope: SpatialHeatScope = "gba_wards",
  options?: ApiRequestOptions,
): Promise<SpatialAutocorrelationResponse> {
  const qs = new URLSearchParams({ scope });
  return fetchBackendJson<SpatialAutocorrelationResponse>(
    `/api/spatial-heat/autocorrelation?${qs.toString()}`,
    { method: "GET" },
    {
      cacheTtlMs: 30 * 60 * 1000,
      timeoutMs: 60_000,
      ...options,
    },
  );
}

export async function fetchUrbanPeriUrbanAnalysis(
  options?: ApiRequestOptions,
): Promise<UrbanPeriUrbanResponse> {
  return fetchBackendJson<UrbanPeriUrbanResponse>(
    "/api/spatial-heat/urban-peri-urban",
    { method: "GET" },
    {
      cacheTtlMs: 30 * 60 * 1000,
      timeoutMs: 60_000,
      ...options,
    },
  );
}

export async function fetchRobustHeatRelationships(
  scope: SpatialHeatScope = "gba_wards",
  options?: ApiRequestOptions,
): Promise<RobustRelationshipsResponse> {
  const qs = new URLSearchParams({ scope });
  return fetchBackendJson<RobustRelationshipsResponse>(
    `/api/spatial-heat/robust-relationships?${qs.toString()}`,
    { method: "GET" },
    {
      cacheTtlMs: 30 * 60 * 1000,
      timeoutMs: 60_000,
      ...options,
    },
  );
}
