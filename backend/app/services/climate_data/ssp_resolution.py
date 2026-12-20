"""Canonical CMIP6 SSP scenario resolution shared across global and urban pipelines.

Both the global scenario engine (`simulation.py`) and the Bengaluru H3 climate
pipeline (`urban_climate.py`) delegate to this module so identical user inputs
always resolve to the same CMIP6 SSP pathway.
"""

from __future__ import annotations

from dataclasses import dataclass


SUPPORTED_SSPS: tuple[str, ...] = ("ssp126", "ssp245", "ssp370", "ssp585")
SUPPORTED_SSP_SET: frozenset[str] = frozenset(SUPPORTED_SSPS)
DEFAULT_SSP: str = "ssp245"

SSP_LABELS: dict[str, str] = {
    "ssp126": "SSP1-2.6",
    "ssp245": "SSP2-4.5",
    "ssp370": "SSP3-7.0",
    "ssp585": "SSP5-8.5",
}


class UnsupportedScenarioError(ValueError):
    """Raised when a caller requests an unknown or unsupported CMIP6 SSP pathway."""


@dataclass(frozen=True)
class SSPResolution:
    scenario: str
    label: str
    resolution_source: str
    requested_scenario: str | None
    warming_level: float | None


def normalize_ssp_scenario(scenario: str | None) -> str | None:
    """Normalize SSP strings such as 'SSP1-2.6', 'ssp1_26', or 'ssp126'.

    Returns None for blank/None input. Raises UnsupportedScenarioError if a
    non-empty value does not match one of the four supported CMIP6 SSPs.
    """
    if scenario is None:
        return None
    cleaned = (
        scenario.strip()
        .lower()
        .replace("-", "")
        .replace("_", "")
        .replace(".", "")
        .replace(" ", "")
    )
    if not cleaned:
        return None
    if cleaned not in SUPPORTED_SSP_SET:
        raise UnsupportedScenarioError(
            f"Unsupported climate scenario '{scenario}'. "
            f"Supported CMIP6 pathways: {', '.join(SUPPORTED_SSPS)}."
        )
    return cleaned


def ssp_for_warming_level(warming_level: float) -> str:
    """Map a global warming level (°C) to its canonical CMIP6 SSP pathway."""
    level = float(warming_level)
    if level < 2.0:
        return "ssp126"
    if level < 2.8:
        return "ssp245"
    if level < 3.4:
        return "ssp370"
    return "ssp585"


def resolve_ssp_scenario(
    *,
    requested_scenario: str | None = None,
    warming_level: float | None = None,
    default_scenario: str = DEFAULT_SSP,
    treat_default_as_implicit: bool = True,
) -> SSPResolution:
    """Resolve the canonical CMIP6 SSP pathway from explicit SSP and/or warming level.

    Precedence rules:
    1. If `requested_scenario` is explicitly supplied and differs from `default_scenario`
       (or `treat_default_as_implicit` is False), the explicit SSP wins.
    2. If `warming_level` is provided and `requested_scenario` was omitted or left at
       the implicit API default (`ssp245`), resolve via `ssp_for_warming_level()`.
    3. Otherwise fall back to `default_scenario`.
    """
    normalized_default = normalize_ssp_scenario(default_scenario) or DEFAULT_SSP
    normalized_requested = normalize_ssp_scenario(requested_scenario)

    if normalized_requested is not None:
        if (
            warming_level is not None
            and treat_default_as_implicit
            and normalized_requested == normalized_default
        ):
            resolved = ssp_for_warming_level(warming_level)
            return SSPResolution(
                scenario=resolved,
                label=SSP_LABELS[resolved],
                resolution_source="warming_level_mapping",
                requested_scenario=normalized_requested,
                warming_level=float(warming_level),
            )
        return SSPResolution(
            scenario=normalized_requested,
            label=SSP_LABELS[normalized_requested],
            resolution_source="explicit_scenario",
            requested_scenario=normalized_requested,
            warming_level=float(warming_level) if warming_level is not None else None,
        )

    if warming_level is not None:
        resolved = ssp_for_warming_level(warming_level)
        return SSPResolution(
            scenario=resolved,
            label=SSP_LABELS[resolved],
            resolution_source="warming_level_mapping",
            requested_scenario=None,
            warming_level=float(warming_level),
        )

    return SSPResolution(
        scenario=normalized_default,
        label=SSP_LABELS[normalized_default],
        resolution_source="default_scenario",
        requested_scenario=None,
        warming_level=None,
    )
