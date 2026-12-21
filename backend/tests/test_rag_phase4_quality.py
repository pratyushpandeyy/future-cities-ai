"""Phase 4 offline tests for RAG corpus metadata, provenance, and 7 target queries."""

from __future__ import annotations

import unittest

from app.models.schemas import RAGQueryRequest
from app.services.rag_retrieval import load_knowledge_chunks, retrieve_climate_knowledge


class RagPhase4QualityTests(unittest.TestCase):
    def test_corpus_has_unique_chunks_valid_evidence_types_and_fixed_geography(self) -> None:
        load_knowledge_chunks.cache_clear()
        chunks = load_knowledge_chunks()
        self.assertGreaterEqual(len(chunks), 29)

        ids = [c.chunk_id for c in chunks]
        self.assertEqual(len(ids), len(set(ids)))

        by_id = {c.chunk_id: c for c in chunks}
        self.assertEqual(by_id["cmip6-downscaling-001"].geography, "global")
        self.assertEqual(by_id["nasa-urban-warming-001"].geography, "global")

        valid_types = {"scientific_literature", "policy_plan", "methodology_note"}
        for chunk in chunks:
            self.assertTrue(chunk.source.title)
            self.assertTrue(chunk.source.publisher)
            self.assertIn(chunk.metadata.get("evidence_type"), valid_types)

    def test_seven_target_bengaluru_advisor_questions_retrieve_expected_top_chunk(self) -> None:
        cases = [
            (
                "Why might a neighbourhood have a higher daytime surface-temperature anomaly?",
                "delta-lst-scene-relative-interpretation-001",
            ),
            (
                "Does higher tree cover necessarily mean lower air temperature?",
                "tree-canopy-shade-evapotranspiration-001",
            ),
            (
                "What does a negative Track B delta_lst value mean?",
                "delta-lst-scene-relative-interpretation-001",
            ),
            (
                "What can cool roofs potentially achieve, and what cannot we quantify from our current model?",
                "urban-energy-balance-albedo-cool-roofs-001",
            ),
            (
                "How should SSP126 and SSP585 projections be interpreted?",
                "cmip6-ssp-ensemble-uncertainty-001",
            ),
            (
                "Does higher population density mean higher heat vulnerability?",
                "population-density-vs-heat-exposure-001",
            ),
            (
                "Why cannot SHAP feature importance establish that an intervention will reduce heat?",
                "causal-inference-shap-limitations-001",
            ),
        ]
        for query, expected_top_id in cases:
            resp = retrieve_climate_knowledge(
                RAGQueryRequest(query=query, location="Bengaluru", max_chunks=3)
            )
            self.assertEqual(resp.retrieval_mode, "hybrid")
            self.assertGreaterEqual(len(resp.chunks), 1)
            self.assertEqual(
                resp.chunks[0].chunk_id,
                expected_top_id,
                f"Unexpected top chunk for '{query}': {[c.chunk_id for c in resp.chunks]}",
            )


if __name__ == "__main__":
    unittest.main()
