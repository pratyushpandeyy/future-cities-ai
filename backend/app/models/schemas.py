from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class LocationResult(BaseModel):
    location_name: str
    region: str
    climate_zone: str
    latitude: float
    longitude: float
    locality: str | None = None
    district: str | None = None
    city: str | None = None
    country: str | None = None
    hierarchy_label: str | None = None
    place_type: str | None = None
    geocoder_provider: str | None = None
    geocoder_metadata: dict[str, object] | None = None
    bbox: list[float] | None = None
    known: bool
    extrapolated: bool
    location_id: str


class ScenarioScoreRequest(BaseModel):
    location: str
    year: int = Field(ge=2025, le=2100)
    warmingLevel: float = Field(ge=1.0, le=4.0)
    season: str
    timeOfDay: str
    overlayTypes: list[str] = Field(default_factory=list)
    climateScenario: str = "ssp245"
    climateModel: str | None = None


class ScoreBreakdown(BaseModel):
    heat_score: int
    flood_score: int
    outdoor_comfort_score: int
    air_quality_score: int
    green_cover_stress_score: int
    water_stress_score: int
    livability_stress_score: int
    warming_pressure: float
    year_pressure: float
    season_modifier: str
    time_of_day_modifier: str


class ComponentIndex(BaseModel):
    score: int
    label: str
    reasoning: str | None = None
    features_used: list[str]
    fallback_features: list[str]
    confidence: str
    explanation: str


class ClimateRasterSample(BaseModel):
    sampled_value: float | None = None
    grid_cell_id: str | None = None
    raster_source: str
    dataset_name: str
    dataset_resolution: str
    layer_type: str
    unit: str | None = None
    variable: str | None = None
    model: str | None = None
    scenario: str | None = None
    period: str | None = None
    month: int | None = None
    source_path: str | None = None
    is_fallback: bool = False
    is_synthetic_demo: bool = False
    unavailable: bool = False
    unavailable_reason: str | None = None
    provider: str | None = None
    cache_hit: bool = False


class ClimateDataEvidence(BaseModel):
    data_mode: str
    source_label: str
    confidence: str
    sampled_variable: str | None = None
    sampled_value: float | None = None
    sampled_unit: str | None = None
    model: str | None = None
    scenario: str | None = None
    period: str | None = None
    month: int | None = None
    grid_cell_id: str | None = None
    dataset_resolution: str | None = None
    cache_hit: bool = False
    warning: str | None = None


class ScientificSource(BaseModel):
    provider: str | None = None
    dataset: str | None = None
    variables: list[str] = Field(default_factory=list)
    sampling_method: str | None = None
    temporal_coverage: str | None = None
    spatial_resolution: str | None = None
    confidence: str | None = None
    fallback: bool = False


class EvidenceSummary(BaseModel):
    variables_used: list[str] = Field(default_factory=list)
    provider_names: list[str] = Field(default_factory=list)
    dataset_names: list[str] = Field(default_factory=list)
    confidence: str
    fallback_explanation: str
    sampling_methods: list[str] = Field(default_factory=list)
    temporal_coverage: list[str] = Field(default_factory=list)
    spatial_resolution: list[str] = Field(default_factory=list)
    evidence_quality_score: int
    scientific_sources: list[ScientificSource] = Field(default_factory=list)
    confidence_notes: list[str] = Field(default_factory=list)


class ClimateProviderStatus(BaseModel):
    name: str
    kind: str
    enabled: bool
    description: str


class ClimateDataBrokerStatus(BaseModel):
    provider_order: list[str]
    cache_directory: str
    cache_entry_count: int
    providers: list[ClimateProviderStatus]


class EnvironmentalSample(BaseModel):
    variable: str
    value: float
    unit: str
    provider: str
    source_url: str
    resolution: str
    grid_cell_id: str
    confidence: str
    category: str | None = None


class EnvironmentalContext(BaseModel):
    latitude: float
    longitude: float
    elevation: EnvironmentalSample | None = None
    land_cover: EnvironmentalSample | None = None
    green_cover_proxy: float | None = None
    built_up_proxy: float | None = None
    providers_used: list[str] = Field(default_factory=list)


class OvertureUrbanContext(BaseModel):
    latitude: float
    longitude: float
    bbox: list[float]
    building_count: int
    place_count: int
    building_density_per_km2: float
    place_density_per_km2: float
    provider: str
    available: bool
    note: str


class ClimateSurfaceCell(BaseModel):
    grid_cell_id: str
    bounds: list[float]
    polygon: list[list[float]]
    sampled_value: float
    climate_intensity: float
    normalized_score: int
    raster_source: str
    confidence_level: str


class ClimateCellDetailResponse(BaseModel):
    grid_cell_id: str
    layer_type: str
    year: int
    warming_level: float
    season: str
    raw_sampled_value: float
    normalized_score: int
    score_explanation: str
    dominant_risk_factor: str
    confidence_level: str
    fallback_source_used: str


class ClimateSurfaceResponse(BaseModel):
    layer_type: str
    bbox: list[float]
    zoom: float
    grid_resolution: str
    sampled_cell_count: int
    climate_surface_source: str
    cells: list[ClimateSurfaceCell]
    geojson: dict[str, object]


class ClimateTimelineSnapshot(BaseModel):
    year: int
    warming_level: float
    livability_score: int
    heat_score: int
    flood_score: int
    outdoor_comfort_score: int
    heat_risk: str
    flood_risk: str
    outdoor_comfort: str
    dominant_risk_driver: str
    raster_grid_cell_id: str | None = None
    raster_sampled_value: float | None = None
    raster_source: str | None = None


class ClimateTimelineResponse(BaseModel):
    location: LocationResult
    warming_pathway: str
    layer_type: str
    season: str
    start_year: int
    end_year: int
    temporal_resolution: str
    value_mode: str
    climate_evolution_summary: str
    score_progression: list[dict[str, object]]
    dominant_risk_progression: list[dict[str, object]]
    raster_summary_progression: list[dict[str, object]]
    snapshots: list[ClimateTimelineSnapshot]


