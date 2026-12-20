"""Offline unit tests for Bengaluru climate deployment asset, SSP unification, and fallback hardening."""

from __future__ import annotations

import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from app.main import app
from app.services.climate_data.bengaluru_climate_store import (
    BengaluruClimateDeploymentStore,
    ClimateDeploymentAssetIntegrityError,
    EXPECTED_MODELS,
    EXPECTED_MONTHS,
    EXPECTED_PERIODS,
    compute_file_sha256,
    reset_bengaluru_climate_store,
)
from app.services.climate_data.climate_data_broker import ClimateDataBroker
from app.services.climate_data.climate_raster_service import sample_climate_raster
from app.services.climate_data.providers.base import ClimateDataRequest
from app.services.climate_data.ssp_resolution import (
    SUPPORTED_SSPS,
    UnsupportedScenarioError,
    resolve_ssp_scenario,
)
from app.services.simulation import select_climate_scenario
from app.services.urban_climate import cached_urban_climate, get_urban_climate
from app.services.urban_grid import get_urban_grid


def _build_synthetic_deployment_asset(target_dir: Path, *, inject_nodata_for_miroc6: bool = False) -> Path:
    grid = get_urban_grid("bengaluru", resolution=8)
    cells = grid.cells[:10]

    # Synthetic affine transform matching WorldClim 2.5m
    a, b, c, d, e, f = (1.0 / 24.0, 0.0, -180.0, 0.0, -1.0 / 24.0, 90.0)
    crosswalk_rows = []
    unique_rc = set()
    for cell in cells:
        col = int(math.floor((cell.centroid_longitude - c) / a))
        row = int(math.floor((cell.centroid_latitude - f) / e))
        unique_rc.add((row, col))
        crosswalk_rows.append(
            {
                "h3_cell_id": cell.h3_cell_id,
                "centroid_latitude": cell.centroid_latitude,
                "centroid_longitude": cell.centroid_longitude,
                "native_row": np.int32(row),
                "native_col": np.int32(col),
                "pixel_center_latitude": f + (row + 0.5) * e,
                "pixel_center_longitude": c + (col + 0.5) * a,
            }
        )

    ssp_offsets = {"ssp126": 0.0, "ssp245": 0.8, "ssp370": 1.6, "ssp585": 2.4}
    model_offsets = {"MPI-ESM1-2-HR": 0.0, "MIROC6": 0.5, "CNRM-CM6-1": 1.2}
    period_offsets = {"2021-2040": 0.0, "2041-2060": 0.6, "2061-2080": 1.3, "2081-2100": 2.1}

    pixel_rows = []
    for row, col in sorted(unique_rc):
        for model in EXPECTED_MODELS:
            for scenario in SUPPORTED_SSPS:
                for period in EXPECTED_PERIODS:
                    for month in EXPECTED_MONTHS:
                        if inject_nodata_for_miroc6 and model == "MIROC6" and month == 1:
                            tmax = np.nan
                            tmin = np.nan
                            prec = np.nan
                        else:
                            shift = ssp_offsets[scenario] + model_offsets[model] + period_offsets[period]
                            tmax = float(30.0 + shift + (month * 0.1))
                            tmin = float(18.0 + shift + (month * 0.05))
                            prec = float(50.0 + month * 10.0 + model_offsets[model] * 5.0)
                        pixel_rows.append(
                            {
                                "native_row": np.int32(row),
                                "native_col": np.int32(col),
                                "model": model,
                                "scenario": scenario,
                                "period": period,
                                "month": np.int8(month),
                                "tmax_c": np.float32(tmax),
                                "tmin_c": np.float32(tmin),
                                "prec_mm": np.float32(prec),
                            }
                        )

    pixels_df = pd.DataFrame(pixel_rows)
    crosswalk_df = pd.DataFrame(crosswalk_rows)

    pixels_path = target_dir / "bengaluru_worldclim_cmip6_pixels_v1.parquet"
    crosswalk_path = target_dir / "bengaluru_h3_r8_worldclim_crosswalk.parquet"
    pixels_df.to_parquet(pixels_path, index=False)
    crosswalk_df.to_parquet(crosswalk_path, index=False)

    manifest = {
        "schema_version": "bengaluru_worldclim_cmip6_v1",
        "packaged_at_utc": "2026-12-20T00:00:00+00:00",
        "dataset": {
            "provider": "worldclim",
            "name": "WorldClim v2.1 CMIP6 future climate",
            "resolution_key": "2.5m",
            "native_spatial_resolution": "2.5 arc-minutes",
            "crs": "EPSG:4326",
            "global_shape": [4320, 8640],
            "global_transform": [a, b, c, d, e, f],
        },
        "coverage": {
            "models": list(EXPECTED_MODELS),
            "scenarios": list(SUPPORTED_SSPS),
            "periods": list(EXPECTED_PERIODS),
            "variables": ["tmax", "tmin", "prec"],
            "months": list(EXPECTED_MONTHS),
        },
        "assets": {
            "pixels": {
                "filename": pixels_path.name,
                "size_bytes": pixels_path.stat().st_size,
                "sha256": compute_file_sha256(pixels_path),
                "row_count": len(pixels_df),
                "columns": list(pixels_df.columns),
            },
            "crosswalk": {
                "filename": crosswalk_path.name,
                "size_bytes": crosswalk_path.stat().st_size,
                "sha256": compute_file_sha256(crosswalk_path),
                "row_count": len(crosswalk_df),
                "columns": list(crosswalk_df.columns),
            },
        },
    }
    (target_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return target_dir


class CanonicalSSPResolutionTests(unittest.TestCase):
    def test_global_and_urban_pipelines_share_identical_ssp_resolution(self):
        cases = [
            ("ssp245", 1.7, "ssp126"),
            ("ssp245", 2.5, "ssp245"),
            ("ssp245", 3.1, "ssp370"),
            ("ssp245", 3.8, "ssp585"),
            ("ssp126", 3.8, "ssp126"),
            ("ssp585", 1.5, "ssp585"),
            ("SSP3-7.0", 1.5, "ssp370"),
        ]
        for req_ssp, warming, expected in cases:
            self.assertEqual(
                select_climate_scenario(warming_level=warming, requested_scenario=req_ssp),
                expected,
            )
            self.assertEqual(
                resolve_ssp_scenario(requested_scenario=req_ssp, warming_level=warming).scenario,
                expected,
            )

    def test_invalid_ssp_raises_explicit_error(self):
        with self.assertRaises(UnsupportedScenarioError):
            resolve_ssp_scenario(requested_scenario="ssp999", warming_level=2.0)


class BengaluruClimateDeploymentStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        cached_urban_climate.cache_clear()
        reset_bengaluru_climate_store()

    def tearDown(self) -> None:
        cached_urban_climate.cache_clear()
        reset_bengaluru_climate_store()

    def test_ensemble_statistics_and_individual_gcm_preservation(self):
        with tempfile.TemporaryDirectory() as tmp:
            asset_dir = _build_synthetic_deployment_asset(Path(tmp))
            store = BengaluruClimateDeploymentStore(asset_dir=asset_dir)

            with patch("app.services.urban_climate.get_bengaluru_climate_store", return_value=store):
                ens_resp = get_urban_climate(
                    location="Bengaluru",
                    year=2050,
                    scenario="ssp370",
                    month=4,
                    resolution=8,
                    limit=5,
                )
                gcm_resp = get_urban_climate(
                    location="Bengaluru",
                    year=2050,
                    scenario="ssp370",
                    model="CNRM-CM6-1",
                    month=4,
                    resolution=8,
                    limit=5,
                )

            self.assertEqual(ens_resp.resolved_ssp, "ssp370")
            self.assertEqual(ens_resp.ssp_label, "SSP3-7.0")
            self.assertEqual(ens_resp.model, "ensemble_median")
            self.assertTrue(ens_resp.climate_source_summary["is_ensemble"])
            self.assertEqual(ens_resp.climate_source_summary["gcm_count"], 3)
            self.assertIn("Three-GCM WorldClim CMIP6 subset ensemble", ens_resp.climate_source_summary["ensemble_note"])

            tmax_ens = ens_resp.cell_features[0].future_tmax_c
            self.assertTrue(tmax_ens.is_ensemble)
            self.assertEqual(tmax_ens.gcm_count, 3)
            # Individual models at ssp370 (1.6) + 2041-2060 (0.6) + month4 (0.4) = 32.6, 33.1, 33.8
            self.assertAlmostEqual(tmax_ens.ensemble_min, 32.6, places=2)
            self.assertAlmostEqual(tmax_ens.ensemble_median, 33.1, places=2)
            self.assertAlmostEqual(tmax_ens.ensemble_max, 33.8, places=2)
            self.assertAlmostEqual(tmax_ens.ensemble_mean, (32.6 + 33.1 + 33.8) / 3.0, places=2)

            tmax_gcm = gcm_resp.cell_features[0].future_tmax_c
            self.assertFalse(tmax_gcm.is_ensemble)
            self.assertEqual(tmax_gcm.model, "CNRM-CM6-1")
            self.assertAlmostEqual(tmax_gcm.value, 33.8, places=2)

    def test_nodata_preserved_and_not_turned_into_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            asset_dir = _build_synthetic_deployment_asset(Path(tmp), inject_nodata_for_miroc6=True)
            store = BengaluruClimateDeploymentStore(asset_dir=asset_dir)

            with patch("app.services.urban_climate.get_bengaluru_climate_store", return_value=store):
                # Individual MIROC6 month 1 is NaN -> must be unavailable, never 0.0
                miroc_resp = get_urban_climate(
                    location="Bengaluru",
                    year=2030,
                    scenario="ssp126",
                    model="MIROC6",
                    month=1,
                    resolution=8,
                    limit=3,
                )
                # Ensemble month 1 should aggregate only the 2 valid GCMs
                ens_resp = get_urban_climate(
                    location="Bengaluru",
                    year=2030,
                    scenario="ssp126",
                    month=1,
                    resolution=8,
                    limit=3,
                )

            self.assertEqual(miroc_resp.data_quality, "climate_unavailable")
            self.assertTrue(miroc_resp.cell_features[0].future_tmax_c.unavailable)
            self.assertIsNone(miroc_resp.cell_features[0].future_tmax_c.value)

            ens_tmax = ens_resp.cell_features[0].future_tmax_c
            self.assertFalse(ens_tmax.unavailable)
            self.assertEqual(ens_tmax.gcm_count, 2)
            self.assertEqual(ens_tmax.models_used, ["MPI-ESM1-2-HR", "CNRM-CM6-1"])

    def test_tampered_checksum_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            asset_dir = _build_synthetic_deployment_asset(Path(tmp))
            manifest_path = asset_dir / "manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["assets"]["pixels"]["sha256"] = "0" * 64
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

            with self.assertRaises(ClimateDeploymentAssetIntegrityError):
                BengaluruClimateDeploymentStore(asset_dir=asset_dir)

    def test_missing_asset_returns_http_503_from_api(self):
        with patch(
            "app.services.urban_climate.get_bengaluru_climate_store",
            side_effect=ClimateDeploymentAssetIntegrityError("missing deployment asset"),
        ):
            client = TestClient(app)
            resp = client.get(
                "/api/urban-climate",
                params={"location": "Bengaluru", "year": 2050, "scenario": "ssp126", "limit": 2},
            )
        self.assertEqual(resp.status_code, 503)

    def test_unsupported_scenario_and_model_fail_explicitly(self):
        with tempfile.TemporaryDirectory() as tmp:
            asset_dir = _build_synthetic_deployment_asset(Path(tmp))
            store = BengaluruClimateDeploymentStore(asset_dir=asset_dir)
            with patch("app.services.urban_climate.get_bengaluru_climate_store", return_value=store):
                bad_ssp = get_urban_climate(
                    location="Bengaluru",
                    year=2050,
                    scenario="ssp999",
                    resolution=8,
                    limit=2,
                )
                bad_model = get_urban_climate(
                    location="Bengaluru",
                    year=2050,
                    scenario="ssp126",
                    model="NONEXISTENT-GCM",
                    resolution=8,
                    limit=2,
                )
        self.assertFalse(bad_ssp.supported)
        self.assertEqual(bad_ssp.data_quality, "unsupported_scenario")
        self.assertEqual(bad_model.data_quality, "climate_unavailable")
        self.assertTrue(bad_model.cell_features[0].future_tmax_c.unavailable)


class GlobalFallbackHardeningTests(unittest.TestCase):
    def test_broker_never_silently_substitutes_demo_grid(self):
        with tempfile.TemporaryDirectory() as tmp:
            from app.services.climate_data.sample_cache import ClimateSampleCache

            broker = ClimateDataBroker(
                provider_order=("nonexistent_provider",),
                cache=ClimateSampleCache(Path(tmp)),
            )
            sample = broker.sample(
                ClimateDataRequest(
                    latitude=12.9716,
                    longitude=77.5946,
                    year=2050,
                    month=7,
                    scenario="ssp370",
                    variable="tmax",
                ),
            )

        self.assertIsNotNone(sample)
        self.assertTrue(sample.unavailable)
        self.assertFalse(sample.is_synthetic_demo)
        self.assertIsNone(sample.sampled_value)
        self.assertEqual(sample.scenario, "ssp370")
        self.assertEqual(sample.variable, "tmax")
        self.assertEqual(sample.period, "2041-2060")
        self.assertIn("Synthetic demo fallback is disabled", sample.unavailable_reason)

    def test_raster_service_returns_unavailable_unless_demo_explicitly_requested(self):
        unavailable = sample_climate_raster(
            12.9716,
            77.5946,
            "heat_stress",
            year=2050,
            scenario="ssp126",
            prefer_worldclim=False,
        )
        self.assertTrue(unavailable.unavailable)
        self.assertFalse(unavailable.is_synthetic_demo)
        self.assertIsNone(unavailable.sampled_value)

        explicit_demo = sample_climate_raster(
            12.9716,
            77.5946,
            "heat_stress",
            year=2050,
            scenario="ssp126",
            allow_demo_fallback=True,
        )
        self.assertFalse(explicit_demo.unavailable)
        self.assertTrue(explicit_demo.is_synthetic_demo)
        self.assertIsNotNone(explicit_demo.sampled_value)


class RealDeploymentAssetIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        cached_urban_climate.cache_clear()
        reset_bengaluru_climate_store()

    def tearDown(self) -> None:
        cached_urban_climate.cache_clear()
        reset_bengaluru_climate_store()

    def test_bengaluru_serves_all_four_ssps_and_three_gcms_without_raw_worldclim(self):
        with patch(
            "app.services.climate_data.loaders.worldclim_locator.find_worldclim_file",
            side_effect=AssertionError("Raw WorldClim directory must not be accessed at runtime"),
        ):
            for ssp in SUPPORTED_SSPS:
                resp = get_urban_climate(
                    location="Bengaluru",
                    year=2050,
                    scenario=ssp,
                    season="summer",
                    resolution=8,
                    limit=5,
                )
                self.assertTrue(resp.supported)
                self.assertEqual(resp.resolved_ssp, ssp)
                self.assertEqual(resp.data_quality, "worldclim_future_climate_sampled")
                self.assertEqual(resp.model, "ensemble_median")
                self.assertEqual(resp.climate_source_summary["gcm_count"], 3)
                cell = resp.cell_features[0]
                self.assertFalse(cell.future_tmax_c.unavailable)
                self.assertFalse(cell.future_tmin_c.unavailable)
                self.assertFalse(cell.future_precipitation_mm.unavailable)
                self.assertGreater(cell.future_tmax_c.value, cell.future_tmin_c.value)

            for gcm in EXPECTED_MODELS:
                gcm_resp = get_urban_climate(
                    location="Bengaluru",
                    year=2090,
                    scenario="ssp370",
                    model=gcm,
                    month=4,
                    resolution=8,
                    limit=3,
                )
                self.assertTrue(gcm_resp.supported)
                self.assertEqual(gcm_resp.model, gcm)
                self.assertFalse(gcm_resp.cell_features[0].future_tmax_c.is_ensemble)
                self.assertEqual(gcm_resp.cell_features[0].future_tmax_c.model, gcm)


if __name__ == "__main__":
    unittest.main()
