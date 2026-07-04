import unittest
from unittest.mock import patch

from app.services.climate_data.broker import ClimateDataBroker
from app.services.climate_data.providers.base import ClimateVariableRequest
from app.services.providers.feature_provider import FeatureValue


class EmptyHighPriorityProvider:
    name = "empty_cloud"
    priority = 1

    def supports(self, variable: str) -> bool:
        return variable == "future_monthly_tmax_c"

    def sample(self, request: ClimateVariableRequest) -> FeatureValue | None:
        return None

    def metadata(self) -> dict[str, object]:
        return {
            "provider": self.name,
            "dataset": "empty",
            "mode": "test",
            "variables": ["future_monthly_tmax_c"],
            "priority": self.priority,
        }


class WorkingFallbackProvider:
    name = "working_fallback"
    priority = 2

    def supports(self, variable: str) -> bool:
        return variable in {"future_monthly_tmax_c", "relative_humidity_pct"}

    def sample(self, request: ClimateVariableRequest) -> FeatureValue | None:
        return FeatureValue(
            name=request.variable,
            value=32.5 if request.variable == "future_monthly_tmax_c" else 71.0,
            unit="degC" if request.variable == "future_monthly_tmax_c" else "percent",
            dataset="test_dataset",
            provider=self.name,
            retrieval_mode="test_provider",
            confidence="high",
            fallback=False,
            raw_source="test",
            metadata={"variable": request.variable},
        )

    def metadata(self) -> dict[str, object]:
        return {
            "provider": self.name,
            "dataset": "working",
            "mode": "test",
            "variables": ["future_monthly_tmax_c", "relative_humidity_pct"],
            "priority": self.priority,
        }


class CloudFirstClimateBrokerTests(unittest.TestCase):
    def test_retries_providers_and_returns_feature_values(self) -> None:
        with patch.dict(
            "app.services.climate_data.broker.PROVIDER_CLASSES",
            {
                "empty": EmptyHighPriorityProvider,
                "working": WorkingFallbackProvider,
            },
            clear=True,
        ):
            broker = ClimateDataBroker(provider_order=("empty", "working"))
            features = broker.sample_features(
                latitude=19.076,
                longitude=72.8777,
                year=2050,
                scenario="ssp245",
                month=7,
                variables=("future_monthly_tmax_c",),
            )

        self.assertEqual(features["future_monthly_tmax_c"].value, 32.5)
        self.assertEqual(features["future_monthly_tmax_c"].provider, "working_fallback")

    def test_adds_legacy_aliases_for_feature_engineering(self) -> None:
        with patch.dict(
            "app.services.climate_data.broker.PROVIDER_CLASSES",
            {"working": WorkingFallbackProvider},
            clear=True,
        ):
            broker = ClimateDataBroker(provider_order=("working",))
            features = broker.sample_features(
                latitude=19.076,
                longitude=72.8777,
                year=2050,
                scenario="ssp245",
                month=7,
                variables=("relative_humidity_pct",),
            )

        self.assertIn("relative_humidity_pct", features)
        self.assertIn("future_monthly_relative_humidity_pct", features)
        self.assertEqual(
            features["future_monthly_relative_humidity_pct"].value,
            features["relative_humidity_pct"].value,
        )

    def test_exposes_provider_metadata(self) -> None:
        broker = ClimateDataBroker(provider_order=("era5", "copernicus"))
        metadata = broker.metadata()

        self.assertEqual(metadata["broker"], "cloud_first_climate_data_broker")
        self.assertIn("relative_humidity_pct", metadata["supported_variables"])
        self.assertEqual(len(metadata["providers"]), 2)


if __name__ == "__main__":
    unittest.main()