class ClimateInteractionRequest(BaseModel):
    scenario: ScenarioScoreRequest
    active_layers: list[str] = Field(default_factory=list)
    location: str | None = None
    selected_climate_cell: ClimateCellDetailResponse | None = None


class ClimateInteractionResponse(BaseModel):
    composite_risk_score: int
    dominant_interaction_chain: str
    resilience_score: int
    infrastructure_pressure: int
    human_exposure_score: int
    cascading_risks: list[str]
    mitigation_factors: list[str]
    visual_indicators: list[str]
    active_interaction_model: str
    interaction_weights: dict[str, float]
    resilience_modifiers: dict[str, float]
    cascading_chain_depth: int


class RecommendationRequest(BaseModel):
    current_location: str
    target_year: int = Field(ge=2025, le=2100)
    warming_tolerance: float = Field(ge=1.0, le=4.0)
    heat_sensitivity: int = Field(ge=0, le=100)
    respiratory_sensitivity: int = Field(ge=0, le=100)
    flood_risk_tolerance: int = Field(ge=0, le=100)
    outdoor_lifestyle_preference: int = Field(ge=0, le=100)
    urban_vs_quieter_preference: str
    coastal_preference: str
    family_elderly_sensitivity: int = Field(ge=0, le=100)
    remote_work_flexibility: int = Field(ge=0, le=100)


class CandidateScreenRequest(RecommendationRequest):
    candidate_locations: list[str] = Field(default_factory=list)


class RecommendedRegion(BaseModel):
    region_name: str
    location_name: str
    latitude: float
    longitude: float
    suitability_score: int
    resilience_score: int
    dominant_future_risks: list[str]
    expected_livability_trajectory: str
    major_tradeoffs: list[str]
    ranking_breakdown: dict[str, float] = Field(default_factory=dict)
    explanation: str


class RegionComparisonProjection(BaseModel):
    location_name: str
    region: str
    livability_score: int
    heat_risk: str
    flood_risk: str
    outdoor_comfort: str
    resilience_score: int
    dominant_risk_driver: str


class RecommendationResponse(BaseModel):
    current_location: RegionComparisonProjection
    recommended_regions: list[RecommendedRegion]
    fallback_alternatives: list[RecommendedRegion]
    comparison_projection: list[RegionComparisonProjection]
    explanation_summary: str
    timeline_narratives: list[str]
    recommendation_model: str


class CandidateScreenResponse(BaseModel):
    current_location: RegionComparisonProjection
    ranked_candidates: list[RecommendedRegion]
    recommendation_model: str
    screening_note: str


class AdvisorQueryRequest(BaseModel):
    query_text: str
    selected_preferences: list[str] = Field(default_factory=list)
    current_scenario_state: dict[str, object] | None = None
    h3_cell_id: str | None = None
    ward_uid: str | None = None
    comparison_ward_uid: str | None = None
    admin_level: Literal["municipality", "gram_panchayat", "village", "taluk"] | None = None
    admin_unit_id: str | None = None
    comparison_admin_unit_id: str | None = None
    neighbourhood: str | None = None
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0)
    requested_aggregation: Literal["cell", "ward", "admin_unit", "neighbourhood", "city_wide"] = "cell"
    ssp_scenario: str | None = None
    climate_model: str | None = None
    target_year: int | None = Field(default=None, ge=2021, le=2100)
    month: int | None = Field(default=None, ge=1, le=12)
    comparison_scenario: str | None = None
    comparison_year: int | None = Field(default=None, ge=2021, le=2100)
    comparison_month: int | None = Field(default=None, ge=1, le=12)
    include_live_environment: bool = True


class AdvisorExtractedInputs(BaseModel):
    primary_location: str
    comparison_locations: list[str]
    target_year: int
    warming_level: float
    season: str
    health_constraints: list[str]
    lifestyle_constraints: list[str]
    relocation_intent: bool
    risk_tolerance: str


class AdvisorEvidenceBundle(BaseModel):
    model_version: str | None = None
    scoring_source: str
    model_confidence: str | None = None
    model_inputs_used: list[str] = Field(default_factory=list)
    climate_data_mode: str
    climate_source_label: str
    climate_source_confidence: str
    sampled_variable: str | None = None
    sampled_value: float | None = None
    sampled_unit: str | None = None
    grid_cell_id: str | None = None
    boundary_source: str | None = None
    explanation_grounding: str


class AdvisorSystemAudit(BaseModel):
    geocoder_provider: str | None = None
    climate_data_mode: str
    ml_model_version: str | None = None
    ml_scoring_source: str
    rag_retrieval_mode: str
    rag_chunk_count: int
    recommendation_model: str
    fallback_notes: list[str] = Field(default_factory=list)


class KnowledgeSource(BaseModel):
    title: str
    publisher: str
    year: int | None = None
    url: str | None = None


class KnowledgeChunk(BaseModel):
    chunk_id: str
    title: str
    text: str
    source: KnowledgeSource
    tags: list[str] = Field(default_factory=list)
    relevance_score: float
    hazard: str | None = None
    geography: str | None = None
    climate_variable: str | None = None
    time_horizon: str | None = None
    publisher: str | None = None
    source_url: str | None = None
    publication_year: int | None = None
    credibility_tier: str | None = None
    metadata: dict[str, object] = Field(default_factory=dict)


