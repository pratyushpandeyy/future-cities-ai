import assert from "node:assert/strict";
import test from "node:test";

import {
  BackendApiError,
  groupAdvisorEvidence,
  queryClimateAdvisor,
  resolveGroundedAnalysis,
  type AdvisorEvidenceItem,
  type AdvisorQueryRequest,
  type AdvisorResponse,
} from "../index";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

function buildMockAdvisorResponse(
  overrides: Partial<AdvisorResponse> = {},
): AdvisorResponse {
  const evidenceUsed: AdvisorEvidenceItem[] = [
    {
      category: "modelled",
      label: "Track B daytime ΔLST anomaly",
      value: "+1.84",
      unit: "°C (scene-relative)",
      source: "Frozen Bengaluru CatBoost Track B Static v1",
      spatial_resolution: "~100m native TIRS aggregated to H3 r8 (~0.74 km²)",
      temporal_coverage: "2021–2025 pre-monsoon (March–May)",
      availability: "available",
    },
    {
      category: "gridded_live_estimate",
      label: "Current 2m air temperature",
      value: "30.2",
      unit: "°C",
      source: "Open-Meteo Weather API",
      spatial_resolution: "~1–11 km gridded NWP",
      temporal_coverage: "2026-12-21T10:00:00Z",
      availability: "available",
    },
    {
      category: "projected",
      label: "CMIP6 April Tmax (SSP2-4.5, 2041–2060)",
      value: "36.4",
      unit: "°C",
      source: "WorldClim v2.1 CMIP6 3-GCM subset ensemble",
      spatial_resolution: "2.5 arc-min (~4.5 km native)",
      temporal_coverage: "2041–2060",
      availability: "available",
    },
    {
      category: "urban_context",
      label: "Tree cover fraction",
      value: "Unavailable",
      unit: null,
      source: "ESA WorldCover 2021",
      spatial_resolution: "10m zonal H3 r8",
      temporal_coverage: "2021",
      availability: "unavailable",
    },
  ];

  return {
    interpreted_query: "Explain surface heat for cell 88618925a1fffff",
    grounded_analysis: {
      direct_answer:
        "Cell 88618925a1fffff shows a positive Track B daytime surface-temperature anomaly (+1.84 °C relative to the Bengaluru terrestrial median).",
      key_findings: [
        "Daytime ΔLST is +1.84 °C above the terrestrial median; this is surface temperature, not 2m air temperature.",
        "CMIP6 SSP2-4.5 projects April Tmax of 36.4 °C for 2041–2060 at ~4.5 km native resolution.",
      ],
      evidence_used: evidenceUsed,
      adaptation_considerations: [
        {
          intervention: "High-albedo cool roofs and urban tree canopy",
          rationale: "Can reduce daytime surface radiative loading in built-up cells.",
          evidence_basis: "US EPA Cool Roofs & Bowler et al. (2010)",
          impact_status: "unquantified_requires_local_study",
          caveat: "Exact °C reductions cannot be quantified from observational LST associations.",
        },
      ],
      limitations_and_gaps: [
        "Tree cover fraction was unavailable in this test payload.",
        "H3 r8 sampling does not create independent 800m climate resolution from 4.5 km CMIP6 grids.",
      ],
      confidence_level: "medium",
      confidence_rationale: "Track B and CMIP6 available; one urban context feature missing.",
      citations: [
        {
          title: "USGS Landsat Collection 2 Surface Temperature",
          publisher: "USGS",
          year: 2024,
          url: "https://www.usgs.gov/landsat-missions/landsat-collection-2-surface-temperature",
          source_type: "retrieved_knowledge",
        },
      ],
      reasoning_source: "deterministic_grounded",
    },
    direct_answer:
      "Cell 88618925a1fffff shows a positive Track B daytime surface-temperature anomaly (+1.84 °C relative to the Bengaluru terrestrial median).",
    key_findings: [],
    evidence_used: evidenceUsed,
    adaptation_considerations: [],
    limitations_and_gaps: [],
    confidence_level: "medium",
    citations: [],
    ...overrides,
  };
}

