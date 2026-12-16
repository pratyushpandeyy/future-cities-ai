from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx
import numpy as np
import rasterio
from rasterio.features import rasterize
from rasterio.transform import from_origin
from rasterio.warp import transform_geom

from app.services.urban_grid import get_urban_grid
from app.services.urban_lst import (
    LandsatLstConfig,
    LandsatSceneRecord,
    PlanetaryComputerSasTokenManager,
    QA_PIXEL_CIRRUS_BIT,
    QA_PIXEL_CLOUD_BIT,
    QA_PIXEL_CLOUD_SHADOW_BIT,
    QA_PIXEL_DILATED_CLOUD_BIT,
    QA_PIXEL_FILL_BIT,
    QA_PIXEL_SNOW_BIT,
    QA_RADSAT_TERRAIN_OCCLUSION_BIT,
    ST_B10_OFFSET_K,
    ST_B10_SCALE,
    ST_CDIST_NODATA,
    ST_QA_NODATA,
    aggregate_scene_to_h3,
    combined_dataset_path,
    compute_pixel_quality_mask,
    discover_bengaluru_landsat_scenes,
    harvest_bengaluru_landsat_lst,
    manifest_path,
    read_windowed_scene_arrays,
    scene_meta_path,
    st_b10_dn_to_celsius,
    st_b10_dn_to_kelvin,
)
from scripts import prepare_bengaluru_landsat_lst as lst_cli


UTM_43N_CRS = "EPSG:32643"
LANDSAT_30M_RES = 30.0


def celsius_to_st_b10_dn(temp_c: float) -> int:
    temp_k = temp_c + 273.15
    return int(round((temp_k - ST_B10_OFFSET_K) / ST_B10_SCALE))


