"""Offline unit tests for Stage 6B frozen models, inference contracts, and model cards."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import tempfile
import unittest

import numpy as np
import pandas as pd

from app.services.urban_lst_inference import (
    DEFAULT_TRACK_A_DIR,
    DEFAULT_TRACK_B_DIR,
    InsufficientSceneCoverageError,
    InvalidInferenceInputError,
    ModelArtifactIntegrityError,
    TrackANowcastingPredictor,
    TrackBStaticPredictor,
    compute_file_sha256,
)


def _synthetic_track_a_scene(n: int = 20) -> pd.DataFrame:
    rng = np.random.default_rng(7)
    return pd.DataFrame(
        {
            "h3_cell_id": [f"88618925a{i:06x}" for i in range(n)],
            "is_terrestrial_baseline_cell": [True] * (n - 1) + [False],
            "optical_valid_pixel_fraction": [0.95] * n,
            "tree_cover_fraction": rng.uniform(0.05, 0.35, size=n),
            "built_up_fraction": rng.uniform(0.10, 0.50, size=n),
            "cropland_fraction": rng.uniform(0.05, 0.25, size=n),
            "grassland_fraction": rng.uniform(0.02, 0.10, size=n),
            "shrubland_fraction": rng.uniform(0.01, 0.08, size=n),
            "bare_land_fraction": rng.uniform(0.01, 0.05, size=n),
            "water_fraction": [0.01] * (n - 1) + [0.80],
            "log1p_population_density_per_km2": [np.nan] + list(rng.uniform(4.0, 9.0, size=n - 1)),
            "ndvi_median": rng.uniform(0.20, 0.55, size=n),
            "ndbi_median": rng.uniform(-0.10, 0.18, size=n),
            "mndwi_median": rng.uniform(-0.60, -0.35, size=n),
            "albedo_median": rng.uniform(0.13, 0.20, size=n),
        },
    )


def _synthetic_track_b_cells(n: int = 10) -> pd.DataFrame:
    rng = np.random.default_rng(11)
    return pd.DataFrame(
        {
            "h3_cell_id": [f"88618925b{i:06x}" for i in range(n)],
            "tree_cover_fraction": rng.uniform(0.05, 0.35, size=n),
            "built_up_fraction": rng.uniform(0.10, 0.50, size=n),
            "cropland_fraction": rng.uniform(0.05, 0.25, size=n),
            "grassland_fraction": rng.uniform(0.02, 0.10, size=n),
            "shrubland_fraction": rng.uniform(0.01, 0.08, size=n),
            "bare_land_fraction": rng.uniform(0.01, 0.05, size=n),
            "water_fraction": rng.uniform(0.0, 0.05, size=n),
            "log1p_population_density_per_km2": [np.nan] + list(rng.uniform(4.0, 9.0, size=n - 1)),
            "elevation_median_m": rng.uniform(820.0, 940.0, size=n),
            "slope_deg_median": rng.uniform(0.5, 6.0, size=n),
            "aspect_northness": rng.uniform(-0.05, 0.05, size=n),
            "aspect_eastness": rng.uniform(-0.05, 0.05, size=n),
            "tpi_500m_median_m": rng.uniform(-5.0, 5.0, size=n),
        },
    )


class UrbanLstStage6BTests(unittest.TestCase):
    def test_load_frozen_models_schema_order_and_checksum_consistency(self) -> None:
        pa = TrackANowcastingPredictor(DEFAULT_TRACK_A_DIR)
        pb = TrackBStaticPredictor(DEFAULT_TRACK_B_DIR)

        self.assertEqual(len(pa.model_features), 12)
        self.assertEqual(len(pb.model_features), 13)
        self.assertEqual(list(pa.model.feature_names_), pa.model_features)
        self.assertEqual(list(pb.model.feature_names_), pb.model_features)

        # Verify model cards exist, match binary SHA-256, and have consistent provenance metadata
        for d in (DEFAULT_TRACK_A_DIR, DEFAULT_TRACK_B_DIR):
            self.assertTrue((d / "model_card.md").exists())
            schema = json.loads((d / "feature_schema.json").read_text(encoding="utf-8"))
            card = json.loads((d / "model_card.json").read_text(encoding="utf-8"))
            actual_sha = compute_file_sha256(d / "model.cbm")
            self.assertEqual(card["artifact"]["model_binary_sha256"], actual_sha)
            self.assertEqual(card["feature_schema_version"], schema["schema_version"])
            self.assertFalse(card["training_data"]["dataset_parquet"].startswith("C:"))
            self.assertEqual(card["final_fitting_procedure"]["total_fitted_rows"], 79535)
            self.assertEqual(card["final_fitting_procedure"]["included_2025_rows"], 17603)
            self.assertTrue(card["final_fitting_procedure"]["refitted_on_full_terrestrial_dataset"])

        # Tampered checksum must raise ModelArtifactIntegrityError
        with tempfile.TemporaryDirectory() as tmp:
            bad_dir = Path(tmp) / "tampered"
            shutil.copytree(DEFAULT_TRACK_B_DIR, bad_dir)
            card_p = bad_dir / "model_card.json"
            card = json.loads(card_p.read_text(encoding="utf-8"))
            card["artifact"]["model_binary_sha256"] = "0" * 64
            card_p.write_text(json.dumps(card), encoding="utf-8")
            with self.assertRaises(ModelArtifactIntegrityError):
                TrackBStaticPredictor(bad_dir)

    def test_track_a_scene_relative_contract_determinism_and_coverage_failure(self) -> None:
        pa = TrackANowcastingPredictor(DEFAULT_TRACK_A_DIR)
        scene = _synthetic_track_a_scene(25)

        # 1. Deterministic inference + exact terrestrial-only median calculation
        r1 = pa.predict_scene(scene, scene_id="TEST_S1", min_terrestrial_cells=10)
        r2 = pa.predict_scene(scene, scene_id="TEST_S1", min_terrestrial_cells=10)
        self.assertEqual(r1.status, "ok")
        self.assertIsNotNone(r1.predictions)
        pd.testing.assert_frame_equal(r1.predictions, r2.predictions)

        # Water-heavy last row must NOT affect scene terrestrial median
        terr_mask = scene["is_terrestrial_baseline_cell"].to_numpy()
        expected_ndbi_med = round(float(np.median(scene.loc[terr_mask, "ndbi_median"])), 6)
        self.assertAlmostEqual(
            r1.metadata["scene_terrestrial_optical_medians"]["ndbi_median"],
            expected_ndbi_med,
            places=6,
        )

        # Adding a huge LST target column must NOT change optical reference or predictions
        scene_with_lst = scene.copy()
        scene_with_lst["lst_median_c"] = 999.0
        r3 = pa.predict_scene(scene_with_lst, scene_id="TEST_S1", min_terrestrial_cells=10)
        pd.testing.assert_frame_equal(r1.predictions, r3.predictions)

        # 2. Insufficient scene coverage must FAIL clearly (never silently substitute historical medians)
        cloudy = scene.copy()
        cloudy.loc[:18, "ndbi_median"] = np.nan
        with self.assertRaises(InsufficientSceneCoverageError):
            pa.predict_scene(cloudy, scene_id="CLOUDY_S2", min_terrestrial_cells=10, strict=True)

        # Non-strict returns explicit unavailable status with predictions=None
        unavail = pa.predict_scene(cloudy, scene_id="CLOUDY_S2", min_terrestrial_cells=10, strict=False)
        self.assertEqual(unavail.status, "unavailable_insufficient_scene_coverage")
        self.assertIsNone(unavail.predictions)

        # 3. Missing and unexpected columns rejected cleanly
        with self.assertRaises(InvalidInferenceInputError):
            pa.predict_scene(scene.drop(columns=["ndbi_median"]), min_terrestrial_cells=10)
        extra = scene.copy()
        extra["unexpected_col"] = 1.0
        with self.assertRaises(InvalidInferenceInputError):
            pa.predict_scene(extra, min_terrestrial_cells=10, reject_unexpected_columns=True)

    def test_track_b_static_inference_without_optical_and_validation(self) -> None:
        pb = TrackBStaticPredictor(DEFAULT_TRACK_B_DIR)
        cells = _synthetic_track_b_cells(12)

        # Confirm zero optical columns required
        self.assertFalse(any("ndvi" in c or "ndbi" in c or "albedo" in c for c in cells.columns))

        r1 = pb.predict(cells)
        r2 = pb.predict(cells)
        self.assertEqual(r1.status, "ok")
        self.assertFalse(r1.metadata["uses_satellite_optical_inputs"])
        pd.testing.assert_frame_equal(r1.predictions, r2.predictions)

        # Missing required terrain column rejected
        with self.assertRaises(InvalidInferenceInputError):
            pb.predict(cells.drop(columns=["elevation_median_m"]))

        # Unexpected column rejected when flag set
        extra = cells.copy()
        extra["ndvi_median"] = 0.4
        with self.assertRaises(InvalidInferenceInputError):
            pb.predict(extra, reject_unexpected_columns=True)

    def test_track_a_fallback_water_threshold_020_and_explicit_flag_override(self) -> None:
        pa = TrackANowcastingPredictor(DEFAULT_TRACK_A_DIR)
        scene = _synthetic_track_a_scene(15).drop(columns=["is_terrestrial_baseline_cell"])
        # Set exact boundary water_fraction values on the last 3 rows
        scene.loc[0:11, "water_fraction"] = 0.05
        scene.loc[12, "water_fraction"] = 0.19  # terrestrial (< 0.20)
        scene.loc[13, "water_fraction"] = 0.20  # NOT terrestrial (>= 0.20)
        scene.loc[14, "water_fraction"] = 0.25  # NOT terrestrial (>= 0.20)

        res = pa.predict_scene(scene, scene_id="THRESH_TEST", min_terrestrial_cells=10)
        self.assertEqual(res.status, "ok")
        assert res.predictions is not None
        terr_flags = res.predictions["is_terrestrial_baseline_cell"].tolist()
        self.assertTrue(terr_flags[12])   # 0.19 -> terrestrial
        self.assertFalse(terr_flags[13])  # 0.20 -> not terrestrial
        self.assertFalse(terr_flags[14])  # 0.25 -> not terrestrial
        self.assertEqual(res.metadata["total_terrestrial_cells"], 13)

        # Explicit is_terrestrial_baseline_cell flag must take precedence over fallback
        scene_override = scene.copy()
        scene_override["is_terrestrial_baseline_cell"] = [True] * 12 + [False, True, False]
        res_ovr = pa.predict_scene(scene_override, scene_id="OVERRIDE_TEST", min_terrestrial_cells=10)
        assert res_ovr.predictions is not None
        ovr_flags = res_ovr.predictions["is_terrestrial_baseline_cell"].tolist()
        self.assertFalse(ovr_flags[12])  # overridden to False despite 0.19
        self.assertTrue(ovr_flags[13])   # overridden to True despite 0.20
        self.assertFalse(ovr_flags[14])


if __name__ == "__main__":
    unittest.main()
