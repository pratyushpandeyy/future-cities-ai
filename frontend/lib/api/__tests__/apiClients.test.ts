import assert from "node:assert/strict";
import test from "node:test";

import {
  BackendApiError,
  computeCmip6HeatHazardScore,
  fetchCurrentEnvironment,
  fetchUrbanAccessibilityGridScores,
  fetchUrbanClimateDeployment,
  fetchUrbanGrid,
  fetchUrbanLstModels,
  fetchUrbanLstPredictions,
  formatWalkDistanceMeters,
  indexLstPredictionsByH3,
  isLstCellAvailable,
  joinUrbanGridWithAccessibilityScores,
  joinUrbanGridWithClimateHeatHazard,
  joinUrbanGridWithLstPredictions,
  joinUrbanGridWithVulnerabilityScores,
  normalizeDeltaLstToColorScore,
  sharedApiCache,
  submitUrbanLstScenePrediction,
  type LiveEnvironmentCurrentResponse,
  type UrbanAccessibilityGridScoresResponse,
  type UrbanClimateResponse,
  type UrbanGridResponse,
  type UrbanLstModelsMetadataResponse,
  type UrbanLstPredictionResponse,
  type UrbanVulnerabilityGridScoresResponse,
} from "../index";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

test("fetchUrbanLstModels fetches and caches frozen Track A & Track B metadata", async () => {
  sharedApiCache.clear();
  let calls = 0;
  const mockPayload: UrbanLstModelsMetadataResponse = {
    service_status: "ready",
    city: "bengaluru",
    h3_resolution: 8,
    static_feature_store_available: true,
    eligible_terrestrial_cells: 4702,
    water_heavy_cells_excluded: 36,
    cached_landsat_scenes_available: 19,
    available_scene_ids: ["LC09_L2SP_144051_20250410"],
    live_satellite_ingestion_note: "Track A requires incoming optical scene.",
    tracks: [
      {
        model_track: "track_b_static_v1",
        model_name: "Bengaluru Static LST",
        model_version: "track_b_static_v1",
        feature_schema_version: "1.0.0",
        model_sha256: "abc123",
        feature_count: 13,
        features: ["tree_cover_fraction"],
        requires_incoming_optical_scene: false,
        target_definition: "Daytime Landsat ΔLST (°C), not 2m air temperature.",
        validation_summary: {},
        disclaimers: [],
      },
    ],
  };

  const fakeFetch: typeof fetch = async (input) => {
    calls += 1;
    assert.equal(String(input), "http://test-api/api/urban-lst/models");
    return jsonResponse(mockPayload);
  };

  const first = await fetchUrbanLstModels({ baseUrl: "http://test-api", fetchImpl: fakeFetch });
  const second = await fetchUrbanLstModels({ baseUrl: "http://test-api", fetchImpl: fakeFetch });
  assert.equal(calls, 1);
  assert.equal(first.eligible_terrestrial_cells, 4702);
  assert.equal(second.tracks[0].model_sha256, "abc123");
});

