"""Stage 8 — Evidence-Backed Intervention Intelligence Engine for Bengaluru GBA Wards.

Provides a versioned, provenance-tracked urban heat adaptation intervention library
and a deterministic ward-level suitability engine reusing Stage 6C ward aggregations
and Stage 7 Adaptation Priority dimensions.

Scientific guardrails (enforced by design):
- Suitability is qualitative (`Strong candidate` | `Potential candidate` |
  `Limited suitability` | `Insufficient data`) to avoid false numerical precision.
- NEVER uses Stage 7 Adaptation Priority Index directly as suitability score.
- NEVER claims unvalidated °C temperature reductions, mortality/hospitalization
  reductions, or arbitrary monetary costs/timelines.
- NEVER infers vacant land availability from low green cover or roof structural
  feasibility from built-up density alone.
- NEVER treats missing indicators as 0.0; explicitly lists missing feasibility data
  required before municipal decision-making.
"""

from __future__ import annotations

from functools import lru_cache
import math
import time
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.services.adaptation_prioritisation import (
    _validate_ssp,
    get_adaptation_priority_ward_detail,
    get_adaptation_priority_wards,
)
from app.services.urban_ward_aggregation import (
    CompletenessStatus,
    WardNotFoundError,
    get_urban_ward_detail,
    get_urban_ward_grid_scores,
)

INTERVENTION_LIBRARY_VERSION = "gba_interventions_v2.0"

InterventionCategory = Literal[
    "Urban greening",
    "Built environment",
    "Public realm and mobility",
    "Blue-green infrastructure",
    "Community and public-health adaptation",
]

SuitabilityCategory = Literal[
    "Strong candidate",
    "Potential candidate",
    "Limited suitability",
    "Insufficient data",
]

EvidenceQuality = Literal["high", "moderate", "limited"]
EvidenceConfidence = Literal["high", "moderate", "low"]
ImplementationFeasibilityStatus = Literal["unverified_requires_site_audit"]
TimeHorizon = Literal["short_term", "medium_term", "long_term"]
ImplementationComplexity = Literal["low_to_moderate", "moderate", "high"]

SUITABILITY_SORT_ORDER: dict[SuitabilityCategory, int] = {
    "Strong candidate": 0,
    "Potential candidate": 1,
    "Limited suitability": 2,
    "Insufficient data": 3,
}

STAGE8_SCIENTIFIC_GUARDRAILS: tuple[str, ...] = (
    "Intervention suitability is NOT a prediction of cooling effectiveness (°C reduction) or health-outcome impact.",
    "Candidate interventions are screening-level decision support, NOT confirmed municipal recommendations or engineered designs.",
    "Low green cover does NOT imply available vacant public land; high built-up fraction does NOT confirm roof structural suitability or ownership.",
    "Walking-network accessibility is an infrastructure proximity proxy, NOT a direct measurement of household heat coping capacity.",
    "Missing indicators are never coerced to zero; local engineering, land-tenure, utility, and equity audits are required prior to implementation.",
)


# ---------------------------------------------------------------------------
# Pydantic Schemas
# ---------------------------------------------------------------------------


class InterventionEvidenceSource(BaseModel):
    title: str
    publisher_or_authors: str
    publication_year: int
    url_or_doi: str
    evidence_summary: str
    what_evidence_establishes: str
    limitations_and_applicability: str


class InterventionDefinition(BaseModel):
    intervention_id: str
    name: str
    category: InterventionCategory
    description: str
    primary_climate_risk: str
    secondary_risks: list[str]
    relevant_ward_indicators: list[str]
    suitability_conditions_summary: str
    inappropriate_conditions_summary: str
    implementation_requirements: list[str]
    land_and_space_requirements: str
    infrastructure_dependencies: list[str]
    maintenance_requirements: list[str]
    indicative_complexity: ImplementationComplexity
    indicative_time_horizon: TimeHorizon
    indicative_horizon_note: str = (
        "Indicative planning horizon only; actual timelines depend on land tenure, "
        "permitting, procurement, and municipal budgets (not estimated here)."
    )
    potential_co_benefits: list[str]
    potential_trade_offs: list[str]
    equity_considerations: list[str]
    evidence_sources: list[InterventionEvidenceSource]
    evidence_quality: EvidenceQuality
    important_limitations: list[str]
    data_required_for_feasibility: list[str]


class SupportingIndicatorEvidence(BaseModel):
    indicator_key: str
    label: str
    value: float | None = None
    unit: str
    valid_area_coverage_fraction: float | None = None
    completeness_status: CompletenessStatus | None = None


class InterventionScoreFactor(BaseModel):
    indicator_key: str
    label: str
    value: float | None = None
    unit: str
    weight: float
    direction: Literal["positive", "negative_penalty"]
    contribution: float
    rationale: str


class WardInterventionAssessment(BaseModel):
    intervention_id: str
    name: str
    category: InterventionCategory
    suitability_category: SuitabilityCategory
    suitability_score: float | None = Field(default=None, ge=0.0, le=100.0)
    suitability_score_note: str = (
        "Transparent 0–100 intervention-specific indicator alignment score (Stage 12.7). "
        "Does NOT represent expected °C cooling, cost-effectiveness, or implementation readiness."
    )
    evidence_quality: EvidenceQuality
    evidence_confidence: EvidenceConfidence = "moderate"
    evidence_confidence_rationale: str = ""
    implementation_feasibility_status: ImplementationFeasibilityStatus = (
        "unverified_requires_site_audit"
    )
    implementation_feasibility_note: str = (
        "Implementation feasibility (land tenure, roof structure, utilities, drainage, budgets) "
        "is NOT verified by remote-sensing or ward-level indicators; local site audits are required."
    )
    indicative_time_horizon: TimeHorizon
    indicative_complexity: ImplementationComplexity
    problem_addressed: str
    supporting_indicators: list[SupportingIndicatorEvidence]
    scoring_breakdown: list[InterventionScoreFactor] = Field(default_factory=list)
    reasons_for_suitability: list[str]
    reasons_against_suitability: list[str]
    lower_rank_explanation: str | None = None
    missing_information: list[str]
    implementation_considerations: dict[str, Any]
    evidence_sources: list[InterventionEvidenceSource]
    suitability_vs_effectiveness_note: str = (
        "Suitability reflects alignment with observed ward indicators; it does NOT "
        "quantify expected temperature reduction (°C) or confirm engineering feasibility."
    )


class InterventionsListResponse(BaseModel):
    library_version: str = INTERVENTION_LIBRARY_VERSION
    total_interventions: int
    categories: list[str]
    interventions: list[InterventionDefinition]
    scientific_guardrails: list[str] = Field(
        default_factory=lambda: list(STAGE8_SCIENTIFIC_GUARDRAILS)
    )


class WardInterventionsResponse(BaseModel):
    city: str = "bengaluru"
    library_version: str = INTERVENTION_LIBRARY_VERSION
    gba_ward_uid: str
    ward_name: str
    corporation: str
    ward_area_km2: float
    intersecting_h3_cell_count: int
    is_small_ward_sub_h3_r8: bool
    underlying_resolution_warning: str | None = None
    scenario: str
    resolved_ssp: str | None = None
    ssp_label: str | None = None
    model: str
    year: int
    month: int
    ward_data_completeness: CompletenessStatus
    adaptation_priority_context: dict[str, Any]
    suitability_counts: dict[str, int]
    interventions: list[WardInterventionAssessment]
    scientific_guardrails: list[str] = Field(
        default_factory=lambda: list(STAGE8_SCIENTIFIC_GUARDRAILS)
    )
    generation_time_ms: float


class WardInterventionRationaleResponse(BaseModel):
    city: str = "bengaluru"
    library_version: str = INTERVENTION_LIBRARY_VERSION
    gba_ward_uid: str
    ward_name: str
    corporation: str
    scenario: str
    year: int
    month: int
    is_small_ward_sub_h3_r8: bool
    underlying_resolution_warning: str | None = None
    definition: InterventionDefinition
    assessment: WardInterventionAssessment
    scientific_guardrails: list[str] = Field(
        default_factory=lambda: list(STAGE8_SCIENTIFIC_GUARDRAILS)
    )
    generation_time_ms: float


class CrossWardInterventionItem(BaseModel):
    gba_ward_uid: str
    ward_name: str
    corporation: str
    is_small_ward_sub_h3_r8: bool
    ward_data_completeness: CompletenessStatus
    suitability_category: SuitabilityCategory
    suitability_score: float | None = None
    evidence_confidence: EvidenceConfidence = "moderate"
    primary_reason: str
    priority_category_context: str


class CrossWardInterventionComparisonResponse(BaseModel):
    city: str = "bengaluru"
    library_version: str = INTERVENTION_LIBRARY_VERSION
    intervention_id: str
    intervention_name: str
    category: InterventionCategory
    scenario: str
    resolved_ssp: str | None = None
    year: int
    month: int
    corporation_filter: str | None = None
    ward_count: int
    suitability_counts: dict[str, int]
    wards: list[CrossWardInterventionItem]
    scientific_guardrails: list[str] = Field(
        default_factory=lambda: list(STAGE8_SCIENTIFIC_GUARDRAILS)
    )
    generation_time_ms: float


# ---------------------------------------------------------------------------
# Versioned Evidence Library (10 Urban Heat Adaptation Interventions)
# ---------------------------------------------------------------------------

_SRC_IPCC_CH6 = InterventionEvidenceSource(
    title="Climate Change 2022: Impacts, Adaptation and Vulnerability — Chapter 6: Cities, Settlements and Key Infrastructure",
    publisher_or_authors="IPCC AR6 Working Group II (Dodman et al.)",
    publication_year=2022,
    url_or_doi="https://www.ipcc.ch/report/ar6/wg2/chapter/chapter-6/",
    evidence_summary=(
        "Synthesizes global evidence on urban green/blue infrastructure, cool surfaces, "
        "passive building design, and heat-health early-warning systems for urban adaptation."
    ),
    what_evidence_establishes=(
        "Nature-based solutions, passive cooling, and heat-action planning are recognized "
        "adaptation pathways with multiple co-benefits, though local effectiveness varies "
        "strongly with urban form, governance, and maintenance."
    ),
    limitations_and_applicability=(
        "Global synthesis; does not provide ward-specific cooling magnitudes for Bengaluru "
        "or substitute for local engineering and microclimate studies."
    ),
)

_SRC_UNEP_HEAT = InterventionEvidenceSource(
    title="Beating the Heat: A Sustainable Cooling Handbook for Cities",
    publisher_or_authors="United Nations Environment Programme (UNEP)",
    publication_year=2021,
    url_or_doi="https://www.unep.org/resources/report/beating-heat-sustainable-cooling-handbook-cities",
    evidence_summary=(
        "Provides municipal implementation guidance across whole-city cooling: urban "
        "greening, reflective surfaces, passive building retrofits, and shaded public spaces."
    ),
    what_evidence_establishes=(
        "Documents practical implementation prerequisites, maintenance needs, and trade-offs "
        "across passive, nature-based, and built-environment cooling measures."
    ),
    limitations_and_applicability=(
        "Municipal handbook synthesizing case studies globally; local effectiveness in "
        "Bengaluru depends on roof construction, monsoon weathering, and maintenance budgets."
    ),
)