class RAGQueryRequest(BaseModel):
    query_text: str | None = Field(default=None, max_length=2000)
    query: str | None = Field(default=None, max_length=2000)
    location: str | None = None
    climate_region_type: str | None = None
    season: str | None = None
    risks: list[str] = Field(default_factory=list)
    hazard_types: list[str] = Field(default_factory=list)
    max_chunks: int = Field(default=5, ge=1, le=10)
    top_k: int | None = Field(default=None, ge=1, le=10)

    @model_validator(mode="after")
    def normalize_rag_query(self) -> "RAGQueryRequest":
        if self.query_text is None and self.query is not None:
            self.query_text = self.query.strip()
        elif self.query_text is not None:
            self.query_text = self.query_text.strip()

        if not self.query_text:
            raise ValueError("Either query_text or query is required.")

        if self.top_k is not None:
            self.max_chunks = self.top_k

        if self.hazard_types:
            existing_risks = {risk.lower() for risk in self.risks}
            self.risks.extend(
                hazard
                for hazard in self.hazard_types
                if hazard.lower() not in existing_risks
            )

        return self


class RAGQueryResponse(BaseModel):
    query_text: str
    retrieval_mode: str
    chunks: list[KnowledgeChunk]
    retrieved_chunks: list[KnowledgeChunk] = Field(default_factory=list)
    metadata: dict[str, object] = Field(default_factory=dict)
    grounding_summary: str


class AdvisorEvidenceItem(BaseModel):
    category: Literal[
        "modelled",
        "gridded_live_estimate",
        "projected",
        "urban_context",
        "deterministic_screening",
    ]
    label: str
    value: str
    unit: str | None = None
    source: str
    spatial_resolution: str
    temporal_coverage: str | None = None
    availability: Literal["available", "partial", "unavailable"] = "available"


class AdvisorAdaptationConsideration(BaseModel):
    intervention: str
    rationale: str
    evidence_basis: str
    impact_status: Literal["unquantified_requires_local_study"] = (
        "unquantified_requires_local_study"
    )
    caveat: str


class AdvisorCitation(BaseModel):
    title: str
    publisher: str
    year: int | str | None = None
    url: str | None = None
    source_type: Literal["structured_evidence", "retrieved_knowledge"] = "structured_evidence"


class AdvisorGroundedAnalysis(BaseModel):
    direct_answer: str
    key_findings: list[str] = Field(default_factory=list)
    evidence_used: list[AdvisorEvidenceItem] = Field(default_factory=list)
    adaptation_considerations: list[AdvisorAdaptationConsideration] = Field(default_factory=list)
    limitations_and_gaps: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    suggested_next_investigations: list[str] = Field(default_factory=list)
    evidence_epistemic_note: str | None = None
    confidence_level: Literal["high", "medium", "low"] = "medium"
    confidence_rationale: str = ""
    citations: list[AdvisorCitation] = Field(default_factory=list)
    reasoning_source: str = "deterministic_grounded"


class AdvisorResponse(BaseModel):
    interpreted_query: str
    extracted_inputs: AdvisorExtractedInputs
    extracted_constraints: dict[str, object] = Field(default_factory=dict)
    primary_location_score: "ScenarioScoreResponse"
    evidence_bundle: AdvisorEvidenceBundle
    system_audit: AdvisorSystemAudit
    retrieved_knowledge: list[KnowledgeChunk] = Field(default_factory=list)
    rag_grounding_summary: str | None = None
    raw_feature_summary: dict[str, object] = Field(default_factory=dict)
    component_indices: dict[str, ComponentIndex] = Field(default_factory=dict)
    final_scores: dict[str, object] = Field(default_factory=dict)
    evidence_quality: dict[str, object] = Field(default_factory=dict)
    retrieved_evidence_summary: str | None = None
    numeric_evidence: dict[str, object] = Field(default_factory=dict)
    urban_h3_evidence: dict[str, object] | None = None
    structured_evidence: dict[str, object] | None = None
    grounded_analysis: AdvisorGroundedAnalysis | None = None
    direct_answer: str | None = None
    key_findings: list[str] = Field(default_factory=list)
    evidence_used: list[AdvisorEvidenceItem] = Field(default_factory=list)
    adaptation_considerations: list[AdvisorAdaptationConsideration] = Field(default_factory=list)
    limitations_and_gaps: list[str] = Field(default_factory=list)
    confidence_level: Literal["high", "medium", "low"] | None = None
    citations: list[AdvisorCitation] = Field(default_factory=list)
    model_outputs: dict[str, object] = Field(default_factory=dict)
    retrieved_context: dict[str, object] = Field(default_factory=dict)
    ai_reasoning: dict[str, object] = Field(default_factory=dict)
    recommendation_summary: str
    key_risks: list[str]
    suggested_comparison_locations: list[RecommendedRegion]
    comparison_candidates: list[RecommendedRegion] = Field(default_factory=list)
    fallback_locations: list[RecommendedRegion]
    human_explanation: "ExplanationResponse"
    confidence_note: str


class ExplanationRequest(BaseModel):
    location: str
    region: str
    climate_region_type: str
    year: int = Field(ge=2025, le=2100)
    warming_level: float = Field(ge=1.0, le=4.0)
    season: str
    time_of_day: str
    livability_score: int
    heat_risk: str
    flood_risk: str
    outdoor_comfort: str
    dominant_risk_driver: str
    user_query: str | None = None
    selected_grid_cell: ClimateCellDetailResponse | None = None
    interaction_summary: ClimateInteractionResponse | None = None
    retrieved_knowledge: list[KnowledgeChunk] = Field(default_factory=list)
    rag_grounding_summary: str | None = None
    evidence_package: dict[str, object] | None = None


class ExplanationResponse(BaseModel):
    human_summary: str
    commute_impact: str
    outdoor_activity_impact: str
    nighttime_recovery: str
    vulnerable_groups_note: str
    confidence_note: str
    explanation_source: str


