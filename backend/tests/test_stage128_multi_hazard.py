"""Stage 12.8 — Integrated Heat & Air-Quality Multi-Hazard Intelligence Tests.

Covers:
1. Strict separation of heat & air-quality dimensions (`combined_multi_hazard_score is None`).
2. Four descriptive combinations + `insufficient_evidence` when either dimension is unavailable (no zero-fill).
3. Stage 12.7 AQI terminology preservation (`CPCB-method-derived AQI estimate (based on CAMS)`).
4. Shared CAMS grid-node detection across GBA wards and metropolitan administrative comparisons.
5. Temporal and spatial compatibility disclosures (`contextual_non_contemporaneous`, `mismatched_coarse_cams_vs_local_heat`).
6. Stage 9 Advisor `multi_hazard_context` integration and deterministic grounded fallback without LLM keys.
7. FastAPI routes `/api/multi-hazard/ward/{ward_uid}`, `/api/multi-hazard/admin/{level}/{unit_id}`, `/api/multi-hazard/compare`.
"""

from __future__ import annotations

import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.main import app
from app.services.advisor_evidence import AdvisorEvidenceRequest, build_advisor_evidence
from app.services.advisor_engine import AdvisorQueryRequest, answer_advisor_query
from app.services.admin_analytics_aggregation import get_admin_level_scores
from app.services.air_quality_intelligence import (
    AqiReading,
    CamsGridNodeSnapshot,
    HistoricalAirQualitySummary,
    PollutantObservation,
)
from app.services.multi_hazard_intelligence import (
    COMBINATION_LABELS,
    classify_multi_hazard_combination,
    compare_multi_hazard_units,
    get_admin_unit_multi_hazard_profile,
    get_ward_multi_hazard_profile,
)


def _fake_cams_snapshot(
    node_id: str = "cams:13.0:77.6",
    lat: float = 13.0,
    lon: float = 77.6,
    pm25: float | None = 68.5,
    pm10: float | None = 112.0,
    cpcb_aqi: float | None = 128.0,
    us_aqi: float | None = 152.0,
    status: str = "complete",
) -> CamsGridNodeSnapshot:
    now_iso = "2026-12-26T06:00:00Z"
    pollutants = {}
    if status != "unavailable":
        for key, val in [("pm2_5", pm25), ("pm10", pm10), ("nitrogen_dioxide", 26.0), ("ozone", 48.0)]:
            pollutants[key] = PollutantObservation(
                pollutant=key,
                value=val,
                unit="µg/m³",
                measurement_category="atmospheric_model_estimate",
                provider="Open-Meteo Air Quality API (CAMS Global)",
                observation_time_utc=now_iso,
                retrieved_at_utc=now_iso,
                latitude=lat,
                longitude=lon,
                spatial_resolution="~40 km native CAMS",
                quality_status="complete" if val is not None else "unavailable",
            )
    return CamsGridNodeSnapshot(
        grid_node_id=node_id,
        latitude=lat,
        longitude=lon,
        status=status,
        observation_time_utc=now_iso if status != "unavailable" else None,
        retrieved_at_utc=now_iso,
        pollutants=pollutants,
        aqi_readings=[
            AqiReading(
                system="indian_national_aqi_cpcb",
                label="CPCB-method-derived AQI estimate (based on CAMS)",
                value=cpcb_aqi,
                category="Moderate" if cpcb_aqi is not None and cpcb_aqi > 100 else "Satisfactory",
                provider="CPCB NAQI breakpoints applied to CAMS Global",
                measurement_category="atmospheric_model_estimate",
                methodology_note="CPCB NAQI breakpoints applied to CAMS atmospheric model output; NOT an official CPCB ground-station reading.",
                status="complete" if cpcb_aqi is not None else "unavailable",
            ),
            AqiReading(
                system="us_epa_aqi",
                label="US AQI (CAMS model)",
                value=us_aqi,
                category="Unhealthy" if us_aqi is not None and us_aqi > 150 else "Moderate",
                provider="Open-Meteo Air Quality API (CAMS Global)",
                measurement_category="atmospheric_model_estimate",
                methodology_note="Open-Meteo CAMS US AQI.",
                status="complete" if us_aqi is not None else "unavailable",
            ),
            AqiReading(
                system="european_eea_aqi",
                label="European AQI (CAMS model)",
                value=62.0 if status != "unavailable" else None,
                category="Poor" if status != "unavailable" else None,
                provider="Open-Meteo Air Quality API (CAMS Global)",
                measurement_category="atmospheric_model_estimate",
                methodology_note="Open-Meteo CAMS European AQI.",
                status="complete" if status != "unavailable" else "unavailable",
            ),
        ],
        error=None if status != "unavailable" else "Simulated upstream timeout",
    )