def write_synthetic_landsat_scene(
    *,
    scene_dir: Path,
    scene_id: str,
    acquisition_date: str,
    platform: str,
    cells: list,
    cell_dn_assignments: dict[str, int | list[int]],
    cell_cloud_fraction: dict[str, float] | None = None,
    extra_padding_px: int = 120,
    radsat_value: int = 0,
    st_qa_value: int = 180,
    st_cdist_value: int = 50,
) -> tuple[LandsatSceneRecord, tuple[int, int]]:
    """Create a synthetic 5-band 30m UTM Landsat C2 L2 scene on disk for offline tests."""
    scene_dir.mkdir(parents=True, exist_ok=True)
    utm_geoms = []
    min_xs, min_ys, max_xs, max_ys = [], [], [], []
    for cell in cells:
        geom = transform_geom(
            "EPSG:4326",
            UTM_43N_CRS,
            {"type": "Polygon", "coordinates": [cell.polygon]},
        )
        ring = geom["coordinates"][0]
        xs = [float(p[0]) for p in ring]
        ys = [float(p[1]) for p in ring]
        min_xs.append(min(xs))
        min_ys.append(min(ys))
        max_xs.append(max(xs))
        max_ys.append(max(ys))
        utm_geoms.append((cell.h3_cell_id, geom))

    pad_m = extra_padding_px * LANDSAT_30M_RES
    west = math.floor((min(min_xs) - pad_m) / LANDSAT_30M_RES) * LANDSAT_30M_RES
    east = math.ceil((max(max_xs) + pad_m) / LANDSAT_30M_RES) * LANDSAT_30M_RES
    south = math.floor((min(min_ys) - pad_m) / LANDSAT_30M_RES) * LANDSAT_30M_RES
    north = math.ceil((max(max_ys) + pad_m) / LANDSAT_30M_RES) * LANDSAT_30M_RES

    width = int(round((east - west) / LANDSAT_30M_RES))
    height = int(round((north - south) / LANDSAT_30M_RES))
    transform = from_origin(west, north, LANDSAT_30M_RES, LANDSAT_30M_RES)

    default_dn = celsius_to_st_b10_dn(35.0)
    st_b10 = np.full((height, width), default_dn, dtype=np.uint16)
    qa_pixel = np.full((height, width), 1 << 6, dtype=np.uint16)  # Clear land bit
    st_qa = np.full((height, width), st_qa_value, dtype=np.int16)
    st_cdist = np.full((height, width), st_cdist_value, dtype=np.int16)
    qa_radsat = np.full((height, width), radsat_value, dtype=np.uint16)

    shapes = [(geom, idx) for idx, (_cid, geom) in enumerate(utm_geoms, start=1)]
    cell_grid = rasterize(
        shapes,
        out_shape=(height, width),
        transform=transform,
        fill=0,
        all_touched=False,
        dtype=np.int32,
    )

    cloud_map = cell_cloud_fraction or {}
    for idx, (cid, _geom) in enumerate(utm_geoms, start=1):
        rr, cc = np.nonzero(cell_grid == idx)
        if rr.size == 0:
            continue
        dn_spec = cell_dn_assignments.get(cid, default_dn)
        if isinstance(dn_spec, list):
            # Repeat list values across pixels to produce exact skewness/mean/median
            tiled = np.resize(np.asarray(dn_spec, dtype=np.uint16), rr.size)
            st_b10[rr, cc] = tiled
        else:
            st_b10[rr, cc] = np.uint16(dn_spec)

        c_frac = cloud_map.get(cid, 0.0)
        if c_frac > 0.0:
            n_cloud = int(round(rr.size * c_frac))
            qa_pixel[rr[:n_cloud], cc[:n_cloud]] = np.uint16(QA_PIXEL_CLOUD_BIT)

    band_specs = [
        ("st_b10", st_b10, "uint16", 0),
        ("qa_pixel", qa_pixel, "uint16", 1),
        ("st_qa", st_qa, "int16", ST_QA_NODATA),
        ("st_cdist", st_cdist, "int16", ST_CDIST_NODATA),
        ("qa_radsat", qa_radsat, "uint16", None),
    ]
    assets: dict[str, str] = {}
    for band_key, arr, dtype_str, nodata_val in band_specs:
        tif_path = scene_dir / f"{scene_id}_{band_key}.tif"
        profile = {
            "driver": "GTiff",
            "height": height,
            "width": width,
            "count": 1,
            "dtype": dtype_str,
            "crs": UTM_43N_CRS,
            "transform": transform,
        }
        if nodata_val is not None:
            profile["nodata"] = nodata_val
        with rasterio.open(tif_path, "w", **profile) as dst:
            dst.write(arr, 1)
        assets[band_key] = str(tif_path)

    dt_str = f"{acquisition_date}T05:06:12.000000Z"
    dt = datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
    record = LandsatSceneRecord(
        scene_id=scene_id,
        acquisition_datetime=dt_str,
        acquisition_date=acquisition_date,
        year=dt.year,
        month=dt.month,
        platform=platform,
        wrs_path="144",
        wrs_row="051",
        collection_category="T1",
        scene_cloud_cover_pct=4.5,
        bbox=None,
        assets=assets,
    )
    return record, (height, width)


