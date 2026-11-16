import json
import os
import urllib.error
import urllib.request

from app.models.schemas import ExplanationRequest, ExplanationResponse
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