def _fake_historical_summary(
    node_id: str = "cams:13.0:77.6",
    status: str = "complete",
) -> HistoricalAirQualitySummary:
    return HistoricalAirQualitySummary(
        grid_node_id=node_id,
        status=status,
        start_date="2025-12-27",
        end_date="2026-12-26",
        retrieved_at_utc="2026-12-26T06:00:00Z",
        total_days_analysed=365 if status != "unavailable" else 0,
        overall_completeness_fraction=0.98 if status != "unavailable" else 0.0,
        high_pm25_episode_days_gt_60=42 if status != "unavailable" else 0,
        high_pm10_episode_days_gt_100=55 if status != "unavailable" else 0,
        seasonal_stats=[],
        unavailable_reason=None if status != "unavailable" else "Archive unavailable",
    )


class Stage128MultiHazardTests(unittest.TestCase):
    def test_combination_classifier_all_five_states_no_zero_fill(self) -> None:
        common = dict(
            heat_completeness="complete",
            aq_completeness="complete",
            heat_temporal_basis="CMIP6 2041-2060",
            aq_temporal_basis="live CAMS",
            heat_spatial_res="GBA ward (H3 r8)",
            cams_node_id="cams:13.0:77.6",
            shared_ward_count=200,
        )
        self.assertEqual(
            classify_multi_hazard_combination(is_elevated_heat=True, is_elevated_aq=True, **common).combination_key,
            "elevated_heat_and_elevated_aq",
        )
        self.assertEqual(
            classify_multi_hazard_combination(is_elevated_heat=True, is_elevated_aq=False, **common).combination_key,
            "elevated_heat_and_lower_aq",
        )
        self.assertEqual(
            classify_multi_hazard_combination(is_elevated_heat=False, is_elevated_aq=True, **common).combination_key,
            "lower_heat_and_elevated_aq",
        )
        self.assertEqual(
            classify_multi_hazard_combination(is_elevated_heat=False, is_elevated_aq=False, **common).combination_key,
            "neither_elevated",
        )
        # Missing either dimension must yield insufficient_evidence (never silently 0.0)
        for h_val, a_val in [(True, None), (None, True), (None, None)]:
            res = classify_multi_hazard_combination(is_elevated_heat=h_val, is_elevated_aq=a_val, **common)
            self.assertEqual(res.combination_key, "insufficient_evidence")
            self.assertIsNone(res.combined_multi_hazard_score)
            self.assertEqual(res.evidence_confidence, "low")
        self.assertIn("insufficient_evidence", COMBINATION_LABELS)

    def test_ward_multi_hazard_profile_enforces_no_combined_score_and_shared_cams_count(self) -> None:
        with (
            patch(
                "app.services.multi_hazard_intelligence.fetch_cams_node_snapshot",
                new=AsyncMock(return_value=_fake_cams_snapshot()),
            ),
            patch(
                "app.services.multi_hazard_intelligence.fetch_cams_historical_summary",
                new=AsyncMock(return_value=_fake_historical_summary()),
            ),
        ):
            profile = asyncio.run(
                get_ward_multi_hazard_profile(
                    ward_uid="central_051",
                    scenario="ssp245",
                    year=2050,
                    month=4,
                    include_historical=True,
                )
            )

        # Core Stage 12.8 scientific guardrails
        ci = profile.combined_interpretation
        self.assertIsNone(ci.combined_multi_hazard_score)
        self.assertEqual(
            ci.combined_score_status,
            "not_implemented_scientifically_unsupported",
        )
        self.assertEqual(
            ci.temporal_compatibility, "contextual_non_contemporaneous"
        )
        self.assertEqual(
            ci.spatial_compatibility, "mismatched_coarse_cams_vs_local_heat"
        )
        self.assertGreater(
            profile.air_quality.shared_gba_ward_count_on_node or 0, 1
        )
        self.assertIn(
            "GBA wards",
            profile.air_quality.shared_spatial_support_disclosure,
        )
        # Preserve Stage 12.7 AQI terminology
        cpcb_reading = next(
            r
            for r in profile.air_quality.cams_snapshot.aqi_readings
            if r.system == "indian_national_aqi_cpcb"
        )
        self.assertEqual(
            cpcb_reading.label,
            "CPCB-method-derived AQI estimate (based on CAMS)",
        )
        # GBA ward has Adaptation Priority Index available
        self.assertEqual(
            profile.heat.adaptation_priority_status,
            "available_gba_ward",
        )
        self.assertIsNotNone(profile.heat.adaptation_priority_score)

    def test_missing_cams_yields_insufficient_evidence_never_zero(self) -> None:
        unavailable_snap = _fake_cams_snapshot(
            pm25=None, pm10=None, cpcb_aqi=None, us_aqi=None, status="unavailable"
        )
        unavailable_hist = _fake_historical_summary(status="unavailable")

        with (
            patch(
                "app.services.multi_hazard_intelligence.fetch_cams_node_snapshot",
                new=AsyncMock(return_value=unavailable_snap),
            ),
            patch(
                "app.services.multi_hazard_intelligence.fetch_cams_historical_summary",
                new=AsyncMock(return_value=unavailable_hist),
            ),
        ):
            profile = asyncio.run(
                get_ward_multi_hazard_profile(
                    ward_uid="central_051",
                    scenario="ssp245",
                    year=2050,
                    month=4,
                )
            )

        self.assertEqual(
            profile.combined_interpretation.combination_key, "insufficient_evidence"
        )
        self.assertIsNone(profile.air_quality.is_elevated_aq)
        self.assertEqual(profile.air_quality.cams_snapshot.pollutants, {})
        self.assertEqual(profile.combined_interpretation.evidence_confidence, "low")

    def test_compare_two_nearby_wards_discloses_shared_cams_grid_node(self) -> None:
        with (
            patch(
                "app.services.multi_hazard_intelligence.fetch_cams_node_snapshot",
                new=AsyncMock(return_value=_fake_cams_snapshot()),
            ),
            patch(
                "app.services.multi_hazard_intelligence.fetch_cams_historical_summary",
                new=AsyncMock(return_value=_fake_historical_summary()),
            ),
        ):
            comp = asyncio.run(
                compare_multi_hazard_units(
                    scope="gba_ward",
                    unit_a_id="central_051",
                    unit_b_id="central_033",
                    scenario="ssp245",
                    year=2050,
                    month=4,
                    include_historical=False,
                )
            )

        self.assertTrue(comp.shared_cams_grid_cell)
        self.assertIn("Shared CAMS spatial support", comp.air_quality_comparison_note)
        self.assertIsNone(comp.unit_a.combined_interpretation.combined_multi_hazard_score)
        self.assertIsNone(comp.unit_b.combined_interpretation.combined_multi_hazard_score)

    def test_metro_admin_multi_hazard_profile_marks_api_unavailable_outside_gba(self) -> None:
        taluk_id = get_admin_level_scores("taluk", year=2050, scenario="ssp245", month=4).units[0].admin_id
        with (
            patch(
                "app.services.multi_hazard_intelligence.fetch_cams_node_snapshot",
                new=AsyncMock(return_value=_fake_cams_snapshot()),
            ),
            patch(
                "app.services.multi_hazard_intelligence.fetch_cams_historical_summary",
                new=AsyncMock(return_value=_fake_historical_summary()),
            ),
        ):
            profile = asyncio.run(
                get_admin_unit_multi_hazard_profile(
                    level="taluk",
                    unit_id=taluk_id,
                    scenario="ssp245",
                    year=2050,
                    month=4,
                    include_historical=False,
                )
            )

        self.assertEqual(
            profile.heat.adaptation_priority_status,
            "not_available_gba_wards_only",
        )
        self.assertIsNone(profile.heat.adaptation_priority_score)
        self.assertIsNone(profile.combined_interpretation.combined_multi_hazard_score)

    def test_advisor_evidence_and_deterministic_fallback_include_multi_hazard_context(self) -> None:
        req = AdvisorEvidenceRequest(
            ward_uid="central_051",
            comparison_ward_uid="central_033",
            scenario="ssp245",
            year=2050,
            month=4,
            include_live_environment=False,
        )
        evidence = build_advisor_evidence(req)
        self.assertIsNotNone(evidence.multi_hazard_context)
        mh = evidence.multi_hazard_context
        assert mh is not None
        self.assertIsNone(mh["combined_multi_hazard_score"])
        self.assertEqual(
            mh["combined_score_status"],
            "not_implemented_scientifically_unsupported",
        )
        self.assertTrue(mh["shared_cams_grid_with_comparison"])
        self.assertGreater(mh["shared_gba_ward_count_on_node"], 1)

        with patch.dict("os.environ", {"GEMINI_API_KEY": "", "OPENAI_API_KEY": ""}):
            ans = answer_advisor_query(
                AdvisorQueryRequest(
                    query_text="How do heat stress and air quality interact in this ward?",
                    ward_uid="central_051",
                    comparison_ward_uid="central_033",
                    requested_aggregation="ward",
                    ssp_scenario="ssp245",
                    target_year=2050,
                    month=4,
                    include_live_environment=False,
                )
            )
        assert ans.grounded_analysis is not None
        combined_text = " ".join(
            [
                ans.grounded_analysis.direct_answer,
                *ans.grounded_analysis.key_findings,
                *ans.grounded_analysis.limitations_and_gaps,
            ]
        )
        self.assertIn("no single combined numerical score", combined_text.lower())
        self.assertIn("cams", combined_text.lower())

    def test_multi_hazard_api_endpoints_return_200(self) -> None:
        client = TestClient(app)
        with (
            patch(
                "app.services.multi_hazard_intelligence.fetch_cams_node_snapshot",
                new=AsyncMock(return_value=_fake_cams_snapshot()),
            ),
            patch(
                "app.services.multi_hazard_intelligence.fetch_cams_historical_summary",
                new=AsyncMock(return_value=_fake_historical_summary()),
            ),
        ):
            r1 = client.get(
                "/api/multi-hazard/ward/central_051?scenario=ssp245&year=2050&month=4&include_historical=false"
            )
            self.assertEqual(r1.status_code, 200)
            body1 = r1.json()
            self.assertIsNone(body1["combined_interpretation"]["combined_multi_hazard_score"])
            self.assertEqual(
                body1["combined_interpretation"]["combined_score_status"],
                "not_implemented_scientifically_unsupported",
            )

            r2 = client.get(
                "/api/multi-hazard/compare?scope=gba_ward&unit_a=central_051&unit_b=central_033&include_historical=false"
            )
            self.assertEqual(r2.status_code, 200)
            body2 = r2.json()
            self.assertTrue(body2["shared_cams_grid_cell"])

    def test_stage13_0a_heat_hazard_separated_from_adaptation_priority(self) -> None:
        """Stage 13.0A: High Stage 7 API must NOT trigger is_elevated_heat_hazard when CMIP6 heat hazard < 55."""
        with (
            patch(
                "app.services.multi_hazard_intelligence.fetch_cams_node_snapshot",
                new=AsyncMock(return_value=_fake_cams_snapshot(us_aqi=60.0)),
            ),
            patch(
                "app.services.multi_hazard_intelligence.fetch_cams_historical_summary",
                new=AsyncMock(return_value=_fake_historical_summary()),
            ),
        ):
            # January (month=1) in Bengaluru has low CMIP6 heat hazard (<55) even for high-API central_051
            profile = asyncio.run(
                get_ward_multi_hazard_profile(
                    ward_uid="central_051",
                    scenario="ssp245",
                    year=2050,
                    month=1,
                    include_historical=True,
                )
            )
        self.assertIsNotNone(profile.heat.heat_hazard_score)
        self.assertLess(profile.heat.heat_hazard_score or 100.0, 55.0)
        self.assertFalse(profile.heat.is_elevated_heat_hazard)
        self.assertFalse(profile.heat.is_elevated_heat)
        # Meanwhile Stage 7 API can still be elevated independently!
        self.assertTrue(profile.heat.is_elevated_adaptation_priority)
        self.assertIn("Composite thermal vulnerability", profile.heat.heat_vulnerability_context)
        self.assertEqual(profile.combined_interpretation.combination_key, "neither_elevated")
        self.assertIn("Neither heat hazard", profile.combined_interpretation.combination_label)

    def test_stage13_0b_instantaneous_hourly_pm_never_compared_to_cpcb_24h_naaqs(self) -> None:
        """Stage 13.0B: Instantaneous hourly PM2.5=95 / PM10=180 with US AQI=75 and no 24h archive must NOT trigger 24h NAAQS."""
        from app.services.multi_hazard_intelligence import _evaluate_aq_elevation

        snap_high_hourly_low_aqi = _fake_cams_snapshot(
            pm25=95.0, pm10=180.0, cpcb_aqi=None, us_aqi=75.0, status="complete"
        )
        # Remove cpcb_naqi from snap and hist (no 24h archive available)
        snap_high_hourly_low_aqi = snap_high_hourly_low_aqi.model_copy(
            update={"aqi_readings": [r for r in snap_high_hourly_low_aqi.aqi_readings if r.system != "indian_national_aqi_cpcb"]}
        )
        hist_unavail = _fake_historical_summary(status="unavailable")
        is_elev, basis, _ = _evaluate_aq_elevation(snap_high_hourly_low_aqi, hist_unavail)
        self.assertFalse(is_elev)
        self.assertIn("instantaneous hourly PM2.5/PM10 are not compared against 24h NAAQS", basis)

        # Conversely, a genuine >=18h 24-hour daily mean PM2.5=72.0 SHOULD trigger the CPCB 24h NAAQS check
        hist_24h_high = _fake_historical_summary(status="complete").model_copy(
            update={"latest_24h_date": "2026-12-25", "latest_24h_pm25_mean_ug_m3": 72.0, "latest_24h_pm10_mean_ug_m3": 85.0}
        )
        is_elev_24h, basis_24h, _ = _evaluate_aq_elevation(snap_high_hourly_low_aqi, hist_24h_high)
        self.assertTrue(is_elev_24h)
        self.assertIn("24-hour daily-mean PM2.5", basis_24h)


if __name__ == "__main__":
    unittest.main()
