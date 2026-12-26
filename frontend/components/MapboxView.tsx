"use client";

import { useEffect, useRef, useState } from "react";
import mapboxgl, { type ExpressionSpecification } from "mapbox-gl";
import AreaRiskInspector, {
  type AreaRiskData,
} from "@/components/AreaRiskInspector";
import ClimateOverlay from "@/components/ClimateOverlay";
import type { MapCityNodeData } from "@/components/MapCityNode";
import type { RegionalMappingData } from "@/components/regionalTypes";
import {
  getClimateSurface,
  type ClimateSurfaceMetadata,
  type ClimateSurfaceResult,
  type UrbanCellVulnerabilityPackage,
  type UrbanH3LayerKey,
  type UrbanWeatherCellNowcast,
} from "@/lib/api/mockClient";
import {
  buildAdaptationPriorityGeoJson,
  buildWardChoroplethGeoJson,
  formatWalkDistanceMeters,
  isLstCellAvailable,
  joinUrbanGridWithAccessibilityScores,
  joinUrbanGridWithClimateHeatHazard,
  joinUrbanGridWithLstPredictions,
  joinUrbanGridWithVulnerabilityScores,
  normalizeDeltaLstToColorScore,
  type AdaptationPriorityWardsResponse,
  type AdminBoundariesResponse,
  type AdminUnitProperties,
  type AirQualityOverviewResponse,
  type FullGridVulnerabilityLayerKey,
  type GbaCorporationName,
  type HistoricalHeatGridScoresResponse,
  type HistoricalHeatWardScoresResponse,
  type MetroAdminLevelKey,
  type UrbanAccessibilityGridScoresResponse,
  type UrbanClimateResponse,
  type UrbanGridCell,
  type UrbanLstCellPrediction,
  type UrbanLstPredictionResponse,
  type UrbanVulnerabilityGridScoresResponse,
  type UrbanWardBoundariesResponse,
  type UrbanWardGridScoresResponse,
} from "@/lib/api";
import {
  DEFAULT_CONTEXT_OVERLAYS,
  type BasemapMode,
  type MapContextOverlayState,
} from "@/components/map/mapLayerRegistry";
import {
  addCustomLayerForBasemap,
  applyBasemapEnhancements,
  applyStreetNetworkVisibility,
  buildAnalyticalFillOpacityExpression,
  getBasemapStyleUrl,
  isStandardBasemap,
  syncCameraForBasemap,
} from "@/components/map/basemapManager";
import { applyMorphologyLayers } from "@/components/map/morphologyLayerManager";
import {
  METRO_ADMIN_VISUAL_SPECS,
  applyMetroAdminOverlays,
  extractAdminUnitFromFeature,
} from "@/components/map/metroAdminOverlayManager";
import { applyAirQualityOverlays } from "@/components/map/airQualityOverlayManager";
import {
  createRegionClimateSurface,
  type ClimateOverlayRenderModel,
  type RegionClimateFeatureCollection,
  type RegionBoundaryFeatureCollection,
} from "@/lib/climateOverlaySimulation";
import type { LocalUrbanCellData } from "@/lib/localCellSimulation";

interface MapboxViewProps {
  mapId?: string;
  cities: MapCityNodeData[];
  selectedCityName: string;
  focusedCityName: string;
  focusRequestId: number;
  areaRisk: AreaRiskData | null;
  regionalMapping: RegionalMappingData | null;
  regionBoundary: RegionBoundaryFeatureCollection | null;
  localUrbanCell: LocalUrbanCellData | null;
  climateOverlayEnabled: boolean;
  climateOverlays: ClimateOverlayRenderModel[];
  onSelectCity: (city: MapCityNodeData) => void;
  onInspectArea: (position: {
    x: number;
    y: number;
    latitude: number;
    longitude: number;
  }) => void;
  syncedView?: SyncedMapView | null;
  onViewChange?: (view: SyncedMapView) => void;
  onClimateSurfaceMetadata?: (metadata: ClimateSurfaceMetadata | null) => void;
  onClimateCellSelect?: (cell: {
    gridCellId: string;
    layerType: string;
    normalizedScore: number;
    sampledValue: number;
    rasterSource: string;
    confidenceLevel: string;
  }) => void;
  urbanH3Enabled?: boolean;
  urbanH3Cells?: UrbanCellVulnerabilityPackage[];
  urbanGridCells?: UrbanGridCell[];
  urbanWeatherCells?: UrbanWeatherCellNowcast[];
  urbanLstPredictions?: UrbanLstCellPrediction[];
  urbanLstResponse?: UrbanLstPredictionResponse | null;
  urbanClimateResponse?: UrbanClimateResponse | null;
  urbanVulnGridScores?: UrbanVulnerabilityGridScoresResponse | null;
  urbanAccessibilityResponse?: UrbanAccessibilityGridScoresResponse | null;
  urbanH3Layer?: UrbanH3LayerKey;
  urbanH3Opacity?: number;
  selectedUrbanH3CellId?: string | null;
  onSelectUrbanH3Cell?: (cellId: string) => void;
  geographyMode?: "h3" | "wards";
  wardBoundaries?: UrbanWardBoundariesResponse | null;
  wardGridScores?: UrbanWardGridScoresResponse | null;
  wardAdaptationPriority?: AdaptationPriorityWardsResponse | null;
  corporationFilter?: GbaCorporationName | null;
  selectedWardUid?: string | null;
  onSelectWard?: (wardUid: string) => void;
  basemapMode?: BasemapMode;
  contextOverlays?: MapContextOverlayState;
  metroAdminBoundaries?: Partial<
    Record<MetroAdminLevelKey, AdminBoundariesResponse>
  >;
  airQualityOverview?: AirQualityOverviewResponse | null;
  viirsGridScores?: HistoricalHeatGridScoresResponse | null;
  viirsWardScores?: HistoricalHeatWardScoresResponse | null;
  selectedAdminUnitId?: string | null;
  onSelectAdminUnit?: (unit: AdminUnitProperties) => void;
  searchTarget?: {
    name: string;
    lat: number;
    lon: number;
    zoom?: number;
    requestId: number;
  } | null;
}

const MAPBOX_STYLE = "mapbox://styles/mapbox/dark-v11";
const REGION_CLIMATE_SOURCE_ID = "future-cities-region-climate-surface";
const REGION_BOUNDARY_SOURCE_ID = "future-cities-region-boundary";
const REGION_CLIMATE_LAYER_ID = "future-cities-region-climate-fill";
const REGION_BOUNDARY_LAYER_ID = "future-cities-region-boundary-line";
const LEGACY_CLIMATE_LAYER_IDS = [
  "future-cities-climate-surface-fill",
  "future-cities-climate-surface-line",
  "future-cities-climate-surface-heatmap",
];
const LEGACY_CLIMATE_SOURCE_IDS = ["future-cities-climate-surface"];
const URBAN_H3_SOURCE_ID = "future-cities-urban-h3-source";
const URBAN_H3_FILL_LAYER_ID = "future-cities-urban-h3-fill";
const URBAN_H3_LINE_LAYER_ID = "future-cities-urban-h3-line";
const URBAN_H3_HOVER_LAYER_ID = "future-cities-urban-h3-hover";
const URBAN_H3_SELECTED_LAYER_ID = "future-cities-urban-h3-selected";

const URBAN_WARD_SOURCE_ID = "future-cities-urban-ward-source";
const URBAN_WARD_FILL_LAYER_ID = "future-cities-urban-ward-fill";
const URBAN_WARD_LINE_LAYER_ID = "future-cities-urban-ward-line";
const URBAN_WARD_PARTIAL_LINE_LAYER_ID = "future-cities-urban-ward-partial-line";
const URBAN_WARD_HOVER_LAYER_ID = "future-cities-urban-ward-hover";
const URBAN_WARD_SELECTED_LAYER_ID = "future-cities-urban-ward-selected";
const URBAN_WARD_LABEL_LAYER_ID = "future-cities-urban-ward-label";
const URBAN_CORP_SOURCE_ID = "future-cities-urban-corp-source";
const URBAN_CORP_LINE_LAYER_ID = "future-cities-urban-corp-line";

const ALL_WARD_LAYER_IDS = [
  URBAN_WARD_FILL_LAYER_ID,
  URBAN_WARD_LINE_LAYER_ID,
  URBAN_WARD_PARTIAL_LINE_LAYER_ID,
  URBAN_WARD_HOVER_LAYER_ID,
  URBAN_WARD_SELECTED_LAYER_ID,
  URBAN_WARD_LABEL_LAYER_ID,
  URBAN_CORP_LINE_LAYER_ID,
] as const;

export interface SyncedMapView {
  center: [number, number];
  zoom: number;
  bearing: number;
  pitch: number;
  sourceId: string;
}

function hasMapLayer(map: mapboxgl.Map, layerId: string) {
  try {
    return Boolean(map.getStyle()?.layers?.some((layer) => layer.id === layerId));
  } catch {
    return false;
  }
}

function getClimateSurfaceColor(
  kind: ClimateOverlayRenderModel["kind"],
  colorProperty: ClimateOverlayRenderModel["colorProperty"],
  intensity: number,
): ExpressionSpecification {
  const riskValue = ["*", ["get", colorProperty], intensity];

  if (kind === "flood") {
    return [
      "interpolate",
      ["linear"],
      riskValue,
      0,
      "rgba(34,211,238,0.05)",
      42,
      "rgba(34,211,238,0.26)",
      68,
      "rgba(37,99,235,0.42)",
      98,
      "rgba(88,28,135,0.56)",
    ] as ExpressionSpecification;
  }

  if (kind === "comfort") {
    return [
      "interpolate",
      ["linear"],
      riskValue,
      0,
      "rgba(239,68,68,0.28)",
      42,
      "rgba(250,204,21,0.36)",
      68,
      "rgba(20,184,166,0.42)",
      100,
      "rgba(34,197,94,0.48)",
    ] as ExpressionSpecification;
  }

  if (kind === "livability") {
    return [
      "interpolate",
      ["linear"],
      ["*", ["-", 100, ["get", "livability"]], intensity],
      0,
      "rgba(20,184,166,0.18)",
      42,
      "rgba(250,204,21,0.32)",
      68,
      "rgba(249,115,22,0.44)",
      96,
      "rgba(127,29,29,0.58)",
    ] as ExpressionSpecification;
  }

  if (kind === "water") {
    return [
      "interpolate",
      ["linear"],
      riskValue,
      0,
      "rgba(34,211,238,0.12)",
      42,
      "rgba(250,204,21,0.3)",
      68,
      "rgba(249,115,22,0.44)",
      96,
      "rgba(127,29,29,0.58)",
    ] as ExpressionSpecification;
  }

  return [
    "interpolate",
    ["linear"],
    riskValue,
    0,
    "rgba(56,189,248,0.06)",
    44,
    "rgba(250,204,21,0.28)",
    62,
    "rgba(249,115,22,0.42)",
    82,
    "rgba(220,38,38,0.54)",
    112,
    "rgba(69,10,10,0.68)",
  ] as ExpressionSpecification;
}

function ensureRegionClimateLayers(
  map: mapboxgl.Map,
  regionalMapping: RegionalMappingData,
  regionBoundary: RegionBoundaryFeatureCollection,
  activeOverlay?: ClimateOverlayRenderModel,
  rasterSurface?: RegionClimateFeatureCollection | null,
) {
  removeLegacyClimateLayers(map);

  const climateSource = map.getSource(REGION_CLIMATE_SOURCE_ID) as
    | mapboxgl.GeoJSONSource
    | undefined;
  const boundarySource = map.getSource(REGION_BOUNDARY_SOURCE_ID) as
    | mapboxgl.GeoJSONSource
    | undefined;
  const boundary = regionBoundary;
  const climateSurface =
    createBoundaryClimateSurface(
      regionalMapping,
      boundary,
      activeOverlay,
      rasterSurface,
    );

  if (climateSource) {
    climateSource.setData(climateSurface);
  } else {
    map.addSource(REGION_CLIMATE_SOURCE_ID, {
      type: "geojson",
      data: climateSurface,
    });
  }

  if (boundarySource) {
    boundarySource.setData(boundary);
  } else {
    map.addSource(REGION_BOUNDARY_SOURCE_ID, {
      type: "geojson",
      data: boundary,
    });
  }

  if (!hasMapLayer(map, REGION_CLIMATE_LAYER_ID)) {
    const firstSymbolLayerId = map
      .getStyle()
      .layers?.find((layer) => layer.type === "symbol")?.id;

    map.addLayer(
      {
        id: REGION_CLIMATE_LAYER_ID,
        type: "fill",
        source: REGION_CLIMATE_SOURCE_ID,
        layout: { visibility: "none" },
        paint: {
          "fill-antialias": true,
          "fill-color": [
            "interpolate",
            ["linear"],
            ["get", "heat"],
            0,
            "rgba(56,189,248,0.06)",
            44,
            "rgba(250,204,21,0.28)",
            62,
            "rgba(249,115,22,0.42)",
            82,
            "rgba(220,38,38,0.54)",
            112,
            "rgba(69,10,10,0.68)",
          ],
          "fill-opacity": 0,
        },
      },
      firstSymbolLayerId,
    );
  }

  if (!hasMapLayer(map, REGION_BOUNDARY_LAYER_ID)) {
    map.addLayer({
      id: REGION_BOUNDARY_LAYER_ID,
      type: "line",
      source: REGION_BOUNDARY_SOURCE_ID,
      layout: { visibility: "none" },
      paint: {
        "line-color": "rgba(236,254,255,0.96)",
        "line-opacity": 0,
        "line-width": [
          "interpolate",
          ["linear"],
          ["zoom"],
          2,
          1.8,
          6,
          3.2,
          12,
          4.4,
        ],
        "line-blur": 0.2,
      },
    });
  }
}

