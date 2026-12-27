import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";

import {
  DEFAULT_CMIP6_SCENARIO,
  MODEL_OPTIONS,
  PERIOD_OPTIONS,
  SSP_OPTIONS,
  buildAdvisorScenarioKey,
  mergeScenarioIntoSearchParams,
  monthToSeason,
  parseScenarioFromSearchParams,
  resolveClimateModelParam,
  scenariosEqual,
  sspToWarming,
  type Cmip6ScenarioSelection,
} from "../scenarioConfig";
import { fetchUrbanClimateDeployment, sharedApiCache } from "../../api";

const FRONTEND_ROOT = path.resolve(__dirname, "../../..");

function readFrontendSource(relPath: string): string {
  // Works both from source tree and compiled .tmp_ts_tests output
  const direct = path.join(FRONTEND_ROOT, relPath);
  if (fs.existsSync(direct)) {
    return fs.readFileSync(direct, "utf8");
  }
  const fromRepo = path.resolve(process.cwd(), relPath);
  return fs.readFileSync(fromRepo, "utf8");
}

test("1. URL scenario persistence preserves scenario and unrelated route params across navigation", () => {
  const chosen: Cmip6ScenarioSelection = {
    ssp: "ssp370",
    model: "MIROC6",
    year: 2070,
    month: 5,
  };

  const merged = mergeScenarioIntoSearchParams("cell=88618925a1fffff&name=Whitefield", chosen);
  assert.equal(merged.get("cell"), "88618925a1fffff");
  assert.equal(merged.get("name"), "Whitefield");
  assert.equal(merged.get("ssp"), "ssp370");
  assert.equal(merged.get("model"), "MIROC6");
  assert.equal(merged.get("year"), "2070");
  assert.equal(merged.get("month"), "5");

  const { scenario: reparsed, hasAnyScenarioParam } = parseScenarioFromSearchParams(merged);
  assert.equal(hasAnyScenarioParam, true);
  assert.equal(scenariosEqual(reparsed, chosen), true);
});

test("2. Invalid URL scenario parameters fall back safely to defaults", () => {
  const invalid = new URLSearchParams(
    "ssp=ssp999&model=FAKE_GCM&year=2045&month=15",
  );
  const { scenario, hasAnyScenarioParam } = parseScenarioFromSearchParams(invalid);
  assert.equal(hasAnyScenarioParam, true);
  assert.deepEqual(scenario, DEFAULT_CMIP6_SCENARIO);

  // Partial valid + partial invalid preserves valid values and falls back only invalid ones
  const partial = new URLSearchParams("ssp=SSP585&year=abc&month=1");
  const parsedPartial = parseScenarioFromSearchParams(partial);
  assert.equal(parsedPartial.scenario.ssp, "ssp585");
  assert.equal(parsedPartial.scenario.year, DEFAULT_CMIP6_SCENARIO.year);
  assert.equal(parsedPartial.scenario.month, 1);
  assert.equal(parsedPartial.scenario.model, DEFAULT_CMIP6_SCENARIO.model);
});

