import re

from app.models.schemas import (
    AdvisorCitation,
    AdvisorEvidenceBundle,
    AdvisorGroundedAnalysis,
    AdvisorQueryRequest,
    AdvisorResponse,
    AdvisorSystemAudit,
    ExplanationRequest,
    ExplanationResponse,
    RAGQueryRequest,
    RecommendationRequest,
    ScenarioScoreRequest,
)
from app.services.advisor_evidence import (
    AdvisorEvidenceRequest,
    build_advisor_evidence,
)
from app.services.advisor_parser import parse_advisor_query
from app.services.ai_explanation import (
    explain_climate_impact,
    synthesize_grounded_advisor_analysis,
)
from app.services.boundaries import get_region_boundary
from app.services.climate_data.ssp_resolution import resolve_ssp_scenario
from app.services.rag_retrieval import retrieve_climate_knowledge
from app.services.recommendation_engine import evaluate_candidate_location
from app.services.recommendation_engine import generate_recommendations
from app.services.simulation import resolve_location
from app.services.simulation import score_scenario
from app.services.urban_grid import is_bengaluru_pilot_location, normalize_location
from app.services.urban_intelligence import get_urban_intelligence
from app.services.urban_network import haversine_m
from app.services.urban_vulnerability import get_urban_vulnerability


def _detect_comparison_ward_uid(
    query_text: str,
    *,
    primary_ward_uid: str | None,
) -> str | None:
    """Detect a second GBA ward UID or ward name mentioned for cross-ward comparison."""
    if not primary_ward_uid or not query_text:
        return None
    q_lower = query_text.lower()
    primary_norm = primary_ward_uid.strip().lower()

    # 1. Explicit UID pattern (e.g. central_004, east_021, west_089, north_051, south_040)
    uid_matches = re.findall(r"\b(?:central|east|north|south|west)_\d{3}\b", q_lower)
    for m in uid_matches:
        if m != primary_norm:
            return m

    # 2. Only scan ward names when comparison intent is present
    if not any(tok in q_lower for tok in ("compare", "versus", " vs ", "than ", "between ", "which ward")):
        return None
    try:
        from app.services.urban_ward_aggregation import list_urban_wards

        wards = list_urban_wards().wards
    except Exception:
        return None
    # Match longest ward names first to avoid partial substring collisions
    candidates = sorted(
        (w for w in wards if w.gba_ward_uid.lower() != primary_norm and len(w.ward_name) >= 4),
        key=lambda w: -len(w.ward_name),
    )
    for w in candidates:
        if w.ward_name.lower() in q_lower:
            return w.gba_ward_uid
    return None


