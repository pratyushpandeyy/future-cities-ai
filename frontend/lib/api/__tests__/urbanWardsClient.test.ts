import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";

import {
  buildWardChoroplethGeoJson,
  fetchUrbanWardBoundaries,
  fetchUrbanWardDetail,
  fetchUrbanWardGridScores,
  queryClimateAdvisor,
  sharedApiCache,
  type UrbanWardGridScoresResponse,
} from "../index";

const FRONTEND_ROOT = path.resolve(__dirname, "../../..");

function readFrontendSource(relPath: string): string {
  const direct = path.join(FRONTEND_ROOT, relPath);
  if (fs.existsSync(direct)) {
    return fs.readFileSync(direct, "utf8");
  }
  return fs.readFileSync(path.resolve(process.cwd(), relPath), "utf8");
}

const SAMPLE_WARDS_GEOJSON: GeoJSON.FeatureCollection = {
  type: "FeatureCollection",
  features: [
    {
      type: "Feature",
      properties: {
        gba_ward_uid: "west_088",
        ward_name: "Sangolli Rayanna Ward",
        corporation: "West",
        is_small_ward_sub_h3_r8: true,
      },
      geometry: {
        type: "Polygon",
        coordinates: [[[77.5, 12.95], [77.51, 12.95], [77.51, 12.96], [77.5, 12.95]]],
      },
    },
    {
      type: "Feature",
      properties: {
        gba_ward_uid: "east_001",
        ward_name: "Whitefield East",
        corporation: "East",
        is_small_ward_sub_h3_r8: false,
      },
      geometry: {
        type: "Polygon",
        coordinates: [[[77.72, 12.97], [77.74, 12.97], [77.74, 12.99], [77.72, 12.97]]],
      },
    },
  ],
};

const SAMPLE_SCORES: UrbanWardGridScoresResponse = {
  city: "bengaluru",
  administrative_framework: "Greater Bengaluru Authority (GBA) — 5 City Corporations, 369 Final Wards",
  ward_count: 2,
  small_ward_count: 1,
  scenario: "ssp245",
  resolved_ssp: "ssp245",
  ssp_label: "SSP2-4.5",
  model: "ensemble_median",
  year: 2050,
  resolved_climate_period: "2041-2060",
  month: 4,
  climate_native_resolution: "2.5 arc-minutes (~4.5 km)",
  geometry_asset_note: "Compact choropleth",
  wards: [
    {
      gba_ward_uid: "west_088",
      ward_name: "Sangolli Rayanna Ward",
      corporation: "West",
      ward_area_km2: 0.1973,
      intersecting_h3_cell_count: 3,
      is_small_ward_sub_h3_r8: true,
      underlying_resolution_warning: "Small ward warning",
      predicted_delta_lst_c: 1.85,
      lst_coverage_fraction: 1.0,
      lst_completeness: "complete",
      composite_vulnerability_score: 64.2,
      heat_hazard_score: 55.0,
      heat_sensitivity_score: 72.1,
      green_cooling_score: 28.4,
      population_exposure_score: 81.0,
      vulnerability_coverage_fraction: 1.0,
      vulnerability_completeness: "complete",
      network_accessibility_score: 76.5,
      accessibility_coverage_fraction: 0.66,
      accessibility_completeness: "partial",
      cmip6_tmax_c: 35.4,
      cmip6_tmin_c: 22.8,
      cmip6_precipitation_mm: 48.0,
    },
    {
      gba_ward_uid: "east_001",
      ward_name: "Whitefield East",
      corporation: "East",
      ward_area_km2: 4.12,
      intersecting_h3_cell_count: 10,
      is_small_ward_sub_h3_r8: false,
      underlying_resolution_warning: null,
      predicted_delta_lst_c: null,
      lst_coverage_fraction: 0.0,
      lst_completeness: "unavailable",
      composite_vulnerability_score: 58.1,
      heat_hazard_score: 54.0,
      heat_sensitivity_score: 61.0,
      green_cooling_score: 42.0,
      population_exposure_score: 65.0,
      vulnerability_coverage_fraction: 1.0,
      vulnerability_completeness: "complete",
      network_accessibility_score: null,
      accessibility_coverage_fraction: 0.0,
      accessibility_completeness: "unavailable",
      cmip6_tmax_c: 35.1,
      cmip6_tmin_c: 22.5,
      cmip6_precipitation_mm: 52.0,
    },
  ],
  provenance: {},
  generation_time_ms: 42.1,
};