test("fetchUrbanLstPredictions associates exact H3 cells and marks ineligible cells unavailable", async () => {
  sharedApiCache.clear();
  const payload: UrbanLstPredictionResponse = {
    location: "bengaluru",
    h3_resolution: 8,
    requested_track: "track_b_static_v1",
    model_track: "track_b_static_v1",
    model_version: "track_b_static_v1",
    model_sha256: "deadbeef",
    status: "ok",
    fallback_reason: null,
    prediction_timestamp_utc: "2026-12-21T10:00:00Z",
    target_definition: "Daytime Landsat ΔLST (°C), not 2m air temperature.",
    scene_id: null,
    acquisition_date: null,
    scene_reference_metadata: null,
    feature_provenance: { source: "deployment_parquet" },
    disclaimers: ["Not 2m air temperature."],
    total_returned: 2,
    valid_predictions: 1,
    unavailable_cells: 1,
    predictions: [
      {
        h3_index: "88618925a1fffff",
        centroid_latitude: 12.9716,
        centroid_longitude: 77.5946,
        predicted_delta_lst_c: 2.5,
        status: "ok",
        model_track: "track_b_static_v1",
        model_version: "track_b_static_v1",
        target_definition: "Daytime Landsat ΔLST (°C)",
        scene_id: null,
        acquisition_date: null,
        fallback_reason: null,
        dominant_land_cover: "built_up",
        descriptive_morphology: null,
      },
      {
        h3_index: "88618925a3fffff",
        centroid_latitude: 12.93,
        centroid_longitude: 77.67,
        predicted_delta_lst_c: null,
        status: "excluded_water_heavy",
        model_track: "track_b_static_v1",
        model_version: "track_b_static_v1",
        target_definition: "Daytime Landsat ΔLST (°C)",
        scene_id: null,
        acquisition_date: null,
        fallback_reason: "Water-heavy cell excluded from terrestrial model",
        dominant_land_cover: "water",
        descriptive_morphology: null,
      },
    ],
  };

  const fakeFetch: typeof fetch = async (input) => {
    const url = new URL(String(input));
    assert.equal(url.pathname, "/api/urban-lst/predictions");
    assert.equal(url.searchParams.get("track"), "track_b_static_v1");
    assert.equal(url.searchParams.get("h3_indices"), "88618925a1fffff,88618925a3fffff");
    return jsonResponse(payload);
  };

  const resp = await fetchUrbanLstPredictions(
    {
      location: "bengaluru",
      track: "track_b_static_v1",
      h3Indices: ["88618925a1fffff", "88618925a3fffff"],
    },
    { baseUrl: "http://test-api", fetchImpl: fakeFetch },
  );

  const byId = indexLstPredictionsByH3(resp);
  const validCell = byId.get("88618925a1fffff");
  const waterCell = byId.get("88618925a3fffff");

  assert.equal(isLstCellAvailable(validCell), true);
  assert.equal(normalizeDeltaLstToColorScore(validCell?.predicted_delta_lst_c), 81.3);
  assert.equal(normalizeDeltaLstToColorScore(0), 50);
  assert.equal(isLstCellAvailable(waterCell), false);
  assert.equal(normalizeDeltaLstToColorScore(waterCell?.predicted_delta_lst_c), null);
});

test("submitUrbanLstScenePrediction sends POST body to /api/urban-lst/predict-scene", async () => {
  let receivedMethod = "";
  let receivedBody = "";
  const fakeFetch: typeof fetch = async (input, init) => {
    assert.equal(String(input), "http://test-api/api/urban-lst/predict-scene");
    receivedMethod = init?.method ?? "";
    receivedBody = String(init?.body ?? "");
    return jsonResponse({
      location: "bengaluru",
      h3_resolution: 8,
      requested_track: "track_a_nowcasting_v1",
      model_track: "track_a_nowcasting_v1",
      model_version: "track_a_nowcasting_v1",
      model_sha256: "sha",
      status: "ok",
      fallback_reason: null,
      prediction_timestamp_utc: "2026-12-21T10:00:00Z",
      target_definition: "ΔLST",
      scene_id: "SCENE_TEST",
      acquisition_date: "2025-04-10",
      scene_reference_metadata: null,
      feature_provenance: {},
      disclaimers: [],
      total_returned: 1,
      valid_predictions: 1,
      unavailable_cells: 0,
      predictions: [],
    });
  };

  const resp = await submitUrbanLstScenePrediction(
    {
      scene_id: "SCENE_TEST",
      acquisition_date: "2025-04-10",
      requested_track: "track_a_nowcasting_v1",
      cells: [{ h3_index: "88618925a1fffff", ndvi_median: 0.25 }],
    },
    { baseUrl: "http://test-api", fetchImpl: fakeFetch },
  );
  assert.equal(receivedMethod, "POST");
  assert.ok(receivedBody.includes("SCENE_TEST"));
  assert.equal(resp.scene_id, "SCENE_TEST");
});

test("HTTP 503 and network errors throw BackendApiError without falling back to mocks", async () => {
  sharedApiCache.clear();
  await assert.rejects(
    () =>
      fetchUrbanLstModels({
        baseUrl: "http://test-api",
        fetchImpl: async () =>
          jsonResponse({ detail: "Deployment asset checksum mismatch" }, 503),
      }),
    (err: unknown) => {
      assert.ok(err instanceof BackendApiError);
      assert.equal(err.status, 503);
      assert.equal(err.isServiceUnavailable, true);
      assert.match(err.detail, /checksum mismatch/i);
      return true;
    },
  );

  await assert.rejects(
    () =>
      fetchCurrentEnvironment(
        { neighbourhood: "Whitefield" },
        {
          baseUrl: "http://test-api",
          fetchImpl: async () => {
            throw new TypeError("fetch failed");
          },
        },
      ),
    (err: unknown) => {
      assert.ok(err instanceof BackendApiError);
      assert.equal(err.isNetworkError, true);
      assert.equal(err.isServiceUnavailable, true);
      return true;
    },
  );
});

