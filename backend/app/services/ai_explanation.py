import json
import os
from typing import Literal
import urllib.error
import urllib.request

from app.models.schemas import (
    AdvisorAdaptationConsideration,
    AdvisorCitation,
    AdvisorEvidenceItem,
    AdvisorGroundedAnalysis,
    ExplanationRequest,
    ExplanationResponse,
    KnowledgeChunk,
)
from app.services.advisor_evidence import AdvisorStructuredEvidence
from app.services.llm_client import generate_structured_json, is_llm_configured


def explain_climate_impact(payload: ExplanationRequest) -> ExplanationResponse:
    template_response = template_explanation(payload)

    if not is_llm_configured():
        return template_response

    try:
        return llm_explanation(payload, fallback=template_response)
    except Exception:
        return template_response


def template_explanation(payload: ExplanationRequest) -> ExplanationResponse:
    evidence = payload.evidence_package or {}
    component_indices = evidence.get("component_indices", {})
    thermal_score = component_score(component_indices, "thermal_stress")
    habitability_score = component_score(component_indices, "future_habitability")
    cell_phrase = ""

    if payload.selected_grid_cell:
        cell_phrase = (
            f" The selected grid cell {payload.selected_grid_cell.grid_cell_id} "
            f"has a normalized {payload.selected_grid_cell.layer_type.replace('_', ' ')} "
            f"score of {payload.selected_grid_cell.normalized_score}/100."
        )
    interaction_phrase = ""

    if payload.interaction_summary:
        interaction_phrase = (
            f" System interaction modeling gives a composite risk score of "
            f"{payload.interaction_summary.composite_risk_score}/100. "
            f"The dominant chain is: "
            f"{payload.interaction_summary.dominant_interaction_chain}"
        )
    rag_phrase = ""

    if payload.retrieved_knowledge:
        titles = ", ".join(chunk.title for chunk in payload.retrieved_knowledge[:2])
        rag_phrase = f" Research context retrieved for this answer includes: {titles}."

    heat_phrase = risk_phrase(payload.heat_risk, "heat")
    flood_phrase = risk_phrase(payload.flood_risk, "flood")
    comfort_phrase = comfort_phrase_for(payload.outdoor_comfort)
    h3_summary_phrase = urban_h3_summary_phrase(evidence.get("urban_h3_evidence"))
    h3_commute_phrase = urban_h3_commute_phrase(evidence.get("urban_h3_evidence"))

    return ExplanationResponse(
        human_summary=(
            f"{payload.location} is evaluated within {payload.region} as a "
            f"{payload.climate_region_type.replace('_', ' ')} climate region for "
            f"{payload.year}, +{payload.warming_level:.1f}C, {payload.season.lower()} "
            f"{payload.time_of_day.lower()} conditions. Livability is "
            f"{payload.livability_score}/100, with {payload.heat_risk.lower()} heat risk, "
            f"{payload.flood_risk.lower()} flood risk, and "
            f"{payload.outdoor_comfort.lower()} outdoor comfort. "
            f"The main driver is {payload.dominant_risk_driver}.{cell_phrase}"
            f"{component_phrase(thermal_score, habitability_score)}"
            f"{h3_summary_phrase}"
            f"{interaction_phrase}"
            f"{rag_phrase}"
        ),
        commute_impact=(
            f"Commutes are most sensitive to {payload.dominant_risk_driver}; "
            f"{heat_phrase} and {flood_phrase} shape waiting, walking, and transfer comfort. "
            f"{interaction_commute_phrase(payload)}"
            f"{h3_commute_phrase}"
        ),
        outdoor_activity_impact=(
            f"Outdoor activity should be planned around {payload.time_of_day.lower()} "
            f"conditions because {comfort_phrase}. "
            f"{interaction_outdoor_phrase(payload)}"
        ),
        nighttime_recovery=nighttime_recovery_for(payload),
        vulnerable_groups_note=(
            "Older adults, children, outdoor workers, and people with heat or respiratory "
            "sensitivity should get priority access to shade, cooling, and lower-exposure routes. "
            "This advice is grounded only in backend-computed metrics, not generated estimates."
        ),
        confidence_note=confidence_note_for(payload),
        explanation_source="template",
    )


def llm_explanation(
    payload: ExplanationRequest,
    *,
    fallback: ExplanationResponse | None = None,
) -> ExplanationResponse:
    parsed, provider_source = generate_structured_json(
        system_instruction=(
            "You are the scientific climate-decision synthesizer for Future Cities AI. "
            "You explain computed climate, environmental, population, street-network, and "
            "H3 neighborhood vulnerability evidence. "
            "STRICT RULES: "
            "1. Never invent, interpolate, or alter any numerical values. Use ONLY the exact "
            "numbers, H3 cell IDs, percentages, distances, and scores supplied in the input JSON. "
            "2. When urban_h3_evidence is present, explicitly cite the focal H3 cell ID "
            "(h3_cell_id), its composite thermal vulnerability score, its 10m ESA WorldCover "
            "green/built-up fractions, its WorldPop 2020 baseline population density, its "
            "OSM geodesic hospital/park distances, and any comparison neighborhood H3 cells. "
            "3. Explicitly mention key scientific caveats (e.g., H3 is an analytical join grid "
            "and does not increase WorldClim 2.5-arc-minute native resolution; rainfall alone "
            "is not a flood map). "
            "4. Incorporate retrieved RAG research/policy sources (such as BCARP 2023, IISc, "
            "IPCC, WHO) where relevant. "
            "Return ONLY valid JSON with keys: human_summary, commute_impact, "
            "outdoor_activity_impact, nighttime_recovery, vulnerable_groups_note, "
            "confidence_note."
        ),
        user_prompt=json.dumps(payload.model_dump(), default=str),
        temperature=0.2,
        max_output_tokens=750,
    )

    fb = fallback or template_explanation(payload)
    return ExplanationResponse(
        human_summary=str(parsed.get("human_summary") or fb.human_summary),
        commute_impact=str(parsed.get("commute_impact") or fb.commute_impact),
        outdoor_activity_impact=str(
            parsed.get("outdoor_activity_impact") or fb.outdoor_activity_impact
        ),
        nighttime_recovery=str(
            parsed.get("nighttime_recovery") or fb.nighttime_recovery
        ),
        vulnerable_groups_note=str(
            parsed.get("vulnerable_groups_note") or fb.vulnerable_groups_note
        ),
        confidence_note=str(parsed.get("confidence_note") or fb.confidence_note),
        explanation_source=provider_source,
    )


def component_score(
    component_indices: object,
    name: str,
) -> int | None:
    if not isinstance(component_indices, dict):
        return None

    component = component_indices.get(name)
    if not isinstance(component, dict):
        return None

    score = component.get("score")
    return int(score) if isinstance(score, (int, float)) else None


def component_phrase(
    thermal_score: int | None,
    habitability_score: int | None,
) -> str:
    parts = []

    if thermal_score is not None:
        parts.append(f"thermal stress component {thermal_score}/100")
    if habitability_score is not None:
        parts.append(f"future habitability component {habitability_score}/100")

    if not parts:
        return ""

    return " Component evidence includes " + " and ".join(parts) + "."


def extract_response_text(response_body: dict[str, object]) -> str:
    output_text = response_body.get("output_text")

    if isinstance(output_text, str):
        return output_text

    for item in response_body.get("output", []):
        if not isinstance(item, dict):
            continue

        for content in item.get("content", []):
            if isinstance(content, dict) and isinstance(content.get("text"), str):
                return content["text"]

    raise ValueError("LLM response did not include text output")


def risk_phrase(label: str, risk_type: str) -> str:
    normalized = label.lower()

    if normalized == "high":
        return f"{risk_type} exposure is a major constraint"
    if normalized == "elevated":
        return f"{risk_type} exposure is meaningfully elevated"
    if normalized == "moderate":
        return f"{risk_type} exposure is present but manageable"

    return f"{risk_type} exposure is comparatively low"


def comfort_phrase_for(label: str) -> str:
    normalized = label.lower()

    if normalized == "high":
        return "outdoor comfort remains relatively supportive"
    if normalized == "moderate":
        return "outdoor comfort is usable but time-sensitive"

    return "outdoor comfort is constrained and needs cooling support"


def nighttime_recovery_for(payload: ExplanationRequest) -> str:
    if payload.time_of_day.lower() == "night" or payload.heat_risk.lower() == "high":
        return (
            "Nighttime recovery may weaken because retained urban heat can keep "
            "streets and homes warmer after sunset."
        )

    return (
        "Nighttime recovery remains possible, but shaded streets and cooler indoor "
        "refuge still matter during warmer periods."
    )


def confidence_note_for(payload: ExplanationRequest) -> str:
    interaction_note = (
        " Interaction-aware text uses deterministic urban-system coupling rules."
        if payload.interaction_summary
        else ""
    )

    if payload.selected_grid_cell:
        return (
            f"Confidence is {payload.selected_grid_cell.confidence_level.lower()} "
            f"for the selected grid cell because the explanation uses computed scores "
            f"and {payload.selected_grid_cell.fallback_source_used}."
            f"{rag_confidence_phrase(payload)}"
            f"{interaction_note}"
        )

    return (
        "Confidence is medium because the explanation uses deterministic backend "
        "scores and regional assumptions, without a selected grid-cell inspection."
        f"{urban_h3_confidence_phrase(payload.evidence_package)}"
        f"{rag_confidence_phrase(payload)}"
        f"{interaction_note}"
    )


def urban_h3_summary_phrase(h3_evidence: object) -> str:
    if not isinstance(h3_evidence, dict):
        return ""

    focal = h3_evidence.get("focal_cell")
    city_dist = h3_evidence.get("city_distribution_summary")
    if not isinstance(focal, dict):
        return ""

    cell_id = focal.get("h3_cell_id")
    composite = focal.get("composite_heat_vulnerability") or {}
    comp_score = composite.get("score") if isinstance(composite, dict) else None
    comp_label = composite.get("label") if isinstance(composite, dict) else None
    raw = focal.get("raw_measurements") or {}
    green_pct = None
    built_pct = None
    if isinstance(raw, dict):
        g_val = raw.get("green_cover_fraction")
        b_val = raw.get("built_up_fraction")
        if isinstance(g_val, (int, float)):
            green_pct = round(float(g_val) * 100)
        if isinstance(b_val, (int, float)):
            built_pct = round(float(b_val) * 100)

    parts = [f"Bengaluru H3 pilot cell {cell_id}"]
    if isinstance(comp_score, (int, float)):
        parts.append(
            f"has composite thermal vulnerability {comp_score:.1f}/100 ({comp_label})"
        )
    if green_pct is not None and built_pct is not None:
        parts.append(
            f"with {built_pct}% built-up and {green_pct}% green cover (10m ESA WorldCover)"
        )
    if isinstance(city_dist, dict) and isinstance(city_dist.get("mean_composite_score"), (int, float)):
        parts.append(
            f"compared with the Bengaluru city-wide H3 mean of {city_dist['mean_composite_score']:.1f}/100"
        )

    return " " + ", ".join(parts) + "."


def urban_h3_commute_phrase(h3_evidence: object) -> str:
    if not isinstance(h3_evidence, dict):
        return ""

    focal = h3_evidence.get("focal_cell")
    if not isinstance(focal, dict):
        return ""

    raw = focal.get("raw_measurements") or {}
    if not isinstance(raw, dict):
        return ""

    hosp = raw.get("nearest_hospital_distance_m")
    park = raw.get("nearest_park_distance_m")
    method = raw.get("distance_method") or "geodesic"
    details = []
    if isinstance(hosp, (int, float)):
        details.append(f"nearest hospital {hosp:.0f}m ({method})")
    if isinstance(park, (int, float)):
        details.append(f"nearest park {park:.0f}m ({method})")
    if not details:
        return ""

    return f" Focal H3 cell accessibility: {', '.join(details)}."


def urban_h3_confidence_phrase(evidence_package: dict[str, object] | None) -> str:
    if not isinstance(evidence_package, dict):
        return ""

    h3_evidence = evidence_package.get("urban_h3_evidence")
    if not isinstance(h3_evidence, dict):
        return ""

    caveats = h3_evidence.get("uncertainty_and_caveats")
    if isinstance(caveats, list) and caveats:
        return f" H3 pilot note: {caveats[0]}"
    return ""


def rag_confidence_phrase(payload: ExplanationRequest) -> str:
    if not payload.retrieved_knowledge:
        return ""

    if payload.rag_grounding_summary:
        return f" {payload.rag_grounding_summary}"

    return " Local RAG evidence was retrieved for qualitative grounding."


