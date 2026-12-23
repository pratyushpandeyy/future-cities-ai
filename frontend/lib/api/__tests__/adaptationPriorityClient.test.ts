import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";

import {
  buildAdaptationPriorityGeoJson,
  fetchAdaptationPriorityWardDetail,
  fetchAdaptationPriorityWards,
  sharedApiCache,
  type AdaptationPriorityWardsResponse,
} from "../index";

const FRONTEND_ROOT = path.resolve(__dirname, "../../..");

function readFrontendSource(relPath: string): string {
  const direct = path.join(FRONTEND_ROOT, relPath);
  if (fs.existsSync(direct)) {
    return fs.readFileSync(direct, "utf8");
  }
  return fs.readFileSync(path.resolve(process.cwd(), relPath), "utf8");
}

const SAMPLE_BOUNDARIES: GeoJSON.FeatureCollection = {
  type: "FeatureCollection",
  features: [
    {
      type: "Feature",
      properties: { gba_ward_uid: "central_045", ward_name: "K.R Market", corporation: "Central", is_small_ward_sub_h3_r8: true },
      geometry: { type: "Polygon", coordinates: [[[77.57, 12.96], [77.58, 12.96], [77.58, 12.97], [77.57, 12.96]]] },
    },
    {
      type: "Feature",
      properties: { gba_ward_uid: "east_010", ward_name: "Varthur", corporation: "East", is_small_ward_sub_h3_r8: false },
      geometry: { type: "Polygon", coordinates: [[[77.74, 12.94], [77.75, 12.94], [77.75, 12.95], [77.74, 12.94]]] },
    },
  ],
};

const SAMPLE_PRIORITY: AdaptationPriorityWardsResponse = {
  city: "bengaluru",
  methodology_version: "gba_adaptation_priority_v1.0",
  administrative_framework: "GBA 369 Wards",
  ward_count: 2,
  eligible_ward_count: 1,
  complete_ward_count: 1,
  partial_ward_count: 0,
  unavailable_ward_count: 1,
  small_ward_count: 1,
  category_counts: { "Very High": 1, High: 0, Moderate: 0, Low: 0, Unavailable: 1 },
  scenario: "ssp245",
  resolved_ssp: "ssp245",
  ssp_label: "SSP2-4.5",
  model: "ensemble_median",
  year: 2050,
  resolved_climate_period: "2041-2060",
  month: 4,
  climate_native_resolution: "2.5 arc-minutes (~4.5 km)",
  wards: [
    {
      gba_ward_uid: "central_045",
      ward_name: "K.R Market",
      corporation: "Central",
      ward_area_km2: 0.73,
      intersecting_h3_cell_count: 6,
      is_small_ward_sub_h3_r8: true,
      underlying_resolution_warning: "Small ward warning",
      priority_score: 73.4,
      priority_category: "Very High",
      baseline_rank: 12,
      eligible_ward_count: 369,
      heat_hazard_score: 56.4,
      population_exposure_score: 100.0,
      heat_sensitivity_score: 82.1,
      adaptive_capacity_deficit_score: 55.1,
      green_cooling_score: 12.0,
      network_accessibility_score: 77.8,
      composite_vulnerability_comparison: 74.0,
      track_b_delta_lst_diagnostic: -2.56,
      dominant_driver: "Population Exposure",
      data_completeness: "complete",
      min_dimension_coverage_fraction: 1.0,
      missing_dimensions: [],
      effective_weights: { H: 0.25, E: 0.25, S: 0.25, A: 0.25 },
      ranking_robustness: "high",
    },
    {
      gba_ward_uid: "east_010",
      ward_name: "Varthur",
      corporation: "East",
      ward_area_km2: 5.2,
      intersecting_h3_cell_count: 12,
      is_small_ward_sub_h3_r8: false,
      priority_score: null,
      priority_category: "Unavailable",
      baseline_rank: null,
      eligible_ward_count: 369,
      heat_hazard_score: null,
      population_exposure_score: null,
      heat_sensitivity_score: null,
      adaptive_capacity_deficit_score: null,
      green_cooling_score: null,
      network_accessibility_score: null,
      composite_vulnerability_comparison: null,
      track_b_delta_lst_diagnostic: null,
      data_completeness: "unavailable",
      min_dimension_coverage_fraction: 0.0,
      missing_dimensions: ["H", "E", "S", "A"],
      effective_weights: {},
      ranking_robustness: "unavailable",
    },
  ],
  provenance: {},
  generation_time_ms: 12.0,
};

