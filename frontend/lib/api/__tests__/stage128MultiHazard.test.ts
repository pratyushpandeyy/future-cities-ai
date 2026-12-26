import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

import {
  compareMultiHazardUnits,
  getAdminUnitMultiHazardProfile,
  getWardMultiHazardProfile,
} from "../multiHazardClient";

const FRONTEND_ROOT = process.cwd();

function readFrontendFile(relPath: string): string {
  return fs.readFileSync(path.join(FRONTEND_ROOT, relPath), "utf8");
}

test("Stage 12.8 multiHazardClient exports typed fetchers", () => {
  assert.equal(typeof getWardMultiHazardProfile, "function");
  assert.equal(typeof getAdminUnitMultiHazardProfile, "function");
  assert.equal(typeof compareMultiHazardUnits, "function");
});

test("Stage 12.8 MultiHazardContextSection enforces no-combined-score & CAMS guardrails", () => {
  const src = readFrontendFile("components/explore/MultiHazardContextSection.tsx");
  assert.match(src, /No Combined Score/);
  assert.match(src, /Heat &amp; Air-Quality Context/);
  assert.match(src, /shared_spatial_support_disclosure/);
  assert.match(src, /temporal_compatibility_note/);
  assert.match(src, /spatial_compatibility_note/);
  assert.match(src, /getWardMultiHazardProfile/);
});

test("Stage 12.8 wires MultiHazardContextSection into WardContextDrawer and WardDossierView", () => {
  const drawerSrc = readFrontendFile("components/explore/WardContextDrawer.tsx");
  const dossierSrc = readFrontendFile("components/neighbourhood/WardDossierView.tsx");
  assert.match(drawerSrc, /MultiHazardContextSection/);
  assert.match(drawerSrc, /variant="compact"/);
  assert.match(dossierSrc, /MultiHazardContextSection/);
  assert.match(dossierSrc, /variant="full"/);
});

test("Stage 12.8 AdminReferenceCard Compare tab integrates multi-hazard shared CAMS disclosure", () => {
  const cardSrc = readFrontendFile("components/explore/AdminReferenceCard.tsx");
  assert.match(cardSrc, /compareMultiHazardUnits/);
  assert.match(cardSrc, /air_quality_comparison_note/);
  assert.match(cardSrc, /No Combined Score/);
});

test("Stage 12.8 MapLayerDock includes uncluttered 1-click Contextual Heat + AQ View toggle", () => {
  const dockSrc = readFrontendFile("components/explore/MapLayerDock.tsx");
  assert.match(dockSrc, /Contextual Heat \+ AQ View/);
  assert.match(dockSrc, /airQualityModelGrid/);
  assert.match(dockSrc, /airQualityStations/);
  assert.match(dockSrc, /no ward-level AQ heatmap/);
});
