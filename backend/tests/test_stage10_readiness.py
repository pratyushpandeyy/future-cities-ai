"""Stage 10 — Readiness, Observability, and Configuration Hardening Tests."""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient

from app.main import _resolve_allowed_origins, app


class Stage10ReadinessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)

    def test_health_and_ready_endpoints_and_headers(self) -> None:
        r_health = self.client.get("/health")
        self.assertEqual(r_health.status_code, 200)
        self.assertEqual(r_health.json(), {"status": "ok"})
        self.assertIn("x-request-id", r_health.headers)
        self.assertIn("x-process-time-ms", r_health.headers)

        r_ready = self.client.get("/ready")
        self.assertEqual(r_ready.status_code, 200)
        body = r_ready.json()
        self.assertEqual(body["status"], "ready")
        self.assertTrue(all(body["assets"].values()))
        self.assertIn("llm_configured", body)
        self.assertIn("llm_provider", body)

    def test_cors_origins_env_resolution(self) -> None:
        with patch.dict(os.environ, {"ALLOWED_ORIGINS": "https://app.example.org, https://demo.example.org"}):
            origins = _resolve_allowed_origins()
        self.assertIn("https://app.example.org", origins)
        self.assertIn("https://demo.example.org", origins)
        self.assertIn("http://localhost:3000", origins)


if __name__ == "__main__":
    unittest.main()
