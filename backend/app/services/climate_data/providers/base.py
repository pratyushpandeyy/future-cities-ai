from dataclasses import dataclass
from typing import Protocol

from app.models.schemas import ClimateRasterSample
from app.services.providers.feature_provider import FeatureValue


@dataclass(frozen=True)
class ClimateDataRequest:
    latitude: float
    longitude: float
    year: int
    month: int
    scenario: str
    variable: str
    model: str | None = None
    resolution: str = "2.5m"


class ClimateDataProvider(Protocol):
    name: str

    def sample(
        self,
        request: ClimateDataRequest,
    ) -> ClimateRasterSample | None:
        ...


@dataclass(frozen=True)
class ClimateVariableRequest:
    latitude: float
    longitude: float
    year: int
    month: int
    scenario: str
    variable: str
    model: str | None = None
    resolution: str = "2.5m"


class CloudClimateProvider(Protocol):
    name: str
    priority: int

    def supports(self, variable: str) -> bool:
        ...

    def sample(
        self,
        request: ClimateVariableRequest,
    ) -> FeatureValue | None:
        ...

    def metadata(self) -> dict[str, object]:
        ...
