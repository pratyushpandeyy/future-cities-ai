import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.main import app
from app.services.climate_data.bengaluru_climate_store import (
    EXPECTED_MODELS,
    EXPECTED_PERIODS,
    PixelClimateStat,
)
from app.services.climate_data.ssp_resolution import SUPPORTED_SSPS
from app.services.urban_climate import (
    cached_urban_climate,
    get_urban_climate,
)
from app.services.urban_grid import get_urban_grid


class UrbanClimateTests(unittest.TestCase):
    def setUp(self):
        cached_urban_climate.cache_clear()

    def tearDown(self):
        cached_urban_climate.cache_clear()

    def test_bengaluru_supported_with_mock_worldclim_samples(self):
        with patched_deployment_store():
            response = get_urban_climate(
                location="Whitefield, Bengaluru",
                year=2050,
                scenario="ssp245",
                season="summer",
                resolution=6,
                limit=6,
            )

        self.assertTrue(response.supported)
        self.assertEqual(response.data_quality, "worldclim_future_climate_sampled")
        self.assertEqual(response.resolved_climate_period, "2041-2060")
        self.assertEqual(response.climate_native_resolution, "2.5 arc-minutes")
        self.assertEqual(response.cell_count, 6)
        self.assertIsNotNone(response.cell_features[0].future_tmax_c.value)

    def test_unsupported_city_returns_graceful_response(self):
        response = get_urban_climate(
            location="Paris",
            year=2050,
            scenario="ssp245",
            resolution=6,
            limit=5,
        )

        self.assertFalse(response.supported)
        self.assertEqual(response.cell_features, [])
        self.assertEqual(response.data_quality, "unsupported_city")

    def test_h3_ids_align_with_urban_grid(self):
        with patched_deployment_store():
            response = get_urban_climate(
                location="Bengaluru",
                year=2050,
                scenario="ssp245",
                resolution=6,
                limit=5,
            )

        grid = get_urban_grid("Bengaluru", resolution=6)
        self.assertEqual(
            [feature.h3_cell_id for feature in response.cell_features],
            [cell.h3_cell_id for cell in grid.cells[:5]],
        )

    def test_provider_provenance_survives(self):
        with patched_deployment_store():
            response = get_urban_climate(
                location="Bengaluru",
                year=2050,
                scenario="ssp245",
                model="MPI-ESM1-2-HR",
                resolution=6,
                limit=3,
            )

        tmax = response.cell_features[0].future_tmax_c
        self.assertEqual(tmax.provider, "worldclim")
        self.assertEqual(tmax.dataset, "WorldClim v2.1 CMIP6 future climate")
        self.assertEqual(tmax.model, "MPI-ESM1-2-HR")
        self.assertEqual(tmax.scenario, "ssp245")
        self.assertEqual(tmax.resolved_climate_period, "2041-2060")
        self.assertEqual(tmax.sampling_method, "bulk_h3_centroid_sample")
        self.assertFalse(tmax.fallback)
        self.assertFalse(tmax.is_ensemble)

    def test_h3_resolution_is_not_climate_native_resolution(self):
        with patched_deployment_store():
            response = get_urban_climate(
                location="Bengaluru",
                year=2050,
                scenario="ssp245",
                resolution=8,
                limit=3,
            )

        tmax = response.cell_features[0].future_tmax_c
        self.assertEqual(tmax.h3_resolution, 8)
        self.assertEqual(tmax.native_spatial_resolution, "2.5 arc-minutes")
        self.assertNotEqual(str(tmax.h3_resolution), tmax.native_spatial_resolution)
        self.assertTrue(any("H3 cells are analytical" in warning for warning in response.warnings))

    def test_derived_exposures_use_available_features(self):
        with patched_deployment_store():
            response = get_urban_climate(
                location="Bengaluru",
                year=2050,
                scenario="ssp245",
                resolution=6,
                limit=3,
            )

        cell = response.cell_features[0]
        self.assertIn("future_tmax_c", cell.daytime_heat_exposure.features_used)
        self.assertIn("future_tmin_c", cell.nighttime_heat_exposure.features_used)
        self.assertIn("future_precipitation_mm", cell.precipitation_exposure.features_used)
        self.assertIn("future_tmax_c", cell.thermal_range.features_used)
        self.assertIn("future_tmin_c", cell.thermal_range.features_used)

    def test_missing_data_is_marked_unavailable(self):
        with patched_deployment_store(empty=True):
            response = get_urban_climate(
                location="Bengaluru",
                year=2050,
                scenario="ssp370",
                resolution=6,
                limit=4,
            )

        self.assertEqual(response.data_quality, "climate_unavailable")
        self.assertTrue(response.cell_features[0].future_tmax_c.unavailable)
        self.assertTrue(response.cell_features[0].future_tmax_c.fallback)
        self.assertIn("marked unavailable", response.warnings[0])

    def test_precipitation_change_pct_needs_real_baseline(self):
        with patched_deployment_store():
            response = get_urban_climate(
                location="Bengaluru",
                year=2050,
                scenario="ssp245",
                resolution=6,
                limit=3,
            )

        change = response.cell_features[0].precipitation_change_pct
        self.assertTrue(change.unavailable)
        self.assertIn("historical/reference", change.method)

    def test_bulk_sampling_is_single_store_query_not_per_cell(self):
        with patched_deployment_store() as fake_store:
            get_urban_climate(
                location="Bengaluru",
                year=2050,
                scenario="ssp245",
                resolution=6,
                limit=12,
            )

        self.assertEqual(fake_store.query_cells.call_count, 1)

    def test_repeated_requests_are_deterministic(self):
        with patched_deployment_store():
            first = get_urban_climate(
                location="Bengaluru",
                year=2050,
                scenario="ssp245",
                resolution=6,
                limit=5,
            )
            second = get_urban_climate(
                location="Bengaluru",
                year=2050,
                scenario="ssp245",
                resolution=6,
                limit=5,
            )

        first_values = [
            (
                cell.h3_cell_id,
                cell.future_tmax_c.value,
                cell.future_tmin_c.value,
                cell.future_precipitation_mm.value,
                cell.daytime_heat_exposure.value,
            )
            for cell in first.cell_features
        ]
        second_values = [
            (
                cell.h3_cell_id,
                cell.future_tmax_c.value,
                cell.future_tmin_c.value,
                cell.future_precipitation_mm.value,
                cell.daytime_heat_exposure.value,
            )
            for cell in second.cell_features
        ]
        self.assertEqual(first_values, second_values)

    def test_api_endpoint_returns_urban_climate_response(self):
        with patched_deployment_store():
            client = TestClient(app)
            response = client.get(
                "/api/urban-climate",
                params={
                    "location": "Whitefield",
                    "year": 2050,
                    "scenario": "ssp245",
                    "h3_resolution": 6,
                    "limit": 5,
                },
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["supported"])
        self.assertEqual(payload["cell_count"], 5)
        self.assertEqual(payload["resolved_climate_period"], "2041-2060")
        self.assertEqual(payload["resolved_ssp"], "ssp245")
        self.assertIn("future_tmax_c", payload["cell_features"][0])