def interaction_commute_phrase(payload: ExplanationRequest) -> str:
    if not payload.interaction_summary:
        return ""

    pressure = payload.interaction_summary.infrastructure_pressure

    if pressure >= 70:
        return "Infrastructure pressure is high, so delays and access strain may compound during extremes."
    if pressure >= 45:
        return "Infrastructure pressure is elevated enough to affect reliability during peak exposure."

    return "Infrastructure pressure remains comparatively buffered in this scenario."


def interaction_outdoor_phrase(payload: ExplanationRequest) -> str:
    if not payload.interaction_summary:
        return ""

    resilience = payload.interaction_summary.resilience_score

    if resilience >= 60:
        return "Urban resilience factors are still buffering some exposure."
    if resilience >= 38:
        return "Some resilience remains, but compounding risks are reducing comfort margins."

    return "Compounding risks leave limited resilience for sustained outdoor activity."


# ---------------------------------------------------------------------------
# Milestone 4 (Phase 3) — Grounded Evidence-First Advisor Synthesis
# ---------------------------------------------------------------------------

GROUNDED_ADVISOR_SYSTEM_PROMPT = (
    "You are the scientific urban climate intelligence advisor for Future Cities AI "
    "(Bengaluru pilot). You synthesize ONLY the supplied structured_evidence and "
    "retrieved_knowledge to answer the user's question accurately and honestly.\n"
    "STRICT SCIENTIFIC GUARDRAILS:\n"
    "1. Track B predicted ΔLST is a daytime Landsat scene-relative surface-temperature "
    "anomaly (~10:30 AM local solar time, referenced to the Bengaluru terrestrial median). "
    "NEVER describe ΔLST as absolute surface temperature or 2m air temperature.\n"
    "2. Open-Meteo weather and CAMS air quality are gridded live atmospheric model estimates "
    "(~1-11 km weather, ~10-40 km AQ), NOT direct in-situ ground sensors at an H3 cell.\n"
    "3. CMIP6 projections are 20-year regional climate scenarios (~4.5 km native resolution), "
    "NOT deterministic forecasts and NOT future urban surface-temperature predictions. "
    "H3 r8 joins do NOT create independent 800m climate information.\n"
    "4. SHAP / feature importances and land-cover or morphology patterns indicate model "
    "associations, NOT validated causal mechanisms. Current 2D morphology does not establish "
    "causality.\n"
    "5. WorldPop population density is a Track B model input (log1p-transformed), but this "
    "alone does NOT establish population heat exposure or health impact.\n"
    "6. For adaptation interventions (tree canopy, cool roofs, shading, permeable/blue-green "
    "surfaces), distinguish evidence-backed findings from unquantified plausible mechanisms. "
    "NEVER invent numerical cooling reductions (e.g. '-2.5°C').\n"
    "7. NEVER invent numbers, citations, ward population headcounts, or multi-cell "
    "neighbourhood averages when evidence is missing or marked unavailable. Explicitly "
    "state what is unavailable.\n"
    "8. When `ward_evidence` is present, metrics are exact area-weighted aggregates of "
    "underlying H3 resolution-8 analytical data (~0.74 km² cells), NOT independent sub-ward "
    "measurements. If `is_small_ward_sub_h3_r8` is true, explicitly mention the small-ward "
    "resolution caveat. Corporation comparisons use direct area-weighted H3-to-corporation "
    "aggregates and empirical intra-corporation ranks/percentiles.\n"
    "9. When `ward_evidence.adaptation_priority` is present, clearly distinguish the equal-weight "
    "baseline Adaptation Priority Index (API = 0.25H + 0.25E + 0.25S + 0.25A), predefined "
    "alternative weighting scenarios, 5,000-run Dirichlet Monte Carlo ranking stability, and "
    "4-SSP climate-scenario sensitivity. NEVER invent scores/rankings or present sensitivity "
    "analysis as proof of objective correctness or optimal municipal funding.\n"
    "10. When `ward_evidence.intervention_intelligence` is present, reference exact "
    "`intervention_id` values and supplied institutional evidence sources. Clearly distinguish "
    "empirical/observed data, model-derived indicators, deterministic suitability screening, "
    "published external evidence, and AI-generated interpretation. NEVER equate suitability "
    "with cooling effectiveness (°C), implementation readiness, or confirmed municipal approval, "
    "and NEVER invent costs, timelines, or land availability.\n"
    "Return ONLY valid JSON with keys: direct_answer (string), key_findings (list of strings), "
    "adaptation_considerations (list of objects with keys: intervention, rationale, "
    "evidence_basis, caveat), limitations_and_gaps (list of strings), "
    "missing_information (list of strings), suggested_next_investigations (list of strings), "
    "confidence_level ('high'|'medium'|'low'), confidence_rationale (string)."
)


def _compact_evidence_for_llm(evidence: AdvisorStructuredEvidence) -> dict[str, object]:
    """Build a compact, noise-free JSON context for LLM reasoning."""
    surface = evidence.surface_heat_model
    live = evidence.live_atmospheric
    clim = evidence.climate_projection
    urban = evidence.urban_context

    payload: dict[str, object] = {
        "spatial_scope": {
            "input_mode": evidence.spatial_scope.input_mode,
            "h3_cell_id": evidence.spatial_scope.resolved_h3_cell_id,
            "h3_resolution": evidence.spatial_scope.resolved_h3_resolution,
            "resolved_ward_uid": evidence.spatial_scope.resolved_ward_uid,
            "resolved_ward_name": evidence.spatial_scope.resolved_ward_name,
            "resolved_corporation": evidence.spatial_scope.resolved_corporation,
            "requested_neighbourhood": evidence.spatial_scope.requested_neighbourhood,
            "requested_aggregation": evidence.spatial_scope.requested_aggregation,
            "spatial_aggregation_status": evidence.spatial_scope.spatial_aggregation_status,
            "spatial_aggregation_note": evidence.spatial_scope.spatial_aggregation_note,
        },
        "modelled_surface_heat": {
            "evidence_type": surface.evidence_type,
            "availability": surface.availability,
            "status": surface.status,
            "predicted_delta_lst_c": surface.predicted_delta_lst_c,
            "unit": surface.unit,
            "model_version": surface.model_version,
            "dominant_land_cover": surface.dominant_land_cover,
            "reference_definition": surface.reference_definition,
            "unavailable_reason": surface.unavailable_reason,
        },
        "gridded_live_atmospheric": {
            "evidence_type": live.evidence_type,
            "is_direct_observation": live.is_direct_observation,
            "availability": live.availability,
            "temperature_2m_c": live.temperature_2m_c,
            "apparent_temperature_c": live.apparent_temperature_c,
            "relative_humidity_pct": live.relative_humidity_pct,
            "us_aqi": live.us_aqi,
            "european_aqi": live.european_aqi,
            "pm2_5_ug_m3": live.pm2_5_ug_m3,
            "weather_observation_time_utc": live.weather_observation_time_utc,
            "retrieved_at_utc": live.retrieved_at_utc,
            "unavailable_reason": live.unavailable_reason,
        },
        "projected_cmip6_climate": {
            "evidence_type": clim.evidence_type,
            "availability": clim.availability,
            "primary": clim.primary.model_dump(exclude_none=True),
            "comparison": clim.comparison.model_dump(exclude_none=True) if clim.comparison else None,
            "scenario_delta": clim.scenario_delta,
        },
        "urban_context": {
            "evidence_type": urban.evidence_type,
            "availability": urban.availability,
            "land_cover_fractions": urban.land_cover_fractions,
            "population_density_per_km2": urban.population_density_per_km2,
            "terrain": urban.terrain,
            "descriptive_morphology_excluded_from_ml": urban.descriptive_morphology,
            "unavailable_reason": urban.unavailable_reason,
        },
        "unavailable_sections": evidence.unavailable_sections,
    }
    if evidence.ward_evidence is not None:
        we = evidence.ward_evidence
        payload["ward_evidence"] = {
            "gba_ward_uid": we.gba_ward_uid,
            "ward_name": we.ward_name,
            "corporation": we.corporation,
            "ward_no_in_corp": we.ward_no_in_corp,
            "ward_area_km2": we.ward_area_km2,
            "intersecting_h3_cell_count": we.intersecting_h3_cell_count,
            "is_small_ward_sub_h3_r8": we.is_small_ward_sub_h3_r8,
            "underlying_resolution_warning": we.underlying_resolution_warning,
            "metrics": we.metrics,
            "partial_metrics": we.partial_metrics,
            "unavailable_metrics": we.unavailable_metrics,
            "corporation_comparison": (
                we.corporation_comparison.model_dump(exclude_none=True)
                if we.corporation_comparison is not None
                else None
            ),
            "adaptation_priority": we.adaptation_priority,
            "intervention_intelligence": we.intervention_intelligence,
            "comparison_ward": we.comparison_ward,
        }
    return payload


def _ward_metric_val(
    metrics: dict[str, object],
    section: str,
    key: str,
) -> tuple[float | None, float | None, str | None, int, int]:
    """Extract (value, valid_area_coverage_fraction, completeness_status, contributing, missing)."""
    sec = metrics.get(section)
    if not isinstance(sec, dict):
        return None, None, None, 0, 0
    item = sec.get(key)
    if not isinstance(item, dict):
        return None, None, None, 0, 0
    val = item.get("value")
    cov = item.get("valid_area_coverage_fraction")
    status = item.get("completeness_status")
    contrib = int(item.get("contributing_cell_count") or 0)
    missing = int(item.get("missing_cell_count") or 0)
    return (
        float(val) if isinstance(val, (int, float)) else None,
        float(cov) if isinstance(cov, (int, float)) else None,
        str(status) if isinstance(status, str) else None,
        contrib,
        missing,
    )


