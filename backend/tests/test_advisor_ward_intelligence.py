"""Offline unit tests for Stage 6E: Ward-aware AI Advisor and Neighbourhood Intelligence."""

from __future__ import annotations

from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.models.schemas import AdvisorQueryRequest, KnowledgeChunk, KnowledgeSource
from app.services.advisor_engine import answer_advisor_query
from app.services.advisor_evidence import (
    AdvisorEvidenceRequest,
    build_advisor_evidence,
)
from app.services.ai_explanation import deterministic_grounded_analysis
from app.services.urban_ward_aggregation import WardNotFoundError


class _Obj(SimpleNamespace):
    def model_dump(self, **kwargs: object) -> dict[str, object]:
        def _convert(v: object) -> object:
            if isinstance(v, _Obj):
                return v.model_dump()
            if isinstance(v, list):
                return [_convert(x) for x in v]
            if isinstance(v, dict):
                return {k: _convert(val) for k, val in v.items()}
            return v

        return {k: _convert(val) for k, val in vars(self).items()}


def _make_metric(
    value: float | None,
    *,
    coverage: float = 1.0,
    completeness: str = "complete",
    contrib: int = 4,
    missing: int = 0,
    ensemble_min: float | None = None,
    ensemble_max: float | None = None,
) -> _Obj:
    return _Obj(
        value=value,
        valid_area_coverage_fraction=coverage,
        completeness_status=completeness,
        contributing_cell_count=contrib,
        missing_cell_count=missing,
        ensemble_min=ensemble_min,
        ensemble_max=ensemble_max,
    )


def _mock_ward_detail(
    *,
    ward_uid: str = "central_001",
    ward_name: str = "Shivajinagar",
    corporation: str = "Central",
    area_km2: float = 1.25,
    h3_count: int = 4,
    is_small_ward: bool = False,
    partial_accessibility: bool = False,
    unavailable_lst: bool = False,
    tmax_c: float = 36.2,
    ssp: str = "ssp245",
) -> _Obj:
    warning = (
        f"Ward area ({area_km2:.2f} km²) is smaller than a typical H3 resolution-8 cell (~0.74 km²); "
        "metrics represent area-weighted H3 r8 aggregates, not sub-ward measurements."
        if is_small_ward
        else None
    )
    return _Obj(
        ward=_Obj(
            gba_ward_uid=ward_uid,
            ward_name=ward_name,
            corporation=corporation,
            ward_no_in_corp=1,
            ward_area_km2=area_km2,
            intersecting_h3_cell_count=h3_count,
            is_small_ward_sub_h3_r8=is_small_ward,
            underlying_resolution_warning=warning,
            assembly_constituency="Shivajinagar",
            zone_name="East",
            centroid_latitude=12.9857,
            centroid_longitude=77.6057,
        ),
        underlying_resolution_warning=warning,
        metrics=_Obj(
            track_b_lst=_Obj(
                predicted_delta_lst_c=(
                    _make_metric(None, coverage=0.0, completeness="unavailable", contrib=0, missing=h3_count)
                    if unavailable_lst
                    else _make_metric(2.15, coverage=1.0, completeness="complete", contrib=h3_count, missing=0)
                ),
                tree_cover_fraction=_make_metric(0.11, contrib=h3_count),
                built_up_fraction=_make_metric(0.82, contrib=h3_count),
                water_fraction=_make_metric(0.01, contrib=h3_count),
                model_version="track_b_static_v1",
                model_sha256="abc123def456",
            ),
            cmip6=_Obj(
                scenario=ssp,
                resolved_ssp=ssp,
                ssp_label=ssp.upper(),
                resolved_climate_period="2041-2060",
                month=4,
                model="ensemble_median",
                is_ensemble=True,
                gcm_count=3,
                models_used=["MPI-ESM1-2-HR", "MIROC6", "CNRM-CM6-1"],
                native_resolution="2.5 arc-minutes (~4.5 km)",
                tmax_c=_make_metric(tmax_c, ensemble_min=tmax_c - 0.6, ensemble_max=tmax_c + 0.7),
                tmin_c=_make_metric(23.1),
                precipitation_mm=_make_metric(42.0),
            ),
            vulnerability=_Obj(
                composite_vulnerability=_make_metric(74.8, contrib=h3_count),
                heat_hazard=_make_metric(68.2, contrib=h3_count),
                heat_sensitivity=_make_metric(81.5, contrib=h3_count),
                green_cooling=_make_metric(18.4, contrib=h3_count),
                population_exposure=_make_metric(85.0, contrib=h3_count),
            ),
            population=_Obj(
                worldpop_density_per_km2_estimate=_make_metric(24500.0, contrib=h3_count),
            ),
            accessibility=_Obj(
                network_accessibility_score=(
                    _make_metric(62.4, coverage=0.68, completeness="partial", contrib=3, missing=1)
                    if partial_accessibility
                    else _make_metric(71.2, coverage=1.0, completeness="complete", contrib=h3_count, missing=0)
                ),
                network_connectivity_score=_make_metric(75.0, contrib=h3_count),
                nearest_park_walk_m=_make_metric(520.0, contrib=h3_count),
                nearest_hospital_walk_m=_make_metric(680.0, contrib=h3_count),
                accessibility_completeness_status="partial" if partial_accessibility else "complete",
                complete_cell_count=3 if partial_accessibility else h3_count,
                partial_cell_count=1 if partial_accessibility else 0,
                unavailable_cell_count=0,
            ),
        ),
        provenance={
            "crosswalk_version": "bengaluru_gba_wards_r8_crosswalk_v1",
            "crs": "EPSG:32643",
        },
    )