test("1. buildWardChoroplethGeoJson joins strictly by gba_ward_uid and preserves unavailable and partial states", () => {
  const lst = buildWardChoroplethGeoJson(
    SAMPLE_WARDS_GEOJSON,
    SAMPLE_SCORES,
    "predicted_lst_anomaly",
    "west_088",
    null,
  );
  assert.equal(lst.renderedWards, 2);
  assert.equal(lst.validWards, 1);
  assert.equal(lst.unavailableWards, 1);

  const westProps = lst.geojson.features[0].properties as Record<string, unknown>;
  const eastProps = lst.geojson.features[1].properties as Record<string, unknown>;
  assert.equal(westProps.gba_ward_uid, "west_088");
  assert.equal(westProps.selected, true);
  assert.equal(westProps.unavailable, false);
  assert.equal(eastProps.unavailable, true);
  assert.equal(eastProps.hover_value, "Unavailable");

  // Accessibility preserves partial vs unavailable styling flags
  const acc = buildWardChoroplethGeoJson(
    SAMPLE_WARDS_GEOJSON,
    SAMPLE_SCORES,
    "network_accessibility",
    null,
    null,
  );
  assert.equal(acc.validWards, 1);
  assert.equal(acc.partialWards, 1);
  assert.equal(acc.unavailableWards, 1);
  assert.equal((acc.geojson.features[0].properties as Record<string, unknown>).partial, true);
  assert.equal((acc.geojson.features[1].properties as Record<string, unknown>).unavailable, true);
});

test("2. Corporation filtering filters ward polygons client-side without losing UID join", () => {
  const onlyWest = buildWardChoroplethGeoJson(
    SAMPLE_WARDS_GEOJSON,
    SAMPLE_SCORES,
    "composite_heat_vulnerability",
    null,
    "West",
  );
  assert.equal(onlyWest.renderedWards, 1);
  assert.equal(
    (onlyWest.geojson.features[0].properties as Record<string, unknown>).gba_ward_uid,
    "west_088",
  );
});

test("3. Ward API clients hit exact Stage 6C endpoints with scenario params and cache boundaries", async () => {
  sharedApiCache.clear();
  const captured: string[] = [];
  const fakeFetch: typeof fetch = async (input) => {
    const url = String(input);
    captured.push(url);
    return new Response(JSON.stringify({ ok: true, wards: [] }), {
      status: 200,
      headers: { "content-type": "application/json" },
    });
  };

  await fetchUrbanWardBoundaries({ baseUrl: "http://test-api", fetchImpl: fakeFetch });
  await fetchUrbanWardBoundaries({ baseUrl: "http://test-api", fetchImpl: fakeFetch });
  assert.equal(captured.length, 1, "Boundaries should be cached on second call");
  assert.equal(captured[0], "http://test-api/api/urban-wards/boundaries");

  await fetchUrbanWardGridScores(
    { year: 2090, scenario: "ssp585", model: "MIROC6", month: 5 },
    { baseUrl: "http://test-api", fetchImpl: fakeFetch },
  );
  const uScores = new URL(captured[1]);
  assert.equal(uScores.pathname, "/api/urban-wards/grid-scores");
  assert.equal(uScores.searchParams.get("scenario"), "ssp585");
  assert.equal(uScores.searchParams.get("model"), "MIROC6");
  assert.equal(uScores.searchParams.get("year"), "2090");
  assert.equal(uScores.searchParams.get("month"), "5");

  await fetchUrbanWardDetail(
    "west_088",
    { year: 2050, scenario: "ssp245", month: 4 },
    { baseUrl: "http://test-api", fetchImpl: fakeFetch },
  );
  const uDetail = new URL(captured[2]);
  assert.equal(uDetail.pathname, "/api/urban-wards/west_088");
});