def _build_ward_evidence_items(evidence: AdvisorStructuredEvidence) -> list[AdvisorEvidenceItem]:
    we = evidence.ward_evidence
    assert we is not None
    items: list[AdvisorEvidenceItem] = []

    lst_val, lst_cov, lst_stat, lst_c, lst_m = _ward_metric_val(
        we.metrics, "track_b_lst", "predicted_delta_lst_c"
    )
    items.append(
        AdvisorEvidenceItem(
            category="modelled",
            label=f"Ward Track B Daytime ΔLST ({we.ward_name})",
            value=(
                f"{lst_val:+.2f} °C (coverage {round((lst_cov or 0) * 100)}%, "
                f"{lst_c} valid / {lst_m} missing H3 cells)"
                if lst_val is not None
                else "Unavailable"
            ),
            unit="°C (anomaly vs. Bengaluru terrestrial median)",
            source="Frozen Track B Static Model (track_b_static_v1) via GBA Ward Crosswalk",
            spatial_resolution=f"GBA ward ({we.ward_area_km2:.2f} km²) area-weighted over {we.intersecting_h3_cell_count} H3 r8 cells",
            temporal_coverage="2021-2025 pre-monsoon daytime (~10:30 AM LST)",
            availability=(
                "available" if lst_stat == "complete" else ("partial" if lst_val is not None else "unavailable")
            ),
        )
    )

    comp_val, comp_cov, comp_stat, _, _ = _ward_metric_val(
        we.metrics, "vulnerability", "composite_vulnerability"
    )
    haz_val, _, _, _, _ = _ward_metric_val(we.metrics, "vulnerability", "heat_hazard")
    sens_val, _, _, _, _ = _ward_metric_val(we.metrics, "vulnerability", "heat_sensitivity")
    green_val, _, _, _, _ = _ward_metric_val(we.metrics, "vulnerability", "green_cooling")
    pop_exp_val, _, _, _, _ = _ward_metric_val(we.metrics, "vulnerability", "population_exposure")
    vuln_parts = []
    if comp_val is not None:
        vuln_parts.append(f"Composite {comp_val:.1f}/100")
    if haz_val is not None:
        vuln_parts.append(f"CMIP6 Hazard {haz_val:.1f}")
    if sens_val is not None:
        vuln_parts.append(f"Surface Sensitivity {sens_val:.1f}")
    if green_val is not None:
        vuln_parts.append(f"Green Cooling {green_val:.1f}")
    if pop_exp_val is not None:
        vuln_parts.append(f"Pop Exposure {pop_exp_val:.1f}")
    items.append(
        AdvisorEvidenceItem(
            category="modelled",
            label="Ward Thermal Vulnerability Indices",
            value=(
                f"{', '.join(vuln_parts)} (coverage {round((comp_cov or 0) * 100)}%)"
                if vuln_parts
                else "Unavailable"
            ),
            unit="0-100 index",
            source="Bengaluru H3 r8 Vulnerability Pipeline (area-weighted ward aggregate)",
            spatial_resolution=f"GBA ward ({we.intersecting_h3_cell_count} H3 r8 cells)",
            temporal_coverage="Scenario-linked hazard + 2020-2021 static baseline",
            availability=(
                "available" if comp_stat == "complete" else ("partial" if comp_val is not None else "unavailable")
            ),
        )
    )

    acc_val, acc_cov, acc_stat, acc_c, acc_m = _ward_metric_val(
        we.metrics, "accessibility", "network_accessibility_score"
    )
    park_val, _, _, _, _ = _ward_metric_val(we.metrics, "accessibility", "nearest_park_walk_m")
    hosp_val, _, _, _, _ = _ward_metric_val(we.metrics, "accessibility", "nearest_hospital_walk_m")
    acc_parts = []
    if acc_val is not None:
        acc_parts.append(f"Score {acc_val:.1f}/100")
    if park_val is not None:
        acc_parts.append(f"Park {round(park_val)} m")
    if hosp_val is not None:
        acc_parts.append(f"Hospital {round(hosp_val)} m")
    items.append(
        AdvisorEvidenceItem(
            category="urban_context",
            label="Ward Street & Amenity Accessibility",
            value=(
                f"{', '.join(acc_parts)} (coverage {round((acc_cov or 0) * 100)}%, {acc_c} valid / {acc_m} missing H3 cells)"
                if acc_parts
                else "Unavailable"
            ),
            unit="0-100 / walking metres",
            source="Offline OSM Walking-Network Accessibility Asset (area-weighted)",
            spatial_resolution=f"GBA ward ({we.intersecting_h3_cell_count} H3 r8 cells)",
            temporal_coverage="2026 OSM street & amenity snapshot",
            availability=(
                "available" if acc_stat == "complete" else ("partial" if acc_val is not None else "unavailable")
            ),
        )
    )

    if we.adaptation_priority is not None:
        ap = we.adaptation_priority
        ap_score = ap.get("priority_score")
        ap_cat = ap.get("priority_category")
        ap_rank = ap.get("baseline_rank")
        ap_elig = ap.get("eligible_ward_count")
        mc = ap.get("monte_carlo") or {}
        mc_bit = (
            f"; Monte Carlo median rank {mc.get('median_rank')} "
            f"(P10–P90: {mc.get('p10_rank')}–{mc.get('p90_rank')}, "
            f"top-20 freq {round(float(mc.get('top20_frequency') or 0) * 100)}%)"
            if mc.get("median_rank") is not None
            else ""
        )
        items.append(
            AdvisorEvidenceItem(
                category="modelled",
                label="Adaptation Priority Index (API — 4-Dimension Baseline)",
                value=(
                    f"{float(ap_score):.1f}/100 ({ap_cat}, rank {ap_rank}/{ap_elig}; "
                    f"dominant: {ap.get('dominant_driver') or 'N/A'}{mc_bit})"
                    if isinstance(ap_score, (int, float))
                    else "Unavailable"
                ),
                unit="0-100 decision-support index",
                source="GBA Adaptation Prioritisation Engine (0.25H + 0.25E + 0.25S + 0.25A; excludes composite vulnerability)",
                spatial_resolution=f"GBA ward ({we.intersecting_h3_cell_count} H3 r8 cells)",
                temporal_coverage="Active CMIP6 scenario + 2020-2026 static baselines",
                availability=(
                    "available"
                    if ap.get("data_completeness") == "complete"
                    else ("partial" if isinstance(ap_score, (int, float)) else "unavailable")
                ),
            )
        )

    if we.intervention_intelligence is not None:
        ii = we.intervention_intelligence
        counts = ii.get("suitability_counts") or {}
        strong_names = [
            f"{a['name']} ({a['intervention_id']})"
            for a in (ii.get("interventions") or [])
            if a.get("suitability_category") == "Strong candidate"
        ]
        ii_val = (
            f"{counts.get('Strong candidate', 0)} strong, "
            f"{counts.get('Potential candidate', 0)} potential, "
            f"{counts.get('Limited suitability', 0)} limited, "
            f"{counts.get('Insufficient data', 0)} insufficient"
            + (f" — Strong: {', '.join(strong_names[:3])}" if strong_names else "")
        )
        items.append(
            AdvisorEvidenceItem(
                category="deterministic_screening",
                label="Stage 8 Intervention Suitability Screening",
                value=ii_val,
                unit="qualitative screening category",
                source=f"GBA Intervention Intelligence Engine ({ii.get('library_version', 'gba_interventions_v1.0')})",
                spatial_resolution=f"GBA ward ({we.intersecting_h3_cell_count} H3 r8 cells)",
                temporal_coverage="Active CMIP6 scenario + 2020-2026 static baselines",
                availability=(
                    "available"
                    if ii.get("ward_data_completeness") == "complete"
                    else "partial"
                ),
            )
        )

    if we.corporation_comparison is not None:
        cc = we.corporation_comparison
        cc_parts = []
        cv_cmp = cc.comparisons.get("composite_vulnerability")
        if cv_cmp and cv_cmp.ward_value is not None and cv_cmp.corporation_aggregate is not None:
            rank_str = (
                f", rank {cv_cmp.rank_in_corporation}/{cv_cmp.valid_wards_in_corporation}"
                if cv_cmp.rank_in_corporation is not None
                else ""
            )
            cc_parts.append(
                f"Composite {cv_cmp.ward_value:.1f} vs {cc.corporation} {cv_cmp.corporation_aggregate:.1f} "
                f"({cv_cmp.delta_vs_corporation:+.1f}{rank_str})"
            )
        lst_cmp = cc.comparisons.get("predicted_delta_lst_c")
        if lst_cmp and lst_cmp.ward_value is not None and lst_cmp.corporation_aggregate is not None:
            cc_parts.append(
                f"ΔLST {lst_cmp.ward_value:+.2f} vs {cc.corporation} {lst_cmp.corporation_aggregate:+.2f} °C"
            )
        items.append(
            AdvisorEvidenceItem(
                category="urban_context",
                label=f"{cc.corporation} Corporation Benchmark (Direct Area-Weighted)",
                value="; ".join(cc_parts) if cc_parts else "Unavailable",
                unit="index / °C / empirical rank",
                source=f"GBA {cc.corporation} Corporation ({cc.corporation_ward_count} wards, {cc.corporation_area_km2:.1f} km²)",
                spatial_resolution="Direct H3-to-corporation area-weighted aggregate",
                temporal_coverage="Active scenario + 2021-2025 static baseline",
                availability="available" if cc_parts else "unavailable",
            )
        )

    # Append shared live atmospheric, CMIP6 primary/comparison, and urban land-cover context
    base_items = _build_cell_evidence_items(evidence)
    for item in base_items:
        if item.label != "Track B Daytime Surface ΔLST":
            items.append(item)
    return items


def _build_evidence_items(evidence: AdvisorStructuredEvidence) -> list[AdvisorEvidenceItem]:
    if evidence.ward_evidence is not None:
        return _build_ward_evidence_items(evidence)
    return _build_cell_evidence_items(evidence)


def _build_cell_evidence_items(evidence: AdvisorStructuredEvidence) -> list[AdvisorEvidenceItem]:
    items: list[AdvisorEvidenceItem] = []
    s = evidence.surface_heat_model
    items.append(
        AdvisorEvidenceItem(
            category="modelled",
            label="Track B Daytime Surface ΔLST",
            value=(
                f"{s.predicted_delta_lst_c:+.2f} °C (scene-relative to Bengaluru terrestrial median)"
                if s.availability == "available" and s.predicted_delta_lst_c is not None
                else f"Unavailable ({s.status})"
            ),
            unit=s.unit,
            source=f"{s.source} ({s.model_version or 'track_b_static_v1'})",
            spatial_resolution=s.spatial_resolution,
            temporal_coverage=s.temporal_coverage,
            availability=s.availability,
        )
    )

    live = evidence.live_atmospheric
    if live.availability != "unavailable":
        parts = []
        if live.temperature_2m_c is not None:
            parts.append(f"2m air {live.temperature_2m_c:.1f} °C")
        if live.us_aqi is not None:
            parts.append(f"US AQI {round(live.us_aqi)}")
        if live.european_aqi is not None:
            parts.append(f"EU AQI {round(live.european_aqi)}")
        if live.pm2_5_ug_m3 is not None:
            parts.append(f"PM2.5 {live.pm2_5_ug_m3:.1f} µg/m³")
        live_val = ", ".join(parts) if parts else "Partial gridded reading"
    else:
        live_val = f"Unavailable ({live.unavailable_reason or 'offline'})"
    items.append(
        AdvisorEvidenceItem(
            category="gridded_live_estimate",
            label="Current Weather & Air Quality (Gridded)",
            value=live_val,
            unit="°C / AQI / µg/m³",
            source=", ".join(live.providers) if live.providers else "Open-Meteo Weather & CAMS AQ",
            spatial_resolution=live.spatial_resolution,
            temporal_coverage=live.weather_observation_time_utc or live.retrieved_at_utc,
            availability=live.availability,
        )
    )

    prim = evidence.climate_projection.primary
    if prim.availability != "unavailable" and prim.tmax_c is not None:
        spread = (
            f" (3-GCM range {prim.tmax_ensemble_min_c:.1f}–{prim.tmax_ensemble_max_c:.1f} °C)"
            if prim.is_ensemble
            and prim.tmax_ensemble_min_c is not None
            and prim.tmax_ensemble_max_c is not None
            else ""
        )
        clim_val = (
            f"{prim.ssp_label} {prim.resolved_period} M{prim.month}: "
            f"Tmax {prim.tmax_c:.1f} °C{spread}, "
            f"Tmin {prim.tmin_c:.1f} °C, Precip {prim.prec_mm:.0f} mm"
            if prim.tmin_c is not None and prim.prec_mm is not None
            else f"{prim.ssp_label} {prim.resolved_period} M{prim.month}: Tmax {prim.tmax_c:.1f} °C{spread}"
        )
    else:
        clim_val = f"Unavailable ({prim.unavailable_reason or 'not available'})"
    items.append(
        AdvisorEvidenceItem(
            category="projected",
            label="CMIP6 Macro-Climate Projection (Primary)",
            value=clim_val,
            unit="°C / mm/month",
            source=f"{prim.source} ({prim.model or 'ensemble_median'})",
            spatial_resolution=prim.native_spatial_resolution,
            temporal_coverage=f"{prim.resolved_period or prim.requested_year} (Month {prim.month})",
            availability=prim.availability,
        )
    )

    comp = evidence.climate_projection.comparison
    if comp is not None:
        comp_val = (
            f"{comp.ssp_label} {comp.resolved_period} M{comp.month}: Tmax {comp.tmax_c:.1f} °C"
            + (
                f" (ΔTmax {evidence.climate_projection.scenario_delta['delta_tmax_c']:+.2f} °C vs primary)"
                if evidence.climate_projection.scenario_delta
                and evidence.climate_projection.scenario_delta.get("delta_tmax_c") is not None
                else ""
            )
            if comp.availability != "unavailable" and comp.tmax_c is not None
            else f"Unavailable ({comp.unavailable_reason or 'not available'})"
        )
        items.append(
            AdvisorEvidenceItem(
                category="projected",
                label="CMIP6 Macro-Climate Projection (Comparison)",
                value=comp_val,
                unit="°C / mm/month",
                source=f"{comp.source} ({comp.model or 'ensemble_median'})",
                spatial_resolution=comp.native_spatial_resolution,
                temporal_coverage=f"{comp.resolved_period or comp.requested_year} (Month {comp.month})",
                availability=comp.availability,
            )
        )

    u = evidence.urban_context
    if u.availability != "unavailable":
        tree = u.land_cover_fractions.get("tree_cover_fraction")
        built = u.land_cover_fractions.get("built_up_fraction")
        u_parts = []
        if built is not None:
            u_parts.append(f"Built-up {built * 100:.1f}%")
        if tree is not None:
            u_parts.append(f"Tree cover {tree * 100:.1f}%")
        if u.population_density_per_km2 is not None:
            u_parts.append(f"WorldPop 2020 {u.population_density_per_km2:.0f}/km²")
        urban_val = ", ".join(u_parts) if u_parts else "Partial static context"
    else:
        urban_val = f"Unavailable ({u.unavailable_reason or 'not in store'})"
    items.append(
        AdvisorEvidenceItem(
            category="urban_context",
            label="Land Cover, Population & Terrain Context",
            value=urban_val,
            unit="fraction / people/km² / m",
            source="ESA WorldCover 2021 (10m), WorldPop 2020 (~100m), Copernicus GLO-30 (~30m)",
            spatial_resolution="H3 r8 (~0.74 km²) zonal aggregation",
            temporal_coverage="2020–2021 baseline (morphology: 2026 descriptive only)",
            availability=u.availability,
        )
    )
    return items


