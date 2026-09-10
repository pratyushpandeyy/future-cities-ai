import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.services.population_data import (
    WORLDPOP_REFERENCE_YEAR,
    find_worldpop_bengaluru_raster,
    sample_worldpop_population_cells,
)
from app.services.urban_environment import cached_urban_environment, get_urban_environment
from app.services.urban_grid import get_urban_grid


class PopulationDataTests(unittest.TestCase):
    def setUp(self):
        cached_urban_environment.cache_clear()

    def tearDown(self):
        cached_urban_environment.cache_clear()

    def test_worldpop_source_detects_configured_raster(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "worldpop_ind_ppp_2020_bengaluru.tif"
            path.write_bytes(b"not-a-real-tif-for-discovery")

            with patch.dict(os.environ, {"WORLDPOP_BENGALURU_RASTER_PATH": str(path)}):
                source = find_worldpop_bengaluru_raster()

        self.assertIsNotNone(source)
        self.assertEqual(source.provider, "worldpop")
        self.assertEqual(source.reference_year, WORLDPOP_REFERENCE_YEAR)
        self.assertEqual(source.value_semantics, "population_count_per_pixel")

    def test_population_aggregation_with_tiny_fixture_raster(self):
        rasterio, numpy = require_rasterio_numpy(self)
        grid = get_urban_grid("Bengaluru", resolution=6)
        cells = grid.cells[:5]

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "worldpop_ind_ppp_2020_bengaluru.tif"
            write_population_fixture(rasterio, numpy, path, cells)

            with patch.dict(os.environ, {"WORLDPOP_BENGALURU_RASTER_PATH": str(path)}):
                estimates, warnings, source = sample_worldpop_population_cells(cells)

        self.assertEqual(warnings, [])
        self.assertIsNotNone(source)
        self.assertEqual(set(estimates), {cell.h3_cell_id for cell in cells})
        for estimate in estimates.values():
            self.assertGreaterEqual(estimate.estimated_population, 0)
            self.assertGreaterEqual(estimate.population_density_per_km2, 0)
            self.assertEqual(
                estimate.aggregation_method,
                "zonal_sum_population_count_pixels_all_touched",
            )
            self.assertEqual(estimate.source.reference_year, 2020)

    def test_urban_environment_exposes_real_population_provenance(self):
        rasterio, numpy = require_rasterio_numpy(self)
        grid = get_urban_grid("Bengaluru", resolution=6)
        cells = grid.cells[:4]

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "worldpop_ind_ppp_2020_bengaluru.tif"
            write_population_fixture(rasterio, numpy, path, cells)

            with patch.dict(os.environ, {"WORLDPOP_BENGALURU_RASTER_PATH": str(path)}):
                with patch.multiple(
                    "app.services.urban_environment",
                    sample_land_cover_for_cells=lambda selected_cells: ({}, []),
                    sample_elevation_for_cells=lambda selected_cells: ({}, []),
                ):
                    response = get_urban_environment("Whitefield", resolution=6, limit=4)

        self.assertTrue(response.supported)
        self.assertEqual(response.population_source_summary["provider"], "worldpop")
        self.assertEqual(response.population_source_summary["reference_year"], 2020)
        self.assertEqual(response.cell_features[0].population_density_per_km2.provider, "worldpop")
        self.assertEqual(response.cell_features[0].population_density_per_km2.reference_year, 2020)
        self.assertFalse(response.cell_features[0].population_density_per_km2.unavailable)
        self.assertEqual(
            response.cell_features[0].population_density_per_km2.aggregation_method,
            "zonal_sum_population_count_pixels_all_touched",
        )

    def test_unavailable_population_remains_honest(self):
        with patch.dict(os.environ, {"WORLDPOP_BENGALURU_RASTER_PATH": ""}, clear=False):
            with patch("app.services.population_data.find_worldpop_bengaluru_raster", return_value=None):
                estimates, warnings, source = sample_worldpop_population_cells([])

        self.assertEqual(estimates, {})
        self.assertIsNone(source)
        self.assertIn("unavailable", warnings[0])

    def test_population_raster_is_opened_once_for_many_cells(self):
        rasterio, numpy = require_rasterio_numpy(self)
        grid = get_urban_grid("Bengaluru", resolution=6)
        cells = grid.cells[:12]

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "worldpop_ind_ppp_2020_bengaluru.tif"
            write_population_fixture(rasterio, numpy, path, cells)

            with patch.dict(os.environ, {"WORLDPOP_BENGALURU_RASTER_PATH": str(path)}):
                with patch("rasterio.open", wraps=rasterio.open) as raster_open:
                    estimates, warnings, _source = sample_worldpop_population_cells(cells)

        self.assertEqual(warnings, [])
        self.assertEqual(len(estimates), len(cells))
        self.assertEqual(raster_open.call_count, 1)


def require_rasterio_numpy(test_case):
    try:
        import numpy
        import rasterio
    except ImportError:
        test_case.skipTest("rasterio and numpy are required for population raster tests")

    return rasterio, numpy


def write_population_fixture(rasterio, numpy, path: Path, cells) -> None:
    from rasterio.transform import from_bounds

    west = min(point[0] for cell in cells for point in cell.polygon) - 0.01
    south = min(point[1] for cell in cells for point in cell.polygon) - 0.01
    east = max(point[0] for cell in cells for point in cell.polygon) + 0.01
    north = max(point[1] for cell in cells for point in cell.polygon) + 0.01
    width = 80
    height = 80
    data = numpy.full((height, width), 3.0, dtype="float32")
    transform = from_bounds(west, south, east, north, width, height)

    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=height,
        width=width,
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=transform,
        nodata=-9999,
    ) as dataset:
        dataset.write(data, 1)


if __name__ == "__main__":
    unittest.main()
