import { fetchBackendJson } from "./config";

export type ViirsSeasonKey =
  | "all"
  | "winter"
  | "pre_monsoon"
  | "monsoon"
  | "post_monsoon";

export type ViirsMetricKey =
  | "viirs_day_lst"
  | "viirs_night_lst"
  | "viirs_day_night_diff";

export interface SeasonalHeatProfile {
  season_key: string;
  season_label: string;
  day_lst_c: number | null;
  night_lst_c: number | null;
  day_night_diff_c: number | null;
  paired_day_night_diff_c: number | null;
  day_valid_fraction: number | null;
  night_valid_fraction: number | null;
}

export interface AnnualHeatProfile {
  year: number;
  day_lst_c: number | null;
  night_lst_c: number | null;
  day_night_diff_c: number | null;
}

export interface TemporalCapabilityRow {
  capability: string;
  represents: string;
  temporal_type: string;
}

export interface HistoricalHeatOverviewResponse {
  city: string;
  product: Record<string, unknown>;
  temporal_coverage: Record<string, unknown>;
  qc_filtering: Record<string, unknown>;
  spatial_aggregation: Record<string, unknown>;
  metro_summary: Record<string, unknown>;
  gba_ward_summary: Record<string, unknown>;
  seasonal_summary: Array<Record<string, unknown>>;
  descriptive_correlations_h3_r8: Record<string, Record<string, unknown>>;
  top_night_lst_wards: Array<Record<string, unknown>>;
  top_day_lst_wards: Array<Record<string, unknown>>;
  smallest_diurnal_diff_warm_night_wards: Array<Record<string, unknown>>;
  temporal_capability_table: TemporalCapabilityRow[];
  scientific_disclaimers: string[];
}

export interface HistoricalHeatGridScoreItem {
  h3_index: string;
  viirs_pixel_id: string;
  day_lst_c: number | null;
  night_lst_c: number | null;
  day_night_diff_c: number | null;
  day_anomaly_vs_metro_c: number | null;
  night_anomaly_vs_metro_c: number | null;
  day_valid_fraction: number | null;
  night_valid_fraction: number | null;
  persistent_day_warmth: boolean;
  persistent_night_warmth: boolean;
  persistent_day_and_night_warmth: boolean;
  small_diurnal_cooling_with_warm_night: boolean;
}

export interface HistoricalHeatGridScoresResponse {
  city: string;
  season: string;
  season_label: string;
  year: number | null;
  cell_count: number;
  unique_viirs_pixels: number;
  native_resolution_m: number;
  product_short_name: string;
  doi_url: string;
  cells: HistoricalHeatGridScoreItem[];
  scientific_disclaimers: string[];
}

export interface HistoricalHeatWardScoreItem {
  gba_ward_uid: string;
  ward_name: string;
  corporation: string;
  ward_area_km2: number;
  intersecting_h3_cell_count: number;
  unique_viirs_pixel_count: number;
  is_small_ward_sub_viirs_1km: boolean;
  valid_area_coverage_fraction: number;
  completeness_status: string;
  day_lst_c: number | null;
  night_lst_c: number | null;
  day_night_diff_c: number | null;
  day_anomaly_vs_metro_c: number | null;
  night_anomaly_vs_metro_c: number | null;
  day_valid_fraction: number | null;
  night_valid_fraction: number | null;
  persistent_day_warmth: boolean;
  persistent_night_warmth: boolean;
  persistent_day_and_night_warmth: boolean;
  small_diurnal_cooling_with_warm_night: boolean;
}

export interface HistoricalHeatWardScoresResponse {
  city: string;
  season: string;
  season_label: string;
  year: number | null;
  corporation_filter: string | null;
  ward_count: number;
  small_wards_sub_viirs_1km_count: number;
  native_resolution_m: number;
  product_short_name: string;
  doi_url: string;
  wards: HistoricalHeatWardScoreItem[];
  scientific_disclaimers: string[];
}

export interface HistoricalHeatUnitDetailResponse {
  city: string;
  geography_scope: "gba_ward" | "h3_r8_cell";
  unit_id: string;
  unit_name: string;
  corporation: string | null;
  area_km2: number | null;
  product_short_name: string;
  doi_url: string;
  native_resolution_m: number;
  temporal_window: string;
  total_composites: number;
  day_obs_count: number;
  night_obs_count: number;
  paired_obs_count: number;
  day_valid_fraction: number | null;
  night_valid_fraction: number | null;
  day_cloud_masked_fraction: number | null;
  night_cloud_masked_fraction: number | null;
  median_day_overpass_local_hr: number | null;
  median_night_overpass_local_hr: number | null;
  day_lst_median_c: number | null;
  day_lst_mean_c: number | null;
  day_lst_iqr_c: number | null;
  day_interannual_std_c: number | null;
  day_anomaly_vs_metro_c: number | null;
  night_lst_median_c: number | null;
  night_lst_mean_c: number | null;
  night_lst_iqr_c: number | null;
  night_interannual_std_c: number | null;
  night_anomaly_vs_metro_c: number | null;
  day_night_diff_c: number | null;
  paired_day_night_diff_c: number | null;
  persistent_day_warmth: boolean;
  persistent_night_warmth: boolean;
  persistent_day_and_night_warmth: boolean;
  small_diurnal_cooling_with_warm_night: boolean;
  intersecting_h3_cell_count: number | null;
  unique_viirs_pixel_count: number | null;
  viirs_pixel_id: string | null;
  valid_area_coverage_fraction: number | null;
  completeness_status: string;
  is_small_ward_sub_viirs_1km: boolean;
  resolution_warning: string | null;
  seasonal_profiles: SeasonalHeatProfile[];
  annual_profiles: AnnualHeatProfile[];
  temporal_capability_table: TemporalCapabilityRow[];
  scientific_disclaimers: string[];
}