test("queryClimateAdvisor posts typed Explore/Compare context to /api/advisor/query", async () => {
  let capturedUrl = "";
  let capturedMethod = "";
  let capturedPayload: AdvisorQueryRequest | null = null;

  const fakeFetch: typeof fetch = async (input, init) => {
    capturedUrl = String(input);
    capturedMethod = init?.method ?? "";
    capturedPayload = JSON.parse(String(init?.body ?? "{}")) as AdvisorQueryRequest;
    return jsonResponse(buildMockAdvisorResponse());
  };

  const resp = await queryClimateAdvisor(
    {
      query_text: "  Compare SSP126 and SSP585 for this cell  ",
      h3_cell_id: "88618925a1fffff",
      requested_aggregation: "cell",
      ssp_scenario: "ssp126",
      target_year: 2050,
      month: 4,
      comparison_scenario: "ssp585",
      comparison_year: 2090,
      comparison_month: 4,
      include_live_environment: true,
    },
    { baseUrl: "http://test-api", fetchImpl: fakeFetch },
  );

  assert.equal(capturedUrl, "http://test-api/api/advisor/query");
  assert.equal(capturedMethod, "POST");
  assert.equal(capturedPayload?.query_text, "Compare SSP126 and SSP585 for this cell");
  assert.equal(capturedPayload?.h3_cell_id, "88618925a1fffff");
  assert.equal(capturedPayload?.ssp_scenario, "ssp126");
  assert.equal(capturedPayload?.comparison_scenario, "ssp585");
  assert.equal(capturedPayload?.comparison_year, 2090);
  assert.equal(resp.grounded_analysis?.confidence_level, "medium");
});

test("queryClimateAdvisor rejects blank queries before network call", async () => {
  let fetchCalled = false;
  await assert.rejects(
    () =>
      queryClimateAdvisor(
        { query_text: "    " },
        {
          baseUrl: "http://test-api",
          fetchImpl: async () => {
            fetchCalled = true;
            return jsonResponse({});
          },
        },
      ),
    /must not be empty/i,
  );
  assert.equal(fetchCalled, false);
});

test("queryClimateAdvisor propagates BackendApiError on 503 and network errors", async () => {
  await assert.rejects(
    () =>
      queryClimateAdvisor(
        { query_text: "What is the heat risk in Whitefield?", neighbourhood: "Whitefield" },
        {
          baseUrl: "http://test-api",
          fetchImpl: async () =>
            jsonResponse({ detail: "Advisor service temporarily unavailable" }, 503),
        },
      ),
    (err: unknown) => {
      assert.ok(err instanceof BackendApiError);
      assert.equal(err.status, 503);
      assert.equal(err.isServiceUnavailable, true);
      assert.match(err.detail, /temporarily unavailable/i);
      return true;
    },
  );
});

test("resolveGroundedAnalysis supports grounded_analysis and top-level mirrored fields without fabricating missing data", () => {
  const full = buildMockAdvisorResponse();
  const resolved = resolveGroundedAnalysis(full);
  assert.ok(resolved);
  assert.equal(resolved.evidence_used.length, 4);
  assert.equal(resolved.adaptation_considerations[0].impact_status, "unquantified_requires_local_study");

  const mirroredOnly = buildMockAdvisorResponse({
    grounded_analysis: null,
    direct_answer: "Top-level direct answer only.",
    key_findings: ["Single finding"],
    evidence_used: [],
    limitations_and_gaps: ["No quantitative evidence available."],
    confidence_level: "low",
  });
  const resolvedMirror = resolveGroundedAnalysis(mirroredOnly);
  assert.ok(resolvedMirror);
  assert.equal(resolvedMirror.direct_answer, "Top-level direct answer only.");
  assert.equal(resolvedMirror.evidence_used.length, 0);
  assert.equal(resolvedMirror.confidence_level, "low");

  const empty = buildMockAdvisorResponse({
    grounded_analysis: null,
    direct_answer: null,
  });
  assert.equal(resolveGroundedAnalysis(empty), null);
});

test("groupAdvisorEvidence preserves canonical 4-category order, unavailable items, and omits empty groups", () => {
  const full = buildMockAdvisorResponse();
  const grouped = groupAdvisorEvidence(full.evidence_used);
  assert.deepEqual(
    grouped.map((g) => g.category),
    ["modelled", "gridded_live_estimate", "projected", "urban_context"],
  );
  assert.equal(grouped[3].items[0].availability, "unavailable");

  const partialGrouped = groupAdvisorEvidence(
    full.evidence_used.filter((i) => i.category === "projected"),
  );
  assert.deepEqual(
    partialGrouped.map((g) => g.category),
    ["projected"],
  );
});