def answer_advisor_query(payload: AdvisorQueryRequest) -> AdvisorResponse:
    extracted = parse_advisor_query(
        query_text=payload.query_text,
        selected_preferences=payload.selected_preferences,
        current_scenario_state=payload.current_scenario_state,
    )
    location = resolve_location(extracted.primary_location)
    scenario = ScenarioScoreRequest(
        location=location.location_name,
        year=extracted.target_year,
        warmingLevel=extracted.warming_level,
        season=extracted.season,
        timeOfDay="Afternoon",
        overlayTypes=overlay_types_for(extracted),
    )
    score = score_scenario(scenario)
    boundary = get_region_boundary(
        score.location.location_name,
        location_result=score.location,
    )
    evidence_package = dict(score.ai_evidence_package or {})
    is_bengaluru_context = bool(
        payload.h3_cell_id
        or payload.ward_uid
        or payload.admin_unit_id
        or payload.neighbourhood
        or is_bengaluru_pilot_location(normalize_location(extracted.primary_location))
        or is_bengaluru_pilot_location(normalize_location(score.location.location_name))
    )
    is_structured_urban_query = bool(
        is_bengaluru_context
        and not extracted.relocation_intent
        and not extracted.comparison_locations
        and (
            payload.h3_cell_id is not None
            or payload.ward_uid is not None
            or payload.admin_unit_id is not None
            or payload.neighbourhood is not None
            or payload.ssp_scenario is not None
            or payload.comparison_scenario is not None
        )
    )

    urban_h3_evidence = (
        None
        if is_structured_urban_query
        else build_bengaluru_h3_advisor_evidence(
            extracted=extracted,
            location=score.location,
        )
    )
    if urban_h3_evidence is not None:
        evidence_package["urban_h3_evidence"] = urban_h3_evidence
    rag_response = retrieve_climate_knowledge(
        RAGQueryRequest(
            query=payload.query_text,
            location=score.location.location_name,
            climate_region_type=score.climate_region_type,
            season=extracted.season,
            hazard_types=[
                score.heat_risk,
                score.flood_risk,
                score.outdoor_comfort,
                score.dominant_risk_driver,
                *extracted.health_constraints,
                *extracted.lifestyle_constraints,
            ],
            max_chunks=4,
        ),
    )

    structured_evidence_dict: dict[str, object] | None = None
    grounded_analysis: AdvisorGroundedAnalysis | None = None
    if is_bengaluru_context:
        detected_ssps = _extract_ssp_mentions(payload.query_text)
        req_ssp = payload.ssp_scenario or (detected_ssps[0] if detected_ssps else "ssp245")
        comp_ssp = payload.comparison_scenario or (
            detected_ssps[1] if len(detected_ssps) >= 2 else None
        )
        req_year = payload.target_year or int(extracted.target_year)
        comp_year = payload.comparison_year or (req_year if comp_ssp else None)
        ev_obj = build_advisor_evidence(
            AdvisorEvidenceRequest(
                h3_cell_id=payload.h3_cell_id,
                ward_uid=payload.ward_uid,
                comparison_ward_uid=payload.comparison_ward_uid
                or _detect_comparison_ward_uid(
                    payload.query_text,
                    primary_ward_uid=payload.ward_uid,
                ),
                admin_level=payload.admin_level,
                admin_unit_id=payload.admin_unit_id,
                comparison_admin_unit_id=payload.comparison_admin_unit_id,
                neighbourhood=payload.neighbourhood
                or (
                    extracted.primary_location
                    if not payload.h3_cell_id
                    and not payload.ward_uid
                    and not payload.admin_unit_id
                    else None
                ),
                latitude=payload.latitude,
                longitude=payload.longitude,
                requested_aggregation=(
                    "ward"
                    if payload.ward_uid
                    else (
                        "admin_unit"
                        if payload.admin_unit_id and payload.admin_level
                        else payload.requested_aggregation
                    )
                ),
                scenario=req_ssp,
                warming_level=(
                    None
                    if payload.ssp_scenario or detected_ssps
                    else float(extracted.warming_level)
                ),
                climate_model=payload.climate_model,
                year=req_year,
                month=payload.month,
                season=str(extracted.season).lower(),
                comparison_scenario=comp_ssp,
                comparison_year=comp_year,
                comparison_month=payload.comparison_month,
                include_live_environment=payload.include_live_environment,
            )
        )
        structured_evidence_dict = ev_obj.model_dump()
        grounded_analysis = synthesize_grounded_advisor_analysis(
            query_text=payload.query_text,
            evidence=ev_obj,
            retrieved_knowledge=rag_response.chunks,
        )

    if is_structured_urban_query and grounded_analysis is not None:
        explanation = ExplanationResponse(
            human_summary=grounded_analysis.direct_answer,
            commute_impact=(
                "Evaluated via grounded Bengaluru H3 r8 evidence; "
                "see key_findings and evidence_used for details."
            ),
            outdoor_activity_impact=(
                "Daytime Track B ΔLST measures surface temperature anomaly, "
                "not 2m air temperature or UTCI."
            ),
            nighttime_recovery=(
                "Nighttime thermal recovery depends on CMIP6 Tmin and local urban context; "
                "see supporting evidence."
            ),
            vulnerable_groups_note=(
                "Population density is contextual and does not measure individual heat exposure."
            ),
            confidence_note=grounded_analysis.confidence_rationale or "Grounded in Bengaluru evidence.",
            explanation_source=grounded_analysis.reasoning_source,
        )
        recommendation_model_name = "skipped_for_structured_urban_query"
        recommendation_summary = (
            "Relocation screening skipped because this query targets grounded Bengaluru "
            "urban-climate intelligence rather than cross-city relocation."
        )
        suggested_comparisons = []
        fallback_locations = []
    else:
        recommendation_request = recommendation_request_for(
            extracted.primary_location,
            extracted,
        )
        recommendations = generate_recommendations(recommendation_request)
        explanation = explain_climate_impact(
            ExplanationRequest(
                location=score.location.location_name,
                region=score.location.region,
                climate_region_type=score.climate_region_type,
                year=extracted.target_year,
                warming_level=extracted.warming_level,
                season=extracted.season,
                time_of_day="Afternoon",
                livability_score=score.livability_score,
                heat_risk=score.heat_risk,
                flood_risk=score.flood_risk,
                outdoor_comfort=score.outdoor_comfort,
                dominant_risk_driver=score.dominant_risk_driver,
                user_query=payload.query_text,
                retrieved_knowledge=rag_response.chunks,
                rag_grounding_summary=rag_response.grounding_summary,
                evidence_package=evidence_package,
            ),
        )
        if grounded_analysis is None:
            grounded_analysis = AdvisorGroundedAnalysis(
                direct_answer=explanation.human_summary,
                key_findings=key_risks_for(score, extracted, urban_h3_evidence=None),
                evidence_used=[],
                adaptation_considerations=[],
                limitations_and_gaps=[
                    "High-resolution H3 r8 Track B ΔLST and packaged 4-SSP Bengaluru CMIP6 "
                    "evidence are currently available for Bengaluru only; this response uses "
                    "global regional scenario scoring.",
                ],
                confidence_level="low",
                confidence_rationale="Outside the Bengaluru high-resolution pilot scope.",
                citations=[
                    AdvisorCitation(
                        title=c.title,
                        publisher=c.publisher or c.source.publisher,
                        year=c.publication_year or c.source.year,
                        url=c.source_url or c.source.url,
                        source_type="retrieved_knowledge",
                    )
                    for c in rag_response.chunks[:4]
                ],
                reasoning_source=explanation.explanation_source,
            )
        comparison_locations = extracted.comparison_locations
        recommendation_pool = [
            *recommendations.recommended_regions,
            *recommendations.fallback_alternatives,
        ]
        comparison_recommendations = [
            region
            for region in recommendation_pool
            if region.location_name in comparison_locations
        ]
        comparison_names = {region.location_name.lower() for region in comparison_recommendations}
        for location_name in comparison_locations:
            if location_name.lower() not in comparison_names:
                comparison_recommendations.append(
                    evaluate_candidate_location(location_name, recommendation_request),
                )
        suggested_comparisons = comparison_recommendations or recommendations.recommended_regions[:3]
        recommendation_model_name = recommendations.recommendation_model
        recommendation_summary = recommendations.explanation_summary
        fallback_locations = recommendations.fallback_alternatives

    return AdvisorResponse(
        interpreted_query=build_interpreted_query(payload.query_text, extracted),
        extracted_inputs=extracted,
        extracted_constraints=extracted_constraints_for(extracted),
        primary_location_score=score,
        evidence_bundle=evidence_bundle_for(score, boundary_source=boundary.boundary_source),
        system_audit=system_audit_for(
            score=score,
            rag_response=rag_response,
            recommendation_model=recommendation_model_name,
            boundary_source=boundary.boundary_source,
        ),
        retrieved_knowledge=rag_response.chunks,
        rag_grounding_summary=rag_response.grounding_summary,
        raw_feature_summary=raw_feature_summary_for(evidence_package),
        component_indices=score.component_indices,
        final_scores=final_scores_for(evidence_package, score),
        evidence_quality=evidence_quality_for(
            evidence_package=evidence_package,
            boundary_source=boundary.boundary_source,
            boundary_name=boundary.boundary_name,
            rag_response=rag_response,
        ),
        retrieved_evidence_summary=rag_response.grounding_summary,
        numeric_evidence=numeric_evidence_for(
            evidence_package,
            score,
            urban_h3_evidence=urban_h3_evidence,
        ),
        urban_h3_evidence=urban_h3_evidence,
        structured_evidence=structured_evidence_dict,
        grounded_analysis=grounded_analysis,
        direct_answer=grounded_analysis.direct_answer if grounded_analysis else None,
        key_findings=grounded_analysis.key_findings if grounded_analysis else [],
        evidence_used=grounded_analysis.evidence_used if grounded_analysis else [],
        adaptation_considerations=(
            grounded_analysis.adaptation_considerations if grounded_analysis else []
        ),
        limitations_and_gaps=(
            grounded_analysis.limitations_and_gaps if grounded_analysis else []
        ),
        confidence_level=(
            grounded_analysis.confidence_level if grounded_analysis else None
        ),
        citations=grounded_analysis.citations if grounded_analysis else [],
        model_outputs=model_outputs_for(score),
        retrieved_context=retrieved_context_for(rag_response),
        ai_reasoning=ai_reasoning_for(
            explanation=explanation,
            evidence_package=evidence_package,
            rag_response=rag_response,
        ),
        recommendation_summary=recommendation_summary,
        key_risks=key_risks_for(score, extracted, urban_h3_evidence=urban_h3_evidence),
        suggested_comparison_locations=suggested_comparisons,
        comparison_candidates=suggested_comparisons,
        fallback_locations=fallback_locations,
        human_explanation=explanation,
        confidence_note=confidence_note_for(
            extracted,
            payload,
            urban_h3_evidence=urban_h3_evidence,
        ),
    )


