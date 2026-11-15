import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.models.schemas import (
    UrbanClimateCellFeatures,
    UrbanClimateFeatureValue,
    UrbanClimateResponse,
    UrbanEnvironmentCellFeatures,
    UrbanEnvironmentResponse,
    UrbanFeatureValue,
    UrbanNetworkFeature,
    UrbanNetworkResponse,
)
from app.services.urban_grid import get_urban_grid
from app.services.urban_intelligence import (
    clear_urban_intelligence_cache,
    get_urban_intelligence,
    join_h3_cell_packages,
)


class UrbanIntelligenceTests(unittest.TestCase):
    def setUp(self):
        clear_urban_intelligence_cache()

    def tearDown(self):
        clear_urban_intelligence_cache()

    def test_bengaluru_returns_unified_h3_feature_package(self):
        with patched_urban_layers():
            response = get_urban_intelligence(
                location="Whitefield, Bengaluru",
                year=2050,
                scenario="ssp245",
                season="summer",
                resolution=6,
                limit=5,
            )

        self.assertTrue(response.supported)
        self.assertEqual(response.parent_city, "Bengaluru")
        self.assertEqual(response.h3_resolution, 6)
        self.assertEqual(response.cell_count, 5)
        self.assertEqual(response.data_quality, "full_core_layers_available")
        self.assertIsNotNone(response.join_summary)
        self.assertEqual(response.join_summary.join_key, "h3_cell_id")
        self.assertEqual(response.join_summary.joined_cell_count, 5)

        first = response.cells[0]
        self.assertIsNotNone(first.network)
        self.assertIsNotNone(first.environment)
        self.assertIsNotNone(first.population)
        self.assertIsNotNone(first.climate)
        self.assertTrue(first.completeness.network_available)
        self.assertTrue(first.completeness.land_cover_available)
        self.assertTrue(first.completeness.population_available)
        self.assertTrue(first.completeness.climate_available)

    def test_joins_strictly_by_h3_cell_id_not_array_position(self):
        grid = get_urban_grid("Bengaluru", resolution=6)
        cells = grid.cells[:4]

        # Intentionally reverse and permute layer feature lists relative to grid.cells
        network_features = [
            make_network_feature(cell.h3_cell_id, road_length=100.0 * (index + 1))
            for index, cell in enumerate(reversed(cells))
        ]
        environment_features = [
            make_environment_feature(
                cell,
                green_fraction=round(0.1 * (index + 1), 2),
                population=1000.0 * (index + 1),
            )
            for index, cell in enumerate([cells[2], cells[0], cells[3], cells[1]])
        ]
        climate_features = [
            make_climate_feature(cell, tmax=30.0 + index)
            for index, cell in enumerate([cells[1], cells[3], cells[0], cells[2]])
        ]

        packages, summary, warnings = join_h3_cell_packages(
            grid_cells=cells,
            network_features=network_features,
            environment_features=environment_features,
            climate_features=climate_features,
        )

        self.assertEqual(warnings, [])
        self.assertEqual(summary.joined_cell_count, 4)

        net_expected = {item.h3_cell_id: item.road_length_m for item in network_features}
        env_expected = {
            item.h3_cell_id: item.green_cover_fraction.value for item in environment_features
        }
        clim_expected = {
            item.h3_cell_id: item.future_tmax_c.value for item in climate_features
        }

        for pkg in packages:
            self.assertEqual(pkg.network.road_length_m, net_expected[pkg.h3_cell_id])
            self.assertEqual(
                pkg.environment.green_cover_fraction.value,
                env_expected[pkg.h3_cell_id],
            )
            self.assertEqual(
                pkg.climate.future_tmax_c.value,
                clim_expected[pkg.h3_cell_id],
            )

    def test_mismatched_cell_ids_are_reported_and_ignored(self):
        grid = get_urban_grid("Bengaluru", resolution=6)
        cells = grid.cells[:3]

        network_features = [
            make_network_feature(cells[0].h3_cell_id, road_length=250.0),
            make_network_feature("8660144ffffffff", road_length=999.0),
        ]
        environment_features = [
            make_environment_feature(cells[0], green_fraction=0.45, population=2500.0),
        ]
        climate_features = [
            make_climate_feature(cells[0], tmax=33.5),
            make_climate_feature(cells[1], tmax=34.0, override_id="bogus-climate-cell"),
        ]

        packages, summary, warnings = join_h3_cell_packages(
            grid_cells=cells,
            network_features=network_features,
            environment_features=environment_features,
            climate_features=climate_features,
        )

        self.assertEqual(len(packages), 3)
        self.assertEqual(
            summary.unmatched_layer_cell_ids["network"],
            ["8660144ffffffff"],
        )
        self.assertEqual(
            summary.unmatched_layer_cell_ids["climate"],
            ["bogus-climate-cell"],
        )
        self.assertTrue(any("outside the canonical H3 grid" in w for w in warnings))
        # Second cell must not receive bogus-climate-cell or 8660144ffffffff data
        self.assertIsNone(packages[1].network)
        self.assertIsNone(packages[1].climate)

    def test_missing_layers_and_partial_data_never_turn_into_zero(self):
        with patched_urban_layers(population_available=False, network_available=False):
            response = get_urban_intelligence(
                location="Bengaluru",
                year=2050,
                scenario="ssp245",
                resolution=6,
                limit=4,
            )

        self.assertTrue(response.supported)
        self.assertEqual(response.data_quality, "partial_layers_real_provenance")
        for cell in response.cells:
            self.assertIsNone(cell.network)
            self.assertFalse(cell.completeness.network_available)
            self.assertFalse(cell.completeness.population_available)
            self.assertIn("network", cell.completeness.missing_layers)
            self.assertIn("population", cell.completeness.missing_layers)
            self.assertIsNone(cell.population.population_density_per_km2.value)
            self.assertTrue(cell.population.population_density_per_km2.unavailable)
            self.assertIsNone(cell.population.estimated_population.value)
            self.assertTrue(cell.population.estimated_population.unavailable)

    def test_provenance_survives_across_all_joined_layers(self):
        with patched_urban_layers():
            response = get_urban_intelligence(
                location="Koramangala",
                year=2050,
                scenario="ssp245",
                resolution=6,
                limit=3,
            )

        cell = response.cells[0]
        self.assertEqual(cell.network.distance_method, "geodesic")
        self.assertEqual(cell.environment.green_cover_fraction.provider, "esa_worldcover_2021")
        self.assertEqual(cell.population.estimated_population.provider, "worldpop")
        self.assertEqual(cell.population.estimated_population.reference_year, 2020)
        self.assertEqual(
            cell.population.estimated_population.aggregation_method,
            "zonal_sum_population_count_pixels_all_touched",
        )
        self.assertEqual(cell.climate.future_tmax_c.provider, "worldclim")
        self.assertEqual(cell.climate.future_tmax_c.resolved_climate_period, "2041-2060")
        self.assertEqual(cell.climate.future_tmax_c.native_spatial_resolution, "2.5 arc-minutes")

    def test_unsupported_city_returns_graceful_response(self):
        response = get_urban_intelligence(
            location="Paris",
            year=2050,
            scenario="ssp245",
            resolution=6,
            limit=5,
        )

        self.assertFalse(response.supported)
        self.assertEqual(response.cell_count, 0)
        self.assertEqual(response.cells, [])
        self.assertEqual(response.data_quality, "unsupported_city")

    def test_deterministic_output_across_repeated_calls(self):
        with patched_urban_layers():
            first = get_urban_intelligence(
                location="Bengaluru",
                year=2050,
                scenario="ssp245",
                resolution=6,
                limit=5,
            )
            second = get_urban_intelligence(
                location="Bengaluru",
                year=2050,
                scenario="ssp245",
                resolution=6,
                limit=5,
            )

        self.assertEqual(
            [c.model_dump() for c in first.cells],
            [c.model_dump() for c in second.cells],
        )

    def test_api_endpoint_returns_unified_intelligence_response(self):
        with patched_urban_layers():
            client = TestClient(app)
            response = client.get(
                "/api/urban-intelligence",
                params={
                    "location": "Whitefield",
                    "year": 2050,
                    "scenario": "ssp245",
                    "h3_resolution": 6,
                    "limit": 4,
                },
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["supported"])
        self.assertEqual(payload["cell_count"], 4)
        self.assertEqual(payload["join_summary"]["join_key"], "h3_cell_id")
        self.assertIn("completeness", payload["cells"][0])


