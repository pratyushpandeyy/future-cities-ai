import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

import {
  buildViirsGridGeoJson,
  buildViirsWardGeoJson,
  clearHistoricalHeatCache,
  compareHistoricalHeatUnits,
  getHistoricalHeatGridDetail,
  getHistoricalHeatGridScores,
  getHistoricalHeatOverview,
  getHistoricalHeatWardDetail,
  getHistoricalHeatWardScores,
} from "../historicalHeatClient";

const FRONTEND_ROOT = process.cwd();

function readFrontendFile(relPath: string): string {
  return fs.readFileSync(path.join(FRONTEND_ROOT, relPath), "utf8");
}

test("Stage 13 historicalHeatClient exports typed fetchers and GeoJSON join helpers", () => {
  assert.equal(typeof getHistoricalHeatOverview, "function");
  assert.equal(typeof getHistoricalHeatGridScores, "function");
  assert.equal(typeof getHistoricalHeatWardScores, "function");
  assert.equal(typeof getHistoricalHeatWardDetail, "function");
  assert.equal(typeof getHistoricalHeatGridDetail, "function");
  assert.equal(typeof compareHistoricalHeatUnits, "function");
  assert.equal(typeof buildViirsGridGeoJson, "function");
  assert.equal(typeof buildViirsWardGeoJson, "function");
  clearHistoricalHeatCache();
});

test("Stage 13 registers VIIRS Daytime, Nighttime, and Day-Night Diff as independent climate layers", () => {
  const regSrc = readFrontendFile("components/map/mapLayerRegistry.ts");
  assert.match(regSrc, /key:\s*"viirs_day_lst"/);
  assert.match(regSrc, /key:\s*"viirs_night_lst"/);
  assert.match(regSrc, /key:\s*"viirs_day_night_diff"/);
  assert.match(regSrc, /VNP21A2\.002/);
  assert.match(regSrc, /never upsampled/);
});

test("Stage 13 wires HistoricalDayNightHeatSection into WardContextDrawer, WardDossierView, and CellContextDrawer", () => {
  const secSrc = readFrontendFile("components/explore/HistoricalDayNightHeatSection.tsx");
  const wardDrawerSrc = readFrontendFile("components/explore/WardContextDrawer.tsx");
  const wardDossierSrc = readFrontendFile("components/neighbourhood/WardDossierView.tsx");
  const cellDrawerSrc = readFrontendFile("components/explore/CellContextDrawer.tsx");

  assert.match(secSrc, /VNP21A2\.002/);
  assert.match(secSrc, /Temporal &amp; Sensor Distinction/);
  assert.match(secSrc, /NOT 2m air temperature/);
  assert.match(wardDrawerSrc, /HistoricalDayNightHeatSection/);
  assert.match(wardDossierSrc, /HistoricalDayNightHeatSection/);
  assert.match(cellDrawerSrc, /HistoricalDayNightHeatSection/);
});

test("Stage 13 wires VIIRS seasonal/year controls in MapLayerDock and ExploreWorkspace", () => {
  const dockSrc = readFrontendFile("components/explore/MapLayerDock.tsx");
  const exploreSrc = readFrontendFile("components/explore/ExploreWorkspace.tsx");
  const mapSrc = readFrontendFile("components/MapboxView.tsx");

  assert.match(dockSrc, /VIIRS Historical Window/);
  assert.match(dockSrc, /onViirsSeasonChange/);
  assert.match(exploreSrc, /getHistoricalHeatGridScores/);
  assert.match(exploreSrc, /getHistoricalHeatWardScores/);
  assert.match(mapSrc, /VIIRS_HISTORICAL_LAYERS/);
  assert.match(mapSrc, /viirs_night_lst/);
});