def system_audit_for(
    *,
    score,
    rag_response,
    recommendation_model: str,
    boundary_source: str | None = None,
) -> AdvisorSystemAudit:
    fallback_notes = []

    if score.raster_sample is None or score.raster_sample.is_fallback:
        fallback_notes.append("Climate raster sample used fallback mode.")
    if not score.model_version:
        fallback_notes.append("ML model artifact was unavailable; formula fallback used.")
    if not rag_response.chunks:
        fallback_notes.append("No RAG chunks retrieved.")
    if boundary_source in {None, "simulated", "simulated_fallback"}:
        fallback_notes.append("Boundary lookup used simulated fallback geometry.")

    return AdvisorSystemAudit(
        geocoder_provider=score.location.geocoder_provider,
        climate_data_mode=score.data_evidence.data_mode,
        ml_model_version=score.model_version,
        ml_scoring_source=score.scoring_source,
        rag_retrieval_mode=rag_response.retrieval_mode,
        rag_chunk_count=len(rag_response.chunks),
        recommendation_model=recommendation_model,
        fallback_notes=fallback_notes,
    )


def evidence_bundle_for(score, boundary_source: str | None = None) -> AdvisorEvidenceBundle:
    evidence = score.data_evidence
    habitability_component = score.component_indices.get("future_habitability")
    thermal_component = score.component_indices.get("thermal_stress")

    return AdvisorEvidenceBundle(
        model_version=score.model_version,
        scoring_source=score.scoring_source,
        model_confidence=score.model_confidence,
        model_inputs_used=score.model_inputs_used,
        climate_data_mode=evidence.data_mode,
        climate_source_label=evidence.source_label,
        climate_source_confidence=evidence.confidence,
        sampled_variable=evidence.sampled_variable,
        sampled_value=evidence.sampled_value,
        sampled_unit=evidence.sampled_unit,
        grid_cell_id=evidence.grid_cell_id,
        boundary_source=boundary_source,
        explanation_grounding=(
            f"Advisor explanation is grounded in backend scenario score "
            f"{score.livability_score}/100, {score.heat_risk.lower()} heat risk, "
            f"{score.flood_risk.lower()} flood risk, model "
            f"{score.model_version or 'formula fallback'}, and "
            f"{evidence.source_label}. Component evidence includes "
            f"future habitability "
            f"{habitability_component.score if habitability_component else 'n/a'}/100 "
            f"and thermal stress "
            f"{thermal_component.score if thermal_component else 'n/a'}/100."
        ),
    )