function removeLegacyClimateLayers(map: mapboxgl.Map) {
  LEGACY_CLIMATE_LAYER_IDS.forEach((layerId) => {
    if (hasMapLayer(map, layerId)) {
      try {
        map.removeLayer(layerId);
      } catch {
        // Mapbox can dispose style internals during comparison-map remounts.
      }
    }
  });

  LEGACY_CLIMATE_SOURCE_IDS.forEach((sourceId) => {
    if (map.getSource(sourceId)) {
      map.removeSource(sourceId);
    }
  });
}

function getClimateSurfaceOpacity(opacity: number): ExpressionSpecification {
  return [
    "*",
    opacity,
    ["coalesce", ["get", "alpha"], 0.5],
  ] as ExpressionSpecification;
}

function createBoundaryClimateSurface(
  regionalMapping: RegionalMappingData,
  boundary: RegionBoundaryFeatureCollection,
  activeOverlay?: ClimateOverlayRenderModel,
  rasterSurface?: RegionClimateFeatureCollection | null,
): RegionClimateFeatureCollection {
  const fallbackSurface = createRegionClimateSurface(
    regionalMapping,
    activeOverlay,
  );
  const sourceSurface =
    rasterSurface && rasterSurface.features.length > 0
      ? rasterSurface
      : fallbackSurface;
  const summary = summarizeClimateSurface(sourceSurface);
  const activeScore = activeOverlay
    ? getSummaryScore(summary, activeOverlay.colorProperty)
    : summary.heat;
  const representativeCell = sourceSurface.features[0]?.properties;

  if (boundary.features.length === 0) {
    return fallbackSurface;
  }

  return {
    type: "FeatureCollection",
    features: boundary.features.map((boundaryFeature, index) => ({
      type: "Feature",
      properties: {
        ...summary,
        id: `${regionalMapping.inputLocation}-smooth-surface-${index}`,
        alpha: rasterSurface ? 0.34 : 0.28,
        gridCellId:
          representativeCell?.gridCellId ??
          `${regionalMapping.nearestGridCell}:regional-surface`,
        layerType:
          representativeCell?.layerType ?? activeOverlay?.id ?? "heat_risk",
        normalizedScore: activeScore,
        sampledValue: representativeCell?.sampledValue ?? activeScore,
        rasterSource:
          representativeCell?.rasterSource ??
          (rasterSurface
            ? "raster_surface_smoothed_to_boundary"
            : "simulated_boundary_surface"),
        confidenceLevel:
          representativeCell?.confidenceLevel ??
          (rasterSurface ? "Medium-high" : "Medium"),
      },
      geometry: boundaryFeature.geometry,
    })),
  };
}

function summarizeClimateSurface(surface: RegionClimateFeatureCollection) {
  const features = surface.features;

  if (features.length === 0) {
    return {
      heat: 58,
      flood: 42,
      comfort: 54,
      livability: 62,
      water: 46,
      alpha: 0.4,
    };
  }

  const totals = features.reduce(
    (sum, feature) => ({
      heat: sum.heat + feature.properties.heat,
      flood: sum.flood + feature.properties.flood,
      comfort: sum.comfort + feature.properties.comfort,
      livability: sum.livability + feature.properties.livability,
      water: sum.water + feature.properties.water,
      alpha: sum.alpha + feature.properties.alpha,
    }),
    { heat: 0, flood: 0, comfort: 0, livability: 0, water: 0, alpha: 0 },
  );
  const count = features.length;

  return {
    heat: Math.round(totals.heat / count),
    flood: Math.round(totals.flood / count),
    comfort: Math.round(totals.comfort / count),
    livability: Math.round(totals.livability / count),
    water: Math.round(totals.water / count),
    alpha: Math.min(0.56, Math.max(0.28, totals.alpha / count)),
  };
}

function getSummaryScore(
  summary: ReturnType<typeof summarizeClimateSurface>,
  colorProperty: ClimateOverlayRenderModel["colorProperty"],
) {
  return summary[colorProperty];
}

function clipSurfaceToBoundary(
  surface: RegionClimateFeatureCollection,
  boundary: RegionBoundaryFeatureCollection,
): RegionClimateFeatureCollection {
  const boundaryRing = boundary.features[0]?.geometry.coordinates[0];

  if (!boundaryRing) {
    return surface;
  }

  return {
    ...surface,
    features: surface.features.filter((feature) => {
      const ring = feature.geometry.coordinates[0];
      const center = getRingCenter(ring);

      return isPointInsideRing(center, boundaryRing);
    }),
  };
}

function getRingCenter(ring: number[][]): [number, number] {
  const totals = ring.reduce(
    (sum, coordinate) => [sum[0] + coordinate[0], sum[1] + coordinate[1]],
    [0, 0],
  );

  return [totals[0] / ring.length, totals[1] / ring.length];
}

function getBoundaryBounds(
  boundary: RegionBoundaryFeatureCollection,
): mapboxgl.LngLatBounds | null {
  if (boundary.features.length === 0) {
    return null;
  }

  const bounds = new mapboxgl.LngLatBounds();

  boundary.features.forEach((feature) => {
    feature.geometry.coordinates[0]?.forEach(([longitude, latitude]) => {
      bounds.extend([longitude, latitude]);
    });
  });

  return bounds;
}

function isPointInsideRing(point: [number, number], ring: number[][]) {
  const [longitude, latitude] = point;
  let inside = false;

  for (
    let index = 0, previous = ring.length - 1;
    index < ring.length;
    previous = index++
  ) {
    const [currentLongitude, currentLatitude] = ring[index];
    const [previousLongitude, previousLatitude] = ring[previous];
    const intersects =
      currentLatitude > latitude !== previousLatitude > latitude &&
      longitude <
        ((previousLongitude - currentLongitude) * (latitude - currentLatitude)) /
          (previousLatitude - currentLatitude || 1) +
          currentLongitude;

    if (intersects) {
      inside = !inside;
    }
  }

  return inside;
}

function applyClimateSurface(
  map: mapboxgl.Map,
  climateOverlayEnabled: boolean,
  activeOverlay: ClimateOverlayRenderModel | undefined,
  regionalMapping: RegionalMappingData | null,
  regionBoundary: RegionBoundaryFeatureCollection | null,
  rasterSurface: RegionClimateFeatureCollection | null,
) {
  if (!regionalMapping || !regionBoundary) {
    removeLegacyClimateLayers(map);

    if (hasMapLayer(map, REGION_CLIMATE_LAYER_ID)) {
      map.setLayoutProperty(REGION_CLIMATE_LAYER_ID, "visibility", "none");
      map.setPaintProperty(REGION_CLIMATE_LAYER_ID, "fill-opacity", 0);
    }

    if (hasMapLayer(map, REGION_BOUNDARY_LAYER_ID)) {
      map.setLayoutProperty(REGION_BOUNDARY_LAYER_ID, "visibility", "none");
      map.setPaintProperty(REGION_BOUNDARY_LAYER_ID, "line-opacity", 0);
    }

    return;
  }

  ensureRegionClimateLayers(
    map,
    regionalMapping,
    regionBoundary,
    activeOverlay,
    rasterSurface,
  );

  if (!climateOverlayEnabled || !activeOverlay) {
    map.setLayoutProperty(REGION_CLIMATE_LAYER_ID, "visibility", "none");
    map.setPaintProperty(REGION_CLIMATE_LAYER_ID, "fill-opacity", 0);
    map.setLayoutProperty(REGION_BOUNDARY_LAYER_ID, "visibility", "visible");
    map.setPaintProperty(REGION_BOUNDARY_LAYER_ID, "line-opacity", 0.92);
    return;
  }

  map.setLayoutProperty(REGION_CLIMATE_LAYER_ID, "visibility", "visible");
  map.setPaintProperty(
    REGION_CLIMATE_LAYER_ID,
    "fill-color",
    getClimateSurfaceColor(
      activeOverlay.kind,
      activeOverlay.colorProperty,
      activeOverlay.intensity,
    ),
  );
  map.setPaintProperty(
    REGION_CLIMATE_LAYER_ID,
    "fill-opacity",
    getClimateSurfaceOpacity(activeOverlay.opacity),
  );
  map.setLayoutProperty(REGION_BOUNDARY_LAYER_ID, "visibility", "visible");
  map.setPaintProperty(REGION_BOUNDARY_LAYER_ID, "line-opacity", 0.92);
}

function extractUrbanH3LayerScore(
  cell: UrbanCellVulnerabilityPackage,
  layer: UrbanH3LayerKey,
  weatherById: Map<string, UrbanWeatherCellNowcast>,
  lstById: Map<string, UrbanLstCellPrediction>,
): { score: number; unavailable: boolean; directionality: "vulnerability" | "resilience" | "diverging_lst" } {
  if (layer === "predicted_lst_anomaly") {
    const pred = lstById.get(cell.h3_cell_id);
    if (!isLstCellAvailable(pred)) {
      return { score: 0, unavailable: true, directionality: "diverging_lst" };
    }
    const normalized = normalizeDeltaLstToColorScore(pred?.predicted_delta_lst_c);
    return {
      score: normalized ?? 0,
      unavailable: normalized === null,
      directionality: "diverging_lst",
    };
  }
  if (layer === "live_rain_nowcast") {
    const w = weatherById.get(cell.h3_cell_id);
    const unavail = Boolean(!w || w.unavailable || w.rain_intensity_score === null || w.rain_intensity_score === undefined);
    return { score: Number(w?.rain_intensity_score ?? 0), unavailable: unavail, directionality: "vulnerability" };
  }
  if (layer === "live_temperature_nowcast") {
    const w = weatherById.get(cell.h3_cell_id);
    const unavail = Boolean(!w || w.unavailable || w.live_heat_score === null || w.live_heat_score === undefined);
    return { score: Number(w?.live_heat_score ?? 0), unavailable: unavail, directionality: "vulnerability" };
  }
  if (layer === "heat_sensitivity_proxy") {
    const comp = cell.heat_sensitivity_proxy_index;
    const unavail = Boolean(comp.unavailable || comp.score === null || comp.score === undefined);
    return { score: Number(comp.score ?? 0), unavailable: unavail, directionality: "vulnerability" };
  }
  if (layer === "green_cooling_capacity") {
    const comp = cell.green_cooling_capacity_index;
    const unavail = Boolean(comp.unavailable || comp.score === null || comp.score === undefined);
    return { score: Number(comp.score ?? 0), unavailable: unavail, directionality: "resilience" };
  }
  if (layer === "heat_hazard") {
    const comp = cell.heat_hazard_index;
    const unavail = Boolean(comp.unavailable || comp.score === null || comp.score === undefined);
    return { score: Number(comp.score ?? 0), unavailable: unavail, directionality: "vulnerability" };
  }
  if (layer === "network_accessibility") {
    const comp = cell.network_accessibility_index;
    const unavail = Boolean(comp.unavailable || comp.score === null || comp.score === undefined);
    return { score: Number(comp.score ?? 0), unavailable: unavail, directionality: "resilience" };
  }
  if (layer === "population_exposure") {
    const comp = cell.population_exposure_index;
    const unavail = Boolean(comp.unavailable || comp.score === null || comp.score === undefined);
    return { score: Number(comp.score ?? 0), unavailable: unavail, directionality: "vulnerability" };
  }
  const comp = cell.composite_heat_vulnerability;
  const unavail = Boolean(comp.unavailable || comp.score === null || comp.score === undefined);
  return { score: Number(comp.score ?? 0), unavailable: unavail, directionality: "vulnerability" };
}

const H3_LAYER_HOVER_TITLE: Record<UrbanH3LayerKey, string> = {
  adaptation_priority: "Adaptation Priority Index (API)",
  predicted_lst_anomaly: "Track B Surface ΔLST",
  viirs_day_lst: "VIIRS Daytime LST (2021–2025)",
  viirs_night_lst: "VIIRS Nighttime LST (2021–2025)",
  viirs_day_night_diff: "VIIRS Day–Night LST Diff",
  heat_hazard: "CMIP6 Heat Hazard",
  composite_heat_vulnerability: "Composite Vulnerability",
  heat_sensitivity_proxy: "Surface Heat Sensitivity",
  green_cooling_capacity: "Green & Blue Cooling",
  population_exposure: "Population Exposure (2020)",
  network_accessibility: "Overall Accessibility",
  park_accessibility: "Park Accessibility",
  healthcare_accessibility: "Healthcare Accessibility",
  street_connectivity: "Street Connectivity",
  live_rain_nowcast: "Live Rain Nowcast",
  live_temperature_nowcast: "Live Temperature Nowcast",
};