class ScenarioScoreResponse(BaseModel):
    location: LocationResult
    livability_score: int
    heat_risk: str
    flood_risk: str
    outdoor_comfort: str
    air_quality_proxy: str
    green_cover: str
    green_cover_stress: str
    water_stress: str
    livability_stress: str
    wet_bulb_anomaly: float
    climate_region_type: str
    score_breakdown: ScoreBreakdown
    dominant_risk_driver: str
    raster_sample: ClimateRasterSample | None = None
    data_evidence: ClimateDataEvidence
    scoring_source: str = "deterministic_formula"
    model_version: str | None = None
    model_confidence: str | None = None
    feature_schema_version: str | None = None
    model_inputs_used: list[str] = Field(default_factory=list)
    component_indices: dict[str, ComponentIndex] = Field(default_factory=dict)
    evidence_summary: EvidenceSummary | None = None
    scientific_sources: list[ScientificSource] = Field(default_factory=list)
    confidence_notes: list[str] = Field(default_factory=list)
    ai_evidence_package: dict[str, object] = Field(default_factory=dict)
    resolved_ssp: str | None = None
    ssp_label: str | None = None
    ssp_resolution_source: str | None = None
    summary: str


class ScenarioInput(BaseModel):
    location: str
    year: int = Field(ge=2025, le=2100)
    warmingLevel: float = Field(ge=1.0, le=4.0)
    season: str
    timeOfDay: str
    overlayTypes: list[str] = Field(default_factory=list)
    climateScenario: str = "ssp245"
    climateModel: str | None = None


class ScenarioCompareRequest(BaseModel):
    scenarioA: ScenarioInput
    scenarioB: ScenarioInput


class ScenarioCompareResponse(BaseModel):
    heat_increase: int
    flood_increase: int
    comfort_decline: int
    livability_decline: int
    explanation: str


class RegionBoundaryResponse(BaseModel):
    location: LocationResult
    boundary_source: str
    boundary_name: str | None = None
    boundary_match_reason: str | None = None
    climate_region_type: str | None = None
    db_boundary_id: int | None = None
    polygon: list[list[float]]
    geojson: dict[str, object] | None = None


class UrbanGridCell(BaseModel):
    h3_cell_id: str
    centroid_latitude: float
    centroid_longitude: float
    polygon: list[list[float]]
    parent_city: str
    boundary_id: int | None = None
    resolution: int


class UrbanGridResponse(BaseModel):
    location: str
    supported: bool
    parent_city: str | None = None
    boundary_id: int | None = None
    boundary_name: str | None = None
    boundary_source: str | None = None
    resolution: int | None = None
    cell_count: int
    cells: list[UrbanGridCell] = Field(default_factory=list)
    generation_mode: str
    cache_key: str | None = None
    message: str | None = None


class UrbanNetworkFeature(BaseModel):
    h3_cell_id: str
    road_length_m: float | None = None
    road_density: float | None = None
    node_count: int | None = None
    edge_count: int | None = None
    intersection_count: int | None = None
    intersection_density: float | None = None
    average_node_degree: float | None = None
    dead_end_count: int | None = None
    network_connectivity_score: int | None = None
    nearest_hospital_distance_m: float | None = None
    nearest_park_distance_m: float | None = None
    distance_method: str | None = None


class UrbanNetworkResponse(BaseModel):
    location: str
    supported: bool
    network_source: str | None = None
    graph_metadata: dict[str, object] = Field(default_factory=dict)
    cell_features: list[UrbanNetworkFeature] = Field(default_factory=list)
    data_quality: str
    warnings: list[str] = Field(default_factory=list)
    generation_time_ms: float | None = None
    cache_metadata: dict[str, object] = Field(default_factory=dict)
    message: str | None = None


class UrbanFeatureValue(BaseModel):
    value: float | str | None = None
    unit: str | None = None
    provider: str
    publisher: str | None = None
    dataset: str | None = None
    reference_year: int | None = None
    native_spatial_resolution: str | None = None
    retrieval_mode: str
    sampling_method: str
    aggregation_method: str | None = None
    confidence: str
    fallback: bool
    unavailable: bool = False
    features_used: list[str] = Field(default_factory=list)
    method: str | None = None
    is_ensemble: bool = False
    ensemble_median: float | None = None
    ensemble_mean: float | None = None
    ensemble_min: float | None = None
    ensemble_max: float | None = None
    gcm_count: int | None = None
    models_used: list[str] = Field(default_factory=list)
    ensemble_label: str | None = None


class UrbanEnvironmentCellFeatures(BaseModel):
    h3_cell_id: str
    centroid_latitude: float
    centroid_longitude: float
    tree_cover_fraction: UrbanFeatureValue | None = None
    built_up_fraction: UrbanFeatureValue | None = None
    cropland_fraction: UrbanFeatureValue | None = None
    grassland_fraction: UrbanFeatureValue | None = None
    bare_land_fraction: UrbanFeatureValue | None = None
    water_fraction: UrbanFeatureValue | None = None
    other_land_cover_fraction: UrbanFeatureValue | None = None
    shrubland_fraction: UrbanFeatureValue | None = None
    green_cover_fraction: UrbanFeatureValue | None = None
    worldcover_class_fractions: dict[str, float] | None = None
    land_cover_total_pixel_count: int | None = None
    land_cover_valid_pixel_count: int | None = None
    land_cover_valid_pixel_fraction: float | None = None
    dominant_land_cover: UrbanFeatureValue | None = None
    land_cover_entropy: UrbanFeatureValue | None = None
    mean_elevation_m: UrbanFeatureValue | None = None
    min_elevation_m: UrbanFeatureValue | None = None
    max_elevation_m: UrbanFeatureValue | None = None
    elevation_range_m: UrbanFeatureValue | None = None
    terrain_variability_index: UrbanFeatureValue | None = None
    population_density_per_km2: UrbanFeatureValue | None = None
    estimated_population: UrbanFeatureValue | None = None
    imperviousness_proxy: UrbanFeatureValue | None = None
    green_buffer_score: UrbanFeatureValue | None = None
    urban_heat_retention_proxy: UrbanFeatureValue | None = None