_SRC_WHO_HEAT = InterventionEvidenceSource(
    title="Heat and Health — Public Health Advice and Heat-Health Action Planning",
    publisher_or_authors="World Health Organization (WHO)",
    publication_year=2024,
    url_or_doi="https://www.who.int/news-room/fact-sheets/detail/climate-change-heat-and-health",
    evidence_summary=(
        "Outlines public-health heat preparedness, cooling centres, early warning, and "
        "targeted protection for older adults, outdoor workers, and low-income residents."
    ),
    what_evidence_establishes=(
        "Establishes that accessible cooling spaces, hydration, and coordinated heat-health "
        "preparedness reduce acute exposure risks during extreme heat events."
    ),
    limitations_and_applicability=(
        "Public-health guidance; local health impact reduction requires clinical surveillance "
        "and operational readiness beyond spatial proximity alone."
    ),
)

_SRC_NDMA_INDIA = InterventionEvidenceSource(
    title="National Guidelines for Preparation of Action Plan – Prevention and Management of Heat Wave",
    publisher_or_authors="National Disaster Management Authority (NDMA), Government of India",
    publication_year=2019,
    url_or_doi="https://ndma.gov.in/",
    evidence_summary=(
        "Indian national framework for city Heat Action Plans, including cool roofs, "
        "shaded transit/drinking-water kiosks, and community cooling shelters."
    ),
    what_evidence_establishes=(
        "Directly applicable Indian municipal governance framework highlighting low-cost "
        "cool-roof programmes, public shade shelters, and health-department coordination."
    ),
    limitations_and_applicability=(
        "National guidance; implementation in Greater Bengaluru Authority wards requires "
        "local corporation budgets, ward-level siting, and utility coordination."
    ),
)

_SRC_BOWLER_2010 = InterventionEvidenceSource(
    title="Urban greening to cool towns and cities: A systematic review of the empirical evidence",
    publisher_or_authors="Bowler, D. E., Buyung-Ali, L., Knight, T. M., & Pullin, A. S. (Landscape and Urban Planning)",
    publication_year=2010,
    url_or_doi="https://doi.org/10.1016/j.landurbplan.2010.05.006",
    evidence_summary=(
        "Systematic meta-analysis of empirical studies comparing air/surface temperatures "
        "in urban parks, tree-shaded streets, and non-green urban sites."
    ),
    what_evidence_establishes=(
        "Establishes consistent localized cooling in parks and under tree canopy relative "
        "to unshaded urban surroundings, with cooling magnitude dependent on size and canopy density."
    ),
    limitations_and_applicability=(
        "Evidence is heavily weighted toward temperate cities; tropical/semi-arid Bengaluru "
        "effects depend on species selection, irrigation, and street canyon geometry."
    ),
)

_SRC_SANTAMOURIS_2014 = InterventionEvidenceSource(
    title="Cooling the cities – A review of reflective and green roof mitigation technologies to fight heat island and improve comfort in urban environments",
    publisher_or_authors="Santamouris, M. (Solar Energy)",
    publication_year=2014,
    url_or_doi="https://doi.org/10.1016/j.solener.2012.07.003",
    evidence_summary=(
        "Comprehensive peer-reviewed review of reflective (cool) roofs, green roofs, and "
        "reflective pavements, including albedo degradation and pedestrian glare/radiation trade-offs."
    ),
    what_evidence_establishes=(
        "Demonstrates that high-albedo roofs lower roof surface temperatures and top-floor "
        "cooling loads, while reflective pavements can increase pedestrian radiant heat load "
        "in narrow canyons if misapplied."
    ),
    limitations_and_applicability=(
        "Review of international modelling and field studies; dust deposition and monsoon "
        "weathering in Indian cities affect albedo persistence and require maintenance."
    ),
)

_SRC_UNHABITAT_2022 = InterventionEvidenceSource(
    title="World Cities Report 2022: Envisaging the Future of Cities (Urban Resilience & Nature-Based Solutions)",
    publisher_or_authors="UN-Habitat",
    publication_year=2022,
    url_or_doi="https://unhabitat.org/world-cities-report-2022",
    evidence_summary=(
        "Documents urban resilience planning, blue-green infrastructure, equitable public "
        "realm design, and green-gentrification risks in rapidly urbanizing cities."
    ),
    what_evidence_establishes=(
        "Highlights co-benefits of blue-green corridors and shaded public spaces while "
        "emphasizing tenure security and inclusive siting for informal and low-income settlements."
    ),
    limitations_and_applicability=(
        "Strategic urban-policy report; does not provide site-specific hydrological or "
        "microclimate engineering parameters."
    ),
)