def make_network_feature(h3_cell_id: str, *, road_length: float) -> UrbanNetworkFeature:
    return UrbanNetworkFeature(
        h3_cell_id=h3_cell_id,
        road_length_m=road_length,
        road_density=round(road_length / 3.2, 2),
        node_count=12,
        edge_count=16,
        intersection_count=5,
        intersection_density=1.56,
        average_node_degree=3.1,
        dead_end_count=2,
        network_connectivity_score=68,
        nearest_hospital_distance_m=840.0,
        nearest_park_distance_m=420.0,
        distance_method="geodesic",
    )


def make_environment_feature(
    cell,
    *,
    green_fraction: float,
    population: float | None,
) -> UrbanEnvironmentCellFeatures:
    pop_unavailable = population is None
    return UrbanEnvironmentCellFeatures(
        h3_cell_id=cell.h3_cell_id,
        centroid_latitude=cell.centroid_latitude,
        centroid_longitude=cell.centroid_longitude,
        green_cover_fraction=UrbanFeatureValue(
            value=green_fraction,
            unit="fraction_0_to_1",
            provider="esa_worldcover_2021",
            dataset="ESA WorldCover 2021 v200",
            reference_year=2021,
            native_spatial_resolution="10m",
            retrieval_mode="local_raster_tile",
            sampling_method="7_point_deterministic_h3_area_sample",
            confidence="high",
            fallback=False,
            unavailable=False,
        ),
        built_up_fraction=UrbanFeatureValue(
            value=round(1.0 - green_fraction, 2),
            unit="fraction_0_to_1",
            provider="esa_worldcover_2021",
            dataset="ESA WorldCover 2021 v200",
            reference_year=2021,
            native_spatial_resolution="10m",
            retrieval_mode="local_raster_tile",
            sampling_method="7_point_deterministic_h3_area_sample",
            confidence="high",
            fallback=False,
            unavailable=False,
        ),
        population_density_per_km2=UrbanFeatureValue(
            value=round(population / 3.2, 2) if population is not None else None,
            unit="people_per_km2",
            provider="worldpop" if not pop_unavailable else "urban_population_provider_v1",
            publisher="WorldPop, University of Southampton" if not pop_unavailable else None,
            dataset="WorldPop unconstrained individual countries 2020" if not pop_unavailable else None,
            reference_year=2020 if not pop_unavailable else None,
            native_spatial_resolution="approximately 100m" if not pop_unavailable else None,
            retrieval_mode="local_cached_bengaluru_raster" if not pop_unavailable else "unavailable",
            sampling_method="h3_polygon_zonal_aggregation" if not pop_unavailable else "not_sampled",
            aggregation_method="zonal_sum_population_count_pixels_all_touched"
            if not pop_unavailable
            else None,
            confidence="high" if not pop_unavailable else "unavailable",
            fallback=pop_unavailable,
            unavailable=pop_unavailable,
        ),
        estimated_population=UrbanFeatureValue(
            value=population,
            unit="people",
            provider="worldpop" if not pop_unavailable else "urban_population_provider_v1",
            publisher="WorldPop, University of Southampton" if not pop_unavailable else None,
            dataset="WorldPop unconstrained individual countries 2020" if not pop_unavailable else None,
            reference_year=2020 if not pop_unavailable else None,
            native_spatial_resolution="approximately 100m" if not pop_unavailable else None,
            retrieval_mode="local_cached_bengaluru_raster" if not pop_unavailable else "unavailable",
            sampling_method="h3_polygon_zonal_aggregation" if not pop_unavailable else "not_sampled",
            aggregation_method="zonal_sum_population_count_pixels_all_touched"
            if not pop_unavailable
            else None,
            confidence="high" if not pop_unavailable else "unavailable",
            fallback=pop_unavailable,
            unavailable=pop_unavailable,
        ),
    )


