"""Offline Stage 7.1 tests: deployment asset integrity & clean-environment startup."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from app.services.urban_lst_inference import (
    DEFAULT_TRACK_A_DIR,
    DEFAULT_TRACK_B_DIR,
    FORBIDDEN_TARGET_COLUMNS,
    compute_file_sha256,
)
from app.services.urban_lst_serving import (
    DEFAULT_DEPLOYMENT_STATIC_DIR,
    DEFAULT_STATIC_MANIFEST_FILENAME,
    DeploymentAssetIntegrityError,
    IncomingSceneCellOpticalInput,
    IncomingScenePredictionRequest,
    UrbanLstModelService,
)


class UrbanLstDeploymentTests(unittest.TestCase):
    def test_deployment_asset_manifest_checksum_schema_and_frozen_binaries(self) -> None:
        manifest_path = DEFAULT_DEPLOYMENT_STATIC_DIR / DEFAULT_STATIC_MANIFEST_FILENAME
        self.assertTrue(manifest_path.exists())
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

        asset_path = DEFAULT_DEPLOYMENT_STATIC_DIR / manifest["asset_filename"]
        self.assertTrue(asset_path.exists())
        self.assertEqual(compute_file_sha256(asset_path), manifest["asset_sha256"])

        df = pd.read_parquet(asset_path)
        self.assertEqual(len(df), 4738)
        self.assertEqual(df["h3_cell_id"].nunique(), 4738)
        self.assertEqual(set(df["h3_resolution"].unique()), {8})
        self.assertEqual(int(df["is_terrestrial_baseline_cell"].sum()), 4702)
        self.assertEqual(int((~df["is_terrestrial_baseline_cell"]).sum()), 36)
        self.assertFalse(set(df.columns) & FORBIDDEN_TARGET_COLUMNS)

        # Confirm frozen model binaries remain byte-for-byte unchanged
        self.assertEqual(
            compute_file_sha256(DEFAULT_TRACK_A_DIR / "model.cbm"),
            "876c3159f8de1e1e8f55f52f7630b29ec6328a6000fac2c60fa720196fbdc2ea",
        )
        self.assertEqual(
            compute_file_sha256(DEFAULT_TRACK_B_DIR / "model.cbm"),
            "06f6933fd3fc44bd742dfc81064bc285289feca38f718fd8b749c47dd861bc0c",
        )

    def test_clean_environment_startup_without_experimental_cache(self) -> None:
        """Simulate a clean deployment container with NO backend/data/cache/lst/ directory."""
        real_read_parquet = pd.read_parquet
        opened_paths: list[str] = []

        def guarded_read_parquet(path, *args, **kwargs):
            p_str = str(path)
            opened_paths.append(p_str)
            norm = p_str.replace("\\", "/").lower()
            if "data/cache/" in norm:
                raise AssertionError(f"Service illegally accessed experimental cache path: {p_str}")
            return real_read_parquet(path, *args, **kwargs)

        with tempfile.TemporaryDirectory() as tmp:
            missing_cache = Path(tmp) / "nonexistent_cache.parquet"
            with patch("pandas.read_parquet", side_effect=guarded_read_parquet):
                svc = UrbanLstModelService(
                    track_a_dir=DEFAULT_TRACK_A_DIR,
                    track_b_dir=DEFAULT_TRACK_B_DIR,
                    static_deployment_dir=DEFAULT_DEPLOYMENT_STATIC_DIR,
                    cached_scenes_parquet=missing_cache,
                )

                meta = svc.get_models_metadata()
                self.assertEqual(meta.service_status, "ready")
                self.assertTrue(meta.static_feature_store_available)
                self.assertEqual(meta.eligible_terrestrial_cells, 4702)
                self.assertEqual(meta.water_heavy_cells_excluded, 36)
                self.assertEqual(meta.cached_landsat_scenes_available, 0)

                # All 4,702 terrestrial cells have valid Track B predictions; 36 water-heavy are unavailable
                resp = svc.get_predictions(
                    location="bengaluru",
                    requested_track="track_b_static_v1",
                    limit=5000,
                    include_descriptive_morphology=True,
                )
                self.assertEqual(resp.status, "ok")
                self.assertEqual(resp.total_returned, 4738)
                self.assertEqual(resp.valid_predictions, 4702)
                self.assertEqual(resp.unavailable_cells, 36)

                # Track A incoming scene still works in clean environment by joining static Core 8 from deployment asset
                sample_ids = [p.h3_index for p in resp.predictions if p.status == "ok"][:15]
                rng = np.random.default_rng(42)
                incoming = IncomingScenePredictionRequest(
                    scene_id="LC09_CLEAN_ENV_20260401",
                    acquisition_date="2026-04-01",
                    requested_track="auto",
                    min_terrestrial_cells=10,
                    cells=[
                        IncomingSceneCellOpticalInput(
                            h3_index=cid,
                            ndvi_median=float(rng.uniform(0.25, 0.50)),
                            ndbi_median=float(rng.uniform(-0.05, 0.15)),
                            mndwi_median=float(rng.uniform(-0.55, -0.35)),
                            albedo_median=float(rng.uniform(0.14, 0.19)),
                            optical_valid_pixel_fraction=0.95,
                        )
                        for cid in sample_ids
                    ],
                )
                res_a = svc.predict_incoming_scene(incoming)
                self.assertEqual(res_a.status, "ok")
                self.assertEqual(res_a.model_track, "track_a_nowcasting_v1")
                self.assertEqual(res_a.valid_predictions, 15)

        self.assertEqual(len(opened_paths), 1)
        self.assertIn("bengaluru_static_h3_r8_v1.parquet", opened_paths[0])

    def test_missing_or_corrupt_deployment_asset_fails_without_cache_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            empty_dir = Path(tmp) / "empty_deploy"
            empty_dir.mkdir()
            with self.assertRaises(DeploymentAssetIntegrityError):
                UrbanLstModelService(static_deployment_dir=empty_dir, cached_scenes_parquet=None)

            # Tampered checksum must fail cleanly
            bad_dir = Path(tmp) / "bad_sha"
            shutil.copytree(DEFAULT_DEPLOYMENT_STATIC_DIR, bad_dir)
            mp = bad_dir / DEFAULT_STATIC_MANIFEST_FILENAME
            m = json.loads(mp.read_text(encoding="utf-8"))
            m["asset_sha256"] = "0" * 64
            mp.write_text(json.dumps(m), encoding="utf-8")
            with self.assertRaises(DeploymentAssetIntegrityError):
                UrbanLstModelService(static_deployment_dir=bad_dir, cached_scenes_parquet=None)

    def test_missing_required_feature_in_deployment_asset_marked_unavailable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mod_dir = Path(tmp) / "missing_feat_deploy"
            shutil.copytree(DEFAULT_DEPLOYMENT_STATIC_DIR, mod_dir)
            mp = mod_dir / DEFAULT_STATIC_MANIFEST_FILENAME
            m = json.loads(mp.read_text(encoding="utf-8"))
            ap = mod_dir / m["asset_filename"]

            df = pd.read_parquet(ap)
            first_terr_idx = df.index[df["is_terrestrial_baseline_cell"]].tolist()[0]
            missing_cid = str(df.loc[first_terr_idx, "h3_cell_id"])
            df.loc[first_terr_idx, "elevation_median_m"] = np.nan
            df.to_parquet(ap, index=False)

            m["asset_sha256"] = compute_file_sha256(ap)
            mp.write_text(json.dumps(m), encoding="utf-8")

            svc = UrbanLstModelService(static_deployment_dir=mod_dir, cached_scenes_parquet=None)
            resp = svc.get_predictions(
                location="bengaluru",
                requested_track="track_b_static_v1",
                h3_indices=[missing_cid],
            )
            self.assertEqual(resp.total_returned, 1)
            self.assertEqual(resp.valid_predictions, 0)
            self.assertEqual(resp.unavailable_cells, 1)
            self.assertIsNone(resp.predictions[0].predicted_delta_lst_c)
            self.assertEqual(resp.predictions[0].status, "unavailable_missing_features")


if __name__ == "__main__":
    unittest.main()