function getUrbanH3FillColorExpression(
  activeLayer: UrbanH3LayerKey,
  directionality: "vulnerability" | "resilience" | "diverging_lst",
): ExpressionSpecification {
  let ramp: ExpressionSpecification;

  if (activeLayer === "predicted_lst_anomaly" || directionality === "diverging_lst") {
    // Diverging cool-to-hot ramp around 0.0 °C terrestrial median (score = 50)
    ramp = [
      "interpolate",
      ["linear"],
      ["get", "score"],
      0,
      "rgba(14,165,233,0.72)",
      25,
      "rgba(56,189,248,0.56)",
      50,
      "rgba(148,163,184,0.30)",
      69,
      "rgba(245,158,11,0.62)",
      85,
      "rgba(234,88,12,0.74)",
      100,
      "rgba(185,28,28,0.84)",
    ] as ExpressionSpecification;
  } else if (activeLayer === "adaptation_priority") {
    // Fixed-threshold decision-support ramp: <40 Low slate, 40-55 Mod amber, 55-70 High orange, >=70 Very High crimson
    ramp = [
      "interpolate",
      ["linear"],
      ["get", "score"],
      25,
      "rgba(51,65,85,0.68)",
      40,
      "rgba(245,158,11,0.72)",
      55,
      "rgba(234,88,12,0.78)",
      70,
      "rgba(220,38,38,0.86)",
      85,
      "rgba(153,27,27,0.92)",
    ];
  } else if (activeLayer === "viirs_day_lst") {
    // NASA VIIRS observed daytime LST (26..42 °C -> score 0..100)
    ramp = [
      "interpolate",
      ["linear"],
      ["get", "score"],
      0,
      "rgba(56,189,248,0.62)",
      35,
      "rgba(250,204,21,0.68)",
      70,
      "rgba(234,88,12,0.78)",
      100,
      "rgba(153,27,27,0.88)",
    ] as ExpressionSpecification;
  } else if (activeLayer === "viirs_night_lst") {
    // NASA VIIRS observed nighttime LST (16..26 °C -> score 0..100)
    ramp = [
      "interpolate",
      ["linear"],
      ["get", "score"],
      0,
      "rgba(30,58,138,0.70)",
      45,
      "rgba(147,51,234,0.74)",
      80,
      "rgba(236,72,153,0.80)",
      100,
      "rgba(245,158,11,0.88)",
    ] as ExpressionSpecification;
  } else if (activeLayer === "viirs_day_night_diff") {
    // NASA VIIRS Day minus Night LST contrast (6..20 °C -> score 0..100)
    ramp = [
      "interpolate",
      ["linear"],
      ["get", "score"],
      0,
      "rgba(15,118,110,0.70)",
      50,
      "rgba(56,189,248,0.68)",
      100,
      "rgba(245,158,11,0.84)",
    ] as ExpressionSpecification;
  } else if (activeLayer === "heat_hazard") {
    // Sequential thermal amber-to-crimson ramp for CMIP6 macro heat hazard
    ramp = [
      "interpolate",
      ["linear"],
      ["get", "score"],
      0,
      "rgba(254,240,138,0.34)",
      35,
      "rgba(251,191,36,0.48)",
      65,
      "rgba(234,88,12,0.62)",
      85,
      "rgba(185,28,28,0.72)",
      100,
      "rgba(127,29,29,0.82)",
    ] as ExpressionSpecification;
  } else if (activeLayer === "composite_heat_vulnerability") {
    // Distinct slate-indigo-violet-rose sequential ramp for composite vulnerability
    ramp = [
      "interpolate",
      ["linear"],
      ["get", "score"],
      0,
      "rgba(51,65,85,0.36)",
      35,
      "rgba(99,102,241,0.48)",
      65,
      "rgba(168,85,247,0.58)",
      85,
      "rgba(225,29,72,0.68)",
      100,
      "rgba(136,19,55,0.80)",
    ] as ExpressionSpecification;
  } else if (activeLayer === "heat_sensitivity_proxy") {
    // Warm ochre-to-terracotta sequential ramp for surface heat sensitivity
    ramp = [
      "interpolate",
      ["linear"],
      ["get", "score"],
      0,
      "rgba(71,85,105,0.32)",
      35,
      "rgba(217,119,6,0.46)",
      65,
      "rgba(194,65,12,0.58)",
      85,
      "rgba(154,52,18,0.68)",
      100,
      "rgba(124,45,18,0.80)",
    ] as ExpressionSpecification;
  } else if (activeLayer === "green_cooling_capacity") {
    // Muted earth-to-emerald forest sequential ramp (higher = stronger cooling)
    ramp = [
      "interpolate",
      ["linear"],
      ["get", "score"],
      0,
      "rgba(120,53,15,0.44)",
      35,
      "rgba(101,163,13,0.46)",
      70,
      "rgba(16,185,129,0.56)",
      100,
      "rgba(4,120,87,0.72)",
    ] as ExpressionSpecification;
  } else if (activeLayer === "population_exposure") {
    // Density-oriented slate-blue-violet-orchid ramp for WorldPop 2020 exposure
    ramp = [
      "interpolate",
      ["linear"],
      ["get", "score"],
      0,
      "rgba(30,41,59,0.34)",
      35,
      "rgba(59,130,246,0.46)",
      65,
      "rgba(139,92,246,0.58)",
      85,
      "rgba(192,38,211,0.68)",
      100,
      "rgba(240,171,252,0.80)",
    ] as ExpressionSpecification;
  } else if (
    activeLayer === "network_accessibility" ||
    activeLayer === "street_connectivity"
  ) {
    // Infrastructure teal/cyan sequential ramp for walking-network accessibility
    ramp = [
      "interpolate",
      ["linear"],
      ["get", "score"],
      0,
      "rgba(51,65,85,0.42)",
      35,
      "rgba(14,116,144,0.50)",
      70,
      "rgba(6,182,212,0.60)",
      100,
      "rgba(45,212,191,0.76)",
    ] as ExpressionSpecification;
  } else if (activeLayer === "park_accessibility") {
    // Emerald green proximity ramp for park walking accessibility
    ramp = [
      "interpolate",
      ["linear"],
      ["get", "score"],
      0,
      "rgba(51,65,85,0.40)",
      35,
      "rgba(5,150,105,0.50)",
      70,
      "rgba(16,185,129,0.62)",
      100,
      "rgba(110,231,183,0.78)",
    ] as ExpressionSpecification;
  } else if (activeLayer === "healthcare_accessibility") {
    // Sky-blue proximity ramp for healthcare walking accessibility
    ramp = [
      "interpolate",
      ["linear"],
      ["get", "score"],
      0,
      "rgba(51,65,85,0.40)",
      35,
      "rgba(3,105,161,0.50)",
      70,
      "rgba(14,165,233,0.62)",
      100,
      "rgba(125,211,252,0.78)",
    ] as ExpressionSpecification;
  } else if (directionality === "resilience") {
    ramp = [
      "interpolate",
      ["linear"],
      ["get", "score"],
      0,
      "rgba(120,53,15,0.44)",
      45,
      "rgba(101,163,13,0.46)",
      75,
      "rgba(16,185,129,0.56)",
      100,
      "rgba(4,120,87,0.72)",
    ] as ExpressionSpecification;
  } else {
    ramp = [
      "interpolate",
      ["linear"],
      ["get", "score"],
      0,
      "rgba(51,65,85,0.36)",
      38,
      "rgba(250,204,21,0.44)",
      62,
      "rgba(249,115,22,0.56)",
      82,
      "rgba(225,29,72,0.66)",
      100,
      "rgba(136,19,55,0.78)",
    ] as ExpressionSpecification;
  }

  return [
    "case",
    ["==", ["get", "unavailable"], true],
    "rgba(51,65,85,0.24)",
    ramp,
  ] as ExpressionSpecification;
}

const FULL_GRID_VULN_LAYERS = new Set<string>([
  "composite_heat_vulnerability",
  "heat_sensitivity_proxy",
  "green_cooling_capacity",
  "population_exposure",
]);

const ACCESSIBILITY_H3_LAYERS = new Set<string>([
  "network_accessibility",
  "park_accessibility",
  "healthcare_accessibility",
  "street_connectivity",
]);

const VIIRS_HISTORICAL_LAYERS = new Set<string>([
  "viirs_day_lst",
  "viirs_night_lst",
  "viirs_day_night_diff",
]);

function normalizeViirsTempToScore(
  layer: UrbanH3LayerKey,
  val: number | null | undefined,
): number | null {
  if (val === null || val === undefined || !Number.isFinite(val)) return null;
  const [lo, hi] =
    layer === "viirs_night_lst"
      ? [16, 26]
      : layer === "viirs_day_night_diff"
        ? [6, 20]
        : [26, 42];
  return Math.max(0, Math.min(100, ((val - lo) / (hi - lo)) * 100));
}

