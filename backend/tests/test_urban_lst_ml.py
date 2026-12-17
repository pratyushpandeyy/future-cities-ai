import json
import math
from pathlib import Path
import tempfile
import unittest

import h3
import numpy as np
import pandas as pd

from app.models.schemas import UrbanEnvironmentCellFeatures, UrbanFeatureValue
from app.services.urban_grid import get_urban_grid
from app.services.urban_lst_features import (
    ABLATION_DOY_FEATURES,
    ABLATION_ENTROPY_FEATURES,
    CORE_ML_FEATURES,
    PRIMARY_TARGET_COLUMN,
    build_bengaluru_lst_feature_dataset,
    split_terrestrial_and_water_heavy,
    validate_feature_columns,
)
from scripts.train_bengaluru_lst_model import (
    assign_balanced_group_folds,
    build_ridge_pipeline,
    compute_inductive_scene_targets,
    run_combined_spatio_temporal_cv,
    run_full_stage2b_experiment,
    run_spatial_cv,
)


def make_feature_val(value: float | str | None, unit: str = "fraction_0_1") -> UrbanFeatureValue:
    return UrbanFeatureValue(
        value=value,
        unit=unit,
        provider="esa_worldcover_2021",
        retrieval_mode="local_raster",
        sampling_method="h3_polygon_zonal_pixel_aggregation",
        confidence="high" if value is not None else "none",
        fallback=value is None,
        unavailable=value is None,
    )