test("fetchCurrentEnvironment preserves timestamps, units, and partial AQ availability", async () => {
  sharedApiCache.clear();
  const livePayload: LiveEnvironmentCurrentResponse = {
    spatial: {
      input_mode: "h3_cell",
      latitude: 12.9716,
      longitude: 77.5946,
      h3_index: "88618925a1fffff",
      h3_resolution: 8,
      neighbourhood: null,
      provider_grid_latitude: 12.97,
      provider_grid_longitude: 77.6,
      spatial_limitations: "Gridded atmospheric estimates, not in-situ H3 sensors.",
    },
    weather: {
      status: "available",
      observation_time_utc: "2026-12-21T09:45:00Z",
      temperature_2m_c: 29.4,
      apparent_temperature_c: 31.1,
      relative_humidity_pct: 58,
      wind_speed_10m_kmh: 11.2,
      wind_direction_10m_deg: 110,
      precipitation_mm: 0.0,
      cloud_cover_pct: 25,
      units: { temperature_2m_c: "°C", wind_speed_10m_kmh: "km/h" },
      unavailable_variables: [],
      provider: "Open-Meteo Weather API",
      error: null,
    },
    air_quality: {
      status: "partial",
      observation_time_utc: "2026-12-21T09:00:00Z",
      us_aqi: 82,
      european_aqi: 44,
      pm2_5_ug_m3: 26.5,
      pm10_ug_m3: null,
      nitrogen_dioxide_ug_m3: null,
      ozone_ug_m3: null,
      units: { us_aqi: "US EPA AQI (0-500 scale)", pm2_5_ug_m3: "µg/m³" },
      aqi_scale_note: "Reported separately.",
      unavailable_variables: ["pm10_ug_m3"],
      provider: "Open-Meteo Air Quality API",
      error: null,
    },
    freshness: {
      retrieved_at_utc: "2026-12-21T09:50:00Z",
      cache_hit: false,
      cache_age_seconds: 0,
      cache_ttl_seconds: 600,
      overall_status: "partial",
    },
    attribution: ["Open-Meteo.com"],
  };

  const resp = await fetchCurrentEnvironment(
    { h3Index: "88618925a1fffff" },
    {
      baseUrl: "http://test-api",
      fetchImpl: async (input) => {
        const url = new URL(String(input));
        assert.equal(url.searchParams.get("h3_index"), "88618925a1fffff");
        return jsonResponse(livePayload);
      },
    },
  );

  assert.equal(resp.weather.observation_time_utc, "2026-12-21T09:45:00Z");
  assert.equal(resp.weather.units.temperature_2m_c, "°C");
  assert.equal(resp.air_quality.us_aqi, 82);
  assert.equal(resp.air_quality.european_aqi, 44);
  assert.equal(resp.air_quality.pm10_ug_m3, null);
  assert.equal(resp.freshness.overall_status, "partial");
});

test("fetchUrbanClimateDeployment preserves resolved SSP and 3-GCM ensemble spread", async () => {
  sharedApiCache.clear();
  const climatePayload: UrbanClimateResponse = {
    location: "bengaluru",
    supported: true,
    year: 2050,
    scenario: "ssp370",
    resolved_ssp: "ssp370",
    ssp_label: "SSP3-7.0",
    model: "ensemble_median",
    month: 4,
    h3_resolution: 8,
    climate_native_resolution: "2.5 arc-minutes",
    resolved_climate_period: "2041-2060",
    cell_count: 1,
    climate_source_summary: { gcm_count: 3, is_ensemble: true },
    cell_features: [],
    warnings: [],
    data_quality: "worldclim_future_climate_sampled",
  };

  const resp = await fetchUrbanClimateDeployment(
    { location: "bengaluru", year: 2050, scenario: "ssp370", month: 4, limit: 1 },
    {
      baseUrl: "http://test-api",
      fetchImpl: async (input) => {
        const url = new URL(String(input));
        assert.equal(url.searchParams.get("scenario"), "ssp370");
        assert.equal(url.searchParams.get("month"), "4");
        return jsonResponse(climatePayload);
      },
    },
  );
  assert.equal(resp.resolved_ssp, "ssp370");
  assert.equal(resp.climate_native_resolution, "2.5 arc-minutes");
});