def _build_citations(
    evidence: AdvisorStructuredEvidence,
    retrieved_knowledge: list[KnowledgeChunk],
) -> list[AdvisorCitation]:
    citations: list[AdvisorCitation] = [
        AdvisorCitation(
            title="Bengaluru Frozen Track B Static ΔLST Model (Landsat 8/9 C2 L2)",
            publisher="Future Cities AI / USGS Landsat Collection 2",
            year="2021-2025",
            source_type="structured_evidence",
        ),
        AdvisorCitation(
            title="WorldClim v2.1 CMIP6 Downscaled Future Climate (3-GCM Subset)",
            publisher="WorldClim / CMIP6",
            year="2021-2100",
            source_type="structured_evidence",
        ),
    ]
    if evidence.ward_evidence is not None:
        citations.insert(
            0,
            AdvisorCitation(
                title="Greater Bengaluru Authority (GBA) 369-Ward Delimitation & H3 r8 Crosswalk",
                publisher="Government of Karnataka UDD Gazette / OpenCity & BharAtlas",
                year="2025",
                source_type="structured_evidence",
            ),
        )
        # Attach clickable published evidence sources from Stage 8 Intervention Intelligence
        ii = evidence.ward_evidence.intervention_intelligence
        if isinstance(ii, dict):
            seen_urls: set[str] = set()
            for assess in (ii.get("interventions") or [])[:5]:
                if assess.get("suitability_category") not in ("Strong candidate", "Potential candidate"):
                    continue
                for src in assess.get("evidence_sources") or []:
                    url = src.get("url_or_doi")
                    title = src.get("title")
                    if title and url and url not in seen_urls and len(seen_urls) < 5:
                        seen_urls.add(url)
                        citations.append(
                            AdvisorCitation(
                                title=str(title),
                                publisher=str(src.get("publisher_or_authors") or "Published Evidence"),
                                year=src.get("publication_year"),
                                url=str(url),
                                source_type="retrieved_knowledge",
                            )
                        )
    if evidence.live_atmospheric.availability != "unavailable":
        citations.append(
            AdvisorCitation(
                title="Open-Meteo Weather & Copernicus CAMS Air Quality",
                publisher="Open-Meteo / CAMS",
                year="Live",
                source_type="structured_evidence",
            )
        )
    seen_titles = {c.title for c in citations}
    for chunk in retrieved_knowledge[:4]:
        if chunk.title not in seen_titles:
            seen_titles.add(chunk.title)
            citations.append(
                AdvisorCitation(
                    title=chunk.title,
                    publisher=chunk.publisher or chunk.source.publisher,
                    year=chunk.publication_year or chunk.source.year,
                    url=chunk.source_url or chunk.source.url,
                    source_type="retrieved_knowledge",
                )
            )
    return citations


def _build_adaptation_considerations(
    evidence: AdvisorStructuredEvidence,
) -> list[AdvisorAdaptationConsideration]:
    considerations: list[AdvisorAdaptationConsideration] = []
    surface = evidence.surface_heat_model
    urban = evidence.urban_context
    tree = urban.land_cover_fractions.get("tree_cover_fraction")
    built = urban.land_cover_fractions.get("built_up_fraction")
    delta_lst = surface.predicted_delta_lst_c

    if (tree is not None and tree < 0.25) or (delta_lst is not None and delta_lst > 0.0):
        basis_parts = []
        if delta_lst is not None:
            basis_parts.append(f"Track B daytime ΔLST is {delta_lst:+.2f} °C vs. Bengaluru median")
        if tree is not None:
            basis_parts.append(f"ESA WorldCover 2021 tree cover is {tree * 100:.1f}%")
        considerations.append(
            AdvisorAdaptationConsideration(
                intervention="Urban tree canopy expansion and pedestrian shading",
                rationale=(
                    "Expanding shade-providing tree cover and shaded walkways is worth "
                    "investigating where daytime surface heat is elevated or canopy cover is modest."
                ),
                evidence_basis="; ".join(basis_parts) or "Cell-level surface heat and land-cover context.",
                caveat=(
                    "Cooling magnitude is not quantified here; observational land-cover associations "
                    "do not establish causal temperature reductions without local microclimate modelling."
                ),
            )
        )

    if built is not None and built >= 0.35:
        considerations.append(
            AdvisorAdaptationConsideration(
                intervention="Cool roofs and high-albedo surface materials",
                rationale=(
                    "High built-up surface fraction makes reflective roof coatings and "
                    "lighter-albedo paving candidates for reducing daytime solar heat absorption."
                ),
                evidence_basis=f"ESA WorldCover 2021 built-up fraction is {built * 100:.1f}%.",
                caveat=(
                    "Building-level indoor/outdoor cooling effectiveness depends on roof construction, "
                    "height, and ventilation, which are not measured in this 2D dataset."
                ),
            )
        )
        considerations.append(
            AdvisorAdaptationConsideration(
                intervention="Permeable surfaces and blue-green stormwater infrastructure",
                rationale=(
                    "In heavily impervious cells, permeable paving and vegetated retention strips "
                    "can be investigated to support evapotranspiration and localized drainage."
                ),
                evidence_basis=f"Built-up fraction is {built * 100:.1f}% at H3 r8.",
                caveat=(
                    "Hydrological flood reduction requires dedicated local drainage modelling; "
                    "rainfall totals alone do not constitute a flood map."
                ),
            )
        )

    if not considerations:
        considerations.append(
            AdvisorAdaptationConsideration(
                intervention="Site-specific microclimate and shade audit",
                rationale=(
                    "Because this cell does not show strongly elevated daytime surface ΔLST or "
                    "complete static features, preserve existing canopy/water buffers and verify "
                    "pedestrian shade conditions locally."
                ),
                evidence_basis=(
                    f"Track B status: {surface.status}; urban context availability: {urban.availability}."
                ),
                caveat="No numerical intervention impact can be estimated from current data alone.",
            )
        )
    return considerations