test("3. Explore scenario parameters map accurately to CMIP6 API and warming/season helpers", async () => {
  sharedApiCache.clear();
  const capturedUrls: string[] = [];
  const fakeFetch: typeof fetch = async (input) => {
    capturedUrls.push(String(input));
    return new Response(
      JSON.stringify({
        location: "bengaluru",
        supported: true,
        cell_count: 0,
        climate_source_summary: {},
        cell_features: [],
        warnings: [],
        data_quality: "ok",
      }),
      { status: 200, headers: { "content-type": "application/json" } },
    );
  };

  // Ensemble median omits `model` param
  await fetchUrbanClimateDeployment(
    {
      location: "bengaluru",
      year: 2050,
      scenario: "ssp245",
      model: resolveClimateModelParam("ensemble_median"),
      month: 4,
    },
    { baseUrl: "http://test-api", fetchImpl: fakeFetch },
  );
  const u1 = new URL(capturedUrls[0]);
  assert.equal(u1.searchParams.get("scenario"), "ssp245");
  assert.equal(u1.searchParams.get("year"), "2050");
  assert.equal(u1.searchParams.get("month"), "4");
  assert.equal(u1.searchParams.get("model"), null);

  // Explicit GCM sends exact model string
  await fetchUrbanClimateDeployment(
    {
      location: "bengaluru",
      year: 2090,
      scenario: "ssp585",
      model: resolveClimateModelParam("CNRM-CM6-1"),
      month: 8,
    },
    { baseUrl: "http://test-api", fetchImpl: fakeFetch },
  );
  const u2 = new URL(capturedUrls[1]);
  assert.equal(u2.searchParams.get("scenario"), "ssp585");
  assert.equal(u2.searchParams.get("year"), "2090");
  assert.equal(u2.searchParams.get("month"), "8");
  assert.equal(u2.searchParams.get("model"), "CNRM-CM6-1");

  assert.equal(monthToSeason(4), "Spring");
  assert.equal(monthToSeason(8), "Monsoon");
  assert.equal(monthToSeason(1), "Winter");
  assert.equal(sspToWarming("ssp126"), 1.7);
  assert.equal(sspToWarming("ssp585"), 3.8);
  assert.equal(SSP_OPTIONS.length, 4);
  assert.equal(PERIOD_OPTIONS.length, 4);
  assert.equal(MODEL_OPTIONS.length, 4);
});

test("4. Compare keeps Scenario A and Scenario B independent and does not mutate global scenario state", () => {
  const src = readFrontendSource("components/compare/CompareWorkspace.tsx");
  assert.doesNotMatch(src, /useScenario\(/);
  assert.match(src, /const \[scenarioA, setScenarioA\] = useState/);
  assert.match(src, /const \[scenarioB, setScenarioB\] = useState/);
  assert.match(src, /<ScenarioSelectors/);
});

test("5. Neighbourhood and Insights retain their 4-SSP and 4x4 comparison tables", () => {
  const neighbourhoodSrc = readFrontendSource(
    "components/neighbourhood/NeighbourhoodDossier.tsx",
  );
  assert.match(neighbourhoodSrc, /SSP_OPTIONS\.map/);
  assert.match(neighbourhoodSrc, /<ScenarioSelectors[\s\S]*showSsp=\{false\}/);

  const insightsSrc = readFrontendSource(
    "components/insights/InsightsWorkspace.tsx",
  );
  assert.match(insightsSrc, /SSP_OPTIONS\.flatMap/);
  assert.match(insightsSrc, /PERIOD_OPTIONS\.map/);
  assert.match(
    insightsSrc,
    /<ScenarioSelectors[\s\S]*showSsp=\{false\}[\s\S]*showPeriod=\{false\}/,
  );
});

test("6. Track B LST predictions do not refetch when CMIP6 scenario controls change", () => {
  const exploreSrc = readFrontendSource("components/explore/ExploreWorkspace.tsx");
  // Extract the Track B useEffect block and confirm its dependency array excludes scenario
  const lstEffectMatch = exploreSrc.match(
    /fetchUrbanLstPredictions\([\s\S]*?\},\s*(\[[^\]]*\])\);/,
  );
  assert.ok(lstEffectMatch, "Expected Track B useEffect in ExploreWorkspace.tsx");
  assert.equal(lstEffectMatch[1].trim(), "[h3Resolution, lstRetryToken]");
  assert.doesNotMatch(lstEffectMatch[1], /scenario/);

  const insightsSrc = readFrontendSource(
    "components/insights/InsightsWorkspace.tsx",
  );
  const insightsLstMatch = insightsSrc.match(
    /fetchUrbanLstPredictions\([\s\S]*?\},\s*(\[[^\]]*\])\);/,
  );
  assert.ok(insightsLstMatch, "Expected Track B useEffect in InsightsWorkspace.tsx");
  assert.equal(insightsLstMatch[1].trim(), "[]");
});

