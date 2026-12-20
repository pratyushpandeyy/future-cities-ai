from app.models.schemas import (
    ClimateDataEvidence,
    ClimateFeatureVector,
    ClimateModelPrediction,
    ClimateRasterSample,
    LocationResult,
    ScenarioInput,
    ScenarioScoreRequest,
    ScenarioScoreResponse,
    ScoreBreakdown,
)
from app.services.climate_data.climate_raster_service import sample_climate_raster
from app.services.component_indices import build_component_indices


CLIMATE_REGION_PRESETS = {
    "tropical_humid": {
        "base_heat": 62,
        "base_flood": 58,
        "base_air": 54,
        "base_green_stress": 48,
        "base_water": 50,
        "base_livability": 78,
        "heat_sensitivity": 1.22,
        "flood_sensitivity": 1.18,
        "comfort_sensitivity": 1.18,
        "night_heat_retention": 1.14,
    },
    "mediterranean": {
        "base_heat": 42,
        "base_flood": 34,
        "base_air": 42,
        "base_green_stress": 45,
        "base_water": 58,
        "base_livability": 84,
        "heat_sensitivity": 1.18,
        "flood_sensitivity": 0.86,
        "comfort_sensitivity": 1.08,
        "night_heat_retention": 0.98,
    },
    "arid": {
        "base_heat": 72,
        "base_flood": 24,
        "base_air": 56,
        "base_green_stress": 70,
        "base_water": 82,
        "base_livability": 68,
        "heat_sensitivity": 1.35,
        "flood_sensitivity": 0.7,
        "comfort_sensitivity": 1.34,
        "night_heat_retention": 1.05,
    },
    "temperate_oceanic": {
        "base_heat": 24,
        "base_flood": 48,
        "base_air": 28,
        "base_green_stress": 26,
        "base_water": 32,
        "base_livability": 86,
        "heat_sensitivity": 0.78,
        "flood_sensitivity": 1.08,
        "comfort_sensitivity": 0.76,
        "night_heat_retention": 0.82,
    },
    "continental": {
        "base_heat": 40,
        "base_flood": 36,
        "base_air": 38,
        "base_green_stress": 42,
        "base_water": 46,
        "base_livability": 80,
        "heat_sensitivity": 1.0,
        "flood_sensitivity": 0.96,
        "comfort_sensitivity": 1.0,
        "night_heat_retention": 0.92,
    },
    "highland": {
        "base_heat": 32,
        "base_flood": 42,
        "base_air": 34,
        "base_green_stress": 34,
        "base_water": 45,
        "base_livability": 84,
        "heat_sensitivity": 0.9,
        "flood_sensitivity": 1.0,
        "comfort_sensitivity": 0.88,
        "night_heat_retention": 0.84,
    },
}


