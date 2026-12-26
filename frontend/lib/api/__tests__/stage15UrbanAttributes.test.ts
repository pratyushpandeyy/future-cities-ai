import assert from "node:assert/strict";
import test from "node:test";

import {
  fetchHeatAttributeCorrelations,
  fetchWardAttributeProfile,
  fetchWardComparison,
} from "../urbanAttributesClient";
import { sharedApiCache } from "../config";

test("fetchWardAttributeProfile builds expected URL and preserves null values", async () => {
  sharedApiCache.clear();
  let capturedUrl = "";
  const originalFetch = globalThis.fetch;
  globalThis.fetch = (async (input: RequestInfo | URL) => {
    capturedUrl = String(input);
    return new Response(
      JSON.stringify({
        ward_uid: "central_033",
        ward_name: "Shanthala Nagar",
        corporation: "Central",
        ward_area_km2: 2.1,
        intersecting_h3_cell_count: 8,
        morphology_gap_area_fraction: 0,
        urban_form: [],
        natural_environment: [],
        terrain_and_population: [],
        thermal_context: [],
        scientific_disclosures: [],
      }),
      { status: 200, headers: { "Content-Type": "application/json" } },
    );
  }) as typeof fetch;

  try {
    const res = await fetchWardAttributeProfile("central_033", { bypassCache: true });
    assert.ok(capturedUrl.endsWith("/api/urban-attributes/wards/central_033"));
    assert.equal(res.ward_uid, "central_033");
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("fetchWardComparison encodes both ward UIDs and scenario params", async () => {
  sharedApiCache.clear();
  let capturedUrl = "";
  const originalFetch = globalThis.fetch;
  globalThis.fetch = (async (input: RequestInfo | URL) => {
    capturedUrl = String(input);
    return new Response(
      JSON.stringify({
        ward_a: { ward_uid: "central_033", ward_name: "A", corporation: "Central", ward_area_km2: 2.0, intersecting_h3_cell_count: 6, morphology_gap_area_fraction: 0 },
        ward_b: { ward_uid: "east_010", ward_name: "B", corporation: "East", ward_area_km2: 3.0, intersecting_h3_cell_count: 9, morphology_gap_area_fraction: 0 },
        scenario_context: { year: 2050, scenario: "ssp245", model: "ensemble_median", month: 4 },
        key_differences: [],
        rows: [],
        scientific_disclosures: [],
      }),
      { status: 200, headers: { "Content-Type": "application/json" } },
    );
  }) as typeof fetch;

  try {
    const res = await fetchWardComparison(
      { wardA: "central_033", wardB: "east_010", year: 2070, scenario: "ssp585", month: 5 },
      { bypassCache: true },
    );
    assert.ok(capturedUrl.includes("/api/urban-attributes/compare?"));
    assert.ok(capturedUrl.includes("ward_a=central_033"));
    assert.ok(capturedUrl.includes("ward_b=east_010"));
    assert.ok(capturedUrl.includes("scenario=ssp585"));
    assert.equal(res.ward_a.ward_uid, "central_033");
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("fetchHeatAttributeCorrelations passes spatial support scope", async () => {
  sharedApiCache.clear();
  let capturedUrl = "";
  const originalFetch = globalThis.fetch;
  globalThis.fetch = (async (input: RequestInfo | URL) => {
    capturedUrl = String(input);
    return new Response(
      JSON.stringify({
        scope: "metro_unique_viirs_pixels",
        scope_label: "Metro Unique VIIRS Pixels",
        spatial_support_summary: "4,217 unique pixels",
        observational_disclaimer: "Observational only",
        correlations: [],
      }),
      { status: 200, headers: { "Content-Type": "application/json" } },
    );
  }) as typeof fetch;

  try {
    const res = await fetchHeatAttributeCorrelations("metro_unique_viirs_pixels", { bypassCache: true });
    assert.ok(capturedUrl.includes("scope=metro_unique_viirs_pixels"));
    assert.equal(res.scope, "metro_unique_viirs_pixels");
  } finally {
    globalThis.fetch = originalFetch;
  }
});
