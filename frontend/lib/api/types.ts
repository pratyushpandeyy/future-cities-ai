/**
 * Exact TypeScript contracts matching FastAPI Pydantic response schemas:
 * - backend/app/services/urban_lst_serving.py
 * - backend/app/services/live_environment.py
 * - backend/app/models/schemas.py (UrbanClimate*)
 */

// ---------------------------------------------------------------------------
// Frozen Bengaluru LST Model Serving (/api/urban-lst/*)
// ---------------------------------------------------------------------------

export type ModelTrackLiteral =
  | "auto"
  | "track_a_nowcasting_v1"
  | "track_b_static_v1";

export interface DescriptiveMorphologyContext {
  building_footprint_coverage_fraction: number | null;
  building_count_density_per_km2: number | null;
  mean_building_footprint_area_m2: number | null;
  median_building_footprint_area_m2: number | null;
  building_area_iqr_m2: number | null;
  road_length_density_km_per_km2: number | null;
  major_road_length_density_km_per_km2: number | null;
  intersection_density_per_km2: number | null;
  completeness_flag: string | null;
  note: string;
}

export interface UrbanLstCellPrediction {
  h3_index: string;
  centroid_latitude: number | null;
  centroid_longitude: number | null;
  predicted_delta_lst_c: number | null;
  status: string;
  model_track: string;
  model_version: string;
  target_definition: string;
  scene_id: string | null;
  acquisition_date: string | null;
  fallback_reason: string | null;
  dominant_land_cover: string | null;
  descriptive_morphology: DescriptiveMorphologyContext | null;
}

export interface UrbanLstPredictionResponse {
  location: string;
  h3_resolution: number;
  requested_track: string;
  model_track: string;
  model_version: string;
  model_sha256: string | null;
  status: string;
  fallback_reason: string | null;
  prediction_timestamp_utc: string;
  target_definition: string;
  scene_id: string | null;
  acquisition_date: string | null;
  scene_reference_metadata: Record<string, unknown> | null;
  feature_provenance: Record<string, unknown>;
  disclaimers: string[];
  total_returned: number;
  valid_predictions: number;
  unavailable_cells: number;
  predictions: UrbanLstCellPrediction[];
}

export interface IncomingSceneCellOpticalInput {
  h3_index: string;
  ndvi_median?: number | null;
  ndbi_median?: number | null;
  mndwi_median?: number | null;
  albedo_median?: number | null;
  optical_valid_pixel_fraction?: number | null;
  is_terrestrial_baseline_cell?: boolean | null;
  tree_cover_fraction?: number | null;
  built_up_fraction?: number | null;
  cropland_fraction?: number | null;
  grassland_fraction?: number | null;
  shrubland_fraction?: number | null;
  bare_land_fraction?: number | null;
  water_fraction?: number | null;
  log1p_population_density_per_km2?: number | null;
}

export interface IncomingScenePredictionRequest {
  scene_id: string;
  acquisition_date: string;
  cells: IncomingSceneCellOpticalInput[];
  requested_track?: ModelTrackLiteral;
  allow_fallback?: boolean;
  h3_indices?: string[] | null;
  include_descriptive_morphology?: boolean;
  min_terrestrial_cells?: number | null;
  min_terrestrial_coverage_fraction?: number | null;
}

export interface ModelTrackMetadataSummary {
  model_track: string;
  model_name: string;
  model_version: string;
  feature_schema_version: string;
  model_sha256: string;
  feature_count: number;
  features: string[];
  requires_incoming_optical_scene: boolean;
  target_definition: string;
  validation_summary: Record<string, unknown>;
  disclaimers: string[];
}

export interface UrbanLstModelsMetadataResponse {
  service_status: string;
  city: string;
  h3_resolution: number;
  static_feature_store_available: boolean;
  eligible_terrestrial_cells: number;
  water_heavy_cells_excluded: number;
  cached_landsat_scenes_available: number;
  available_scene_ids: string[];
  live_satellite_ingestion_note: string;
  tracks: ModelTrackMetadataSummary[];
}

// ---------------------------------------------------------------------------
// Live Environmental Intelligence (/api/environment/current, /bengaluru/cells)
// ---------------------------------------------------------------------------

export type LiveAvailabilityStatus = "available" | "partial" | "unavailable";