def make_climate_feature(
    cell,
    *,
    tmax: float,
    override_id: str | None = None,
) -> UrbanClimateCellFeatures:
    return UrbanClimateCellFeatures(
        h3_cell_id=override_id or cell.h3_cell_id,
        centroid_latitude=cell.centroid_latitude,
        centroid_longitude=cell.centroid_longitude,
        future_tmax_c=UrbanClimateFeatureValue(
            value=tmax,
            unit="C",
            provider="worldclim",
            dataset="WorldClim v2.1 CMIP6 future climate",
            variable="tmax",
            scenario="ssp245",
            model="MPI-ESM1-2-HR",
            requested_year=2050,
            resolved_climate_period="2041-2060",
            climatological_period="2041-2060",
            month=5,
            native_spatial_resolution="2.5 arc-minutes",
            h3_resolution=cell.resolution,
            retrieval_mode="local_geotiff_bulk_sample",
            sampling_method="bulk_h3_centroid_sample",
            confidence="high",
            fallback=False,
            unavailable=False,
        ),
    )


class patched_urban_layers:
    def __init__(
        self,
        *,
        population_available: bool = True,
        network_available: bool = True,
    ):
        self.population_available = population_available
        self.network_available = network_available
        self._patches = []

    def __enter__(self):
        def fake_network(location: str, resolution: int | None = None, limit: int | None = None):
            grid = get_urban_grid(location, resolution=resolution)
            selected = grid.cells[: (limit or len(grid.cells))]
            if not self.network_available:
                return UrbanNetworkResponse(
                    location=location,
                    supported=True,
                    network_source="openstreetmap_osmnx",
                    graph_metadata={},
                    cell_features=[],
                    data_quality="network_unavailable",
                    warnings=["OSM network unavailable in test"],
                )
            return UrbanNetworkResponse(
                location=location,
                supported=True,
                network_source="openstreetmap_osmnx",
                graph_metadata={"cache_source": "persisted_graphml"},
                cell_features=[
                    make_network_feature(c.h3_cell_id, road_length=320.0 + idx * 15.0)
                    for idx, c in enumerate(selected)
                ],
                data_quality="osm_network_features_v1",
                warnings=[],
            )

        def fake_environment(location: str, resolution: int | None = None, limit: int | None = None):
            grid = get_urban_grid(location, resolution=resolution)
            selected = grid.cells[: (limit or len(grid.cells))]
            return UrbanEnvironmentResponse(
                location=location,
                supported=True,
                h3_resolution=grid.resolution,
                cell_count=len(selected),
                environment_source_summary={"provider": "esa_worldcover_2021"},
                population_source_summary={
                    "provider": "worldpop" if self.population_available else "urban_population_provider_v1",
                    "available": self.population_available,
                },
                cell_features=[
                    make_environment_feature(
                        c,
                        green_fraction=0.35,
                        population=(4200.0 + idx * 100.0) if self.population_available else None,
                    )
                    for idx, c in enumerate(selected)
                ],
                warnings=[],
                data_quality="land_cover_and_worldpop_2020_sampled"
                if self.population_available
                else "land_cover_sampled_population_unavailable",
            )

        def fake_climate(
            *,
            location: str,
            year: int,
            scenario: str,
            model: str | None = None,
            warming_level: float | None = None,
            season: str | None = None,
            resolution: int | None = None,
            limit: int | None = None,
        ):
            grid = get_urban_grid(location, resolution=resolution)
            selected = grid.cells[: (limit or len(grid.cells))]
            return UrbanClimateResponse(
                location=location,
                supported=True,
                year=year,
                scenario=scenario,
                model=model or "MPI-ESM1-2-HR",
                season=season or "summer",
                h3_resolution=grid.resolution,
                climate_native_resolution="2.5 arc-minutes",
                resolved_climate_period="2041-2060",
                cell_count=len(selected),
                climate_source_summary={"provider": "worldclim"},
                cell_features=[
                    make_climate_feature(c, tmax=34.2) for c in selected
                ],
                warnings=[],
                data_quality="worldclim_future_climate_sampled",
            )

        p_net = patch("app.services.urban_intelligence.get_urban_network", side_effect=fake_network)
        p_env = patch("app.services.urban_intelligence.get_urban_environment", side_effect=fake_environment)
        p_clim = patch("app.services.urban_intelligence.get_urban_climate", side_effect=fake_climate)
        self._patches = [p_net, p_env, p_clim]
        for active in self._patches:
            active.start()
        return self

    def __exit__(self, exc_type, exc, tb):
        for active in reversed(self._patches):
            active.stop()


if __name__ == "__main__":
    unittest.main()