export interface HistoricalHeatComparisonResponse {
  city: string;
  scope: "gba_ward" | "h3_r8_cell";
  unit_a: HistoricalHeatUnitDetailResponse;
  unit_b: HistoricalHeatUnitDetailResponse;
  day_lst_diff_a_minus_b_c: number | null;
  night_lst_diff_a_minus_b_c: number | null;
  diurnal_range_diff_a_minus_b_c: number | null;
  shared_viirs_pixel: boolean | null;
  spatial_support_note: string;
  scientific_disclaimers: string[];
}

const gridScoresCache = new Map<string, HistoricalHeatGridScoresResponse>();
const wardScoresCache = new Map<string, HistoricalHeatWardScoresResponse>();
const detailCache = new Map<string, HistoricalHeatUnitDetailResponse>();

export function clearHistoricalHeatCache(): void {
  gridScoresCache.clear();
  wardScoresCache.clear();
  detailCache.clear();
}

export async function getHistoricalHeatOverview(options?: {
  signal?: AbortSignal;
}): Promise<HistoricalHeatOverviewResponse> {
  return fetchBackendJson<HistoricalHeatOverviewResponse>(
    "/api/historical-heat/overview",
    { signal: options?.signal },
    { timeoutMs: 25_000 },
  );
}

export async function getHistoricalHeatGridScores(
  params?: { season?: ViirsSeasonKey; year?: number | null },
  options?: { signal?: AbortSignal; bypassCache?: boolean },
): Promise<HistoricalHeatGridScoresResponse> {
  const qs = new URLSearchParams();
  const season = params?.season ?? "all";
  qs.set("season", season);
  if (params?.year) qs.set("year", String(params.year));
  const key = qs.toString();
  if (!options?.bypassCache && gridScoresCache.has(key)) {
    return gridScoresCache.get(key)!;
  }
  const resp = await fetchBackendJson<HistoricalHeatGridScoresResponse>(
    `/api/historical-heat/grid-scores?${key}`,
    { signal: options?.signal },
    { timeoutMs: 30_000 },
  );
  gridScoresCache.set(key, resp);
  return resp;
}

export async function getHistoricalHeatWardScores(
  params?: {
    season?: ViirsSeasonKey;
    year?: number | null;
    corporation?: string | null;
  },
  options?: { signal?: AbortSignal; bypassCache?: boolean },
): Promise<HistoricalHeatWardScoresResponse> {
  const qs = new URLSearchParams();
  const season = params?.season ?? "all";
  qs.set("season", season);
  if (params?.year) qs.set("year", String(params.year));
  if (params?.corporation) qs.set("corporation", params.corporation);
  const key = qs.toString();
  if (!options?.bypassCache && wardScoresCache.has(key)) {
    return wardScoresCache.get(key)!;
  }
  const resp = await fetchBackendJson<HistoricalHeatWardScoresResponse>(
    `/api/historical-heat/ward-scores?${key}`,
    { signal: options?.signal },
    { timeoutMs: 30_000 },
  );
  wardScoresCache.set(key, resp);
  return resp;
}

export async function getHistoricalHeatWardDetail(
  wardUid: string,
  options?: { signal?: AbortSignal; bypassCache?: boolean },
): Promise<HistoricalHeatUnitDetailResponse> {
  const key = `ward:${wardUid.toLowerCase()}`;
  if (!options?.bypassCache && detailCache.has(key)) {
    return detailCache.get(key)!;
  }
  const resp = await fetchBackendJson<HistoricalHeatUnitDetailResponse>(
    `/api/historical-heat/ward/${encodeURIComponent(wardUid)}`,
    { signal: options?.signal },
    { timeoutMs: 25_000 },
  );
  detailCache.set(key, resp);
  return resp;
}

export async function getHistoricalHeatGridDetail(
  h3Index: string,
  options?: { signal?: AbortSignal; bypassCache?: boolean },
): Promise<HistoricalHeatUnitDetailResponse> {
  const key = `h3:${h3Index.toLowerCase()}`;
  if (!options?.bypassCache && detailCache.has(key)) {
    return detailCache.get(key)!;
  }
  const resp = await fetchBackendJson<HistoricalHeatUnitDetailResponse>(
    `/api/historical-heat/grid/${encodeURIComponent(h3Index)}`,
    { signal: options?.signal },
    { timeoutMs: 25_000 },
  );
  detailCache.set(key, resp);
  return resp;
}