def _mock_corporations_response() -> _Obj:
    return _Obj(
        corporations=[
            _Obj(
                corporation="Central",
                ward_count=63,
                area_km2=82.4,
                predicted_delta_lst_c=_make_metric(1.42),
                composite_vulnerability=_make_metric(66.0),
                heat_hazard=_make_metric(67.5),
                heat_sensitivity=_make_metric(72.0),
                green_cooling=_make_metric(24.0),
                population_exposure=_make_metric(74.0),
                network_accessibility=_make_metric(73.5),
                cmip6_tmax_c=_make_metric(36.0),
            )
        ]
    )


def _mock_corp_grid_scores() -> _Obj:
    return _Obj(
        wards=[
            _Obj(
                gba_ward_uid="central_001",
                predicted_delta_lst_c=2.15,
                composite_vulnerability_score=74.8,
                heat_hazard_score=68.2,
                heat_sensitivity_score=81.5,
                green_cooling_score=18.4,
                population_exposure_score=85.0,
                network_accessibility_score=71.2,
                cmip6_tmax_c=36.2,
            ),
            _Obj(
                gba_ward_uid="central_002",
                predicted_delta_lst_c=1.10,
                composite_vulnerability_score=62.0,
                heat_hazard_score=67.0,
                heat_sensitivity_score=65.0,
                green_cooling_score=31.0,
                population_exposure_score=70.0,
                network_accessibility_score=78.0,
                cmip6_tmax_c=36.0,
            ),
            _Obj(
                gba_ward_uid="central_003",
                predicted_delta_lst_c=0.90,
                composite_vulnerability_score=58.0,
                heat_hazard_score=66.5,
                heat_sensitivity_score=60.0,
                green_cooling_score=35.0,
                population_exposure_score=65.0,
                network_accessibility_score=80.0,
                cmip6_tmax_c=35.9,
            ),
        ]
    )


def _mock_rag_chunks() -> list[KnowledgeChunk]:
    return [
        KnowledgeChunk(
            chunk_id="chunk-lst-01",
            title="Landsat Daytime LST vs 2m Air Temperature",
            category="urban_heat",
            text=(
                "Daytime Landsat Land Surface Temperature (LST) measures skin temperature of "
                "impervious roofs and pavements at ~10:30 AM local solar time and differs from "
                "2m shelter-height air temperature."
            ),
            relevance_score=0.92,
            source=KnowledgeSource(
                title="Landsat Daytime LST vs 2m Air Temperature",
                publisher="Future Cities AI Scientific Guide",
                year=2025,
                url="https://example.org/lst-guide",
            ),
            publisher="Future Cities AI Scientific Guide",
            publication_year=2025,
            source_url="https://example.org/lst-guide",
        )
    ]


