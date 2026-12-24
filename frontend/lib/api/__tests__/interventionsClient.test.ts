import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";

import {
  fetchCrossWardInterventionComparison,
  fetchWardInterventions,
  formatTimeHorizonLabel,
  groupAdvisorEvidence,
  queryClimateAdvisor,
  sharedApiCache,
} from "../index";

const FRONTEND_ROOT = path.resolve(__dirname, "../../..");

function readFrontendSource(relPath: string): string {
  const direct = path.join(FRONTEND_ROOT, relPath);
  if (fs.existsSync(direct)) {
    return fs.readFileSync(direct, "utf8");
  }
  return fs.readFileSync(path.resolve(process.cwd(), relPath), "utf8");
}

test("1. Stage 8 API clients hit /api/interventions endpoints with exact parameters", async () => {
  sharedApiCache.clear();
  const urls: string[] = [];
  const fakeFetch: typeof fetch = async (input) => {
    urls.push(String(input));
    return new Response(
      JSON.stringify({
        city: "bengaluru",
        library_version: "gba_interventions_v1.0",
        ward_count: 63,
        suitability_counts: {},
        interventions: [],
        wards: [],
        scientific_guardrails: [],
      }),
      { status: 200, headers: { "Content-Type": "application/json" } },
    );
  };

  await fetchWardInterventions(
    "central_045",
    { year: 2050, scenario: "ssp585", model: "MIROC6", month: 4 },
    { baseUrl: "http://test-api", fetchImpl: fakeFetch },
  );
  await fetchCrossWardInterventionComparison(
    "cool_roofs",
    { year: 2050, scenario: "ssp245", month: 4, corporation: "Central" },
    { baseUrl: "http://test-api", fetchImpl: fakeFetch },
  );

  const u0 = new URL(urls[0]);
  assert.equal(u0.pathname, "/api/interventions/wards/central_045");
  assert.equal(u0.searchParams.get("scenario"), "ssp585");
  assert.equal(u0.searchParams.get("model"), "MIROC6");

  const u1 = new URL(urls[1]);
  assert.equal(u1.pathname, "/api/interventions/compare");
  assert.equal(u1.searchParams.get("intervention_id"), "cool_roofs");
  assert.equal(u1.searchParams.get("corporation"), "Central");

  assert.equal(formatTimeHorizonLabel("short_term"), "Short-term");
  assert.equal(formatTimeHorizonLabel("medium_term"), "Medium-term");
  assert.equal(formatTimeHorizonLabel("long_term"), "Long-term");
});

test("2. Stage 8 UI wiring: WardInterventionsSection disclosure, guardrails, and ward views", () => {
  const secSrc = readFrontendSource("components/explore/WardInterventionsSection.tsx");
  assert.match(secSrc, /Strong candidate/);
  assert.match(secSrc, /Potential candidate/);
  assert.match(secSrc, /Limited suitability/);
  assert.match(secSrc, /Missing Information Required Before Decision/);
  assert.match(secSrc, /Evidence Provenance/);
  assert.match(secSrc, /does .*not.* quantify cooling effectiveness/s);
  assert.match(secSrc, /<details/);

  const drawerSrc = readFrontendSource("components/explore/WardContextDrawer.tsx");
  assert.match(drawerSrc, /<WardInterventionsSection/);

  const dossierSrc = readFrontendSource("components/neighbourhood/WardDossierView.tsx");
  assert.match(dossierSrc, /<WardInterventionsSection/);
  assert.match(dossierSrc, /fetchWardInterventions/);

  const exploreSrc = readFrontendSource("components/explore/ExploreWorkspace.tsx");
  assert.match(exploreSrc, /fetchWardInterventions/);
});

test("3. Stage 9: Integrated Advisor client, deterministic_screening grouping, and follow-up UI wiring", async () => {
  const grouped = groupAdvisorEvidence([
    {
      category: "modelled",
      label: "API",
      value: "71.8",
      source: "Stage 7",
      spatial_resolution: "Ward",
      availability: "available",
    },
    {
      category: "deterministic_screening",
      label: "Stage 8 Intervention Screening",
      value: "9 strong, 1 potential",
      source: "Stage 8",
      spatial_resolution: "Ward",
      availability: "available",
    },
  ]);
  assert.equal(grouped.length, 2);
  assert.equal(grouped[1].category, "deterministic_screening");

  let captured: Record<string, unknown> | null = null;
  await queryClimateAdvisor(
    {
      query_text: "Compare central_004 with east_021",
      ward_uid: "central_004",
      comparison_ward_uid: "east_021",
      requested_aggregation: "ward",
    },
    {
      baseUrl: "http://test-api",
      fetchImpl: async (_input, init) => {
        captured = JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>;
        return new Response(
          JSON.stringify({
            interpreted_query: "test",
            direct_answer: "ok",
            key_findings: [],
            evidence_used: [],
            adaptation_considerations: [],
            limitations_and_gaps: [],
            citations: [],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      },
    },
  );
  assert.equal((captured as Record<string, unknown> | null)?.comparison_ward_uid, "east_021");

  const panelSrc = readFrontendSource("components/advisor/ClimateAdvisorPanel.tsx");
  assert.match(panelSrc, /Missing Information Before Decision/);
  assert.match(panelSrc, /Suggested Next Investigations/);
  assert.match(panelSrc, /Follow-up Questions \(Retains Active Context\)/);
  assert.match(panelSrc, /evidence_epistemic_note/);

  const drawerSrc = readFrontendSource("components/explore/WardContextDrawer.tsx");
  assert.match(drawerSrc, /followUpQuestions:/);
  assert.match(drawerSrc, /Compare cool roofs and urban tree planting/);
});