def compute_scenario_score(
    payload: ScenarioScoreRequest | ScenarioInput,
    location: LocationResult,
    *,
    feature_vector: ClimateFeatureVector | None = None,
    model_prediction: ClimateModelPrediction | None = None,
    raster_sample: ClimateRasterSample | None = None,
) -> ScenarioScoreResponse:
    climate_region_type = classify_climate_region(location)
    preset = CLIMATE_REGION_PRESETS[climate_region_type]
    warming_pressure = max(0.0, payload.warmingLevel - 1.0)
    year_pressure = max(0.0, payload.year - 2025) / 25
    season = payload.season.strip().lower()
    time_of_day = payload.timeOfDay.strip().lower()
    overlay_types = [overlay.lower() for overlay in payload.overlayTypes]
    coastal = is_coastal(location)
    dense_urban = is_dense_urban(location)
    if raster_sample is None and feature_vector is not None:
        raster_sample = raster_sample_from_feature_vector(feature_vector)
    if raster_sample is None:
        raster_sample = sample_climate_raster(
            latitude=location.latitude,
            longitude=location.longitude,
            layer_type="heat_stress",
            year=payload.year,
            scenario=payload.climateScenario,
            model=payload.climateModel,
            allow_demo_fallback=False,
        )
    raster_heat_adjustment = (
        (raster_sample.sampled_value - 0.5) * 18
        if raster_sample
        and not raster_sample.unavailable
        and raster_sample.sampled_value is not None
        else 0
    )
    model_heat_adjustment = (
        model_prediction.heat_adjustment if model_prediction else 0
    )
    model_flood_adjustment = (
        model_prediction.flood_adjustment if model_prediction else 0
    )
    model_comfort_adjustment = (
        model_prediction.comfort_adjustment if model_prediction else 0
    )
    model_water_adjustment = (
        model_prediction.water_stress_adjustment if model_prediction else 0
    )
    model_livability_adjustment = (
        model_prediction.livability_adjustment if model_prediction else 0
    )

    heat_season = {"summer": 14, "winter": -9, "monsoon": 1, "spring": 4}.get(
        season,
        4,
    )
    flood_season = {"monsoon": 20, "winter": -4, "summer": -2, "spring": 3}.get(
        season,
        3,
    )
    comfort_season = {"winter": 10, "summer": -13, "monsoon": -6, "spring": 4}.get(
        season,
        0,
    )
    time_heat = {
        "afternoon": 8,
        "peak heat": 12,
        "night": 4 if dense_urban else -2,
        "morning": -4,
    }.get(time_of_day, 0)

    heat_score = (
        preset["base_heat"]
        + warming_pressure * 16 * preset["heat_sensitivity"]
        + year_pressure * 6
        + heat_season
        + time_heat * preset["night_heat_retention"]
        + (7 if dense_urban else 0)
        + (4 if "heat risk" in overlay_types else 0)
        + raster_heat_adjustment
        + model_heat_adjustment
    )
    flood_score = (
        preset["base_flood"]
        + warming_pressure * 5 * preset["flood_sensitivity"]
        + year_pressure * 5
        + flood_season
        + (10 if coastal else 0)
        + (5 if "flood risk" in overlay_types else 0)
        + model_flood_adjustment
    )
    air_quality_score = (
        preset["base_air"]
        + heat_score * 0.12
        + warming_pressure * 3
        + (4 if dense_urban else 0)
    )
    green_cover_stress_score = (
        preset["base_green_stress"]
        + warming_pressure * 8
        + year_pressure * 3
        - (5 if "green cover" in overlay_types else 0)
    )
    water_stress_score = (
        preset["base_water"]
        + warming_pressure * 10
        + (8 if season == "summer" else -4 if season == "monsoon" else 0)
        + (4 if "water stress" in overlay_types else 0)
        + model_water_adjustment
    )
    outdoor_comfort_score = (
        92
        - heat_score * 0.5 * preset["comfort_sensitivity"]
        - flood_score * 0.16
        - air_quality_score * 0.12
        + comfort_season
        + model_comfort_adjustment
    )
    livability_stress_score = (
        heat_score * 0.34
        + flood_score * 0.2
        + air_quality_score * 0.13
        + green_cover_stress_score * 0.14
        + water_stress_score * 0.19
    )
    component_indices = build_component_indices(feature_vector) if feature_vector else {}
    if "future_habitability" in component_indices:
        livability_score = float(component_indices["future_habitability"].score)
    else:
        livability_score = (
            preset["base_livability"]
            - livability_stress_score * 0.34
            + model_livability_adjustment
        )

    breakdown = ScoreBreakdown(
        heat_score=round_score(heat_score),
        flood_score=round_score(flood_score),
        outdoor_comfort_score=round_score(outdoor_comfort_score),
        air_quality_score=round_score(air_quality_score),
        green_cover_stress_score=round_score(green_cover_stress_score),
        water_stress_score=round_score(water_stress_score),
        livability_stress_score=round_score(livability_stress_score),
        warming_pressure=round(warming_pressure, 2),
        year_pressure=round(year_pressure, 2),
        season_modifier=payload.season,
        time_of_day_modifier=payload.timeOfDay,
    )
    dominant_driver = get_dominant_driver(
        {
            "heat retention": heat_score,
            "flood exposure": flood_score,
            "air quality pressure": air_quality_score,
            "green cover stress": green_cover_stress_score,
            "water stress": water_stress_score,
        },
    )

    return ScenarioScoreResponse(
        location=location,
        livability_score=round_score(livability_score),
        heat_risk=risk_label(heat_score),
        flood_risk=risk_label(flood_score),
        outdoor_comfort=comfort_label(outdoor_comfort_score),
        air_quality_proxy=risk_label(air_quality_score),
        green_cover=f"{max(4, round(44 - green_cover_stress_score * 0.36))}%",
        green_cover_stress=risk_label(green_cover_stress_score),
        water_stress=risk_label(water_stress_score),
        livability_stress=risk_label(livability_stress_score),
        wet_bulb_anomaly=round(payload.warmingLevel * 0.64 + heat_season * 0.024, 1),
        climate_region_type=climate_region_type,
        score_breakdown=breakdown,
        dominant_risk_driver=dominant_driver,
        raster_sample=raster_sample,
        data_evidence=build_data_evidence(raster_sample),
        scoring_source=(
            "feature_model_with_formula_fallback"
            if model_prediction
            else "deterministic_formula"
        ),
        model_version=(
            model_prediction.model_version if model_prediction else None
        ),
        model_confidence=(
            model_prediction.confidence if model_prediction else None
        ),
        feature_schema_version=(
            feature_vector.feature_schema_version if feature_vector else None
        ),
        model_inputs_used=(
            model_prediction.inputs_used if model_prediction else []
        ),
        component_indices=component_indices,
        summary=build_summary(
            location=location,
            climate_region_type=climate_region_type,
            dominant_driver=dominant_driver,
            heat_risk=risk_label(heat_score),
            flood_risk=risk_label(flood_score),
            comfort=comfort_label(outdoor_comfort_score),
            dense_urban=dense_urban,
            coastal=coastal,
            time_of_day=payload.timeOfDay,
        ),
    )