test("fetchUrbanGrid caches full grid and joinUrbanGridWithLstPredictions reconciles valid and unavailable cells", async () => {
  sharedApiCache.clear();
  let calls = 0;
  const gridPayload: UrbanGridResponse = {
    location: "bengaluru",
    supported: true,
    resolution: 8,
    cell_count: 3,
    cells: [
      {
        h3_cell_id: "88618925a1fffff",
        centroid_latitude: 12.97,
        centroid_longitude: 77.59,
        polygon: [[77.59, 12.97], [77.6, 12.97], [77.6, 12.98], [77.59, 12.97]],
        resolution: 8,
      },
      {
        h3_cell_id: "88618925a3fffff",
        centroid_latitude: 12.93,
        centroid_longitude: 77.67,
        polygon: [[77.67, 12.93], [77.68, 12.93], [77.68, 12.94], [77.67, 12.93]],
        resolution: 8,
      },
      {
        h3_cell_id: "88618925a5fffff",
        centroid_latitude: 12.85,
        centroid_longitude: 77.45,
        polygon: [[77.45, 12.85], [77.46, 12.85], [77.46, 12.86], [77.45, 12.85]],
        resolution: 8,
      },
    ],
  };

  const fakeFetch: typeof fetch = async (input) => {
    calls += 1;
    const url = new URL(String(input));
    assert.equal(url.pathname, "/api/urban-grid");
    assert.equal(url.searchParams.get("location"), "bengaluru");
    assert.equal(url.searchParams.get("resolution"), "8");
    return jsonResponse(gridPayload);
  };

  const g1 = await fetchUrbanGrid({ location: "bengaluru", resolution: 8 }, { baseUrl: "http://test-api", fetchImpl: fakeFetch });
  const g2 = await fetchUrbanGrid({ location: "bengaluru", resolution: 8 }, { baseUrl: "http://test-api", fetchImpl: fakeFetch });
  assert.equal(calls, 1);
  assert.equal(g2.cell_count, 3);

  const lstPayload: UrbanLstPredictionResponse = {
    location: "bengaluru",
    h3_resolution: 8,
    requested_track: "track_b_static_v1",
    model_track: "track_b_static_v1",
    model_version: "track_b_static_v1",
    model_sha256: "sha",
    status: "ok",
    fallback_reason: null,
    prediction_timestamp_utc: "2026-12-21T10:00:00Z",
    target_definition: "ΔLST",
    scene_id: null,
    acquisition_date: null,
    scene_reference_metadata: null,
    feature_provenance: {},
    disclaimers: [],
    total_returned: 2,
    valid_predictions: 1,
    unavailable_cells: 1,
    predictions: [
      {
        h3_index: "88618925a1fffff",
        centroid_latitude: 12.97,
        centroid_longitude: 77.59,
        predicted_delta_lst_c: -5.2,
        status: "ok",
        model_track: "track_b_static_v1",
        model_version: "track_b_static_v1",
        target_definition: "ΔLST",
        scene_id: null,
        acquisition_date: null,
        fallback_reason: null,
        dominant_land_cover: "tree_cover",
        descriptive_morphology: null,
      },
      {
        h3_index: "88618925a3fffff",
        centroid_latitude: 12.93,
        centroid_longitude: 77.67,
        predicted_delta_lst_c: null,
        status: "excluded_water_heavy",
        model_track: "track_b_static_v1",
        model_version: "track_b_static_v1",
        target_definition: "ΔLST",
        scene_id: null,
        acquisition_date: null,
        fallback_reason: "water_heavy",
        dominant_land_cover: "water",
        descriptive_morphology: null,
      },
    ],
  };

  const joined = joinUrbanGridWithLstPredictions(g1.cells, lstPayload);
  assert.equal(joined.totalPolygons, 3);
  assert.equal(joined.validRendered, 1);
  assert.equal(joined.unavailableRendered, 2);
  assert.equal(joined.unmatchedValidPredictions, 0);
  // Value below -4.0 C clips visually to score 0 while preserving exact -5.2 C
  assert.equal(joined.records[0].score, 0);
  assert.equal(joined.records[0].predicted_delta_lst_c, -5.2);
  assert.equal(joined.records[1].unavailable, true);
  assert.equal(joined.records[1].status, "excluded_water_heavy");
  assert.equal(joined.records[2].unavailable, true);
  assert.equal(joined.records[2].status, "not_in_lst_store");
});