export async function compareHistoricalHeatUnits(
  scope: "gba_ward" | "h3_r8_cell",
  unitA: string,
  unitB: string,
  options?: { signal?: AbortSignal },
): Promise<HistoricalHeatComparisonResponse> {
  const qs = new URLSearchParams({
    scope,
    unit_a: unitA,
    unit_b: unitB,
  });
  return fetchBackendJson<HistoricalHeatComparisonResponse>(
    `/api/historical-heat/compare?${qs.toString()}`,
    { signal: options?.signal },
    { timeoutMs: 25_000 },
  );
}

/**
 * Join canonical Bengaluru H3 r8 polygons with precomputed VIIRS VNP21A2.002 scores strictly by h3_index.
 * Preserves null/missing observations as unavailable (never coerced to 0).
 */
export function buildViirsGridGeoJson(
  gridGeoJson: GeoJSON.FeatureCollection,
  scores: HistoricalHeatGridScoresResponse,
  metricKey: ViirsMetricKey,
): GeoJSON.FeatureCollection {
  const byH3 = new Map<string, HistoricalHeatGridScoreItem>();
  for (const c of scores.cells) {
    byH3.set(c.h3_index, c);
  }

  return {
    type: "FeatureCollection",
    features: gridGeoJson.features.map((feat) => {
      const cid = String(
        (feat.properties as Record<string, unknown> | null)?.h3_cell_id ??
          (feat.properties as Record<string, unknown> | null)?.h3_index ??
          "",
      );
      const item = byH3.get(cid);
      const val =
        metricKey === "viirs_day_lst"
          ? (item?.day_lst_c ?? null)
          : metricKey === "viirs_night_lst"
            ? (item?.night_lst_c ?? null)
            : (item?.day_night_diff_c ?? null);
      const isAvail = val !== null && Number.isFinite(val);
      return {
        type: "Feature",
        geometry: feat.geometry,
        properties: {
          ...(feat.properties ?? {}),
          h3_cell_id: cid,
          h3_index: cid,
          viirs_pixel_id: item?.viirs_pixel_id ?? null,
          viirs_day_lst: item?.day_lst_c ?? null,
          viirs_night_lst: item?.night_lst_c ?? null,
          viirs_day_night_diff: item?.day_night_diff_c ?? null,
          viirs_day_anomaly_c: item?.day_anomaly_vs_metro_c ?? null,
          viirs_night_anomaly_c: item?.night_anomaly_vs_metro_c ?? null,
          viirs_day_valid_fraction: item?.day_valid_fraction ?? null,
          viirs_night_valid_fraction: item?.night_valid_fraction ?? null,
          viirs_season_label: scores.season_label,
          active_metric_value: val,
          active_metric_status: isAvail ? "available" : "unavailable",
        },
      };
    }),
  };
}

/**
 * Join official GBA 369-ward polygons with precomputed VIIRS VNP21A2.002 ward scores strictly by gba_ward_uid.
 */
export function buildViirsWardGeoJson(
  wardBoundaries: GeoJSON.FeatureCollection,
  scores: HistoricalHeatWardScoresResponse,
  metricKey: ViirsMetricKey,
  corporationFilter: string | null = null,
): GeoJSON.FeatureCollection {
  const byUid = new Map<string, HistoricalHeatWardScoreItem>();
  for (const w of scores.wards) {
    byUid.set(w.gba_ward_uid, w);
  }

  const features = wardBoundaries.features
    .filter((f) => {
      if (!corporationFilter) return true;
      const corp = String(f.properties?.corporation ?? "").toLowerCase();
      return corp === corporationFilter.toLowerCase();
    })
    .map((f) => {
      const uid = String(f.properties?.gba_ward_uid ?? "");
      const item = byUid.get(uid);
      const val =
        metricKey === "viirs_day_lst"
          ? (item?.day_lst_c ?? null)
          : metricKey === "viirs_night_lst"
            ? (item?.night_lst_c ?? null)
            : (item?.day_night_diff_c ?? null);
      const isAvail = val !== null && Number.isFinite(val);
      return {
        type: "Feature" as const,
        geometry: f.geometry,
        properties: {
          ...(f.properties ?? {}),
          gba_ward_uid: uid,
          ward_name: item?.ward_name ?? f.properties?.ward_name ?? uid,
          corporation: item?.corporation ?? f.properties?.corporation ?? "",
          unique_viirs_pixel_count: item?.unique_viirs_pixel_count ?? null,
          is_small_ward_sub_viirs_1km: item?.is_small_ward_sub_viirs_1km ?? false,
          valid_area_coverage_fraction: item?.valid_area_coverage_fraction ?? 0,
          completeness_status: item?.completeness_status ?? "unavailable",
          viirs_day_lst: item?.day_lst_c ?? null,
          viirs_night_lst: item?.night_lst_c ?? null,
          viirs_day_night_diff: item?.day_night_diff_c ?? null,
          viirs_season_label: scores.season_label,
          active_metric_value: val,
          active_metric_status: isAvail ? "available" : "unavailable",
        },
      };
    });

  return {
    type: "FeatureCollection",
    features,
  };
}
