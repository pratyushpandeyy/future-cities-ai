from app.services.climate_data.broker import ClimateDataBroker
from app.services.providers.feature_provider import FeatureValue


class ClimateProvider:
    """Retrieves climate features through the cloud-first climate data broker."""

    def get_features(
        self,
        *,
        latitude: float,
        longitude: float,
        year: int,
        scenario: str,
        month: int,
        model: str | None,
    ) -> dict[str, FeatureValue]:
        features = ClimateDataBroker().sample_features(
            latitude=latitude,
            longitude=longitude,
            year=year,
            scenario=scenario,
            month=month,
            model=model,
        )
        features = {
            name: feature if feature.category else feature.model_copy_with_category("climate")
            for name, feature in features.items()
        }
        tmax = features.get("future_monthly_tmax_c")

        if tmax and "heatwave_proxy_index" not in features:
            features["heatwave_proxy_index"] = FeatureValue(
                name="heatwave_proxy_index",
                value=round(clamp((tmax.value - 28) / 14), 4),
                unit="normalized_0_1",
                dataset=tmax.dataset,
                provider=tmax.provider,
                retrieval_mode=tmax.retrieval_mode,
                confidence=tmax.confidence,
                fallback=tmax.fallback,
                raw_source="monthly tmax heatwave proxy",
                metadata=tmax.metadata,
                category="climate",
            )

        return features


def clamp(value: float) -> float:
    return max(0.0, min(1.0, float(value)))
