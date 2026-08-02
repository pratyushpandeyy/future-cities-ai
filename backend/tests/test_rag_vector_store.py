import tempfile
import unittest
from pathlib import Path

from app.models.schemas import KnowledgeChunk, KnowledgeSource, RAGQueryRequest
from app.services.rag_vector_store import build_vector_store, query_vector_store


class RAGVectorStoreTests(unittest.TestCase):
    def test_builds_and_queries_local_vector_store(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            vector_store_path = Path(temp_dir) / "vectors.json"
            chunks = [
                KnowledgeChunk(
                    chunk_id="heat-health-001",
                    title="Urban heat health",
                    text=(
                        "Dense urban heat increases respiratory stress and reduces "
                        "nighttime recovery for asthma sensitive residents."
                    ),
                    source=KnowledgeSource(title="Heat note", publisher="Test"),
                    tags=["heat", "health", "respiratory"],
                    relevance_score=0.0,
                    metadata={
                        "source_title": "Heat note",
                        "publisher": "Test",
                        "hazard_type": "heat",
                        "geography": "urban",
                        "credibility_tier": "test",
                        "chunk_id": "heat-health-001",
                    },
                ),
            ]

            store = build_vector_store(chunks, output_path=vector_store_path)
            results = query_vector_store(
                "asthma risk during urban heat",
                hazard_types=["heat"],
                top_k=1,
                vector_store_path=vector_store_path,
            )

            self.assertEqual(store["chunk_count"], 1)
            self.assertIsNotNone(results)
            self.assertEqual(results[0].chunk_id, "heat-health-001")
            self.assertEqual(results[0].hazard, "heat")
            self.assertEqual(results[0].geography, "urban")
            self.assertEqual(results[0].publisher, "Test")
            self.assertGreater(results[0].relevance_score, 0)

    def test_rag_request_accepts_new_query_shape(self):
        payload = RAGQueryRequest(
            query="How does flooding affect commute reliability?",
            hazard_types=["flood"],
            top_k=3,
        )

        self.assertEqual(
            payload.query_text,
            "How does flooding affect commute reliability?",
        )
        self.assertEqual(payload.max_chunks, 3)
        self.assertIn("flood", payload.risks)


if __name__ == "__main__":
    unittest.main()