def extracted_constraints_for(extracted) -> dict[str, object]:
    return {
        "primary_location": extracted.primary_location,
        "comparison_locations": extracted.comparison_locations,
        "target_year": extracted.target_year,
        "warming_level": extracted.warming_level,
        "season": extracted.season,
        "health_constraints": extracted.health_constraints,
        "lifestyle_constraints": extracted.lifestyle_constraints,
        "relocation_intent": extracted.relocation_intent,
        "risk_tolerance": extracted.risk_tolerance,
    }


def raw_feature_summary_for(evidence_package: dict[str, object]) -> dict[str, object]:
    climate_features = dict(evidence_package.get("raw_climate_features", {}))
    environmental_features = dict(evidence_package.get("environmental_features", {}))
    socioeconomic_features = dict(evidence_package.get("socioeconomic_features", {}))

    return {
        "climate_feature_count": len(climate_features),
        "environmental_feature_count": len(environmental_features),
        "socioeconomic_feature_count": len(socioeconomic_features),
        "climate_features": climate_features,
        "environmental_features": environmental_features,
        "socioeconomic_features": socioeconomic_features,
    }


def final_scores_for(evidence_package: dict[str, object], score) -> dict[str, object]:
    packaged_scores = evidence_package.get("final_scores")
    if isinstance(packaged_scores, dict) and packaged_scores:
        return packaged_scores

    return {
        "livability_score": score.livability_score,
        "heat_risk": score.heat_risk,
        "flood_risk": score.flood_risk,
        "outdoor_comfort": score.outdoor_comfort,
        "dominant_risk_driver": score.dominant_risk_driver,
    }


def evidence_quality_for(
    *,
    evidence_package: dict[str, object],
    boundary_source: str | None,
    boundary_name: str | None,
    rag_response,
) -> dict[str, object]:
    package_confidence = evidence_package.get("confidence")
    fallback_flags = evidence_package.get("fallback_flags")

    return {
        "numeric_evidence_confidence": package_confidence,
        "fallback_flags": fallback_flags,
        "boundary_source": boundary_source,
        "boundary_name": boundary_name,
        "rag_retrieval_mode": rag_response.retrieval_mode,
        "rag_chunk_count": len(rag_response.chunks),
        "rag_metadata": rag_response.metadata,
    }


