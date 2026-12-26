import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

test("Stage 12.7: interventionsClient exposes suitability_score, evidence_confidence, feasibility, and scoring_breakdown", () => {
  const src = fs.readFileSync(
    path.resolve(process.cwd(), "lib/api/interventionsClient.ts"),
    "utf-8",
  );
  assert.ok(src.includes("suitability_score?: number | null"));
  assert.ok(src.includes("evidence_confidence?: EvidenceConfidence"));
  assert.ok(src.includes("implementation_feasibility_status?:"));
  assert.ok(src.includes("scoring_breakdown?: InterventionScoreFactor[]"));
  assert.ok(src.includes("lower_rank_explanation?: string | null"));
});

test("Stage 12.7: WardInterventionsSection displays score, confidence, unverified feasibility, breakdown, and lower-rank reason", () => {
  const src = fs.readFileSync(
    path.resolve(
      process.cwd(),
      "components/explore/WardInterventionsSection.tsx",
    ),
    "utf-8",
  );
  assert.ok(src.includes("Intervention-Specific Score Breakdown"));
  assert.ok(src.includes("Evidence confidence"));
  assert.ok(src.includes("Feasibility: Unverified"));
  assert.ok(src.includes("item.lower_rank_explanation"));
  assert.ok(src.includes("item.suitability_score.toFixed(1)"));
});