function makeClimateFeature(
  variable: string,
  value: number | null,
  unavailable = false,
) {
  return {
    value,
    unit: "degC",
    provider: "worldclim",
    dataset: "WorldClim v2.1 CMIP6",
    variable,
    scenario: "ssp585",
    model: "MIROC6",
    requested_year: 2090,
    resolved_climate_period: "2081-2100",
    climatological_period: "2081-2100",
    month: 7,
    native_spatial_resolution: "2.5 arc-minutes",
    h3_resolution: 8,
    grid_cell_id: "0:0",
    source_path: null,
    retrieval_mode: "deployment_asset",
    sampling_method: "nearest",
    confidence: unavailable ? "unavailable" : "high",
    fallback: false,
    unavailable,
  };
}

test("computeCmip6HeatHazardScore matches backend formula and never turns missing values into 0", () => {
  // Exact parity: tmax=34 -> norm=0.5, tmin=22 -> norm=0.5 => score = 50.0
  const exact = computeCmip6HeatHazardScore({
    h3_cell_id: "88618925a1fffff",
    centroid_latitude: 12.97,
    centroid_longitude: 77.59,
    future_tmax_c: makeClimateFeature("tmax", 34.0),
    future_tmin_c: makeClimateFeature("tmin", 22.0),
  });
  assert.equal(exact.unavailable, false);
  assert.equal(exact.score, 50);

  // Missing / unavailable inputs must return unavailable=true, score=null (never 0)
  const missing = computeCmip6HeatHazardScore({
    h3_cell_id: "88618925a3fffff",
    centroid_latitude: 12.93,
    centroid_longitude: 77.67,
    future_tmax_c: makeClimateFeature("tmax", null, true),
    future_tmin_c: null,
  });
  assert.equal(missing.unavailable, true);
  assert.equal(missing.score, null);
  assert.deepEqual(computeCmip6HeatHazardScore(null), { score: null, unavailable: true });
});

test("joinUrbanGridWithClimateHeatHazard joins strictly by exact h3_cell_id regardless of ordering", () => {
  const gridCells: UrbanGridResponse["cells"] = [
    {
      h3_cell_id: "88618925a1fffff",
      centroid_latitude: 12.97,
      centroid_longitude: 77.59,
      polygon: [[77.59, 12.97], [77.6, 12.97], [77.6, 12.98], [77.59, 12.97]],
      resolution: 8,
    },
    {
      h3_cell_id: "88618925a3fffff",
      centroid_latitude: 12.93,
      centroid_longitude: 77.67,
      polygon: [[77.67, 12.93], [77.68, 12.93], [77.68, 12.94], [77.67, 12.93]],
      resolution: 8,
    },
    {
      h3_cell_id: "88618925a5fffff",
      centroid_latitude: 12.85,
      centroid_longitude: 77.45,
      polygon: [[77.45, 12.85], [77.46, 12.85], [77.46, 12.86], [77.45, 12.85]],
      resolution: 8,
    },
  ];

  // Reverse order + missing 3rd cell to prove join is strictly by h3_cell_id
  const climateResp: UrbanClimateResponse = {
    location: "bengaluru",
    supported: true,
    year: 2090,
    scenario: "ssp585",
    resolved_ssp: "ssp585",
    model: "MIROC6",
    month: 7,
    h3_resolution: 8,
    cell_count: 2,
    climate_source_summary: {},
    warnings: [],
    data_quality: "ok",
    cell_features: [
      {
        h3_cell_id: "88618925a3fffff",
        centroid_latitude: 12.93,
        centroid_longitude: 77.67,
        future_tmax_c: makeClimateFeature("tmax", 44.0),
        future_tmin_c: makeClimateFeature("tmin", 30.0),
      },
      {
        h3_cell_id: "88618925a1fffff",
        centroid_latitude: 12.97,
        centroid_longitude: 77.59,
        future_tmax_c: makeClimateFeature("tmax", 34.0),
        future_tmin_c: makeClimateFeature("tmin", 22.0),
      },
    ],
  };

  const joined = joinUrbanGridWithClimateHeatHazard(gridCells, climateResp);
  assert.equal(joined.totalPolygons, 3);
  assert.equal(joined.validRendered, 2);
  assert.equal(joined.unavailableRendered, 1);
  assert.equal(joined.unmatchedClimateCells, 0);
  assert.equal(joined.records[0].h3_cell_id, "88618925a1fffff");
  assert.equal(joined.records[0].score, 50);
  assert.equal(joined.records[1].h3_cell_id, "88618925a3fffff");
  assert.equal(joined.records[1].score, 100);
  assert.equal(joined.records[2].h3_cell_id, "88618925a5fffff");
  assert.equal(joined.records[2].unavailable, true);
});