def numeric_evidence_for(
    evidence_package: dict[str, object],
    score,
    *,
    urban_h3_evidence: dict[str, object] | None = None,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "location_metadata": evidence_package.get("location_metadata", {}),
        "scenario_inputs": evidence_package.get("scenario_inputs", {}),
        "raw_feature_summary": raw_feature_summary_for(evidence_package),
        "component_indices": {
            name: component.model_dump()
            for name, component in score.component_indices.items()
        },
        "final_scores": final_scores_for(evidence_package, score),
        "data_sources_used": evidence_package.get("data_sources_used", []),
    }
    if urban_h3_evidence is not None:
        payload["urban_h3_evidence"] = urban_h3_evidence
    return payload


def model_outputs_for(score) -> dict[str, object]:
    return {
        "scoring_source": score.scoring_source,
        "model_version": score.model_version,
        "model_confidence": score.model_confidence,
        "feature_schema_version": score.feature_schema_version,
        "model_inputs_used": score.model_inputs_used,
        "score_breakdown": score.score_breakdown.model_dump(),
        "dominant_risk_driver": score.dominant_risk_driver,
    }


def retrieved_context_for(rag_response) -> dict[str, object]:
    return {
        "retrieval_mode": rag_response.retrieval_mode,
        "grounding_summary": rag_response.grounding_summary,
        "metadata": rag_response.metadata,
        "chunks": [
            {
                "chunk_id": chunk.chunk_id,
                "title": chunk.title,
                "hazard": chunk.hazard,
                "geography": chunk.geography,
                "climate_variable": chunk.climate_variable,
                "time_horizon": chunk.time_horizon,
                "publisher": chunk.publisher or chunk.source.publisher,
                "source_url": chunk.source_url or chunk.source.url,
                "publication_year": chunk.publication_year or chunk.source.year,
                "credibility_tier": chunk.credibility_tier,
                "tags": chunk.tags,
                "metadata": chunk.metadata,
                "relevance_score": chunk.relevance_score,
            }
            for chunk in rag_response.chunks
        ],
    }


def ai_reasoning_for(
    *,
    explanation,
    evidence_package: dict[str, object],
    rag_response,
) -> dict[str, object]:
    return {
        "guardrail": evidence_package.get(
            "guardrail",
            "Use backend-computed values only; do not invent climate numbers.",
        ),
        "explanation_source": explanation.explanation_source,
        "uses_numeric_evidence": bool(evidence_package),
        "uses_retrieved_context": bool(rag_response.chunks),
        "reasoning_summary": (
            "The advisor combines parsed user constraints, backend scenario scores, "
            "component indices, model outputs, and retrieved climate context before "
            "generating the final explanation."
        ),
    }


def recommendation_request_for(
    current_location: str,
    extracted,
) -> RecommendationRequest:
    health_constraints = set(extracted.health_constraints)
    lifestyle_constraints = set(extracted.lifestyle_constraints)

    return RecommendationRequest(
        current_location=current_location,
        target_year=extracted.target_year,
        warming_tolerance=extracted.warming_level,
        heat_sensitivity=82 if "heat sensitivity" in health_constraints else 58,
        respiratory_sensitivity=86
        if "respiratory sensitivity" in health_constraints
        else 42,
        flood_risk_tolerance=28 if extracted.risk_tolerance == "low" else 52,
        outdoor_lifestyle_preference=78
        if "outdoor lifestyle" in lifestyle_constraints
        else 52,
        urban_vs_quieter_preference="balanced",
        coastal_preference=(
            "coastal"
            if "coastal preference" in lifestyle_constraints
            else "inland"
            if extracted.risk_tolerance == "low"
            else "neutral"
        ),
        family_elderly_sensitivity=82
        if "family or elderly sensitivity" in health_constraints
        else 44,
        remote_work_flexibility=78
        if "remote work flexibility" in lifestyle_constraints
        else 46,
    )


def overlay_types_for(extracted) -> list[str]:
    overlays = ["Heat Risk"]

    if extracted.risk_tolerance == "low" or extracted.season == "Monsoon":
        overlays.append("Flood Risk")
    if "respiratory sensitivity" in extracted.health_constraints:
        overlays.append("Air Quality")
    if "outdoor lifestyle" in extracted.lifestyle_constraints:
        overlays.append("Outdoor Comfort")

    return overlays


