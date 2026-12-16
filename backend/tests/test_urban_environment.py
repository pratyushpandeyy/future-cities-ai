from collections import Counter
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import numpy as np
import rasterio
from rasterio.features import rasterize
from rasterio.transform import from_origin

from app.main import app
from app.models.schemas import (
    UrbanClimateCellFeatures,
    UrbanClimateFeatureValue,
    UrbanEnvironmentCellFeatures,
    UrbanFeatureValue,
)
from app.services.environmental_data import WORLD_COVER_CLASSES
from app.services.urban_environment import (
    LandCoverStats,
    PRIMARY_LAND_COVER_KEYS,
    WORLD_COVER_TO_PRIMARY_KEY,
    aggregate_worldcover_tile_zonal,
    build_cell_features,
    build_zonal_land_cover_stats,
    cached_urban_environment,
    get_urban_environment,
    sample_land_cover_for_cells,
)
from app.services.urban_grid import get_urban_grid
from app.services.urban_vulnerability import (
    compute_cell_biometeorology,
    compute_green_cooling_capacity_index,
    compute_heat_sensitivity_proxy_index,
    compute_living_room_simulation,
)


WORLDCOVER_PIXEL_DEG = 1.0 / 12000.0


class UrbanEnvironmentTests(unittest.TestCase):
    def setUp(self):
        cached_urban_environment.cache_clear()

    def tearDown(self):
        cached_urban_environment.cache_clear()

    def test_bengaluru_supported_with_mock_environment_features(self):
        with patched_environment_sources():
            response = get_urban_environment("Whitefield, Bengaluru", resolution=6, limit=6)

        self.assertTrue(response.supported)
        self.assertEqual(response.h3_resolution, 6)
        self.assertEqual(response.cell_count, 6)
        self.assertEqual(response.data_quality, "land_cover_sampled_population_unavailable")
        self.assertTrue(response.cell_features[0].green_cover_fraction)
        self.assertTrue(response.cell_features[0].tree_cover_fraction)

    def test_unsupported_city_returns_graceful_response(self):
        response = get_urban_environment("Paris", resolution=6, limit=5)

        self.assertFalse(response.supported)
        self.assertEqual(response.cell_features, [])
        self.assertEqual(response.data_quality, "unsupported_city")

    def test_h3_ids_match_urban_grid_cells(self):
        with patched_environment_sources():
            response = get_urban_environment("Bengaluru", resolution=6, limit=5)

        grid = get_urban_grid("Bengaluru", resolution=6)
        self.assertEqual(
            [feature.h3_cell_id for feature in response.cell_features],
            [cell.h3_cell_id for cell in grid.cells[:5]],
        )

    def test_land_cover_fractions_stay_in_unit_range(self):
        with patched_environment_sources():
            response = get_urban_environment("Koramangala", resolution=6, limit=6)

        for feature in response.cell_features:
            values = [
                feature.tree_cover_fraction.value,
                feature.built_up_fraction.value,
                feature.cropland_fraction.value,
                feature.grassland_fraction.value,
                feature.bare_land_fraction.value,
                feature.water_fraction.value,
                feature.other_land_cover_fraction.value,
                feature.shrubland_fraction.value,
                feature.green_cover_fraction.value,
                feature.land_cover_entropy.value,
                feature.imperviousness_proxy.value,
                feature.green_buffer_score.value,
                feature.urban_heat_retention_proxy.value,
            ]
            self.assertTrue(all(0 <= value <= 1 for value in values if isinstance(value, float | int)))
            primary_sum = (
                feature.tree_cover_fraction.value
                + feature.built_up_fraction.value
                + feature.cropland_fraction.value
                + feature.grassland_fraction.value
                + feature.bare_land_fraction.value
                + feature.water_fraction.value
                + feature.other_land_cover_fraction.value
            )
            self.assertAlmostEqual(primary_sum, 1.0, places=5)

    def test_population_is_marked_unavailable_not_fabricated(self):
        with patched_environment_sources():
            response = get_urban_environment("Bengaluru", resolution=6, limit=4)

        for feature in response.cell_features:
            self.assertIsNone(feature.population_density_per_km2.value)
            self.assertTrue(feature.population_density_per_km2.unavailable)
            self.assertTrue(feature.population_density_per_km2.fallback)
            self.assertIsNone(feature.estimated_population.value)

    def test_feature_provenance_is_returned(self):
        with patched_environment_sources():
            response = get_urban_environment("Bengaluru", resolution=6, limit=4)

        feature = response.cell_features[0].tree_cover_fraction
        self.assertEqual(feature.provider, "esa_worldcover_2021")
        self.assertEqual(feature.publisher, "European Space Agency (ESA)")
        self.assertEqual(feature.dataset, "ESA WorldCover 2021 v200")
        self.assertEqual(feature.reference_year, 2021)
        self.assertEqual(feature.native_spatial_resolution, "10m")
        self.assertEqual(feature.sampling_method, "h3_polygon_zonal_pixel_aggregation")
        self.assertEqual(feature.aggregation_method, "h3_polygon_zonal_pixel_histogram")
        self.assertFalse(feature.fallback)
        self.assertFalse(feature.unavailable)

    def test_worldcover_sampler_is_batched_by_tile_not_called_per_cell(self):
        grid = get_urban_grid("Bengaluru", resolution=8)
        cells = grid.cells[:12]

        with tempfile.TemporaryDirectory() as tmpdir:
            tif_path = Path(tmpdir) / "batched_worldcover.tif"
            write_synthetic_worldcover_for_cells(
                tif_path=tif_path,
                cells=cells,
                pixel_deg=WORLDCOVER_PIXEL_DEG * 2.0,
            )

            real_open = rasterio.open
            with patch(
                "app.services.urban_environment.resolve_worldcover_source",
                return_value=str(tif_path),
            ), patch(
                "rasterio.open",
                wraps=real_open,
            ) as mocked_open:
                stats, warnings = sample_land_cover_for_cells(cells)

        self.assertEqual(warnings, [])
        self.assertEqual(mocked_open.call_count, 1)
        self.assertEqual(set(stats), {cell.h3_cell_id for cell in cells})
        self.assertTrue(all(not item.unavailable for item in stats.values()))

    def test_identical_requests_are_deterministic(self):
        with patched_environment_sources():
            first = get_urban_environment("Bengaluru", resolution=6, limit=6)
            second = get_urban_environment("Bengaluru", resolution=6, limit=6)

        first_values = [
            (
                cell.h3_cell_id,
                cell.tree_cover_fraction.value,
                cell.green_cover_fraction.value,
                cell.built_up_fraction.value,
                cell.urban_heat_retention_proxy.value,
            )
            for cell in first.cell_features
        ]
        second_values = [
            (
                cell.h3_cell_id,
                cell.tree_cover_fraction.value,
                cell.green_cover_fraction.value,
                cell.built_up_fraction.value,
                cell.urban_heat_retention_proxy.value,
            )
            for cell in second.cell_features
        ]
        self.assertEqual(first_values, second_values)

    def test_api_endpoint_returns_environment_response(self):
        with patched_environment_sources():
            client = TestClient(app)
            response = client.get(
                "/api/urban-environment",
                params={"location": "Whitefield", "h3_resolution": 6, "limit": 5},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["supported"])
        self.assertEqual(payload["cell_count"], 5)
        first_cell = payload["cell_features"][0]
        self.assertIn("green_cover_fraction", first_cell)
        self.assertIn("tree_cover_fraction", first_cell)
        self.assertIn("cropland_fraction", first_cell)
        self.assertIn("grassland_fraction", first_cell)
        self.assertIn("other_land_cover_fraction", first_cell)
        self.assertIn("shrubland_fraction", first_cell)
        self.assertIn("worldcover_class_fractions", first_cell)

    def test_exact_zonal_pixel_fractions_and_primary_partition_sum_to_one(self):
        cell = get_urban_grid("Bengaluru", resolution=8).cells[40]
        lons = [float(pt[0]) for pt in cell.polygon]
        lats = [float(pt[1]) for pt in cell.polygon]
        margin = 0.002
        min_lon, max_lon = min(lons) - margin, max(lons) + margin
        min_lat, max_lat = min(lats) - margin, max(lats) + margin
        width = math.ceil((max_lon - min_lon) / WORLDCOVER_PIXEL_DEG)
        height = math.ceil((max_lat - min_lat) / WORLDCOVER_PIXEL_DEG)
        transform = from_origin(min_lon, max_lat, WORLDCOVER_PIXEL_DEG, WORLDCOVER_PIXEL_DEG)

        geom = {"type": "Polygon", "coordinates": [cell.polygon]}
        inside = (
            rasterize(
                [(geom, 1)],
                out_shape=(height, width),
                transform=transform,
                fill=0,
                all_touched=False,
                dtype=np.int32,
            )
            == 1
        )
        # Independently check interior pixel count via pure-Python point-in-polygon at pixel centers
        analytic_inside_count = count_pixel_centers_in_polygon(
            polygon=cell.polygon,
            transform=transform,
            height=height,
            width=width,
        )
        total_inside = int(np.sum(inside))
        self.assertGreater(total_inside, 8000)
        self.assertLessEqual(abs(total_inside - analytic_inside_count), 4)

        rows_idx, cols_idx = np.nonzero(inside)
        # Assign exact pixel counts across 8 ESA classes inside the H3 polygon
        prescribed = [
            (10, 1800),  # tree_cover
            (50, 2300),  # built_up
            (40, 1400),  # cropland
            (30, 1100),  # grassland
            (60, 500),   # bare_sparse_vegetation
            (80, 650),   # permanent_water
            (20, 750),   # shrubland -> other_land_cover
        ]
        assigned_so_far = sum(cnt for _, cnt in prescribed)
        remainder_wetland = total_inside - assigned_so_far
        self.assertGreater(remainder_wetland, 0)
        prescribed.append((90, remainder_wetland))  # herbaceous_wetland -> other_land_cover

        raster_arr = np.full((height, width), 50, dtype=np.uint8)
        cursor = 0
        for code, count in prescribed:
            sl_r = rows_idx[cursor : cursor + count]
            sl_c = cols_idx[cursor : cursor + count]
            raster_arr[sl_r, sl_c] = np.uint8(code)
            cursor += count

        with tempfile.TemporaryDirectory() as tmpdir:
            tif_path = Path(tmpdir) / "exact_zonal.tif"
            with rasterio.open(
                tif_path,
                "w",
                driver="GTiff",
                height=height,
                width=width,
                count=1,
                dtype="uint8",
                crs="EPSG:4326",
                transform=transform,
                nodata=0,
            ) as dst:
                dst.write(raster_arr, 1)

            with patch(
                "app.services.urban_environment.resolve_worldcover_source",
                return_value=str(tif_path),
            ):
                stats_by_cell, warnings = sample_land_cover_for_cells([cell])

        self.assertEqual(warnings, [])
        stats = stats_by_cell[cell.h3_cell_id]
        feat = build_cell_features(cell=cell, land_cover=stats, elevation=None, population={})

        self.assertEqual(feat.land_cover_total_pixel_count, total_inside)
        self.assertEqual(feat.land_cover_valid_pixel_count, total_inside)
        self.assertAlmostEqual(feat.land_cover_valid_pixel_fraction, 1.0, places=6)

        self.assertAlmostEqual(feat.tree_cover_fraction.value, 1800 / total_inside, places=5)
        self.assertAlmostEqual(feat.built_up_fraction.value, 2300 / total_inside, places=5)
        self.assertAlmostEqual(feat.cropland_fraction.value, 1400 / total_inside, places=5)
        self.assertAlmostEqual(feat.grassland_fraction.value, 1100 / total_inside, places=5)
        self.assertAlmostEqual(feat.bare_land_fraction.value, 500 / total_inside, places=5)
        self.assertAlmostEqual(feat.water_fraction.value, 650 / total_inside, places=5)
        self.assertAlmostEqual(
            feat.other_land_cover_fraction.value,
            (750 + remainder_wetland) / total_inside,
            places=5,
        )
        self.assertAlmostEqual(feat.shrubland_fraction.value, 750 / total_inside, places=5)
        expected_green = (1800 + 1400 + 1100 + 750 + remainder_wetland) / total_inside
        self.assertAlmostEqual(feat.green_cover_fraction.value, expected_green, places=5)

        primary_sum = (
            feat.tree_cover_fraction.value
            + feat.built_up_fraction.value
            + feat.cropland_fraction.value
            + feat.grassland_fraction.value
            + feat.bare_land_fraction.value
            + feat.water_fraction.value
            + feat.other_land_cover_fraction.value
        )
        self.assertAlmostEqual(primary_sum, 1.0, places=6)
        self.assertAlmostEqual(sum(feat.worldcover_class_fractions.values()), 1.0, places=6)
        self.assertEqual(feat.dominant_land_cover.value, "built_up")

    def test_worldcover_class_mapping_and_prime_rounding_normalization(self):
        # Verify all 11 official ESA WorldCover 2021 v200 classes map cleanly without "unknown"
        expected_mapping = {
            10: "tree_cover",
            20: "other_land_cover",
            30: "grassland",
            40: "cropland",
            50: "built_up",
            60: "bare_land",
            70: "other_land_cover",
            80: "water",
            90: "other_land_cover",
            95: "other_land_cover",
            100: "other_land_cover",
        }
        self.assertEqual(WORLD_COVER_TO_PRIMARY_KEY, expected_mapping)
        self.assertNotIn("unknown", WORLD_COVER_CLASSES.values())
        self.assertNotIn("unknown", PRIMARY_LAND_COVER_KEYS)

        # Prime valid pixel count (97) across all 11 ESA classes tests exact sum-to-1.0 residual normalization
        prime_counts = Counter(
            {
                10: 17,
                20: 5,
                30: 11,
                40: 13,
                50: 19,
                60: 7,
                70: 2,
                80: 14,
                90: 4,
                95: 3,
                100: 2,
            },
        )
        self.assertEqual(sum(prime_counts.values()), 97)
        stats = build_zonal_land_cover_stats(
            code_counts=prime_counts,
            total_pixel_count=97,
            source="synthetic-prime.tif",
        )
        self.assertFalse(stats.unavailable)
        primary_sum = sum(stats.fractions[k] for k in PRIMARY_LAND_COVER_KEYS)
        self.assertAlmostEqual(primary_sum, 1.0, places=6)
        self.assertAlmostEqual(sum(stats.class_fractions.values()), 1.0, places=6)
        self.assertEqual(set(stats.class_fractions.keys()), set(WORLD_COVER_CLASSES.values()))

    def test_tree_cover_is_distinct_from_cropland_and_grassland_with_legacy_green_preserved(self):
        cell = get_urban_grid("Bengaluru", resolution=8).cells[15]
        # 60% cropland (40), 40% grassland (30), 0% tree cover (10)
        stats = build_zonal_land_cover_stats(
            code_counts=Counter({40: 600, 30: 400}),
            total_pixel_count=1000,
            source="cropland-grassland.tif",
        )
        feat = build_cell_features(cell=cell, land_cover=stats, elevation=None, population={})

        self.assertEqual(feat.tree_cover_fraction.value, 0.0)
        self.assertEqual(feat.cropland_fraction.value, 0.6)
        self.assertEqual(feat.grassland_fraction.value, 0.4)
        # Backward-compatible green_cover_fraction still reflects total vegetated cover (1.0)
        self.assertEqual(feat.green_cover_fraction.value, 1.0)
        # Canopy-weighted green_buffer_score must be much lower than 1.0 when tree_cover == 0
        self.assertAlmostEqual(feat.green_buffer_score.value, 0.30 * 0.4 + 0.15 * 0.6, places=4)
        self.assertLess(feat.green_buffer_score.value, 0.30)

    def test_shrubland_is_separately_represented_and_never_called_unknown(self):
        cell = get_urban_grid("Bengaluru", resolution=8).cells[22]
        # 55% shrubland (20), 25% tree cover (10), 20% built-up (50)
        stats = build_zonal_land_cover_stats(
            code_counts=Counter({20: 550, 10: 250, 50: 200}),
            total_pixel_count=1000,
            source="shrubland.tif",
        )
        feat = build_cell_features(cell=cell, land_cover=stats, elevation=None, population={})

        self.assertEqual(feat.shrubland_fraction.value, 0.55)
        self.assertEqual(feat.other_land_cover_fraction.value, 0.55)
        self.assertEqual(feat.tree_cover_fraction.value, 0.25)
        self.assertEqual(feat.built_up_fraction.value, 0.20)
        self.assertEqual(feat.dominant_land_cover.value, "shrubland")
        self.assertIn("shrubland", feat.worldcover_class_fractions)
        self.assertEqual(feat.worldcover_class_fractions["shrubland"], 0.55)
        for key in feat.worldcover_class_fractions:
            self.assertNotIn("unknown", key.lower())

    def test_partial_nodata_and_raster_edge_coverage_normalize_strictly_over_valid_pixels(self):
        cell = get_urban_grid("Bengaluru", resolution=8).cells[55]
        lons = [float(pt[0]) for pt in cell.polygon]
        lats = [float(pt[1]) for pt in cell.polygon]
        min_lon, max_lon = min(lons), max(lons)
        min_lat, max_lat = min(lats), max(lats)

        # Truncate the eastern ~28% of the H3 polygon so part of the cell lies outside GeoTIFF bounds,
        # and also set a strip of interior pixels to nodata (0).
        clipped_max_lon = min_lon + 0.78 * (max_lon - min_lon)
        margin = 0.001
        width = math.ceil(((clipped_max_lon) - (min_lon - margin)) / WORLDCOVER_PIXEL_DEG)
        height = math.ceil(((max_lat + margin) - (min_lat - margin)) / WORLDCOVER_PIXEL_DEG)
        transform = from_origin(min_lon - margin, max_lat + margin, WORLDCOVER_PIXEL_DEG, WORLDCOVER_PIXEL_DEG)

        raster_arr = np.full((height, width), 10, dtype=np.uint8)  # tree_cover
        raster_arr[height // 2 :, :] = 50  # lower half built_up
        raster_arr[: height // 10, :] = 0  # top 10% nodata=0

        with tempfile.TemporaryDirectory() as tmpdir:
            tif_path = Path(tmpdir) / "partial_edge_nodata.tif"
            with rasterio.open(
                tif_path,
                "w",
                driver="GTiff",
                height=height,
                width=width,
                count=1,
                dtype="uint8",
                crs="EPSG:4326",
                transform=transform,
                nodata=0,
            ) as dst:
                dst.write(raster_arr, 1)

            with patch(
                "app.services.urban_environment.resolve_worldcover_source",
                return_value=str(tif_path),
            ):
                stats_by_cell, warnings = sample_land_cover_for_cells([cell])

        stats = stats_by_cell[cell.h3_cell_id]
        feat = build_cell_features(cell=cell, land_cover=stats, elevation=None, population={})

        self.assertFalse(feat.tree_cover_fraction.unavailable)
        self.assertGreater(feat.land_cover_total_pixel_count, feat.land_cover_valid_pixel_count)
        self.assertGreaterEqual(feat.land_cover_valid_pixel_fraction, 0.50)
        self.assertLess(feat.land_cover_valid_pixel_fraction, 0.90)
        self.assertTrue(any("partial WorldCover pixel coverage" in w for w in warnings))

        # Nodata and out-of-bounds pixels must NOT leak into other_land_cover_fraction
        self.assertEqual(feat.other_land_cover_fraction.value, 0.0)
        self.assertAlmostEqual(
            feat.tree_cover_fraction.value + feat.built_up_fraction.value,
            1.0,
            places=6,
        )

    def test_insufficient_valid_coverage_marks_land_cover_unavailable_not_zero(self):
        cell = get_urban_grid("Bengaluru", resolution=8).cells[60]
        lons = [float(pt[0]) for pt in cell.polygon]
        lats = [float(pt[1]) for pt in cell.polygon]
        margin = 0.001
        min_lon, max_lon = min(lons) - margin, max(lons) + margin
        min_lat, max_lat = min(lats) - margin, max(lats) + margin
        width = math.ceil((max_lon - min_lon) / WORLDCOVER_PIXEL_DEG)
        height = math.ceil((max_lat - min_lat) / WORLDCOVER_PIXEL_DEG)
        transform = from_origin(min_lon, max_lat, WORLDCOVER_PIXEL_DEG, WORLDCOVER_PIXEL_DEG)

        # 80% nodata (0), only top 20% valid built-up (50) -> below 50% minimum valid threshold
        raster_arr = np.zeros((height, width), dtype=np.uint8)
        raster_arr[: height // 5, :] = 50

        with tempfile.TemporaryDirectory() as tmpdir:
            tif_path = Path(tmpdir) / "mostly_nodata.tif"
            with rasterio.open(
                tif_path,
                "w",
                driver="GTiff",
                height=height,
                width=width,
                count=1,
                dtype="uint8",
                crs="EPSG:4326",
                transform=transform,
                nodata=0,
            ) as dst:
                dst.write(raster_arr, 1)

            with patch(
                "app.services.urban_environment.resolve_worldcover_source",
                return_value=str(tif_path),
            ):
                stats_by_cell, warnings = sample_land_cover_for_cells([cell])

        stats = stats_by_cell[cell.h3_cell_id]
        feat = build_cell_features(cell=cell, land_cover=stats, elevation=None, population={})

        self.assertTrue(stats.unavailable)
        self.assertLess(feat.land_cover_valid_pixel_fraction, 0.50)
        self.assertTrue(any("marked unavailable" in w for w in warnings))
        for field_val in [
            feat.tree_cover_fraction,
            feat.built_up_fraction,
            feat.cropland_fraction,
            feat.grassland_fraction,
            feat.bare_land_fraction,
            feat.water_fraction,
            feat.other_land_cover_fraction,
            feat.shrubland_fraction,
            feat.green_cover_fraction,
            feat.dominant_land_cover,
            feat.land_cover_entropy,
        ]:
            self.assertTrue(field_val.unavailable)
            self.assertIsNone(field_val.value)
        self.assertIsNone(feat.worldcover_class_fractions)

    def test_strip_windowed_aggregation_matches_full_window_and_opens_raster_once(self):
        cells = get_urban_grid("Bengaluru", resolution=8).cells[100:116]
        with tempfile.TemporaryDirectory() as tmpdir:
            tif_path = Path(tmpdir) / "strip_consistency.tif"
            write_synthetic_worldcover_for_cells(
                tif_path=tif_path,
                cells=cells,
                pixel_deg=WORLDCOVER_PIXEL_DEG,
            )

            counts_small_strips, totals_small_strips, w1 = aggregate_worldcover_tile_zonal(
                source=str(tif_path),
                cells=cells,
                count_total_for_ids={c.h3_cell_id for c in cells},
                strip_height_px=64,
            )
            counts_single_window, totals_single_window, w2 = aggregate_worldcover_tile_zonal(
                source=str(tif_path),
                cells=cells,
                count_total_for_ids={c.h3_cell_id for c in cells},
                strip_height_px=4096,
            )

        self.assertEqual(w1, [])
        self.assertEqual(w2, [])
        self.assertEqual(totals_small_strips, totals_single_window)
        self.assertEqual(counts_small_strips, counts_single_window)

    def test_biometeorology_and_cooling_distinguish_tree_canopy_from_cropland_with_legacy_fallback(self):
        cell = get_urban_grid("Bengaluru", resolution=8).cells[0]
        climate = UrbanClimateCellFeatures(
            h3_cell_id=cell.h3_cell_id,
            centroid_latitude=cell.centroid_latitude,
            centroid_longitude=cell.centroid_longitude,
            future_tmax_c=make_climate_val(37.0, cell.resolution, "tmax"),
            future_tmin_c=make_climate_val(24.0, cell.resolution, "tmin"),
        )

        # Both cells have identical built_up (0.20), water (0.05), and legacy green_cover_fraction (0.75),
        # but Cell A is 75% tree canopy (10) while Cell B is 75% cropland (40) with 0% tree canopy.
        canopy_stats = build_zonal_land_cover_stats(
            code_counts=Counter({10: 750, 50: 200, 80: 50}),
            total_pixel_count=1000,
            source="canopy.tif",
        )
        cropland_stats = build_zonal_land_cover_stats(
            code_counts=Counter({40: 750, 50: 200, 80: 50}),
            total_pixel_count=1000,
            source="cropland.tif",
        )
        env_canopy = build_cell_features(cell=cell, land_cover=canopy_stats, elevation=None, population={})
        env_cropland = build_cell_features(cell=cell, land_cover=cropland_stats, elevation=None, population={})

        self.assertEqual(env_canopy.green_cover_fraction.value, 0.75)
        self.assertEqual(env_cropland.green_cover_fraction.value, 0.75)
        self.assertEqual(env_canopy.tree_cover_fraction.value, 0.75)
        self.assertEqual(env_cropland.tree_cover_fraction.value, 0.0)

        biomet_canopy = compute_cell_biometeorology(climate, env_canopy, season="summer")
        biomet_cropland = compute_cell_biometeorology(climate, env_cropland, season="summer")

        self.assertLess(
            biomet_canopy.effective_mean_radiant_temperature_c,
            biomet_cropland.effective_mean_radiant_temperature_c,
        )
        self.assertLess(
            biomet_canopy.utci_cell_effective_c,
            biomet_cropland.utci_cell_effective_c,
        )
        self.assertLess(
            biomet_canopy.nocturnal_uhi_increment_c,
            biomet_cropland.nocturnal_uhi_increment_c,
        )

        living_canopy = compute_living_room_simulation(biomet_canopy, env_canopy)
        living_cropland = compute_living_room_simulation(biomet_cropland, env_cropland)
        self.assertLess(
            living_canopy.archetypes["top_floor_uninsulated_rcc"].peak_indoor_operative_temp_c,
            living_cropland.archetypes["top_floor_uninsulated_rcc"].peak_indoor_operative_temp_c,
        )

        cool_canopy = compute_green_cooling_capacity_index(env_canopy, None)
        cool_cropland = compute_green_cooling_capacity_index(env_cropland, None)
        self.assertGreater(cool_canopy.score, cool_cropland.score)

        sens_canopy = compute_heat_sensitivity_proxy_index(env_canopy)
        sens_cropland = compute_heat_sensitivity_proxy_index(env_cropland)
        self.assertLess(sens_canopy.score, sens_cropland.score)

        # Legacy UrbanEnvironmentCellFeatures without tree_cover_fraction must fall back to green_cover_fraction
        legacy_env = UrbanEnvironmentCellFeatures(
            h3_cell_id=cell.h3_cell_id,
            centroid_latitude=cell.centroid_latitude,
            centroid_longitude=cell.centroid_longitude,
            built_up_fraction=env_canopy.built_up_fraction,
            bare_land_fraction=env_canopy.bare_land_fraction,
            water_fraction=env_canopy.water_fraction,
            green_cover_fraction=env_canopy.green_cover_fraction,
        )
        biomet_legacy = compute_cell_biometeorology(climate, legacy_env, season="summer")
        self.assertEqual(biomet_legacy.utci_cell_effective_c, biomet_canopy.utci_cell_effective_c)


def patched_environment_sources():
    return patch.multiple(
        "app.services.urban_environment",
        sample_land_cover_for_cells=lambda cells: (
            {cell.h3_cell_id: fake_land_cover_stats(cell.h3_cell_id) for cell in cells},
            [],
        ),
        sample_elevation_for_cells=lambda cells: ({}, ["mock elevation unavailable"]),
        sample_worldpop_population_cells=lambda cells: (
            {},
            ["mock population unavailable"],
            None,
        ),
    )


def fake_land_cover_stats(cell_id: str) -> LandCoverStats:
    variant = sum(ord(character) for character in cell_id) % 3
    if variant == 0:
        counts = Counter({10: 220, 40: 120, 20: 80, 50: 430, 60: 150})
    elif variant == 1:
        counts = Counter({10: 500, 30: 150, 50: 250, 80: 50, 60: 50})
    else:
        counts = Counter({10: 140, 40: 100, 30: 80, 50: 580, 60: 100})

    return build_zonal_land_cover_stats(
        code_counts=counts,
        total_pixel_count=1000,
        source="mock-worldcover.tif",
    )


def write_synthetic_worldcover_for_cells(
    *,
    tif_path: Path,
    cells: list,
    pixel_deg: float,
) -> None:
    all_lons = [float(pt[0]) for cell in cells for pt in cell.polygon]
    all_lats = [float(pt[1]) for cell in cells for pt in cell.polygon]
    margin = 0.002
    min_lon, max_lon = min(all_lons) - margin, max(all_lons) + margin
    min_lat, max_lat = min(all_lats) - margin, max(all_lats) + margin
    width = max(16, math.ceil((max_lon - min_lon) / pixel_deg))
    height = max(16, math.ceil((max_lat - min_lat) / pixel_deg))
    transform = from_origin(min_lon, max_lat, pixel_deg, pixel_deg)

    palette = np.array([10, 20, 30, 40, 50, 60, 80], dtype=np.uint8)
    rr, cc = np.indices((height, width))
    band = palette[((rr // 7) + (cc // 9)) % len(palette)]

    with rasterio.open(
        tif_path,
        "w",
        driver="GTiff",
        height=height,
        width=width,
        count=1,
        dtype="uint8",
        crs="EPSG:4326",
        transform=transform,
        nodata=0,
    ) as dst:
        dst.write(band, 1)


def count_pixel_centers_in_polygon(
    *,
    polygon: list,
    transform,
    height: int,
    width: int,
) -> int:
    ring = [(float(pt[0]), float(pt[1])) for pt in polygon]
    if ring[0] != ring[-1]:
        ring.append(ring[0])

    inside_count = 0
    x0 = float(transform.c)
    dx = float(transform.a)
    y0 = float(transform.f)
    dy = float(transform.e)
    for r in range(height):
        py = y0 + (r + 0.5) * dy
        for c in range(width):
            px = x0 + (c + 0.5) * dx
            if point_in_ring(px, py, ring):
                inside_count += 1
    return inside_count


def point_in_ring(x: float, y: float, ring: list[tuple[float, float]]) -> bool:
    inside = False
    for idx in range(len(ring) - 1):
        x1, y1 = ring[idx]
        x2, y2 = ring[idx + 1]
        if (y1 > y) != (y2 > y):
            x_intersect = (x2 - x1) * (y - y1) / (y2 - y1) + x1
            if x < x_intersect:
                inside = not inside
    return inside


def make_climate_val(value: float, h3_resolution: int, variable: str) -> UrbanClimateFeatureValue:
    return UrbanClimateFeatureValue(
        value=value,
        unit="C",
        provider="worldclim",
        dataset="WorldClim v2.1 CMIP6 future climate",
        variable=variable,
        scenario="ssp245",
        model="MPI-ESM1-2-HR",
        requested_year=2050,
        resolved_climate_period="2041-2060",
        climatological_period="2041-2060",
        month=5,
        native_spatial_resolution="2.5 arc-minutes",
        h3_resolution=h3_resolution,
        retrieval_mode="local_geotiff_bulk_sample",
        sampling_method="bulk_h3_centroid_sample",
        confidence="high",
        fallback=False,
        unavailable=False,
    )


if __name__ == "__main__":
    unittest.main()