function applyUrbanH3Surface(
  map: mapboxgl.Map,
  enabled: boolean,
  cells: UrbanCellVulnerabilityPackage[],
  gridCells: UrbanGridCell[],
  weatherCells: UrbanWeatherCellNowcast[],
  lstPredictions: UrbanLstCellPrediction[],
  lstResponse: UrbanLstPredictionResponse | null | undefined,
  climateResponse: UrbanClimateResponse | null | undefined,
  vulnGridScores: UrbanVulnerabilityGridScoresResponse | null | undefined,
  accessibilityResponse: UrbanAccessibilityGridScoresResponse | null | undefined,
  viirsGridScores: HistoricalHeatGridScoresResponse | null | undefined,
  activeLayer: UrbanH3LayerKey,
  selectedCellId: string | null | undefined,
  fillOpacity: number,
  basemapMode: BasemapMode,
  showH3Wireframe: boolean,
) {
  const useFullGridForLst =
    activeLayer === "predicted_lst_anomaly" && gridCells.length > 0;
  const useFullGridForViirs =
    VIIRS_HISTORICAL_LAYERS.has(activeLayer) &&
    gridCells.length > 0 &&
    Boolean(viirsGridScores?.cells?.length);
  const useFullGridForClimateHazard =
    activeLayer === "heat_hazard" &&
    gridCells.length > 0 &&
    Boolean(climateResponse?.supported);
  const useFullGridForVulnScores =
    FULL_GRID_VULN_LAYERS.has(activeLayer) &&
    gridCells.length > 0 &&
    Boolean(vulnGridScores?.supported);
  const useFullGridForAccessibility =
    ACCESSIBILITY_H3_LAYERS.has(activeLayer) &&
    gridCells.length > 0 &&
    Boolean(accessibilityResponse?.supported);

  const isWardOnlyLayerInH3 =
    enabled && activeLayer === "adaptation_priority";

  if (
    (!enabled && !showH3Wireframe) ||
    isWardOnlyLayerInH3
  ) {
    if (isWardOnlyLayerInH3 && gridCells.length > 0) {
      // Never extrapolate ward-only Adaptation Priority Index onto H3 cells;
      // hide fill and display only subtle H3 wireframe until user switches to GBA Wards.
      [
        URBAN_H3_FILL_LAYER_ID,
        URBAN_H3_HOVER_LAYER_ID,
        URBAN_H3_SELECTED_LAYER_ID,
      ].forEach((layerId) => {
        if (hasMapLayer(map, layerId)) {
          map.setLayoutProperty(layerId, "visibility", "none");
        }
      });
      if (hasMapLayer(map, URBAN_H3_LINE_LAYER_ID)) {
        map.setLayoutProperty(URBAN_H3_LINE_LAYER_ID, "visibility", "visible");
      }
      return;
    }
    [
      URBAN_H3_FILL_LAYER_ID,
      URBAN_H3_LINE_LAYER_ID,
      URBAN_H3_HOVER_LAYER_ID,
      URBAN_H3_SELECTED_LAYER_ID,
    ].forEach(
      (layerId) => {
        if (hasMapLayer(map, layerId)) {
          map.setLayoutProperty(layerId, "visibility", "none");
        }
      },
    );
    return;
  }

  if (
    !enabled &&
    showH3Wireframe &&
    gridCells.length > 0
  ) {
    // Wireframe-only H3 grid overlay while viewing GBA wards
    const wireframeGeoJson: GeoJSON.FeatureCollection<GeoJSON.Polygon> = {
      type: "FeatureCollection",
      features: gridCells.map((c) => ({
        type: "Feature" as const,
        properties: { h3_cell_id: c.h3_cell_id, score: 0, unavailable: true, selected: false },
        geometry: { type: "Polygon" as const, coordinates: [c.polygon] },
      })),
    };
    const existingSource = map.getSource(URBAN_H3_SOURCE_ID) as
      | mapboxgl.GeoJSONSource
      | undefined;
    if (existingSource) {
      existingSource.setData(wireframeGeoJson);
    } else {
      map.addSource(URBAN_H3_SOURCE_ID, {
        type: "geojson",
        promoteId: "h3_cell_id",
        data: wireframeGeoJson,
      });
    }
    [URBAN_H3_FILL_LAYER_ID, URBAN_H3_HOVER_LAYER_ID, URBAN_H3_SELECTED_LAYER_ID].forEach(
      (layerId) => {
        if (hasMapLayer(map, layerId)) {
          map.setLayoutProperty(layerId, "visibility", "none");
        }
      },
    );
    if (!hasMapLayer(map, URBAN_H3_LINE_LAYER_ID)) {
      addCustomLayerForBasemap(
        map,
        {
          id: URBAN_H3_LINE_LAYER_ID,
          type: "line",
          source: URBAN_H3_SOURCE_ID,
          minzoom: 10.5,
          layout: { visibility: "visible" },
          paint: {
            "line-color": "rgba(148,163,184,0.22)",
            "line-width": 0.7,
          },
        },
        basemapMode,
      );
    } else {
      map.setLayoutProperty(URBAN_H3_LINE_LAYER_ID, "visibility", "visible");
    }
    return;
  }

  if (
    !enabled ||
    (!useFullGridForLst &&
      !useFullGridForViirs &&
      !useFullGridForClimateHazard &&
      !useFullGridForVulnScores &&
      !useFullGridForAccessibility &&
      cells.length === 0)
  ) {
    [
      URBAN_H3_FILL_LAYER_ID,
      URBAN_H3_LINE_LAYER_ID,
      URBAN_H3_HOVER_LAYER_ID,
      URBAN_H3_SELECTED_LAYER_ID,
    ].forEach(
      (layerId) => {
        if (hasMapLayer(map, layerId)) {
          map.setLayoutProperty(layerId, "visibility", "none");
        }
      },
    );
    return;
  }

  let directionality: "vulnerability" | "resilience" | "diverging_lst" = "vulnerability";
  let features: GeoJSON.Feature<GeoJSON.Polygon>[];
  const hoverLayerName = H3_LAYER_HOVER_TITLE[activeLayer] ?? activeLayer;

  if (useFullGridForViirs && viirsGridScores) {
    const byId = new Map(viirsGridScores.cells.map((c) => [c.h3_index, c]));
    features = gridCells.map((cell) => {
      const rec = byId.get(cell.h3_cell_id);
      const rawVal =
        activeLayer === "viirs_day_lst"
          ? rec?.day_lst_c
          : activeLayer === "viirs_night_lst"
            ? rec?.night_lst_c
            : rec?.day_night_diff_c;
      const score = normalizeViirsTempToScore(activeLayer, rawVal);
      const unavail = score === null;
      return {
        type: "Feature" as const,
        properties: {
          h3_cell_id: cell.h3_cell_id,
          score: score ?? 0,
          unavailable: unavail,
          selected: cell.h3_cell_id === selectedCellId,
          hover_layer: `${hoverLayerName} (${viirsGridScores.season_label})`,
          hover_value:
            unavail || rawVal === null || rawVal === undefined
              ? "Unavailable"
              : `${rawVal.toFixed(2)} °C · ${rec?.viirs_pixel_id ?? "VIIRS 1km"}`,
        },
        geometry: {
          type: "Polygon" as const,
          coordinates: [cell.polygon],
        },
      };
    });
  } else if (useFullGridForLst) {
    directionality = "diverging_lst";
    const joined = joinUrbanGridWithLstPredictions(gridCells, lstResponse);
    features = joined.records.map((rec) => ({
      type: "Feature" as const,
      properties: {
        h3_cell_id: rec.h3_cell_id,
        score: rec.score,
        unavailable: rec.unavailable,
        selected: rec.h3_cell_id === selectedCellId,
        hover_layer: hoverLayerName,
        hover_value:
          rec.unavailable || rec.predicted_delta_lst_c === null
            ? `Unavailable (${rec.status ?? "excluded"})`
            : `${rec.predicted_delta_lst_c >= 0 ? "+" : ""}${rec.predicted_delta_lst_c.toFixed(2)} °C`,
      },
      geometry: {
        type: "Polygon" as const,
        coordinates: [rec.polygon],
      },
    }));
  } else if (useFullGridForClimateHazard) {
    directionality = "vulnerability";
    const joined = joinUrbanGridWithClimateHeatHazard(gridCells, climateResponse);
    features = joined.records.map((rec) => ({
      type: "Feature" as const,
      properties: {
        h3_cell_id: rec.h3_cell_id,
        score: rec.score,
        unavailable: rec.unavailable,
        selected: rec.h3_cell_id === selectedCellId,
        hover_layer: hoverLayerName,
        hover_value: rec.unavailable
          ? "Unavailable"
          : rec.future_tmax_c !== null && rec.future_tmax_c !== undefined
            ? `${rec.score.toFixed(1)} / 100 · ${rec.future_tmax_c.toFixed(1)} °C Tmax`
            : `${rec.score.toFixed(1)} / 100`,
      },
      geometry: {
        type: "Polygon" as const,
        coordinates: [rec.polygon],
      },
    }));
  } else if (useFullGridForVulnScores) {
    const joined = joinUrbanGridWithVulnerabilityScores(
      gridCells,
      vulnGridScores,
      activeLayer as FullGridVulnerabilityLayerKey,
    );
    directionality = joined.directionality;
    features = joined.records.map((rec) => ({
      type: "Feature" as const,
      properties: {
        h3_cell_id: rec.h3_cell_id,
        score: rec.score,
        unavailable: rec.unavailable,
        selected: rec.h3_cell_id === selectedCellId,
        hover_layer: hoverLayerName,
        hover_value: rec.unavailable ? "Unavailable" : `${rec.score.toFixed(1)} / 100`,
      },
      geometry: {
        type: "Polygon" as const,
        coordinates: [rec.polygon],
      },
    }));
  } else if (useFullGridForAccessibility) {
    const sublayer =
      activeLayer === "park_accessibility"
        ? "park"
        : activeLayer === "healthcare_accessibility"
          ? "healthcare"
          : activeLayer === "street_connectivity"
            ? "connectivity"
            : "overall";
    const joined = joinUrbanGridWithAccessibilityScores(
      gridCells,
      accessibilityResponse,
      sublayer,
    );
    directionality = joined.directionality;
    features = joined.records.map((rec) => {
      let hoverText: string;
      if (rec.unavailable) {
        hoverText = `Unavailable (${rec.status.replace(/_/g, " ")})`;
      } else if (sublayer === "park" || sublayer === "healthcare") {
        hoverText = `${formatWalkDistanceMeters(rec.raw_walk_m)} walk · ${rec.score.toFixed(0)}/100`;
      } else if (sublayer === "connectivity") {
        hoverText = `${rec.score.toFixed(1)} / 100 connectivity`;
      } else {
        hoverText = `${rec.score.toFixed(1)} / 100${rec.score_completeness === "partial" ? " (2/3)" : ""}`;
      }
      return {
        type: "Feature" as const,
        properties: {
          h3_cell_id: rec.h3_cell_id,
          score: rec.score,
          unavailable: rec.unavailable,
          selected: rec.h3_cell_id === selectedCellId,
          hover_layer: hoverLayerName,
          hover_value: hoverText,
        },
        geometry: {
          type: "Polygon" as const,
          coordinates: [rec.polygon],
        },
      };
    });
  } else {
    const weatherById = new Map(weatherCells.map((w) => [w.h3_cell_id, w]));
    const lstById = new Map(lstPredictions.map((p) => [p.h3_index, p]));
    features = cells.map((cell) => {
      const evaluated = extractUrbanH3LayerScore(cell, activeLayer, weatherById, lstById);
      directionality = evaluated.directionality;
      return {
        type: "Feature" as const,
        properties: {
          h3_cell_id: cell.h3_cell_id,
          score: evaluated.score,
          unavailable: evaluated.unavailable,
          selected: cell.h3_cell_id === selectedCellId,
          hover_layer: hoverLayerName,
          hover_value: evaluated.unavailable
            ? "Unavailable"
            : `${evaluated.score.toFixed(1)} / 100`,
        },
        geometry: {
          type: "Polygon" as const,
          coordinates: [cell.polygon],
        },
      };
    });
  }

  const geojson: GeoJSON.FeatureCollection<GeoJSON.Polygon> = {
    type: "FeatureCollection",
    features,
  };

  const existingSource = map.getSource(URBAN_H3_SOURCE_ID) as
    | mapboxgl.GeoJSONSource
    | undefined;
  if (existingSource) {
    existingSource.setData(geojson);
  } else {
    map.addSource(URBAN_H3_SOURCE_ID, {
      type: "geojson",
      promoteId: "h3_cell_id",
      data: geojson,
    });
  }

  const fillColorExpr = getUrbanH3FillColorExpression(activeLayer, directionality);
  const fillOpacityExpr = buildAnalyticalFillOpacityExpression(
    fillOpacity,
    basemapMode,
    false,
  );

  if (!hasMapLayer(map, URBAN_H3_FILL_LAYER_ID)) {
    addCustomLayerForBasemap(
      map,
      {
        id: URBAN_H3_FILL_LAYER_ID,
        type: "fill",
        source: URBAN_H3_SOURCE_ID,
        layout: { visibility: "visible" },
        paint: {
          "fill-antialias": true,
          "fill-color": fillColorExpr,
          "fill-opacity": fillOpacityExpr,
        },
      },
      basemapMode,
    );
  } else {
    map.setLayoutProperty(URBAN_H3_FILL_LAYER_ID, "visibility", "visible");
    map.setPaintProperty(URBAN_H3_FILL_LAYER_ID, "fill-color", fillColorExpr);
    map.setPaintProperty(URBAN_H3_FILL_LAYER_ID, "fill-opacity", fillOpacityExpr);
  }

  if (!hasMapLayer(map, URBAN_H3_LINE_LAYER_ID)) {
    addCustomLayerForBasemap(
      map,
      {
        id: URBAN_H3_LINE_LAYER_ID,
        type: "line",
        source: URBAN_H3_SOURCE_ID,
        layout: { visibility: "visible" },
        paint: {
          "line-color":
            basemapMode === "satellite"
              ? "rgba(226,232,240,0.26)"
              : "rgba(148,163,184,0.20)",
          "line-width": [
            "interpolate",
            ["linear"],
            ["zoom"],
            10,
            0.4,
            13,
            0.75,
            15,
            1.0,
          ],
        },
      },
      basemapMode,
    );
  } else {
    map.setLayoutProperty(URBAN_H3_LINE_LAYER_ID, "visibility", "visible");
  }

  if (!hasMapLayer(map, URBAN_H3_HOVER_LAYER_ID)) {
    addCustomLayerForBasemap(
      map,
      {
        id: URBAN_H3_HOVER_LAYER_ID,
        type: "line",
        source: URBAN_H3_SOURCE_ID,
        layout: { visibility: "visible" },
        paint: {
          "line-color": "rgba(241,245,249,0.92)",
          "line-width": [
            "case",
            ["boolean", ["feature-state", "hover"], false],
            2.0,
            0,
          ],
        },
      },
      basemapMode,
    );
  } else {
    map.setLayoutProperty(URBAN_H3_HOVER_LAYER_ID, "visibility", "visible");
  }

  if (!hasMapLayer(map, URBAN_H3_SELECTED_LAYER_ID)) {
    addCustomLayerForBasemap(
      map,
      {
        id: URBAN_H3_SELECTED_LAYER_ID,
        type: "line",
        source: URBAN_H3_SOURCE_ID,
        filter: ["==", ["get", "h3_cell_id"], selectedCellId ?? ""],
        layout: { visibility: "visible" },
        paint: {
          "line-color": "rgba(52,211,153,0.98)",
          "line-width": 2.8,
        },
      },
      basemapMode,
    );
  } else {
    map.setLayoutProperty(URBAN_H3_SELECTED_LAYER_ID, "visibility", "visible");
    map.setFilter(URBAN_H3_SELECTED_LAYER_ID, [
      "==",
      ["get", "h3_cell_id"],
      selectedCellId ?? "",
    ]);
  }
}