def make_synthetic_env_and_jsonl(
    *,
    tmpdir: Path,
    cells: list,
    years: tuple[int, ...] = (2023, 2024, 2025),
    inject_duplicate: bool = False,
) -> tuple[Path, dict[str, UrbanEnvironmentCellFeatures]]:
    rng = np.random.default_rng(42)
    env_by_cell: dict[str, UrbanEnvironmentCellFeatures] = {}

    for idx, cell in enumerate(cells):
        is_water_cell = idx == len(cells) - 1
        if is_water_cell:
            tree, built, crop, grass, shrub, bare, water = 0.10, 0.05, 0.05, 0.05, 0.05, 0.00, 0.70
            dom = "permanent_water"
        else:
            raw = rng.dirichlet([1.5, 2.0, 2.5, 0.8, 1.0, 0.4, 0.1])
            tree, built, crop, grass, shrub, bare, water = [round(float(x), 6) for x in raw]
            water = min(water, 0.08)
            dom = "cropland" if crop >= built and crop >= tree else ("built_up" if built >= tree else "tree_cover")

        # Leave 1 cell with missing WorldPop density (NaN) to test native missing handling
        pop_val = None if idx == 2 else round(float(500.0 + built * 25_000.0), 2)
        env_by_cell[cell.h3_cell_id] = UrbanEnvironmentCellFeatures(
            h3_cell_id=cell.h3_cell_id,
            centroid_latitude=cell.centroid_latitude,
            centroid_longitude=cell.centroid_longitude,
            tree_cover_fraction=make_feature_val(tree),
            built_up_fraction=make_feature_val(built),
            cropland_fraction=make_feature_val(crop),
            grassland_fraction=make_feature_val(grass),
            shrubland_fraction=make_feature_val(shrub),
            bare_land_fraction=make_feature_val(bare),
            water_fraction=make_feature_val(water),
            other_land_cover_fraction=make_feature_val(shrub),
            green_cover_fraction=make_feature_val(min(1.0, tree + crop + grass + shrub)),
            land_cover_entropy=make_feature_val(0.65, unit="normalized_0_1"),
            dominant_land_cover=make_feature_val(dom, unit="class_label"),
            population_density_per_km2=make_feature_val(pop_val, unit="people_per_km2"),
        )

    tmpdir.mkdir(parents=True, exist_ok=True)
    jsonl_path = tmpdir / "synthetic_lst.jsonl"
    lines: list[str] = []
    for yr in years:
        for month, day, base_temp in ((3, 15, 40.0), (4, 20, 44.0)):
            sid = f"LC08_L2SP_144051_{yr}{month:02d}{day:02d}_02_T1"
            adate = f"{yr}-{month:02d}-{day:02d}"
            cell_lsts: dict[str, float] = {}
            for cell in cells:
                ef = env_by_cell[cell.h3_cell_id]
                # Synthetic physical signal: trees & water cool strongly; cropland & bare heat strongly
                signal = (
                    -9.0 * float(ef.tree_cover_fraction.value)
                    + 5.5 * float(ef.cropland_fraction.value)
                    + 6.0 * float(ef.bare_land_fraction.value)
                    + 1.5 * float(ef.built_up_fraction.value)
                    - 14.0 * float(ef.water_fraction.value)
                )
                noise = float(rng.normal(0.0, 0.35))
                cell_lsts[cell.h3_cell_id] = round(base_temp + signal + noise, 4)

            terr_vals = [
                cell_lsts[c.h3_cell_id]
                for c in cells
                if float(env_by_cell[c.h3_cell_id].water_fraction.value) <= 0.20
            ]
            baseline_med = round(float(np.median(terr_vals)), 4)

            for cell in cells:
                ef = env_by_cell[cell.h3_cell_id]
                wf = float(ef.water_fraction.value)
                is_water = wf > 0.20
                lst_val = cell_lsts[cell.h3_cell_id]
                row = {
                    "scene_id": sid,
                    "acquisition_date": adate,
                    "acquisition_datetime": f"{adate}T05:08:00Z",
                    "year": yr,
                    "month": month,
                    "platform": "landsat-8" if month == 3 else "landsat-9",
                    "wrs_path": "144",
                    "wrs_row": "051",
                    "collection_category": "T1",
                    "scene_cloud_cover_pct": 1.5,
                    "h3_cell_id": cell.h3_cell_id,
                    "h3_resolution": 8,
                    "centroid_latitude": cell.centroid_latitude,
                    "centroid_longitude": cell.centroid_longitude,
                    "is_water_heavy": is_water,
                    "is_terrestrial_baseline_cell": not is_water,
                    "worldcover_water_fraction": wf,
                    "lst_mean_c": round(lst_val + 0.05, 4),
                    "lst_median_c": lst_val,
                    "lst_std_c": 1.1,
                    "st_b10_dn_mean": 48000.0,
                    "st_b10_dn_median": 48000.0,
                    "valid_pixel_count": 820,
                    "total_pixel_count": 840,
                    "valid_pixel_fraction": 0.97619,
                    "approx_native_100m_footprint_count": 73.8,
                    "scene_terrestrial_mean_baseline_c": round(baseline_med + 0.05, 4),
                    "scene_terrestrial_median_baseline_c": baseline_med,
                    "delta_lst_mean_c": round((lst_val + 0.05) - (baseline_med + 0.05), 4),
                    "delta_lst_median_c": round(lst_val - baseline_med, 4),
                }
                lines.append(json.dumps(row))
                if inject_duplicate and len(lines) == 1:
                    lines.append(json.dumps(row))

    jsonl_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return jsonl_path, env_by_cell


class UrbanLstMlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Pick 35 real Bengaluru H3 r8 cells spanning at least 6 distinct H3 parent r5 groups
        grid = get_urban_grid("Bengaluru", resolution=8)
        by_r5: dict[str, list] = {}
        for cell in grid.cells:
            p5 = h3.cell_to_parent(cell.h3_cell_id, 5)
            by_r5.setdefault(p5, []).append(cell)
        selected = []
        for p5 in sorted(by_r5.keys())[:7]:
            selected.extend(by_r5[p5][:5])
        cls.sample_cells = selected  # 35 cells across 7 distinct r5 parent groups

    def test_feature_allowlist_and_forbidden_columns_enforced(self):
        self.assertEqual(validate_feature_columns(CORE_ML_FEATURES), CORE_ML_FEATURES)
        self.assertEqual(validate_feature_columns(ABLATION_ENTROPY_FEATURES), ABLATION_ENTROPY_FEATURES)
        self.assertEqual(validate_feature_columns(ABLATION_DOY_FEATURES), ABLATION_DOY_FEATURES)

        forbidden_samples = [
            "delta_lst_median_c",
            "delta_lst_mean_c",
            "lst_median_c",
            "lst_mean_c",
            "scene_terrestrial_median_baseline_c",
            "green_cover_fraction",
            "other_land_cover_fraction",
            "urban_heat_retention_proxy",
            "centroid_latitude",
            "centroid_longitude",
            "h3_cell_id",
            "h3_parent_r5",
            "scene_id",
            "year",
            "month",
        ]
        for bad_col in forbidden_samples:
            with self.assertRaises(ValueError, msg=f"Expected rejection for {bad_col}"):
                validate_feature_columns([*CORE_ML_FEATURES, bad_col])

        with self.assertRaises(ValueError):
            validate_feature_columns([*CORE_ML_FEATURES, "unknown_made_up_col"])

    def test_dataset_join_integrity_duplicate_rejection_and_determinism(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            jsonl_path, env_by_cell = make_synthetic_env_and_jsonl(
                tmpdir=tmp,
                cells=self.sample_cells,
            )

            # 1. Clean build & determinism check
            df1, manifest1 = build_bengaluru_lst_feature_dataset(
                lst_jsonl_path=jsonl_path,
                ml_cache_dir=tmp / "ml1",
                env_features_by_cell=env_by_cell,
                write_cache=True,
            )
            df2, _manifest2 = build_bengaluru_lst_feature_dataset(
                lst_jsonl_path=jsonl_path,
                ml_cache_dir=tmp / "ml2",
                env_features_by_cell=env_by_cell,
                write_cache=True,
            )
            pd.testing.assert_frame_equal(df1, df2)
            # Single missing WorldPop cell preserved natively as NaN (6 scenes -> 6 NaNs)
            self.assertEqual(int(df1["log1p_population_density_per_km2"].isna().sum()), 6)
            self.assertEqual(manifest1["row_counts"]["unique_water_heavy_cells"], 1)

            # 2. Missing cell in environment join must raise ValueError
            incomplete_env = {k: v for k, v in env_by_cell.items() if k != self.sample_cells[0].h3_cell_id}
            with self.assertRaises(ValueError):
                build_bengaluru_lst_feature_dataset(
                    lst_jsonl_path=jsonl_path,
                    ml_cache_dir=tmp / "ml3",
                    env_features_by_cell=incomplete_env,
                    write_cache=False,
                )

            # 3. Duplicate (scene_id, h3_cell_id) must raise ValueError
            dup_jsonl, _ = make_synthetic_env_and_jsonl(
                tmpdir=tmp / "dup",
                cells=self.sample_cells[:5],
                inject_duplicate=True,
            )
            with self.assertRaises(ValueError):
                build_bengaluru_lst_feature_dataset(
                    lst_jsonl_path=dup_jsonl,
                    ml_cache_dir=tmp / "ml4",
                    env_features_by_cell=env_by_cell,
                    write_cache=False,
                )

    def test_water_heavy_separation_and_h3_group_isolation(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            jsonl_path, env_by_cell = make_synthetic_env_and_jsonl(
                tmpdir=tmp,
                cells=self.sample_cells,
            )
            df, _ = build_bengaluru_lst_feature_dataset(
                lst_jsonl_path=jsonl_path,
                ml_cache_dir=tmp / "ml",
                env_features_by_cell=env_by_cell,
                write_cache=False,
            )
            terr, water = split_terrestrial_and_water_heavy(df)
            self.assertEqual(len(terr) + len(water), len(df))
            self.assertTrue((terr["is_terrestrial_baseline_cell"] == True).all())  # noqa: E712
            self.assertTrue((water["is_water_heavy"] == True).all())  # noqa: E712
            self.assertEqual(set(terr["h3_cell_id"]) & set(water["h3_cell_id"]), set())

            folds = assign_balanced_group_folds(terr, group_col="h3_parent_r5", n_splits=5)
            for f in range(5):
                val_cells = set(terr.loc[folds == f, "h3_cell_id"])
                train_cells = set(terr.loc[folds != f, "h3_cell_id"])
                self.assertEqual(val_cells & train_cells, set())

    def test_inductive_baseline_uses_exact_same_training_baseline_for_train_and_val(self):
        train_df = pd.DataFrame(
            {
                "scene_id": ["S1", "S1", "S1", "S2", "S2", "S2"],
                "lst_median_c": [40.0, 42.0, 44.0, 36.0, 38.0, 40.0],
            },
        )
        # Validation fold has systematically warmer cells (50..54 in S1, 46..50 in S2)
        val_df = pd.DataFrame(
            {
                "scene_id": ["S1", "S1", "S2", "S2"],
                "lst_median_c": [50.0, 54.0, 46.0, 50.0],
            },
        )
        y_train, y_val, baselines = compute_inductive_scene_targets(
            train_df,
            val_df,
            raw_lst_col="lst_median_c",
        )
        # Baselines must be strictly from train_df only: S1 -> 42.0, S2 -> 38.0
        self.assertEqual(baselines, {"S1": 42.0, "S2": 38.0})
        self.assertEqual(y_train.tolist(), [-2.0, 0.0, 2.0, -2.0, 0.0, 2.0])
        # Validation targets must use the EXACT SAME training baselines (NOT val median 52 / 48!)
        self.assertEqual(y_val.tolist(), [8.0, 12.0, 8.0, 12.0])

    def test_fold_only_ridge_imputation_never_leaks_validation_values(self):
        X_train = np.array([[1.0, 10.0], [2.0, 20.0], [3.0, np.nan], [4.0, 30.0]])
        y_train = np.array([1.0, 2.0, 3.0, 4.0])
        X_val_a = np.array([[2.5, np.nan], [3.5, 999_999.0]])
        X_val_b = np.array([[2.5, np.nan], [3.5, -999_999.0]])

        pipe = build_ridge_pipeline()
        pipe.fit(X_train, y_train)
        # Imputer statistics_ for col 1 must equal train median (20.0), unaffected by val
        self.assertAlmostEqual(float(pipe.named_steps["imputer"].statistics_[1]), 20.0, places=6)
        pred_a = pipe.predict(X_val_a)
        pred_b = pipe.predict(X_val_b)
        # First validation row (with NaN) gets identical prediction regardless of extreme values in other val rows
        self.assertAlmostEqual(float(pred_a[0]), float(pred_b[0]), places=8)

    def test_synthetic_end_to_end_training_validation_and_spatio_temporal_isolation(self):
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
            fast_cb = {"iterations": 40, "depth": 4, "learning_rate": 0.1, "random_seed": 42}
            report = run_full_stage2b_experiment(
                df,
                experiments_dir=tmp / "experiments",
                catboost_params=fast_cb,
                save_artifacts=True,
            )

            # Both Ridge and CatBoost must clearly beat Zero baseline on synthetic physical signal
            r5_agg = report["spatial_cv_r5_stored"]["aggregate_metrics"]
            self.assertLess(r5_agg["ridge"]["rmse_c"], r5_agg["zero"]["rmse_c"])
            self.assertLess(r5_agg["catboost"]["rmse_c"], r5_agg["zero"]["rmse_c"])
            self.assertGreater(r5_agg["ridge"]["r2"], 0.5)
            self.assertGreater(r5_agg["catboost"]["r2"], 0.5)

            # Inductive & combined spatio-temporal sections populated cleanly
            self.assertEqual(
                report["spatial_cv_r5_inductive"]["target_mode"],
                "inductive_training_baseline",
            )
            st_agg = report["combined_spatio_temporal_2025"]["aggregate_metrics"]
            self.assertGreater(st_agg["catboost"]["r2"], 0.4)

            # Water-heavy OOD stress test reported separately
            self.assertEqual(report["water_heavy_ood_stress_test"]["n"], 6)
            self.assertIn("catboost", report["water_heavy_ood_stress_test"]["metrics"])

            # Artifacts persisted in cache directory
            for art_path in report["artifacts"].values():
                self.assertTrue(Path(art_path).is_file())


if __name__ == "__main__":
    unittest.main()