INTERVENTION_LIBRARY: tuple[InterventionDefinition, ...] = (
    InterventionDefinition(
        intervention_id="cool_roofs",
        name="Cool Roofs (High-Albedo Reflective Coatings)",
        category="Built environment",
        description=(
            "Application of high-solar-reflectance, high-thermal-emittance coatings or "
            "membranes on exposed flat/low-slope roofs to reduce daytime solar heat absorption."
        ),
        primary_climate_risk="Daytime roof solar heat gain and indoor overheating on top floors",
        secondary_risks=["Peak daytime urban surface heat anomaly (LST)", "Cooling electricity demand"],
        relevant_ward_indicators=[
            "built_up_fraction",
            "heat_hazard_score",
            "heat_sensitivity_score",
            "population_exposure_score",
            "predicted_delta_lst_c",
        ],
        suitability_conditions_summary=(
            "Strong candidate when built-up fraction >= 60% AND (heat sensitivity >= 60 OR "
            "heat hazard >= 55) AND population exposure >= 55. Potential candidate when built-up >= 35%."
        ),
        inappropriate_conditions_summary=(
            "Limited suitability in low-built-up/vegetated or lake-dominated wards (< 35% built-up) "
            "where roof surface share is small."
        ),
        implementation_requirements=[
            "Roof condition audit (waterproofing, slope, material type) prior to coating.",
            "Building-owner or municipal consent for public, residential, and informal roofs.",
            "Periodic cleaning/recoating schedule to counter urban dust albedo degradation.",
        ],
        land_and_space_requirements="Zero additional ground-level land required; operates on existing roof stock.",
        infrastructure_dependencies=[
            "Structurally sound roof substrate (concrete, metal sheet, or tile).",
            "Local supply chain for certified solar-reflective coatings or modular cool-roof sheets.",
        ],
        maintenance_requirements=[
            "Periodic dust washing and inspection (especially pre-summer).",
            "Recoat cycle every several years depending on coating durability and monsoon wear.",
        ],
        indicative_complexity="low_to_moderate",
        indicative_time_horizon="short_term",
        potential_co_benefits=[
            "Lower indoor top-floor radiant heat for households without mechanical air conditioning.",
            "Potential reduction in peak daytime cooling electricity demand.",
        ],
        potential_trade_offs=[
            "Dust and biological growth reduce solar reflectance over time if unmaintained.",
            "Limited direct shade benefit at street/pedestrian level compared to tree canopy.",
        ],
        equity_considerations=[
            "High potential benefit for low-income metal/asbestos-roofed housing if subsidized by municipal programmes.",
            "Tenant-landlord split incentives can block uptake in rental housing without public support.",
        ],
        evidence_sources=[_SRC_SANTAMOURIS_2014, _SRC_UNEP_HEAT, _SRC_NDMA_INDIA],
        evidence_quality="high",
        important_limitations=[
            "High built-up fraction does NOT confirm roof material, slope, height, structural integrity, or ownership.",
            "Platform does not quantify exact indoor or outdoor °C reductions for this ward.",
        ],
        data_required_for_feasibility=[
            "Building-level roof material, slope, and structural condition inventory.",
            "Public vs. private/informal building ownership and consent pathways.",
            "Local glare assessment for adjacent taller buildings.",
        ],
    ),
    InterventionDefinition(
        intervention_id="urban_tree_planting",
        name="Urban Tree Planting & Canopy Expansion",
        category="Urban greening",
        description=(
            "Targeted planting of native, drought-tolerant shade trees along streets, "
            "setbacks, and civic compounds to expand overhead pedestrian shade and evapotranspiration."
        ),
        primary_climate_risk="Pedestrian daytime solar exposure and elevated surface heat",
        secondary_risks=["Low neighbourhood green cooling capacity", "Stormwater runoff"],
        relevant_ward_indicators=[
            "tree_cover_fraction",
            "green_cooling_score",
            "heat_hazard_score",
            "population_exposure_score",
            "network_connectivity_score",
        ],
        suitability_conditions_summary=(
            "Strong candidate when tree cover < 20% AND heat hazard >= 50 AND population exposure >= 55. "
            "Potential candidate when tree cover < 35% and heat hazard >= 45."
        ),
        inappropriate_conditions_summary=(
            "Limited suitability where tree canopy is already high (>= 35%) — focus shifts "
            "to canopy preservation rather than new planting."
        ),
        implementation_requirements=[
            "Site-level soil volume, underground utility, and overhead wire clearance survey.",
            "Native shade-tree species selection suited to Bengaluru's semi-arid pre-monsoon climate.",
            "Multi-year establishment watering and tree-guard protection.",
        ],
        land_and_space_requirements=(
            "Requires verified public right-of-way, road verges, or institutional land; "
            "low tree cover does NOT guarantee available planting space."
        ),
        infrastructure_dependencies=[
            "Utility corridor mapping (water, sewer, power, telecom).",
            "Municipal nursery supply and watering logistics during first 2–3 dry seasons.",
        ],
        maintenance_requirements=[
            "Regular watering during establishment and dry pre-monsoon months.",
            "Pruning for overhead clearance and storm safety.",
        ],
        indicative_complexity="moderate",
        indicative_time_horizon="medium_term",
        potential_co_benefits=[
            "Direct pedestrian shade and improved outdoor walking comfort.",
            "Stormwater interception, urban biodiversity, and neighbourhood amenity value.",
        ],
        potential_trade_offs=[
            "Canopy takes years to mature; provides minimal immediate cooling in year 1.",
            "Poorly sited trees can conflict with narrow footpaths, utilities, or drainage.",
        ],
        equity_considerations=[
            "Prioritizing tree-poor, high-density wards can reduce shade inequities.",
            "Requires maintenance parity so saplings survive in lower-income neighbourhoods.",
        ],
        evidence_sources=[_SRC_BOWLER_2010, _SRC_IPCC_CH6, _SRC_UNEP_HEAT],
        evidence_quality="high",
        important_limitations=[
            "Low tree cover does NOT establish that vacant or plantable public land exists.",
            "Cooling magnitude depends on mature canopy density and microclimate context, not modelled here.",
        ],
        data_required_for_feasibility=[
            "Parcel-level public right-of-way and plantable soil-pit audit.",
            "Underground utility and overhead power-line clearance maps.",
            "Local water availability for sapling establishment.",
        ],
    ),
    InterventionDefinition(
        intervention_id="shaded_pedestrian_corridors",
        name="Shaded Pedestrian Corridors & Street-Tree Integration",
        category="Public realm and mobility",
        description=(
            "Combining continuous shade structures, arcades, and street trees along "
            "high-footfall walking corridors connecting residences, transit, parks, and clinics."
        ),
        primary_climate_risk="Pedestrian daytime radiant heat stress during daily walking commutes",
        secondary_risks=["High surface heat sensitivity", "Heat exposure for transit commuters"],
        relevant_ward_indicators=[
            "network_connectivity_score",
            "heat_hazard_score",
            "population_exposure_score",
            "tree_cover_fraction",
        ],
        suitability_conditions_summary=(
            "Strong candidate when street connectivity >= 55 AND heat hazard >= 50 AND "
            "population exposure >= 55 AND tree cover < 25%. Potential candidate when connectivity >= 40."
        ),
        inappropriate_conditions_summary=(
            "Limited suitability where street network connectivity is very low (< 40) or "
            "unmapped, where basic footpath/street network upgrades are prerequisite."
        ),
        implementation_requirements=[
            "Pedestrian footfall and footpath-width survey along priority streets.",
            "Integration of structural shade canopies where utilities block street trees.",
            "Coordination with traffic police, metro/bus agencies, and street-vendor livelihoods.",
        ],
        land_and_space_requirements="Operates within existing municipal street right-of-way and footpath corridors.",
        infrastructure_dependencies=[
            "Continuous, encroachment-free footpath geometry.",
            "Stormwater drainage integration along street edges.",
        ],
        maintenance_requirements=[
            "Tree pruning/irrigation and periodic repair of shade sails or pergolas.",
            "Routine footpath upkeep and lighting maintenance.",
        ],
        indicative_complexity="moderate",
        indicative_time_horizon="medium_term",
        potential_co_benefits=[
            "Safer, more comfortable active mobility and first/last-mile transit access.",
            "Supports street vendors and outdoor workers during midday hours.",
        ],
        potential_trade_offs=[
            "Poorly placed structures can narrow already constrained footpaths.",
            "Structural shade requires ongoing vandalism and weather maintenance.",
        ],
        equity_considerations=[
            "Directly benefits walking and bus-dependent residents who experience highest outdoor heat exposure.",
            "Design must protect street-vendor access rather than displacing informal livelihoods.",
        ],
        evidence_sources=[_SRC_UNEP_HEAT, _SRC_IPCC_CH6, _SRC_UNHABITAT_2022],
        evidence_quality="moderate",
        important_limitations=[
            "Street connectivity measures network topology, not actual footpath width, shade cover, or pedestrian volume.",
            "Accessibility score is not a direct measure of pedestrian heat-coping capacity.",
        ],
        data_required_for_feasibility=[
            "Street-level footpath width, condition, and pedestrian footfall counts.",
            "Solar exposure / sky-view-factor survey along candidate corridors.",
            "Right-of-way and utility clearance verification.",
        ],
    ),
    InterventionDefinition(
        intervention_id="community_cooling_centres_heat_preparedness",
        name="Community Cooling Centres & Heat-Health Preparedness",
        category="Community and public-health adaptation",
        description=(
            "Establishing accessible public cooling spaces (in schools, libraries, health "
            "centres, or community halls) paired with heat-wave early warning, hydration, and outreach."
        ),
        primary_climate_risk="Acute indoor/outdoor heat stress among vulnerable residents during heatwaves",
        secondary_risks=["Gaps in healthcare and cool-refuge proximity", "High baseline population density exposure"],
        relevant_ward_indicators=[
            "population_exposure_score",
            "heat_hazard_score",
            "heat_sensitivity_score",
            "nearest_hospital_walk_m",
            "nearest_park_walk_m",
        ],
        suitability_conditions_summary=(
            "Strong candidate when population exposure >= 60 AND heat hazard >= 50 AND "
            "(heat sensitivity >= 60 OR nearest hospital walk > 1,000 m OR nearest park walk > 800 m). "
            "Potential candidate when population exposure >= 40 and heat hazard >= 45."
        ),
        inappropriate_conditions_summary=(
            "Limited suitability as a primary standalone priority in low-exposure (< 40) wards, "
            "though city-wide early-warning protocols still apply."
        ),
        implementation_requirements=[
            "Identification of accessible public civic buildings with reliable power and water.",
            "Standard operating procedures triggered by IMD heat-wave alerts.",
            "Community health worker (ASHA/municipal) outreach for elderly and outdoor workers.",
        ],
        land_and_space_requirements="Repurposes existing public/civic buildings; minimal new land required.",
        infrastructure_dependencies=[
            "Reliable electricity (or solar backup) for fans/evaporative/mechanical cooling.",
            "Safe drinking-water supply, seating, and basic first-aid/referral linkage to clinics.",
        ],
        maintenance_requirements=[
            "Seasonal readiness checks before pre-monsoon (March–May).",
            "Staffing, signage, and utility operating costs during heat alerts.",
        ],
        indicative_complexity="low_to_moderate",
        indicative_time_horizon="short_term",
        potential_co_benefits=[
            "Immediate operational readiness before long-term greening matures.",
            "Strengthens community public-health resilience and multi-hazard shelter capacity.",
        ],
        potential_trade_offs=[
            "Energy-intensive mechanical cooling increases grid load unless paired with passive design/renewables.",
            "Under-utilized if residents face mobility, awareness, or social-access barriers.",
        ],
        equity_considerations=[
            "Critical lifeline for informal-settlement residents, elderly, and daily-wage workers without home cooling.",
            "Siting must prioritize walkability, universal accessibility, and culturally welcoming public spaces.",
        ],
        evidence_sources=[_SRC_WHO_HEAT, _SRC_NDMA_INDIA, _SRC_IPCC_CH6],
        evidence_quality="high",
        important_limitations=[
            "Does not measure actual indoor heat vulnerability, age demographics, or clinic bed capacity.",
            "No mortality or hospitalization reduction is claimed without local epidemiological evaluation.",
        ],
        data_required_for_feasibility=[
            "Inventory of candidate civic buildings, power reliability, and cooling equipment.",
            "Demographic vulnerability data (elderly, outdoor workers, informal housing).",
            "Local health-clinic capacity and IMD alert trigger protocols.",
        ],
    ),
    InterventionDefinition(
        intervention_id="neighbourhood_parks_restoration",
        name="Neighbourhood Parks & Green-Space Restoration",
        category="Urban greening",
        description=(
            "Upgrading existing degraded parks or creating pocket green spaces with layered "
            "shade canopy, permeable soils, and seating to improve accessible cool-refuge coverage."
        ),
        primary_climate_risk="Deficit in accessible vegetated cool refuges and urban heat retention",
        secondary_risks=["Low green cooling capacity", "Long walking distance to parks/recreation"],
        relevant_ward_indicators=[
            "nearest_park_walk_m",
            "green_cooling_score",
            "population_exposure_score",
            "heat_hazard_score",
        ],
        suitability_conditions_summary=(
            "Strong candidate when (nearest park walk >= 800 m OR green cooling < 30) AND "
            "population exposure >= 50 AND heat hazard >= 50. Potential candidate when green cooling < 45."
        ),
        inappropriate_conditions_summary=(
            "Limited suitability for new park creation where park walking distance is already "
            "short (< 400 m) AND green cooling is high (>= 50) — prioritize maintenance of existing parks."
        ),
        implementation_requirements=[
            "Audit of existing municipal parks, civic-amenity (CA) sites, and underused public parcels.",
            "Community co-design for shade, seating, drinking water, and safe access.",
        ],
        land_and_space_requirements=(
            "Requires verified public land or existing park parcels; land acquisition in dense "
            "cores is typically constrained and NOT inferred from satellite green cover."
        ),
        infrastructure_dependencies=[
            "Non-potable/recycled water irrigation for dry-season vegetation health.",
            "Safe pedestrian crossings and perimeter lighting.",
        ],
        maintenance_requirements=[
            "Ongoing horticultural care, waste management, and security.",
        ],
        indicative_complexity="high",
        indicative_time_horizon="long_term",
        potential_co_benefits=[
            "Physical/mental health, recreation, stormwater infiltration, and biodiversity.",
        ],
        potential_trade_offs=[
            "Land scarcity in dense wards can make new parks infeasible without repurposing existing civic land.",
            "Risk of green gentrification if housing affordability is not considered.",
        ],
        equity_considerations=[
            "Addresses spatial disparities in park access across rapidly growing peripheral and dense inner wards.",
        ],
        evidence_sources=[_SRC_BOWLER_2010, _SRC_UNHABITAT_2022, _SRC_IPCC_CH6],
        evidence_quality="high",
        important_limitations=[
            "OSM park proximity does not measure park size, shade quality, maintenance, or opening hours.",
            "Platform has no cadastral land-ownership data to confirm vacant public land.",
        ],
        data_required_for_feasibility=[
            "Cadastral inventory of municipal parks and civic-amenity (CA) land parcels.",
            "Field audit of existing park shade canopy, safety, and usability.",
        ],
    ),
    InterventionDefinition(
        intervention_id="passive_building_cooling",
        name="Passive Building Cooling & Ventilation Retrofits",
        category="Built environment",
        description=(
            "External window shading (chajjas/louvres), cross-ventilation improvements, "
            "thermal insulation, and solar-control glazing for residential and public buildings."
        ),
        primary_climate_risk="Indoor thermal discomfort and heat retention in dense urban fabric",
        secondary_risks=["High daytime/nighttime building heat storage", "Cooling energy demand"],
        relevant_ward_indicators=[
            "built_up_fraction",
            "heat_sensitivity_score",
            "heat_hazard_score",
            "population_exposure_score",
        ],
        suitability_conditions_summary=(
            "Strong candidate when built-up fraction >= 55% AND heat sensitivity >= 60 AND "
            "population exposure >= 55. Potential candidate when built-up >= 35% and heat sensitivity >= 45."
        ),
        inappropriate_conditions_summary=(
            "Limited suitability as a ward-wide priority where built-up fraction is low (< 35%)."
        ),
        implementation_requirements=[
            "Building typology survey (RCC, load-bearing masonry, informal sheet-roof housing).",
            "Integration with municipal building bylaws (ECBC/Eco-Niwas Samhita) for new builds and retrofits.",
        ],
        land_and_space_requirements="Building-envelope intervention; requires no additional land.",
        infrastructure_dependencies=[
            "Trained local masons/contractors and retrofit financing or public-building capital budgets.",
        ],
        maintenance_requirements=[
            "Periodic inspection of external shading fixtures and ventilation openings.",
        ],
        indicative_complexity="moderate",
        indicative_time_horizon="medium_term",
        potential_co_benefits=[
            "Lower indoor heat exposure without adding waste heat to streets from AC units.",
            "Reduced household electricity bills.",
        ],
        potential_trade_offs=[
            "Retrofitting private multi-story housing faces high coordination and financing barriers.",
        ],
        equity_considerations=[
            "Public schools, anganwadis, health clinics, and affordable housing should be prioritized first.",
        ],
        evidence_sources=[_SRC_IPCC_CH6, _SRC_UNEP_HEAT, _SRC_NDMA_INDIA],
        evidence_quality="high",
        important_limitations=[
            "Repository lacks building height, wall material, glazing ratio, and indoor temperature measurements.",
        ],
        data_required_for_feasibility=[
            "Building typology, envelope material, and orientation audit.",
            "Public-building retrofit priority list and financing eligibility.",
        ],
    ),
    InterventionDefinition(
        intervention_id="blue_green_corridors_lake_restoration",
        name="Blue-Green Corridors, Rain Gardens & Lake Buffer Restoration",
        category="Blue-green infrastructure",
        description=(
            "Restoring Bengaluru's lake buffers, rajakaluve green margins, and street-side "
            "bioswales/rain gardens to combine vegetative evapotranspiration with stormwater retention."
        ),
        primary_climate_risk="Combined urban heat retention and impervious-surface runoff stress",
        secondary_risks=["Low green/blue cooling capacity", "Urban micro-drainage pressure"],
        relevant_ward_indicators=[
            "water_fraction",
            "green_cooling_score",
            "heat_hazard_score",
            "built_up_fraction",
        ],
        suitability_conditions_summary=(
            "Strong candidate when (water fraction >= 1.5% AND heat hazard >= 50) OR "
            "(green cooling < 35 AND built-up between 40% and 85% with space for bioswales). "
            "Potential candidate when heat hazard >= 45."
        ),
        inappropriate_conditions_summary=(
            "Limited suitability for large lake/wetland restoration where water fraction is ~0% "
            "and built-up exceeds 85% (where only small-footprint street rain gardens may be feasible)."
        ),
        implementation_requirements=[
            "Watershed/drainage alignment study and sewage-diversion verification before lake restoration.",
            "Coordination across GBA, BWSSB, and lake-custodian agencies.",
        ],
        land_and_space_requirements="Requires verified drainage buffers, lake margins, or street-edge swale space.",
        infrastructure_dependencies=[
            "Sewage interception/treatment so restored water bodies remain clean and safe.",
            "Hydrological engineering design for stormwater inlets and overflows.",
        ],
        maintenance_requirements=[
            "Desilting, invasive weed management, and bioswale sediment clearing pre-monsoon.",
        ],
        indicative_complexity="high",
        indicative_time_horizon="long_term",
        potential_co_benefits=[
            "Localized evaporative cooling near water/vegetated buffers, groundwater recharge, and urban ecology.",
        ],
        potential_trade_offs=[
            "Stagnant or sewage-contaminated water creates vector-borne disease and odour hazards.",
            "High multi-agency governance complexity.",
        ],
        equity_considerations=[
            "Buffer restoration must avoid punitive displacement of vulnerable informal settlements without fair rehabilitation.",
        ],
        evidence_sources=[_SRC_IPCC_CH6, _SRC_UNHABITAT_2022, _SRC_BOWLER_2010],
        evidence_quality="moderate",
        important_limitations=[
            "This platform has NO hydrological flood-inundation model; rainfall totals and water fraction do not establish drainage feasibility.",
        ],
        data_required_for_feasibility=[
            "High-resolution drainage/rajakaluve network and topographic flow paths.",
            "Water quality and sewage-inflow diagnostics for nearby lakes.",
            "Encroachment and land-tenure survey of buffer zones.",
        ],
    ),
    InterventionDefinition(
        intervention_id="green_roofs_walls",
        name="Green Roofs & Vertical Greening (Targeted)",
        category="Urban greening",
        description=(
            "Extensive vegetated roofs and facade trellises on structurally capable public, "
            "commercial, or institutional buildings where ground-level planting space is severely constrained."
        ),
        primary_climate_risk="Elevated roof/facade surface heat in hyper-dense, tree-poor wards",
        secondary_risks=["Low ground-level green cover", "Stormwater runoff from roofs"],
        relevant_ward_indicators=[
            "built_up_fraction",
            "tree_cover_fraction",
            "heat_sensitivity_score",
            "heat_hazard_score",
        ],
        suitability_conditions_summary=(
            "Strong candidate only when built-up >= 75% AND tree cover < 15% AND heat sensitivity >= 65 "
            "(where ground-level greening is most constrained). Potential candidate when built-up >= 55% and tree cover < 25%."
        ),
        inappropriate_conditions_summary=(
            "Limited suitability where built-up < 55% or tree cover >= 25% — ground-level "
            "planting and cool roofs are typically lower-complexity alternatives."
        ),
        implementation_requirements=[
            "Structural engineering load assessment (saturated soil + vegetation weight).",
            "Waterproofing membrane upgrade and drought-tolerant native plant selection.",
        ],
        land_and_space_requirements="Uses existing flat roofs and facades; zero ground-level land required.",
        infrastructure_dependencies=[
            "Verified structural roof load capacity and drip-irrigation/greywater supply.",
        ],
        maintenance_requirements=[
            "Ongoing irrigation during Bengaluru's dry season, drainage unclogging, and plant upkeep.",
        ],
        indicative_complexity="high",
        indicative_time_horizon="medium_term",
        potential_co_benefits=[
            "Roof thermal insulation, stormwater retention, and urban pollinator habitat.",
        ],
        potential_trade_offs=[
            "Higher structural, waterproofing, and dry-season water demands than cool roofs.",
            "Not structurally feasible on lightweight metal/asbestos roofs.",
        ],
        equity_considerations=[
            "Best targeted at public/institutional buildings and new commercial developments rather than low-income housing.",
        ],
        evidence_sources=[_SRC_SANTAMOURIS_2014, _SRC_UNEP_HEAT, _SRC_IPCC_CH6],
        evidence_quality="moderate",
        important_limitations=[
            "Built-up fraction does NOT indicate roof load-bearing capacity or water availability.",
        ],
        data_required_for_feasibility=[
            "Structural load-bearing inspection of candidate roofs.",
            "Non-potable irrigation water availability during March–May dry season.",
        ],
    ),
    InterventionDefinition(
        intervention_id="shaded_transit_public_spaces",
        name="Shaded Transit Stops, Civic Plazas & Hydration Points",
        category="Public realm and mobility",
        description=(
            "Deploying ventilated shade shelters, reflective canopies, seating, and public "
            "drinking-water points at bus stops, metro approaches, markets, and civic plazas."
        ),
        primary_climate_risk="Acute daytime outdoor heat exposure for commuters and market workers",
        secondary_risks=["High population exposure", "Elevated daytime surface heat"],
        relevant_ward_indicators=[
            "population_exposure_score",
            "heat_hazard_score",
            "network_connectivity_score",
            "predicted_delta_lst_c",
        ],
        suitability_conditions_summary=(
            "Strong candidate when population exposure >= 60 AND heat hazard >= 50 AND "
            "street connectivity >= 50. Potential candidate when population exposure >= 40 and heat hazard >= 45."
        ),
        inappropriate_conditions_summary=(
            "Limited suitability as a priority in low-exposure (< 40) or very low-connectivity (< 30) wards."
        ),
        implementation_requirements=[
            "Mapping of high-ridership BMTC/metro stops, markets, and informal labour gathering points.",
            "Coordination with transit agencies and municipal water-supply units.",
        ],
        land_and_space_requirements="Small footprint at existing transit stops, junctions, and market squares.",
        infrastructure_dependencies=[
            "Potable water connection/refill logistics for drinking-water kiosks.",
            "Safe clearance from carriageway and pedestrian sightlines.",
        ],
        maintenance_requirements=[
            "Daily water-point sanitation and seasonal canopy/seating upkeep.",
        ],
        indicative_complexity="low_to_moderate",
        indicative_time_horizon="short_term",
        potential_co_benefits=[
            "Immediate heat relief for public-transit riders, street vendors, and delivery workers.",
            "Encourages public-transit ridership during hot months.",
        ],
        potential_trade_offs=[
            "Poorly ventilated metal shelters can trap heat if not designed with insulated/reflective roofs and airflow.",
        ],
        equity_considerations=[
            "Directly serves lower-income commuters and outdoor workers who have minimal control over midday schedules.",
        ],
        evidence_sources=[_SRC_NDMA_INDIA, _SRC_WHO_HEAT, _SRC_UNEP_HEAT],
        evidence_quality="moderate",
        important_limitations=[
            "Repository does not contain transit-ridership counts or exact bus-stop shelter inventories.",
        ],
        data_required_for_feasibility=[
            "Transit-stop shelter audit and ridership/footfall counts.",
            "Water-supply connection feasibility for public hydration stations.",
        ],
    ),
    InterventionDefinition(
        intervention_id="cool_pavements_targeted",
        name="Targeted Cool / Permeable Pavements (Open Paved Areas Only)",
        category="Built environment",
        description=(
            "Selective use of high-albedo or permeable paving on wide, open paved plazas, "
            "parking lots, or low-rise courtyards — avoiding narrow high-wall street canyons."
        ),
        primary_climate_risk="High daytime pavement surface temperature and heat storage",
        secondary_risks=["Impervious-surface heat retention", "Surface stormwater runoff (for permeable types)"],
        relevant_ward_indicators=[
            "built_up_fraction",
            "heat_sensitivity_score",
            "heat_hazard_score",
            "tree_cover_fraction",
        ],
        suitability_conditions_summary=(
            "Potential candidate ONLY (never automatically Strong without canyon/glare audit) when "
            "built-up >= 55% AND heat sensitivity >= 60 AND heat hazard >= 50. "
            "Limited suitability otherwise."
        ),
        inappropriate_conditions_summary=(
            "Inappropriate in narrow, high-traffic pedestrian street canyons where reflected "
            "shortwave radiation can worsen pedestrian thermal comfort (mean radiant temperature)."
        ),
        implementation_requirements=[
            "Street-canyon aspect-ratio (height-to-width) and pedestrian radiant-comfort assessment.",
            "Prefer permeable pavers over purely reflective coatings where drainage benefits are needed.",
        ],
        land_and_space_requirements="Applies to existing municipal paved plazas, parking lots, and select low-traffic lanes.",
        infrastructure_dependencies=[
            "Sub-base drainage permeability (for permeable paving) and resurfacing schedules.",
        ],
        maintenance_requirements=[
            "Periodic vacuuming/cleaning to prevent albedo darkening (tyre/dust wear) or pore clogging.",
        ],
        indicative_complexity="moderate",
        indicative_time_horizon="medium_term",
        potential_co_benefits=[
            "Lower pavement surface temperatures; permeable variants support localized stormwater infiltration.",
        ],
        potential_trade_offs=[
            "CRITICAL: Reflective pavements can increase pedestrian radiant heat load and glare in sunny street canyons.",
            "Rapid soiling on heavy-traffic roads degrades reflective performance.",
        ],
        equity_considerations=[
            "Must avoid increasing radiant heat stress on walking commuters or outdoor workers in unshaded corridors.",
        ],
        evidence_sources=[_SRC_SANTAMOURIS_2014, _SRC_UNEP_HEAT],
        evidence_quality="moderate",
        important_limitations=[
            "Always capped at 'Potential candidate' at ward screening scale because canyon geometry and pedestrian MRT are unmeasured.",
        ],
        data_required_for_feasibility=[
            "Street-canyon height-to-width (H/W) ratio and pedestrian exposure survey.",
            "Traffic load, glare, and sub-base soil permeability testing.",
        ],
    ),
)