function applyUrbanWardSurface(
  map: mapboxgl.Map,
  enabled: boolean,
  wardBoundaries: UrbanWardBoundariesResponse | null | undefined,
  wardGridScores: UrbanWardGridScoresResponse | null | undefined,
  wardAdaptationPriority: AdaptationPriorityWardsResponse | null | undefined,
  viirsWardScores: HistoricalHeatWardScoresResponse | null | undefined,
  activeLayer: UrbanH3LayerKey,
  selectedWardUid: string | null | undefined,
  corporationFilter: GbaCorporationName | null | undefined,
  fillOpacity: number,
  basemapMode: BasemapMode,
  contextOverlays: MapContextOverlayState,
) {
  const showWardOutlinesOnly =
    !enabled &&
    Boolean(wardBoundaries?.wards_geojson) &&
    (contextOverlays.wardBoundaries ||
      contextOverlays.corporationBoundaries ||
      contextOverlays.gbaBoundary);

  if ((!enabled && !showWardOutlinesOnly) || !wardBoundaries?.wards_geojson) {
    ALL_WARD_LAYER_IDS.forEach((layerId) => {
      if (hasMapLayer(map, layerId)) {
        map.setLayoutProperty(layerId, "visibility", "none");
      }
    });
    return;
  }

  const { geojson } = VIIRS_HISTORICAL_LAYERS.has(activeLayer) && viirsWardScores
    ? (() => {
        const byUid = new Map(viirsWardScores.wards.map((w) => [w.gba_ward_uid, w]));
        const feats = wardBoundaries.wards_geojson.features
          .filter((f) => {
            if (!corporationFilter) return true;
            return String(f.properties?.corporation ?? "").toLowerCase() === corporationFilter.toLowerCase();
          })
          .map((f) => {
            const uid = String(f.properties?.gba_ward_uid ?? "");
            const rec = byUid.get(uid);
            const rawVal =
              activeLayer === "viirs_day_lst"
                ? rec?.day_lst_c
                : activeLayer === "viirs_night_lst"
                  ? rec?.night_lst_c
                  : rec?.day_night_diff_c;
            const score = normalizeViirsTempToScore(activeLayer, rawVal);
            const unavail = score === null;
            return {
              ...f,
              properties: {
                ...(f.properties ?? {}),
                gba_ward_uid: uid,
                ward_name: rec?.ward_name ?? f.properties?.ward_name ?? uid,
                corporation: rec?.corporation ?? f.properties?.corporation ?? "",
                score: score ?? 0,
                unavailable: unavail,
                partial: Boolean(rec?.is_small_ward_sub_viirs_1km),
                selected: uid === selectedWardUid,
                hover_layer: `${H3_LAYER_HOVER_TITLE[activeLayer]} (${viirsWardScores.season_label})`,
                hover_value:
                  unavail || rawVal === null || rawVal === undefined
                    ? "Unavailable"
                    : `${rawVal.toFixed(2)} °C (${rec?.unique_viirs_pixel_count ?? 1} px)`,
              },
            };
          });
        return {
          geojson: { type: "FeatureCollection" as const, features: feats },
        };
      })()
    : activeLayer === "adaptation_priority"
      ? buildAdaptationPriorityGeoJson(
          wardBoundaries.wards_geojson,
          wardAdaptationPriority ?? null,
          selectedWardUid ?? null,
          corporationFilter ?? null,
        )
      : buildWardChoroplethGeoJson(
          wardBoundaries.wards_geojson,
          wardGridScores,
          activeLayer as Parameters<typeof buildWardChoroplethGeoJson>[2],
          selectedWardUid,
          corporationFilter ?? null,
        );

  const existingWardSource = map.getSource(URBAN_WARD_SOURCE_ID) as
    | mapboxgl.GeoJSONSource
    | undefined;
  if (existingWardSource) {
    existingWardSource.setData(geojson);
  } else {
    map.addSource(URBAN_WARD_SOURCE_ID, {
      type: "geojson",
      promoteId: "gba_ward_uid",
      data: geojson,
    });
  }

  const corpFeatures = (wardBoundaries.corporations_geojson?.features ?? []).filter(
    (feat) => {
      if (!corporationFilter) return true;
      const corp = String(
        (feat.properties as Record<string, unknown> | null)?.corporation ?? "",
      );
      return corp.toLowerCase() === corporationFilter.toLowerCase();
    },
  );
  const corpGeoJson: GeoJSON.FeatureCollection = {
    type: "FeatureCollection",
    features: corpFeatures,
  };
  const existingCorpSource = map.getSource(URBAN_CORP_SOURCE_ID) as
    | mapboxgl.GeoJSONSource
    | undefined;
  if (existingCorpSource) {
    existingCorpSource.setData(corpGeoJson);
  } else {
    map.addSource(URBAN_CORP_SOURCE_ID, {
      type: "geojson",
      data: corpGeoJson,
    });
  }

  const directionality: "vulnerability" | "resilience" | "diverging_lst" =
    activeLayer === "predicted_lst_anomaly"
      ? "diverging_lst"
      : activeLayer === "green_cooling_capacity" ||
          activeLayer === "network_accessibility" ||
          activeLayer === "park_accessibility" ||
          activeLayer === "healthcare_accessibility" ||
          activeLayer === "street_connectivity"
        ? "resilience"
        : "vulnerability";
  const fillColorExpr = getUrbanH3FillColorExpression(activeLayer, directionality);
  const fillOpacityExpr = buildAnalyticalFillOpacityExpression(
    fillOpacity,
    basemapMode,
    true,
  );

  const fillVis = enabled ? "visible" : "none";
  const wardLineVis =
    (enabled || showWardOutlinesOnly) && contextOverlays.wardBoundaries
      ? "visible"
      : "none";
  const corpLineVis =
    (enabled || showWardOutlinesOnly) &&
    (contextOverlays.corporationBoundaries || contextOverlays.gbaBoundary)
      ? "visible"
      : "none";

  if (!hasMapLayer(map, URBAN_WARD_FILL_LAYER_ID)) {
    addCustomLayerForBasemap(
      map,
      {
        id: URBAN_WARD_FILL_LAYER_ID,
        type: "fill",
        source: URBAN_WARD_SOURCE_ID,
        layout: { visibility: fillVis },
        paint: {
          "fill-antialias": true,
          "fill-color": fillColorExpr,
          "fill-opacity": fillOpacityExpr,
        },
      },
      basemapMode,
    );
  } else {
    map.setLayoutProperty(URBAN_WARD_FILL_LAYER_ID, "visibility", fillVis);
    map.setPaintProperty(URBAN_WARD_FILL_LAYER_ID, "fill-color", fillColorExpr);
    map.setPaintProperty(URBAN_WARD_FILL_LAYER_ID, "fill-opacity", fillOpacityExpr);
  }

  if (!hasMapLayer(map, URBAN_WARD_LINE_LAYER_ID)) {
    addCustomLayerForBasemap(
      map,
      {
        id: URBAN_WARD_LINE_LAYER_ID,
        type: "line",
        source: URBAN_WARD_SOURCE_ID,
        layout: { visibility: wardLineVis },
        paint: {
          "line-color":
            basemapMode === "satellite"
              ? "rgba(241,245,249,0.52)"
              : "rgba(203,213,225,0.34)",
          "line-width": 0.9,
        },
      },
      basemapMode,
    );
  } else {
    map.setLayoutProperty(URBAN_WARD_LINE_LAYER_ID, "visibility", wardLineVis);
  }

  if (!hasMapLayer(map, URBAN_WARD_PARTIAL_LINE_LAYER_ID)) {
    addCustomLayerForBasemap(
      map,
      {
        id: URBAN_WARD_PARTIAL_LINE_LAYER_ID,
        type: "line",
        source: URBAN_WARD_SOURCE_ID,
        filter: ["==", ["get", "partial"], true],
        layout: { visibility: fillVis },
        paint: {
          "line-color": "rgba(251,191,36,0.78)",
          "line-width": 1.35,
          "line-dasharray": [2, 2],
        },
      },
      basemapMode,
    );
  } else {
    map.setLayoutProperty(URBAN_WARD_PARTIAL_LINE_LAYER_ID, "visibility", fillVis);
  }

  const isMetroReferenceOverlay = showWardOutlinesOnly;

  if (!hasMapLayer(map, URBAN_CORP_LINE_LAYER_ID)) {
    addCustomLayerForBasemap(
      map,
      {
        id: URBAN_CORP_LINE_LAYER_ID,
        type: "line",
        source: URBAN_CORP_SOURCE_ID,
        layout: { visibility: corpLineVis },
        paint: {
          "line-color": isMetroReferenceOverlay
            ? "rgba(52,211,153,0.95)"
            : basemapMode === "satellite"
              ? "rgba(110,231,183,0.86)"
              : "rgba(52,211,153,0.68)",
          "line-width": isMetroReferenceOverlay ? 2.6 : 2.0,
          "line-dasharray": isMetroReferenceOverlay ? [1, 0] : [4, 2],
        },
      },
      basemapMode,
      { slot: isMetroReferenceOverlay ? "top" : "middle" },
    );
  } else {
    map.setLayoutProperty(URBAN_CORP_LINE_LAYER_ID, "visibility", corpLineVis);
    map.setPaintProperty(
      URBAN_CORP_LINE_LAYER_ID,
      "line-color",
      isMetroReferenceOverlay
        ? "rgba(52,211,153,0.95)"
        : basemapMode === "satellite"
          ? "rgba(110,231,183,0.86)"
          : "rgba(52,211,153,0.68)",
    );
    map.setPaintProperty(
      URBAN_CORP_LINE_LAYER_ID,
      "line-width",
      isMetroReferenceOverlay ? 2.6 : 2.0,
    );
  }

  if (!hasMapLayer(map, URBAN_WARD_HOVER_LAYER_ID)) {
    addCustomLayerForBasemap(
      map,
      {
        id: URBAN_WARD_HOVER_LAYER_ID,
        type: "line",
        source: URBAN_WARD_SOURCE_ID,
        layout: { visibility: fillVis },
        paint: {
          "line-color": "rgba(241,245,249,0.92)",
          "line-width": [
            "case",
            ["boolean", ["feature-state", "hover"], false],
            2.2,
            0,
          ],
        },
      },
      basemapMode,
    );
  } else {
    map.setLayoutProperty(URBAN_WARD_HOVER_LAYER_ID, "visibility", fillVis);
  }

  if (!hasMapLayer(map, URBAN_WARD_SELECTED_LAYER_ID)) {
    addCustomLayerForBasemap(
      map,
      {
        id: URBAN_WARD_SELECTED_LAYER_ID,
        type: "line",
        source: URBAN_WARD_SOURCE_ID,
        filter: ["==", ["get", "gba_ward_uid"], selectedWardUid ?? ""],
        layout: { visibility: fillVis },
        paint: {
          "line-color": "rgba(52,211,153,0.98)",
          "line-width": 2.8,
        },
      },
      basemapMode,
    );
  } else {
    map.setLayoutProperty(URBAN_WARD_SELECTED_LAYER_ID, "visibility", fillVis);
    map.setFilter(URBAN_WARD_SELECTED_LAYER_ID, [
      "==",
      ["get", "gba_ward_uid"],
      selectedWardUid ?? "",
    ]);
  }

  if (!hasMapLayer(map, URBAN_WARD_LABEL_LAYER_ID)) {
    addCustomLayerForBasemap(
      map,
      {
        id: URBAN_WARD_LABEL_LAYER_ID,
        type: "symbol",
        source: URBAN_WARD_SOURCE_ID,
        minzoom: 12.2,
        layout: {
          visibility: enabled ? "visible" : "none",
          "text-field": ["get", "ward_name"],
          "text-size": 10.5,
          "text-max-width": 8,
          "text-allow-overlap": false,
        },
        paint: {
          "text-color": "rgba(226,232,240,0.92)",
          "text-halo-color": "rgba(9,14,22,0.92)",
          "text-halo-width": 1.2,
        },
      },
      basemapMode,
      { slot: "top", aboveSymbols: true },
    );
  } else {
    map.setLayoutProperty(
      URBAN_WARD_LABEL_LAYER_ID,
      "visibility",
      enabled ? "visible" : "none",
    );
  }
}