def raster_sample_from_feature_vector(
    feature_vector: ClimateFeatureVector,
) -> ClimateRasterSample | None:
    meta = (feature_vector.feature_metadata or {}).get("future_monthly_tmax_c")
    feature = feature_vector.features.get("future_monthly_tmax_c")
    if not isinstance(meta, dict) or feature is None:
        return None
    return ClimateRasterSample(
        sampled_value=float(feature.value),
        grid_cell_id=str(meta.get("grid_cell_id") or "feature-vector-cell"),
        raster_source=str(meta.get("retrieval_mode") or feature.source),
        dataset_name=str(meta.get("dataset_name") or feature.dataset_key or "WorldClim CMIP6"),
        dataset_resolution=str(meta.get("dataset_resolution") or "2.5m"),
        layer_type="heat_stress",
        provider=str(meta.get("provider") or "worldclim"),
        variable="tmax",
        unit=feature.unit,
        model=str(meta["model"]) if meta.get("model") else None,
        scenario=str(meta["scenario"]) if meta.get("scenario") else None,
        period=str(meta["period"]) if meta.get("period") else None,
        month=int(meta["month"]) if isinstance(meta.get("month"), int) else None,
        is_fallback=feature.is_fallback,
        cache_hit=bool(meta.get("cache_hit", False)),
    )


def build_data_evidence(
    raster_sample: ClimateRasterSample | None,
) -> ClimateDataEvidence:
    if raster_sample is None:
        return ClimateDataEvidence(
            data_mode="formula_fallback",
            source_label="Formula-only fallback",
            confidence="Low",
            warning=(
                "No raster sample was available for this scenario; scores were "
                "estimated from regional rules and the deterministic model."
            ),
        )

    if raster_sample.unavailable:
        return ClimateDataEvidence(
            data_mode="climate_raster_unavailable",
            source_label="Climate raster unavailable",
            confidence="Low",
            sampled_variable=raster_sample.variable or raster_sample.layer_type,
            sampled_value=None,
            sampled_unit=None,
            model=raster_sample.model,
            scenario=raster_sample.scenario,
            period=raster_sample.period,
            month=raster_sample.month,
            grid_cell_id=None,
            dataset_resolution=raster_sample.dataset_resolution,
            cache_hit=False,
            warning=raster_sample.unavailable_reason
            or "Requested CMIP6 climate raster is unavailable; no synthetic demo data was substituted.",
        )

    provider = raster_sample.provider or raster_sample.raster_source
    is_demo = raster_sample.is_synthetic_demo or raster_sample.is_fallback or "demo" in provider.lower()
    is_worldclim = "worldclim" in provider.lower()
    is_nasa = "nasa" in provider.lower() or "nex" in provider.lower()

    if is_demo:
        data_mode = "demo_grid_fallback"
        source_label = "Demo climate grid fallback"
        confidence = "Low"
        warning = (
            "This scenario used the prototype demo grid because a real climate "
            "raster sample was not available."
        )
    elif is_worldclim:
        data_mode = "local_worldclim_raster"
        source_label = "Local WorldClim CMIP6 raster"
        confidence = "High"
        warning = None
    elif is_nasa:
        data_mode = "remote_nasa_nex_raster"
        source_label = "Remote NASA NEX-GDDP-CMIP6 raster"
        confidence = "Medium-high"
        warning = None
    else:
        data_mode = "raster_sample"
        source_label = raster_sample.dataset_name
        confidence = "Medium"
        warning = None

    return ClimateDataEvidence(
        data_mode=data_mode,
        source_label=source_label,
        confidence=confidence,
        sampled_variable=raster_sample.variable or raster_sample.layer_type,
        sampled_value=raster_sample.sampled_value,
        sampled_unit=raster_sample.unit,
        model=raster_sample.model,
        scenario=raster_sample.scenario,
        period=raster_sample.period,
        month=raster_sample.month,
        grid_cell_id=raster_sample.grid_cell_id,
        dataset_resolution=raster_sample.dataset_resolution,
        cache_hit=raster_sample.cache_hit,
        warning=warning,
    )


