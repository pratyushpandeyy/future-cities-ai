import unittest

from fastapi.testclient import TestClient

from app.main import app
from app.services.urban_grid import (
    get_urban_grid,
    point_in_polygon,
    resolve_bengaluru_boundary,
)

try:
    import h3  # type: ignore
except ImportError:  # pragma: no cover
    h3 = None


class UrbanGridTests(unittest.TestCase):
    def test_bengaluru_returns_many_cells(self):
        response = get_urban_grid("Whitefield, Bengaluru", resolution=6)

        self.assertTrue(response.supported)
        self.assertEqual(response.parent_city, "Bengaluru")
        self.assertEqual(response.resolution, 6)
        self.assertGreater(response.cell_count, 50)
        self.assertEqual(response.cell_count, len(response.cells))

    def test_bengaluru_cell_ids_are_stable(self):
        first = get_urban_grid("Bengaluru", resolution=6)
        second = get_urban_grid("Whitefield", resolution=6)

        self.assertEqual(
            [cell.h3_cell_id for cell in first.cells[:20]],
            [cell.h3_cell_id for cell in second.cells[:20]],
        )

        if h3 is not None:
            self.assertTrue(h3.is_valid_cell(first.cells[0].h3_cell_id))

    def test_cell_centroids_lie_inside_bengaluru_boundary(self):
        grid = get_urban_grid("Koramangala", resolution=6)
        boundary = resolve_bengaluru_boundary()

        for cell in grid.cells[:25]:
            self.assertTrue(
                point_in_polygon(
                    longitude=cell.centroid_longitude,
                    latitude=cell.centroid_latitude,
                    polygon=boundary.polygon,
                ),
            )

    def test_unsupported_city_gracefully_uses_global_mode(self):
        response = get_urban_grid("Paris", resolution=6)

        self.assertFalse(response.supported)
        self.assertEqual(response.cell_count, 0)
        self.assertEqual(response.generation_mode, "unsupported_city_global_mode")

    def test_api_endpoint_returns_grid_response(self):
        client = TestClient(app)
        response = client.get(
            "/api/urban-grid",
            params={"location": "Bengaluru", "resolution": 6},
        )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["supported"])
        self.assertGreater(payload["cell_count"], 50)
        self.assertIn("h3_cell_id", payload["cells"][0])


if __name__ == "__main__":
    unittest.main()
