import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

import {
  DEFAULT_CONTEXT_OVERLAYS,
  GIS_CONTEXT_LAYERS,
} from "../../../components/map/mapLayerRegistry";

test("Stage 12.6: Air Quality station and CAMS ~40km model overlays default to OFF and are registered separately", () => {
  assert.equal(DEFAULT_CONTEXT_OVERLAYS.airQualityStations, false);
  assert.equal(DEFAULT_CONTEXT_OVERLAYS.airQualityModelGrid, false);

  const climateContexts = GIS_CONTEXT_LAYERS.filter(
    (l) => l.group === "climate",
  ).map((l) => l.key);
  assert.ok(climateContexts.includes("airQualityStations"));
  assert.ok(climateContexts.includes("airQualityModelGrid"));
});

test("Stage 12.6: AdminReferenceCard includes Air Quality tab with separate AQI scales, stations, and disclaimers", () => {
  const src = fs.readFileSync(
    path.resolve(process.cwd(), "components/explore/AdminReferenceCard.tsx"),
    "utf-8",
  );
  assert.ok(src.includes("getAdminUnitAirQualityProfile"));
  assert.ok(src.includes("Air Quality"));
  assert.ok(src.includes("AQI Scales (Reported Separately)"));
  assert.ok(src.includes("Rolling 1-Year Seasonal Pattern (CAMS Archive)"));
  assert.ok(src.includes("Nearest CPCB / KSPCB Ground Stations"));
  assert.ok(src.includes("source_attribution_disclaimer"));
});
