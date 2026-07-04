from app.services.climate_data.providers.base import ClimateVariableRequest
from app.services.providers.feature_provider import FeatureValue


SUPPORTED_VARIABLES = {
    "heatwave_days",
    "dry_spell_length",
    "heavy_precipitation_days",
    "solar_radiation",
}


class CopernicusProvider:
    name = "copernicus"
    priority = 50

    def supports(self, variable: str) -> bool:
        return variable in SUPPORTED_VARIABLES

    def sample(self, request: ClimateVariableRequest) -> FeatureValue | None:
        if not self.supports(request.variable):
            return None

        value, unit = proxy_value(request)
        return FeatureValue(
            name=request.variable,
            value=value,
            unit=unit,
            dataset="copernicus_climate_data_store_proxy",
            provider=self.name,
            retrieval_mode="cloud_provider_proxy",
            confidence="low",
            fallback=True,
            raw_source="Copernicus CDS variable placeholder until CDS API is configured",
            metadata={
                "scenario": request.scenario,
                "year": request.year,
                "month": request.month,
                "latitude": request.latitude,
                "longitude": request.longitude,
                "provider_note": (
                    "Copernicus CDS can supply climate indicators; v1 exposes "
                    "the provider contract and deterministic proxy values."
                ),
            },
        )

    def metadata(self) -> dict[str, object]:
        return {
            "provider": self.name,
            "dataset": "Copernicus Climate Data Store indicators",
            "mode": "cloud_provider_proxy_until_cds_enabled",
            "variables": sorted(SUPPORTED_VARIABLES),
            "priority": self.priority,
        }


def proxy_value(request: ClimateVariableRequest) -> tuple[float, str]:
    warming_pressure = warming_from_scenario(request.scenario)
    latitude_pressure = max(0.0, 1 - abs(request.latitude) / 65)
    dry_month = request.month in {3, 4, 5, 6, 7}
    wet_month = request.month in {7, 8, 9, 10}

    if request.variable == "heatwave_days":
        return round(4 + 28 * latitude_pressure * warming_pressure, 3), "days_per_month"
    if request.variable == "dry_spell_length":
        return round(5 + (14 if dry_month else 6) * warming_pressure, 3), "days"
    if request.variable == "heavy_precipitation_days":
        return round((2.5 if wet_month else 0.8) * (1 + warming_pressure), 3), "days_per_month"
    if request.variable == "solar_radiation":
        return round(155 + 95 * latitude_pressure + (18 if dry_month else -8), 3), "W_per_m2"

    return 0.0, "unknown"


def warming_from_scenario(scenario: str) -> float:
    return {
        "ssp126": 0.35,
        "ssp245": 0.58,
        "ssp370": 0.78,
        "ssp585": 1.0,
    }.get(scenario, 0.58)