def classify_climate_region(location: LocationResult) -> str:
    text = " ".join(
        filter(
            None,
            [
                location.location_name,
                location.region,
                location.climate_zone,
                location.country,
                location.hierarchy_label,
            ],
        ),
    ).lower()

    if any(term in text for term in ["mumbai", "maharashtra", "tropical", "humid"]):
        return "tropical_humid"
    if any(term in text for term in ["bangalore", "bengaluru", "karnataka", "plateau"]):
        return "highland"
    if any(term in text for term in ["madrid", "istanbul", "marmara", "spain", "turkiye", "türkiye", "mediterranean"]):
        return "mediterranean"
    if any(term in text for term in ["manchester", "england", "britain", "temperate", "oceanic", "maritime"]):
        return "temperate_oceanic"
    if any(term in text for term in ["desert", "arid", "saudi", "oman", "egypt"]):
        return "arid"

    return "continental"


def is_coastal(location: LocationResult) -> bool:
    text = f"{location.location_name} {location.region} {location.climate_zone}".lower()
    return any(
        term in text
        for term in ["coastal", "mumbai", "marmara", "istanbul", "maritime", "oceanic"]
    )


def is_dense_urban(location: LocationResult) -> bool:
    text = f"{location.location_name} {location.region} {location.place_type}".lower()
    return any(
        term in text
        for term in [
            "mumbai",
            "bangalore",
            "bengaluru",
            "madrid",
            "istanbul",
            "manchester",
            "urban",
            "neighborhood",
            "locality",
        ]
    )


def get_dominant_driver(scores: dict[str, float]) -> str:
    return max(scores.items(), key=lambda item: item[1])[0]


def build_summary(
    *,
    location: LocationResult,
    climate_region_type: str,
    dominant_driver: str,
    heat_risk: str,
    flood_risk: str,
    comfort: str,
    dense_urban: bool,
    coastal: bool,
    time_of_day: str,
) -> str:
    urban_phrase = "dense urban heat retention" if dense_urban else "regional exposure"
    coastal_phrase = " and coastal flood amplification" if coastal else ""

    return (
        f"{location.region} is treated as a {climate_region_type.replace('_', ' ')} "
        f"climate region. {dominant_driver.capitalize()}, {urban_phrase}{coastal_phrase} "
        f"drive {heat_risk.lower()} heat risk, {flood_risk.lower()} flood risk, "
        f"and {comfort.lower()} outdoor comfort during {time_of_day.lower()} conditions."
    )


def risk_label(score: float) -> str:
    if score >= 76:
        return "High"
    if score >= 52:
        return "Elevated"
    if score >= 30:
        return "Moderate"
    return "Low"


def comfort_label(score: float) -> str:
    if score >= 70:
        return "High"
    if score >= 48:
        return "Moderate"
    return "Low"


def round_score(value: float) -> int:
    return max(0, min(100, round(value)))