INTERVENTION_BY_ID: dict[str, InterventionDefinition] = {
    item.intervention_id: item for item in INTERVENTION_LIBRARY
}


# ---------------------------------------------------------------------------
# Deterministic Ward-Level Suitability Rules
# ---------------------------------------------------------------------------


def _finite(val: float | None) -> float | None:
    if val is None:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _build_indicator_snapshot_from_ward(
    *,
    built_up_fraction: float | None,
    tree_cover_fraction: float | None,
    water_fraction: float | None,
    predicted_delta_lst_c: float | None,
    heat_hazard_score: float | None,
    population_exposure_score: float | None,
    heat_sensitivity_score: float | None,
    green_cooling_score: float | None,
    network_accessibility_score: float | None,
    network_connectivity_score: float | None,
    nearest_park_walk_m: float | None,
    nearest_hospital_walk_m: float | None,
    coverages: dict[str, tuple[float | None, CompletenessStatus | None]] | None = None,
) -> dict[str, SupportingIndicatorEvidence]:
    cov = coverages or {}

    def _mk(key: str, label: str, val: float | None, unit: str) -> SupportingIndicatorEvidence:
        c_frac, c_stat = cov.get(key, (None, None))
        return SupportingIndicatorEvidence(
            indicator_key=key,
            label=label,
            value=round(val, 4) if val is not None else None,
            unit=unit,
            valid_area_coverage_fraction=c_frac,
            completeness_status=c_stat,
        )

    return {
        "built_up_fraction": _mk("built_up_fraction", "Built-Up Surface Fraction", _finite(built_up_fraction), "fraction (0-1)"),
        "tree_cover_fraction": _mk("tree_cover_fraction", "Tree Canopy Fraction", _finite(tree_cover_fraction), "fraction (0-1)"),
        "water_fraction": _mk("water_fraction", "Water Surface Fraction", _finite(water_fraction), "fraction (0-1)"),
        "predicted_delta_lst_c": _mk("predicted_delta_lst_c", "Track B Daytime ΔLST", _finite(predicted_delta_lst_c), "°C anomaly"),
        "heat_hazard_score": _mk("heat_hazard_score", "CMIP6 Macro Heat Hazard", _finite(heat_hazard_score), "0-100 index"),
        "population_exposure_score": _mk("population_exposure_score", "Population Exposure (2020)", _finite(population_exposure_score), "0-100 index"),
        "heat_sensitivity_score": _mk("heat_sensitivity_score", "Surface Heat Sensitivity", _finite(heat_sensitivity_score), "0-100 index"),
        "green_cooling_score": _mk("green_cooling_score", "Green & Blue Cooling Capacity", _finite(green_cooling_score), "0-100 index"),
        "network_accessibility_score": _mk("network_accessibility_score", "Street & Amenity Accessibility", _finite(network_accessibility_score), "0-100 index"),
        "network_connectivity_score": _mk("network_connectivity_score", "Street Network Connectivity", _finite(network_connectivity_score), "0-100 index"),
        "nearest_park_walk_m": _mk("nearest_park_walk_m", "Nearest Park Walk Distance", _finite(nearest_park_walk_m), "metres"),
        "nearest_hospital_walk_m": _mk("nearest_hospital_walk_m", "Nearest Hospital Walk Distance", _finite(nearest_hospital_walk_m), "metres"),
    }


