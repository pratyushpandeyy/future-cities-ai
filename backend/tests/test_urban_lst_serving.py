"""Offline unit and FastAPI ASGI integration tests for Stage 7 urban LST serving."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import shutil
import tempfile
import unittest

import httpx
import numpy as np

from app.main import app
from app.services.urban_lst_inference import (
    DEFAULT_TRACK_A_DIR,
    DEFAULT_TRACK_B_DIR,
    ModelArtifactIntegrityError,
)
from app.services.urban_lst_serving import (
    IncomingSceneCellOpticalInput,
    IncomingScenePredictionRequest,
    UrbanLstModelService,
    get_urban_lst_service,
    reset_urban_lst_service_cache,
)


async def _asgi_request(method: str, url: str, **kwargs) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        return await client.request(method, url, **kwargs)


def _build_synthetic_incoming_cells(n: int = 16) -> list[IncomingSceneCellOpticalInput]:
    rng = np.random.default_rng(19)
    cells = []
    for i in range(n):
        # Last 2 rows have water_fraction = 0.20 and 0.25 (non-terrestrial under < 0.20 rule)
        wf = 0.05 if i < n - 3 else (0.19 if i == n - 3 else (0.20 if i == n - 2 else 0.25))
        cells.append(
            IncomingSceneCellOpticalInput(
                h3_index=f"88618925c{i:06x}",
                ndvi_median=float(rng.uniform(0.22, 0.50)),
                ndbi_median=float(rng.uniform(-0.08, 0.16)),
                mndwi_median=float(rng.uniform(-0.55, -0.35)),
                albedo_median=float(rng.uniform(0.14, 0.19)),
                optical_valid_pixel_fraction=0.95,
                tree_cover_fraction=0.20,
                built_up_fraction=0.40,
                cropland_fraction=0.20,
                grassland_fraction=0.05,
                shrubland_fraction=0.05,
                bare_land_fraction=0.05,
                water_fraction=wf,
                log1p_population_density_per_km2=7.5 if i > 0 else None,
            ),
        )
    return cells


class UrbanLstServingTests(unittest.TestCase):
    def tearDown(self) -> None:
        reset_urban_lst_service_cache()

    def test_singleton_loading_and_corrupt_artifact_rejection(self) -> None:
        reset_urban_lst_service_cache()
        s1 = get_urban_lst_service()
        s2 = get_urban_lst_service()
        self.assertIs(s1, s2)
        self.assertEqual(s1.track_a.card["model_version"], "track_a_nowcasting_v1")
        self.assertEqual(s1.track_b.card["model_version"], "track_b_static_v1")

        # Corrupt checksum must raise ModelArtifactIntegrityError cleanly
        with tempfile.TemporaryDirectory() as tmp:
            bad_b = Path(tmp) / "bad_b"
            shutil.copytree(DEFAULT_TRACK_B_DIR, bad_b)
            card_p = bad_b / "model_card.json"
            card = json.loads(card_p.read_text(encoding="utf-8"))
            card["artifact"]["model_binary_sha256"] = "f" * 64
            card_p.write_text(json.dumps(card), encoding="utf-8")
            with self.assertRaises(ModelArtifactIntegrityError):
                UrbanLstModelService(track_a_dir=DEFAULT_TRACK_A_DIR, track_b_dir=bad_b)

    def test_track_b_serving_missing_cells_and_descriptive_morphology(self) -> None:
        svc = get_urban_lst_service()
        meta = svc.get_models_metadata()
        self.assertEqual(meta.service_status, "ready")
        self.assertEqual(len(meta.tracks), 2)

        if not meta.static_feature_store_available:
            self.skipTest("Local Stage 5B feature store Parquet not present.")

        self.assertEqual(meta.eligible_terrestrial_cells, 4702)
        self.assertEqual(meta.water_heavy_cells_excluded, 36)

        # Retrieve 3 valid Bengaluru cells + 1 unknown cell with descriptive morphology enabled
        sample_valid = sorted(
            cid for cid, v in svc._track_b_pred_cache.items() if v["status"] == "ok"
        )[:3]
        unknown_id = "88618925fffffff"
        resp = svc.get_predictions(
            location="bengaluru",
            requested_track="track_b_static_v1",
            h3_indices=[*sample_valid, unknown_id],
            include_descriptive_morphology=True,
        )
        self.assertEqual(resp.model_track, "track_b_static_v1")
        self.assertEqual(resp.status, "ok")
        self.assertIsNone(resp.fallback_reason)
        self.assertEqual(resp.valid_predictions, 3)
        self.assertEqual(resp.unavailable_cells, 1)
        self.assertIn("ΔLST", resp.target_definition)
        self.assertIn("NOT 2-metre air temperature", resp.target_definition)
        self.assertIsNotNone(resp.predictions[0].descriptive_morphology)
        self.assertIsNone(resp.predictions[-1].predicted_delta_lst_c)
        self.assertEqual(resp.predictions[-1].status, "unavailable_missing_features")

    def test_track_a_incoming_scene_threshold_020_and_explicit_routing_fallback(self) -> None:
        svc = get_urban_lst_service()
        cells = _build_synthetic_incoming_cells(16)

        # 1. Valid incoming scene -> Track A succeeds & enforces water_fraction < 0.20 (14 of 16 terrestrial)
        req_ok = IncomingScenePredictionRequest(
            scene_id="LC09_TEST_20250401",
            acquisition_date="2025-04-01",
            cells=cells,
            requested_track="auto",
            min_terrestrial_cells=10,
            min_terrestrial_coverage_fraction=0.60,
        )
        res_ok = svc.predict_incoming_scene(req_ok)
        self.assertEqual(res_ok.status, "ok")
        self.assertEqual(res_ok.model_track, "track_a_nowcasting_v1")
        self.assertEqual(res_ok.scene_id, "LC09_TEST_20250401")
        self.assertEqual(res_ok.acquisition_date, "2025-04-01")
        self.assertIsNone(res_ok.fallback_reason)
        assert res_ok.scene_reference_metadata is not None
        self.assertEqual(res_ok.scene_reference_metadata["total_terrestrial_cells"], 14)
        self.assertEqual(res_ok.valid_predictions, 14)
        self.assertEqual(res_ok.unavailable_cells, 2)

        # 2. Insufficient coverage with explicit Track A -> unavailable (NEVER silently falls back)
        cloudy_cells = _build_synthetic_incoming_cells(16)
        for i in range(12):
            cloudy_cells[i].ndbi_median = None
        req_strict_a = IncomingScenePredictionRequest(
            scene_id="LC09_CLOUDY_20250410",
            acquisition_date="2025-04-10",
            cells=cloudy_cells,
            requested_track="track_a_nowcasting_v1",
            allow_fallback=True,
            min_terrestrial_cells=10,
        )
        res_strict = svc.predict_incoming_scene(req_strict_a)
        self.assertEqual(res_strict.model_track, "track_a_nowcasting_v1")
        self.assertEqual(res_strict.status, "unavailable_insufficient_scene_coverage")
        self.assertEqual(res_strict.total_returned, 0)
        self.assertIsNotNone(res_strict.fallback_reason)

        # 3. Insufficient coverage with auto + allow_fallback=True -> explicit Track B fallback
        req_fb = IncomingScenePredictionRequest(
            scene_id="LC09_CLOUDY_20250410",
            acquisition_date="2025-04-10",
            cells=cloudy_cells,
            requested_track="auto",
            allow_fallback=True,
            min_terrestrial_cells=10,
        )
        res_fb = svc.predict_incoming_scene(req_fb)
        self.assertEqual(res_fb.model_track, "track_b_static_v1")
        self.assertEqual(res_fb.status, "fallback_to_static")
        self.assertIsNotNone(res_fb.fallback_reason)
        self.assertIn("Insufficient incoming-scene terrestrial optical coverage", res_fb.fallback_reason or "")

    def test_fastapi_routes_via_asgi_offline(self) -> None:
        # 1. GET /api/urban-lst/models
        r_models = asyncio.run(_asgi_request("GET", "/api/urban-lst/models"))
        self.assertEqual(r_models.status_code, 200)
        body = r_models.json()
        self.assertEqual(body["service_status"], "ready")
        self.assertEqual(len(body["tracks"]), 2)

        # 2. GET /api/urban-lst/predictions (auto without scene -> explicit fallback to Track B)
        r_auto = asyncio.run(
            _asgi_request(
                "GET",
                "/api/urban-lst/predictions",
                params={"location": "bengaluru", "track": "auto", "limit": 5},
            )
        )
        self.assertEqual(r_auto.status_code, 200)
        p_auto = r_auto.json()
        self.assertEqual(p_auto["model_track"], "track_b_static_v1")
        self.assertEqual(p_auto["status"], "fallback_to_static")
        self.assertIsNotNone(p_auto["fallback_reason"])

        # 3. GET /api/urban-lst/predictions with bbox filter
        r_bbox = asyncio.run(
            _asgi_request(
                "GET",
                "/api/urban-lst/predictions",
                params={
                    "location": "bengaluru",
                    "track": "track_b_static_v1",
                    "min_lon": 77.55,
                    "min_lat": 12.92,
                    "max_lon": 77.65,
                    "max_lat": 13.02,
                    "limit": 10,
                },
            )
        )
        self.assertEqual(r_bbox.status_code, 200)
        self.assertEqual(r_bbox.json()["model_track"], "track_b_static_v1")

        # 4. Unsupported city rejected with 400
        r_bad_city = asyncio.run(
            _asgi_request("GET", "/api/urban-lst/predictions", params={"location": "mumbai"})
        )
        self.assertEqual(r_bad_city.status_code, 400)

        # 5. Incomplete bbox rejected with 400
        r_bad_bbox = asyncio.run(
            _asgi_request("GET", "/api/urban-lst/predictions", params={"min_lon": 77.5})
        )
        self.assertEqual(r_bad_bbox.status_code, 400)

        # 6. POST /api/urban-lst/predict-scene
        payload = {
            "scene_id": "LC09_API_TEST",
            "acquisition_date": "2025-04-05",
            "requested_track": "auto",
            "min_terrestrial_cells": 10,
            "cells": [c.model_dump() for c in _build_synthetic_incoming_cells(15)],
        }
        r_post = asyncio.run(_asgi_request("POST", "/api/urban-lst/predict-scene", json=payload))
        self.assertEqual(r_post.status_code, 200)
        pj = r_post.json()
        self.assertEqual(pj["model_track"], "track_a_nowcasting_v1")
        self.assertEqual(pj["status"], "ok")
        self.assertEqual(pj["scene_id"], "LC09_API_TEST")


if __name__ == "__main__":
    unittest.main()