export default function MapboxView({
  mapId = "primary",
  cities,
  selectedCityName,
  focusedCityName,
  focusRequestId,
  areaRisk,
  regionalMapping,
  regionBoundary,
  localUrbanCell,
  climateOverlayEnabled,
  climateOverlays,
  onSelectCity,
  onInspectArea,
  syncedView,
  onViewChange,
  onClimateSurfaceMetadata,
  onClimateCellSelect,
  urbanH3Enabled = false,
  urbanH3Cells = [],
  urbanGridCells = [],
  urbanWeatherCells = [],
  urbanLstPredictions = [],
  urbanLstResponse = null,
  urbanClimateResponse = null,
  urbanVulnGridScores = null,
  urbanAccessibilityResponse = null,
  urbanH3Layer = "composite_heat_vulnerability",
  urbanH3Opacity = 0.74,
  selectedUrbanH3CellId = null,
  onSelectUrbanH3Cell,
  geographyMode = "h3",
  wardBoundaries = null,
  wardGridScores = null,
  wardAdaptationPriority = null,
  corporationFilter = null,
  selectedWardUid = null,
  onSelectWard,
  basemapMode = "dark",
  contextOverlays = DEFAULT_CONTEXT_OVERLAYS,
  metroAdminBoundaries = {},
  airQualityOverview = null,
  viirsGridScores = null,
  viirsWardScores = null,
  selectedAdminUnitId = null,
  onSelectAdminUnit,
  searchTarget = null,
}: MapboxViewProps) {
  const mapContainerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<mapboxgl.Map | null>(null);
  const markersRef = useRef<mapboxgl.Marker[]>([]);
  const regionalMarkerRef = useRef<mapboxgl.Marker | null>(null);
  const localCellMarkerRef = useRef<mapboxgl.Marker | null>(null);
  const searchMarkerRef = useRef<mapboxgl.Marker | null>(null);
  const surfaceCacheRef = useRef<Map<string, ClimateSurfaceResult>>(new Map());
  const hasFitInitialBoundsRef = useRef(false);
  const mapLoadedRef = useRef(false);
  const styleReadyRef = useRef(false);
  const isApplyingSyncedViewRef = useRef(false);
  const onInspectAreaRef = useRef(onInspectArea);
  const onViewChangeRef = useRef(onViewChange);
  const onSelectCityRef = useRef(onSelectCity);
  const onSelectWardRef = useRef(onSelectWard);
  const onSelectAdminUnitRef = useRef(onSelectAdminUnit);
  const basemapModeRef = useRef<BasemapMode>(basemapMode);
  const appliedStyleUrlRef = useRef<string>(getBasemapStyleUrl(basemapMode));
  const contextOverlaysRef = useRef<MapContextOverlayState>(contextOverlays);
  const urbanH3OpacityRef = useRef<number>(urbanH3Opacity);
  const selectedCellIdRef = useRef<string | null | undefined>(selectedUrbanH3CellId);
  const selectedWardUidRef = useRef<string | null | undefined>(selectedWardUid);
  onInspectAreaRef.current = onInspectArea;
  onViewChangeRef.current = onViewChange;
  onSelectCityRef.current = onSelectCity;
  onSelectWardRef.current = onSelectWard;
  onSelectAdminUnitRef.current = onSelectAdminUnit;
  basemapModeRef.current = basemapMode;
  contextOverlaysRef.current = contextOverlays;
  urbanH3OpacityRef.current = urbanH3Opacity;
  selectedCellIdRef.current = selectedUrbanH3CellId;
  selectedWardUidRef.current = selectedWardUid;
  const [styleEpoch, setStyleEpoch] = useState(0);

  const recordPerf = (
    kind: "data" | "visibility" | "paint" | "filter",
    durationMs: number,
  ) => {
    if (typeof window === "undefined") return;
    const w = window as unknown as {
      __fcMapPerf?: {
        dataCalls: number;
        visibilityCalls: number;
        paintCalls: number;
        filterCalls: number;
        lastVisibilityMs: number;
        lastDataMs: number;
      };
    };
    if (!w.__fcMapPerf) {
      w.__fcMapPerf = {
        dataCalls: 0,
        visibilityCalls: 0,
        paintCalls: 0,
        filterCalls: 0,
        lastVisibilityMs: 0,
        lastDataMs: 0,
      };
    }
    if (kind === "data") {
      w.__fcMapPerf.dataCalls += 1;
      w.__fcMapPerf.lastDataMs = Math.round(durationMs * 100) / 100;
    } else if (kind === "visibility") {
      w.__fcMapPerf.visibilityCalls += 1;
      w.__fcMapPerf.lastVisibilityMs = Math.round(durationMs * 100) / 100;
    } else if (kind === "paint") {
      w.__fcMapPerf.paintCalls += 1;
    } else if (kind === "filter") {
      w.__fcMapPerf.filterCalls += 1;
    }
  };
  const hoveredH3IdRef = useRef<string | null>(null);
  const hoveredWardUidRef = useRef<string | null>(null);
  const hoverTooltipRef = useRef<HTMLDivElement | null>(null);
  const hoverCellIdElRef = useRef<HTMLSpanElement | null>(null);
  const hoverLayerElRef = useRef<HTMLSpanElement | null>(null);
  const hoverValueElRef = useRef<HTMLSpanElement | null>(null);
  const [rasterSurface, setRasterSurface] =
    useState<RegionClimateFeatureCollection | null>(null);
  const hasMapboxToken = Boolean(process.env.NEXT_PUBLIC_MAPBOX_TOKEN);

  useEffect(() => {
    const token = process.env.NEXT_PUBLIC_MAPBOX_TOKEN;

    if (!mapContainerRef.current || mapRef.current || !token) {
      return;
    }

    mapboxgl.accessToken = token;

    const initialStyleUrl = getBasemapStyleUrl(basemapModeRef.current);
    appliedStyleUrlRef.current = initialStyleUrl;

    const map = new mapboxgl.Map({
      container: mapContainerRef.current,
      style: initialStyleUrl,
      center: [77.5946, 12.9716],
      zoom: 10.6,
      minZoom: 2.0,
      maxZoom: 18.5,
      projection: "mercator",
    });

    map.addControl(
      new mapboxgl.NavigationControl({ showCompass: false }),
      "top-right",
    );

    const resizeMap = () => {
      map.resize();
    };

    const fitMapToCities = () => {
      if (!mapContainerRef.current || hasFitInitialBoundsRef.current) {
        return;
      }

      const { width, height } = mapContainerRef.current.getBoundingClientRect();

      if (width < 320 || height < 320) {
        return;
      }

      try {
        resizeMap();
        map.fitBounds(
          [
            [77.44, 12.82],
            [77.78, 13.15],
          ],
          {
            padding: {
              top: Math.min(90, height * 0.14),
              bottom: Math.min(120, height * 0.18),
              left: Math.min(48, width * 0.06),
              right: Math.min(48, width * 0.06),
            },
            duration: 0,
          },
        );
        hasFitInitialBoundsRef.current = true;
      } catch {
        resizeMap();
      }
    };

    map.once("load", () => {
      mapLoadedRef.current = true;
      styleReadyRef.current = true;
      const isMobile =
        typeof window !== "undefined" && window.innerWidth < 768;
      if (!isStandardBasemap(basemapModeRef.current)) {
        map.setFog({
          color: "rgb(3, 8, 18)",
          "high-color": "rgb(12, 55, 72)",
          "horizon-blend": 0.08,
          "space-color": "rgb(0, 2, 8)",
          "star-intensity": 0.08,
        });
      }
      applyBasemapEnhancements(
        map,
        basemapModeRef.current,
        contextOverlaysRef.current,
      );
      applyMorphologyLayers(
        map,
        basemapModeRef.current,
        contextOverlaysRef.current,
        isMobile,
      );
      setStyleEpoch((epoch) => epoch + 1);
      window.requestAnimationFrame(fitMapToCities);
    });

    const resizeObserver = new ResizeObserver(() => {
      resizeMap();
      fitMapToCities();
    });
    resizeObserver.observe(mapContainerRef.current);

    const resizeTimeout = window.setTimeout(resizeMap, 450);
    const fitTimeout = window.setTimeout(fitMapToCities, 900);

    map.on("click", (event) => {
      if (!mapContainerRef.current) {
        return;
      }

      const bounds = mapContainerRef.current.getBoundingClientRect();
      const x =
        ((event.originalEvent.clientX - bounds.left) / bounds.width) * 100;
      const y =
        ((event.originalEvent.clientY - bounds.top) / bounds.height) * 100;

      onInspectAreaRef.current({
        x: Math.min(100, Math.max(0, x)),
        y: Math.min(100, Math.max(0, y)),
        latitude: event.lngLat.lat,
        longitude: event.lngLat.lng,
      });
    });

    map.on("move", () => {
      const viewChangeHandler = onViewChangeRef.current;
      if (!viewChangeHandler || isApplyingSyncedViewRef.current) {
        return;
      }

      const center = map.getCenter();

      viewChangeHandler({
        center: [center.lng, center.lat],
        zoom: map.getZoom(),
        bearing: map.getBearing(),
        pitch: map.getPitch(),
        sourceId: mapId,
      });
    });

    mapRef.current = map;

    return () => {
      window.clearTimeout(resizeTimeout);
      window.clearTimeout(fitTimeout);
      resizeObserver.disconnect();
      markersRef.current.forEach((marker) => marker.remove());
      markersRef.current = [];
      regionalMarkerRef.current?.remove();
      regionalMarkerRef.current = null;
      localCellMarkerRef.current?.remove();
      localCellMarkerRef.current = null;
      searchMarkerRef.current?.remove();
      searchMarkerRef.current = null;
      map.remove();
      mapRef.current = null;
      mapLoadedRef.current = false;
      styleReadyRef.current = false;
      hasFitInitialBoundsRef.current = false;
    };
  }, [mapId]);

  useEffect(() => {
    const map = mapRef.current;

    if (!map) {
      return;
    }

    const updateClimateSurface = () => {
      applyClimateSurface(
        map,
        climateOverlayEnabled,
        climateOverlays[0],
        regionalMapping,
        regionBoundary,
        rasterSurface,
      );
    };

    if (map.loaded()) {
      updateClimateSurface();
    } else {
      map.once("load", updateClimateSurface);
    }
  }, [
    climateOverlayEnabled,
    climateOverlays,
    rasterSurface,
    regionBoundary,
    regionalMapping,
  ]);

  useEffect(() => {
    const map = mapRef.current;

    if (!map || !onClimateCellSelect) {
      return;
    }

    const handleClimateCellClick = (
      event: mapboxgl.MapLayerMouseEvent,
    ) => {
      const properties = event.features?.[0]?.properties;

      if (!properties?.gridCellId) {
        return;
      }

      event.originalEvent.stopPropagation();
      onClimateCellSelect({
        gridCellId: String(properties.gridCellId),
        layerType: String(properties.layerType ?? "heat_risk"),
        normalizedScore: Number(properties.normalizedScore ?? 0),
        sampledValue: Number(properties.sampledValue ?? 0),
        rasterSource: String(properties.rasterSource ?? "unknown"),
        confidenceLevel: String(properties.confidenceLevel ?? "Unknown"),
      });
    };
    const showClimatePointer = () => {
      map.getCanvas().style.cursor = "crosshair";
    };
    const hideClimatePointer = () => {
      map.getCanvas().style.cursor = "";
    };

    const registerHandlers = () => {
      if (!hasMapLayer(map, REGION_CLIMATE_LAYER_ID)) {
        return;
      }

      map.on("click", REGION_CLIMATE_LAYER_ID, handleClimateCellClick);
      map.on("mouseenter", REGION_CLIMATE_LAYER_ID, showClimatePointer);
      map.on("mouseleave", REGION_CLIMATE_LAYER_ID, hideClimatePointer);
    };

    if (map.loaded()) {
      registerHandlers();
    } else {
      map.once("load", registerHandlers);
    }

    return () => {
      if (hasMapLayer(map, REGION_CLIMATE_LAYER_ID)) {
        map.off("click", REGION_CLIMATE_LAYER_ID, handleClimateCellClick);
        map.off("mouseenter", REGION_CLIMATE_LAYER_ID, showClimatePointer);
        map.off("mouseleave", REGION_CLIMATE_LAYER_ID, hideClimatePointer);
      }
    };
  }, [climateOverlayEnabled, onClimateCellSelect, rasterSurface, regionBoundary]);

  // Basemap mode switching ONLY — never re-runs when context checkboxes toggle
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapLoadedRef.current) {
      return;
    }
    const targetStyleUrl = getBasemapStyleUrl(basemapMode);
    const isMobile =
      typeof window !== "undefined" && window.innerWidth < 768;

    if (appliedStyleUrlRef.current === targetStyleUrl) {
      syncCameraForBasemap(map, basemapMode, !isMobile);
      return;
    }

    appliedStyleUrlRef.current = targetStyleUrl;
    styleReadyRef.current = false;
    let cancelled = false;

    const handleStyleRestored = () => {
      if (cancelled || mapRef.current !== map) return;
      styleReadyRef.current = true;
      if (!isStandardBasemap(basemapMode)) {
        try {
          map.setFog({
            color: "rgb(3, 8, 18)",
            "high-color": "rgb(12, 55, 72)",
            "horizon-blend": 0.08,
            "space-color": "rgb(0, 2, 8)",
            "star-intensity": 0.08,
          });
        } catch {
          // Ignore fog errors during style swap
        }
      }
      applyBasemapEnhancements(map, basemapMode, contextOverlaysRef.current);
      applyMorphologyLayers(
        map,
        basemapMode,
        contextOverlaysRef.current,
        isMobile,
      );
      syncCameraForBasemap(map, basemapMode, !isMobile);
      setStyleEpoch((epoch) => epoch + 1);
    };

    map.once("style.load", handleStyleRestored);
    map.setStyle(targetStyleUrl);

    return () => {
      cancelled = true;
      map.off("style.load", handleStyleRestored);
    };
  }, [basemapMode]);

  // Fast visibility-only effect for contextual overlays (zero source.setData)
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !styleReadyRef.current) return;
    const t0 = performance.now();
    const isMobile =
      typeof window !== "undefined" && window.innerWidth < 768;

    applyMorphologyLayers(map, basemapModeRef.current, contextOverlays, isMobile);
    applyStreetNetworkVisibility(
      map,
      basemapModeRef.current,
      contextOverlays.streetNetwork,
    );

    if (hasMapLayer(map, URBAN_WARD_LINE_LAYER_ID)) {
      const wardLineVis = contextOverlays.wardBoundaries ? "visible" : "none";
      map.setLayoutProperty(URBAN_WARD_LINE_LAYER_ID, "visibility", wardLineVis);
    }
    if (hasMapLayer(map, URBAN_CORP_LINE_LAYER_ID)) {
      const corpLineVis =
        contextOverlays.corporationBoundaries || contextOverlays.gbaBoundary
          ? "visible"
          : "none";
      map.setLayoutProperty(URBAN_CORP_LINE_LAYER_ID, "visibility", corpLineVis);
    }
    if (hasMapLayer(map, URBAN_H3_LINE_LAYER_ID)) {
      const h3LineVis =
        geographyMode === "h3" || contextOverlays.h3Grid ? "visible" : "none";
      map.setLayoutProperty(URBAN_H3_LINE_LAYER_ID, "visibility", h3LineVis);
    }
    recordPerf("visibility", performance.now() - t0);
  }, [contextOverlays, geographyMode, styleEpoch]);

  // Fast selection-only filter update (zero source.setData when clicking wards or H3 cells)
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !styleReadyRef.current) return;
    const t0 = performance.now();
    try {
      if (hasMapLayer(map, URBAN_H3_SELECTED_LAYER_ID)) {
        map.setFilter(URBAN_H3_SELECTED_LAYER_ID, [
          "==",
          ["get", "h3_cell_id"],
          selectedUrbanH3CellId ?? "",
        ]);
      }
      if (hasMapLayer(map, URBAN_WARD_SELECTED_LAYER_ID)) {
        map.setFilter(URBAN_WARD_SELECTED_LAYER_ID, [
          "==",
          ["get", "gba_ward_uid"],
          selectedWardUid ?? "",
        ]);
      }
    } catch {
      // Ignore transient style swap
    }
    recordPerf("filter", performance.now() - t0);
  }, [selectedUrbanH3CellId, selectedWardUid, styleEpoch]);

  // Paint-only opacity update (never rebuilds 4,752 H3 cells or 369 wards GeoJSON)
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !styleReadyRef.current) return;
    const t0 = performance.now();
    try {
      if (hasMapLayer(map, URBAN_H3_FILL_LAYER_ID)) {
        map.setPaintProperty(
          URBAN_H3_FILL_LAYER_ID,
          "fill-opacity",
          buildAnalyticalFillOpacityExpression(
            urbanH3Opacity,
            basemapModeRef.current,
            false,
          ),
        );
      }
      if (hasMapLayer(map, URBAN_WARD_FILL_LAYER_ID)) {
        map.setPaintProperty(
          URBAN_WARD_FILL_LAYER_ID,
          "fill-opacity",
          buildAnalyticalFillOpacityExpression(
            urbanH3Opacity,
            basemapModeRef.current,
            true,
          ),
        );
      }
    } catch {
      // Ignore transient style swap
    }
    recordPerf("paint", performance.now() - t0);
  }, [urbanH3Opacity, basemapMode, styleEpoch]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !styleReadyRef.current) {
      return;
    }
    const t0 = performance.now();
    applyUrbanH3Surface(
      map,
      urbanH3Enabled && geographyMode === "h3",
      urbanH3Cells,
      urbanGridCells,
      urbanWeatherCells,
      urbanLstPredictions,
      urbanLstResponse,
      urbanClimateResponse,
      urbanVulnGridScores,
      urbanAccessibilityResponse,
      viirsGridScores,
      urbanH3Layer,
      selectedCellIdRef.current,
      urbanH3OpacityRef.current,
      basemapModeRef.current,
      Boolean(contextOverlaysRef.current.h3Grid),
    );
    recordPerf("data", performance.now() - t0);
  }, [
    geographyMode,
    styleEpoch,
    urbanH3Cells,
    urbanGridCells,
    urbanH3Enabled,
    urbanH3Layer,
    urbanWeatherCells,
    urbanLstPredictions,
    urbanLstResponse,
    urbanClimateResponse,
    urbanVulnGridScores,
    urbanAccessibilityResponse,
    viirsGridScores,
  ]);

  // GBA 369-ward choropleth & 5-corporation outline surface
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !styleReadyRef.current) return;
    const t0 = performance.now();
    applyUrbanWardSurface(
      map,
      urbanH3Enabled && geographyMode === "wards",
      wardBoundaries,
      wardGridScores,
      wardAdaptationPriority,
      viirsWardScores,
      urbanH3Layer,
      selectedWardUidRef.current,
      corporationFilter,
      urbanH3OpacityRef.current,
      basemapModeRef.current,
      contextOverlaysRef.current,
    );
    recordPerf("data", performance.now() - t0);
  }, [
    corporationFilter,
    geographyMode,
    styleEpoch,
    urbanH3Enabled,
    urbanH3Layer,
    wardAdaptationPriority,
    wardBoundaries,
    wardGridScores,
    viirsWardScores,
  ]);

  // Navigate to exact geocoded/ward search target coordinates (never falls back to Shantala Nagar)
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !searchTarget) {
      searchMarkerRef.current?.remove();
      searchMarkerRef.current = null;
      return;
    }
    if (!Number.isFinite(searchTarget.lat) || !Number.isFinite(searchTarget.lon)) {
      return;
    }

    searchMarkerRef.current?.remove();
    const el = document.createElement("div");
    el.className =
      "pointer-events-none flex items-center gap-1.5 rounded-full border border-emerald-400/80 bg-[#090E16]/90 px-2.5 py-0.5 text-[10px] font-medium text-emerald-100 shadow-lg";
    el.innerHTML = `<span class="inline-block h-2 w-2 rounded-full bg-emerald-400"></span><span></span>`;
    const labelSpan = el.querySelector("span:last-child");
    if (labelSpan) labelSpan.textContent = searchTarget.name;

    searchMarkerRef.current = new mapboxgl.Marker({
      element: el,
      anchor: "bottom",
      offset: [0, -6],
    })
      .setLngLat([searchTarget.lon, searchTarget.lat])
      .addTo(map);

    map.flyTo({
      center: [searchTarget.lon, searchTarget.lat],
      zoom: Math.max(map.getZoom(), searchTarget.zoom ?? 13.8),
      pitch: map.getPitch(),
      duration: 850,
      essential: true,
    });
  }, [searchTarget]);

  // Smoothly fit bounds when corporationFilter changes in GBA ward mode
  // (never override an active searchTarget navigation when transitioning H3 -> Wards)
  const searchTargetActiveRef = useRef(false);
  searchTargetActiveRef.current = Boolean(searchTarget);

  useEffect(() => {
    const map = mapRef.current;
    if (
      !map ||
      geographyMode !== "wards" ||
      !wardBoundaries?.corporations_geojson ||
      (corporationFilter === null && searchTargetActiveRef.current)
    ) {
      return;
    }
    const targetFeatures = corporationFilter
      ? wardBoundaries.corporations_geojson.features.filter(
          (f) =>
            String((f.properties as Record<string, unknown> | null)?.corporation ?? "")
              .toLowerCase() === corporationFilter.toLowerCase(),
        )
      : wardBoundaries.corporations_geojson.features;
    if (targetFeatures.length === 0) return;

    const bounds = new mapboxgl.LngLatBounds();
    const extendCoords = (coords: unknown) => {
      if (!Array.isArray(coords)) return;
      if (typeof coords[0] === "number" && typeof coords[1] === "number") {
        bounds.extend([coords[0], coords[1]]);
        return;
      }
      for (const item of coords) extendCoords(item);
    };
    for (const feat of targetFeatures) {
      if (feat.geometry && "coordinates" in feat.geometry) {
        extendCoords(feat.geometry.coordinates);
      }
    }
    if (!bounds.isEmpty()) {
      try {
        map.fitBounds(bounds, {
          padding: { top: 88, bottom: 96, left: 390, right: 60 },
          duration: 550,
          maxZoom: 12.6,
        });
      } catch {
        // Ignore transient map teardown
      }
    }
  }, [corporationFilter, geographyMode, wardBoundaries]);

  // Ward click + lightweight imperative hover tooltip (zero React re-renders on mousemove)
  useEffect(() => {
    const map = mapRef.current;
    if (!map || geographyMode !== "wards") return;

    const clearWardHover = () => {
      if (hoveredWardUidRef.current !== null && map.getSource(URBAN_WARD_SOURCE_ID)) {
        try {
          map.setFeatureState(
            { source: URBAN_WARD_SOURCE_ID, id: hoveredWardUidRef.current },
            { hover: false },
          );
        } catch {
          // Ignore teardown
        }
      }
      hoveredWardUidRef.current = null;
      if (hoverTooltipRef.current) {
        hoverTooltipRef.current.style.opacity = "0";
      }
    };

    const handleWardClick = (event: mapboxgl.MapLayerMouseEvent) => {
      const uid = event.features?.[0]?.properties?.gba_ward_uid;
      if (!uid || !onSelectWardRef.current) return;
      event.originalEvent.stopPropagation();
      onSelectWardRef.current(String(uid));
    };

    const handleWardMouseMove = (event: mapboxgl.MapLayerMouseEvent) => {
      const orig = event.originalEvent as PointerEvent | MouseEvent | undefined;
      if (orig && "pointerType" in orig && orig.pointerType === "touch") return;
      const feature = event.features?.[0];
      const uid = feature?.properties?.gba_ward_uid
        ? String(feature.properties.gba_ward_uid)
        : null;
      if (!uid) {
        clearWardHover();
        return;
      }

      if (hoveredWardUidRef.current !== uid) {
        if (hoveredWardUidRef.current !== null && map.getSource(URBAN_WARD_SOURCE_ID)) {
          try {
            map.setFeatureState(
              { source: URBAN_WARD_SOURCE_ID, id: hoveredWardUidRef.current },
              { hover: false },
            );
          } catch {
            // Ignore teardown
          }
        }
        hoveredWardUidRef.current = uid;
        if (map.getSource(URBAN_WARD_SOURCE_ID)) {
          try {
            map.setFeatureState(
              { source: URBAN_WARD_SOURCE_ID, id: uid },
              { hover: true },
            );
          } catch {
            // Ignore teardown
          }
        }
      }

      map.getCanvas().style.cursor = "pointer";
      const tooltipEl = hoverTooltipRef.current;
      if (tooltipEl) {
        if (hoverLayerElRef.current) {
          hoverLayerElRef.current.textContent = String(
            feature?.properties?.hover_layer ?? "",
          );
        }
        if (hoverCellIdElRef.current) {
          const wName = String(feature?.properties?.ward_name ?? uid);
          const wCorp = String(feature?.properties?.corporation ?? "");
          hoverCellIdElRef.current.textContent = wCorp ? `${wName} · ${wCorp}` : wName;
        }
        if (hoverValueElRef.current) {
          hoverValueElRef.current.textContent = String(
            feature?.properties?.hover_value ?? "Unavailable",
          );
        }
        const containerWidth = mapContainerRef.current?.clientWidth ?? 600;
        const containerHeight = mapContainerRef.current?.clientHeight ?? 400;
        const left = Math.min(event.point.x + 14, Math.max(8, containerWidth - 260));
        const top = Math.min(event.point.y + 14, Math.max(8, containerHeight - 76));
        tooltipEl.style.transform = `translate3d(${Math.round(left)}px, ${Math.round(top)}px, 0)`;
        tooltipEl.style.opacity = "1";
      }
    };

    const handleWardMouseLeave = () => {
      map.getCanvas().style.cursor = "";
      clearWardHover();
    };

    const registerWardHandlers = () => {
      if (!hasMapLayer(map, URBAN_WARD_FILL_LAYER_ID)) return;
      map.on("click", URBAN_WARD_FILL_LAYER_ID, handleWardClick);
      map.on("mousemove", URBAN_WARD_FILL_LAYER_ID, handleWardMouseMove);
      map.on("mouseleave", URBAN_WARD_FILL_LAYER_ID, handleWardMouseLeave);
    };

    if (mapLoadedRef.current || map.isStyleLoaded()) {
      registerWardHandlers();
    } else {
      map.once("load", registerWardHandlers);
    }

    return () => {
      clearWardHover();
      if (hasMapLayer(map, URBAN_WARD_FILL_LAYER_ID)) {
        map.off("click", URBAN_WARD_FILL_LAYER_ID, handleWardClick);
        map.off("mousemove", URBAN_WARD_FILL_LAYER_ID, handleWardMouseMove);
        map.off("mouseleave", URBAN_WARD_FILL_LAYER_ID, handleWardMouseLeave);
      }
    };
  }, [
    geographyMode,
    styleEpoch,
    urbanH3Enabled,
    urbanH3Layer,
    wardBoundaries,
    wardGridScores,
    viirsWardScores,
  ]);

  useEffect(() => {
    const map = mapRef.current;

    if (!map) {
      return;
    }

    const clearHoverState = () => {
      if (hoveredH3IdRef.current !== null && map.getSource(URBAN_H3_SOURCE_ID)) {
        try {
          map.setFeatureState(
            { source: URBAN_H3_SOURCE_ID, id: hoveredH3IdRef.current },
            { hover: false },
          );
        } catch {
          // Source may already be disposed on unmount
        }
      }
      hoveredH3IdRef.current = null;
      if (hoverTooltipRef.current) {
        hoverTooltipRef.current.style.opacity = "0";
      }
    };

    const handleH3Click = (event: mapboxgl.MapLayerMouseEvent) => {
      if (!onSelectUrbanH3Cell) {
        return;
      }
      // If a wider-metro administrative overlay polygon is visible under the click,
      // let handleAdminClick open the Administrative Reference Card instead of overwriting it.
      const visibleAdminFillIds = METRO_ADMIN_VISUAL_SPECS.map(
        (s) => s.fillLayerId,
      ).filter(
        (id) =>
          hasMapLayer(map, id) &&
          map.getLayoutProperty(id, "visibility") !== "none",
      );
      if (visibleAdminFillIds.length > 0) {
        const adminHits = map.queryRenderedFeatures(event.point, {
          layers: visibleAdminFillIds,
        });
        if (adminHits.length > 0) {
          return;
        }
      }
      const cellId = event.features?.[0]?.properties?.h3_cell_id;
      if (!cellId) {
        return;
      }
      event.originalEvent.stopPropagation();
      onSelectUrbanH3Cell(String(cellId));
    };

    const handleH3MouseMove = (event: mapboxgl.MapLayerMouseEvent) => {
      // Preserve tap-to-select on touch devices without sticky hover tooltips
      const orig = event.originalEvent as PointerEvent | MouseEvent | undefined;
      if (orig && "pointerType" in orig && orig.pointerType === "touch") {
        return;
      }

      const feature = event.features?.[0];
      const cellId = feature?.properties?.h3_cell_id
        ? String(feature.properties.h3_cell_id)
        : null;

      if (!cellId) {
        clearHoverState();
        return;
      }

      if (hoveredH3IdRef.current !== cellId) {
        if (hoveredH3IdRef.current !== null && map.getSource(URBAN_H3_SOURCE_ID)) {
          try {
            map.setFeatureState(
              { source: URBAN_H3_SOURCE_ID, id: hoveredH3IdRef.current },
              { hover: false },
            );
          } catch {
            // Ignore transient style teardown
          }
        }
        hoveredH3IdRef.current = cellId;
        if (map.getSource(URBAN_H3_SOURCE_ID)) {
          try {
            map.setFeatureState(
              { source: URBAN_H3_SOURCE_ID, id: cellId },
              { hover: true },
            );
          } catch {
            // Ignore transient style teardown
          }
        }
      }

      map.getCanvas().style.cursor = "pointer";

      const tooltipEl = hoverTooltipRef.current;
      if (tooltipEl) {
        if (hoverCellIdElRef.current) {
          hoverCellIdElRef.current.textContent = cellId;
        }
        if (hoverLayerElRef.current) {
          hoverLayerElRef.current.textContent = String(
            feature?.properties?.hover_layer ?? "",
          );
        }
        if (hoverValueElRef.current) {
          hoverValueElRef.current.textContent = String(
            feature?.properties?.hover_value ?? "Unavailable",
          );
        }

        const containerWidth = mapContainerRef.current?.clientWidth ?? 600;
        const containerHeight = mapContainerRef.current?.clientHeight ?? 400;
        const left = Math.min(event.point.x + 14, Math.max(8, containerWidth - 220));
        const top = Math.min(event.point.y + 14, Math.max(8, containerHeight - 76));
        tooltipEl.style.transform = `translate3d(${Math.round(left)}px, ${Math.round(top)}px, 0)`;
        tooltipEl.style.opacity = "1";
      }
    };

    const handleH3MouseLeave = () => {
      map.getCanvas().style.cursor = "";
      clearHoverState();
    };

    const registerH3Handlers = () => {
      if (!hasMapLayer(map, URBAN_H3_FILL_LAYER_ID)) {
        return;
      }
      map.on("click", URBAN_H3_FILL_LAYER_ID, handleH3Click);
      map.on("mousemove", URBAN_H3_FILL_LAYER_ID, handleH3MouseMove);
      map.on("mouseleave", URBAN_H3_FILL_LAYER_ID, handleH3MouseLeave);
    };

    if (mapLoadedRef.current || map.isStyleLoaded()) {
      registerH3Handlers();
    } else {
      map.once("load", registerH3Handlers);
    }

    return () => {
      clearHoverState();
      if (hasMapLayer(map, URBAN_H3_FILL_LAYER_ID)) {
        map.off("click", URBAN_H3_FILL_LAYER_ID, handleH3Click);
        map.off("mousemove", URBAN_H3_FILL_LAYER_ID, handleH3MouseMove);
        map.off("mouseleave", URBAN_H3_FILL_LAYER_ID, handleH3MouseLeave);
      }
    };
  }, [
    onSelectUrbanH3Cell,
    styleEpoch,
    urbanGridCells,
    urbanH3Cells,
    urbanH3Enabled,
    urbanH3Layer,
  ]);

  // Stage 12.4: Metropolitan administrative boundary overlays (Taluks, Municipalities, Gram Panchayats, Villages)
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !styleReadyRef.current) return;

    applyMetroAdminOverlays(
      map,
      metroAdminBoundaries,
      contextOverlays,
      selectedAdminUnitId,
      basemapMode,
    );

    const handleAdminClick = (event: mapboxgl.MapLayerMouseEvent) => {
      const unit = extractAdminUnitFromFeature(event.features?.[0]);
      if (!unit || !onSelectAdminUnitRef.current) return;
      event.originalEvent.stopPropagation();
      onSelectAdminUnitRef.current(unit);
    };
    const handleAdminEnter = () => {
      map.getCanvas().style.cursor = "pointer";
    };
    const handleAdminLeave = () => {
      map.getCanvas().style.cursor = "";
    };

    const fillIds = METRO_ADMIN_VISUAL_SPECS.map((s) => s.fillLayerId);
    fillIds.forEach((id) => {
      if (hasMapLayer(map, id)) {
        map.on("click", id, handleAdminClick);
        map.on("mouseenter", id, handleAdminEnter);
        map.on("mouseleave", id, handleAdminLeave);
      }
    });

    return () => {
      fillIds.forEach((id) => {
        if (hasMapLayer(map, id)) {
          map.off("click", id, handleAdminClick);
          map.off("mouseenter", id, handleAdminEnter);
          map.off("mouseleave", id, handleAdminLeave);
        }
      });
    };
  }, [
    metroAdminBoundaries,
    contextOverlays,
    selectedAdminUnitId,
    basemapMode,
    styleEpoch,
  ]);

  // Stage 12.6: Air Quality overlays (CPCB/KSPCB station points + coarse ~40 km CAMS model grid)
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !styleReadyRef.current) return;
    applyAirQualityOverlays(map, airQualityOverview, contextOverlays, basemapMode);
  }, [airQualityOverview, contextOverlays, basemapMode, styleEpoch]);

  useEffect(() => {
    const map = mapRef.current;
    const activeOverlay = climateOverlays[0];

    if (
      !map ||
      !climateOverlayEnabled ||
      !activeOverlay ||
      !regionalMapping ||
      !regionBoundary
    ) {
      setRasterSurface(null);
      onClimateSurfaceMetadata?.(null);
      return;
    }

    let cancelled = false;
    let timeoutId = 0;

    const requestSurface = () => {
      window.clearTimeout(timeoutId);
      timeoutId = window.setTimeout(async () => {
        const bounds = map.getBounds();
        if (!bounds) {
          return;
        }
        const bbox: [number, number, number, number] = [
          bounds.getWest(),
          bounds.getSouth(),
          bounds.getEast(),
          bounds.getNorth(),
        ];
        const cacheKey = [
          activeOverlay.kind,
          activeOverlay.year,
          activeOverlay.warming.toFixed(1),
          activeOverlay.season,
          map.getZoom().toFixed(1),
          ...bbox.map((value) => value.toFixed(2)),
        ].join("|");
        const cachedSurface = surfaceCacheRef.current.get(cacheKey);

        if (cachedSurface) {
          const clippedCachedSurface = clipSurfaceToBoundary(
            cachedSurface.geojson,
            regionBoundary,
          );

          setRasterSurface(clippedCachedSurface);
          onClimateSurfaceMetadata?.({
            ...cachedSurface.metadata,
            sampledCellCount: clippedCachedSurface.features.length,
          });
          return;
        }

        try {
          const surface = await getClimateSurface({
            bbox,
            zoom: map.getZoom(),
            layerType: activeOverlay.id,
            warming: activeOverlay.warming,
            year: activeOverlay.year,
            season: activeOverlay.season,
          });
          const clippedSurface = clipSurfaceToBoundary(
            surface.geojson,
            regionBoundary,
          );

          if (cancelled) {
            return;
          }

          surfaceCacheRef.current.set(cacheKey, surface);

          if (surfaceCacheRef.current.size > 18) {
            const oldestKey = surfaceCacheRef.current.keys().next().value;

            if (oldestKey) {
              surfaceCacheRef.current.delete(oldestKey);
            }
          }

          setRasterSurface(clippedSurface);
          onClimateSurfaceMetadata?.({
            ...surface.metadata,
            sampledCellCount: clippedSurface.features.length,
          });
        } catch {
          if (!cancelled) {
            setRasterSurface(null);
            onClimateSurfaceMetadata?.(null);
          }
        }
      }, 320);
    };

    if (map.loaded()) {
      requestSurface();
    } else {
      map.once("load", requestSurface);
    }

    map.on("moveend", requestSurface);
    map.on("zoomend", requestSurface);

    return () => {
      cancelled = true;
      window.clearTimeout(timeoutId);
      map.off("moveend", requestSurface);
      map.off("zoomend", requestSurface);
    };
  }, [
    climateOverlayEnabled,
    climateOverlays,
    onClimateSurfaceMetadata,
    regionBoundary,
    regionalMapping,
  ]);

  useEffect(() => {
    const map = mapRef.current;

    if (!map) {
      return;
    }

    markersRef.current.forEach((marker) => marker.remove());
    markersRef.current = cities.map((city) => {
      const displayName =
        city.name.trim().toLowerCase() === "bangalore"
          ? "Bengaluru"
          : city.name;
      const markerElement = document.createElement("button");
      markerElement.type = "button";
      markerElement.setAttribute(
        "aria-label",
        `Open intelligence for ${displayName}`,
      );
      markerElement.title = displayName;
      markerElement.className = "future-city-marker";
      markerElement.dataset.selected = String(city.name === selectedCityName);

      const glowElement = document.createElement("span");
      glowElement.className = "future-city-marker__glow";

      const pulseElement = document.createElement("span");
      pulseElement.className = "future-city-marker__pulse";

      const coreElement = document.createElement("span");
      coreElement.className = "future-city-marker__core";

      markerElement.append(glowElement, pulseElement, coreElement);

      // Avoid duplicating/overlapping the Mapbox basemap city label in Bengaluru H3 mode
      if (!urbanH3Enabled) {
        const labelElement = document.createElement("span");
        labelElement.className = "future-city-marker__label";
        labelElement.textContent = displayName;
        markerElement.append(labelElement);
      }

      markerElement.addEventListener("click", (event) => {
        event.preventDefault();
        event.stopPropagation();
        onSelectCityRef.current(city);
        map.flyTo({
          center: [city.longitude, city.latitude],
          zoom: Math.max(map.getZoom(), 9.5),
          duration: 900,
          essential: true,
        });
      });

      return new mapboxgl.Marker({
        element: markerElement,
        anchor: "center",
      })
        .setLngLat([city.longitude, city.latitude])
        .addTo(map);
    });
  }, [cities, selectedCityName, urbanH3Enabled]);

  useEffect(() => {
    const map = mapRef.current;

    if (!map) {
      return;
    }

    regionalMarkerRef.current?.remove();
    regionalMarkerRef.current = null;

    if (!regionalMapping) {
      return;
    }

    const markerElement = document.createElement("div");
    markerElement.className = "future-region-marker";

    const glowElement = document.createElement("span");
    glowElement.className = "future-region-marker__glow";

    const pulseElement = document.createElement("span");
    pulseElement.className = "future-region-marker__pulse";

    const coreElement = document.createElement("span");
    coreElement.className = "future-region-marker__core";

    const labelElement = document.createElement("span");
    labelElement.className = "future-region-marker__label";
    labelElement.textContent = regionalMapping.inputLocation;

    markerElement.append(glowElement, pulseElement, coreElement, labelElement);

    regionalMarkerRef.current = new mapboxgl.Marker({
      element: markerElement,
      anchor: "center",
    })
      .setLngLat([regionalMapping.longitude, regionalMapping.latitude])
      .addTo(map);

    const isNeighborhood =
      regionalMapping.placeType === "neighborhood" ||
      !["bangalore", "bengaluru"].includes(
        regionalMapping.inputLocation.trim().toLowerCase(),
      );

    map.flyTo({
      center: [regionalMapping.longitude, regionalMapping.latitude],
      zoom: isNeighborhood ? 12.1 : Math.max(map.getZoom(), 10.6),
      duration: 900,
      essential: true,
    });
  }, [regionalMapping]);

  useEffect(() => {
    const map = mapRef.current;

    if (!map || !regionBoundary || !regionalMapping) {
      return;
    }

    const isNeighborhood =
      regionalMapping.placeType === "neighborhood" ||
      !["bangalore", "bengaluru"].includes(
        regionalMapping.inputLocation.trim().toLowerCase(),
      );
    if (isNeighborhood) {
      return;
    }

    const bounds = getBoundaryBounds(regionBoundary);

    if (!bounds || bounds.isEmpty()) {
      return;
    }

    map.fitBounds(bounds, {
      padding: 96,
      maxZoom: 11.8,
      duration: 900,
      essential: true,
    });
  }, [regionBoundary, regionalMapping]);

  useEffect(() => {
    const map = mapRef.current;

    if (!map) {
      return;
    }

    localCellMarkerRef.current?.remove();
    localCellMarkerRef.current = null;

    if (!localUrbanCell) {
      return;
    }

    const markerElement = document.createElement("div");
    markerElement.className = "future-local-cell-marker";

    const haloElement = document.createElement("span");
    haloElement.className = "future-local-cell-marker__halo";

    const coreElement = document.createElement("span");
    coreElement.className = "future-local-cell-marker__core";

    markerElement.append(haloElement, coreElement);

    localCellMarkerRef.current = new mapboxgl.Marker({
      element: markerElement,
      anchor: "center",
    })
      .setLngLat([localUrbanCell.longitude, localUrbanCell.latitude])
      .addTo(map);
  }, [localUrbanCell]);

  useEffect(() => {
    const map = mapRef.current;
    const city = cities.find(
      (currentCity) => currentCity.name === focusedCityName,
    );

    if (!map || !city || focusRequestId === 0) {
      return;
    }

    map.flyTo({
      center: [city.longitude, city.latitude],
      zoom: Math.max(map.getZoom(), 10.5),
      duration: 900,
      essential: true,
    });
  }, [cities, focusedCityName, focusRequestId]);

  useEffect(() => {
    const map = mapRef.current;

    if (!map || !syncedView || syncedView.sourceId === mapId) {
      return;
    }

    isApplyingSyncedViewRef.current = true;
    map.jumpTo({
      center: syncedView.center,
      zoom: syncedView.zoom,
      bearing: syncedView.bearing,
      pitch: syncedView.pitch,
    });

    window.requestAnimationFrame(() => {
      isApplyingSyncedViewRef.current = false;
    });
  }, [mapId, syncedView]);

  const offsetTopRightControls =
    Boolean(selectedUrbanH3CellId || selectedWardUid) &&
    urbanH3Enabled &&
    !onViewChange;

  return (
    <div
      className={`relative h-full w-full overflow-hidden bg-slate-950 ${
        offsetTopRightControls
          ? "[&_.mapboxgl-ctrl-top-right]:sm:!right-[396px]"
          : ""
      }`}
    >
      <div ref={mapContainerRef} className="absolute inset-0 h-full w-full" />
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 z-20 bg-[radial-gradient(circle_at_50%_45%,transparent_0%,rgba(0,0,0,0.18)_58%,rgba(0,0,0,0.72)_100%)]"
      />
      <ClimateOverlay
        enabled={climateOverlayEnabled && Boolean(regionalMapping)}
        overlays={climateOverlays}
        regionLabel={regionalMapping?.mappedRegion}
      />
      {climateOverlayEnabled && !regionalMapping ? (
        <div className="pointer-events-none absolute bottom-24 right-4 z-30 w-64 rounded-lg border border-cyan-100/15 bg-black/60 p-3 text-sm leading-5 text-cyan-50/70 shadow-[0_18px_60px_rgba(0,0,0,0.45)] backdrop-blur-2xl">
          Search a place to view regional climate overlay.
        </div>
      ) : null}

      {!hasMapboxToken ? (
        <div className="absolute inset-0 z-40 flex items-center justify-center bg-black/70 p-6 text-center backdrop-blur-xl">
          <div className="max-w-sm rounded-lg border border-white/10 bg-white/[0.055] p-5 shadow-2xl">
            <p className="text-sm font-medium text-white">Mapbox token missing</p>
            <p className="mt-2 text-sm leading-6 text-white/55">
              Add NEXT_PUBLIC_MAPBOX_TOKEN to your local environment to load the
              live dark map.
            </p>
          </div>
        </div>
      ) : null}

      {/* Lightweight imperative H3 hover tooltip (zero React re-renders on mousemove) */}
      <div
        ref={hoverTooltipRef}
        aria-hidden="true"
        className="pointer-events-none absolute left-0 top-0 z-30 rounded border border-slate-700/90 bg-[#0B111A]/95 px-2.5 py-1.5 text-[11px] text-slate-100 opacity-0 shadow-lg transition-opacity duration-75"
      >
        <div className="flex items-center justify-between gap-3">
          <span
            ref={hoverLayerElRef}
            className="text-[10px] font-medium uppercase tracking-wider text-slate-400"
          />
          <span
            ref={hoverCellIdElRef}
            className="font-mono text-[10px] text-slate-500"
          />
        </div>
        <span
          ref={hoverValueElRef}
          className="mt-0.5 block font-mono text-xs font-semibold tabular-nums text-slate-50"
        />
      </div>

      {areaRisk ? <AreaRiskInspector area={areaRisk} /> : null}
    </div>
  );
}
