import json
from pathlib import Path
import tempfile
import unittest

import h3
import numpy as np

from app.services.urban_grid import get_urban_grid
from app.services.urban_lst_features import (
    CORE_ML_FEATURES,
    build_bengaluru_lst_feature_dataset,
    split_terrestrial_and_water_heavy,
)
from scripts.tune_bengaluru_lst_models import (
    build_ridge_from_config,
    generate_catboost_random_candidates,
    generate_catboost_refined_candidates,
    generate_ridge_candidates,
    prepare_inner_spatial_splits,
    run_nested_combined_spatio_temporal_hpo,
    run_stage2c_hpo,
)
from tests.test_urban_lst_ml import make_synthetic_env_and_jsonl


class UrbanLstStage2CTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Select 45 real Bengaluru H3 r8 cells spanning 9 distinct H3 parent r5 groups
        # so 5 outer folds x 3 inner folds always have >= 3 r5 groups in inner CV.
        grid = get_urban_grid("Bengaluru", resolution=8)
        by_r5: dict[str, list] = {}
        for cell in grid.cells:
            p5 = h3.cell_to_parent(cell.h3_cell_id, 5)
            by_r5.setdefault(p5, []).append(cell)
        selected = []
        for p5 in sorted(by_r5.keys())[:9]:
            selected.extend(by_r5[p5][:5])
        cls.sample_cells = selected

    def test_search_space_generation_is_reproducible_and_unique(self):
        ridge_cands = generate_ridge_candidates()
        self.assertEqual(len(ridge_cands), 17 * 8)

        cb_a = generate_catboost_random_candidates(n_candidates=30, seed=42)
        cb_b = generate_catboost_random_candidates(n_candidates=30, seed=42)
        self.assertEqual(cb_a, cb_b)
        self.assertEqual(len(cb_a), 30)
        self.assertEqual(len({json.dumps(c, sort_keys=True) for c in cb_a}), 30)

        refined = generate_catboost_refined_candidates(
            cb_a[:3],
            n_candidates=10,
            seed=142,
            already_evaluated=cb_a,
        )
        self.assertEqual(len(refined), 10)
        seen_r1 = {json.dumps(c, sort_keys=True) for c in cb_a}
        for cand in refined:
            self.assertNotIn(json.dumps(cand, sort_keys=True), seen_r1)

    def test_ridge_preprocessing_variants_fit_strictly_on_training_data(self):
        X_train = np.array([[0.1, 10.0], [0.2, 20.0], [0.3, np.nan], [0.4, 30.0]])
        y_train = np.array([-1.0, 0.0, 0.5, 1.5])
        X_val_a = np.array([[0.25, np.nan], [0.35, 100_000.0]])
        X_val_b = np.array([[0.25, np.nan], [0.35, -100_000.0]])

        for scale in (True, False):
            for fit_intercept in (True, False):
                for add_indicator in (True, False):
                    cfg = {
                        "alpha": 1.0,
                        "fit_intercept": fit_intercept,
                        "scale": scale,
                        "add_indicator": add_indicator,
                    }
                    model = build_ridge_from_config(cfg)
                    model.fit(X_train, y_train)
                    self.assertAlmostEqual(
                        float(model.named_steps["imputer"].statistics_[1]),
                        20.0,
                        places=6,
                    )
                    pa = model.predict(X_val_a)
                    pb = model.predict(X_val_b)
                    self.assertAlmostEqual(float(pa[0]), float(pb[0]), places=8)

    def test_inner_splits_enforce_spatial_group_separation_and_inductive_baselines(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            jsonl_path, env_by_cell = make_synthetic_env_and_jsonl(
                tmpdir=tmp,
                cells=self.sample_cells,
                years=(2023, 2024, 2025),
            )
            df, _ = build_bengaluru_lst_feature_dataset(
                lst_jsonl_path=jsonl_path,
                ml_cache_dir=tmp / "ml",
                env_features_by_cell=env_by_cell,
                write_cache=False,
            )
            terr, _ = split_terrestrial_and_water_heavy(df)
            dev = terr[terr["year"] < 2025].reset_index(drop=True)

            splits = prepare_inner_spatial_splits(
                dev,
                group_col="h3_parent_r5",
                n_inner_splits=3,
                inductive_baseline=True,
                raw_lst_col="lst_median_c",
            )
            self.assertEqual(len(splits), 3)
            for s in splits:
                tr_df = s["train_df"]
                va_df = s["val_df"]
                self.assertFalse((tr_df["year"] == 2025).any())
                self.assertFalse((va_df["year"] == 2025).any())
                self.assertEqual(set(tr_df["h3_parent_r5"]) & set(va_df["h3_parent_r5"]), set())
                self.assertEqual(set(tr_df["h3_cell_id"]) & set(va_df["h3_cell_id"]), set())
                # Verify inductive baseline on inner val equals val_lst - median(train_lst)
                tr_meds = tr_df.groupby("scene_id")["lst_median_c"].median().to_dict()
                expected_y_val = va_df["lst_median_c"].to_numpy() - va_df["scene_id"].map(tr_meds).to_numpy()
                np.testing.assert_allclose(s["y_val"], expected_y_val, atol=1e-6)

    def test_stage2c_end_to_end_preserves_stage2b_and_excludes_2025_from_tuning(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            jsonl_path, env_by_cell = make_synthetic_env_and_jsonl(
                tmpdir=tmp,
                cells=self.sample_cells,
                years=(2023, 2024, 2025),
            )
            df, _ = build_bengaluru_lst_feature_dataset(
                lst_jsonl_path=jsonl_path,
                ml_cache_dir=tmp / "ml",
                env_features_by_cell=env_by_cell,
                write_cache=True,
            )

            # Create sentinel Stage 2B report to verify Stage 2C never modifies it
            s2b_dir = tmp / "ml" / "experiments"
            s2b_dir.mkdir(parents=True, exist_ok=True)
            s2b_report = s2b_dir / "stage2b_experiment_report.json"
            sentinel_text = json.dumps(
                {
                    "spatial_cv_r5_buffered_2ring_inductive": {
                        "aggregate_metrics": {
                            "ridge": {"rmse_c": 2.245, "r2": 0.362, "within_scene_spearman": 0.5957},
                            "catboost": {"rmse_c": 2.2477, "r2": 0.3604, "within_scene_spearman": 0.5851},
                        },
                    },
                    "combined_spatio_temporal_2025": {
                        "aggregate_metrics": {
                            "ridge": {"rmse_c": 2.1746, "r2": 0.1728, "within_scene_spearman": 0.4824},
                            "catboost": {"rmse_c": 2.2024, "r2": 0.1515, "within_scene_spearman": 0.4704},
                        },
                    },
                },
            )
            s2b_report.write_text(sentinel_text, encoding="utf-8")

            s2c_dir = tmp / "ml" / "stage2c_hpo"
            fast_cb_space = {
                "depth": [3, 4],
                "learning_rate": [0.05, 0.10],
                "iterations": [30, 40],
                "l2_leaf_reg": [3.0, 10.0],
                "random_strength": [0.5, 1.0],
                "min_data_in_leaf": [5, 10],
            }
            report = run_stage2c_hpo(
                df,
                output_dir=s2c_dir,
                stage2b_report_path=s2b_report,
                n_catboost_round1=3,
                n_catboost_round2=2,
                catboost_space=fast_cb_space,
                ridge_alphas=(0.01, 1.0, 100.0),
                ridge_variants=({"fit_intercept": True, "scale": True, "add_indicator": True},),
                early_stopping_rounds=10,
                thread_count=4,
                seed=42,
                save_artifacts=True,
            )

            # 1. Stage 2B sentinel untouched byte-for-byte
            self.assertEqual(s2b_report.read_text(encoding="utf-8"), sentinel_text)

            # 2. Both models evaluated on exact same pooled row counts
            buf = report["buffered_spatial_nested_r5"]
            self.assertEqual(
                buf["pooled_metrics"]["ridge"]["n"],
                buf["pooled_metrics"]["catboost"]["n"],
            )
            st = report["combined_spatio_temporal_nested_2025"]
            self.assertEqual(
                st["pooled_metrics"]["ridge"]["n"],
                st["pooled_metrics"]["catboost"]["n"],
            )
            self.assertEqual(st["train_years"], [2023, 2024])
            self.assertEqual(st["test_year"], 2025)

            # 3. All required Stage 2C artefacts created in separate stage2c_hpo dir
            for art_path in report["artifacts"].values():
                self.assertTrue(Path(art_path).is_file())
                self.assertTrue(str(art_path).startswith(str(s2c_dir)))


if __name__ == "__main__":
    unittest.main()