class UrbanEnvironmentResponse(BaseModel):
    location: str
    supported: bool
    h3_resolution: int | None = None
    cell_count: int
    environment_source_summary: dict[str, object] = Field(default_factory=dict)
    population_source_summary: dict[str, object] = Field(default_factory=dict)
    cell_features: list[UrbanEnvironmentCellFeatures] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    data_quality: str
    generation_time_ms: float | None = None
    cache_metadata: dict[str, object] = Field(default_factory=dict)
    message: str | None = None


class UrbanClimateFeatureValue(BaseModel):
    value: float | None = None
    unit: str | None = None
    provider: str
    dataset: str | None = None
    variable: str
    scenario: str | None = None
    model: str | None = None
    requested_year: int
    resolved_climate_period: str | None = None
    climatological_period: str | None = None
    month: int | None = None
    native_spatial_resolution: str | None = None
    h3_resolution: int
    grid_cell_id: str | None = None
    source_path: str | None = None
    retrieval_mode: str
    sampling_method: str
    confidence: str
    fallback: bool
    unavailable: bool = False
    features_used: list[str] = Field(default_factory=list)
    method: str | None = None
    is_ensemble: bool = False
    ensemble_median: float | None = None
    ensemble_mean: float | None = None
    ensemble_min: float | None = None
    ensemble_max: float | None = None
    gcm_count: int | None = None
    models_used: list[str] = Field(default_factory=list)
    ensemble_label: str | None = None


class UrbanClimateCellFeatures(BaseModel):
    h3_cell_id: str
    centroid_latitude: float
    centroid_longitude: float
    future_tmax_c: UrbanClimateFeatureValue | None = None
    future_tmin_c: UrbanClimateFeatureValue | None = None
    future_precipitation_mm: UrbanClimateFeatureValue | None = None
    relative_humidity_pct: UrbanClimateFeatureValue | None = None
    wind_speed: UrbanClimateFeatureValue | None = None
    solar_radiation: UrbanClimateFeatureValue | None = None
    daytime_heat_exposure: UrbanClimateFeatureValue | None = None
    nighttime_heat_exposure: UrbanClimateFeatureValue | None = None
    thermal_range: UrbanClimateFeatureValue | None = None
    precipitation_exposure: UrbanClimateFeatureValue | None = None
    precipitation_change_pct: UrbanClimateFeatureValue | None = None


class UrbanClimateCompactCell(BaseModel):
    model_config = ConfigDict(frozen=True)

    h3_cell_id: str
    centroid_latitude: float
    centroid_longitude: float
    future_tmax_c: float | None = None
    future_tmin_c: float | None = None
    future_precipitation_mm: float | None = None
    daytime_heat_exposure: float | None = None
    nighttime_heat_exposure: float | None = None
    thermal_range: float | None = None
    precipitation_exposure: float | None = None
    precipitation_change_pct: float | None = None
    tmax_ensemble_min: float | None = None
    tmax_ensemble_max: float | None = None
    tmin_ensemble_min: float | None = None
    tmin_ensemble_max: float | None = None
    prec_ensemble_min: float | None = None
    prec_ensemble_max: float | None = None
    unavailable_metrics: tuple[str, ...] = ()


class UrbanClimateResponse(BaseModel):
    location: str
    supported: bool
    year: int | None = None
    scenario: str | None = None
    resolved_ssp: str | None = None
    ssp_label: str | None = None
    ssp_resolution_source: str | None = None
    model: str | None = None
    season: str | None = None
    month: int | None = None
    warming_level: float | None = None
    h3_resolution: int | None = None
    climate_native_resolution: str | None = None
    resolved_climate_period: str | None = None
    climate_sampling_method: str | None = None
    cell_count: int
    compact: bool = False
    climate_source_summary: dict[str, object] = Field(default_factory=dict)
    metric_provenance: dict[str, dict[str, object]] | None = None
    cell_features: list[UrbanClimateCellFeatures] = Field(default_factory=list)
    compact_cells: list[UrbanClimateCompactCell] | None = None
    warnings: list[str] = Field(default_factory=list)
    data_quality: str
    generation_time_ms: float | None = None
    cache_metadata: dict[str, object] = Field(default_factory=dict)
    message: str | None = None


class UrbanIntelligencePopulationFeatures(BaseModel):
    population_density_per_km2: UrbanFeatureValue | None = None
    estimated_population: UrbanFeatureValue | None = None


class UrbanIntelligenceCellCompleteness(BaseModel):
    network_available: bool
    land_cover_available: bool
    elevation_available: bool
    population_available: bool
    climate_available: bool
    available_layer_count: int
    total_layer_count: int = 5
    completeness_ratio: float
    missing_layers: list[str] = Field(default_factory=list)


class UrbanIntelligenceCellPackage(BaseModel):
    h3_cell_id: str
    parent_city: str
    boundary_id: int | None = None
    resolution: int
    centroid_latitude: float
    centroid_longitude: float
    polygon: list[list[float]]
    network: UrbanNetworkFeature | None = None
    environment: UrbanEnvironmentCellFeatures | None = None
    population: UrbanIntelligencePopulationFeatures | None = None
    climate: UrbanClimateCellFeatures | None = None
    completeness: UrbanIntelligenceCellCompleteness


class UrbanIntelligenceSummary(BaseModel):
    requested_cell_count: int
    joined_cell_count: int
    join_key: str = "h3_cell_id"
    join_method: str = "exact_h3_cell_id_lookup"
    layer_coverage_counts: dict[str, int] = Field(default_factory=dict)
    layer_coverage_ratios: dict[str, float] = Field(default_factory=dict)
    unmatched_layer_cell_ids: dict[str, list[str]] = Field(default_factory=dict)
    overall_completeness_ratio: float = 0.0


