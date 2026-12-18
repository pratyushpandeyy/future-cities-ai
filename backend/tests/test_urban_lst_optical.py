import json
import math
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd
import rasterio
from rasterio.features import rasterize
from rasterio.transform import from_origin
from rasterio.warp import transform_geom

from app.services.urban_grid import get_urban_grid
from app.services.urban_lst import QA_PIXEL_CLOUD_BIT, QA_RADSAT_TERRAIN_OCCLUSION_BIT
from app.services.urban_lst_features import build_bengaluru_lst_feature_dataset
from app.services.urban_lst_optical import (
    OPTICAL_ML_FEATURES,
    OpticalSceneRecord,
    SR_OFFSET,
    SR_SCALE,
    aggregate_optical_scene_to_h3,
    build_expanded_optical_ml_dataset,
    compute_optical_indices_and_mask,
    harvest_bengaluru_optical_indices,
    scale_landsat_sr,
)
from tests.test_urban_lst_ml import make_synthetic_env_and_jsonl


def sr_to_dn(sr: float) -> int:
    return int(round((sr - SR_OFFSET) / SR_SCALE))


def write_synthetic_optical_scene(
    *,
    scene_dir: Path,
    scene_id: str,
    acquisition_date: str,
    cells: list,
    band_sr_values: dict[str, float],
    cloud_cell_id: str | None = None,
) -> OpticalSceneRecord:
    scene_dir.mkdir(parents=True, exist_ok=True)
    crs = "EPSG:32643"
    res = 30.0
    utm_geoms = []
    xs_all, ys_all = [], []
    for cell in cells:
        g = transform_geom("EPSG:4326", crs, {"type": "Polygon", "coordinates": [cell.polygon]})
        ring = g["coordinates"][0]
        xs_all.extend(float(p[0]) for p in ring)
        ys_all.extend(float(p[1]) for p in ring)
        utm_geoms.append((cell.h3_cell_id, g))

    west = math.floor((min(xs_all) - 300.0) / res) * res
    east = math.ceil((max(xs_all) + 300.0) / res) * res
    south = math.floor((min(ys_all) - 300.0) / res) * res
    north = math.ceil((max(ys_all) + 300.0) / res) * res
    width = int(round((east - west) / res))
    height = int(round((north - south) / res))
    transform = from_origin(west, north, res, res)

    qa_pixel = np.full((height, width), 1 << 6, dtype=np.uint16)
    qa_radsat = np.zeros((height, width), dtype=np.uint16)
    if cloud_cell_id is not None:
        cg = rasterize(
            [(g, 1) for cid, g in utm_geoms if cid == cloud_cell_id],
            out_shape=(height, width),
            transform=transform,
            fill=0,
            dtype=np.int32,
        )
        qa_pixel[cg == 1] = np.uint16(QA_PIXEL_CLOUD_BIT)

    assets: dict[str, str] = {}
    for band_key in ("blue", "green", "red", "nir", "swir1", "swir2"):
        arr = np.full((height, width), sr_to_dn(band_sr_values[band_key]), dtype=np.uint16)
        p = scene_dir / f"{scene_id}_{band_key}.tif"
        with rasterio.open(
            p, "w", driver="GTiff", height=height, width=width, count=1,
            dtype="uint16", crs=crs, transform=transform, nodata=0,
        ) as dst:
            dst.write(arr, 1)
        assets[band_key] = str(p)

    for q_key, arr in (("qa_pixel", qa_pixel), ("qa_radsat", qa_radsat)):
        p = scene_dir / f"{scene_id}_{q_key}.tif"
        with rasterio.open(
            p, "w", driver="GTiff", height=height, width=width, count=1,
            dtype="uint16", crs=crs, transform=transform,
        ) as dst:
            dst.write(arr, 1)
        assets[q_key] = str(p)

    return OpticalSceneRecord(
        scene_id=scene_id,
        acquisition_date=acquisition_date,
        platform="landsat-8",
        assets=assets,
    )


