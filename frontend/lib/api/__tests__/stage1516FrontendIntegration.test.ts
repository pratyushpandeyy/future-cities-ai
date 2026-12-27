import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";

const FRONTEND_ROOT = process.cwd();

test("InsightsWorkspace mounts Stage 15 HeatAttributeAnalysisSection and Stage 16 SpatialHeatIntelligenceSection with section anchors", () => {
  const src = fs.readFileSync(
    path.join(FRONTEND_ROOT, "components/insights/InsightsWorkspace.tsx"),
    "utf-8",
  );
  assert.ok(src.includes("import HeatAttributeAnalysisSection"), "Imports Stage 15 component");
  assert.ok(src.includes("import SpatialHeatIntelligenceSection"), "Imports Stage 16 component");
  assert.ok(src.includes("<HeatAttributeAnalysisSection />"), "Mounts Stage 15 component");
  assert.ok(src.includes("<SpatialHeatIntelligenceSection />"), "Mounts Stage 16 component");
  assert.ok(src.includes('id="heat-attribute-analysis"'), "Anchor for Stage 15 section");
  assert.ok(src.includes('id="spatial-heat-intelligence"'), "Anchor for Stage 16 section");
  assert.ok(src.includes('href="#heat-attribute-analysis"'), "Jump link for Stage 15 section");
  assert.ok(src.includes('href="#spatial-heat-intelligence"'), "Jump link for Stage 16 section");
});

test("CompareWorkspace supports mode=wards URL hydration, pushState/popstate history sync, and preserves CMIP6 maps", () => {
  const src = fs.readFileSync(
    path.join(FRONTEND_ROOT, "components/compare/CompareWorkspace.tsx"),
    "utf-8",
  );
  assert.ok(src.includes('rawMode === "wards"'), "Reads mode=wards from URL");
  assert.ok(src.includes('window.addEventListener("popstate"'), "Supports browser back/forward navigation");
  assert.ok(src.includes("window.history.pushState"), "Updates URL when toggling compare mode");
  assert.ok(src.includes("window.history.replaceState"), "Persists wardA/wardB in URL");
  assert.ok(src.includes("CMIP6 Scenarios"), "Displays CMIP6 Scenarios mode button");
  assert.ok(src.includes("GBA Ward Comparison"), "Displays GBA Ward Comparison mode button");
  assert.ok(src.includes("<WardComparisonPanel"), "Renders WardComparisonPanel in ward mode");
  assert.ok(src.includes('mapId="compare-a"') || src.includes('mapId="compare-b"'), "Preserves CMIP6 maps");
});

test("WardComparisonPanel provides controlled Ward A/B selectors, Swap control, and missing-data handling", () => {
  const src = fs.readFileSync(
    path.join(FRONTEND_ROOT, "components/compare/WardComparisonPanel.tsx"),
    "utf-8",
  );
  assert.ok(src.includes('id="compare-ward-a"'), "Ward A selector present");
  assert.ok(src.includes('id="compare-ward-b"'), "Ward B selector present");
  assert.ok(src.includes("onChangeWards(wardB, wardA)"), "Swap updates controlled URL-backed ward pair");
  assert.ok(src.includes("Not comparable"), "Explicit missing-data comparability label");
  assert.ok(src.includes("pts (0–100)"), "Vulnerability score differences explicitly label 0–100 index scale");
  assert.ok(src.includes("% rel.)"), "Relative percentage changes are explicitly distinguished from pp/pts");
});

