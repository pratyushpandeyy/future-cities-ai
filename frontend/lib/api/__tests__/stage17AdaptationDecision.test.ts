import assert from "node:assert/strict";
import test from "node:test";

import {
  fetchWardAdaptationDecision,
  fetchWardDecisionComparison,
} from "../adaptationDecisionClient";
import { sharedApiCache } from "../config";

test("fetchWardAdaptationDecision calls /api/adaptation-decision/wards/{uid}", async () => {
  sharedApiCache.clear();
  let capturedUrl = "";
  const originalFetch = globalThis.fetch;
  globalThis.fetch = (async (input: RequestInfo | URL) => {
    capturedUrl = String(input);
    return new Response(
      JSON.stringify({
        ward_uid: "central_033",
        ward_name: "Dharmaraya Swamy Temple Ward",
        corporation: "Central",
        ward_area_km2: 1.5,
        intersecting_h3_cell_count: 5,
        scenario_context: { year: 2050, scenario: "ssp245", model: "ensemble_median", month: 4 },
        adaptation_priority_summary: {
          adaptation_priority_score: 68.5,
          priority_category: "High",
          city_rank: 42,
          corporation_rank: 12,
          ranking_robustness: "High",
          note: "Stage 7 equal weight",
        },
        climate_and_thermal_context: [],
        urban_characteristics: [],
        dominant_environmental_characteristics: [],
        spatial_cluster_context: {
          daytime_cluster: "HH",
          daytime_local_i: 1.2,
          daytime_p_value: 0.002,
          daytime_fdr_q_value: 0.01,
          nighttime_cluster: "HH",
          nighttime_local_i: 1.5,
          nighttime_p_value: 0.002,
          nighttime_fdr_q_value: 0.01,
          dominant_thermal_regime: "Both elevated day and night",
          cluster_note: "LISA",
        },
        infrastructure_context: {
          network_accessibility_score: 75,
          nearest_park_walk_m: 400,
          nearest_hospital_walk_m: 600,
          accessibility_completeness: "complete",
          parks_inside_ward: 4,
          healthcare_inside_ward: 8,
          aq_stations_inside_ward: 0,
          inventory_backend: "postgis",
          distance_distinction_note: "Walking vs containment",
        },
        matched_interventions: [],
        data_confidence_summary: {
          missing_physical_attributes: [],
          morphology_gap_area_fraction: 0,
          accessibility_completeness: "complete",
          small_ward_resolution_caveat: false,
        },
        key_limitations_and_unresolved_questions: [],
        epistemic_guardrails: [],
      }),
      { status: 200, headers: { "Content-Type": "application/json" } },
    );
  }) as typeof fetch;

  try {
    const res = await fetchWardAdaptationDecision(
      { wardUid: "central_033", year: 2070, scenario: "ssp585", month: 4 },
      { bypassCache: true },
    );
    assert.ok(capturedUrl.includes("/api/adaptation-decision/wards/central_033?"));
    assert.ok(capturedUrl.includes("scenario=ssp585"));
    assert.equal(res.ward_uid, "central_033");
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("fetchWardDecisionComparison calls /api/adaptation-decision/compare", async () => {
  sharedApiCache.clear();
  let capturedUrl = "";
  const originalFetch = globalThis.fetch;
  globalThis.fetch = (async (input: RequestInfo | URL) => {
    capturedUrl = String(input);
    return new Response(
      JSON.stringify({
        ward_a: { ward_uid: "central_033", ward_name: "A", corporation: "Central", ward_area_km2: 1.5, parks_inside_ward: 4, healthcare_inside_ward: 8, daytime_lisa_cluster: "HH", nighttime_lisa_cluster: "HH", leading_interventions: [] },
        ward_b: { ward_uid: "east_010", ward_name: "B", corporation: "East", ward_area_km2: 3.0, parks_inside_ward: 2, healthcare_inside_ward: 3, daytime_lisa_cluster: "NS", nighttime_lisa_cluster: "LL", leading_interventions: [] },
        scenario_context: { year: 2050, scenario: "ssp245", model: "ensemble_median", month: 4 },
        why_leading_options_differ: ["Different tree cover"],
        intervention_comparison: [],
        comparability_and_missing_data_notes: [],
        epistemic_guardrails: [],
      }),
      { status: 200, headers: { "Content-Type": "application/json" } },
    );
  }) as typeof fetch;

  try {
    const res = await fetchWardDecisionComparison(
      { wardA: "central_033", wardB: "east_010" },
      { bypassCache: true },
    );
    assert.ok(capturedUrl.includes("/api/adaptation-decision/compare?"));
    assert.ok(capturedUrl.includes("ward_a=central_033"));
    assert.ok(capturedUrl.includes("ward_b=east_010"));
    assert.equal(res.why_leading_options_differ.length, 1);
  } finally {
    globalThis.fetch = originalFetch;
  }
});