class UrbanLstOpticalTests(unittest.TestCase):
    def test_sr_scaling_formulas_ndmi_identity_and_optical_qa_masks(self):
        # Verified physical reflectance values for vegetated pixel
        b2, b3, b4, b5, b6, b7 = 0.05, 0.08, 0.06, 0.42, 0.22, 0.12
        self.assertAlmostEqual(float(scale_landsat_sr(sr_to_dn(0.42))), 0.42, places=4)

        # 6 test pixels: 0=valid, 1=fill, 2=cloud, 3=OLI Band 4 saturated (bit 3), 4=terrain occlusion (bit 11), 5=negative SR (DN<7273)
        blue = np.array([sr_to_dn(b2), 0, sr_to_dn(b2), sr_to_dn(b2), sr_to_dn(b2), 5000], dtype=np.uint16)
        green = np.full(6, sr_to_dn(b3), dtype=np.uint16)
        red = np.full(6, sr_to_dn(b4), dtype=np.uint16)
        nir = np.full(6, sr_to_dn(b5), dtype=np.uint16)
        swir1 = np.full(6, sr_to_dn(b6), dtype=np.uint16)
        swir2 = np.full(6, sr_to_dn(b7), dtype=np.uint16)
        qa_px = np.array([1 << 6, 1 << 6, QA_PIXEL_CLOUD_BIT, 1 << 6, 1 << 6, 1 << 6], dtype=np.uint16)
        qa_rad = np.array([0, 0, 0, 1 << 3, QA_RADSAT_TERRAIN_OCCLUSION_BIT, 0], dtype=np.uint16)

        valid_mask, idx, qc = compute_optical_indices_and_mask(
            blue_dn=blue, green_dn=green, red_dn=red, nir_dn=nir, swir1_dn=swir1, swir2_dn=swir2,
            qa_pixel=qa_px, qa_radsat=qa_rad,
        )
        self.assertEqual(valid_mask.tolist(), [True, False, False, False, False, False])
        self.assertEqual(qc["rejected_fill"], 1)
        self.assertEqual(qc["rejected_qa_pixel"], 1)
        self.assertEqual(qc["rejected_qa_radsat_optical_or_terrain"], 2)
        self.assertEqual(qc["rejected_sr_out_of_range"], 1)

        expected_ndvi = (b5 - b4) / (b5 + b4)
        expected_ndbi = (b6 - b5) / (b6 + b5)
        expected_mndwi = (b3 - b6) / (b3 + b6)
        expected_albedo = 0.356 * b2 + 0.130 * b4 + 0.373 * b5 + 0.085 * b6 + 0.072 * b7 - 0.0018

        self.assertAlmostEqual(float(idx["ndvi"][0]), expected_ndvi, places=3)
        self.assertAlmostEqual(float(idx["ndbi"][0]), expected_ndbi, places=3)
        self.assertAlmostEqual(float(idx["ndmi"][0]), -float(idx["ndbi"][0]), places=8)
        self.assertAlmostEqual(float(idx["mndwi"][0]), expected_mndwi, places=3)
        self.assertAlmostEqual(float(idx["albedo"][0]), expected_albedo, places=3)

    def test_h3_aggregation_resumability_and_ml_join_integrity(self):
        cells = get_urban_grid("Bengaluru", resolution=8).cells[:4]
        sr_vals = {"blue": 0.06, "green": 0.09, "red": 0.08, "nir": 0.35, "swir1": 0.25, "swir2": 0.15}

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            jsonl_path, env_by_cell = make_synthetic_env_and_jsonl(
                tmpdir=tmp / "lst",
                cells=cells,
                years=(2024,),
            )
            base_df, _ = build_bengaluru_lst_feature_dataset(
                lst_jsonl_path=jsonl_path,
                ml_cache_dir=tmp / "ml",
                env_features_by_cell=env_by_cell,
                write_cache=True,
            )

            # Build synthetic optical scenes matching the 2 scenes in base_df (cells[0] cloudy in scene 1)
            opt_scenes = []
            for idx_s, sid in enumerate(sorted(base_df["scene_id"].unique())):
                adate = str(base_df.loc[base_df["scene_id"] == sid, "acquisition_date"].iloc[0])
                opt_scenes.append(
                    write_synthetic_optical_scene(
                        scene_dir=tmp / f"opt_raw_{idx_s}",
                        scene_id=sid,
                        acquisition_date=adate,
                        cells=cells,
                        band_sr_values=sr_vals,
                        cloud_cell_id=cells[0].h3_cell_id if idx_s == 0 else None,
                    ),
                )

            opt_cache = tmp / "opt_cache"
            m1 = harvest_bengaluru_optical_indices(
                scenes=opt_scenes,
                cells=cells,
                optical_cache_dir=opt_cache,
            )
            self.assertEqual(m1["summary"]["completed_scenes"], 2)
            self.assertEqual(m1["summary"]["processed_this_run"], 2)

            # Resumability check: second call skips both cached scenes
            m2 = harvest_bengaluru_optical_indices(
                scenes=opt_scenes,
                cells=cells,
                optical_cache_dir=opt_cache,
            )
            self.assertEqual(m2["summary"]["skipped_cached_scenes"], 2)
            self.assertEqual(m2["summary"]["processed_this_run"], 0)

            # Join to untouched Stage 2B Parquet into separate Stage 3 output dir
            expanded, exp_manifest = build_expanded_optical_ml_dataset(
                base_ml_cache_dir=tmp / "ml",
                optical_cache_dir=opt_cache,
                output_dir=tmp / "ml_stage3",
                write_cache=True,
            )
            self.assertEqual(len(expanded), len(base_df))
            # Cloudy cell[0] in scene 1 must remain NaN (never 0.0!)
            self.assertEqual(exp_manifest["missing_values_by_feature"]["ndvi_median"], 1)
            for col in OPTICAL_ML_FEATURES:
                self.assertIn(col, expanded.columns)


if __name__ == "__main__":
    unittest.main()