class UrbanLstTests(unittest.TestCase):
    def test_usgs_st_b10_scaling_and_celsius_conversion(self):
        # Official USGS formula: ST(K) = DN * 0.00341802 + 149.0; ST(C) = ST(K) - 273.15
        dn = 47_000
        expected_k = 47_000 * 0.00341802 + 149.0
        expected_c = expected_k - 273.15

        self.assertAlmostEqual(float(st_b10_dn_to_kelvin(dn)), expected_k, places=6)
        self.assertAlmostEqual(float(st_b10_dn_to_celsius(dn)), expected_c, places=6)
        self.assertAlmostEqual(float(st_b10_dn_to_celsius(dn)), 36.49694, places=5)

    def test_quality_masks_qa_pixel_st_qa_st_cdist_radsat_and_physical_range(self):
        config = LandsatLstConfig()
        valid_dn = celsius_to_st_b10_dn(38.0)

        # 16 test pixels covering every valid & invalid QC condition
        st_b10 = np.array(
            [
                valid_dn,                    # 0: valid clean QA_RADSAT == 0
                valid_dn,                    # 1: valid with OLI optical bands 1-7 saturated (bits 0-6)
                valid_dn,                    # 2: valid with Band 9 saturation bit 8 alone (irrelevant to ST_B10)
                valid_dn,                    # 3: valid with unused bit 9 alone (not dropped pixels)
                0,                           # 4: ST_B10 fill DN=0
                valid_dn,                    # 5: QA_PIXEL fill bit 0
                valid_dn,                    # 6: QA_PIXEL dilated cloud bit 1
                valid_dn,                    # 7: QA_PIXEL cirrus bit 2
                valid_dn,                    # 8: QA_PIXEL cloud bit 3
                valid_dn,                    # 9: QA_PIXEL cloud shadow bit 4
                valid_dn,                    # 10: QA_PIXEL snow bit 5
                valid_dn,                    # 11: QA_RADSAT bit 11 terrain occlusion -> REJECT
                valid_dn,                    # 12: ST_QA = 351 (3.51 K > 3.50 K)
                valid_dn,                    # 13: ST_CDIST = 19 (0.19 km < 0.20 km)
                celsius_to_st_b10_dn(2.0),   # 14: < 5.0 C physical bound
                celsius_to_st_b10_dn(75.0),  # 15: > 70.0 C physical bound
            ],
            dtype=np.uint16,
        )
        qa_pixel = np.array(
            [
                1 << 6,  # Clear
                1 << 7,  # Water (clear)
                1 << 6,  # Clear
                1 << 6,  # Clear
                1 << 6,
                QA_PIXEL_FILL_BIT,
                QA_PIXEL_DILATED_CLOUD_BIT,
                QA_PIXEL_CIRRUS_BIT,
                QA_PIXEL_CLOUD_BIT,
                QA_PIXEL_CLOUD_SHADOW_BIT,
                QA_PIXEL_SNOW_BIT,
                1 << 6,
                1 << 6,
                1 << 6,
                1 << 6,
                1 << 6,
            ],
            dtype=np.uint16,
        )
        qa_radsat = np.array(
            [
                0,                                # 0: clean QA_RADSAT == 0 -> VALID
                0b0111_1111,                      # 1: OLI bands 1-7 (bits 0-6) -> VALID
                1 << 8,                           # 2: Band 9 saturation (bit 8) -> VALID
                1 << 9,                           # 3: Unused bit 9 -> VALID
                0,
                0,
                0,
                0,
                0,
                0,
                0,
                QA_RADSAT_TERRAIN_OCCLUSION_BIT,  # 11: Terrain occlusion (bit 11) -> REJECT
                0,
                0,
                0,
                0,
            ],
            dtype=np.uint16,
        )
        st_qa = np.array(
            [350, 200, 150, 150, 100, 100, 100, 100, 100, 100, 100, 100, 351, 100, 100, 100],
            dtype=np.int16,
        )
        st_cdist = np.array(
            [20, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 19, 100, 100],
            dtype=np.int16,
        )

        valid_mask, lst_c, summary = compute_pixel_quality_mask(
            st_b10_dn=st_b10,
            qa_pixel=qa_pixel,
            st_qa=st_qa,
            st_cdist=st_cdist,
            qa_radsat=qa_radsat,
            config=config,
        )

        # Pixels 0 (clean), 1 (bits 0-6), 2 (bit 8 Band 9), and 3 (unused bit 9) all pass;
        # Pixel 11 (bit 11 terrain occlusion) and all other bad pixels are rejected.
        self.assertEqual(valid_mask.tolist(), [True, True, True, True] + [False] * 12)
        self.assertEqual(summary["valid_pixels"], 4)
        self.assertEqual(summary["rejected_fill_or_nodata"], 1)
        self.assertEqual(summary["rejected_qa_pixel_cloud_shadow_cirrus_snow"], 6)
        self.assertEqual(summary["rejected_qa_radsat_terrain_occlusion"], 1)
        self.assertEqual(summary["rejected_st_qa_exceeded"], 1)
        self.assertEqual(summary["rejected_st_cdist_too_close"], 1)
        self.assertEqual(summary["rejected_lst_out_of_physical_range"], 2)
        self.assertAlmostEqual(float(lst_c[0]), 38.0, delta=0.01)

    def test_h3_aggregation_anomalies_water_exclusion_and_windowed_read(self):
        cells = get_urban_grid("Bengaluru", resolution=8).cells[:5]
        # 5 cells:
        # - cells[0]: skewed terrestrial (median 34 C, mean > 34 C via hot outliers 46 C)
        # - cells[1]: uniform terrestrial 36 C
        # - cells[2]: uniform terrestrial 40 C
        # - cells[3]: water-heavy lake cell 26 C (excluded from terrestrial baseline!)
        # - cells[4]: terrestrial cell with 50% cloud (< 0.70 min_cell_valid_pixel_fraction -> dropped)
        # Accepted terrestrial cells: 3 out of 4 terrestrial cells = 0.75 >= 0.60 -> scene ACCEPTED.
        dn_34 = celsius_to_st_b10_dn(34.0)
        dn_46 = celsius_to_st_b10_dn(46.0)
        dn_36 = celsius_to_st_b10_dn(36.0)
        dn_40 = celsius_to_st_b10_dn(40.0)
        dn_26 = celsius_to_st_b10_dn(26.0)

        assignments = {
            cells[0].h3_cell_id: [dn_34, dn_34, dn_34, dn_46],  # median=34C, mean=37C
            cells[1].h3_cell_id: dn_36,
            cells[2].h3_cell_id: dn_40,
            cells[3].h3_cell_id: dn_26,
            cells[4].h3_cell_id: dn_36,
        }
        cloud_fractions = {
            cells[0].h3_cell_id: 0.10,  # 90% valid >= 70%
            cells[4].h3_cell_id: 0.50,  # 50% valid < 70% -> rejected
        }
        water_map = {
            cells[0].h3_cell_id: 0.02,
            cells[1].h3_cell_id: 0.00,
            cells[2].h3_cell_id: 0.05,
            cells[3].h3_cell_id: 0.65,  # > 0.20 -> water-heavy, excluded from terrestrial baseline
            cells[4].h3_cell_id: 0.01,
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            scene, full_raster_shape = write_synthetic_landsat_scene(
                scene_dir=Path(tmpdir) / "raw",
                scene_id="LC08_L2SP_144051_20230415_20230428_02_T1",
                acquisition_date="2023-04-15",
                platform="landsat-8",
                cells=cells,
                cell_dn_assignments=assignments,
                cell_cloud_fraction=cloud_fractions,
                extra_padding_px=150,
            )
            config = LandsatLstConfig(cache_dir=Path(tmpdir) / "cache")
            result = aggregate_scene_to_h3(
                scene=scene,
                cells=cells,
                config=config,
                water_fractions_by_cell=water_map,
            )

        self.assertEqual(result.status, "accepted")
        # Windowed read must be strictly smaller than the padded full raster (no full-scene read!)
        self.assertIsNotNone(result.window_shape)
        self.assertLess(result.window_shape[0], full_raster_shape[0])
        self.assertLess(result.window_shape[1], full_raster_shape[1])

        # 3 terrestrial accepted + 1 water-heavy accepted = 4 total; cells[4] dropped (< 70% valid)
        self.assertEqual(result.terrestrial_total_cell_count, 4)
        self.assertEqual(result.terrestrial_accepted_cell_count, 3)
        self.assertAlmostEqual(result.terrestrial_usable_fraction, 0.75, places=6)
        self.assertEqual(result.accepted_cell_count, 4)

        by_id = {row["h3_cell_id"]: row for row in result.records}
        self.assertNotIn(cells[4].h3_cell_id, by_id)

        # Verify skewed cell[0] has distinct mean (~37 C) and median (~34 C)
        r0 = by_id[cells[0].h3_cell_id]
        self.assertAlmostEqual(r0["lst_median_c"], 34.0, delta=0.05)
        self.assertAlmostEqual(r0["lst_mean_c"], 37.0, delta=0.15)
        self.assertGreater(r0["lst_std_c"], 4.0)
        self.assertAlmostEqual(r0["valid_pixel_fraction"], 0.90, delta=0.02)
        self.assertAlmostEqual(
            r0["approx_native_100m_footprint_count"],
            round((r0["valid_pixel_count"] * 900.0) / 10_000.0, 2),
            places=2,
        )

        # Terrestrial baselines exclude water-heavy cell[3] (26 C):
        # Terrestrial medians: [34, 36, 40] -> median baseline = 36 C
        # Terrestrial means:   [37, 36, 40] -> mean baseline   = 37 C
        self.assertAlmostEqual(result.scene_terrestrial_median_baseline_c, 36.0, delta=0.05)
        self.assertAlmostEqual(result.scene_terrestrial_mean_baseline_c, 37.0, delta=0.15)
        self.assertNotAlmostEqual(
            result.scene_terrestrial_mean_baseline_c,
            result.scene_terrestrial_median_baseline_c,
            places=1,
        )

        # Verify consistent anomaly definitions for both terrestrial and water-heavy cells
        for row in result.records:
            self.assertAlmostEqual(
                row["delta_lst_mean_c"],
                row["lst_mean_c"] - result.scene_terrestrial_mean_baseline_c,
                places=4,
            )
            self.assertAlmostEqual(
                row["delta_lst_median_c"],
                row["lst_median_c"] - result.scene_terrestrial_median_baseline_c,
                places=4,
            )
        lake_row = by_id[cells[3].h3_cell_id]
        self.assertTrue(lake_row["is_water_heavy"])
        self.assertFalse(lake_row["is_terrestrial_baseline_cell"])
        self.assertLess(lake_row["delta_lst_median_c"], -9.5)

    def test_scene_rejected_when_terrestrial_usable_fraction_below_threshold(self):
        cells = get_urban_grid("Bengaluru", resolution=8).cells[:5]
        dn_36 = celsius_to_st_b10_dn(36.0)
        # Cloud-cover 3 out of 5 terrestrial cells (only 40% usable < 60% threshold)
        cloud_map = {
            cells[0].h3_cell_id: 0.60,
            cells[1].h3_cell_id: 0.60,
            cells[2].h3_cell_id: 0.60,
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            scene, _ = write_synthetic_landsat_scene(
                scene_dir=Path(tmpdir) / "raw",
                scene_id="LC09_L2SP_144051_20240501_20240503_02_T1",
                acquisition_date="2024-05-01",
                platform="landsat-9",
                cells=cells,
                cell_dn_assignments={c.h3_cell_id: dn_36 for c in cells},
                cell_cloud_fraction=cloud_map,
            )
            config = LandsatLstConfig(cache_dir=Path(tmpdir) / "cache")
            result = aggregate_scene_to_h3(scene=scene, cells=cells, config=config)

        self.assertEqual(result.status, "rejected_low_coverage")
        self.assertAlmostEqual(result.terrestrial_usable_fraction, 0.40, places=6)
        self.assertEqual(result.records, [])
        self.assertIsNone(result.scene_terrestrial_median_baseline_c)

    def test_stac_discovery_handles_pagination_and_filters(self):
        page_calls = []

        def mock_handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content.decode("utf-8")) if request.content else {}
            page_calls.append(body)

            def make_item(sid: str, dt: str, cc: float, platform: str = "landsat-8") -> dict:
                return {
                    "id": sid,
                    "bbox": [76.5, 12.0, 78.5, 14.0],
                    "properties": {
                        "datetime": dt,
                        "platform": platform,
                        "landsat:wrs_path": "144",
                        "landsat:wrs_row": "051",
                        "landsat:collection_category": "T1",
                        "eo:cloud_cover": cc,
                    },
                    "assets": {
                        "lwir11": {"href": f"https://example.invalid/{sid}_ST_B10.TIF"},
                        "qa_pixel": {"href": f"https://example.invalid/{sid}_QA_PIXEL.TIF"},
                        "qa": {"href": f"https://example.invalid/{sid}_ST_QA.TIF"},
                        "cdist": {"href": f"https://example.invalid/{sid}_ST_CDIST.TIF"},
                        "qa_radsat": {"href": f"https://example.invalid/{sid}_QA_RADSAT.TIF"},
                    },
                    "links": [],
                }

            if "token" not in body:
                return httpx.Response(
                    200,
                    json={
                        "features": [
                            make_item("LC08_20220315", "2022-03-15T05:06:00Z", 10.0),
                            # Out-of-season monsoon (July) -> must be filtered out
                            make_item("LC08_20220715", "2022-07-15T05:06:00Z", 5.0),
                        ],
                        "links": [
                            {
                                "rel": "next",
                                "href": "https://planetarycomputer.microsoft.com/api/stac/v1/search",
                                "method": "POST",
                                "merge": True,
                                "body": {"token": "page-2-token"},
                            },
                        ],
                    },
                )

            return httpx.Response(
                200,
                json={
                    "features": [
                        make_item("LC09_20230410", "2023-04-10T05:06:00Z", 18.5, platform="landsat-9"),
                        # Exceeds max_cloud_cover (30%) -> must be filtered out
                        make_item("LC09_20230426", "2023-04-26T05:06:00Z", 42.0, platform="landsat-9"),
                    ],
                    "links": [],
                },
            )

        config = LandsatLstConfig(start_year=2021, end_year=2025, months=(3, 4, 5), max_cloud_cover=30.0)
        with httpx.Client(transport=httpx.MockTransport(mock_handler)) as client:
            scenes = discover_bengaluru_landsat_scenes(
                config,
                bbox=(77.24, 12.69, 77.91, 13.30),
                http_client=client,
            )

        self.assertEqual(len(page_calls), 2)
        self.assertEqual(page_calls[1].get("token"), "page-2-token")
        # Merged body preserves original collections filter on page 2
        self.assertEqual(page_calls[1].get("collections"), ["landsat-c2-l2"])
        self.assertEqual([s.scene_id for s in scenes], ["LC08_20220315", "LC09_20230410"])

    def test_sas_token_expiry_refresh_and_retry_on_403(self):
        current_time = [datetime(2026, 4, 1, 12, 0, 0, tzinfo=timezone.utc)]
        token_counter = [0]

        def sas_handler(request: httpx.Request) -> httpx.Response:
            token_counter[0] += 1
            expiry = current_time[0] + timedelta(minutes=30)
            return httpx.Response(
                200,
                json={
                    "token": f"sv=2021&sig=token{token_counter[0]}",
                    "msft:expiry": expiry.isoformat().replace("+00:00", "Z"),
                },
            )

        with httpx.Client(transport=httpx.MockTransport(sas_handler)) as client:
            mgr = PlanetaryComputerSasTokenManager(
                http_client=client,
                refresh_margin_seconds=300,
                now_fn=lambda: current_time[0],
            )
            url1 = mgr.sign_url("https://landsateuwest.blob.core.windows.net/c2/scene_ST_B10.TIF")
            url2 = mgr.sign_url("https://landsateuwest.blob.core.windows.net/c2/scene_QA_PIXEL.TIF")
            self.assertEqual(mgr.fetch_count, 1)
            self.assertIn("sig=token1", url1)
            self.assertIn("sig=token1", url2)

            # Advance clock into refresh margin (26 minutes elapsed, 4 min remaining < 5 min margin)
            current_time[0] += timedelta(minutes=26)
            url3 = mgr.sign_url("https://landsateuwest.blob.core.windows.net/c2/scene_ST_B10.TIF")
            self.assertEqual(mgr.fetch_count, 2)
            self.assertIn("sig=token2", url3)

            # Verify read_windowed_scene_arrays retries once with force_refresh on 403 Forbidden
            cells = get_urban_grid("Bengaluru", resolution=8).cells[:2]
            with tempfile.TemporaryDirectory() as tmpdir:
                local_scene, _ = write_synthetic_landsat_scene(
                    scene_dir=Path(tmpdir),
                    scene_id="LC08_RETRY_TEST",
                    acquisition_date="2023-03-20",
                    platform="landsat-8",
                    cells=cells,
                    cell_dn_assignments={c.h3_cell_id: celsius_to_st_b10_dn(35.0) for c in cells},
                )
                remote_scene = LandsatSceneRecord(
                    **{
                        **local_scene.to_dict(),
                        "assets": {
                            k: f"https://example.invalid/{k}.tif"
                            for k in local_scene.assets
                        },
                    },
                )

                open_attempts = {"count": 0}
                real_open = rasterio.open

                def flaky_open(path, *args, **kwargs):
                    open_attempts["count"] += 1
                    if open_attempts["count"] == 1:
                        raise rasterio.errors.RasterioIOError("HTTP response code: 403 Forbidden")
                    for key in local_scene.assets:
                        if f"/{key}.tif" in str(path):
                            return real_open(local_scene.assets[key], *args, **kwargs)
                    raise FileNotFoundError(path)

                with patch("rasterio.open", side_effect=flaky_open):
                    arrays, _, _, _, _, _ = read_windowed_scene_arrays(
                        scene=remote_scene,
                        cells=cells,
                        token_manager=mgr,
                    )

                self.assertEqual(mgr.fetch_count, 3)  # Forced refresh triggered by 403!
                self.assertIn("st_b10", arrays)

    def test_resumable_harvest_preserves_failed_diagnostics_and_respects_force(self):
        cells = get_urban_grid("Bengaluru", resolution=8).cells[:4]
        dn_36 = celsius_to_st_b10_dn(36.0)
        dn_39 = celsius_to_st_b10_dn(39.0)

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            scene1, _ = write_synthetic_landsat_scene(
                scene_dir=tmp / "raw1",
                scene_id="LC08_L2SP_144051_20220401_20220410_02_T1",
                acquisition_date="2022-04-01",
                platform="landsat-8",
                cells=cells,
                cell_dn_assignments={c.h3_cell_id: dn_36 for c in cells},
            )
            scene2_broken = LandsatSceneRecord(
                scene_id="LC09_L2SP_144051_20230401_20230410_02_T1",
                acquisition_datetime="2023-04-01T05:06:00Z",
                acquisition_date="2023-04-01",
                year=2023,
                month=4,
                platform="landsat-9",
                wrs_path="144",
                wrs_row="051",
                collection_category="T1",
                scene_cloud_cover_pct=5.0,
                bbox=None,
                assets={
                    k: str(tmp / "missing" / f"{k}.tif")
                    for k in ("st_b10", "qa_pixel", "st_qa", "st_cdist", "qa_radsat")
                },
            )
            config = LandsatLstConfig(cache_dir=tmp / "cache")

            # Run 1: scene1 succeeds, scene2 fails without corrupting scene1 or manifest
            manifest1 = harvest_bengaluru_landsat_lst(
                config,
                force=False,
                scenes=[scene1, scene2_broken],
                cells=cells,
                water_fractions_by_cell={},
            )
            self.assertEqual(manifest1["summary"]["accepted_scenes"], 1)
            self.assertEqual(manifest1["summary"]["failed_scenes"], 1)
            self.assertEqual(manifest1["summary"]["total_observations"], 4)
            failed_meta = json.loads(
                scene_meta_path(config.cache_dir, scene2_broken.scene_id).read_text(encoding="utf-8")
            )
            self.assertEqual(failed_meta["status"], "failed")
            self.assertIsNotNone(failed_meta["error"])

            # Run 2 (resumable): fix scene2; scene1 must be skipped from cache while scene2 runs
            scene2_fixed, _ = write_synthetic_landsat_scene(
                scene_dir=tmp / "raw2",
                scene_id=scene2_broken.scene_id,
                acquisition_date="2023-04-01",
                platform="landsat-9",
                cells=cells,
                cell_dn_assignments={c.h3_cell_id: dn_39 for c in cells},
            )
            manifest2 = harvest_bengaluru_landsat_lst(
                config,
                force=False,
                scenes=[scene1, scene2_fixed],
                cells=cells,
                water_fractions_by_cell={},
            )
            self.assertEqual(manifest2["summary"]["skipped_cached_scenes"], 1)
            self.assertEqual(manifest2["summary"]["processed_this_run"], 1)
            self.assertEqual(manifest2["summary"]["accepted_scenes"], 2)
            self.assertEqual(manifest2["summary"]["failed_scenes"], 0)
            self.assertEqual(manifest2["summary"]["total_observations"], 8)

            # Verify consolidated JSONL preserves individual scene observations
            lines = combined_dataset_path(config.cache_dir, 8).read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 8)
            scene_ids_in_jsonl = {json.loads(line)["scene_id"] for line in lines}
            self.assertEqual(scene_ids_in_jsonl, {scene1.scene_id, scene2_fixed.scene_id})
            self.assertTrue(manifest_path(config.cache_dir, 8).is_file())

            # Run 3 (--force): reprocesses both scenes
            manifest3 = harvest_bengaluru_landsat_lst(
                config,
                force=True,
                scenes=[scene1, scene2_fixed],
                cells=cells,
                water_fractions_by_cell={},
            )
            self.assertEqual(manifest3["summary"]["skipped_cached_scenes"], 0)
            self.assertEqual(manifest3["summary"]["processed_this_run"], 2)
            self.assertEqual(manifest3["summary"]["total_observations"], 8)

    def test_cli_dry_run_lists_scenes_without_downloading_and_requires_explicit_execute(self):
        fake_scene = LandsatSceneRecord(
            scene_id="LC08_L2SP_144051_20240410_20240418_02_T1",
            acquisition_datetime="2024-04-10T05:06:00Z",
            acquisition_date="2024-04-10",
            year=2024,
            month=4,
            platform="landsat-8",
            wrs_path="144",
            wrs_row="051",
            collection_category="T1",
            scene_cloud_cover_pct=8.2,
            bbox=None,
            assets={},
        )

        # Calling without --dry-run or --execute exits with code 2 (explicit execution required)
        self.assertEqual(lst_cli.main([]), 2)

        with tempfile.TemporaryDirectory() as tmpdir:
            cache_dir = Path(tmpdir) / "lst_cache"
            with patch(
                "scripts.prepare_bengaluru_landsat_lst.discover_bengaluru_landsat_scenes",
                return_value=[fake_scene],
            ), patch(
                "scripts.prepare_bengaluru_landsat_lst.harvest_bengaluru_landsat_lst",
            ) as mock_harvest:
                rc = lst_cli.main(
                    [
                        "--start-year",
                        "2021",
                        "--end-year",
                        "2025",
                        "--months",
                        "3,4,5",
                        "--max-cloud-cover",
                        "30",
                        "--h3-resolution",
                        "8",
                        "--cache-dir",
                        str(cache_dir),
                        "--dry-run",
                        "--json",
                    ],
                )

            self.assertEqual(rc, 0)
            mock_harvest.assert_not_called()
            self.assertFalse(cache_dir.exists())


if __name__ == "__main__":
    unittest.main()