def key_risks_for(
    score,
    extracted,
    *,
    urban_h3_evidence: dict[str, object] | None = None,
) -> list[str]:
    risks = [
        f"{score.heat_risk} heat risk by {extracted.target_year}",
        f"{score.flood_risk} flood exposure under {extracted.season.lower()} conditions",
        f"{score.outdoor_comfort} outdoor comfort at +{extracted.warming_level:.1f}C",
    ]

    if urban_h3_evidence and isinstance(urban_h3_evidence.get("focal_cell"), dict):
        focal = urban_h3_evidence["focal_cell"]
        comp = focal.get("composite_heat_vulnerability") or {}
        if isinstance(comp, dict) and isinstance(comp.get("score"), (int, float)):
            risks.append(
                f"Focal Bengaluru H3 cell {focal.get('h3_cell_id')} composite thermal vulnerability: "
                f"{comp['score']:.1f}/100 ({comp.get('label')})",
            )
        biomet = focal.get("biometeorology") or {}
        if isinstance(biomet, dict) and not biomet.get("unavailable"):
            utci_eff = biomet.get("utci_cell_effective_c")
            wb = biomet.get("wet_bulb_temperature_c")
            if isinstance(utci_eff, (int, float)) and isinstance(wb, (int, float)):
                risks.append(
                    f"Outdoor biometeorology: Effective UTCI {utci_eff:.1f}°C "
                    f"({biomet.get('utci_stress_category')}), Wet-Bulb {wb:.1f}°C",
                )
        living = focal.get("living_room_simulation") or {}
        if isinstance(living, dict) and not living.get("unavailable"):
            archetypes = living.get("archetypes") or {}
            rcc = archetypes.get("top_floor_uninsulated_rcc") if isinstance(archetypes, dict) else None
            if isinstance(rcc, dict) and isinstance(rcc.get("peak_indoor_operative_temp_c"), (int, float)):
                risks.append(
                    f"Top-floor RCC living-room peak without AC: {rcc['peak_indoor_operative_temp_c']:.1f}°C "
                    f"({rcc.get('sleep_disruption_hours_above_26c', 0):.1f} hrs/night >26°C; "
                    f"BCARP cool-roof saves -{living.get('cool_roof_savings_c', 2.5):.1f}°C)",
                )

    if "respiratory sensitivity" in extracted.health_constraints:
        risks.append(f"{score.air_quality_proxy} air-quality proxy matters for asthma risk")
    if extracted.relocation_intent:
        risks.append("Relocation comparison requested; cooler or more resilient regions are ranked.")

    return risks


def build_interpreted_query(query_text: str, extracted) -> str:
    return (
        f"Assess {extracted.primary_location} for {extracted.target_year}, "
        f"+{extracted.warming_level:.1f}C, {extracted.season.lower()} conditions"
        f"{' with relocation comparison' if extracted.relocation_intent else ''}."
    )


def confidence_note_for(
    extracted,
    payload: AdvisorQueryRequest,
    *,
    urban_h3_evidence: dict[str, object] | None = None,
) -> str:
    missing = []

    if not extracted.primary_location:
        missing.append("primary location")
    if not payload.query_text.strip():
        missing.append("query text")

    if missing:
        return (
            "Confidence is medium-low because the advisor had to infer "
            f"{', '.join(missing)} from defaults."
        )

    h3_suffix = ""
    if urban_h3_evidence is not None:
        caveats = urban_h3_evidence.get("uncertainty_and_caveats")
        first_caveat = caveats[0] if isinstance(caveats, list) and caveats else ""
        h3_suffix = (
            f" Bengaluru H3 pilot evidence ({urban_h3_evidence.get('cell_count_evaluated', 0)} "
            f"cells at r{urban_h3_evidence.get('h3_resolution', 6)}) is attached."
            f"{' ' + str(first_caveat) if first_caveat else ''}"
        )

    return (
        "Confidence is medium: v1 uses deterministic parsing, real geocoding where "
        "available, trained ML scoring when the model artifact is present, and "
        "template/LLM explanations grounded in backend-computed values."
        f"{h3_suffix}"
    )


