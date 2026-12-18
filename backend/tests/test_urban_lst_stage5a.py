"""Offline unit tests for Stage 5A scene-relative optical anomalies & H3 1-ring context."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

import h3
import numpy as np
import pandas as pd

from app.services.urban_lst_stage5a import (
    NBR1_OPTICAL_FEATURES,
    NBR1_WORLDCOVER_FEATURES,
    build_stage5a_dataset,
    compute_h3_optical_neighborhood_features,
    compute_h3_worldcover_neighborhood_features,
    compute_inductive_scene_optical_anomalies,
)


class UrbanLstStage5ATests(unittest.TestCase):
    def setUp(self) -> None:
        # Build a real H3 r8 focal cell + its exact 6 one-ring neighbors
        self.focal = h3.latlng_to_cell(12.9716, 77.5946, 8)
        self.ring = sorted(list(h3.grid_ring(self.focal, 1)))
        self.assertEqual(len(self.ring), 6)

    def test_scene_relative_training_only_reference_and_unseen_scene_handling(self) -> None:
        # Train has S1 (terrestrial NDVI: 0.2, 0.4, 0.6 -> median 0.4; water-heavy NDVI 0.99 must be ignored!)
        # Val has S1 (NDVI 0.5 -> delta must be 0.5 - 0.4 = +0.1, NEVER influenced by val's 0.5!)
        # Val also has unseen S2 (NDVI 0.8 -> under train_global_fallback uses train median 0.4 -> +0.4)
        train_df = pd.DataFrame(
            [
                {"scene_id": "S1", "h3_cell_id": self.ring[0], "is_terrestrial_baseline_cell": True, "ndvi_median": 0.2, "ndbi_median": 0.1, "mndwi_median": -0.5, "albedo_median": 0.15},
                {"scene_id": "S1", "h3_cell_id": self.ring[1], "is_terrestrial_baseline_cell": True, "ndvi_median": 0.4, "ndbi_median": 0.2, "mndwi_median": -0.4, "albedo_median": 0.16},
                {"scene_id": "S1", "h3_cell_id": self.ring[2], "is_terrestrial_baseline_cell": True, "ndvi_median": 0.6, "ndbi_median": 0.3, "mndwi_median": -0.3, "albedo_median": 0.17},
                # Water-heavy outlier in train must NOT shift terrestrial reference median
                {"scene_id": "S1", "h3_cell_id": self.ring[3], "is_terrestrial_baseline_cell": False, "ndvi_median": 0.99, "ndbi_median": 0.99, "mndwi_median": 0.99, "albedo_median": 0.99},
            ],
        )
        val_df = pd.DataFrame(
            [
                {"scene_id": "S1", "h3_cell_id": self.focal, "is_terrestrial_baseline_cell": True, "ndvi_median": 0.5, "ndbi_median": 0.25, "mndwi_median": -0.45, "albedo_median": 0.18},
                {"scene_id": "S2_UNSEEN", "h3_cell_id": self.focal, "is_terrestrial_baseline_cell": True, "ndvi_median": 0.8, "ndbi_median": 0.05, "mndwi_median": -0.2, "albedo_median": 0.14},
            ],
        )

        tr_d, va_d, diag = compute_inductive_scene_optical_anomalies(
            train_df, val_df, unseen_scene_mode="train_global_fallback"
        )
        self.assertAlmostEqual(float(tr_d["scene_ref_ndvi"].iloc[0]), 0.4, places=6)
        self.assertAlmostEqual(float(tr_d["delta_ndvi"].iloc[0]), -0.2, places=6)
        # Seen S1 in val uses exact training reference 0.4
        self.assertAlmostEqual(float(va_d["delta_ndvi"].iloc[0]), 0.1, places=6)
        # Unseen S2 falls back to global train terrestrial median 0.4
        self.assertAlmostEqual(float(va_d["delta_ndvi"].iloc[1]), 0.4, places=6)
        self.assertEqual(diag["unseen_val_scenes"], ["S2_UNSEEN"])
        self.assertEqual(diag["unseen_fallback_rows"], 1)

        # Verify leakage guard blocks reference_pool_df that overlaps val H3 cells
        with self.assertRaises(AssertionError):
            compute_inductive_scene_optical_anomalies(
                train_df,
                val_df,
                unseen_scene_mode="non_val_scene_reference",
                reference_pool_df=val_df,
            )

        # Verify non-overlapping reference_pool_df works cleanly for unseen S2_UNSEEN
        ref_pool = pd.DataFrame(
            [
                {"scene_id": "S2_UNSEEN", "h3_cell_id": self.ring[4], "is_terrestrial_baseline_cell": True, "ndvi_median": 0.7, "ndbi_median": 0.1, "mndwi_median": -0.3, "albedo_median": 0.15},
            ],
        )
        tr_d2, va_d2, _ = compute_inductive_scene_optical_anomalies(
            train_df,
            val_df,
            unseen_scene_mode="non_val_scene_reference",
            reference_pool_df=ref_pool,
        )
        # Training rows still strictly use train_df reference (0.4), untouched by ref_pool
        self.assertAlmostEqual(float(tr_d2["scene_ref_ndvi"].iloc[0]), 0.4, places=6)
        # Val S2_UNSEEN uses non-val ref_pool median 0.7 -> 0.8 - 0.7 = +0.1
        self.assertAlmostEqual(float(va_d2["delta_ndvi"].iloc[1]), 0.1, places=6)

    def test_h3_worldcover_neighborhood_focal_boundary_and_missing_handling(self) -> None:
        # Focal cell has tree=0.90; only 2 of its 6 neighbors are present (boundary/missing neighbors)
        # Neighbor 0: tree=0.10; Neighbor 1: tree=0.30; Neighbor 2: NaN (must be ignored, NOT 0.0!)
        df = pd.DataFrame(
            [
                {"h3_cell_id": self.focal, "tree_cover_fraction": 0.90, "built_up_fraction": 0.05, "water_fraction": 0.05, "grassland_fraction": 0.0, "shrubland_fraction": 0.0, "cropland_fraction": 0.0},
                {"h3_cell_id": self.ring[0], "tree_cover_fraction": 0.10, "built_up_fraction": 0.80, "water_fraction": 0.00, "grassland_fraction": 0.10, "shrubland_fraction": 0.0, "cropland_fraction": 0.0},
                {"h3_cell_id": self.ring[1], "tree_cover_fraction": 0.30, "built_up_fraction": 0.60, "water_fraction": 0.00, "grassland_fraction": 0.10, "shrubland_fraction": 0.0, "cropland_fraction": 0.0},
                {"h3_cell_id": self.ring[2], "tree_cover_fraction": np.nan, "built_up_fraction": np.nan, "water_fraction": np.nan, "grassland_fraction": np.nan, "shrubland_fraction": np.nan, "cropland_fraction": np.nan},
            ],
        )

        # Exclude focal: mean of [0.10, 0.30] = 0.20, valid_count = 2
        res_excl = compute_h3_worldcover_neighborhood_features(df, include_focal=False).set_index("h3_cell_id")
        self.assertEqual(int(res_excl.loc[self.focal, "nbr1_wc_valid_count"]), 2)
        self.assertAlmostEqual(float(res_excl.loc[self.focal, "nbr1_tree_cover_fraction"]), 0.20, places=6)
        self.assertAlmostEqual(float(res_excl.loc[self.focal, "nbr1_built_up_fraction"]), 0.70, places=6)
        self.assertAlmostEqual(float(res_excl.loc[self.focal, "nbr1_green_cover_fraction"]), 0.30, places=6)

        # Include focal: mean of [0.90, 0.10, 0.30] = 0.433333, valid_count = 3
        res_incl = compute_h3_worldcover_neighborhood_features(df, include_focal=True).set_index("h3_cell_id")
        self.assertEqual(int(res_incl.loc[self.focal, "nbr1_wc_valid_count"]), 3)
        self.assertAlmostEqual(float(res_incl.loc[self.focal, "nbr1_tree_cover_fraction"]), 1.30 / 3.0, places=5)

    def test_h3_optical_neighborhood_never_mixes_scenes_and_join_integrity(self) -> None:
        # Scene S1: neighbor 0 has NDVI=0.20; Scene S2: neighbor 0 has NDVI=0.80
        # Focal cell's S1 nbr1_ndvi_median MUST be 0.20 and S2 MUST be 0.80 (never mixed!)
        rows = [
            {"scene_id": "S1", "h3_cell_id": self.focal, "ndvi_median": 0.50, "ndbi_median": 0.0, "mndwi_median": -0.5, "albedo_median": 0.15, "tree_cover_fraction": 0.3, "built_up_fraction": 0.5, "water_fraction": 0.0, "grassland_fraction": 0.1, "shrubland_fraction": 0.0, "cropland_fraction": 0.1},
            {"scene_id": "S1", "h3_cell_id": self.ring[0], "ndvi_median": 0.20, "ndbi_median": 0.1, "mndwi_median": -0.4, "albedo_median": 0.16, "tree_cover_fraction": 0.1, "built_up_fraction": 0.7, "water_fraction": 0.0, "grassland_fraction": 0.1, "shrubland_fraction": 0.0, "cropland_fraction": 0.1},
            {"scene_id": "S2", "h3_cell_id": self.focal, "ndvi_median": 0.50, "ndbi_median": 0.0, "mndwi_median": -0.5, "albedo_median": 0.15, "tree_cover_fraction": 0.3, "built_up_fraction": 0.5, "water_fraction": 0.0, "grassland_fraction": 0.1, "shrubland_fraction": 0.0, "cropland_fraction": 0.1},
            {"scene_id": "S2", "h3_cell_id": self.ring[0], "ndvi_median": 0.80, "ndbi_median": -0.2, "mndwi_median": -0.6, "albedo_median": 0.14, "tree_cover_fraction": 0.1, "built_up_fraction": 0.7, "water_fraction": 0.0, "grassland_fraction": 0.1, "shrubland_fraction": 0.0, "cropland_fraction": 0.1},
        ]
        df = pd.DataFrame(rows)
        opt_nbr = compute_h3_optical_neighborhood_features(df, include_focal=False).set_index(["scene_id", "h3_cell_id"])
        self.assertAlmostEqual(float(opt_nbr.loc[("S1", self.focal), "nbr1_ndvi_median"]), 0.20, places=6)
        self.assertAlmostEqual(float(opt_nbr.loc[("S2", self.focal), "nbr1_ndvi_median"]), 0.80, places=6)
        self.assertEqual(int(opt_nbr.loc[("S1", self.focal), "nbr1_opt_valid_count"]), 1)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            s3_path = tmp_dir / "s3.parquet"
            df.to_parquet(s3_path, index=False)
            manifest = build_stage5a_dataset(stage3_parquet=s3_path, output_dir=tmp_dir / "out")
            self.assertEqual(manifest["total_rows"], 4)
            out_df = pd.read_parquet(manifest["dataset_parquet"])
            self.assertEqual(len(out_df), 4)
            for c in (*NBR1_WORLDCOVER_FEATURES, *NBR1_OPTICAL_FEATURES):
                self.assertIn(c, out_df.columns)


if __name__ == "__main__":
    unittest.main()