class TestAdvisorWardIntelligence(unittest.TestCase):
    def test_ward_evidence_construction_and_corporation_comparison(self) -> None:
        detail = _mock_ward_detail()
        with (
            patch(
                "app.services.urban_ward_aggregation.get_urban_ward_detail",
                return_value=detail,
            ),
            patch(
                "app.services.urban_ward_aggregation.list_urban_ward_corporations",
                return_value=_mock_corporations_response(),
            ),
            patch(
                "app.services.urban_ward_aggregation.get_urban_ward_grid_scores",
                return_value=_mock_corp_grid_scores(),
            ),
        ):
            ev = build_advisor_evidence(
                AdvisorEvidenceRequest(
                    ward_uid="central_001",
                    requested_aggregation="ward",
                    ssp_scenario="ssp245",
                    target_year=2050,
                    month=4,
                    include_live_environment=False,
                )
            )

        self.assertEqual(ev.spatial_scope.input_mode, "gba_ward")
        self.assertEqual(ev.spatial_scope.resolved_ward_uid, "central_001")
        self.assertEqual(ev.spatial_scope.resolved_ward_name, "Shivajinagar")
        self.assertEqual(ev.spatial_scope.resolved_corporation, "Central")
        self.assertIsNotNone(ev.ward_evidence)
        assert ev.ward_evidence is not None
        self.assertEqual(ev.ward_evidence.ward_area_km2, 1.25)
        self.assertEqual(ev.ward_evidence.intersecting_h3_cell_count, 4)
        self.assertIsNotNone(ev.ward_evidence.corporation_comparison)
        cc = ev.ward_evidence.corporation_comparison
        assert cc is not None
        self.assertEqual(cc.corporation, "Central")
        self.assertEqual(cc.corporation_ward_count, 63)
        cv_cmp = cc.comparisons["composite_vulnerability"]
        self.assertAlmostEqual(cv_cmp.ward_value or 0.0, 74.8, places=1)
        self.assertAlmostEqual(cv_cmp.corporation_aggregate or 0.0, 66.0, places=1)
        self.assertAlmostEqual(cv_cmp.delta_vs_corporation or 0.0, 8.8, places=1)
        self.assertEqual(cv_cmp.rank_in_corporation, 1)
        self.assertEqual(cv_cmp.valid_wards_in_corporation, 3)

    def test_small_ward_warning_and_partial_metrics_propagated(self) -> None:
        detail = _mock_ward_detail(
            ward_uid="central_020",
            ward_name="Chickpet",
            area_km2=0.41,
            h3_count=2,
            is_small_ward=True,
            partial_accessibility=True,
            unavailable_lst=True,
        )
        with (
            patch(
                "app.services.urban_ward_aggregation.get_urban_ward_detail",
                return_value=detail,
            ),
            patch(
                "app.services.urban_ward_aggregation.list_urban_ward_corporations",
                return_value=_mock_corporations_response(),
            ),
            patch(
                "app.services.urban_ward_aggregation.get_urban_ward_grid_scores",
                return_value=_mock_corp_grid_scores(),
            ),
        ):
            ev = build_advisor_evidence(
                AdvisorEvidenceRequest(
                    ward_uid="central_020",
                    requested_aggregation="ward",
                    include_live_environment=False,
                )
            )

        assert ev.ward_evidence is not None
        self.assertTrue(ev.ward_evidence.is_small_ward_sub_h3_r8)
        self.assertIsNotNone(ev.ward_evidence.underlying_resolution_warning)
        self.assertTrue(len(ev.ward_evidence.partial_metrics) >= 1)
        self.assertTrue(len(ev.ward_evidence.unavailable_metrics) >= 1)
        self.assertIsNone(ev.surface_heat_model.predicted_delta_lst_c)

        analysis = deterministic_grounded_analysis(
            query_text="What data limitations apply to Chickpet?",
            evidence=ev,
            retrieved_knowledge=_mock_rag_chunks(),
        )
        self.assertIn("Chickpet", analysis.direct_answer)
        self.assertIn("smaller than a typical H3 resolution-8 cell", analysis.direct_answer)
        self.assertEqual(analysis.confidence_level, "medium")
        self.assertTrue(
            any("Unavailable metrics" in lim for lim in analysis.limitations_and_gaps)
        )

    def test_unsupported_quantification_guardrail_for_ward(self) -> None:
        detail = _mock_ward_detail()
        with (
            patch(
                "app.services.urban_ward_aggregation.get_urban_ward_detail",
                return_value=detail,
            ),
            patch(
                "app.services.urban_ward_aggregation.list_urban_ward_corporations",
                return_value=_mock_corporations_response(),
            ),
            patch(
                "app.services.urban_ward_aggregation.get_urban_ward_grid_scores",
                return_value=_mock_corp_grid_scores(),
            ),
        ):
            ev = build_advisor_evidence(
                AdvisorEvidenceRequest(
                    ward_uid="central_001",
                    requested_aggregation="ward",
                    include_live_environment=False,
                )
            )

        analysis = deterministic_grounded_analysis(
            query_text="How many degrees cooler will Shivajinagar get if we plant trees, and what is the exact total population headcount?",
            evidence=ev,
            retrieved_knowledge=_mock_rag_chunks(),
        )
        self.assertIn("cannot estimate exact cooling", analysis.direct_answer)
        self.assertIn("headcounts", analysis.direct_answer)
        self.assertTrue(
            any(c.title.startswith("Greater Bengaluru Authority") for c in analysis.citations)
        )

    def test_unknown_ward_uid_handled_gracefully(self) -> None:
        with patch(
            "app.services.urban_ward_aggregation.get_urban_ward_detail",
            side_effect=WardNotFoundError("unknown_999"),
        ):
            ev = build_advisor_evidence(
                AdvisorEvidenceRequest(
                    ward_uid="unknown_999",
                    requested_aggregation="ward",
                    include_live_environment=False,
                )
            )
        self.assertIsNone(ev.ward_evidence)
        self.assertEqual(ev.spatial_scope.spatial_aggregation_status, "unavailable")
        self.assertIn("surface_heat_model", ev.unavailable_sections)

    def test_answer_advisor_query_routes_ward_without_legacy_relocation(self) -> None:
        detail = _mock_ward_detail()
        with (
            patch(
                "app.services.urban_ward_aggregation.get_urban_ward_detail",
                return_value=detail,
            ),
            patch(
                "app.services.urban_ward_aggregation.list_urban_ward_corporations",
                return_value=_mock_corporations_response(),
            ),
            patch(
                "app.services.urban_ward_aggregation.get_urban_ward_grid_scores",
                return_value=_mock_corp_grid_scores(),
            ),
            patch(
                "app.services.advisor_engine.retrieve_climate_knowledge",
                return_value=_Obj(
                    chunks=_mock_rag_chunks(),
                    retrieval_mode="local_vector_store",
                    grounding_summary="1 retrieved scientific chunk.",
                    metadata={"source": "test_mock"},
                ),
            ),
            patch(
                "app.services.ai_explanation.is_llm_configured",
                return_value=False,
            ),
            patch(
                "app.services.advisor_engine.generate_recommendations",
                side_effect=AssertionError("Legacy relocation pipeline must not run for ward query"),
            ),
            patch(
                "app.services.advisor_engine.build_bengaluru_h3_advisor_evidence",
                side_effect=AssertionError("Legacy H3 evidence must not run for ward query"),
            ),
        ):
            resp = answer_advisor_query(
                AdvisorQueryRequest(
                    query_text="Why does Shivajinagar have a high thermal vulnerability score compared to Central Corporation?",
                    ward_uid="central_001",
                    requested_aggregation="ward",
                    ssp_scenario="ssp245",
                    target_year=2050,
                    month=4,
                    include_live_environment=False,
                )
            )

        self.assertIsNotNone(resp.grounded_analysis)
        assert resp.grounded_analysis is not None
        self.assertIn("Shivajinagar", resp.grounded_analysis.direct_answer)
        self.assertIn("Central Corporation", resp.grounded_analysis.direct_answer)
        self.assertGreaterEqual(len(resp.evidence_used), 4)
        self.assertTrue(
            any("Corporation Benchmark" in item.label for item in resp.evidence_used)
        )


if __name__ == "__main__":
    unittest.main()
