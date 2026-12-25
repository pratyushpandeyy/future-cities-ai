import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import {
  findContainingWardUid,
  isWithinBengaluruBounds,
  joinUrbanGridWithAccessibilityScores,
  searchBengaluruLocations,
  type UrbanAccessibilityGridScoresResponse,
  type UrbanGridCell,
} from "../index";

const FRONTEND_ROOT = path.resolve(__dirname, "..", "..", "..");

function readFrontend(relPath: string): string {
  // Handle both source execution and compiled .tmp_ts_tests execution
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

test("Stage 12: Three basemap modes, style.load restoration, and slot vs beforeId architecture", () => {
  const basemapSrc = readFrontend("components/map/basemapManager.ts");
  assert.match(basemapSrc, /mapbox:\/\/styles\/mapbox\/dark-v11/);
  assert.match(basemapSrc, /mapbox:\/\/styles\/mapbox\/satellite-streets-v12/);
  assert.match(basemapSrc, /mapbox:\/\/styles\/mapbox\/standard/);
  assert.match(basemapSrc, /slot:\s*options\?\.slot\s*\?\?\s*"middle"/);
  assert.match(basemapSrc, /fill-emissive-strength/);
  assert.match(basemapSrc, /lightPreset/);
  assert.match(basemapSrc, /findFirstSymbolLayerId/);

  const mapSrc = readFrontend("components/MapboxView.tsx");
  assert.match(mapSrc, /map\.once\("style\.load",\s*handleStyleRestored\)/);
  assert.match(mapSrc, /map\.setStyle\(targetStyleUrl\)/);
  assert.match(mapSrc, /map\.off\("style\.load",\s*handleStyleRestored\)/);
  assert.match(mapSrc, /setStyleEpoch/);
  assert.match(mapSrc, /maxZoom:\s*18\.5/);
});

test("Stage 12: Paint-only opacity effect decoupled from source.setData", () => {
  const mapSrc = readFrontend("components/MapboxView.tsx");
  // Dedicated paint-only opacity useEffect calls setPaintProperty without setData
  const opacityBlockMatch = mapSrc.match(
    /\/\/ Paint-only opacity update[\s\S]*?\[urbanH3Opacity,\s*basemapMode,\s*styleEpoch\]/,
  );
  assert.ok(opacityBlockMatch, "Missing dedicated paint-only opacity useEffect");
  assert.match(opacityBlockMatch[0], /setPaintProperty/);
  assert.doesNotMatch(opacityBlockMatch[0], /setData/);
});

test("Stage 12: 5-group GIS layer registry, mutual exclusion, and building height disclosure", () => {
  const regSrc = readFrontend("components/map/mapLayerRegistry.ts");
  for (const group of [
    "climate",
    "vulnerability",
    "urban_morphology",
    "accessibility",
    "administrative",
  ]) {
    assert.match(regSrc, new RegExp(`key:\\s*"${group}"`));
  }
  assert.match(regSrc, /selectPrimaryAnalyticalLayer/);
  assert.match(regSrc, /indicative visual context, not a verified LiDAR/);
  assert.match(regSrc, /R² ≈ 0\.20/);

  const morphSrc = readFrontend("components/map/morphologyLayerManager.ts");
  assert.match(morphSrc, /BUILDING_FOOTPRINT_MIN_ZOOM\s*=\s*13\.5/);
  assert.match(morphSrc, /BUILDING_3D_MIN_ZOOM\s*=\s*14\.5/);
  assert.match(morphSrc, /"source-layer":\s*"building"/);
  assert.doesNotMatch(morphSrc, /buildings\.geojson/i);
});

test("Stage 12: Accessibility sublayers join existing API fields without fabricating missing cells", () => {
  const gridCells: UrbanGridCell[] = [
    {
      h3_cell_id: "cell_a",
      resolution: 8,
      centroid_latitude: 12.97,
      centroid_longitude: 77.59,
      polygon: [
        [77.58, 12.96],
        [77.60, 12.96],
        [77.60, 12.98],
        [77.58, 12.96],
      ],
    },
    {
      h3_cell_id: "cell_b",
      resolution: 8,
      centroid_latitude: 12.98,
      centroid_longitude: 77.60,
      polygon: [
        [77.59, 12.97],
        [77.61, 12.97],
        [77.61, 12.99],
        [77.59, 12.97],
      ],
    },
  ];

  const accessResp = {
    location: "bengaluru",
    supported: true,
    h3_resolution: 8,
    cell_count: 2,
    distance_method: "osm_pedestrian_network_shortest_path",
    coverage_diagnostics: {},
    methodology: {},
    provenance: {},
    warnings: [],
    data_quality: "complete",
    message: "ok",
    cells: [
      {
        h3_cell_id: "cell_a",
        network_accessibility_score: 82.5,
        network_connectivity_score: 74.0,
        nearest_park_walk_m: 400,
        nearest_hospital_walk_m: 1000,
        park_available: true,
        hospital_available: true,
        cell_snap_distance_m: 12,
        park_snap_distance_m: 15,
        hospital_snap_distance_m: 20,
        walk_node_count: 45,
        walk_edge_length_m: 3200,
        status: "ok",
        score_completeness: "complete",
      },
      {
        h3_cell_id: "cell_b",
        network_accessibility_score: null,
        network_connectivity_score: null,
        nearest_park_walk_m: null,
        nearest_hospital_walk_m: null,
        park_available: false,
        hospital_available: false,
        cell_snap_distance_m: null,
        park_snap_distance_m: null,
        hospital_snap_distance_m: null,
        walk_node_count: 0,
        walk_edge_length_m: 0,
        status: "unmapped_network",
        score_completeness: "unavailable",
      },
    ],
  } as unknown as UrbanAccessibilityGridScoresResponse;

  const park = joinUrbanGridWithAccessibilityScores(gridCells, accessResp, "park");
  assert.equal(park.validRendered, 1);
  assert.equal(park.unavailableRendered, 1);
  assert.equal(park.records[0].score, 80); // (1 - 400/2000) * 100
  assert.equal(park.records[0].raw_walk_m, 400);
  assert.equal(park.records[1].unavailable, true);

  const hosp = joinUrbanGridWithAccessibilityScores(gridCells, accessResp, "healthcare");
  assert.equal(hosp.records[0].score, 80); // (1 - 1000/5000) * 100
  assert.equal(hosp.records[1].unavailable, true);

  const conn = joinUrbanGridWithAccessibilityScores(gridCells, accessResp, "connectivity");
  assert.equal(conn.records[0].score, 74);
  assert.equal(conn.records[1].unavailable, true);
});

test("Stage 12: EvidenceQualityStrip wired into WardDrawer, CellDrawer, WardDossier with honest Dirichlet wording", () => {
  const stripSrc = readFrontend("components/explore/EvidenceQualityStrip.tsx");
  assert.match(
    stripSrc,
    /Weight-sensitivity rank interval across 5,000 Dirichlet weight draws/,
  );
  assert.doesNotMatch(stripSrc, /confidence interval/i);
  assert.match(stripSrc, /Sub-H3-r8 ward/);

  for (const f of [
    "components/explore/WardContextDrawer.tsx",
    "components/explore/CellContextDrawer.tsx",
    "components/neighbourhood/WardDossierView.tsx",
  ]) {
    const src = readFrontend(f);
    assert.match(src, /EvidenceQualityStrip/);
  }
});

test("Stage 12: ScenarioContext P2 URL-sync race fix decouples hydration from replaceState", () => {
  const ctxSrc = readFrontend("lib/scenario/ScenarioContext.tsx");
  assert.match(ctxSrc, /lastHydratedSearchParamsRef/);
  assert.match(ctxSrc, /popstate/);
  // Hydration effect must depend on [searchParams, onHydrateFromUrl], NOT scenario
  assert.match(ctxSrc, /\[searchParams,\s*onHydrateFromUrl\]/);
});

test("Stage 12.1: Arbitrary Bengaluru locality search resolves Hoodi and never falls back to Shantala Nagar", async () => {
  const fakeFetch: typeof fetch = async (input) => {
    const url = String(input);
    if (url.includes("/api/urban-wards?search=Hoodi")) {
      return new Response(
        JSON.stringify({
          wards: [
            {
              gba_ward_uid: "east_014",
              ward_name: "Hoodi",
              corporation: "East",
              centroid_latitude: 12.9916,
              centroid_longitude: 77.7162,
            },
          ],
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    }
    if (url.includes("/api/search/suggestions")) {
      return new Response(JSON.stringify([]), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }
    return new Response(JSON.stringify({ features: [] }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  };

  const hoodiResults = await searchBengaluruLocations("Hoodi", {
    baseUrl: "http://test-api",
    fetchImpl: fakeFetch,
    mapboxToken: "",
    bypassCache: true,
  });
  assert.equal(hoodiResults.length, 1);
  assert.equal(hoodiResults[0].name, "Hoodi");
  assert.equal(hoodiResults[0].wardUid, "east_014");
  assert.equal(hoodiResults[0].resultType, "ward");
  assert.ok(Math.abs(hoodiResults[0].latitude - 12.9916) < 1e-4);
  assert.ok(Math.abs(hoodiResults[0].longitude - 77.7162) < 1e-4);

  // Unknown query returns empty array (never falls back to Shantala Nagar)
  const emptyResults = await searchBengaluruLocations("NonExistentPlaceXYZ", {
    baseUrl: "http://test-api",
    fetchImpl: async () =>
      new Response(JSON.stringify({ wards: [] }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    mapboxToken: "",
    bypassCache: true,
  });
  assert.equal(emptyResults.length, 0);
  assert.equal(isWithinBengaluruBounds(12.9916, 77.7162), true);
  assert.equal(isWithinBengaluruBounds(28.6139, 77.209), false);
});

test("Stage 12.1: findContainingWardUid resolves exact containing ward or null outside GBA", () => {
  const geo: GeoJSON.FeatureCollection = {
    type: "FeatureCollection",
    features: [
      {
        type: "Feature",
        properties: { gba_ward_uid: "east_014", ward_name: "Hoodi" },
        geometry: {
          type: "Polygon",
          coordinates: [
            [
              [77.70, 12.98],
              [77.73, 12.98],
              [77.73, 13.00],
              [77.70, 13.00],
              [77.70, 12.98],
            ],
          ],
        },
      },
    ],
  };
  assert.equal(findContainingWardUid(12.99, 77.715, geo), "east_014");
  assert.equal(findContainingWardUid(12.84, 77.66, geo), null);
});

test("Stage 12.1: MapboxView decouples visibility/selection/opacity and flies to exact searchTarget", () => {
  const mapSrc = readFrontend("components/MapboxView.tsx");
  assert.match(mapSrc, /styleReadyRef/);
  assert.match(mapSrc, /Fast visibility-only effect for contextual overlays/);
  assert.match(mapSrc, /Fast selection-only filter update/);
  assert.match(mapSrc, /center:\s*\[searchTarget\.lon,\s*searchTarget\.lat\]/);
  assert.match(mapSrc, /buildAnalyticalFillOpacityExpression/);

  const basemapSrc = readFrontend("components/map/basemapManager.ts");
  assert.match(basemapSrc, /mode === "satellite" \? 0\.68/);
  assert.match(basemapSrc, /13\.5,/);
  assert.match(basemapSrc, /16,/);
});
