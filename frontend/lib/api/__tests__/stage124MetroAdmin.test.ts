import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

import {
  DEFAULT_CONTEXT_OVERLAYS,
  GIS_CONTEXT_LAYERS,
  METRO_ADMIN_LEVEL_TO_OVERLAY,
  METRO_ADMIN_OVERLAY_TO_LEVEL,
} from "../../../components/map/mapLayerRegistry";
import { extractAdminUnitFromFeature } from "../../../components/map/metroAdminOverlayManager";

test("Stage 12.4: sensible defaults keep wider-metro admin overlays disabled until toggled", () => {
  assert.equal(DEFAULT_CONTEXT_OVERLAYS.gbaBoundary, true);
  assert.equal(DEFAULT_CONTEXT_OVERLAYS.municipalityBoundaries, false);
  assert.equal(DEFAULT_CONTEXT_OVERLAYS.gramPanchayatBoundaries, false);
  assert.equal(DEFAULT_CONTEXT_OVERLAYS.villageBoundaries, false);
  assert.equal(DEFAULT_CONTEXT_OVERLAYS.talukBoundaries, false);
});

test("Stage 12.4: all 4 metro administrative overlays are registered in the Administrative group", () => {
  const adminKeys = GIS_CONTEXT_LAYERS.filter(
    (l) => l.group === "administrative",
  ).map((l) => l.key);

  assert.ok(adminKeys.includes("gbaBoundary"));
  assert.ok(adminKeys.includes("wardBoundaries"));
  assert.ok(adminKeys.includes("municipalityBoundaries"));
  assert.ok(adminKeys.includes("gramPanchayatBoundaries"));
  assert.ok(adminKeys.includes("villageBoundaries"));
  assert.ok(adminKeys.includes("talukBoundaries"));

  // Verify bidirectional overlay <-> level mapping
  for (const [overlayKey, level] of Object.entries(
    METRO_ADMIN_OVERLAY_TO_LEVEL,
  )) {
    assert.equal(
      METRO_ADMIN_LEVEL_TO_OVERLAY[level as keyof typeof METRO_ADMIN_LEVEL_TO_OVERLAY],
      overlayKey,
    );
  }
});

test("Stage 12.4: extractAdminUnitFromFeature normalizes GeoJSON properties cleanly", () => {
  const unit = extractAdminUnitFromFeature({
    type: "Feature",
    properties: {
      admin_id: "municipality:lgd:803235",
      name: "Devanahalli",
      admin_level: "municipality",
      admin_level_label: "Municipality / Town Panchayat",
      subtype: "Town Municipal Council (TMC)",
      parent_district: "Bengaluru Rural",
      source_code: "803235",
      source_name: "MoHUA Swachh Bharat Mission / LGD ULBs",
      reference_date: "LGD / SBM Official Urban Boundaries",
      area_km2: "16.42",
      intersects_gba: "false",
      outside_gba: "true",
    },
    geometry: { type: "Point", coordinates: [77.71, 13.24] },
  } as unknown as Parameters<typeof extractAdminUnitFromFeature>[0]);

  assert.ok(unit);
  assert.equal(unit.admin_id, "municipality:lgd:803235");
  assert.equal(unit.name, "Devanahalli");
  assert.equal(unit.area_km2, 16.42);
  assert.equal(unit.intersects_gba, false);
  assert.equal(unit.outside_gba, true);
});

test("Stage 12.4: ExploreWorkspace syncs ?admin=... URL state and renders AdminReferenceCard", () => {
  const src = fs.readFileSync(
    path.resolve(process.cwd(), "components/explore/ExploreWorkspace.tsx"),
    "utf-8",
  );
  assert.ok(src.includes('searchParams.get("admin")'));
  assert.ok(src.includes('current.set("admin"'));
  assert.ok(src.includes("<AdminReferenceCard"));
});