def _ramp(val: float, lo: float, hi: float) -> float:
    """Smooth piecewise-linear ramp from 0.0 (<= lo) to 1.0 (>= hi)."""
    if hi <= lo:
        return 0.0
    if val <= lo:
        return 0.0
    if val >= hi:
        return 1.0
    return (val - lo) / (hi - lo)


def _inv_ramp(val: float, lo: float, hi: float) -> float:
    """Inverse ramp: 1.0 (<= lo) down to 0.0 (>= hi)."""
    return 1.0 - _ramp(val, lo, hi)


def _compute_evidence_confidence(
    snap: dict[str, SupportingIndicatorEvidence],
    required_keys: list[str],
    optional_keys: list[str],
    *,
    is_small_ward: bool,
    ward_completeness: CompletenessStatus,
) -> tuple[EvidenceConfidence, str]:
    """Strictly separate ward-level evidence confidence from suitability and feasibility."""
    missing_req = [k for k in required_keys if k not in snap or snap[k].value is None]
    if missing_req:
        return (
            "low",
            f"Low confidence: missing required indicator(s) ({', '.join(missing_req)}).",
        )

    coverages: list[float] = []
    for k in required_keys:
        cov = snap[k].valid_area_coverage_fraction
        if cov is not None and math.isfinite(cov):
            coverages.append(cov)
    min_cov = min(coverages) if coverages else 1.0
    missing_opt = [k for k in optional_keys if k not in snap or snap[k].value is None]

    if min_cov < 0.60 or ward_completeness == "unavailable":
        return (
            "low",
            f"Low confidence: minimum valid-area coverage across required indicators is {min_cov * 100:.0f}%.",
        )

    caveats: list[str] = []
    if is_small_ward:
        caveats.append("ward area <1 H3 r8 cell (~0.74 km²)")
    if ward_completeness == "partial":
        caveats.append("partial ward H3 coverage")
    if min_cov < 0.90:
        caveats.append(f"min indicator coverage {min_cov * 100:.0f}%")
    if missing_opt:
        caveats.append(f"optional corroborator unavailable ({', '.join(missing_opt)})")

    if caveats:
        return (
            "moderate",
            f"Moderate confidence: all required indicators available, with caveat(s): {'; '.join(caveats)}.",
        )
    return (
        "high",
        "High confidence: all required indicators available with >=90% valid-area coverage and full ward completeness.",
    )