test("1. buildAdaptationPriorityGeoJson joins by gba_ward_uid, filters corporation, and preserves unavailable state", () => {
  const all = buildAdaptationPriorityGeoJson(SAMPLE_BOUNDARIES, SAMPLE_PRIORITY, "central_045", null);
  assert.equal(all.renderedWards, 2);
  assert.equal(all.validWards, 1);
  assert.equal(all.unavailableWards, 1);

  const p0 = all.geojson.features[0].properties as Record<string, unknown>;
  const p1 = all.geojson.features[1].properties as Record<string, unknown>;
  assert.equal(p0.score, 73.4);
  assert.equal(p0.selected, true);
  assert.equal(p0.unavailable, false);
  assert.match(String(p0.hover_value), /73\.4 \/ 100 · Very High/);
  assert.equal(p1.unavailable, true);
  assert.equal(p1.hover_value, "Unavailable");

  const centralOnly = buildAdaptationPriorityGeoJson(SAMPLE_BOUNDARIES, SAMPLE_PRIORITY, null, "Central");
  assert.equal(centralOnly.renderedWards, 1);
});

test("2. Stage 7 API clients hit /api/adaptation-priority endpoints with exact scenario parameters", async () => {
  sharedApiCache.clear();
  const urls: string[] = [];
  const fakeFetch: typeof fetch = async (input) => {
    urls.push(String(input));
    return new Response(JSON.stringify(SAMPLE_PRIORITY), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  };

  await fetchAdaptationPriorityWards(
    { year: 2050, scenario: "ssp585", model: "MIROC6", month: 4, corporation: "Central" },
    { baseUrl: "http://test-api", fetchImpl: fakeFetch },
  );
  await fetchAdaptationPriorityWardDetail(
    "central_045",
    { year: 2050, scenario: "ssp585", month: 4 },
    { baseUrl: "http://test-api", fetchImpl: fakeFetch },
  );

  const u0 = new URL(urls[0]);
  assert.equal(u0.pathname, "/api/adaptation-priority/wards");
  assert.equal(u0.searchParams.get("scenario"), "ssp585");
  assert.equal(u0.searchParams.get("model"), "MIROC6");
  assert.equal(u0.searchParams.get("corporation"), "Central");

  const u1 = new URL(urls[1]);
  assert.equal(u1.pathname, "/api/adaptation-priority/wards/central_045");
});

test("3. Stage 7 UI wiring: MapLayerDock, MapboxView, ExploreWorkspace, WardContextDrawer, and WardDossierView", () => {
  const dockSrc = readFrontendSource("components/explore/MapLayerDock.tsx");
  assert.match(dockSrc, /adaptation_priority/);
  assert.match(dockSrc, /Adaptation Priority Index \(API\)/);

  const mapSrc = readFrontendSource("components/MapboxView.tsx");
  assert.match(mapSrc, /buildAdaptationPriorityGeoJson/);
  assert.match(mapSrc, /activeLayer === "adaptation_priority"/);

  const exploreSrc = readFrontendSource("components/explore/ExploreWorkspace.tsx");
  assert.match(exploreSrc, /fetchAdaptationPriorityWards/);
  assert.match(exploreSrc, /fetchAdaptationPriorityWardDetail/);

  const drawerSrc = readFrontendSource("components/explore/WardContextDrawer.tsx");
  assert.match(drawerSrc, /<WardAdaptationPrioritySection/);

  const dossierSrc = readFrontendSource("components/neighbourhood/WardDossierView.tsx");
  assert.match(dossierSrc, /<WardAdaptationPrioritySection/);
  assert.match(dossierSrc, /fetchAdaptationPriorityWardDetail/);
});