test("joinUrbanGridWithVulnerabilityScores joins by exact h3_cell_id, preserves null as unavailable, and sets resilience directionality", () => {
  const gridCells: UrbanGridResponse["cells"] = [
    {
      h3_cell_id: "88618925a1fffff",
      centroid_latitude: 12.97,
      centroid_longitude: 77.59,
      polygon: [[77.59, 12.97], [77.6, 12.97], [77.6, 12.98], [77.59, 12.97]],
      resolution: 8,
    },
    {
      h3_cell_id: "88618925a3fffff",
      centroid_latitude: 12.93,
      centroid_longitude: 77.67,
      polygon: [[77.67, 12.93], [77.68, 12.93], [77.68, 12.94], [77.67, 12.93]],
      resolution: 8,
    },
  ];

  // Reverse order + null population exposure on second cell
  const scoresResp: UrbanVulnerabilityGridScoresResponse = {
    location: "bengaluru",
    supported: true,
    h3_resolution: 8,
    year: 2050,
    scenario: "ssp245",
    network_included: false,
    cell_count: 2,
    valid_counts: { population_exposure: 1, green_cooling: 2 },
    formulas: {},
    provenance: {},
    warnings: [],
    data_quality: "complete_without_network",
    cells: [
      {
        h3_cell_id: "88618925a3fffff",
        heat_hazard_score: 62.0,
        heat_sensitivity_score: 71.5,
        green_cooling_score: 18.0,
        population_exposure_score: null,
        composite_vulnerability_score: 68.4,
        composite_label: "Elevated",
        unavailable_layers: ["network_accessibility", "population_exposure"],
        omitted_composite_dimensions: ["population_exposure"],
      },
      {
        h3_cell_id: "88618925a1fffff",
        heat_hazard_score: 60.0,
        heat_sensitivity_score: 54.0,
        green_cooling_score: 45.2,
        population_exposure_score: 80.1,
        composite_vulnerability_score: 59.5,
        composite_label: "Elevated",
        unavailable_layers: ["network_accessibility"],
        omitted_composite_dimensions: [],
      },
    ],
  };

  const popJoin = joinUrbanGridWithVulnerabilityScores(
    gridCells,
    scoresResp,
    "population_exposure",
  );
  assert.equal(popJoin.directionality, "vulnerability");
  assert.equal(popJoin.validRendered, 1);
  assert.equal(popJoin.unavailableRendered, 1);
  assert.equal(popJoin.records[0].h3_cell_id, "88618925a1fffff");
  assert.equal(popJoin.records[0].score, 80.1);
  assert.equal(popJoin.records[0].unavailable, false);
  assert.equal(popJoin.records[1].h3_cell_id, "88618925a3fffff");
  assert.equal(popJoin.records[1].unavailable, true);

  const greenJoin = joinUrbanGridWithVulnerabilityScores(
    gridCells,
    scoresResp,
    "green_cooling_capacity",
  );
  assert.equal(greenJoin.directionality, "resilience");
  assert.equal(greenJoin.validRendered, 2);
  assert.equal(greenJoin.records[0].score, 45.2);
  assert.equal(greenJoin.records[1].score, 18.0);
});

