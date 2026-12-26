import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import {
  buildWardChoroplethGeoJson,
  type UrbanWardGridScoresResponse,
} from "../index";

const FRONTEND_ROOT = path.resolve(__dirname, "..", "..", "..");

function readFrontend(relPath: string): string {
  const candidates = [
    path.join(FRONTEND_ROOT, relPath),
    path.resolve(process.cwd(), relPath),
    path.resolve(process.cwd(), "frontend", relPath),
  ];
  for (const p of candidates) {
    if (fs.existsSync(p)) {
      return fs.readFileSync(p, "utf8");
    }
  }
  throw new Error(`Could not locate frontend file: ${relPath}`);
}

test("Stage 12.3: Geography mode is decoupled from analytical layer selection and never silently switches", () => {
  const regSrc = readFrontend("components/map/mapLayerRegistry.ts");
  assert.match(regSrc, /export function isLayerCompatibleWithGeography/);
  assert.match(regSrc, /geographyMode:\s*currentGeographyMode/);

  const exploreSrc = readFrontend("components/explore/ExploreWorkspace.tsx");
  assert.match(exploreSrc, /searchParams\.get\("geography"\)/);
  assert.match(exploreSrc, /current\.set\("geography",\s*geographyMode\)/);
  assert.match(exploreSrc, /addEventListener\("popstate",\s*handlePopState\)/);
  // handleSelectLayer must NOT call setGeographyMode
  const selectLayerBlock = exploreSrc.match(
    /const handleSelectLayer = useCallback\([\s\S]*?\[geographyMode,\s*h3Resolution\],/,
  );
  assert.ok(selectLayerBlock, "Missing handleSelectLayer");
  assert.doesNotMatch(selectLayerBlock[0], /setGeographyMode/);
});

test("Stage 12.3: Metropolitan & GBA Wards selector, GBA boundary legend, and explicit API switch prompt", () => {
  const dockSrc = readFrontend("components/explore/MapLayerDock.tsx");
  assert.match(dockSrc, /4,752 H3 cells · ~3,502 km²/);
  assert.match(dockSrc, /369 official wards · 717 km²/);
  assert.match(dockSrc, /GBA Municipal Boundary/);
  assert.match(dockSrc, /Inside GBA \(1,043\)/);
  assert.match(dockSrc, /Outside GBA \/ Metro \(3,709\)/);
  assert.match(dockSrc, /Adaptation Priority Index is GBA Wards Only/);
  assert.match(dockSrc, /Switch to GBA Wards/);
  assert.match(dockSrc, /GBA Wards Only/);

  const mapSrc = readFrontend("components/MapboxView.tsx");
  assert.match(mapSrc, /isWardOnlyLayerInH3/);
  assert.match(mapSrc, /isMetroReferenceOverlay/);
});

test("Stage 12.3: Ward choropleth supports Park, Healthcare, and Street Connectivity sublayers without fabricating missing values", () => {
  const wardsGeoJson: GeoJSON.FeatureCollection = {
    type: "FeatureCollection",
    features: [
      {
        type: "Feature",
        properties: {
          gba_ward_uid: "central_033",
          ward_name: "Dharmaraya Swamy Temple Ward",
          corporation: "Central",
          is_small_ward_sub_h3_r8: true,
        },
        geometry: {
          type: "Polygon",
          coordinates: [
            [
              [77.57, 12.96],
              [77.58, 12.96],
              [77.58, 12.97],
              [77.57, 12.96],
            ],
          ],
        },
      },
      {
        type: "Feature",
        properties: {
          gba_ward_uid: "east_099",
          ward_name: "Unmapped Test Ward",
          corporation: "East",
          is_small_ward_sub_h3_r8: false,
        },
        geometry: {
          type: "Polygon",
          coordinates: [
            [
              [77.70, 12.96],
              [77.71, 12.96],
              [77.71, 12.97],
              [77.70, 12.96],
            ],
          ],
        },
      },
    ],
  };

  const gridScores = {
    city: "bengaluru",
    administrative_framework: "GBA 369 Wards",
    ward_count: 2,
    small_ward_count: 1,
    scenario: "ssp245",
    model: "ensemble_median",
    year: 2050,
    climate_native_resolution: "2.5 arc-minutes (~4.5 km)",
    geometry_asset_note: "",
    provenance: {},
    generation_time_ms: 1.0,
    wards: [
      {
        gba_ward_uid: "central_033",
        ward_name: "Dharmaraya Swamy Temple Ward",
        corporation: "Central",
        ward_area_km2: 0.42,
        intersecting_h3_cell_count: 3,
        is_small_ward_sub_h3_r8: true,
        predicted_delta_lst_c: 1.5,
        lst_coverage_fraction: 1.0,
        lst_completeness: "complete",
        composite_vulnerability_score: 68.0,
        heat_hazard_score: 56.0,
        heat_sensitivity_score: 78.0,
        green_cooling_score: 18.0,
        population_exposure_score: 88.0,
        vulnerability_coverage_fraction: 1.0,
        vulnerability_completeness: "complete",
        network_accessibility_score: 91.0,
        network_connectivity_score: 84.5,
        nearest_park_walk_m: 200,
        nearest_hospital_walk_m: 500,
        accessibility_coverage_fraction: 1.0,
        accessibility_completeness: "complete",
        cmip6_tmax_c: 35.1,
        cmip6_tmin_c: 22.1,
        cmip6_precipitation_mm: 40.0,
      },
      {
        gba_ward_uid: "east_099",
        ward_name: "Unmapped Test Ward",
        corporation: "East",
        ward_area_km2: 2.1,
        intersecting_h3_cell_count: 4,
        is_small_ward_sub_h3_r8: false,
        predicted_delta_lst_c: null,
        lst_coverage_fraction: 0.0,
        lst_completeness: "unavailable",
        composite_vulnerability_score: null,
        heat_hazard_score: null,
        heat_sensitivity_score: null,
        green_cooling_score: null,
        population_exposure_score: null,
        vulnerability_coverage_fraction: 0.0,
        vulnerability_completeness: "unavailable",
        network_accessibility_score: null,
        network_connectivity_score: null,
        nearest_park_walk_m: null,
        nearest_hospital_walk_m: null,
        accessibility_coverage_fraction: 0.0,
        accessibility_completeness: "unavailable",
        cmip6_tmax_c: null,
        cmip6_tmin_c: null,
        cmip6_precipitation_mm: null,
      },
    ],
  } as unknown as UrbanWardGridScoresResponse;

  const park = buildWardChoroplethGeoJson(wardsGeoJson, gridScores, "park_accessibility", null);
  assert.equal(park.validWards, 1);
  assert.equal(park.unavailableWards, 1);
  assert.equal((park.geojson.features[0].properties as Record<string, unknown>).score, 90);
  assert.equal((park.geojson.features[1].properties as Record<string, unknown>).unavailable, true);

  const hosp = buildWardChoroplethGeoJson(wardsGeoJson, gridScores, "healthcare_accessibility", null);
  assert.equal((hosp.geojson.features[0].properties as Record<string, unknown>).score, 90);
  assert.equal((hosp.geojson.features[1].properties as Record<string, unknown>).unavailable, true);

  const conn = buildWardChoroplethGeoJson(wardsGeoJson, gridScores, "street_connectivity", null);
  assert.equal((conn.geojson.features[0].properties as Record<string, unknown>).score, 84.5);
  assert.equal((conn.geojson.features[1].properties as Record<string, unknown>).unavailable, true);
});