test("4. ExploreWorkspace, MapLayerDock, MapboxView, and WardContextDrawer wire Stage 6D cleanly without breaking H3 or Mapbox lifecycle", () => {
  const exploreSrc = readFrontendSource("components/explore/ExploreWorkspace.tsx");
  assert.match(exploreSrc, /useState<"h3" \| "wards">\("h3"\)/);
  assert.match(exploreSrc, /fetchUrbanWardBoundaries/);
  assert.match(exploreSrc, /fetchUrbanWardGridScores/);
  assert.match(exploreSrc, /fetchUrbanWardDetail/);
  assert.match(exploreSrc, /<WardContextDrawer/);

  const dockSrc = readFrontendSource("components/explore/MapLayerDock.tsx");
  assert.match(dockSrc, /H3 Cells/);
  assert.match(dockSrc, /GBA Wards/);
  assert.match(dockSrc, /H3 r8 → Wards/);
  assert.match(dockSrc, /GBA_CORPORATIONS\.map/);

  const mapSrc = readFrontendSource("components/MapboxView.tsx");
  assert.match(mapSrc, /URBAN_WARD_SOURCE_ID/);
  assert.match(mapSrc, /URBAN_WARD_PARTIAL_LINE_LAYER_ID/);
  assert.match(mapSrc, /URBAN_CORP_LINE_LAYER_ID/);
  assert.match(mapSrc, /promoteId:\s*"gba_ward_uid"/);
  // Map initialization must remain strictly [mapId]
  assert.match(mapSrc, /map\.remove\(\);[\s\S]*?\},\s*\[mapId\]\);/);

  const wardDrawerSrc = readFrontendSource("components/explore/WardContextDrawer.tsx");
  assert.match(wardDrawerSrc, /underlying_resolution_warning/);
  assert.match(wardDrawerSrc, /valid_area_coverage_fraction/);
  assert.match(wardDrawerSrc, /ward headcount totals are not invented/);
});

test("5. Stage 6E: queryClimateAdvisor sends ward_uid and requested_aggregation='ward' without dropping scenario fields", async () => {
  let capturedBody: Record<string, unknown> | null = null;
  const fakeFetch: typeof fetch = async (_input, init) => {
    capturedBody = JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>;
    return new Response(
      JSON.stringify({
        interpreted_query: "ward test",
        direct_answer: "Ward answer",
        key_findings: [],
        evidence_used: [],
        adaptation_considerations: [],
        limitations_and_gaps: [],
        citations: [],
      }),
      { status: 200, headers: { "Content-Type": "application/json" } },
    );
  };

  await queryClimateAdvisor(
    {
      query_text: "Why does Shivajinagar have high vulnerability?",
      ward_uid: "GBA-CENTRAL-001",
      requested_aggregation: "ward",
      ssp_scenario: "ssp585",
      climate_model: "MIROC6",
      target_year: 2090,
      month: 5,
    },
    { baseUrl: "http://test-api", fetchImpl: fakeFetch },
  );

  assert.ok(capturedBody);
  assert.equal((capturedBody as Record<string, unknown>).ward_uid, "GBA-CENTRAL-001");
  assert.equal((capturedBody as Record<string, unknown>).requested_aggregation, "ward");
  assert.equal((capturedBody as Record<string, unknown>).ssp_scenario, "ssp585");
  assert.equal((capturedBody as Record<string, unknown>).climate_model, "MIROC6");
  assert.equal((capturedBody as Record<string, unknown>).target_year, 2090);
  assert.equal((capturedBody as Record<string, unknown>).month, 5);
});

test("6. Stage 6E: WardContextDrawer Advisor tab and NeighbourhoodDossier ?ward= route wiring", () => {
  const wardDrawerSrc = readFrontendSource("components/explore/WardContextDrawer.tsx");
  assert.match(wardDrawerSrc, /role="tablist"/);
  assert.match(wardDrawerSrc, /requested_aggregation:\s*"ward"/);
  assert.match(wardDrawerSrc, /ward_uid:\s*wardUid/);
  assert.match(wardDrawerSrc, /<ClimateAdvisorPanel/);
  assert.match(wardDrawerSrc, /\/neighbourhood\?ward=/);

  const dossierSrc = readFrontendSource("components/neighbourhood/NeighbourhoodDossier.tsx");
  assert.match(dossierSrc, /searchParams\.get\("ward"\)/);
  assert.match(dossierSrc, /<WardDossierView/);
  assert.match(dossierSrc, /function CellNeighbourhoodDossier/);

  const wardDossierSrc = readFrontendSource("components/neighbourhood/WardDossierView.tsx");
  assert.match(wardDossierSrc, /fetchUrbanWardDetail/);
  assert.match(wardDossierSrc, /requested_aggregation:\s*"ward"/);
  assert.match(wardDossierSrc, /ward_uid:\s*wardUid/);
  assert.match(wardDossierSrc, /SSP_OPTIONS\.map/);
  assert.match(wardDossierSrc, /underlying_resolution_warning/);
});