def evaluate_intervention_for_indicators(
    defn: InterventionDefinition,
    snap: dict[str, SupportingIndicatorEvidence],
    *,
    is_small_ward: bool = False,
    ward_completeness: CompletenessStatus = "complete",
) -> WardInterventionAssessment:
    """Stage 12.7 — Intervention-specific deterministic suitability scoring engine.

    Separates:
      1. Suitability score (0–100) & qualitative class from intervention-specific
         positive indicators and negative penalties (never double-counting API).
      2. Evidence confidence (high / moderate / low) from data completeness & coverage.
      3. Implementation feasibility (always `unverified_requires_site_audit`).

    Never coerces missing indicators to 0.0; missing required inputs yield
    `Insufficient data` with `suitability_score=None` and `evidence_confidence="low"`.
    """

    def val(k: str) -> float | None:
        return snap[k].value if k in snap else None

    built = val("built_up_fraction")
    tree = val("tree_cover_fraction")
    water = val("water_fraction")
    lst = val("predicted_delta_lst_c")
    haz = val("heat_hazard_score")
    exp = val("population_exposure_score")
    sens = val("heat_sensitivity_score")
    green = val("green_cooling_score")
    conn = val("network_connectivity_score")
    park_m = val("nearest_park_walk_m")
    hosp_m = val("nearest_hospital_walk_m")

    reasons_for: list[str] = []
    reasons_against: list[str] = []
    missing_info = list(defn.data_required_for_feasibility)
    factors: list[InterventionScoreFactor] = []
    iid = defn.intervention_id

    required_keys: list[str] = []
    optional_keys: list[str] = []
    pos_specs: list[tuple[str, float, float, str]] = []  # (key, weight, norm_0_1, rationale)
    penalties: list[tuple[str, float, str]] = []  # (key, penalty_pts_positive, rationale)
    strong_gate = True
    max_cap_category: SuitabilityCategory | None = None
    max_cap_score: float | None = None

    if iid == "cool_roofs":
        required_keys = ["built_up_fraction", "population_exposure_score", "heat_hazard_score"]
        optional_keys = ["predicted_delta_lst_c", "tree_cover_fraction"]
        if built is not None and exp is not None and haz is not None:
            pos_specs.append(("built_up_fraction", 0.45, _ramp(built, 0.30, 0.90), f"Built-up roof-stock proxy ({built * 100:.1f}%)."))
            if lst is not None:
                pos_specs.append(("predicted_delta_lst_c", 0.25, _ramp(lst, -0.5, 2.0), f"Daytime Track B surface anomaly ({lst:+.2f} °C)."))
            pos_specs.append(("population_exposure_score", 0.20, _ramp(exp, 35.0, 95.0), f"Population exposure ({exp:.1f}/100)."))
            pos_specs.append(("heat_hazard_score", 0.10, _ramp(haz, 40.0, 75.0), f"CMIP6 heat hazard ({haz:.1f}/100)."))
            if tree is not None and tree > 0.30:
                pen = round(15.0 * _ramp(tree, 0.30, 0.55), 1)
                if pen > 0:
                    penalties.append(("tree_cover_fraction", pen, f"Substantial existing canopy ({tree * 100:.1f}%) already provides shading."))
            strong_gate = built >= 0.55 and exp >= 50.0
            if built >= 0.55:
                reasons_for.append(f"High built-up fraction ({built * 100:.1f}%) with population exposure {exp:.1f}/100.")
            elif built >= 0.35:
                reasons_for.append(f"Moderate built-up fraction ({built * 100:.1f}%) supports targeted roof retrofits.")
            else:
                reasons_against.append(f"Low built-up surface share ({built * 100:.1f}%) limits ward-wide roof-coating reach.")
            if lst is not None and lst > 0.4:
                reasons_for.append(f"Elevated Track B daytime ΔLST ({lst:+.2f} °C) corroborates daytime roof/surface heating.")
            reasons_against.append("Built-up fraction does not confirm roof material, structural soundness, slope, or ownership.")

    elif iid == "urban_tree_planting":
        required_keys = ["tree_cover_fraction", "heat_sensitivity_score", "population_exposure_score", "heat_hazard_score"]
        optional_keys = ["built_up_fraction"]
        if tree is not None and sens is not None and exp is not None and haz is not None:
            pos_specs.append(("tree_cover_fraction", 0.45, _inv_ramp(tree, 0.03, 0.35), f"Existing tree canopy deficit ({tree * 100:.1f}% cover)."))
            pos_specs.append(("heat_sensitivity_score", 0.25, _ramp(sens, 35.0, 85.0), f"Surface heat sensitivity ({sens:.1f}/100)."))
            pos_specs.append(("population_exposure_score", 0.20, _ramp(exp, 35.0, 95.0), f"Population exposure ({exp:.1f}/100)."))
            pos_specs.append(("heat_hazard_score", 0.10, _ramp(haz, 40.0, 75.0), f"CMIP6 heat hazard ({haz:.1f}/100)."))
            if built is not None and built > 0.82:
                pen = round(14.0 * _ramp(built, 0.82, 0.96), 1)
                if pen > 0:
                    penalties.append(("built_up_fraction", pen, f"Hyper-dense built-up saturation ({built * 100:.1f}%) constrains ground-level planting space."))
            if tree >= 0.28:
                pen = round(25.0 * _ramp(tree, 0.28, 0.45), 1)
                if pen > 0:
                    penalties.append(("tree_cover_fraction", pen, f"Existing canopy ({tree * 100:.1f}%) favors preservation over new planting."))
            strong_gate = tree < 0.22 and exp >= 45.0
            if tree < 0.22:
                reasons_for.append(f"Low tree canopy ({tree * 100:.1f}%) with surface heat sensitivity {sens:.1f}/100 and exposure {exp:.1f}/100.")
            elif tree < 0.32:
                reasons_for.append(f"Moderate tree canopy ({tree * 100:.1f}%) leaves room for targeted shade planting.")
            else:
                reasons_against.append(f"Tree canopy is already relatively high ({tree * 100:.1f}%); canopy preservation takes priority over new planting.")
            reasons_against.append("Low tree cover does NOT imply available public planting land or underground utility clearance.")

    elif iid == "shaded_pedestrian_corridors":
        required_keys = ["network_connectivity_score", "tree_cover_fraction", "population_exposure_score", "heat_hazard_score"]
        if conn is not None and tree is not None and exp is not None and haz is not None:
            pos_specs.append(("network_connectivity_score", 0.40, _ramp(conn, 45.0, 95.0), f"Pedestrian street connectivity ({conn:.1f}/100)."))
            pos_specs.append(("tree_cover_fraction", 0.25, _inv_ramp(tree, 0.05, 0.35), f"Unshaded corridor proxy ({tree * 100:.1f}% tree cover)."))
            pos_specs.append(("population_exposure_score", 0.25, _ramp(exp, 40.0, 95.0), f"Population exposure ({exp:.1f}/100)."))
            pos_specs.append(("heat_hazard_score", 0.10, _ramp(haz, 40.0, 75.0), f"CMIP6 heat hazard ({haz:.1f}/100)."))
            if conn < 45.0:
                pen = round(20.0 * _inv_ramp(conn, 20.0, 45.0), 1)
                if pen > 0:
                    penalties.append(("network_connectivity_score", pen, f"Low street connectivity ({conn:.1f}/100) indicates basic footpath network gaps first."))
            if tree > 0.28:
                pen = round(15.0 * _ramp(tree, 0.28, 0.45), 1)
                if pen > 0:
                    penalties.append(("tree_cover_fraction", pen, f"Higher existing tree canopy ({tree * 100:.1f}%) reduces corridor shade deficit."))
            strong_gate = conn >= 52.0 and tree < 0.26
            if conn >= 52.0 and tree < 0.26:
                reasons_for.append(f"Connected street grid ({conn:.1f}/100) with limited canopy ({tree * 100:.1f}%) and high exposure ({exp:.1f}/100).")
            elif conn >= 40.0:
                reasons_for.append(f"Moderate street connectivity ({conn:.1f}/100) supports selective shade corridors.")
            else:
                reasons_against.append(f"Lower street connectivity ({conn:.1f}/100) limits continuous pedestrian corridor reach.")
            reasons_against.append("Street connectivity does not measure footpath width, encroachments, or actual pedestrian footfall.")

    elif iid == "community_cooling_centres_heat_preparedness":
        required_keys = ["population_exposure_score", "heat_hazard_score"]
        optional_keys = ["nearest_hospital_walk_m", "nearest_park_walk_m"]
        if exp is not None and haz is not None:
            pos_specs.append(("population_exposure_score", 0.35, _ramp(exp, 45.0, 98.0), f"Baseline population exposure ({exp:.1f}/100)."))
            if hosp_m is not None:
                pos_specs.append(("nearest_hospital_walk_m", 0.25, _ramp(hosp_m, 400.0, 2500.0), f"Walking distance to nearest hospital ({round(hosp_m)} m)."))
            if park_m is not None:
                pos_specs.append(("nearest_park_walk_m", 0.20, _ramp(park_m, 300.0, 1800.0), f"Walking distance to nearest park ({round(park_m)} m)."))
            pos_specs.append(("heat_hazard_score", 0.20, _ramp(haz, 45.0, 75.0), f"CMIP6 heat hazard ({haz:.1f}/100)."))
            if hosp_m is not None and park_m is not None and hosp_m < 650.0 and park_m < 450.0:
                penalties.append(("nearest_hospital_walk_m", 15.0, f"Close proximity to both hospital ({round(hosp_m)} m) and park ({round(park_m)} m) reduces relative refuge deficit."))
            strong_gate = exp >= 58.0 and (
                (hosp_m is not None and hosp_m >= 950.0)
                or (park_m is not None and park_m >= 750.0)
                or (sens is not None and sens >= 65.0)
            )
            if hosp_m is not None and hosp_m >= 950.0:
                reasons_for.append(f"Longer hospital walk distance ({round(hosp_m)} m) with exposure {exp:.1f}/100 strengthens local cooling-refuge need.")
            elif park_m is not None and park_m >= 750.0:
                reasons_for.append(f"Longer park walk distance ({round(park_m)} m) with exposure {exp:.1f}/100 indicates outdoor refuge gap.")
            elif exp >= 55.0:
                reasons_for.append(f"Elevated population exposure ({exp:.1f}/100) and heat hazard ({haz:.1f}/100) support seasonal preparedness.")
            else:
                reasons_against.append(f"Lower baseline exposure ({exp:.1f}/100) reduces priority for dedicated cooling centres.")
            reasons_against.append("Requires civic-building inventory, power reliability, and demographic vulnerability audit.")

    elif iid == "neighbourhood_parks_restoration":
        required_keys = ["green_cooling_score", "population_exposure_score", "heat_hazard_score"]
        optional_keys = ["nearest_park_walk_m", "built_up_fraction"]
        if green is not None and exp is not None and haz is not None:
            if park_m is not None:
                pos_specs.append(("nearest_park_walk_m", 0.40, _ramp(park_m, 350.0, 2000.0), f"Park access gap ({round(park_m)} m nearest walk)."))
            pos_specs.append(("green_cooling_score", 0.30, _inv_ramp(green, 10.0, 55.0), f"Low green cooling capacity ({green:.1f}/100)."))
            pos_specs.append(("population_exposure_score", 0.20, _ramp(exp, 40.0, 95.0), f"Population exposure ({exp:.1f}/100)."))
            pos_specs.append(("heat_hazard_score", 0.10, _ramp(haz, 40.0, 75.0), f"CMIP6 heat hazard ({haz:.1f}/100)."))
            if park_m is not None and park_m < 450.0 and green > 40.0:
                penalties.append(("green_cooling_score", 20.0, f"Existing park proximity ({round(park_m)} m) and green cooling ({green:.1f}/100) are already strong."))
            if built is not None and built > 0.85:
                pen = round(12.0 * _ramp(built, 0.85, 0.96), 1)
                if pen > 0:
                    penalties.append(("built_up_fraction", pen, f"Extreme built-up density ({built * 100:.1f}%) signals acute land scarcity for new parks."))
            strong_gate = ((park_m is not None and park_m >= 800.0) or green < 28.0) and exp >= 48.0
            if park_m is not None and park_m >= 800.0:
                reasons_for.append(f"Park walking distance ({round(park_m)} m) and green cooling ({green:.1f}/100) show a clear cool-refuge gap.")
            elif green < 30.0:
                reasons_for.append(f"Low green cooling capacity ({green:.1f}/100) with exposure {exp:.1f}/100 supports pocket-park restoration.")
            else:
                reasons_against.append(f"Moderate/high green cooling ({green:.1f}/100) shifts focus to maintaining existing parks.")
            reasons_against.append("No cadastral land-ownership dataset exists to confirm vacant public land for new parks.")

    elif iid == "passive_building_cooling":
        required_keys = ["heat_sensitivity_score", "built_up_fraction", "population_exposure_score", "heat_hazard_score"]
        if sens is not None and built is not None and exp is not None and haz is not None:
            pos_specs.append(("heat_sensitivity_score", 0.40, _ramp(sens, 40.0, 90.0), f"Surface heat sensitivity ({sens:.1f}/100)."))
            pos_specs.append(("built_up_fraction", 0.30, _ramp(built, 0.35, 0.90), f"Built-up density ({built * 100:.1f}%)."))
            pos_specs.append(("population_exposure_score", 0.20, _ramp(exp, 40.0, 95.0), f"Population exposure ({exp:.1f}/100)."))
            pos_specs.append(("heat_hazard_score", 0.10, _ramp(haz, 40.0, 75.0), f"CMIP6 heat hazard ({haz:.1f}/100)."))
            if built < 0.35:
                penalties.append(("built_up_fraction", 20.0, f"Low built-up share ({built * 100:.1f}%) limits building-retrofit scale."))
            strong_gate = built >= 0.55 and sens >= 58.0
            if strong_gate:
                reasons_for.append(f"Dense built fabric ({built * 100:.1f}%) with high surface heat sensitivity ({sens:.1f}/100).")
            else:
                reasons_against.append(f"Moderate/low built-up ({built * 100:.1f}%) or sensitivity ({sens:.1f}/100) reduces ward-wide retrofit urgency.")
            reasons_against.append("Building height, facade materials, and cross-ventilation geometry are not measured in current datasets.")

    elif iid == "blue_green_corridors_lake_restoration":
        required_keys = ["water_fraction", "built_up_fraction", "heat_sensitivity_score", "heat_hazard_score"]
        if water is not None and built is not None and sens is not None and haz is not None:
            pos_specs.append(("water_fraction", 0.50, _ramp(water, 0.005, 0.08), f"Mapped water-body presence ({water * 100:.2f}% water fraction)."))
            pos_specs.append(("built_up_fraction", 0.20, _inv_ramp(built, 0.55, 0.95), f"Non-saturated corridor space ({built * 100:.1f}% built-up)."))
            pos_specs.append(("heat_sensitivity_score", 0.15, _ramp(sens, 35.0, 85.0), f"Surface heat sensitivity ({sens:.1f}/100)."))
            pos_specs.append(("heat_hazard_score", 0.15, _ramp(haz, 40.0, 75.0), f"CMIP6 heat hazard ({haz:.1f}/100)."))
            if water < 0.005:
                penalties.append(("water_fraction", 28.0, f"Negligible mapped surface water ({water * 100:.2f}%) precludes lake/blue-corridor restoration as a primary measure."))
            strong_gate = water >= 0.015
            if water >= 0.015:
                reasons_for.append(f"Substantial mapped water presence ({water * 100:.2f}% fraction) supports lake-buffer and blue-green corridor restoration.")
            elif water >= 0.005:
                reasons_for.append(f"Minor surface water presence ({water * 100:.2f}%) may support localized drainage/bioswale links.")
            else:
                reasons_against.append(f"Minimal mapped water ({water * 100:.2f}%); high heat alone does not justify new water infrastructure without hydrological evidence.")
            reasons_against.append("No hydrological drainage or flood-inundation model is included; watershed audit is mandatory.")

    elif iid == "green_roofs_walls":
        required_keys = ["built_up_fraction", "tree_cover_fraction", "heat_sensitivity_score"]
        if built is not None and tree is not None and sens is not None:
            pos_specs.append(("built_up_fraction", 0.45, _ramp(built, 0.60, 0.95), f"Hyper-dense built-up saturation ({built * 100:.1f}%)."))
            pos_specs.append(("tree_cover_fraction", 0.35, _inv_ramp(tree, 0.02, 0.20), f"Severe ground-level canopy deficit ({tree * 100:.1f}% tree cover)."))
            pos_specs.append(("heat_sensitivity_score", 0.20, _ramp(sens, 50.0, 90.0), f"Surface heat sensitivity ({sens:.1f}/100)."))
            if built < 0.65:
                penalties.append(("built_up_fraction", 20.0, f"Built-up share ({built * 100:.1f}%) favors simpler ground-level greening or cool roofs over structural green roofs."))
            if tree >= 0.20:
                penalties.append(("tree_cover_fraction", 15.0, f"Existing canopy ({tree * 100:.1f}%) reduces need for high-cost vertical/roof greening."))
            strong_gate = built >= 0.78 and tree < 0.12
            if strong_gate:
                reasons_for.append(f"Hyper-dense ward ({built * 100:.1f}% built-up, {tree * 100:.1f}% trees) where roof/wall greening complements constrained ground space.")
            else:
                reasons_against.append(f"Built-up ({built * 100:.1f}%) / canopy ({tree * 100:.1f}%) profile favors simpler cool roofs or ground-level greening.")
            reasons_against.append("Requires structural load-bearing verification and dry-season irrigation; unsuitable for lightweight roofs.")

    elif iid == "shaded_transit_public_spaces":
        required_keys = ["network_connectivity_score", "population_exposure_score", "heat_hazard_score"]
        optional_keys = ["predicted_delta_lst_c", "tree_cover_fraction"]
        if conn is not None and exp is not None and haz is not None:
            pos_specs.append(("network_connectivity_score", 0.35, _ramp(conn, 45.0, 95.0), f"Street connectivity ({conn:.1f}/100)."))
            pos_specs.append(("population_exposure_score", 0.35, _ramp(exp, 45.0, 95.0), f"Population exposure ({exp:.1f}/100)."))
            pos_specs.append(("heat_hazard_score", 0.15, _ramp(haz, 40.0, 75.0), f"CMIP6 heat hazard ({haz:.1f}/100)."))
            if lst is not None:
                pos_specs.append(("predicted_delta_lst_c", 0.15, _ramp(lst, -0.5, 3.0), f"Daytime Track B ΔLST ({lst:+.2f} °C)."))
            if conn < 40.0:
                penalties.append(("network_connectivity_score", 20.0, f"Low street connectivity ({conn:.1f}/100) limits transit-node concentration."))
            if tree is not None and tree > 0.32:
                penalties.append(("tree_cover_fraction", 12.0, f"Higher existing canopy ({tree * 100:.1f}%) already shades many public spaces."))
            strong_gate = conn >= 55.0 and exp >= 60.0
            if strong_gate:
                reasons_for.append(f"High connectivity ({conn:.1f}/100) and exposure ({exp:.1f}/100) indicate strong commuter-shelter demand.")
            else:
                reasons_against.append(f"Connectivity ({conn:.1f}/100) or exposure ({exp:.1f}/100) indicates targeted rather than ward-wide transit shelters.")
            reasons_against.append("Actual bus/metro ridership volumes and existing shelter inventories are not measured here.")

    elif iid == "cool_pavements_targeted":
        required_keys = ["built_up_fraction", "heat_sensitivity_score", "heat_hazard_score"]
        optional_keys = ["predicted_delta_lst_c"]
        max_cap_category = "Potential candidate"
        max_cap_score = 64.0
        if built is not None and sens is not None and haz is not None:
            pos_specs.append(("built_up_fraction", 0.35, _ramp(built, 0.45, 0.90), f"Impervious/built-up context ({built * 100:.1f}%)."))
            if lst is not None:
                pos_specs.append(("predicted_delta_lst_c", 0.35, _ramp(lst, 0.0, 3.5), f"Daytime Track B surface anomaly ({lst:+.2f} °C)."))
            pos_specs.append(("heat_sensitivity_score", 0.30, _ramp(sens, 45.0, 90.0), f"Surface heat sensitivity ({sens:.1f}/100)."))
            penalties.append(("built_up_fraction", 8.0, "Reflective pavement canyon-glare and pedestrian radiant-heat trade-off (capped at Potential)."))
            if built >= 0.55 and sens >= 55.0:
                reasons_for.append(f"High impervious/built-up share ({built * 100:.1f}%) and sensitivity ({sens:.1f}/100) warrant selective open-plaza screening.")
            else:
                reasons_against.append(f"Lower impervious share ({built * 100:.1f}%) or sensitivity ({sens:.1f}/100) makes pavement resurfacing low priority.")
            reasons_against.append("Capped at 'Potential candidate': reflective pavements can increase pedestrian radiant heat in narrow street canyons; canyon audit mandatory.")

    confidence, conf_rationale = _compute_evidence_confidence(
        snap,
        required_keys,
        optional_keys,
        is_small_ward=is_small_ward,
        ward_completeness=ward_completeness,
    )

    missing_req = [k for k in required_keys if k not in snap or snap[k].value is None]
    if missing_req or not pos_specs:
        cat: SuitabilityCategory = "Insufficient data"
        score: float | None = None
        reasons_against.insert(
            0,
            f"Required ward indicator(s) unavailable ({', '.join(missing_req)}); missing data is never coerced to zero.",
        )
    else:
        total_w = sum(w for _, w, _, _ in pos_specs)
        raw_pos = 0.0
        for key, w, norm_val, rat in pos_specs:
            eff_w = w / total_w if total_w > 0 else 0.0
            contrib = round(100.0 * eff_w * norm_val, 1)
            raw_pos += contrib
            ind = snap.get(key)
            factors.append(
                InterventionScoreFactor(
                    indicator_key=key,
                    label=ind.label if ind else key,
                    value=ind.value if ind else None,
                    unit=ind.unit if ind else "",
                    weight=round(eff_w, 3),
                    direction="positive",
                    contribution=contrib,
                    rationale=rat,
                )
            )
        total_pen = 0.0
        for key, pen_pts, rat in penalties:
            total_pen += pen_pts
            ind = snap.get(key)
            factors.append(
                InterventionScoreFactor(
                    indicator_key=key,
                    label=ind.label if ind else key,
                    value=ind.value if ind else None,
                    unit=ind.unit if ind else "",
                    weight=0.0,
                    direction="negative_penalty",
                    contribution=-round(pen_pts, 1),
                    rationale=rat,
                )
            )
        score = round(max(0.0, min(100.0, raw_pos - total_pen)), 1)
        if max_cap_score is not None:
            score = min(score, max_cap_score)

        if score >= 68.0 and strong_gate:
            cat = "Strong candidate"
        elif score >= 45.0:
            cat = "Potential candidate"
        else:
            cat = "Limited suitability"

        if max_cap_category == "Potential candidate" and cat == "Strong candidate":
            cat = "Potential candidate"

    if is_small_ward:
        reasons_against.append(
            "Small-ward caveat: ward area is smaller than one H3 r8 cell (~0.74 km²), so indicators are spatially smoothed."
        )
    if ward_completeness == "partial":
        reasons_against.append(
            "Partial ward coverage: one or more underlying H3 cells have incomplete coverage; verify locally before acting."
        )

    supporting = [snap[k] for k in defn.relevant_ward_indicators if k in snap]

    return WardInterventionAssessment(
        intervention_id=defn.intervention_id,
        name=defn.name,
        category=defn.category,
        suitability_category=cat,
        suitability_score=score,
        evidence_quality=defn.evidence_quality,
        evidence_confidence=confidence,
        evidence_confidence_rationale=conf_rationale,
        indicative_time_horizon=defn.indicative_time_horizon,
        indicative_complexity=defn.indicative_complexity,
        problem_addressed=defn.primary_climate_risk,
        supporting_indicators=supporting,
        scoring_breakdown=factors,
        reasons_for_suitability=reasons_for,
        reasons_against_suitability=reasons_against,
        missing_information=missing_info,
        implementation_considerations={
            "implementation_requirements": defn.implementation_requirements,
            "land_and_space_requirements": defn.land_and_space_requirements,
            "infrastructure_dependencies": defn.infrastructure_dependencies,
            "maintenance_requirements": defn.maintenance_requirements,
            "potential_co_benefits": defn.potential_co_benefits,
            "potential_trade_offs": defn.potential_trade_offs,
            "equity_considerations": defn.equity_considerations,
            "indicative_horizon_note": defn.indicative_horizon_note,
        },
        evidence_sources=defn.evidence_sources,
    )