class UrbanIntelligenceResponse(BaseModel):
    location: str
    supported: bool
    parent_city: str | None = None
    boundary_name: str | None = None
    boundary_source: str | None = None
    year: int | None = None
    scenario: str | None = None
    resolved_ssp: str | None = None
    ssp_label: str | None = None
    ssp_resolution_source: str | None = None
    model: str | None = None
    season: str | None = None
    warming_level: float | None = None
    h3_resolution: int | None = None
    climate_native_resolution: str | None = None
    resolved_climate_period: str | None = None
    cell_count: int
    join_summary: UrbanIntelligenceSummary | None = None
    source_summaries: dict[str, object] = Field(default_factory=dict)
    cells: list[UrbanIntelligenceCellPackage] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    data_quality: str
    generation_time_ms: float | None = None
    cache_metadata: dict[str, object] = Field(default_factory=dict)
    message: str | None = None


class UrbanVulnerabilityComponentIndex(BaseModel):
    index_key: str
    title: str
    ipcc_dimension: str
    score: float | None = None
    normalized_value: float | None = None
    label: str
    directionality: str
    is_proxy: bool
    unavailable: bool = False
    confidence: str
    formula: str
    normalization_method: str
    inputs_used: dict[str, float | int | str | None] = Field(default_factory=dict)
    missing_inputs: list[str] = Field(default_factory=list)
    reference_period_or_year: str | None = None
    native_spatial_resolution: str | None = None
    caveats: list[str] = Field(default_factory=list)


class UrbanCompositeSensitivityRegime(BaseModel):
    regime_key: str
    description: str
    weights: dict[str, float] = Field(default_factory=dict)
    score: float | None = None
    label: str


class UrbanCompositeVulnerabilityIndex(BaseModel):
    index_key: str = "urban_heat_vulnerability_index"
    title: str = "Bengaluru Neighborhood Thermal Vulnerability Index"
    score: float | None = None
    label: str
    directionality: str = "higher_is_more_vulnerable"
    unavailable: bool = False
    confidence: str
    conceptual_framing: str = (
        "vulnerability combines climate hazard, baseline population exposure, "
        "and land-cover thermal sensitivity, moderated by green and network adaptive capacity"
    )
    formula: str
    base_weights: dict[str, float] = Field(default_factory=dict)
    active_weights: dict[str, float] = Field(default_factory=dict)
    omitted_dimensions: list[str] = Field(default_factory=list)
    component_scores_used: dict[str, float | None] = Field(default_factory=dict)
    sensitivity_regimes: list[UrbanCompositeSensitivityRegime] = Field(default_factory=list)
    sensitivity_min_score: float | None = None
    sensitivity_max_score: float | None = None
    sensitivity_score_spread: float | None = None
    caveats: list[str] = Field(default_factory=list)


class UrbanBiometeorologyMetrics(BaseModel):
    air_temperature_c: float | None = None
    nighttime_temperature_c: float | None = None
    assumed_relative_humidity_pct: float = 48.0
    assumed_wind_speed_10m_ms: float = 2.0
    wet_bulb_temperature_c: float | None = None
    unshaded_mean_radiant_temperature_c: float | None = None
    shaded_mean_radiant_temperature_c: float | None = None
    effective_mean_radiant_temperature_c: float | None = None
    utci_unshaded_c: float | None = None
    utci_tree_shaded_c: float | None = None
    utci_cell_effective_c: float | None = None
    utci_stress_category: str = "Unavailable"
    canopy_cooling_delta_utci_c: float | None = None
    nocturnal_uhi_increment_c: float | None = None
    unavailable: bool = False
    is_parameterized_approximation: bool = True
    methodology_note: str = (
        "Psychrometric Wet-Bulb Temperature (Stull 2011) and parameterized Universal Thermal "
        "Climate Index (UTCI, °C) combining WorldClim CMIP6 2.5-arc-min air temperature with "
        "10m ESA WorldCover radiant load (unshaded impervious vs. tree-shaded canopy)."
    )


class UrbanLivingRoomArchetypeEstimate(BaseModel):
    archetype_key: str
    archetype_label: str
    roof_albedo: float
    peak_indoor_operative_temp_c: float | None = None
    nighttime_indoor_temp_c: float | None = None
    sleep_disruption_hours_above_26c: float | None = None
    indoor_heat_stress_label: str = "Unavailable"
    cool_roof_temp_reduction_c: float | None = None


class UrbanLivingRoomSimulation(BaseModel):
    default_archetype_key: str = "top_floor_uninsulated_rcc"
    archetypes: dict[str, UrbanLivingRoomArchetypeEstimate] = Field(default_factory=dict)
    cool_roof_savings_c: float | None = None
    canopy_plus_cool_roof_savings_c: float | None = None
    who_sleep_threshold_c: float = 26.0
    unavailable: bool = False
    is_first_order_rc_model: bool = True
    methodology_note: str = (
        "KIT-inspired first-order RC building envelope thermal balance model estimating indoor "
        "operative temperatures (°C) without active AC across 4 Bengaluru building archetypes, "
        "nocturnal sleep-disruption hours above 26°C, and BCARP 2023 cool-roof retrofit savings."
    )


class UrbanCellVulnerabilityPackage(BaseModel):
    h3_cell_id: str
    parent_city: str
    resolution: int
    centroid_latitude: float
    centroid_longitude: float
    polygon: list[list[float]]
    heat_hazard_index: UrbanVulnerabilityComponentIndex
    heat_sensitivity_proxy_index: UrbanVulnerabilityComponentIndex
    green_cooling_capacity_index: UrbanVulnerabilityComponentIndex
    network_accessibility_index: UrbanVulnerabilityComponentIndex
    population_exposure_index: UrbanVulnerabilityComponentIndex
    flood_hazard_index: UrbanVulnerabilityComponentIndex
    composite_heat_vulnerability: UrbanCompositeVulnerabilityIndex
    biometeorology: UrbanBiometeorologyMetrics | None = None
    living_room_simulation: UrbanLivingRoomSimulation | None = None
    completeness: UrbanIntelligenceCellCompleteness