def _deterministic_ward_grounded_analysis(
    *,
    query_text: str,
    evidence: AdvisorStructuredEvidence,
    retrieved_knowledge: list[KnowledgeChunk],
) -> AdvisorGroundedAnalysis:
    """Produce a structured, guardrail-compliant GBA ward climate analysis offline."""
    we = evidence.ward_evidence
    assert we is not None
    clim = evidence.climate_projection
    live = evidence.live_atmospheric
    urban = evidence.urban_context
    q_lower = query_text.lower()

    comp_val, comp_cov, comp_stat, comp_c, comp_m = _ward_metric_val(
        we.metrics, "vulnerability", "composite_vulnerability"
    )
    haz_val, _, _, _, _ = _ward_metric_val(we.metrics, "vulnerability", "heat_hazard")
    sens_val, _, _, _, _ = _ward_metric_val(we.metrics, "vulnerability", "heat_sensitivity")
    green_val, _, _, _, _ = _ward_metric_val(we.metrics, "vulnerability", "green_cooling")
    pop_exp_val, _, _, _, _ = _ward_metric_val(we.metrics, "vulnerability", "population_exposure")
    lst_val, lst_cov, lst_stat, lst_c, lst_m = _ward_metric_val(
        we.metrics, "track_b_lst", "predicted_delta_lst_c"
    )
    acc_val, acc_cov, acc_stat, acc_c, acc_m = _ward_metric_val(
        we.metrics, "accessibility", "network_accessibility_score"
    )
    park_val, _, _, _, _ = _ward_metric_val(we.metrics, "accessibility", "nearest_park_walk_m")
    hosp_val, _, _, _, _ = _ward_metric_val(we.metrics, "accessibility", "nearest_hospital_walk_m")
    tree = urban.land_cover_fractions.get("tree_cover_fraction")
    built = urban.land_cover_fractions.get("built_up_fraction")

    ward_header = (
        f"{we.ward_name} ({we.gba_ward_uid}, {we.corporation} Corporation; "
        f"{we.ward_area_km2:.2f} km² across {we.intersecting_h3_cell_count} H3 r8 cells)"
    )

    answer_parts: list[str] = []
    findings: list[str] = []

    # Core ward summary + vulnerability / driver attribution
    if comp_val is not None:
        driver_notes: list[str] = []
        if haz_val is not None and sens_val is not None:
            if haz_val - sens_val >= 8.0:
                driver_notes.append(
                    f"projected CMIP6 macro heat hazard ({haz_val:.1f}/100) is higher than "
                    f"local surface heat sensitivity ({sens_val:.1f}/100)"
                )
            elif sens_val - haz_val >= 8.0:
                driver_notes.append(
                    f"local surface heat sensitivity ({sens_val:.1f}/100) exceeds "
                    f"projected CMIP6 macro heat hazard ({haz_val:.1f}/100)"
                )
            else:
                driver_notes.append(
                    f"projected CMIP6 macro heat hazard ({haz_val:.1f}/100) and local "
                    f"surface heat sensitivity ({sens_val:.1f}/100) contribute comparably"
                )
        if green_val is not None:
            driver_notes.append(f"green & blue cooling capacity is {green_val:.1f}/100")
        if pop_exp_val is not None:
            driver_notes.append(f"2020 population exposure index is {pop_exp_val:.1f}/100")

        answer_parts.append(
            f"For GBA ward {ward_header}, the area-weighted Composite Thermal Vulnerability "
            f"index is {comp_val:.1f}/100 (coverage {round((comp_cov or 0) * 100)}%, {comp_stat}): "
            f"{'; '.join(driver_notes)}."
        )
        findings.append(
            f"Composite Thermal Vulnerability: {comp_val:.1f}/100 "
            f"(Hazard {f'{haz_val:.1f}' if haz_val is not None else 'N/A'}, "
            f"Surface Sensitivity {f'{sens_val:.1f}' if sens_val is not None else 'N/A'}, "
            f"Green Cooling {f'{green_val:.1f}' if green_val is not None else 'N/A'}, "
            f"Pop Exposure {f'{pop_exp_val:.1f}' if pop_exp_val is not None else 'N/A'})."
        )
    else:
        answer_parts.append(
            f"For GBA ward {ward_header}, Composite Thermal Vulnerability is unavailable."
        )

    # Track B ΔLST
    if lst_val is not None:
        direction = "warmer" if lst_val >= 0 else "cooler"
        answer_parts.append(
            f"Modelled Track B daytime Landsat surface-temperature anomaly (ΔLST) is "
            f"{lst_val:+.2f} °C ({direction} than the Bengaluru terrestrial scene median at ~10:30 AM LST; "
            f"coverage {round((lst_cov or 0) * 100)}%; static 2021–2025 baseline independent of CMIP6 SSP controls, "
            "and not 2m air temperature)."
        )
        findings.append(
            f"Modelled Track B daytime ΔLST: {lst_val:+.2f} °C "
            f"({lst_c} valid / {lst_m} missing H3 cells; "
            f"built-up {f'{built * 100:.1f}%' if built is not None else 'N/A'}, "
            f"tree cover {f'{tree * 100:.1f}%' if tree is not None else 'N/A'})."
        )
    else:
        findings.append("Modelled Track B daytime ΔLST is unavailable for this ward.")

    # Stage 7: Adaptation Priority Index & sensitivity synthesis
    if we.adaptation_priority is not None:
        ap = we.adaptation_priority
        ap_score = ap.get("priority_score")
        ap_cat = ap.get("priority_category")
        ap_rank = ap.get("baseline_rank")
        ap_elig = ap.get("eligible_ward_count")
        ap_dims = ap.get("dimensions") or {}
        mc = ap.get("monte_carlo") or {}
        w_scens = ap.get("weighting_scenarios") or []
        c_sens = ap.get("climate_scenario_sensitivity") or []

        if isinstance(ap_score, (int, float)):
            dim_parts = []
            for k in ("H", "E", "S", "A"):
                d = ap_dims.get(k) or {}
                if isinstance(d.get("value"), (int, float)):
                    dim_parts.append(f"{k}={float(d['value']):.1f}")
            ap_sentence = (
                f"Under the equal-weight Adaptation Priority Index (API = 0.25H + 0.25E + 0.25S + 0.25A, "
                f"excluding Composite Thermal Vulnerability to prevent double counting), {we.ward_name} "
                f"scores {float(ap_score):.1f}/100 ({ap_cat} priority, rank {ap_rank}/{ap_elig} city-wide; "
                f"dimensions: {', '.join(dim_parts)}; top driver: {ap.get('dominant_driver') or 'N/A'})."
            )
            if mc.get("median_rank") is not None:
                ap_sentence += (
                    f" Across 5,000 Dirichlet(1,1,1,1) weight simulations, its median rank is "
                    f"{mc.get('median_rank')} (P10–P90 interval: {mc.get('p10_rank')}–{mc.get('p90_rank')}, "
                    f"top-20 frequency {round(float(mc.get('top20_frequency') or 0) * 100)}%, "
                    f"robustness: {ap.get('ranking_robustness')})."
                )
            if c_sens:
                s126 = next((r for r in c_sens if r.get("ssp") == "ssp126"), None)
                s585 = next((r for r in c_sens if r.get("ssp") == "ssp585"), None)
                if (
                    s126
                    and s585
                    and isinstance(s126.get("score"), (int, float))
                    and isinstance(s585.get("score"), (int, float))
                ):
                    ap_sentence += (
                        f" Across CMIP6 pathways (2050 Apr), API shifts from "
                        f"{float(s126['score']):.1f} ({s126.get('priority_category')}, rank {s126.get('rank')}) "
                        f"under SSP1-2.6 to {float(s585['score']):.1f} ({s585.get('priority_category')}, "
                        f"rank {s585.get('rank')}) under SSP5-8.5."
                    )
            if any(tok in q_lower for tok in ("priority", "rank", "stable", "weight", "sensitivity", "ssp", "adapt", "why")):
                answer_parts.insert(0, ap_sentence)
            findings.insert(0, ap_sentence)

            if w_scens:
                best_s = min(
                    (s for s in w_scens if s.get("rank") is not None),
                    key=lambda s: int(s["rank"]),
                    default=None,
                )
                worst_s = max(
                    (s for s in w_scens if s.get("rank") is not None),
                    key=lambda s: int(s["rank"]),
                    default=None,
                )
                if best_s and worst_s:
                    findings.append(
                        f"Predefined weighting sensitivity: rank spans from #{best_s['rank']} "
                        f"({best_s['label']}, {best_s['score']:.1f}) to #{worst_s['rank']} "
                        f"({worst_s['label']}, {worst_s['score']:.1f}). Sensitivity measures "
                        "robustness to analytical weights, not objective policy correctness."
                    )

    # Corporation comparison (direct area-weighted aggregate + empirical rank/percentile)
    if we.corporation_comparison is not None:
        cc = we.corporation_comparison
        cv_cmp = cc.comparisons.get("composite_vulnerability")
        lst_cmp = cc.comparisons.get("predicted_delta_lst_c")
        corp_bits: list[str] = []
        if cv_cmp and cv_cmp.ward_value is not None and cv_cmp.corporation_aggregate is not None:
            rel = "above" if (cv_cmp.delta_vs_corporation or 0) >= 0 else "below"
            rank_bit = (
                f" (rank {cv_cmp.rank_in_corporation}/{cv_cmp.valid_wards_in_corporation}, "
                f"{cv_cmp.percentile_in_corporation:.0f}th percentile within {cc.corporation})"
                if cv_cmp.rank_in_corporation is not None and cv_cmp.percentile_in_corporation is not None
                else ""
            )
            corp_bits.append(
                f"composite vulnerability is {abs(cv_cmp.delta_vs_corporation or 0):.1f} points {rel} "
                f"the direct area-weighted {cc.corporation} Corporation aggregate "
                f"({cv_cmp.corporation_aggregate:.1f}/100){rank_bit}"
            )
        if lst_cmp and lst_cmp.ward_value is not None and lst_cmp.corporation_aggregate is not None:
            corp_bits.append(
                f"Track B ΔLST is {lst_cmp.ward_value:+.2f} °C vs {cc.corporation}'s "
                f"{lst_cmp.corporation_aggregate:+.2f} °C ({lst_cmp.delta_vs_corporation:+.2f} °C)"
            )
        if corp_bits:
            corp_sentence = (
                f"Compared against {cc.corporation} Corporation ({cc.corporation_ward_count} wards, "
                f"direct area-weighted H3 aggregation): {'; '.join(corp_bits)}."
            )
            answer_parts.append(corp_sentence)
            findings.append(corp_sentence)

    # CMIP6 scenario
    prim = clim.primary
    if prim.availability != "unavailable" and prim.tmax_c is not None:
        spread = (
            f" (3-GCM range {prim.tmax_ensemble_min_c:.1f}–{prim.tmax_ensemble_max_c:.1f} °C)"
            if prim.is_ensemble
            and prim.tmax_ensemble_min_c is not None
            and prim.tmax_ensemble_max_c is not None
            else ""
        )
        clim_sentence = (
            f"Under CMIP6 {prim.ssp_label} ({prim.resolved_period}, Month {prim.month}, "
            f"native ~4.5 km resolution), projected ward-aggregated monthly Tmax is "
            f"{prim.tmax_c:.1f} °C{spread}."
        )
        if clim.comparison and clim.comparison.tmax_c is not None and clim.scenario_delta:
            dtmax = clim.scenario_delta.get("delta_tmax_c")
            if dtmax is not None:
                clim_sentence += (
                    f" Relative to {clim.comparison.ssp_label} ({clim.comparison.resolved_period}, "
                    f"Month {clim.comparison.month}: {clim.comparison.tmax_c:.1f} °C), "
                    f"the Tmax delta is {dtmax:+.2f} °C."
                )
        answer_parts.append(clim_sentence)
        findings.append(clim_sentence)

    # Accessibility
    if acc_val is not None:
        dist_bits = []
        if park_val is not None:
            dist_bits.append(f"nearest park {round(park_val)} m")
        if hosp_val is not None:
            dist_bits.append(f"nearest hospital {round(hosp_val)} m")
        findings.append(
            f"Street & Amenity Accessibility: {acc_val:.1f}/100 ({acc_stat}, "
            f"coverage {round((acc_cov or 0) * 100)}%, {acc_c} valid / {acc_m} missing H3 cells"
            + (f"; {', '.join(dist_bits)}" if dist_bits else "")
            + ")."
        )
    else:
        findings.append("Street & Amenity Accessibility is unavailable for this ward.")

    # Live atmospheric context
    if live.availability != "unavailable" and live.temperature_2m_c is not None:
        aq_str = (
            f", US AQI {round(live.us_aqi)} / EU AQI {round(live.european_aqi)}"
            if live.us_aqi is not None and live.european_aqi is not None
            else ""
        )
        findings.append(
            f"Gridded live atmospheric estimate at ward centroid (Open-Meteo/CAMS, NOT an in-situ ward sensor): "
            f"2m air temp {live.temperature_2m_c:.1f} °C{aq_str}."
        )

    # Stage 9: Intervention Intelligence, intervention comparison, cross-ward comparison & missing info
    missing_info_out: list[str] = []
    next_investigations_out: list[str] = []
    stage8_adaptations: list[AdvisorAdaptationConsideration] = []

    if we.intervention_intelligence is not None:
        ii = we.intervention_intelligence
        ii_list = ii.get("interventions") or []
        counts = ii.get("suitability_counts") or {}
        strong_list = [a for a in ii_list if a.get("suitability_category") == "Strong candidate"]
        potential_list = [a for a in ii_list if a.get("suitability_category") == "Potential candidate"]

        # Map top strong/potential Stage 8 candidates into structured adaptation_considerations
        for a in (strong_list + potential_list)[:4]:
            reasons_f = a.get("reasons_for_suitability") or []
            reasons_a = a.get("reasons_against_suitability") or []
            src_names = ", ".join(
                f"{s.get('publisher_or_authors')} ({s.get('publication_year')})"
                for s in (a.get("evidence_sources") or [])[:2]
            )
            stage8_adaptations.append(
                AdvisorAdaptationConsideration(
                    intervention=f"{a['name']} [{a['intervention_id']}] — {a['suitability_category']}",
                    rationale=reasons_f[0] if reasons_f else str(a.get("problem_addressed") or ""),
                    evidence_basis=(
                        f"Evidence quality: {a.get('evidence_quality')} ({src_names}); "
                        f"indicative horizon: {a.get('indicative_time_horizon')}."
                    ),
                    caveat=(
                        (reasons_a[0] + " ") if reasons_a else ""
                    ) + "Screening suitability does not quantify °C cooling or confirm feasibility.",
                )
            )
            for mi in (a.get("missing_information") or [])[:2]:
                if mi not in missing_info_out and len(missing_info_out) < 6:
                    missing_info_out.append(mi)

        # Detect specifically named interventions in query_text for targeted explanation or comparison
        _INTERVENTION_KEYWORDS: dict[str, tuple[str, ...]] = {
            "cool_roofs": ("cool roof", "reflective roof", "albedo roof", "cool_roofs"),
            "urban_tree_planting": ("tree plant", "tree canopy", "urban tree", "urban_tree_planting"),
            "shaded_pedestrian_corridors": ("shaded pedestrian", "pedestrian corridor", "street-tree", "shaded_pedestrian_corridors"),
            "community_cooling_centres_heat_preparedness": ("cooling centre", "cooling center", "heat-health", "heat preparedness"),
            "neighbourhood_parks_restoration": ("neighbourhood park", "neighborhood park", "pocket park", "parks"),
            "passive_building_cooling": ("passive", "ventilation", "building cooling"),
            "blue_green_corridors_lake_restoration": ("blue-green", "blue green", "rain garden", "lake restoration", "wetland"),
            "green_roofs_walls": ("green roof", "green wall", "vertical green"),
            "shaded_transit_public_spaces": ("transit", "bus stop", "hydration", "public space"),
            "cool_pavements_targeted": ("cool pavement", "permeable pavement", "pavement"),
        }
        matched_ids = [
            iid
            for iid, kws in _INTERVENTION_KEYWORDS.items()
            if any(kw in q_lower for kw in kws)
        ]
        by_id = {a["intervention_id"]: a for a in ii_list}

        if len(matched_ids) >= 2:
            a1 = by_id.get(matched_ids[0])
            a2 = by_id.get(matched_ids[1])
            if a1 and a2:
                r1 = (a1.get("reasons_for_suitability") or a1.get("reasons_against_suitability") or [""])[0]
                r2 = (a2.get("reasons_for_suitability") or a2.get("reasons_against_suitability") or [""])[0]
                t1 = ((a1.get("implementation_considerations") or {}).get("potential_trade_offs") or [""])[0]
                t2 = ((a2.get("implementation_considerations") or {}).get("potential_trade_offs") or [""])[0]
                comp_text = (
                    f"Intervention comparison for {we.ward_name}: "
                    f"(1) {a1['name']} [{a1['intervention_id']}] is a {a1['suitability_category']} "
                    f"(evidence: {a1['evidence_quality']}, complexity: {a1['indicative_complexity']}, "
                    f"horizon: {a1['indicative_time_horizon']} — {r1} Trade-off: {t1}) vs. "
                    f"(2) {a2['name']} [{a2['intervention_id']}] is a {a2['suitability_category']} "
                    f"(evidence: {a2['evidence_quality']}, complexity: {a2['indicative_complexity']}, "
                    f"horizon: {a2['indicative_time_horizon']} — {r2} Trade-off: {t2}). "
                    "Neither is declared a definitive winner; selection depends on local feasibility, "
                    "land/roof tenure, and maintenance capacity rather than screening category alone."
                )
                answer_parts.insert(0, comp_text)
                findings.insert(0, comp_text)
        elif len(matched_ids) == 1:
            a1 = by_id.get(matched_ids[0])
            if a1:
                rf = "; ".join(a1.get("reasons_for_suitability") or []) or "No strong positive triggers met."
                ra = "; ".join(a1.get("reasons_against_suitability") or [])
                mi_str = "; ".join((a1.get("missing_information") or [])[:3])
                one_text = (
                    f"For {we.ward_name}, {a1['name']} [{a1['intervention_id']}] is screened as "
                    f"{a1['suitability_category']} (evidence quality: {a1['evidence_quality']}, "
                    f"indicative horizon: {a1['indicative_time_horizon']}). Supporting rationale: {rf} "
                    f"Caveats: {ra} Missing information before decision: {mi_str}."
                )
                answer_parts.insert(0, one_text)
                findings.insert(0, one_text)
        elif any(tok in q_lower for tok in ("intervention", "suitable", "recommend", "missing", "feasib", "what should", "measure", "adapt")):
            top_strong_str = (
                ", ".join(f"{a['name']} [{a['intervention_id']}]" for a in strong_list[:4])
                if strong_list
                else "none (see Potential candidates)"
            )
            ii_summary = (
                f"Stage 8 deterministic suitability screening for {we.ward_name} identifies "
                f"{counts.get('Strong candidate', 0)} Strong and {counts.get('Potential candidate', 0)} "
                f"Potential candidates out of {len(ii_list)} screened interventions. "
                f"Strong candidates: {top_strong_str}. Suitability reflects ward-indicator alignment "
                "and is NOT a cooling-effectiveness (°C) forecast or confirmed feasibility approval."
            )
            answer_parts.insert(0, ii_summary)
            findings.insert(0, ii_summary)

        if any(tok in q_lower for tok in ("ssp", "scenario", "climate change", "future")):
            findings.append(
                "Scenario scope note: CMIP6 Heat Hazard (H) updates across SSPs, whereas land-cover, "
                "WorldPop 2020 density, Track B ΔLST, and OSM accessibility inputs remain static baselines; "
                "therefore only heat-hazard-gated intervention triggers can shift across SSPs."
            )

        next_investigations_out.append(
            "Verify ward-level missing feasibility data (roof/building condition, public right-of-way/utility clearance, civic building readiness) before budgeting."
        )
        if we.is_small_ward_sub_h3_r8:
            next_investigations_out.append(
                "Conduct ground-level microclimate and shade audit because this ward is smaller than one H3 r8 cell (~0.737 km²)."
            )

    # Stage 9: Cross-ward comparison (when a second ward was supplied or detected)
    if we.comparison_ward is not None:
        cw = we.comparison_ward
        ap = we.adaptation_priority or {}
        p_score = ap.get("priority_score")
        c_score = cw.get("priority_score")
        p_rob = ap.get("ranking_robustness")
        c_rob = cw.get("ranking_robustness")
        p_green_strong = sum(
            1
            for a in ((we.intervention_intelligence or {}).get("interventions") or [])
            if a.get("category") == "Urban greening" and a.get("suitability_category") == "Strong candidate"
        )
        c_green_strong = sum(
            1
            for a in (cw.get("urban_greening_candidates") or [])
            if a.get("suitability_category") == "Strong candidate"
        )
        cw_text = (
            f"Cross-ward comparison ({we.ward_name} [{we.gba_ward_uid}, {we.corporation}] vs. "
            f"{cw['ward_name']} [{cw['gba_ward_uid']}, {cw['corporation']}]): "
            f"Adaptation Priority API is {f'{float(p_score):.1f}' if isinstance(p_score, (int, float)) else 'N/A'} "
            f"(rank #{ap.get('baseline_rank')}, robustness: {p_rob}) vs. "
            f"{f'{float(c_score):.1f}' if isinstance(c_score, (int, float)) else 'N/A'} "
            f"(rank #{cw.get('baseline_rank')}, robustness: {c_rob}). "
            f"Stage 8 strong intervention counts: "
            f"{((we.intervention_intelligence or {}).get('suitability_counts') or {}).get('Strong candidate', 0)} "
            f"({p_green_strong} urban greening) vs. "
            f"{(cw.get('intervention_suitability_counts') or {}).get('Strong candidate', 0)} "
            f"({c_green_strong} urban greening)."
        )
        answer_parts.insert(0, cw_text)
        findings.insert(0, cw_text)

    # Explicit guardrails for unsupported/unquantified questions
    unsupported_triggers = (
        "how many degrees",
        "how much cooler",
        "exact cooling",
        "headcount",
        "how many people live",
        "total population",
        "hospitalisations",
        "mortality",
        "flood depth",
        "how much will it cost",
        "financial savings",
    )
    if any(tok in q_lower for tok in unsupported_triggers):
        answer_parts.append(
            "Note on unsupported quantification: this platform cannot estimate exact cooling "
            "magnitudes (°C) from tree planting or cool roofs without local causal/microclimate "
            "modelling, and does not provide official ward population headcounts or measured "
            "health/flood-depth outcomes (only WorldPop 2020 density estimates in people/km²)."
        )

    if we.is_small_ward_sub_h3_r8 and we.underlying_resolution_warning:
        answer_parts.append(f"Resolution caveat: {we.underlying_resolution_warning}")

    limitations = list(evidence.scientific_guardrails[:5])
    if we.is_small_ward_sub_h3_r8 and we.underlying_resolution_warning:
        limitations.insert(0, we.underlying_resolution_warning)
    if we.partial_metrics:
        limitations.append(
            f"Partial H3 area coverage in this ward for: {', '.join(we.partial_metrics)}."
        )
    if we.unavailable_metrics:
        limitations.append(
            f"Unavailable metrics for this ward (never coerced to zero): {', '.join(we.unavailable_metrics)}."
        )
    limitations.append(
        "Population figures reflect WorldPop 2020 area-weighted density estimates (people/km²), "
        "not official census ward headcounts."
    )

    if comp_val is not None and lst_val is not None and not we.unavailable_metrics:
        conf_level: Literal["high", "medium", "low"] = (
            "medium" if (we.is_small_ward_sub_h3_r8 or we.partial_metrics) else "high"
        )
        conf_rationale = (
            f"Ward metrics are aggregated from {we.intersecting_h3_cell_count} intersecting H3 r8 cells "
            f"with exact EPSG:32643 area weights"
            + (
                "; downgraded to medium due to sub-H3-r8 ward area or partial metric coverage."
                if conf_level == "medium"
                else " and complete core layer coverage."
            )
        )
    elif comp_val is not None or lst_val is not None:
        conf_level = "medium"
        conf_rationale = "Partial ward-level evidence available; some metrics are missing or partial."
    else:
        conf_level = "low"
        conf_rationale = "Core ward-level vulnerability and Track B ΔLST metrics are unavailable."

    if evidence.multi_hazard_context:
        mh = evidence.multi_hazard_context
        shared_cnt = mh.get("shared_gba_ward_count_on_node")
        shared_txt = (
            f" ({shared_cnt} of 369 GBA wards share this exact ~40 km CAMS grid node)"
            if shared_cnt is not None
            else ""
        )
        comp_shared = (
            " Both compared wards fall inside the SAME coarse CAMS grid node, so regional AQ cannot separate them."
            if mh.get("shared_cams_grid_with_comparison")
            else ""
        )
        findings.append(
            f"Integrated Heat & Air-Quality Context (Stage 12.8): {mh.get('combination_label')}. "
            f"Regional air quality maps to CAMS node {mh.get('cams_grid_node_id')}{shared_txt}.{comp_shared} "
            "No single combined numerical score is calculated because heat (CMIP6/Landsat) and CAMS air quality "
            "differ in spatial resolution and reference period."
        )
        limitations.append(
            "Heat and regional CAMS air-quality dimensions are contextual and non-contemporaneous; "
            "no single combined multi-hazard numerical score is supported, and CAMS-derived Indian AQI is a "
            "CPCB-method-derived AQI estimate (based on CAMS), not an official CPCB ground-station reading."
        )

    if evidence.historical_viirs_heat and not any("VIIRS VNP21A2" in f for f in findings):
        vh = evidence.historical_viirs_heat
        d_c = vh.get("day_lst_median_c")
        n_c = vh.get("night_lst_median_c")
        diff_c = vh.get("day_night_diff_c")
        d_anom = vh.get("day_anomaly_vs_metro_c")
        n_anom = vh.get("night_anomaly_vs_metro_c")
        findings.append(
            f"Historical Observed Day/Night Satellite LST (NASA VIIRS VNP21A2.002, 2021–2025, ~926.6 m native): "
            f"Daytime median {d_c:.2f} °C ({d_anom:+.2f} °C vs. metro median), Nighttime median {n_c:.2f} °C "
            f"({n_anom:+.2f} °C vs. metro median), Day–Night difference {diff_c:.2f} °C "
            f"(valid fractions: day {round((vh.get('day_valid_fraction') or 0)*100)}%, night {round((vh.get('night_valid_fraction') or 0)*100)}%)."
            if (d_c is not None and n_c is not None and diff_c is not None and d_anom is not None and n_anom is not None)
            else "Historical NASA VIIRS VNP21A2.002 day/night LST observations are partially unavailable for this unit."
        )
        limitations.append(
            "VIIRS VNP21A2.002 (~926.6 m native, ~1:30 PM / ~1:30 AM) measures historical radiative surface skin temperature, "
            "NOT 2m air temperature, UTCI, or human thermal comfort; it is distinct from Landsat Track B (~100 m, ~10:30 AM "
            "scene-relative ΔLST) and future CMIP6 climate projections (~4.5 km)."
        )

    if evidence.spatial_heat_analysis and not any("Moran's I" in f for f in findings):
        sh = evidence.spatial_heat_analysis
        mi = sh.get("gba_global_moran_i") or {}
        d_mi = (mi.get("viirs_day_lst_median_c") or {}).get("morans_i")
        n_mi = (mi.get("viirs_night_lst_median_c") or {}).get("morans_i")
        wl = sh.get("ward_lisa_context") or {}
        upu = sh.get("urban_vs_peri_urban_summary") or {}
        lisa_note = ""
        if wl:
            lisa_note = (
                f" This ward's local LISA classification is {wl.get('daytime_lisa_cluster', 'NS')} (daytime) "
                f"and {wl.get('nighttime_lisa_cluster', 'NS')} (nighttime)."
            )
        if d_mi is not None and n_mi is not None:
            findings.append(
                f"Spatially Robust Heat Structure (Stage 16, Global Moran's I across 369 GBA wards): "
                f"Both daytime (I={d_mi:+.2f}) and nighttime (I={n_mi:+.2f}) VIIRS LST are strongly spatially clustered "
                f"(p=0.002, Queen contiguity).{lisa_note} Across the wider metro, outer cropland-dominated areas are "
                f"warmer in daytime ({upu.get('outside_gba_day_median_c')} vs. {upu.get('inside_gba_day_median_c')} °C inside GBA) "
                f"but cooler at night ({upu.get('outside_gba_night_median_c')} vs. {upu.get('inside_gba_night_median_c')} °C inside GBA), "
                f"explaining why built-up associations are strongly positive at night but reverse when pooled with rural cropland in daytime."
            )
        limitations.append(
            "Stage 16 Moran's I, LISA clusters, urban/peri-urban stratifications, and spatial block-bootstrap CIs "
            "describe observational spatial associations only; they do not establish causal effects or predict °C cooling from interventions."
        )

    if evidence.adaptation_decision_intelligence and not any("Stage 17" in f for f in findings):
        adi = evidence.adaptation_decision_intelligence
        regime = adi.get("dominant_thermal_regime")
        top_ivs = adi.get("top_matched_interventions") or []
        top_names = ", ".join(
            f"{iv.get('name')} (suitability={iv.get('suitability')}, confidence={iv.get('confidence')}, feasibility={iv.get('feasibility_proxy')})"
            for iv in top_ivs[:3]
        )
        infra = adi.get("infrastructure_summary") or {}
        findings.append(
            f"Unified Adaptation Decision Synthesis (Stage 17): Thermal regime is '{regime}'. "
            f"Ward contains {infra.get('parks_inside_ward', 0)} mapped parks and {infra.get('healthcare_inside_ward', 0)} healthcare facilities. "
            f"Top rule-based screening hypotheses (not proven cooling effects): {top_names}."
        )
        limitations.append(
            "Stage 17 keeps observations (VIIRS/WorldCover/OSM), projections (CMIP6), normative indices (Stage 7 API), "
            "and rule-based screening hypotheses (Stage 12.7) separate; suitability scores do not predict °C cooling, cost, or site feasibility."
        )

    return AdvisorGroundedAnalysis(
        direct_answer=" ".join(answer_parts),
        key_findings=findings,
        evidence_used=_build_evidence_items(evidence),
        adaptation_considerations=stage8_adaptations or _build_adaptation_considerations(evidence),
        limitations_and_gaps=limitations,
        missing_information=missing_info_out,
        suggested_next_investigations=next_investigations_out,
        evidence_epistemic_note=(
            "Evidence separation: Stage 6C metrics combine empirical/remote-sensing and gridded datasets; "
            "Stage 7 API is a normative equal-weight index; Stage 8 suitability is deterministic screening; "
            "external citations are published literature; narrative text is AI/rule synthesis, not independent evidence."
        ),
        confidence_level=conf_level,
        confidence_rationale=conf_rationale,
        citations=_build_citations(evidence, retrieved_knowledge),
        reasoning_source="deterministic_grounded",
    )