test("Stage 15-17 audit fixes: explicit API rank convention, category completeness breakdown, and GBA LISA choropleth", () => {
  const apiSrc = fs.readFileSync(
    path.join(FRONTEND_ROOT, "components/explore/WardAdaptationPrioritySection.tsx"),
    "utf-8",
  );
  assert.ok(apiSrc.includes("#1 = highest priority"), "Explicit rank direction disclosure");

  const eqSrc = fs.readFileSync(
    path.join(FRONTEND_ROOT, "components/explore/EvidenceQualityStrip.tsx"),
    "utf-8",
  );
  assert.ok(eqSrc.includes("categoryCompleteness"), "Per-category completeness prop supported");

  const dossierSrc = fs.readFileSync(
    path.join(FRONTEND_ROOT, "components/neighbourhood/WardDossierView.tsx"),
    "utf-8",
  );
  assert.ok(dossierSrc.includes("categoryCompleteness={["), "Dossier passes 6-category completeness breakdown");

  const lisaSrc = fs.readFileSync(
    path.join(FRONTEND_ROOT, "components/insights/GbaLisaClusterMap.tsx"),
    "utf-8",
  );
  assert.ok(lisaSrc.includes("Daytime VIIRS LST") && lisaSrc.includes("Nighttime VIIRS LST"), "Day/Night LISA map toggle");
  assert.ok(lisaSrc.includes("High-High (Warm cluster)") && lisaSrc.includes("Low-Low (Cool cluster)"), "5-class LISA legend");

  const spSrc = fs.readFileSync(
    path.join(FRONTEND_ROOT, "components/insights/SpatialHeatIntelligenceSection.tsx"),
    "utf-8",
  );
  assert.ok(spSrc.includes("<GbaLisaClusterMap"), "LISA choropleth mounted in Insights");
});

test("Stage 18 Three-Ward Showcase integrates into CompareWorkspace and Overview without replacing existing modes", () => {
  const cmpSrc = fs.readFileSync(
    path.join(FRONTEND_ROOT, "components/compare/CompareWorkspace.tsx"),
    "utf-8",
  );
  assert.ok(cmpSrc.includes('rawMode === "showcase"'), "Supports ?mode=showcase URL hydration");
  assert.ok(cmpSrc.includes("3-Ward Showcase"), "Visible 3-Ward Showcase tab");
  assert.ok(cmpSrc.includes("<ThreeWardShowcasePanel />"), "Mounts ThreeWardShowcasePanel");

  const showSrc = fs.readFileSync(
    path.join(FRONTEND_ROOT, "components/compare/ThreeWardShowcasePanel.tsx"),
    "utf-8",
  );
  assert.ok(showSrc.includes("Why These Neighbourhoods Differ"), "Phase C narrative section present");
  assert.ok(showSrc.includes("What This Means for Adaptation Planning"), "Phase D planning summary present");
  assert.ok(showSrc.includes("Scientific Qualifications"), "Phase F scientific qualifications present");
});

test("Stage 19.1: ExploreWorkspace lazy-loads Climate/Vulnerability/Accessibility and NeighbourhoodDossier uses h3Index", () => {
  const exploreSrc = fs.readFileSync(
    path.join(FRONTEND_ROOT, "components/explore/ExploreWorkspace.tsx"),
    "utf-8",
  );
  assert.ok(exploreSrc.includes("needsClimateData"), "Climate fetch gated by needsClimateData");
  assert.ok(exploreSrc.includes("needsVulnerabilityData"), "Vulnerability fetch gated by needsVulnerabilityData");
  assert.ok(exploreSrc.includes("needsAccessibilityData"), "Accessibility fetch gated by needsAccessibilityData");

  const dossierSrc = fs.readFileSync(
    path.join(FRONTEND_ROOT, "components/neighbourhood/NeighbourhoodDossier.tsx"),
    "utf-8",
  );
  assert.ok(dossierSrc.includes("h3Index: activeCellId"), "Cell dossier uses exact single-cell h3Index filter");
  assert.ok(dossierSrc.includes("resolvedCellFromNameRef"), "Prevents duplicate environment/current fetch");

  for (const rel of [
    "lib/api/adaptationDecisionClient.ts",
    "lib/api/spatialHeatClient.ts",
    "lib/api/urbanAttributesClient.ts",
  ]) {
    const clientSrc = fs.readFileSync(path.join(FRONTEND_ROOT, rel), "utf-8");
    assert.ok(
      clientSrc.includes('{ method: "GET" },'),
      `${rel} passes RequestInit as 2nd arg so ApiRequestOptions cache/timeout is 3rd arg`,
    );
  }
});