# ---------------------------------------------------------------------------
# Public Service Entrypoints
# ---------------------------------------------------------------------------


def list_interventions(
    *,
    category: str | None = None,
    time_horizon: str | None = None,
) -> InterventionsListResponse:
    items = list(INTERVENTION_LIBRARY)
    if category:
        norm_cat = category.strip().lower()
        items = [i for i in items if i.category.lower() == norm_cat]
    if time_horizon:
        norm_h = time_horizon.strip().lower()
        items = [i for i in items if i.indicative_time_horizon.lower() == norm_h]
    categories = sorted({i.category for i in INTERVENTION_LIBRARY})
    return InterventionsListResponse(
        total_interventions=len(items),
        categories=categories,
        interventions=items,
    )


def get_intervention_definition(intervention_id: str) -> InterventionDefinition:
    norm = intervention_id.strip().lower()
    if norm not in INTERVENTION_BY_ID:
        raise KeyError(f"Unknown intervention_id: {intervention_id}")
    return INTERVENTION_BY_ID[norm]


def get_ward_interventions(
    ward_uid: str,
    *,
    year: int = 2050,
    scenario: str = "ssp245",
    model: str | None = None,
    month: int = 4,
) -> WardInterventionsResponse:
    started = time.perf_counter()
    norm_uid = ward_uid.strip().lower()
    norm_scen = _validate_ssp(scenario)
    norm_mod = (model or "").strip() or None

    ward_detail = get_urban_ward_detail(
        norm_uid, year=year, scenario=norm_scen, model=norm_mod, month=month
    )
    ap_detail = get_adaptation_priority_ward_detail(
        norm_uid, year=year, scenario=norm_scen, model=norm_mod, month=month
    )

    w = ward_detail.ward
    m = ward_detail.metrics
    covs: dict[str, tuple[float | None, CompletenessStatus | None]] = {
        "built_up_fraction": (
            m.track_b_lst.built_up_fraction.valid_area_coverage_fraction if m.track_b_lst.built_up_fraction else None,
            m.track_b_lst.built_up_fraction.completeness_status if m.track_b_lst.built_up_fraction else None,
        ),
        "tree_cover_fraction": (
            m.track_b_lst.tree_cover_fraction.valid_area_coverage_fraction if m.track_b_lst.tree_cover_fraction else None,
            m.track_b_lst.tree_cover_fraction.completeness_status if m.track_b_lst.tree_cover_fraction else None,
        ),
        "water_fraction": (
            m.track_b_lst.water_fraction.valid_area_coverage_fraction if m.track_b_lst.water_fraction else None,
            m.track_b_lst.water_fraction.completeness_status if m.track_b_lst.water_fraction else None,
        ),
        "predicted_delta_lst_c": (
            m.track_b_lst.predicted_delta_lst_c.valid_area_coverage_fraction,
            m.track_b_lst.predicted_delta_lst_c.completeness_status,
        ),
        "heat_hazard_score": (
            m.vulnerability.heat_hazard.valid_area_coverage_fraction,
            m.vulnerability.heat_hazard.completeness_status,
        ),
        "population_exposure_score": (
            m.vulnerability.population_exposure.valid_area_coverage_fraction,
            m.vulnerability.population_exposure.completeness_status,
        ),
        "heat_sensitivity_score": (
            m.vulnerability.heat_sensitivity.valid_area_coverage_fraction,
            m.vulnerability.heat_sensitivity.completeness_status,
        ),
        "green_cooling_score": (
            m.vulnerability.green_cooling.valid_area_coverage_fraction,
            m.vulnerability.green_cooling.completeness_status,
        ),
        "network_accessibility_score": (
            m.accessibility.network_accessibility_score.valid_area_coverage_fraction,
            m.accessibility.network_accessibility_score.completeness_status,
        ),
        "network_connectivity_score": (
            m.accessibility.network_connectivity_score.valid_area_coverage_fraction,
            m.accessibility.network_connectivity_score.completeness_status,
        ),
        "nearest_park_walk_m": (
            m.accessibility.nearest_park_walk_m.valid_area_coverage_fraction,
            m.accessibility.nearest_park_walk_m.completeness_status,
        ),
        "nearest_hospital_walk_m": (
            m.accessibility.nearest_hospital_walk_m.valid_area_coverage_fraction,
            m.accessibility.nearest_hospital_walk_m.completeness_status,
        ),
    }

    snap = _build_indicator_snapshot_from_ward(
        built_up_fraction=m.track_b_lst.built_up_fraction.value if m.track_b_lst.built_up_fraction else None,
        tree_cover_fraction=m.track_b_lst.tree_cover_fraction.value if m.track_b_lst.tree_cover_fraction else None,
        water_fraction=m.track_b_lst.water_fraction.value if m.track_b_lst.water_fraction else None,
        predicted_delta_lst_c=m.track_b_lst.predicted_delta_lst_c.value,
        heat_hazard_score=m.vulnerability.heat_hazard.value,
        population_exposure_score=m.vulnerability.population_exposure.value,
        heat_sensitivity_score=m.vulnerability.heat_sensitivity.value,
        green_cooling_score=m.vulnerability.green_cooling.value,
        network_accessibility_score=m.accessibility.network_accessibility_score.value,
        network_connectivity_score=m.accessibility.network_connectivity_score.value,
        nearest_park_walk_m=m.accessibility.nearest_park_walk_m.value,
        nearest_hospital_walk_m=m.accessibility.nearest_hospital_walk_m.value,
        coverages=covs,
    )

    assessments = [
        evaluate_intervention_for_indicators(
            defn,
            snap,
            is_small_ward=w.is_small_ward_sub_h3_r8,
            ward_completeness=ap_detail.data_completeness,
        )
        for defn in INTERVENTION_LIBRARY
    ]
    assessments.sort(
        key=lambda a: (
            SUITABILITY_SORT_ORDER[a.suitability_category],
            -(a.suitability_score if a.suitability_score is not None else -1.0),
            a.intervention_id,
        )
    )

    # Populate concise lower_rank_explanation for non-top interventions so users & Advisor see why
    if assessments:
        top = assessments[0]
        for idx, item in enumerate(assessments):
            if idx == 0:
                continue
            neg = next(
                (f for f in item.scoring_breakdown if f.direction == "negative_penalty"),
                None,
            )
            if item.suitability_category == "Insufficient data":
                expl = "Ranked lower because required ward indicators are unavailable."
            elif neg is not None:
                expl = (
                    f"Ranked below {top.name} ({top.suitability_score}/100) due to lower indicator alignment "
                    f"({item.suitability_score}/100) and penalty: {neg.rationale}"
                )
            else:
                expl = (
                    f"Ranked below {top.name} ({top.suitability_score}/100) due to weaker indicator alignment "
                    f"({item.suitability_score}/100) for this ward's land-cover and exposure profile."
                )
            assessments[idx] = item.model_copy(update={"lower_rank_explanation": expl})

    counts = {
        "Strong candidate": 0,
        "Potential candidate": 0,
        "Limited suitability": 0,
        "Insufficient data": 0,
    }
    for a in assessments:
        counts[a.suitability_category] += 1

    return WardInterventionsResponse(
        gba_ward_uid=w.gba_ward_uid,
        ward_name=w.ward_name,
        corporation=w.corporation,
        ward_area_km2=w.ward_area_km2,
        intersecting_h3_cell_count=w.intersecting_h3_cell_count,
        is_small_ward_sub_h3_r8=w.is_small_ward_sub_h3_r8,
        underlying_resolution_warning=ward_detail.underlying_resolution_warning,
        scenario=ap_detail.scenario,
        resolved_ssp=ap_detail.resolved_ssp,
        ssp_label=ap_detail.ssp_label,
        model=ap_detail.model,
        year=ap_detail.year,
        month=month,
        ward_data_completeness=ap_detail.data_completeness,
        adaptation_priority_context={
            "priority_score": ap_detail.priority_score,
            "priority_category": ap_detail.priority_category,
            "baseline_rank": ap_detail.baseline_rank,
            "eligible_ward_count": ap_detail.eligible_ward_count,
            "dominant_driver": ap_detail.dominant_driver,
            "ranking_robustness": ap_detail.ranking_robustness,
            "note": "Contextual Stage 7 priority only; NOT used directly as intervention suitability.",
        },
        suitability_counts=counts,
        interventions=assessments,
        generation_time_ms=round((time.perf_counter() - started) * 1000.0, 2),
    )


