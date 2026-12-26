import assert from "node:assert/strict";
import test from "node:test";

import {
  fetchRobustHeatRelationships,
  fetchSpatialHeatAutocorrelation,
  fetchUrbanPeriUrbanAnalysis,
} from "../spatialHeatClient";
import { sharedApiCache } from "../config";

test("fetchSpatialHeatAutocorrelation passes scope and returns Moran summary", async () => {
  sharedApiCache.clear();
  let capturedUrl = "";
  const originalFetch = globalThis.fetch;
  globalThis.fetch = (async (input: RequestInfo | URL) => {
    capturedUrl = String(input);
    return new Response(
      JSON.stringify({
        scope: "gba_wards",
        scope_label: "GBA 369 Wards",
        weights_specification: "Queen",
        island_count: 0,
        median_neighbors: 6,
        permutations: 499,
        global_moran: [],
        local_lisa_gba_day: null,
        local_lisa_gba_night: null,
        scientific_disclaimer: "Observational only",
      }),
      { status: 200, headers: { "Content-Type": "application/json" } },
    );
  }) as typeof fetch;

  try {
    const res = await fetchSpatialHeatAutocorrelation("gba_wards", { bypassCache: true });
    assert.ok(capturedUrl.includes("/api/spatial-heat/autocorrelation?scope=gba_wards"));
    assert.equal(res.island_count, 0);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("fetchUrbanPeriUrbanAnalysis calls /api/spatial-heat/urban-peri-urban", async () => {
  sharedApiCache.clear();
  let capturedUrl = "";
  const originalFetch = globalThis.fetch;
  globalThis.fetch = (async (input: RequestInfo | URL) => {
    capturedUrl = String(input);
    return new Response(
      JSON.stringify({
        spatial_unit: "unique_viirs_native_pixel",
        total_unique_pixels: 4217,
        admin_strata: [],
        landcover_strata: [],
        pooled_built_vs_day_rho: -0.25,
        pooled_built_vs_night_rho: 0.58,
        pooled_cropland_vs_day_rho: 0.62,
        pooled_cropland_vs_night_rho: -0.5,
        reversal_finding: "Compositional shift",
        classification_limitations: [],
        scientific_disclaimer: "Observational only",
      }),
      { status: 200, headers: { "Content-Type": "application/json" } },
    );
  }) as typeof fetch;

  try {
    const res = await fetchUrbanPeriUrbanAnalysis({ bypassCache: true });
    assert.ok(capturedUrl.endsWith("/api/spatial-heat/urban-peri-urban"));
    assert.equal(res.total_unique_pixels, 4217);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("fetchRobustHeatRelationships passes spatial scope", async () => {
  sharedApiCache.clear();
  let capturedUrl = "";
  const originalFetch = globalThis.fetch;
  globalThis.fetch = (async (input: RequestInfo | URL) => {
    capturedUrl = String(input);
    return new Response(
      JSON.stringify({
        scope: "metro_unique_viirs_pixels",
        scope_label: "Metro Unique Pixels",
        spatial_unit: "unique_viirs_native_pixel",
        bootstrap_method: "H3 r6 spatial block bootstrap",
        stratification_control: "WorldCover strata",
        bootstrap_resamples: 300,
        relationships: [],
        scientific_disclaimer: "Observational only",
      }),
      { status: 200, headers: { "Content-Type": "application/json" } },
    );
  }) as typeof fetch;

  try {
    const res = await fetchRobustHeatRelationships("metro_unique_viirs_pixels", { bypassCache: true });
    assert.ok(capturedUrl.includes("/api/spatial-heat/robust-relationships?scope=metro_unique_viirs_pixels"));
    assert.equal(res.bootstrap_resamples, 300);
  } finally {
    globalThis.fetch = originalFetch;
  }
});