def deterministic_grounded_analysis(
    *,
    query_text: str,
    evidence: AdvisorStructuredEvidence,
    retrieved_knowledge: list[KnowledgeChunk],
) -> AdvisorGroundedAnalysis:
    """Produce a structured, guardrail-compliant urban climate analysis offline."""
    if evidence.ward_evidence is not None:
        return _deterministic_ward_grounded_analysis(
            query_text=query_text,
            evidence=evidence,
            retrieved_knowledge=retrieved_knowledge,
        )
    scope = evidence.spatial_scope
    surface = evidence.surface_heat_model
    live = evidence.live_atmospheric
    clim = evidence.climate_projection
    urban = evidence.urban_context

    cell_label = (
        f"{scope.requested_neighbourhood} centroid cell {scope.resolved_h3_cell_id}"
        if scope.requested_neighbourhood and scope.resolved_h3_cell_id
        else (f"H3 r8 cell {scope.resolved_h3_cell_id}" if scope.resolved_h3_cell_id else "the requested location")
    )

    findings: list[str] = []
    answer_parts: list[str] = []
    stage8_adaptations: list[AdvisorAdaptationConsideration] = []
    missing_info_out: list[str] = []
    next_investigations_out: list[str] = []

    if evidence.metro_admin_evidence:
        ma = evidence.metro_admin_evidence
        u = ma.get("unit") or {}
        u_name = u.get("name") or "this administrative unit"
        u_label = u.get("admin_level_label") or "Administrative Unit"
        cov_pct = float(u.get("h3_coverage_fraction") or 0.0) * 100.0
        n_cells = int(u.get("intersecting_h3_cell_count") or 0)
        completeness = ma.get("overall_completeness") or "partial"
        answer_parts.append(
            f"Metropolitan administrative profile for {u_name} ({u_label}, "
            f"{float(u.get('area_km2') or 0.0):.2f} km²; {n_cells} intersecting H3 r8 cells, "
            f"{cov_pct:.1f}% H3 grid coverage, completeness: {completeness})."
        )
        if ma.get("underlying_resolution_warning"):
            missing_info_out.append(str(ma["underlying_resolution_warning"]))
        missing_info_out.append(
            "Stage 7 Adaptation Priority Index (API) is defined only for the 369 official GBA municipal wards."
        )
        missing_info_out.append(
            "Live CAMS air quality (~10–40 km gridded model) is not statically aggregated into administrative profiles."
        )
        comp_u = ma.get("comparison_unit")
        if comp_u:
            findings.append(
                f"Same-level comparison against {comp_u.get('name')} ({u_label}, "
                f"{float(comp_u.get('h3_coverage_fraction') or 0.0) * 100:.1f}% H3 coverage, "
                f"completeness: {comp_u.get('overall_completeness')}): "
                f"CMIP6 Tmax={comp_u.get('cmip6_tmax_c')} °C, Track B ΔLST={comp_u.get('predicted_delta_lst_c')} °C, "
                f"Composite Vulnerability={comp_u.get('composite_vulnerability')}."
            )
        aq_intel = ma.get("air_quality_intelligence") or {}
        if aq_intel:
            stations_list = aq_intel.get("nearest_caaqms_stations") or []
            st_note = (
                f"Nearest CPCB/KSPCB CAAQMS ground station is {stations_list[0]['name']} "
                f"({stations_list[0]['distance_km']} km away; live station status: {stations_list[0]['observation_status']})."
                if stations_list
                else "No nearby CAAQMS ground stations mapped."
            )
            findings.append(
                f"Air-quality spatial support: {u_name} maps to coarse CAMS Global atmospheric-model node "
                f"{aq_intel.get('cams_grid_node_id')} (~40 km native; NOT street-level or station-observed). {st_note} "
                "PM10/PM2.5/NO2 concentrations alone do not prove road-dust or vehicle-emission causation."
            )
            if aq_intel.get("shared_cams_grid_with_comparison") is True:
                missing_info_out.append(
                    "Both compared administrative units share the SAME ~40 km CAMS atmospheric-model grid cell, "
                    "so model estimates cannot distinguish local air-quality differences between them."
                )
        next_investigations_out.append(
            f"Inspect individual H3 resolution-8 cells inside {u_name} on the Metropolitan Explore map to locate sub-jurisdiction hotspots."
        )

    if evidence.multi_hazard_context:
        mh = evidence.multi_hazard_context
        findings.append(
            f"Contextual Heat + Air-Quality combination: {mh.get('combination_label')} "
            f"(CAMS node {mh.get('cams_grid_node_id')}, ~40 km native; contextual only, non-contemporaneous; "
            "no single combined multi-hazard numerical score is computed)."
        )
        if mh.get("shared_cams_grid_with_comparison") is True:
            missing_info_out.append(
                "Shared CAMS grid cell: both compared units share the exact same ~40 km CAMS atmospheric-model cell, "
                "so air-quality differences between them cannot be resolved locally."
            )

    if scope.spatial_aggregation_status == "unavailable":
        answer_parts.append(scope.spatial_aggregation_note)

    if surface.availability == "available" and surface.predicted_delta_lst_c is not None:
        direction = "warmer" if surface.predicted_delta_lst_c >= 0 else "cooler"
        answer_parts.append(
            f"For {cell_label}, the frozen Track B static model predicts a daytime Landsat "
            f"surface-temperature anomaly (ΔLST) of {surface.predicted_delta_lst_c:+.2f} °C "
            f"({direction} than the Bengaluru terrestrial scene median at ~10:30 AM local solar time; "
            "not absolute surface temperature or 2m air temperature)."
        )
        findings.append(
            f"Modelled Track B daytime ΔLST is {surface.predicted_delta_lst_c:+.2f} °C "
            f"(dominant land cover: {surface.dominant_land_cover or 'unspecified'}; "
            f"model {surface.model_version})."
        )
    else:
        answer_parts.append(
            f"Track B daytime surface-temperature anomaly (ΔLST) is unavailable for {cell_label} "
            f"({surface.unavailable_reason or surface.status})."
        )

    if urban.availability != "unavailable":
        tree = urban.land_cover_fractions.get("tree_cover_fraction")
        built = urban.land_cover_fractions.get("built_up_fraction")
        if tree is not None and built is not None:
            findings.append(
                f"Urban context (ESA WorldCover 2021, 10m zonal): {built * 100:.1f}% built-up "
                f"and {tree * 100:.1f}% tree canopy (WorldPop 2020 baseline density: "
                f"{f'{urban.population_density_per_km2:.0f}/km²' if urban.population_density_per_km2 is not None else 'unavailable'})."
            )

    if live.availability != "unavailable" and live.temperature_2m_c is not None:
        aq_str = (
            f", US AQI {round(live.us_aqi)} / EU AQI {round(live.european_aqi)}"
            if live.us_aqi is not None and live.european_aqi is not None
            else ""
        )
        findings.append(
            f"Gridded live atmospheric estimate (Open-Meteo/CAMS, NOT an in-situ H3 sensor): "
            f"2m air temp {live.temperature_2m_c:.1f} °C{aq_str} "
            f"(observed {live.weather_observation_time_utc or live.retrieved_at_utc})."
        )

    prim = clim.primary
    if prim.availability != "unavailable" and prim.tmax_c is not None:
        spread = (
            f" (3-GCM range {prim.tmax_ensemble_min_c:.1f}–{prim.tmax_ensemble_max_c:.1f} °C)"
            if prim.is_ensemble
            and prim.tmax_ensemble_min_c is not None
            and prim.tmax_ensemble_max_c is not None
            else ""
        )
        clim_sentence = (
            f"Under CMIP6 {prim.ssp_label} ({prim.resolved_period}, Month {prim.month}, "
            f"native ~4.5 km resolution), projected monthly Tmax is {prim.tmax_c:.1f} °C{spread}."
        )
        if clim.comparison and clim.comparison.tmax_c is not None and clim.scenario_delta:
            dtmax = clim.scenario_delta.get("delta_tmax_c")
            clim_sentence += (
                f" Compared with {clim.comparison.ssp_label} ({clim.comparison.resolved_period}, "
                f"Month {clim.comparison.month}: {clim.comparison.tmax_c:.1f} °C), "
                f"the difference is {dtmax:+.2f} °C."
                if dtmax is not None
                else ""
            )
        answer_parts.append(clim_sentence)
        findings.append(clim_sentence)
    elif prim.unavailable_reason:
        findings.append(f"CMIP6 projection unavailable: {prim.unavailable_reason}")

    limitations = list(evidence.scientific_guardrails[:4])
    if evidence.unavailable_sections:
        limitations.append(
            f"Unavailable evidence sections for this query: {', '.join(evidence.unavailable_sections)}."
        )
    if scope.spatial_aggregation_status == "unavailable":
        limitations.append(scope.spatial_aggregation_note)
    limitations.append(
        "WorldPop population density is a Track B model input (log1p-transformed), but does not "
        "by itself quantify human heat exposure or health impact."
    )

    avail_core = sum(
        1
        for flag in (
            surface.availability == "available",
            clim.availability != "unavailable",
            urban.availability != "unavailable",
        )
        if flag
    )
    if avail_core == 3 and scope.spatial_aggregation_status == "supported_single_cell":
        conf_level = "high" if live.availability == "available" else "medium"
        conf_rationale = (
            "Track B surface heat, CMIP6 projections, and static urban context are all available "
            "at exact native resolutions; gridded live weather/AQ is "
            f"{live.availability}."
        )
    elif avail_core >= 1:
        conf_level = "medium"
        conf_rationale = (
            f"Partial evidence available ({avail_core}/3 core Bengaluru layers); "
            f"unavailable sections: {', '.join(evidence.unavailable_sections) or 'none'}."
        )
    else:
        conf_level = "low"
        conf_rationale = "Core Bengaluru H3 r8 evidence is unavailable for this request."

    if evidence.multi_hazard_context:
        mh = evidence.multi_hazard_context
        shared_cnt = mh.get("shared_gba_ward_count_on_node")
        shared_txt = (
            f" ({shared_cnt} of 369 GBA wards share this exact ~40 km CAMS grid node)"
            if shared_cnt is not None
            else ""
        )
        comp_shared = (
            " Both compared wards fall inside the SAME coarse CAMS grid node, so regional AQ cannot separate them."
            if mh.get("shared_cams_grid_with_comparison")
            else ""
        )
        findings.append(
            f"Integrated Heat & Air-Quality Context (Stage 12.8): {mh.get('combination_label')}. "
            f"Regional air quality maps to CAMS node {mh.get('cams_grid_node_id')}{shared_txt}.{comp_shared} "
            "No single combined numerical score is calculated because heat (CMIP6/Landsat) and CAMS air quality "
            "differ in spatial resolution and reference period."
        )
        limitations.append(
            "Heat and regional CAMS air-quality dimensions are contextual and non-contemporaneous; "
            "no single combined multi-hazard numerical score is supported, and CAMS-derived Indian AQI is a "
            "CPCB-method-derived AQI estimate (based on CAMS), not an official CPCB ground-station reading."
        )

    if evidence.historical_viirs_heat and not any("VIIRS VNP21A2" in f for f in findings):
        vh = evidence.historical_viirs_heat
        d_c = vh.get("day_lst_median_c")
        n_c = vh.get("night_lst_median_c")
        diff_c = vh.get("day_night_diff_c")
        d_anom = vh.get("day_anomaly_vs_metro_c")
        n_anom = vh.get("night_anomaly_vs_metro_c")
        findings.append(
            f"Historical Observed Day/Night Satellite LST (NASA VIIRS VNP21A2.002, 2021–2025, ~926.6 m native): "
            f"Daytime median {d_c:.2f} °C ({d_anom:+.2f} °C vs. metro median), Nighttime median {n_c:.2f} °C "
            f"({n_anom:+.2f} °C vs. metro median), Day–Night difference {diff_c:.2f} °C "
            f"(valid fractions: day {round((vh.get('day_valid_fraction') or 0)*100)}%, night {round((vh.get('night_valid_fraction') or 0)*100)}%)."
            if (d_c is not None and n_c is not None and diff_c is not None and d_anom is not None and n_anom is not None)
            else "Historical NASA VIIRS VNP21A2.002 day/night LST observations are partially unavailable for this unit."
        )
        limitations.append(
            "VIIRS VNP21A2.002 (~926.6 m native, ~1:30 PM / ~1:30 AM) measures historical radiative surface skin temperature, "
            "NOT 2m air temperature, UTCI, or human thermal comfort; it is distinct from Landsat Track B (~100 m, ~10:30 AM "
            "scene-relative ΔLST) and future CMIP6 climate projections (~4.5 km)."
        )

    if evidence.spatial_heat_analysis and not any("Moran's I" in f for f in findings):
        sh = evidence.spatial_heat_analysis
        mi = sh.get("gba_global_moran_i") or {}
        d_mi = (mi.get("viirs_day_lst_median_c") or {}).get("morans_i")
        n_mi = (mi.get("viirs_night_lst_median_c") or {}).get("morans_i")
        wl = sh.get("ward_lisa_context") or {}
        upu = sh.get("urban_vs_peri_urban_summary") or {}
        lisa_note = ""
        if wl:
            lisa_note = (
                f" This ward's local LISA classification is {wl.get('daytime_lisa_cluster', 'NS')} (daytime) "
                f"and {wl.get('nighttime_lisa_cluster', 'NS')} (nighttime)."
            )
        if d_mi is not None and n_mi is not None:
            findings.append(
                f"Spatially Robust Heat Structure (Stage 16, Global Moran's I across 369 GBA wards): "
                f"Both daytime (I={d_mi:+.2f}) and nighttime (I={n_mi:+.2f}) VIIRS LST are strongly spatially clustered "
                f"(p=0.002, Queen contiguity).{lisa_note} Across the wider metro, outer cropland-dominated areas are "
                f"warmer in daytime ({upu.get('outside_gba_day_median_c')} vs. {upu.get('inside_gba_day_median_c')} °C inside GBA) "
                f"but cooler at night ({upu.get('outside_gba_night_median_c')} vs. {upu.get('inside_gba_night_median_c')} °C inside GBA), "
                f"explaining why built-up associations are strongly positive at night but reverse when pooled with rural cropland in daytime."
            )
        limitations.append(
            "Stage 16 Moran's I, LISA clusters, urban/peri-urban stratifications, and spatial block-bootstrap CIs "
            "describe observational spatial associations only; they do not establish causal effects or predict °C cooling from interventions."
        )

    if evidence.adaptation_decision_intelligence and not any("Stage 17" in f for f in findings):
        adi = evidence.adaptation_decision_intelligence
        regime = adi.get("dominant_thermal_regime")
        top_ivs = adi.get("top_matched_interventions") or []
        top_names = ", ".join(
            f"{iv.get('name')} (suitability={iv.get('suitability')}, confidence={iv.get('confidence')}, feasibility={iv.get('feasibility_proxy')})"
            for iv in top_ivs[:3]
        )
        infra = adi.get("infrastructure_summary") or {}
        findings.append(
            f"Unified Adaptation Decision Synthesis (Stage 17): Thermal regime is '{regime}'. "
            f"Ward contains {infra.get('parks_inside_ward', 0)} mapped parks and {infra.get('healthcare_inside_ward', 0)} healthcare facilities. "
            f"Top rule-based screening hypotheses (not proven cooling effects): {top_names}."
        )
        limitations.append(
            "Stage 17 keeps observations (VIIRS/WorldCover/OSM), projections (CMIP6), normative indices (Stage 7 API), "
            "and rule-based screening hypotheses (Stage 12.7) separate; suitability scores do not predict °C cooling, cost, or site feasibility."
        )

    return AdvisorGroundedAnalysis(
        direct_answer=" ".join(answer_parts),
        key_findings=findings,
        evidence_used=_build_evidence_items(evidence),
        adaptation_considerations=stage8_adaptations or _build_adaptation_considerations(evidence),
        limitations_and_gaps=limitations,
        missing_information=missing_info_out,
        suggested_next_investigations=next_investigations_out,
        evidence_epistemic_note=(
            "Evidence separation: Stage 6C metrics combine empirical/remote-sensing and gridded datasets; "
            "Stage 7 API is a normative equal-weight index; Stage 8 suitability is deterministic screening; "
            "external citations are published literature; narrative text is AI/rule synthesis, not independent evidence."
        ),
        confidence_level=conf_level,
        confidence_rationale=conf_rationale,
        citations=_build_citations(evidence, retrieved_knowledge),
        reasoning_source="deterministic_grounded",
    )