export interface CurrentWeatherData {
  status: LiveAvailabilityStatus;
  observation_time_utc: string | null;
  temperature_2m_c: number | null;
  apparent_temperature_c: number | null;
  relative_humidity_pct: number | null;
  wind_speed_10m_kmh: number | null;
  wind_direction_10m_deg: number | null;
  precipitation_mm: number | null;
  cloud_cover_pct: number | null;
  units: Record<string, string>;
  unavailable_variables: string[];
  provider: string;
  error: string | null;
}

export interface CurrentAirQualityData {
  status: LiveAvailabilityStatus;
  observation_time_utc: string | null;
  us_aqi: number | null;
  european_aqi: number | null;
  pm2_5_ug_m3: number | null;
  pm10_ug_m3: number | null;
  nitrogen_dioxide_ug_m3: number | null;
  ozone_ug_m3: number | null;
  units: Record<string, string>;
  aqi_scale_note: string;
  unavailable_variables: string[];
  provider: string;
  error: string | null;
}

export interface SpatialResolutionInfo {
  input_mode: "coordinates" | "h3_cell" | "neighbourhood";
  latitude: number;
  longitude: number;
  h3_index: string | null;
  h3_resolution: number | null;
  neighbourhood: string | null;
  provider_grid_latitude: number | null;
  provider_grid_longitude: number | null;
  spatial_limitations: string;
}

export interface DataFreshnessInfo {
  retrieved_at_utc: string;
  cache_hit: boolean;
  cache_age_seconds: number;
  cache_ttl_seconds: number;
  overall_status: LiveAvailabilityStatus;
}

export interface LiveEnvironmentCurrentResponse {
  spatial: SpatialResolutionInfo;
  weather: CurrentWeatherData;
  air_quality: CurrentAirQualityData;
  freshness: DataFreshnessInfo;
  attribution: string[];
}

export interface BengaluruH3LiveEnvironmentResponse {
  city: string;
  h3_resolution: number;
  total_cells: number;
  available_cells: number;
  spatial_limitations: string;
  cells: LiveEnvironmentCurrentResponse[];
}

// ---------------------------------------------------------------------------
// Bengaluru CMIP6 Deployment Climate (/api/urban-climate)
// ---------------------------------------------------------------------------

export interface UrbanClimateFeatureValue {
  value: number | null;
  unit: string | null;
  provider: string;
  dataset: string | null;
  variable: string;
  scenario: string | null;
  model: string | null;
  requested_year: number;
  resolved_climate_period: string | null;
  climatological_period: string | null;
  month: number | null;
  native_spatial_resolution: string | null;
  h3_resolution: number;
  grid_cell_id: string | null;
  source_path: string | null;
  retrieval_mode: string;
  sampling_method: string;
  confidence: string;
  fallback: boolean;
  unavailable: boolean;
  features_used?: string[];
  method?: string | null;
  is_ensemble?: boolean;
  ensemble_median?: number | null;
  ensemble_mean?: number | null;
  ensemble_min?: number | null;
  ensemble_max?: number | null;
  gcm_count?: number | null;
  models_used?: string[];
  ensemble_label?: string | null;
}

export interface UrbanClimateCellFeatures {
  h3_cell_id: string;
  centroid_latitude: number;
  centroid_longitude: number;
  future_tmax_c?: UrbanClimateFeatureValue | null;
  future_tmin_c?: UrbanClimateFeatureValue | null;
  future_precipitation_mm?: UrbanClimateFeatureValue | null;
  daytime_heat_exposure?: UrbanClimateFeatureValue | null;
  nighttime_heat_exposure?: UrbanClimateFeatureValue | null;
  thermal_range?: UrbanClimateFeatureValue | null;
  precipitation_exposure?: UrbanClimateFeatureValue | null;
  precipitation_change_pct?: UrbanClimateFeatureValue | null;
}

export interface UrbanGridCell {
  h3_cell_id: string;
  centroid_latitude: number;
  centroid_longitude: number;
  polygon: [number, number][];
  parent_city?: string | null;
  boundary_id?: string | null;
  resolution: number;
}