def patched_deployment_store(*, empty: bool = False):
    fake_store = MagicMock()
    fake_store.available_models = EXPECTED_MODELS
    fake_store.available_scenarios = SUPPORTED_SSPS
    fake_store.available_periods = EXPECTED_PERIODS
    fake_store.manifest = {
        "schema_version": "bengaluru_worldclim_cmip6_v1",
        "packaged_at_utc": "2026-12-20T00:00:00+00:00",
        "assets": {
            "pixels": {"filename": "bengaluru_worldclim_cmip6_pixels_v1.parquet"},
        },
    }

    def fake_query_cells(*, cells, scenario, period, month, model=None):
        if empty:
            return {"tmax": {}, "tmin": {}, "prec": {}}
        is_ens = not model or model == "ensemble_median"
        out = {"tmax": {}, "tmin": {}, "prec": {}}
        for idx, (cell_id, _lat, _lon) in enumerate(cells):
            for var, base in (("tmax", 31.5), ("tmin", 22.4), ("prec", 180.0)):
                val = base + (idx % 4)
                out[var][cell_id] = PixelClimateStat(
                    value=val,
                    native_row=1845 + (idx % 3),
                    native_col=6180 + (idx % 3),
                    model="ensemble_median" if is_ens else model,
                    is_ensemble=is_ens,
                    ensemble_median=val if is_ens else None,
                    ensemble_mean=val + 0.1 if is_ens else None,
                    ensemble_min=val - 0.5 if is_ens else None,
                    ensemble_max=val + 0.7 if is_ens else None,
                    gcm_count=3 if is_ens else 1,
                    models_used=EXPECTED_MODELS if is_ens else (model,),
                )
        return out

    fake_store.query_cells.side_effect = fake_query_cells
    store_patch = patch(
        "app.services.urban_climate.get_bengaluru_climate_store",
        return_value=fake_store,
    )

    class PatchContext:
        def __enter__(self):
            store_patch.start()
            return fake_store

        def __exit__(self, exc_type, exc, tb):
            store_patch.stop()

    return PatchContext()


if __name__ == "__main__":
    unittest.main()
