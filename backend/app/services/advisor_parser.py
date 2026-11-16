import json
import re

from app.models.schemas import AdvisorExtractedInputs
from app.services.llm_client import generate_structured_json, is_llm_configured


KNOWN_PLACE_NAMES = [
    "Whitefield",
    "Pune",
    "Manchester",
    "Mumbai",
    "Bangalore",
    "Bengaluru",
    "Chennai",
    "Hyderabad",
    "Delhi",
    "New Delhi",
    "Kolkata",
    "Ahmedabad",
    "Jaipur",
    "Istanbul",
    "Madrid",
    "Koramangala",
    "Indiranagar",
    "Jayanagar",
    "Hebbal",
    "Electronic City",
    "Bandra",
    "Kadikoy",
    "Chelsea",
    "Brooklyn",
    "London",
    "Toronto",
    "New York",
    "Varanasi",
    "Gurgaon",
    "Gurugram",
    "Noida",
]

PREFERENCE_KEYWORDS = {
    "Asthma / respiratory sensitivity": {
        "health": "respiratory sensitivity",
        "risk": "low",
    },
    "Heat sensitive": {
        "health": "heat sensitivity",
        "risk": "low",
    },
    "Elderly family": {
        "health": "family or elderly sensitivity",
        "risk": "low",
    },
    "Outdoor lifestyle": {
        "lifestyle": "outdoor lifestyle",
    },
    "Walking commute": {
        "lifestyle": "walking commute",
    },
    "Remote work": {
        "lifestyle": "remote work flexibility",
    },
    "Flood risk avoidant": {
        "risk": "low",
    },
    "Prefer cooler cities": {
        "lifestyle": "cooler city preference",
    },
    "Prefer coastal cities": {
        "lifestyle": "coastal preference",
    },
    "Budget sensitive": {
        "lifestyle": "budget sensitivity",
    },
}


def parse_advisor_query(
    query_text: str,
    selected_preferences: list[str],
    current_scenario_state: dict[str, object] | None = None,
) -> AdvisorExtractedInputs:
    text = query_text.strip()
    lower_text = text.lower()
    mentioned_locations = extract_locations(text)
    primary_location = (
        mentioned_locations[0]
        if mentioned_locations
        else str((current_scenario_state or {}).get("location") or "Mumbai")
    )
    comparison_locations = [
        location for location in mentioned_locations[1:] if location != primary_location
    ]
    year = extract_year(lower_text, current_scenario_state)
    warming_level = extract_warming(lower_text, current_scenario_state)
    season = extract_season(lower_text, current_scenario_state)
    health_constraints = extract_health_constraints(lower_text, selected_preferences)
    lifestyle_constraints = extract_lifestyle_constraints(lower_text, selected_preferences)
    relocation_intent = any(
        term in lower_text
        for term in ["move", "relocate", "consider", "instead", "should i live"]
    )
    risk_tolerance = infer_risk_tolerance(lower_text, selected_preferences)

    deterministic = AdvisorExtractedInputs(
        primary_location=primary_location,
        comparison_locations=comparison_locations,
        target_year=year,
        warming_level=warming_level,
        season=season,
        health_constraints=health_constraints,
        lifestyle_constraints=lifestyle_constraints,
        relocation_intent=relocation_intent or bool(comparison_locations),
        risk_tolerance=risk_tolerance,
    )

    if not is_llm_configured() or not text:
        return deterministic

    try:
        return parse_advisor_query_with_llm(
            query_text=text,
            selected_preferences=selected_preferences,
            current_scenario_state=current_scenario_state,
            fallback=deterministic,
        )
    except Exception:
        return deterministic


