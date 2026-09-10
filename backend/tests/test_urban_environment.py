import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.services.urban_environment import (
    LandCoverStats,
    RasterSample,
    cached_urban_environment,
    get_urban_environment,
    sample_land_cover_for_cells,
)
from app.services.urban_grid import get_urban_grid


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
                feature.green_cover_fraction.value,
                feature.built_up_fraction.value,
                feature.water_fraction.value,
                feature.bare_land_fraction.value,
                feature.land_cover_entropy.value,
                feature.imperviousness_proxy.value,
                feature.green_buffer_score.value,
                feature.urban_heat_retention_proxy.value,
            ]
            self.assertTrue(all(0 <= value <= 1 for value in values if isinstance(value, float | int)))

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

        feature = response.cell_features[0].green_cover_fraction
        self.assertEqual(feature.provider, "esa_worldcover_2021")
        self.assertEqual(feature.dataset, "ESA WorldCover 2021 v200")
        self.assertIn("point_deterministic_h3_area_sample", feature.sampling_method)
        self.assertFalse(feature.fallback)

    def test_worldcover_sampler_is_batched_by_tile_not_called_per_cell(self):
        grid = get_urban_grid("Bengaluru", resolution=6)
        cells = grid.cells[:12]

        with patch(
            "app.services.urban_environment.resolve_worldcover_source",
            return_value="mock-worldcover.tif",
        ), patch(
            "app.services.urban_environment.sample_raster_points",
            side_effect=fake_raster_points,
        ) as sampler:
            stats, warnings = sample_land_cover_for_cells(cells)

        self.assertEqual(warnings, [])
        self.assertEqual(sampler.call_count, 1)
        self.assertEqual(set(stats), {cell.h3_cell_id for cell in cells})

    def test_identical_requests_are_deterministic(self):
        with patched_environment_sources():
            first = get_urban_environment("Bengaluru", resolution=6, limit=6)
            second = get_urban_environment("Bengaluru", resolution=6, limit=6)

        first_values = [
            (
                cell.h3_cell_id,
                cell.green_cover_fraction.value,
                cell.built_up_fraction.value,
                cell.urban_heat_retention_proxy.value,
            )
            for cell in first.cell_features
        ]
        second_values = [
            (
                cell.h3_cell_id,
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
        self.assertIn("green_cover_fraction", payload["cell_features"][0])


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
        fractions = {"green": 0.42, "built_up": 0.43, "water": 0.0, "bare_land": 0.15}
        dominant = "built_up"
    elif variant == 1:
        fractions = {"green": 0.65, "built_up": 0.25, "water": 0.05, "bare_land": 0.05}
        dominant = "tree_cover"
    else:
        fractions = {"green": 0.32, "built_up": 0.58, "water": 0.0, "bare_land": 0.10}
        dominant = "built_up"

    return LandCoverStats(
        fractions=fractions,
        dominant_class=dominant,
        entropy=0.72,
        sample_count=7,
        source="mock-worldcover.tif",
    )


def fake_raster_points(
    source: str,
    points: list[tuple[str, float, float]],
) -> list[RasterSample]:
    samples = []
    for index, (cell_id, _longitude, _latitude) in enumerate(points):
        class_code = 50 if index % 2 == 0 else 10
        samples.append(
            RasterSample(
                cell_id=cell_id,
                value=class_code,
                row=index,
                column=index,
                source=source,
            ),
        )
    return samples


if __name__ == "__main__":
    unittest.main()