test("joinUrbanGridWithAccessibilityScores joins by exact h3_cell_id, preserves disconnected/unmapped status, and formats walk distances", () => {
  const gridCells: UrbanGridResponse["cells"] = [
    {
      h3_cell_id: "88618925a1fffff",
      centroid_latitude: 12.97,
      centroid_longitude: 77.59,
      polygon: [[77.59, 12.97], [77.6, 12.97], [77.6, 12.98], [77.59, 12.97]],
      resolution: 8,
    },
    {
      h3_cell_id: "88618925a3fffff",
      centroid_latitude: 12.93,
      centroid_longitude: 77.67,
      polygon: [[77.67, 12.93], [77.68, 12.93], [77.68, 12.94], [77.67, 12.93]],
      resolution: 8,
    },
    {
      h3_cell_id: "88618925a5fffff",
      centroid_latitude: 12.85,
      centroid_longitude: 77.45,
      polygon: [[77.45, 12.85], [77.46, 12.85], [77.46, 12.86], [77.45, 12.85]],
      resolution: 8,
    },
  ];

  // Reverse order + disconnected cell + unmapped cell
  const accResp: UrbanAccessibilityGridScoresResponse = {
    location: "bengaluru",
    supported: true,
    h3_resolution: 8,
    distance_method: "walking_network_shortest_path",
    cell_count: 3,
    coverage_diagnostics: {},
    methodology: {},
    provenance: {},
    warnings: [],
    limitations: [],
    data_quality: "deployment_parquet_verified",
    cells: [
      {
        h3_cell_id: "88618925a5fffff",
        network_accessibility_score: null,
        network_connectivity_score: null,
        nearest_park_walk_m: null,
        nearest_hospital_walk_m: null,
        cell_snap_distance_m: null,
        park_snap_distance_m: null,
        hospital_snap_distance_m: null,
        walk_node_count: 0,
        walk_edge_length_m: 0,
        park_available: false,
        hospital_available: false,
        status: "unmapped_network",
        score_completeness: "unavailable",
      },
      {
        h3_cell_id: "88618925a3fffff",
        network_accessibility_score: null,
        network_connectivity_score: 22.0,
        nearest_park_walk_m: null,
        nearest_hospital_walk_m: null,
        cell_snap_distance_m: 45.0,
        park_snap_distance_m: null,
        hospital_snap_distance_m: null,
        walk_node_count: 4,
        walk_edge_length_m: 320,
        park_available: false,
        hospital_available: false,
        status: "disconnected",
        score_completeness: "unavailable",
      },
      {
        h3_cell_id: "88618925a1fffff",
        network_accessibility_score: 74.5,
        network_connectivity_score: 68.0,
        nearest_park_walk_m: 420.0,
        nearest_hospital_walk_m: 1350.0,
        cell_snap_distance_m: 12.0,
        park_snap_distance_m: 8.0,
        hospital_snap_distance_m: 15.0,
        walk_node_count: 180,
        walk_edge_length_m: 12500,
        park_available: true,
        hospital_available: true,
        status: "ok",
        score_completeness: "complete",
      },
    ],
  };

  const joined = joinUrbanGridWithAccessibilityScores(gridCells, accResp);
  assert.equal(joined.directionality, "resilience");
  assert.equal(joined.totalPolygons, 3);
  assert.equal(joined.validRendered, 1);
  assert.equal(joined.unavailableRendered, 2);
  assert.equal(joined.unmatchedAccessibilityCells, 0);
  assert.equal(joined.records[0].h3_cell_id, "88618925a1fffff");
  assert.equal(joined.records[0].score, 74.5);
  assert.equal(joined.records[0].unavailable, false);
  assert.equal(joined.records[1].unavailable, true);
  assert.equal(joined.records[1].status, "disconnected");
  assert.equal(joined.records[2].unavailable, true);
  assert.equal(joined.records[2].status, "unmapped_network");

  assert.equal(formatWalkDistanceMeters(420), "420 m");
  assert.equal(formatWalkDistanceMeters(1350), "1.35 km");
  assert.equal(formatWalkDistanceMeters(null), "Unavailable");
  assert.equal(typeof fetchUrbanAccessibilityGridScores, "function");
});