def synthesize_grounded_advisor_analysis(
    *,
    query_text: str,
    evidence: AdvisorStructuredEvidence,
    retrieved_knowledge: list[KnowledgeChunk],
) -> AdvisorGroundedAnalysis:
    """Run evidence-first LLM reasoning with strict validation and deterministic fallback."""
    fallback = deterministic_grounded_analysis(
        query_text=query_text,
        evidence=evidence,
        retrieved_knowledge=retrieved_knowledge,
    )
    if not is_llm_configured():
        return fallback

    compact_prompt = {
        "user_question": query_text,
        "structured_evidence": _compact_evidence_for_llm(evidence),
        "retrieved_knowledge": [
            {
                "title": c.title,
                "publisher": c.publisher or c.source.publisher,
                "year": c.publication_year or c.source.year,
                "text": c.text,
            }
            for c in retrieved_knowledge[:4]
        ],
    }

    try:
        parsed, provider_source = generate_structured_json(
            system_instruction=GROUNDED_ADVISOR_SYSTEM_PROMPT,
            user_prompt=json.dumps(compact_prompt, default=str),
            temperature=0.15,
            max_output_tokens=900,
        )
    except Exception:
        return fallback

    # Strict validation: never trust malformed/empty LLM structures; keep verified evidence_used & citations
    direct_answer = parsed.get("direct_answer")
    if not isinstance(direct_answer, str) or len(direct_answer.strip()) < 20:
        return fallback

    raw_findings = parsed.get("key_findings")
    findings = (
        [str(x).strip() for x in raw_findings if isinstance(x, str) and x.strip()]
        if isinstance(raw_findings, list)
        else []
    ) or fallback.key_findings

    raw_limits = parsed.get("limitations_and_gaps")
    limitations = (
        [str(x).strip() for x in raw_limits if isinstance(x, str) and x.strip()]
        if isinstance(raw_limits, list)
        else []
    ) or fallback.limitations_and_gaps

    raw_conf = str(parsed.get("confidence_level") or "").strip().lower()
    conf_level = raw_conf if raw_conf in {"high", "medium", "low"} else fallback.confidence_level
    conf_rationale = (
        str(parsed.get("confidence_rationale")).strip()
        if isinstance(parsed.get("confidence_rationale"), str)
        and str(parsed.get("confidence_rationale")).strip()
        else fallback.confidence_rationale
    )

    validated_adaptations: list[AdvisorAdaptationConsideration] = []
    raw_adapt = parsed.get("adaptation_considerations")
    if isinstance(raw_adapt, list):
        for item in raw_adapt[:5]:
            if not isinstance(item, dict):
                continue
            intervention = str(item.get("intervention") or "").strip()
            rationale = str(item.get("rationale") or "").strip()
            basis = str(item.get("evidence_basis") or "").strip()
            caveat = str(item.get("caveat") or "").strip()
            if intervention and rationale:
                validated_adaptations.append(
                    AdvisorAdaptationConsideration(
                        intervention=intervention,
                        rationale=rationale,
                        evidence_basis=basis or "Grounded in supplied cell evidence.",
                        caveat=caveat
                        or "Cooling magnitude is unquantified without local causal/microclimate modelling.",
                    )
                )

    raw_missing = parsed.get("missing_information")
    missing_info = (
        [str(x).strip() for x in raw_missing if isinstance(x, str) and x.strip()]
        if isinstance(raw_missing, list)
        else []
    ) or fallback.missing_information

    raw_next = parsed.get("suggested_next_investigations")
    next_inv = (
        [str(x).strip() for x in raw_next if isinstance(x, str) and x.strip()]
        if isinstance(raw_next, list)
        else []
    ) or fallback.suggested_next_investigations

    if evidence.multi_hazard_context and not any("Stage 12.8" in f for f in findings):
        mh = evidence.multi_hazard_context
        shared_cnt = mh.get("shared_gba_ward_count_on_node")
        shared_txt = (
            f" ({shared_cnt} of 369 GBA wards share this exact ~40 km CAMS grid node)"
            if shared_cnt is not None
            else ""
        )
        comp_shared = (
            " Both compared wards fall inside the SAME coarse CAMS grid node, so regional AQ cannot separate them."
            if mh.get("shared_cams_grid_with_comparison")
            else ""
        )
        findings.append(
            f"Integrated Heat & Air-Quality Context (Stage 12.8): {mh.get('combination_label')}. "
            f"Regional air quality maps to CAMS node {mh.get('cams_grid_node_id')}{shared_txt}.{comp_shared} "
            "No single combined numerical score is calculated because heat (CMIP6/Landsat) and CAMS air quality "
            "differ in spatial resolution and reference period."
        )
        limitations.append(
            "Heat and regional CAMS air-quality dimensions are contextual and non-contemporaneous; "
            "no single combined multi-hazard numerical score is supported, and CAMS-derived Indian AQI is a "
            "CPCB-method-derived AQI estimate (based on CAMS), not an official CPCB ground-station reading."
        )

    if evidence.historical_viirs_heat and not any("VIIRS VNP21A2" in f for f in findings):
        vh = evidence.historical_viirs_heat
        d_c = vh.get("day_lst_median_c")
        n_c = vh.get("night_lst_median_c")
        diff_c = vh.get("day_night_diff_c")
        d_anom = vh.get("day_anomaly_vs_metro_c")
        n_anom = vh.get("night_anomaly_vs_metro_c")
        findings.append(
            f"Historical Observed Day/Night Satellite LST (NASA VIIRS VNP21A2.002, 2021–2025, ~926.6 m native): "
            f"Daytime median {d_c:.2f} °C ({d_anom:+.2f} °C vs. metro median), Nighttime median {n_c:.2f} °C "
            f"({n_anom:+.2f} °C vs. metro median), Day–Night difference {diff_c:.2f} °C "
            f"(valid fractions: day {round((vh.get('day_valid_fraction') or 0)*100)}%, night {round((vh.get('night_valid_fraction') or 0)*100)}%)."
            if (d_c is not None and n_c is not None and diff_c is not None and d_anom is not None and n_anom is not None)
            else "Historical NASA VIIRS VNP21A2.002 day/night LST observations are partially unavailable for this unit."
        )
        limitations.append(
            "VIIRS VNP21A2.002 (~926.6 m native, ~1:30 PM / ~1:30 AM) measures historical radiative surface skin temperature, "
            "NOT 2m air temperature, UTCI, or human thermal comfort; it is distinct from Landsat Track B (~100 m, ~10:30 AM "
            "scene-relative ΔLST) and future CMIP6 climate projections (~4.5 km)."
        )

    if evidence.spatial_heat_analysis and not any("Moran's I" in f for f in findings):
        sh = evidence.spatial_heat_analysis
        mi = sh.get("gba_global_moran_i") or {}
        d_mi = (mi.get("viirs_day_lst_median_c") or {}).get("morans_i")
        n_mi = (mi.get("viirs_night_lst_median_c") or {}).get("morans_i")
        wl = sh.get("ward_lisa_context") or {}
        upu = sh.get("urban_vs_peri_urban_summary") or {}
        lisa_note = ""
        if wl:
            lisa_note = (
                f" This ward's local LISA classification is {wl.get('daytime_lisa_cluster', 'NS')} (daytime) "
                f"and {wl.get('nighttime_lisa_cluster', 'NS')} (nighttime)."
            )
        if d_mi is not None and n_mi is not None:
            findings.append(
                f"Spatially Robust Heat Structure (Stage 16, Global Moran's I across 369 GBA wards): "
                f"Both daytime (I={d_mi:+.2f}) and nighttime (I={n_mi:+.2f}) VIIRS LST are strongly spatially clustered "
                f"(p=0.002, Queen contiguity).{lisa_note} Across the wider metro, outer cropland-dominated areas are "
                f"warmer in daytime ({upu.get('outside_gba_day_median_c')} vs. {upu.get('inside_gba_day_median_c')} °C inside GBA) "
                f"but cooler at night ({upu.get('outside_gba_night_median_c')} vs. {upu.get('inside_gba_night_median_c')} °C inside GBA), "
                f"explaining why built-up associations are strongly positive at night but reverse when pooled with rural cropland in daytime."
            )
        limitations.append(
            "Stage 16 Moran's I, LISA clusters, urban/peri-urban stratifications, and spatial block-bootstrap CIs "
            "describe observational spatial associations only; they do not establish causal effects or predict °C cooling from interventions."
        )

    if evidence.adaptation_decision_intelligence and not any("Stage 17" in f for f in findings):
        adi = evidence.adaptation_decision_intelligence
        regime = adi.get("dominant_thermal_regime")
        top_ivs = adi.get("top_matched_interventions") or []
        top_names = ", ".join(
            f"{iv.get('name')} (suitability={iv.get('suitability')}, confidence={iv.get('confidence')}, feasibility={iv.get('feasibility_proxy')})"
            for iv in top_ivs[:3]
        )
        infra = adi.get("infrastructure_summary") or {}
        findings.append(
            f"Unified Adaptation Decision Synthesis (Stage 17): Thermal regime is '{regime}'. "
            f"Ward contains {infra.get('parks_inside_ward', 0)} mapped parks and {infra.get('healthcare_inside_ward', 0)} healthcare facilities. "
            f"Top rule-based screening hypotheses (not proven cooling effects): {top_names}."
        )
        limitations.append(
            "Stage 17 keeps observations (VIIRS/WorldCover/OSM), projections (CMIP6), normative indices (Stage 7 API), "
            "and rule-based screening hypotheses (Stage 12.7) separate; suitability scores do not predict °C cooling, cost, or site feasibility."
        )

    return AdvisorGroundedAnalysis(
        direct_answer=direct_answer.strip(),
        key_findings=findings,
        evidence_used=fallback.evidence_used,
        adaptation_considerations=validated_adaptations or fallback.adaptation_considerations,
        limitations_and_gaps=limitations,
        missing_information=missing_info,
        suggested_next_investigations=next_inv,
        evidence_epistemic_note=fallback.evidence_epistemic_note,
        confidence_level=conf_level,
        confidence_rationale=conf_rationale,
        citations=fallback.citations,
        reasoning_source=provider_source,
    )
