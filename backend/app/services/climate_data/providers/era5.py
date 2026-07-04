from app.services.climate_data.providers.base import ClimateVariableRequest
from app.services.providers.feature_provider import FeatureValue


SUPPORTED_VARIABLES = {
    "relative_humidity_pct",
    "wind_speed",
    "vapor_pressure",
    "surface_pressure",
}


class ERA5Provider:
    name = "era5"
    priority = 40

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
            dataset="era5_land_reanalysis_proxy",
            provider=self.name,
            retrieval_mode="cloud_provider_proxy",
            confidence="low",
            fallback=True,
            raw_source="ERA5-compatible variable placeholder until CDS API is configured",
            metadata={
                "scenario": request.scenario,
                "year": request.year,
                "month": request.month,
                "latitude": request.latitude,
                "longitude": request.longitude,
                "provider_note": (
                    "ERA5 is historical/reanalysis; v1 uses deterministic proxy "
                    "until Copernicus CDS credentials and temporal blending are wired."
                ),
            },
        )

    def metadata(self) -> dict[str, object]:
        return {
            "provider": self.name,
            "dataset": "ERA5/ERA5-Land reanalysis",
            "mode": "cloud_provider_proxy_until_cds_enabled",
            "variables": sorted(SUPPORTED_VARIABLES),
            "priority": self.priority,
        }


def proxy_value(request: ClimateVariableRequest) -> tuple[float, str]:
    lat_abs = abs(request.latitude)
    month_factor = seasonal_factor(request.month)

    if request.variable == "relative_humidity_pct":
        return round(max(22, min(92, 82 - lat_abs * 0.45 + month_factor * 8)), 3), "percent"
    if request.variable == "wind_speed":
        return round(max(0.8, min(9.5, 2.2 + lat_abs / 42 + abs(month_factor))), 3), "m_per_s"
    if request.variable == "vapor_pressure":
        return round(max(0.4, min(3.8, 2.6 - lat_abs / 70 + month_factor * 0.3)), 3), "kPa"
    if request.variable == "surface_pressure":
        return round(max(82, min(102, 101.3 - lat_abs / 90)), 3), "kPa"

    return 0.0, "unknown"


def seasonal_factor(month: int) -> float:
    return {
        1: -0.4,
        2: -0.2,
        3: 0.0,
        4: 0.25,
        5: 0.45,
        6: 0.55,
        7: 0.65,
        8: 0.6,
        9: 0.35,
        10: 0.1,
        11: -0.15,
        12: -0.35,
    }.get(month, 0.0)