class UrbanVulnerabilityCoverageSummary(BaseModel):
    total_cells: int
    component_coverage_counts: dict[str, int] = Field(default_factory=dict)
    component_coverage_ratios: dict[str, float] = Field(default_factory=dict)
    mean_composite_score: float | None = None
    min_composite_score: float | None = None
    max_composite_score: float | None = None
    mean_sensitivity_spread: float | None = None
    rank_stability_spearman_min: float | None = None
    rank_stability_summary: str | None = None


class UrbanVulnerabilityResponse(BaseModel):
    location: str
    supported: bool
    parent_city: str | None = None
    boundary_name: str | None = None
    boundary_source: str | None = None
    year: int | None = None
    scenario: str | None = None
    resolved_ssp: str | None = None
    ssp_label: str | None = None
    ssp_resolution_source: str | None = None
    model: str | None = None
    season: str | None = None
    warming_level: float | None = None
    h3_resolution: int | None = None
    climate_native_resolution: str | None = None
    resolved_climate_period: str | None = None
    cell_count: int
    methodology: dict[str, object] = Field(default_factory=dict)
    coverage_summary: UrbanVulnerabilityCoverageSummary | None = None
    cells: list[UrbanCellVulnerabilityPackage] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    data_quality: str
    generation_time_ms: float | None = None
    cache_metadata: dict[str, object] = Field(default_factory=dict)
    message: str | None = None


class UrbanVulnerabilityGridCellScore(BaseModel):
    h3_cell_id: str
    heat_hazard_score: float | None = None
    heat_sensitivity_score: float | None = None
    green_cooling_score: float | None = None
    population_exposure_score: float | None = None
    composite_vulnerability_score: float | None = None
    composite_label: str = "Unavailable"
    unavailable_layers: list[str] = Field(default_factory=list)
    omitted_composite_dimensions: list[str] = Field(default_factory=list)


class UrbanVulnerabilityGridScoresResponse(BaseModel):
    location: str
    supported: bool
    parent_city: str | None = None
    h3_resolution: int | None = None
    year: int | None = None
    scenario: str | None = None
    resolved_ssp: str | None = None
    ssp_label: str | None = None
    model: str | None = None
    month: int | None = None
    resolved_climate_period: str | None = None
    climate_native_resolution: str | None = None
    network_included: bool = False
    cell_count: int
    valid_counts: dict[str, int] = Field(default_factory=dict)
    formulas: dict[str, str] = Field(default_factory=dict)
    provenance: dict[str, object] = Field(default_factory=dict)
    cells: list[UrbanVulnerabilityGridCellScore] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    data_quality: str
    generation_time_ms: float | None = None
    message: str | None = None


class UrbanAccessibilityGridCellScore(BaseModel):
    h3_cell_id: str
    network_accessibility_score: float | None = None
    network_connectivity_score: float | None = None
    nearest_park_walk_m: float | None = None
    nearest_hospital_walk_m: float | None = None
    cell_snap_distance_m: float | None = None
    park_snap_distance_m: float | None = None
    hospital_snap_distance_m: float | None = None
    walk_node_count: int = 0
    walk_edge_length_m: float = 0.0
    park_available: bool = False
    hospital_available: bool = False
    status: str = "unmapped_network"
    score_completeness: Literal["complete", "partial", "unavailable"] = "unavailable"


class UrbanAccessibilityGridScoresResponse(BaseModel):
    location: str
    supported: bool
    parent_city: str | None = None
    h3_resolution: int | None = None
    schema_version: str | None = None
    generated_at_utc: str | None = None
    distance_method: str = "walking_network_shortest_path"
    asset_sha256: str | None = None
    cell_count: int
    coverage_diagnostics: dict[str, object] = Field(default_factory=dict)
    methodology: dict[str, object] = Field(default_factory=dict)
    provenance: dict[str, object] = Field(default_factory=dict)
    cells: list[UrbanAccessibilityGridCellScore] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    data_quality: str
    generation_time_ms: float | None = None
    message: str | None = None


class UrbanWeatherCellNowcast(BaseModel):
    h3_cell_id: str
    centroid_latitude: float
    centroid_longitude: float
    observed_at_iso: str | None = None
    temperature_2m_c: float | None = None
    apparent_temperature_c: float | None = None
    relative_humidity_pct: float | None = None
    precipitation_mm: float | None = None
    rain_mm: float | None = None
    showers_mm: float | None = None
    wind_speed_10m_kmh: float | None = None
    weather_code: int | None = None
    weather_label: str | None = None
    is_raining: bool = False
    rain_intensity_score: float | None = None
    live_heat_score: float | None = None
    unavailable: bool = False


class UrbanWeatherSummary(BaseModel):
    total_cells: int
    available_cells: int
    raining_cell_count: int
    raining_fraction: float
    max_precipitation_mm: float | None = None
    wettest_cell_id: str | None = None
    min_temperature_c: float | None = None
    max_temperature_c: float | None = None
    mean_temperature_c: float | None = None
    spatial_rain_divergence_note: str | None = None


class UrbanWeatherResponse(BaseModel):
    location: str
    supported: bool
    parent_city: str | None = None
    h3_resolution: int | None = None
    provider: str = "open_meteo_current_forecast"
    dataset: str = "Open-Meteo Multi-Point Live Weather Nowcast"
    native_spatial_resolution: str = "~1-11 km meteorological model + DEM downscaling"
    temporal_semantics: str = "live_current_nowcast_15min"
    cell_count: int
    summary: UrbanWeatherSummary | None = None
    cells: list[UrbanWeatherCellNowcast] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    data_quality: str
    generation_time_ms: float | None = None
    cache_metadata: dict[str, object] = Field(default_factory=dict)
    message: str | None = None


class SpatialResolveRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)


class SpatialResolutionResponse(BaseModel):
    input_query: str
    place_id: int | None = None
    place_persisted: bool
    resolved_location: LocationResult
    resolution_level: str
    boundary_id: int | None = None
    boundary_name: str | None = None
    boundary_source: str
    boundary_match_reason: str | None = None
    climate_region_type: str | None = None
    climate_grid_cell_id: str | None = None
    climate_sampled_value: float | None = None
    climate_sample_source: str | None = None
    dataset_name: str | None = None
    dataset_resolution: str | None = None
    confidence: str
    fallback_used: bool
    resolution_notes: list[str] = Field(default_factory=list)


class ClimateDatasetRecord(BaseModel):
    id: int | None = None
    dataset_key: str
    name: str
    category: str
    provider: str
    source_url: str | None = None
    storage_uri: str | None = None
    data_format: str
    spatial_resolution: str | None = None
    temporal_resolution: str | None = None
    start_year: int | None = None
    end_year: int | None = None
    variables: list[str] = Field(default_factory=list)
    scenarios: list[str] = Field(default_factory=list)
    geographic_coverage: str
    status: str
    license_name: str | None = None
    attribution: str | None = None


class FeatureBuildRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    year: int = Field(ge=2025, le=2100)
    warming_level: float = Field(ge=1.0, le=4.0)
    season: str = "Summer"
    time_of_day: str = "Afternoon"
    climate_scenario: str = "ssp245"
    climate_model: str | None = None


class EngineeredFeature(BaseModel):
    value: float
    unit: str
    source: str
    dataset_key: str | None = None
    is_fallback: bool
    confidence: str


class ClimateFeatureVector(BaseModel):
    input_query: str
    place_id: int | None = None
    resolved_name: str
    latitude: float
    longitude: float
    resolution_level: str
    year: int
    warming_level: float
    season: str
    time_of_day: str
    climate_region_type: str
    features: dict[str, EngineeredFeature]
    available_dataset_keys: list[str]
    fallback_feature_names: list[str]
    data_completeness: float
    confidence: str
    feature_schema_version: str
    feature_metadata: dict[str, dict[str, object]] = Field(default_factory=dict)
    feature_categories: dict[str, list[str]] = Field(default_factory=dict)


class ClimateModelPrediction(BaseModel):
    heat_adjustment: float
    flood_adjustment: float
    comfort_adjustment: float
    water_stress_adjustment: float
    livability_adjustment: float
    model_version: str
    model_type: str
    confidence: str
    inputs_used: list[str] = Field(default_factory=list)
    fallback_used: bool


class ClimateModelStatus(BaseModel):
    model_version: str
    model_type: str
    artifact_path: str | None = None
    trained: bool
    trained_at: str | None = None
    training_row_count: int | None = None
    training_data_path: str | None = None
    training_source: str | None = None
    feature_names: list[str] = Field(default_factory=list)
    target_names: list[str] = Field(default_factory=list)
    metrics: dict[str, float] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)


class ClimateModelTrainingRequest(BaseModel):
    output_path: str | None = None
    training_data_path: str | None = None
    overwrite: bool = False


class ClimateModelTrainingResponse(ClimateModelStatus):
    message: str


class ClimateFeatureHarvestRequest(BaseModel):
    locations: list[str] = Field(default_factory=list)
    years: list[int] = Field(default_factory=lambda: [2030, 2050, 2070])
    warming_levels: list[float] = Field(default_factory=lambda: [1.7, 2.7, 3.5])
    seasons: list[str] = Field(default_factory=lambda: ["Summer", "Monsoon", "Winter"])
    time_of_day: str = "Afternoon"
    climate_scenario: str = "ssp245"
    climate_model: str | None = None
    output_path: str | None = None
    overwrite: bool = False


class ClimateFeatureHarvestResponse(BaseModel):
    output_path: str
    row_count: int
    location_count: int
    feature_schema_version: str
    training_source: str
    fallback_row_count: int
    real_data_row_count: int
    high_completeness_row_count: int = 0
    message: str


class ClimateFeatureCacheRecord(BaseModel):
    id: int
    cache_key: str
    query: str
    resolved_name: str
    latitude: float
    longitude: float
    year: int
    warming_level: float
    season: str
    climate_scenario: str
    climate_model: str | None = None
    climate_region_type: str
    data_completeness: float
    confidence: str
    fallback_feature_count: int
    updated_at: datetime


class ClimateFeatureCacheStats(BaseModel):
    cached_feature_count: int
    location_count: int
    fallback_row_count: int
    real_data_row_count: int
    high_completeness_row_count: int


class ClimateFeatureCacheExportRequest(BaseModel):
    output_path: str | None = None


class ClimateFeatureCacheExportResponse(BaseModel):
    output_path: str
    row_count: int
    location_count: int
    fallback_row_count: int
    real_data_row_count: int
    high_completeness_row_count: int


class AdminBoundarySummary(BaseModel):
    id: int
    name: str
    aliases: list[str]
    country: str | None
    region_type: str
    climate_region_type: str
    source: str
    created_at: datetime


class AdminBoundaryDetail(AdminBoundarySummary):
    geometry_geojson: dict[str, object]


class SavedScenarioCreate(BaseModel):
    name: str
    location_name: str
    region: str
    latitude: float
    longitude: float
    year: int = Field(ge=2025, le=2100)
    warming_level: float = Field(ge=1.0, le=4.0)
    season: str
    time_of_day: str
    active_layer: str
    livability_score: int
    heat_risk: str
    flood_risk: str
    outdoor_comfort: str


class SavedScenarioResponse(SavedScenarioCreate):
    id: int
    created_at: datetime
