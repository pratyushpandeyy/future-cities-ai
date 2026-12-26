import { fetchBackendJson } from "./config";
import type { MetroAdminLevelKey } from "./metroAdminClient";

export type MeasurementCategory =
  | "ground_monitoring_station"
  | "atmospheric_model_estimate"
  | "derived_estimate";

export type PollutantKey = "pm2_5" | "pm10" | "nitrogen_dioxide" | "ozone";
export type AqCompletenessState = "complete" | "partial" | "unavailable";

export interface PollutantObservation {
  pollutant: PollutantKey;
  value: number | null;
  unit: string;
  measurement_category: MeasurementCategory;
  provider: string;
  observation_time_utc: string | null;
  retrieved_at_utc: string;
  station_id: string | null;
  latitude: number | null;
  longitude: number | null;
  spatial_resolution: string;
  quality_status: AqCompletenessState;
}

export interface AqiReading {
  system: "us_epa_aqi" | "european_eea_aqi" | "indian_national_aqi_cpcb";
  label: string;
  value: number | null;
  category: string | null;
  dominant_pollutant: string | null;
  provider: string;
  measurement_category: MeasurementCategory;
  methodology_note: string;
  status: AqCompletenessState;
}

export interface MonitoringStationRecord {
  station_id: string;
  name: string;
  operator: string;
  latitude: number;
  longitude: number;
  zone_context: string;
  inside_gba: boolean;
  measurement_category: "ground_monitoring_station";
  pollutants_monitored: PollutantKey[];
  distance_km: number | null;
  observation_status:
    | "available"
    | "unavailable_api_key_required"
    | "unavailable_provider_error";
  observation_status_note: string;
  latest_observations: PollutantObservation[];
}

export interface CamsGridNodeSnapshot {
  grid_node_id: string;
  latitude: number;
  longitude: number;
  native_resolution: string;
  measurement_category: "atmospheric_model_estimate";
  provider: string;
  observation_time_utc: string | null;
  retrieved_at_utc: string;
  status: AqCompletenessState;
  pollutants: Partial<Record<PollutantKey, PollutantObservation>>;
  aqi_readings: AqiReading[];
  error: string | null;
}

export interface SeasonalAirQualityStat {
  season:
    | "Winter (Dec-Feb)"
    | "Pre-Monsoon (Mar-May)"
    | "Monsoon (Jun-Sep)"
    | "Post-Monsoon (Oct-Nov)";
  valid_hours: number;
  pm2_5_mean_ug_m3: number | null;
  pm10_mean_ug_m3: number | null;
  no2_mean_ug_m3: number | null;
  o3_mean_ug_m3: number | null;
}

export interface HistoricalAirQualitySummary {
  status: AqCompletenessState;
  measurement_category: "atmospheric_model_estimate";
  provider: string;
  spatial_resolution: string;
  grid_node_id: string;
  start_date: string;
  end_date: string;
  retrieved_at_utc: string;
  overall_completeness_fraction: number;
  total_days_analysed: number;
  high_pm25_episode_days_gt_60: number;
  high_pm10_episode_days_gt_100: number;
  seasonal_stats: SeasonalAirQualityStat[];
  unavailable_reason: string | null;
}

export interface AirQualityOverviewResponse {
  city: string;
  retrieved_at_utc: string;
  stations: MonitoringStationRecord[];
  stations_inside_gba_count: number;
  stations_outside_gba_count: number;
  model_grid_nodes: CamsGridNodeSnapshot[];
  model_grid_geojson: GeoJSON.FeatureCollection;
  stations_geojson: GeoJSON.FeatureCollection;
  source_attribution_disclaimer: string;
  spatial_integrity_note: string;
}

export interface AdminUnitAirQualityProfileResponse {
  city: string;
  admin_level: string;
  admin_id: string;
  name: string;
  centroid_latitude: number;
  centroid_longitude: number;
  area_km2: number;
  cams_grid_node: CamsGridNodeSnapshot;
  shared_spatial_support_disclosure: string;
  nearest_monitoring_stations: MonitoringStationRecord[];
  station_representativeness_note: string;
  historical_summary: HistoricalAirQualitySummary;
  urban_context_indicators: Record<string, number | null>;
  urban_context_association_note: string;
  source_attribution_disclaimer: string;
}

let cachedOverview: AirQualityOverviewResponse | null = null;
const cachedAdminAqByKey = new Map<string, AdminUnitAirQualityProfileResponse>();

export async function getAirQualityOverview(options?: {
  signal?: AbortSignal;
  forceRefresh?: boolean;
}): Promise<AirQualityOverviewResponse> {
  if (!options?.forceRefresh && cachedOverview) {
    return cachedOverview;
  }
  const suffix = options?.forceRefresh ? "?force_refresh=true" : "";
  const data = await fetchBackendJson<AirQualityOverviewResponse>(
    `/api/air-quality/overview${suffix}`,
    { signal: options?.signal },
    { timeoutMs: 25000 },
  );
  cachedOverview = data;
  return data;
}

export async function getAdminUnitAirQualityProfile(
  level: MetroAdminLevelKey,
  unitId: string,
  options?: { signal?: AbortSignal; includeHistorical?: boolean },
): Promise<AdminUnitAirQualityProfileResponse> {
  const incHist = options?.includeHistorical ?? true;
  const cacheKey = `${level}|${unitId}|${incHist}`;
  const cached = cachedAdminAqByKey.get(cacheKey);
  if (cached) return cached;

  const encoded = encodeURIComponent(unitId);
  const data = await fetchBackendJson<AdminUnitAirQualityProfileResponse>(
    `/api/air-quality/admin/${level}/${encoded}?include_historical=${incHist}`,
    { signal: options?.signal },
    { timeoutMs: 30000 },
  );
  cachedAdminAqByKey.set(cacheKey, data);
  return data;
}