def build_bengaluru_h3_advisor_evidence(
    *,
    extracted,
    location,
    h3_resolution: int = 6,
    limit: int = 160,
) -> dict[str, object] | None:
    primary_norm = normalize_location(extracted.primary_location)
    loc_norm = normalize_location(location.location_name)
    if not (
        is_bengaluru_pilot_location(primary_norm)
        or is_bengaluru_pilot_location(loc_norm)
    ):
        return None

    scenario_code = resolve_ssp_scenario(
        warming_level=float(extracted.warming_level),
    ).scenario
    intel = get_urban_intelligence(
        location=extracted.primary_location,
        year=int(extracted.target_year),
        scenario=scenario_code,
        warming_level=float(extracted.warming_level),
        season=str(extracted.season).lower(),
        resolution=h3_resolution,
        limit=limit,
    )
    vuln = get_urban_vulnerability(
        location=extracted.primary_location,
        year=int(extracted.target_year),
        scenario=scenario_code,
        warming_level=float(extracted.warming_level),
        season=str(extracted.season).lower(),
        resolution=h3_resolution,
        limit=limit,
    )

    if not vuln.supported or not vuln.cells:
        return None

    intel_by_id = {cell.h3_cell_id: cell for cell in intel.cells}
    target_lat = float(location.latitude)
    target_lon = float(location.longitude)

    focal_vuln = min(
        vuln.cells,
        key=lambda c: haversine_m(
            target_lat,
            target_lon,
            c.centroid_latitude,
            c.centroid_longitude,
        ),
    )
    focal_intel = intel_by_id.get(focal_vuln.h3_cell_id)
    focal_dist_km = round(
        haversine_m(
            target_lat,
            target_lon,
            focal_vuln.centroid_latitude,
            focal_vuln.centroid_longitude,
        )
        / 1000.0,
        2,
    )

    scored_cells = [
        c
        for c in vuln.cells
        if not c.composite_heat_vulnerability.unavailable
        and c.composite_heat_vulnerability.score is not None
    ]
    sorted_by_vuln = sorted(
        scored_cells,
        key=lambda c: float(c.composite_heat_vulnerability.score or 0.0),
    )
    lowest_cells = [
        summarize_ranked_h3_cell(c, intel_by_id.get(c.h3_cell_id))
        for c in sorted_by_vuln[:3]
    ]
    highest_cells = [
        summarize_ranked_h3_cell(c, intel_by_id.get(c.h3_cell_id))
        for c in reversed(sorted_by_vuln[-3:])
    ]

    comparison_focal_cells = []
    for comp_loc in extracted.comparison_locations:
        comp_norm = normalize_location(comp_loc)
        if not is_bengaluru_pilot_location(comp_norm):
            continue
        resolved_comp = resolve_location(comp_loc)
        comp_vuln = min(
            vuln.cells,
            key=lambda c: haversine_m(
                float(resolved_comp.latitude),
                float(resolved_comp.longitude),
                c.centroid_latitude,
                c.centroid_longitude,
            ),
        )
        comp_intel = intel_by_id.get(comp_vuln.h3_cell_id)
        comparison_focal_cells.append(
            {
                "locality": comp_loc,
                "h3_cell_id": comp_vuln.h3_cell_id,
                "centroid_latitude": comp_vuln.centroid_latitude,
                "centroid_longitude": comp_vuln.centroid_longitude,
                "composite_heat_vulnerability": comp_vuln.composite_heat_vulnerability.model_dump(),
                "biometeorology": (
                    comp_vuln.biometeorology.model_dump()
                    if comp_vuln.biometeorology
                    else None
                ),
                "living_room_simulation": (
                    comp_vuln.living_room_simulation.model_dump()
                    if comp_vuln.living_room_simulation
                    else None
                ),
                "raw_measurements": extract_focal_raw_measurements(comp_intel),
            },
        )

    return {
        "pilot_city": "Bengaluru",
        "queried_locality": extracted.primary_location,
        "resolved_coordinates": {
            "latitude": target_lat,
            "longitude": target_lon,
        },
        "h3_resolution": vuln.h3_resolution or h3_resolution,
        "climate_native_resolution": vuln.climate_native_resolution,
        "resolved_climate_period": vuln.resolved_climate_period,
        "scenario": scenario_code,
        "cell_count_evaluated": vuln.cell_count,
        "data_quality": vuln.data_quality,
        "focal_cell": {
            "h3_cell_id": focal_vuln.h3_cell_id,
            "centroid_latitude": focal_vuln.centroid_latitude,
            "centroid_longitude": focal_vuln.centroid_longitude,
            "distance_to_query_km": focal_dist_km,
            "completeness": focal_vuln.completeness.model_dump(),
            "composite_heat_vulnerability": focal_vuln.composite_heat_vulnerability.model_dump(),
            "biometeorology": (
                focal_vuln.biometeorology.model_dump()
                if focal_vuln.biometeorology
                else None
            ),
            "living_room_simulation": (
                focal_vuln.living_room_simulation.model_dump()
                if focal_vuln.living_room_simulation
                else None
            ),
            "component_indices": {
                "heat_hazard_index": focal_vuln.heat_hazard_index.model_dump(),
                "heat_sensitivity_proxy_index": focal_vuln.heat_sensitivity_proxy_index.model_dump(),
                "green_cooling_capacity_index": focal_vuln.green_cooling_capacity_index.model_dump(),
                "network_accessibility_index": focal_vuln.network_accessibility_index.model_dump(),
                "population_exposure_index": focal_vuln.population_exposure_index.model_dump(),
                "flood_hazard_index": focal_vuln.flood_hazard_index.model_dump(),
            },
            "raw_measurements": extract_focal_raw_measurements(focal_intel),
        },
        "comparison_focal_cells": comparison_focal_cells,
        "city_distribution_summary": (
            vuln.coverage_summary.model_dump() if vuln.coverage_summary else {}
        ),
        "lowest_vulnerability_cells": lowest_cells,
        "highest_vulnerability_cells": highest_cells,
        "data_sources_and_provenance": {
            "climate": "WorldClim v2.1 CMIP6 (2.5 arc-minutes native resolution)",
            "land_cover": "ESA WorldCover 2021 v200 (10m native resolution, full zonal pixel aggregation)",
            "street_network": "OpenStreetMap / OSMnx walking network (persisted GraphML v1, geodesic POI distance)",
            "population": "WorldPop 2020 baseline (~100m native resolution; marked unavailable if local raster is absent)",
        },
        "uncertainty_and_caveats": [
            "H3 is an analytical join grid and does not increase the 2.5-arc-minute native spatial resolution of WorldClim CMIP6 projections.",
            "Flood hazard is marked unavailable at H3 scale because macro-scale precipitation alone is not a hydrological flood-inundation map.",
            "Hospital and park accessibility distances in v1 use straight-line geodesic distance, not walking-network route distance.",
            *vuln.warnings,
        ],
    }


