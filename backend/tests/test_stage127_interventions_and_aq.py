"""Stage 12.7 — Focused offline tests for Differentiated Intervention Intelligence & Stage 12.6 AQI terminology."""

from __future__ import annotations

import asyncio
import unittest
from datetime import date
from unittest.mock import patch

from app.models.schemas import AdvisorQueryRequest
from app.services.advisor_engine import answer_advisor_query
from app.services.advisor_evidence import AdvisorEvidenceRequest, build_advisor_evidence
from app.services.air_quality_intelligence import (
    _hist_node_cache,
    _live_node_cache,
    fetch_cams_historical_summary,
    get_admin_unit_air_quality_profile,
)
from app.services.intervention_intelligence import (
    INTERVENTION_BY_ID,
    _build_indicator_snapshot_from_ward,
    evaluate_intervention_for_indicators,
    get_ward_interventions,
)
from app.services.urban_ward_aggregation import list_urban_wards


class _FakeAqClient:
    async def fetch_current_air_quality(self, *, latitude: float, longitude: float) -> dict:
        return {
            "latitude": latitude,
            "longitude": longitude,
            "current": {
                "time": "2026-12-26T09:00",
                "pm2_5": 24.0,
                "pm10": 42.0,
                "nitrogen_dioxide": 14.0,
                "ozone": 55.0,
                "us_aqi": 76,
                "european_aqi": 40,
            },
        }

    async def fetch_historical_air_quality(
        self, *, latitude: float, longitude: float, start_date: str, end_date: str
    ) -> dict:
        self.last_range = (start_date, end_date)
        return {
            "latitude": latitude,
            "longitude": longitude,
            "hourly": {
                "time": [f"{end_date}T{h:02d}:00" for h in range(24)],
                "pm2_5": [40.0] * 24,
                "pm10": [70.0] * 24,
                "nitrogen_dioxide": [20.0] * 24,
                "ozone": [55.0] * 24,
            },
        }