export interface UrbanGridResponse {
  location: string;
  supported: boolean;
  parent_city?: string | null;
  boundary_id?: string | null;
  boundary_name?: string | null;
  boundary_source?: string | null;
  resolution?: number | null;
  cell_count: number;
  cells: UrbanGridCell[];
  generation_mode?: string | null;
  cache_key?: string | null;
  message?: string | null;
}

export interface UrbanClimateCompactCell {
  h3_cell_id: string;
  centroid_latitude: number;
  centroid_longitude: number;
  future_tmax_c?: number | null;
  future_tmin_c?: number | null;
  future_precipitation_mm?: number | null;
  daytime_heat_exposure?: number | null;
  nighttime_heat_exposure?: number | null;
  thermal_range?: number | null;
  precipitation_exposure?: number | null;
  precipitation_change_pct?: number | null;
  tmax_ensemble_min?: number | null;
  tmax_ensemble_max?: number | null;
  tmin_ensemble_min?: number | null;
  tmin_ensemble_max?: number | null;
  prec_ensemble_min?: number | null;
  prec_ensemble_max?: number | null;
  unavailable_metrics?: string[];
}

export interface UrbanClimateResponse {
  location: string;
  supported: boolean;
  year?: number | null;
  scenario?: string | null;
  resolved_ssp?: string | null;
  ssp_label?: string | null;
  ssp_resolution_source?: string | null;
  model?: string | null;
  season?: string | null;
  month?: number | null;
  warming_level?: number | null;
  h3_resolution?: number | null;
  climate_native_resolution?: string | null;
  resolved_climate_period?: string | null;
  climate_sampling_method?: string | null;
  cell_count: number;
  compact?: boolean;
  climate_source_summary: Record<string, unknown>;
  metric_provenance?: Record<string, Record<string, unknown>> | null;
  cell_features: UrbanClimateCellFeatures[];
  compact_cells?: UrbanClimateCompactCell[] | null;
  warnings: string[];
  data_quality: string;
  generation_time_ms?: number | null;
  cache_metadata?: Record<string, unknown>;
  message?: string | null;
}

export interface UrbanVulnerabilityGridCellScore {
  h3_cell_id: string;
  heat_hazard_score: number | null;
  heat_sensitivity_score: number | null;
  green_cooling_score: number | null;
  population_exposure_score: number | null;
  composite_vulnerability_score: number | null;
  composite_label: string;
  unavailable_layers: string[];
  omitted_composite_dimensions: string[];
}

export interface UrbanVulnerabilityGridScoresResponse {
  location: string;
  supported: boolean;
  parent_city?: string | null;
  h3_resolution?: number | null;
  year?: number | null;
  scenario?: string | null;
  resolved_ssp?: string | null;
  ssp_label?: string | null;
  model?: string | null;
  month?: number | null;
  resolved_climate_period?: string | null;
  climate_native_resolution?: string | null;
  network_included: boolean;
  cell_count: number;
  valid_counts: Record<string, number>;
  formulas: Record<string, string>;
  provenance: Record<string, unknown>;
  cells: UrbanVulnerabilityGridCellScore[];
  warnings: string[];
  data_quality: string;
  generation_time_ms?: number | null;
  message?: string | null;
}

export interface UrbanAccessibilityGridCellScore {
  h3_cell_id: string;
  network_accessibility_score: number | null;
  network_connectivity_score: number | null;
  nearest_park_walk_m: number | null;
  nearest_hospital_walk_m: number | null;
  cell_snap_distance_m: number | null;
  park_snap_distance_m: number | null;
  hospital_snap_distance_m: number | null;
  walk_node_count: number;
  walk_edge_length_m: number;
  park_available: boolean;
  hospital_available: boolean;
  status: string;
  score_completeness: "complete" | "partial" | "unavailable";
}

export interface UrbanAccessibilityGridScoresResponse {
  location: string;
  supported: boolean;
  parent_city?: string | null;
  h3_resolution?: number | null;
  schema_version?: string | null;
  generated_at_utc?: string | null;
  distance_method: string;
  asset_sha256?: string | null;
  cell_count: number;
  coverage_diagnostics: Record<string, unknown>;
  methodology: Record<string, unknown>;
  provenance: Record<string, unknown>;
  cells: UrbanAccessibilityGridCellScore[];
  warnings: string[];
  limitations: string[];
  data_quality: string;
  generation_time_ms?: number | null;
  message?: string | null;
}