def get_ward_intervention_rationale(
    ward_uid: str,
    intervention_id: str,
    *,
    year: int = 2050,
    scenario: str = "ssp245",
    model: str | None = None,
    month: int = 4,
) -> WardInterventionRationaleResponse:
    started = time.perf_counter()
    defn = get_intervention_definition(intervention_id)
    ward_resp = get_ward_interventions(
        ward_uid, year=year, scenario=scenario, model=model, month=month
    )
    assessment = next(
        a for a in ward_resp.interventions if a.intervention_id == defn.intervention_id
    )
    return WardInterventionRationaleResponse(
        gba_ward_uid=ward_resp.gba_ward_uid,
        ward_name=ward_resp.ward_name,
        corporation=ward_resp.corporation,
        scenario=ward_resp.scenario,
        year=ward_resp.year,
        month=ward_resp.month,
        is_small_ward_sub_h3_r8=ward_resp.is_small_ward_sub_h3_r8,
        underlying_resolution_warning=ward_resp.underlying_resolution_warning,
        definition=defn,
        assessment=assessment,
        generation_time_ms=round((time.perf_counter() - started) * 1000.0, 2),
    )


@lru_cache(maxsize=16)
def _cached_ward_landcover_and_access_lookup() -> dict[str, dict[str, float | None]]:
    """Pre-aggregate static land-cover & walk-distance indicators once for fast 369-ward comparisons."""
    from app.services.urban_ward_aggregation import list_urban_wards

    all_wards = list_urban_wards()
    lookup: dict[str, dict[str, float | None]] = {}
    for ward_meta in all_wards.wards:
        uid = ward_meta.gba_ward_uid
        d = get_urban_ward_detail(uid, year=2050, scenario="ssp245", model=None, month=4)
        m = d.metrics
        lookup[uid] = {
            "built_up_fraction": m.track_b_lst.built_up_fraction.value if m.track_b_lst.built_up_fraction else None,
            "tree_cover_fraction": m.track_b_lst.tree_cover_fraction.value if m.track_b_lst.tree_cover_fraction else None,
            "water_fraction": m.track_b_lst.water_fraction.value if m.track_b_lst.water_fraction else None,
            "network_connectivity_score": m.accessibility.network_connectivity_score.value,
            "nearest_park_walk_m": m.accessibility.nearest_park_walk_m.value,
            "nearest_hospital_walk_m": m.accessibility.nearest_hospital_walk_m.value,
        }
    return lookup


def compare_intervention_across_wards(
    intervention_id: str,
    *,
    year: int = 2050,
    scenario: str = "ssp245",
    model: str | None = None,
    month: int = 4,
    corporation: str | None = None,
    ward_uids: list[str] | None = None,
) -> CrossWardInterventionComparisonResponse:
    started = time.perf_counter()
    defn = get_intervention_definition(intervention_id)
    norm_scen = _validate_ssp(scenario)
    norm_mod = (model or "").strip() or None

    ap_wards = get_adaptation_priority_wards(
        year=year, scenario=norm_scen, model=norm_mod, month=month, corporation=corporation
    )
    grid_scores = get_urban_ward_grid_scores(
        year=year, scenario=norm_scen, model=norm_mod, month=month, corporation=corporation
    )
    grid_by_uid = {w.gba_ward_uid: w for w in grid_scores.wards}
    static_lookup = _cached_ward_landcover_and_access_lookup()

    uid_filter = {u.strip().lower() for u in ward_uids if u.strip()} if ward_uids else None
    counts = {
        "Strong candidate": 0,
        "Potential candidate": 0,
        "Limited suitability": 0,
        "Insufficient data": 0,
    }
    rows: list[CrossWardInterventionItem] = []

    for ap_w in ap_wards.wards:
        uid = ap_w.gba_ward_uid
        if uid_filter is not None and uid not in uid_filter:
            continue
        gw = grid_by_uid.get(uid)
        st = static_lookup.get(uid) or {}
        snap = _build_indicator_snapshot_from_ward(
            built_up_fraction=st.get("built_up_fraction"),
            tree_cover_fraction=st.get("tree_cover_fraction"),
            water_fraction=st.get("water_fraction"),
            predicted_delta_lst_c=gw.predicted_delta_lst_c if gw else ap_w.track_b_delta_lst_diagnostic,
            heat_hazard_score=ap_w.heat_hazard_score,
            population_exposure_score=ap_w.population_exposure_score,
            heat_sensitivity_score=ap_w.heat_sensitivity_score,
            green_cooling_score=ap_w.green_cooling_score,
            network_accessibility_score=ap_w.network_accessibility_score,
            network_connectivity_score=st.get("network_connectivity_score"),
            nearest_park_walk_m=st.get("nearest_park_walk_m"),
            nearest_hospital_walk_m=st.get("nearest_hospital_walk_m"),
        )
        assessment = evaluate_intervention_for_indicators(
            defn,
            snap,
            is_small_ward=ap_w.is_small_ward_sub_h3_r8,
            ward_completeness=ap_w.data_completeness,
        )
        counts[assessment.suitability_category] += 1
        primary_reason = (
            assessment.reasons_for_suitability[0]
            if assessment.reasons_for_suitability
            else (assessment.reasons_against_suitability[0] if assessment.reasons_against_suitability else "See rationale.")
        )
        rows.append(
            CrossWardInterventionItem(
                gba_ward_uid=uid,
                ward_name=ap_w.ward_name,
                corporation=ap_w.corporation,
                is_small_ward_sub_h3_r8=ap_w.is_small_ward_sub_h3_r8,
                ward_data_completeness=ap_w.data_completeness,
                suitability_category=assessment.suitability_category,
                suitability_score=assessment.suitability_score,
                evidence_confidence=assessment.evidence_confidence,
                primary_reason=primary_reason,
                priority_category_context=ap_w.priority_category,
            )
        )

    rows.sort(
        key=lambda r: (
            SUITABILITY_SORT_ORDER[r.suitability_category],
            -(r.suitability_score if r.suitability_score is not None else -1.0),
            r.ward_name,
        )
    )

    return CrossWardInterventionComparisonResponse(
        intervention_id=defn.intervention_id,
        intervention_name=defn.name,
        category=defn.category,
        scenario=ap_wards.scenario,
        resolved_ssp=ap_wards.resolved_ssp,
        year=ap_wards.year,
        month=month,
        corporation_filter=corporation,
        ward_count=len(rows),
        suitability_counts=counts,
        wards=rows,
        generation_time_ms=round((time.perf_counter() - started) * 1000.0, 2),
    )
