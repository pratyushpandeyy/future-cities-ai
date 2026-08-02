import unittest

from app.models.schemas import AdvisorQueryRequest, RAGQueryRequest
from app.services.advisor_engine import answer_advisor_query
from app.services.rag_retrieval import retrieve_climate_knowledge


class RAGRetrievalTests(unittest.TestCase):
    def test_retrieves_health_and_heat_context(self):
        response = retrieve_climate_knowledge(
            RAGQueryRequest(
                query_text=(
                    "I live in Whitefield and have asthma. How bad will heat get "
                    "by 2050?"
                ),
                location="Whitefield",
                season="Summer",
                risks=["High", "respiratory sensitivity"],
                max_chunks=3,
            ),
        )

        self.assertIn(response.retrieval_mode, {"hybrid", "keyword_fallback"})
        self.assertGreaterEqual(len(response.chunks), 1)
        self.assertIn("supported_trusted_sources", response.metadata)
        self.assertTrue(response.chunks[0].publisher)
        self.assertTrue(response.chunks[0].credibility_tier)
        self.assertTrue(
            any(
                "health" in {tag.lower() for tag in chunk.tags}
                or "respiratory" in {tag.lower() for tag in chunk.tags}
                for chunk in response.chunks
            ),
        )

    def test_advisor_response_includes_retrieved_knowledge(self):
        response = answer_advisor_query(
            AdvisorQueryRequest(
                query_text=(
                    "I live in Whitefield and have asthma. How bad will summers "
                    "get by 2050 if warming reaches +2.7C?"
                ),
                selected_preferences=["Asthma / respiratory sensitivity"],
            ),
        )

        self.assertGreaterEqual(len(response.retrieved_knowledge), 1)
        self.assertIn("Retrieved scientific RAG evidence", response.rag_grounding_summary)
        self.assertIn("raw_feature_summary", response.numeric_evidence)
        self.assertIn("component_indices", response.numeric_evidence)
        self.assertIn("final_scores", response.numeric_evidence)
        self.assertIn("chunks", response.retrieved_context)
        self.assertTrue(response.ai_reasoning["uses_numeric_evidence"])
        self.assertIn(
            "Research context retrieved",
            response.human_explanation.human_summary,
        )

    def test_advisor_explicit_comparison_locations_are_scored(self):
        response = answer_advisor_query(
            AdvisorQueryRequest(
                query_text=(
                    "I live in Whitefield and have asthma. Should I consider "
                    "Pune or Manchester by 2050?"
                ),
                selected_preferences=["Asthma / respiratory sensitivity"],
            ),
        )
        comparison_names = {
            location.location_name for location in response.suggested_comparison_locations
        }

        self.assertIn("Pune", comparison_names)
        self.assertIn("Manchester", comparison_names)

    def test_hybrid_rag_preserves_scientific_metadata(self):
        response = retrieve_climate_knowledge(
            RAGQueryRequest(
                query="What does NOAA say about heavy precipitation and city flood risk?",
                location="Mumbai",
                hazard_types=["flood", "precipitation"],
                top_k=2,
            ),
        )

        self.assertEqual(response.retrieval_mode, "hybrid")
        self.assertLessEqual(len(response.retrieved_chunks), 2)
        self.assertIn("semantic_candidate_count", response.metadata)
        self.assertIn("reranking", response.metadata)
        self.assertTrue(
            all(chunk.hazard for chunk in response.retrieved_chunks),
        )
        self.assertTrue(
            any(
                chunk.publisher in {"NOAA", "IPCC", "City Climate Plans"}
                for chunk in response.retrieved_chunks
            ),
        )


if __name__ == "__main__":
    unittest.main()