def parse_advisor_query_with_llm(
    *,
    query_text: str,
    selected_preferences: list[str],
    current_scenario_state: dict[str, object] | None,
    fallback: AdvisorExtractedInputs,
) -> AdvisorExtractedInputs:
    parsed, _source = generate_structured_json(
        system_instruction=(
            "You extract structured climate-query parameters from a user question. "
            "Return ONLY valid JSON with keys: primary_location (string), "
            "comparison_locations (array of strings), target_year (integer 2025..2100), "
            "warming_level (float 1.0..4.0), season ('Summer'|'Monsoon'|'Winter'|'Spring'), "
            "health_constraints (array of strings), lifestyle_constraints (array of strings), "
            "relocation_intent (boolean), risk_tolerance ('low'|'medium'|'high'). "
            "Preserve specific Bengaluru neighborhood names when mentioned (e.g. Whitefield, "
            "Koramangala, Indiranagar, Jayanagar, Hebbal, Electronic City)."
        ),
        user_prompt=json.dumps(
            {
                "query_text": query_text,
                "selected_preferences": selected_preferences,
                "current_scenario_state": current_scenario_state or {},
                "deterministic_hint": fallback.model_dump(),
            },
        ),
        temperature=0.0,
        max_output_tokens=350,
    )

    primary = str(parsed.get("primary_location") or fallback.primary_location).strip()
    raw_comparisons = parsed.get("comparison_locations")
    comparisons = (
        [str(item).strip() for item in raw_comparisons if str(item).strip() and str(item).strip() != primary]
        if isinstance(raw_comparisons, list)
        else list(fallback.comparison_locations)
    )
    for loc in fallback.comparison_locations:
        if loc != primary and loc not in comparisons:
            comparisons.append(loc)

    raw_year = parsed.get("target_year")
    target_year = (
        max(2025, min(2100, int(raw_year)))
        if isinstance(raw_year, (int, float))
        else fallback.target_year
    )
    raw_warming = parsed.get("warming_level")
    warming = (
        max(1.0, min(4.0, float(raw_warming)))
        if isinstance(raw_warming, (int, float))
        else fallback.warming_level
    )
    season_val = str(parsed.get("season") or fallback.season).strip().capitalize()
    if season_val not in {"Summer", "Monsoon", "Winter", "Spring"}:
        season_val = fallback.season

    risk_val = str(parsed.get("risk_tolerance") or fallback.risk_tolerance).strip().lower()
    if risk_val not in {"low", "medium", "high"}:
        risk_val = fallback.risk_tolerance

    health = list(fallback.health_constraints)
    if isinstance(parsed.get("health_constraints"), list):
        for item in parsed["health_constraints"]:
            cleaned = str(item).strip()
            if cleaned and cleaned not in health:
                health.append(cleaned)

    lifestyle = list(fallback.lifestyle_constraints)
    if isinstance(parsed.get("lifestyle_constraints"), list):
        for item in parsed["lifestyle_constraints"]:
            cleaned = str(item).strip()
            if cleaned and cleaned not in lifestyle:
                lifestyle.append(cleaned)

    return AdvisorExtractedInputs(
        primary_location=primary,
        comparison_locations=comparisons,
        target_year=target_year,
        warming_level=warming,
        season=season_val,
        health_constraints=health,
        lifestyle_constraints=lifestyle,
        relocation_intent=bool(parsed.get("relocation_intent")) or fallback.relocation_intent or bool(comparisons),
        risk_tolerance=risk_val,
    )


def extract_locations(query_text: str) -> list[str]:
    locations = []

    for place in KNOWN_PLACE_NAMES:
        if re.search(rf"\b{re.escape(place)}\b", query_text, flags=re.IGNORECASE):
            normalized = {
                "Bengaluru": "Bangalore",
                "New Delhi": "Delhi",
                "Gurugram": "Gurgaon",
            }.get(place, place)

            if normalized not in locations:
                locations.append(normalized)

    return locations


def extract_year(
    lower_text: str,
    current_scenario_state: dict[str, object] | None,
) -> int:
    match = re.search(r"\b(20[2-9][0-9]|2100)\b", lower_text)

    if match:
        return max(2025, min(2100, int(match.group(1))))

    return int((current_scenario_state or {}).get("year") or 2050)


def extract_warming(
    lower_text: str,
    current_scenario_state: dict[str, object] | None,
) -> float:
    match = re.search(r"\+?\s*([1-4](?:\.\d)?)\s*(?:°c|c|degrees|warming)", lower_text)

    if match:
        return max(1.0, min(4.0, float(match.group(1))))

    return float((current_scenario_state or {}).get("warming") or 2.7)


def extract_season(
    lower_text: str,
    current_scenario_state: dict[str, object] | None,
) -> str:
    if "monsoon" in lower_text:
        return "Monsoon"
    if "winter" in lower_text:
        return "Winter"
    if "spring" in lower_text:
        return "Spring"
    if "summer" in lower_text or "heat" in lower_text:
        return "Summer"

    return str((current_scenario_state or {}).get("season") or "Summer")


def extract_health_constraints(
    lower_text: str,
    selected_preferences: list[str],
) -> list[str]:
    constraints = []

    if "asthma" in lower_text or "respiratory" in lower_text:
        constraints.append("respiratory sensitivity")
    if "heat sensitive" in lower_text or "heat-sensitive" in lower_text:
        constraints.append("heat sensitivity")
    if "elderly" in lower_text or "children" in lower_text or "family" in lower_text:
        constraints.append("family or elderly sensitivity")

    for preference in selected_preferences:
        health = PREFERENCE_KEYWORDS.get(preference, {}).get("health")

        if health and health not in constraints:
            constraints.append(health)

    return constraints


def extract_lifestyle_constraints(
    lower_text: str,
    selected_preferences: list[str],
) -> list[str]:
    constraints = []

    if "walk" in lower_text or "commute" in lower_text:
        constraints.append("walking commute")
    if "remote" in lower_text:
        constraints.append("remote work flexibility")
    if "outdoor" in lower_text or "football" in lower_text:
        constraints.append("outdoor lifestyle")
    if "budget" in lower_text:
        constraints.append("budget sensitivity")

    for preference in selected_preferences:
        lifestyle = PREFERENCE_KEYWORDS.get(preference, {}).get("lifestyle")

        if lifestyle and lifestyle not in constraints:
            constraints.append(lifestyle)

    return constraints


def infer_risk_tolerance(lower_text: str, selected_preferences: list[str]) -> str:
    if "avoid" in lower_text or "asthma" in lower_text or "elderly" in lower_text:
        return "low"

    for preference in selected_preferences:
        risk = PREFERENCE_KEYWORDS.get(preference, {}).get("risk")

        if risk:
            return risk

    return "medium"