def extract_focal_raw_measurements(focal_intel) -> dict[str, object]:
    if focal_intel is None:
        return {}
    env = focal_intel.environment
    clim = focal_intel.climate
    net = focal_intel.network
    pop = focal_intel.population
    return {
        "future_tmax_c": clim.future_tmax_c.value if clim and clim.future_tmax_c else None,
        "future_tmin_c": clim.future_tmin_c.value if clim and clim.future_tmin_c else None,
        "future_precipitation_mm": (
            clim.future_precipitation_mm.value
            if clim and clim.future_precipitation_mm
            else None
        ),
        "green_cover_fraction": (
            env.green_cover_fraction.value if env and env.green_cover_fraction else None
        ),
        "built_up_fraction": (
            env.built_up_fraction.value if env and env.built_up_fraction else None
        ),
        "dominant_land_cover": (
            env.dominant_land_cover.value if env and env.dominant_land_cover else None
        ),
        "road_density": net.road_density if net else None,
        "network_connectivity_score": net.network_connectivity_score if net else None,
        "nearest_hospital_distance_m": net.nearest_hospital_distance_m if net else None,
        "nearest_park_distance_m": net.nearest_park_distance_m if net else None,
        "distance_method": net.distance_method if net else None,
        "population_density_per_km2": (
            pop.population_density_per_km2.value
            if pop
            and pop.population_density_per_km2
            and not pop.population_density_per_km2.unavailable
            else None
        ),
        "estimated_population": (
            pop.estimated_population.value
            if pop
            and pop.estimated_population
            and not pop.estimated_population.unavailable
            else None
        ),
    }


def summarize_ranked_h3_cell(vuln_cell, intel_cell) -> dict[str, object]:
    env = intel_cell.environment if intel_cell else None
    return {
        "h3_cell_id": vuln_cell.h3_cell_id,
        "centroid_latitude": vuln_cell.centroid_latitude,
        "centroid_longitude": vuln_cell.centroid_longitude,
        "composite_heat_vulnerability_score": vuln_cell.composite_heat_vulnerability.score,
        "composite_label": vuln_cell.composite_heat_vulnerability.label,
        "heat_sensitivity_score": vuln_cell.heat_sensitivity_proxy_index.score,
        "green_cooling_capacity_score": vuln_cell.green_cooling_capacity_index.score,
        "green_cover_fraction": (
            env.green_cover_fraction.value if env and env.green_cover_fraction else None
        ),
        "built_up_fraction": (
            env.built_up_fraction.value if env and env.built_up_fraction else None
        ),
    }


def _extract_ssp_mentions(query_text: str) -> list[str]:
    """Detect ordered unique CMIP6 SSP references such as 'SSP1-2.6' or 'ssp585'."""
    matches = re.findall(r"\bssp[\s_-]?([1235])[\s._-]?([2478])[\s._-]?([056])\b", query_text.lower())
    seen: list[str] = []
    for d1, d2, d3 in matches:
        code = f"ssp{d1}{d2}{d3}"
        if code in {"ssp126", "ssp245", "ssp370", "ssp585"} and code not in seen:
            seen.append(code)
    return seen