class TestStage127DifferentiatedInterventions(unittest.TestCase):
    def test_01_intervention_specific_penalties_and_irrelevant_indicator_invariance(self) -> None:
        # Dry hyper-dense ward vs lake-adjacent ward
        dry_snap = _build_indicator_snapshot_from_ward(
            built_up_fraction=0.88,
            tree_cover_fraction=0.05,
            water_fraction=0.0,
            predicted_delta_lst_c=1.6,
            heat_hazard_score=65.0,
            population_exposure_score=90.0,
            heat_sensitivity_score=82.0,
            green_cooling_score=14.0,
            network_accessibility_score=72.0,
            network_connectivity_score=78.0,
            nearest_park_walk_m=600.0,
            nearest_hospital_walk_m=700.0,
        )
        lake_snap = _build_indicator_snapshot_from_ward(
            built_up_fraction=0.45,
            tree_cover_fraction=0.22,
            water_fraction=0.08,
            predicted_delta_lst_c=-0.2,
            heat_hazard_score=62.0,
            population_exposure_score=65.0,
            heat_sensitivity_score=55.0,
            green_cooling_score=44.0,
            network_accessibility_score=45.0,
            network_connectivity_score=42.0,
            nearest_park_walk_m=1500.0,
            nearest_hospital_walk_m=2100.0,
        )

        bg_dry = evaluate_intervention_for_indicators(
            INTERVENTION_BY_ID["blue_green_corridors_lake_restoration"], dry_snap
        )
        bg_lake = evaluate_intervention_for_indicators(
            INTERVENTION_BY_ID["blue_green_corridors_lake_restoration"], lake_snap
        )
        self.assertEqual(bg_dry.suitability_category, "Limited suitability")
        self.assertEqual(bg_lake.suitability_category, "Strong candidate")
        self.assertGreater(float(bg_lake.suitability_score or 0), float(bg_dry.suitability_score or 0) + 30.0)

        # Irrelevant indicator invariance: changing water_fraction must NOT change cool_roofs
        cr_a = evaluate_intervention_for_indicators(INTERVENTION_BY_ID["cool_roofs"], dry_snap)
        dry_with_water = dict(dry_snap)
        dry_with_water["water_fraction"] = lake_snap["water_fraction"]
        cr_b = evaluate_intervention_for_indicators(INTERVENTION_BY_ID["cool_roofs"], dry_with_water)
        self.assertEqual(cr_a.suitability_score, cr_b.suitability_score)
        self.assertEqual(cr_a.suitability_category, cr_b.suitability_category)

    def test_02_missing_data_reduces_confidence_and_never_coerces_to_zero(self) -> None:
        missing_snap = _build_indicator_snapshot_from_ward(
            built_up_fraction=None,
            tree_cover_fraction=0.10,
            water_fraction=0.01,
            predicted_delta_lst_c=None,
            heat_hazard_score=60.0,
            population_exposure_score=75.0,
            heat_sensitivity_score=70.0,
            green_cooling_score=20.0,
            network_accessibility_score=60.0,
            network_connectivity_score=65.0,
            nearest_park_walk_m=800.0,
            nearest_hospital_walk_m=1100.0,
        )
        cr = evaluate_intervention_for_indicators(INTERVENTION_BY_ID["cool_roofs"], missing_snap)
        self.assertEqual(cr.suitability_category, "Insufficient data")
        self.assertIsNone(cr.suitability_score)
        self.assertEqual(cr.evidence_confidence, "low")
        self.assertEqual(cr.implementation_feasibility_status, "unverified_requires_site_audit")

        # Small-ward caveat lowers confidence to moderate without inflating score
        valid_snap = _build_indicator_snapshot_from_ward(
            built_up_fraction=0.80,
            tree_cover_fraction=0.10,
            water_fraction=0.0,
            predicted_delta_lst_c=1.2,
            heat_hazard_score=60.0,
            population_exposure_score=80.0,
            heat_sensitivity_score=72.0,
            green_cooling_score=18.0,
            network_accessibility_score=65.0,
            network_connectivity_score=70.0,
            nearest_park_walk_m=700.0,
            nearest_hospital_walk_m=800.0,
        )
        cr_norm = evaluate_intervention_for_indicators(INTERVENTION_BY_ID["cool_roofs"], valid_snap, is_small_ward=False)
        cr_small = evaluate_intervention_for_indicators(INTERVENTION_BY_ID["cool_roofs"], valid_snap, is_small_ward=True)
        self.assertEqual(cr_norm.evidence_confidence, "high")
        self.assertEqual(cr_small.evidence_confidence, "moderate")
        self.assertEqual(cr_norm.suitability_score, cr_small.suitability_score)

    def test_03_genuine_differentiation_and_determinism_across_real_gba_wards(self) -> None:
        wards = list_urban_wards().wards
        sample_uids = [w.gba_ward_uid for w in wards[::25]]  # 15 diverse GBA wards
        top3_set = set()
        top1_set = set()
        for uid in sample_uids:
            r1 = get_ward_interventions(uid, year=2050, scenario="ssp245", month=4)
            top1_set.add(r1.interventions[0].intervention_id)
            top3_set.add(tuple(a.intervention_id for a in r1.interventions[:3]))
            # Top intervention has no lower_rank_explanation; lower ones do
            self.assertIsNone(r1.interventions[0].lower_rank_explanation)
            self.assertIsNotNone(r1.interventions[-1].lower_rank_explanation)

        # Deterministic repeatability
        r_a = get_ward_interventions(sample_uids[0], year=2050, scenario="ssp245", month=4)
        r_b = get_ward_interventions(sample_uids[0], year=2050, scenario="ssp245", month=4)
        self.assertEqual(
            [(a.intervention_id, a.suitability_score, a.suitability_category) for a in r_a.interventions],
            [(a.intervention_id, a.suitability_score, a.suitability_category) for a in r_b.interventions],
        )
        # Meaningful differentiation across 15 diverse wards
        self.assertGreaterEqual(len(top3_set), 6)
        self.assertGreaterEqual(len(top1_set), 3)

    def test_04_advisor_receives_differentiated_intervention_evidence_and_fallback_works(self) -> None:
        ev = build_advisor_evidence(
            AdvisorEvidenceRequest(
                ward_uid="central_004",
                requested_aggregation="ward",
                scenario="ssp245",
                year=2050,
                month=4,
                include_live_environment=False,
            )
        )
        assert ev.ward_evidence is not None
        intervs = (ev.ward_evidence.intervention_intelligence or {}).get("interventions") or []
        self.assertEqual(len(intervs), 10)
        self.assertIn("suitability_score", intervs[0])
        self.assertIn("scoring_breakdown", intervs[0])
        self.assertIn("evidence_confidence", intervs[0])
        self.assertEqual(
            intervs[0]["implementation_feasibility_status"],
            "unverified_requires_site_audit",
        )

        with patch.dict("os.environ", {"GEMINI_API_KEY": "", "OPENAI_API_KEY": ""}):
            ans = answer_advisor_query(
                AdvisorQueryRequest(
                    query_text="Why is the top intervention ranked first in this ward and what feasibility data is missing?",
                    ward_uid="central_004",
                    requested_aggregation="ward",
                    ssp_scenario="ssp245",
                    target_year=2050,
                    month=4,
                    include_live_environment=False,
                )
            )
        self.assertIsNotNone(ans.grounded_analysis)

    def test_05_stage126_aqi_terminology_and_exact_365_day_window_regression(self) -> None:
        _live_node_cache.clear()
        _hist_node_cache.clear()
        fake = _FakeAqClient()

        hist = asyncio.run(
            fetch_cams_historical_summary("cams:13.0:77.6", 13.0, 77.6, days_back=365, client=fake)  # type: ignore[arg-type]
        )
        start_d = date.fromisoformat(hist.start_date)
        end_d = date.fromisoformat(hist.end_date)
        # Inclusive calendar span MUST be exactly 365 days (not 366)
        self.assertEqual((end_d - start_d).days + 1, 365)
        self.assertIn("Rolling one-year retrospective", hist.archive_window_description)

        prof = asyncio.run(
            get_admin_unit_air_quality_profile("taluk", "taluk:kgis:2001", include_historical=True, client=fake)  # type: ignore[arg-type]
        )
        cpcb_item = next(
            a for a in prof.cams_grid_node.aqi_readings if a.system == "indian_national_aqi_cpcb"
        )
        self.assertEqual(cpcb_item.label, "CPCB-method-derived AQI estimate (based on CAMS)")
        self.assertEqual(cpcb_item.measurement_category, "derived_estimate")
        self.assertIn("NOT an official CPCB-observed station AQI", cpcb_item.methodology_note)


if __name__ == "__main__":
    unittest.main()
