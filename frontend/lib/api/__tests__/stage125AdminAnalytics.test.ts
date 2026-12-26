import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

test("Stage 12.5: metroAdminClient exports analytics levels, unit profile, and level scores clients", () => {
  const src = fs.readFileSync(
    path.resolve(process.cwd(), "lib/api/metroAdminClient.ts"),
    "utf-8",
  );
  assert.ok(src.includes("export async function getAdminAnalyticsLevels"));
  assert.ok(src.includes("export async function getAdminUnitProfile"));
  assert.ok(src.includes("export async function getAdminLevelScores"));
  assert.ok(src.includes("/api/admin-analytics/levels"));
  assert.ok(src.includes("/api/admin-analytics/${level}/${encodedId}"));
  assert.ok(src.includes("/api/admin-analytics/${level}/scores"));
});

test("Stage 12.5: AdminReferenceCard renders climate profile, same-level compare, and Advisor tabs with disclosures", () => {
  const src = fs.readFileSync(
    path.resolve(process.cwd(), "components/explore/AdminReferenceCard.tsx"),
    "utf-8",
  );
  assert.ok(src.includes("getAdminUnitProfile"));
  assert.ok(src.includes("getAdminLevelScores"));
  assert.ok(src.includes("<ClimateAdvisorPanel"));
  assert.ok(src.includes("Metro Admin · H3 r8 Base"));
  assert.ok(src.includes("Coverage difference disclosure"));
  assert.ok(src.includes("Not available outside GBA"));
  assert.ok(src.includes("population headcount totals"));
  assert.ok(src.includes('requested_aggregation: "admin_unit"'));
});

test("Stage 12.5: advisorClient supports admin_level, admin_unit_id, comparison_admin_unit_id, and admin_unit aggregation", () => {
  const src = fs.readFileSync(
    path.resolve(process.cwd(), "lib/api/advisorClient.ts"),
    "utf-8",
  );
  assert.ok(src.includes('"admin_unit"'));
  assert.ok(src.includes("admin_level?:"));
  assert.ok(src.includes("admin_unit_id?:"));
  assert.ok(src.includes("comparison_admin_unit_id?:"));
});