test("7. Advisor context key changes whenever any active or comparison scenario field changes", () => {
  const base: Cmip6ScenarioSelection = {
    ssp: "ssp245",
    model: "ensemble_median",
    year: 2050,
    month: 4,
  };
  const kBase = buildAdvisorScenarioKey("explore", "88618925a1fffff", base);
  const kSsp = buildAdvisorScenarioKey("explore", "88618925a1fffff", {
    ...base,
    ssp: "ssp585",
  });
  const kModel = buildAdvisorScenarioKey("explore", "88618925a1fffff", {
    ...base,
    model: "MIROC6",
  });
  const kYear = buildAdvisorScenarioKey("explore", "88618925a1fffff", {
    ...base,
    year: 2090,
  });
  const kMonth = buildAdvisorScenarioKey("explore", "88618925a1fffff", {
    ...base,
    month: 5,
  });
  const kComp = buildAdvisorScenarioKey("compare", "Bengaluru Central", base, {
    ...base,
    ssp: "ssp585",
    year: 2090,
  });

  const allKeys = new Set([kBase, kSsp, kModel, kYear, kMonth, kComp]);
  assert.equal(allKeys.size, 6);
});

test("8. Overview retains its fixed SSP1-2.6 vs SSP5-8.5 (2090, April) benchmark comparison", () => {
  const overviewSrc = readFrontendSource("app/page.tsx");
  assert.doesNotMatch(overviewSrc, /useScenario\(/);
  assert.match(overviewSrc, /scenario:\s*"ssp126"/);
  assert.match(overviewSrc, /scenario:\s*"ssp585"/);
  assert.match(overviewSrc, /year:\s*2090/);
  assert.match(overviewSrc, /month:\s*4/);
});

test("9. Explore skips legacy getUrbanVulnerability at r8, deduplicates accessibility fetch, and wires layer error/retry states", () => {
  const exploreSrc = readFrontendSource("components/explore/ExploreWorkspace.tsx");

  // Short-circuits legacy getUrbanVulnerability when h3Resolution === 8
  const legacyBlockMatch = exploreSrc.match(
    /if\s*\(h3Resolution\s*===\s*8\)\s*\{\s*setVulnResponse\(null\);\s*setVulnLoading\(false\);\s*return;\s*\}[\s\S]{0,250}getUrbanVulnerability\(/,
  );
  assert.ok(
    legacyBlockMatch,
    "Expected ExploreWorkspace.tsx to short-circuit getUrbanVulnerability when h3Resolution === 8",
  );

  // Only one fetchUrbanAccessibilityGridScores call, decoupled from scenario
  const accessCalls = exploreSrc.match(/fetchUrbanAccessibilityGridScores\(/g) ?? [];
  assert.equal(accessCalls.length, 1, "Expected single accessibility fetch effect in ExploreWorkspace.tsx");
  const accessEffectMatch = exploreSrc.match(
    /fetchUrbanAccessibilityGridScores\([\s\S]*?\},\s*(\[[^\]]*\])\);/,
  );
  assert.ok(accessEffectMatch);
  assert.match(accessEffectMatch[1], /needsAccessibilityData/);
  assert.match(accessEffectMatch[1], /h3Resolution/);
  assert.match(accessEffectMatch[1], /accessibilityRetryToken/);
  assert.doesNotMatch(accessEffectMatch[1], /scenario/);

  // Explicit error and manual retry states for all four full-grid pipelines
  assert.match(exploreSrc, /climateError/);
  assert.match(exploreSrc, /vulnGridScoresError/);
  assert.match(exploreSrc, /accessibilityError/);
  assert.match(exploreSrc, /activeLayerError=\{activeLayerErrorState\?\.message \?\? null\}/);
  assert.match(exploreSrc, /onRetryActiveLayer=\{activeLayerErrorState\?\.onRetry \?\? null\}/);

  // MapLayerDock renders an explicit alert banner with manual Retry button
  const dockSrc = readFrontendSource("components/explore/MapLayerDock.tsx");
  assert.match(dockSrc, /role="alert"/);
  assert.match(dockSrc, /onClick=\{onRetryActiveLayer\}/);
});

test("10. Compare uses canonical full-grid r8 CMIP6 for both panels without legacy vulnerability calls", () => {
  const compareSrc = readFrontendSource("components/compare/CompareWorkspace.tsx");

  // Completely removed legacy getUrbanVulnerability
  assert.doesNotMatch(compareSrc, /getUrbanVulnerability/);
  assert.doesNotMatch(compareSrc, /h3Resolution:\s*7/);

  // Fetches canonical Bengaluru H3 r8 grid once and full-grid CMIP6 (limit=5000) for A and B
  assert.match(compareSrc, /fetchUrbanGrid\(\{\s*location:\s*"bengaluru",\s*resolution:\s*8\s*\}/);
  const cmip6Matches = compareSrc.match(/h3Resolution:\s*8,\s*limit:\s*5000/g) ?? [];
  assert.equal(cmip6Matches.length, 2, "Expected both Scenario A and B to request r8 limit=5000 CMIP6");

  // Both MapboxView instances receive full-grid polygons and exact scenario CMIP6 payloads
  assert.match(compareSrc, /mapId="compare-a"[\s\S]*?urbanGridCells=\{urbanGridCells\}[\s\S]*?urbanClimateResponse=\{climateA\}/);
  assert.match(compareSrc, /mapId="compare-b"[\s\S]*?urbanGridCells=\{urbanGridCells\}[\s\S]*?urbanClimateResponse=\{climateB\}/);

  // Explicit error and retry banners for grid, Scenario A, and Scenario B
  assert.match(compareSrc, /gridError/);
  assert.match(compareSrc, /errorA/);
  assert.match(compareSrc, /errorB/);
});

test("11. NeighbourhoodDossier achieves full data parity with Explore and reflects active shared scenario", () => {
  const dossierSrc = readFrontendSource(
    "components/neighbourhood/NeighbourhoodDossier.tsx",
  );

  // Reuses vulnerability, accessibility, and 4-SSP clients filtered by exact single-cell h3Index (Stage 19.1)
  assert.match(dossierSrc, /fetchUrbanVulnerabilityGridScores\(/);
  assert.match(dossierSrc, /fetchUrbanAccessibilityGridScores\(/);
  assert.match(dossierSrc, /indexVulnerabilityGridScoresByH3/);
  assert.match(dossierSrc, /indexAccessibilityGridScoresByH3/);
  assert.match(dossierSrc, /h3Index:\s*activeCellId/);

  // Exposes all 5 vulnerability indices + accessibility fields & partial score disclosure
  assert.match(dossierSrc, /Composite Thermal Vulnerability/);
  assert.match(dossierSrc, /CMIP6 Heat Hazard/);
  assert.match(dossierSrc, /Surface Heat Sensitivity/);
  assert.match(dossierSrc, /Green &amp; Blue Cooling Capacity/);
  assert.match(dossierSrc, /Population Exposure \(2020\)/);
  assert.match(dossierSrc, /Score Completeness/);
  assert.match(dossierSrc, /Nearest Park \/ Recreation \(Walk\)/);
  assert.match(dossierSrc, /Nearest Hospital \(Walk\)/);
  assert.match(dossierSrc, /Partial score \(2\/3 components\)/);

  // Dynamic scenario clarity (no hardcoded SSP2-4.5 vs SSP5-8.5 Advisor subtitle)
  assert.doesNotMatch(dossierSrc, /SSP2-4\.5 vs\. SSP5-8\.5 projections/);
  assert.match(dossierSrc, /Active shared pathway/);
  assert.match(dossierSrc, /formatUtcTimestamp/);
});

test("12. MapboxView differentiates all layer colour ramps and MapLayerDock uses the 5-group GIS layer taxonomy", () => {
  const mapSrc = readFrontendSource("components/MapboxView.tsx");
  assert.match(mapSrc, /activeLayer === "predicted_lst_anomaly"/);
  assert.match(mapSrc, /activeLayer === "heat_hazard"/);
  assert.match(mapSrc, /activeLayer === "composite_heat_vulnerability"/);
  assert.match(mapSrc, /activeLayer === "heat_sensitivity_proxy"/);
  assert.match(mapSrc, /activeLayer === "green_cooling_capacity"/);
  assert.match(mapSrc, /activeLayer === "population_exposure"/);
  assert.match(mapSrc, /activeLayer === "network_accessibility"/);
  assert.match(mapSrc, /rgba\(51,65,85,0\.24\)/);

  const dockSrc = readFrontendSource("components/explore/MapLayerDock.tsx");
  assert.match(dockSrc, /GIS_LAYER_GROUPS/);
  const regSrc = readFrontendSource("components/map/mapLayerRegistry.ts");
  assert.match(regSrc, /title:\s*"Climate"/);
  assert.match(regSrc, /title:\s*"Vulnerability"/);
  assert.match(regSrc, /title:\s*"Urban Morphology"/);
  assert.match(regSrc, /title:\s*"Accessibility"/);
  assert.match(regSrc, /title:\s*"Administrative"/);
});

test("13. MapboxView implements lightweight feature-state H3 hover inspection without React re-renders", () => {
  const mapSrc = readFrontendSource("components/MapboxView.tsx");
  assert.match(mapSrc, /promoteId:\s*"h3_cell_id"/);
  assert.match(mapSrc, /URBAN_H3_HOVER_LAYER_ID/);
  assert.match(mapSrc, /setFeatureState\(/);
  assert.match(mapSrc, /hoverTooltipRef/);
  assert.match(mapSrc, /pointerType === "touch"/);
  assert.match(mapSrc, /hover_value:/);
});

test("14. CellContextDrawer exposes Telemetry/Advisor tabs, CMIP6 Heat Hazard, UTC formatting, and provenance badges", () => {
  const drawerSrc = readFrontendSource("components/explore/CellContextDrawer.tsx");
  assert.match(drawerSrc, /role="tablist"/);
  assert.match(drawerSrc, /Telemetry/);
  assert.match(drawerSrc, /Advisor/);
  assert.match(drawerSrc, /advisorMounted/);
  assert.match(drawerSrc, /CMIP6 Heat Hazard/);
  assert.match(drawerSrc, /formatUtcTimestamp/);
  assert.match(drawerSrc, /Gridded Live Estimate/);
  assert.match(drawerSrc, /Walking Network/);
});

test("15. P0/P1/P2 remediation: MapboxView stable lifecycle, top-right zoom, bottom-10 dock, and UTC overview formatting", () => {
  const mapSrc = readFrontendSource("components/MapboxView.tsx");
  assert.match(mapSrc, /onInspectAreaRef\.current = onInspectArea/);
  assert.match(mapSrc, /onViewChangeRef\.current = onViewChange/);
  assert.match(mapSrc, /map\.remove\(\);[\s\S]*?\},\s*\[mapId\]\);/);
  assert.match(mapSrc, /new mapboxgl\.NavigationControl\(\{\s*showCompass:\s*false\s*\}\),\s*"top-right"/);
  assert.match(mapSrc, /if \(!urbanH3Enabled\)/);

  const compareSrc = readFrontendSource("components/compare/CompareWorkspace.tsx");
  assert.doesNotMatch(compareSrc, /onInspectArea=\{\(\) => \{\}\}/);
  assert.doesNotMatch(compareSrc, /onSelectCity=\{\(\) => \{\}\}/);

  const dockSrc = readFrontendSource("components/explore/MapLayerDock.tsx");
  assert.match(dockSrc, /bottom-10 left-4/);

  const overviewSrc = readFrontendSource("app/page.tsx");
  assert.match(overviewSrc, /formatUtcTimestamp\(liveEnv\.weather\.observation_time_utc\)/);
});
