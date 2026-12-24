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
  isLstCellAvailable,
  joinUrbanGridWithAccessibilityScores,
  joinUrbanGridWithClimateHeatHazard,
  joinUrbanGridWithLstPredictions,
  joinUrbanGridWithVulnerabilityScores,
  normalizeDeltaLstToColorScore,
  type AdaptationPriorityWardsResponse,
  type FullGridVulnerabilityLayerKey,
  type GbaCorporationName,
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
  heat_hazard: "CMIP6 Heat Hazard",
  composite_heat_vulnerability: "Composite Vulnerability",
  heat_sensitivity_proxy: "Surface Heat Sensitivity",
  green_cooling_capacity: "Green & Blue Cooling",
  population_exposure: "Population Exposure (2020)",
  network_accessibility: "Street & Amenity Access",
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
  } else if (activeLayer === "network_accessibility") {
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
  activeLayer: UrbanH3LayerKey,
  selectedCellId: string | null | undefined,
  fillOpacity: number,
) {
  const useFullGridForLst =
    activeLayer === "predicted_lst_anomaly" && gridCells.length > 0;
  const useFullGridForClimateHazard =
    activeLayer === "heat_hazard" &&
    gridCells.length > 0 &&
    Boolean(climateResponse?.supported);
  const useFullGridForVulnScores =
    FULL_GRID_VULN_LAYERS.has(activeLayer) &&
    gridCells.length > 0 &&
    Boolean(vulnGridScores?.supported);
  const useFullGridForAccessibility =
    activeLayer === "network_accessibility" &&
    gridCells.length > 0 &&
    Boolean(accessibilityResponse?.supported);

  if (
    !enabled ||
    (!useFullGridForLst &&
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

  if (useFullGridForLst) {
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
    const joined = joinUrbanGridWithAccessibilityScores(
      gridCells,
      accessibilityResponse,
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
        hover_value: rec.unavailable
          ? `Unavailable (${rec.status.replace(/_/g, " ")})`
          : `${rec.score.toFixed(1)} / 100${rec.score_completeness === "partial" ? " (2/3)" : ""}`,
      },
      geometry: {
        type: "Polygon" as const,
        coordinates: [rec.polygon],
      },
    }));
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

  const firstSymbolLayerId = map
    .getStyle()
    .layers?.find((layer) => layer.type === "symbol")?.id;

  const fillColorExpr = getUrbanH3FillColorExpression(activeLayer, directionality);

  if (!hasMapLayer(map, URBAN_H3_FILL_LAYER_ID)) {
    map.addLayer(
      {
        id: URBAN_H3_FILL_LAYER_ID,
        type: "fill",
        source: URBAN_H3_SOURCE_ID,
        layout: { visibility: "visible" },
        paint: {
          "fill-antialias": true,
          "fill-color": fillColorExpr,
          "fill-opacity": fillOpacity,
        },
      },
      firstSymbolLayerId,
    );
  } else {
    map.setLayoutProperty(URBAN_H3_FILL_LAYER_ID, "visibility", "visible");
    map.setPaintProperty(URBAN_H3_FILL_LAYER_ID, "fill-color", fillColorExpr);
    map.setPaintProperty(URBAN_H3_FILL_LAYER_ID, "fill-opacity", fillOpacity);
  }

  if (!hasMapLayer(map, URBAN_H3_LINE_LAYER_ID)) {
    map.addLayer(
      {
        id: URBAN_H3_LINE_LAYER_ID,
        type: "line",
        source: URBAN_H3_SOURCE_ID,
        layout: { visibility: "visible" },
        paint: {
          "line-color": "rgba(148,163,184,0.22)",
          "line-width": 0.8,
        },
      },
      firstSymbolLayerId,
    );
  } else {
    map.setLayoutProperty(URBAN_H3_LINE_LAYER_ID, "visibility", "visible");
  }

  if (!hasMapLayer(map, URBAN_H3_HOVER_LAYER_ID)) {
    map.addLayer(
      {
        id: URBAN_H3_HOVER_LAYER_ID,
        type: "line",
        source: URBAN_H3_SOURCE_ID,
        layout: { visibility: "visible" },
        paint: {
          "line-color": "rgba(241,245,249,0.88)",
          "line-width": [
            "case",
            ["boolean", ["feature-state", "hover"], false],
            2.0,
            0,
          ],
        },
      },
      firstSymbolLayerId,
    );
  } else {
    map.setLayoutProperty(URBAN_H3_HOVER_LAYER_ID, "visibility", "visible");
  }

  if (!hasMapLayer(map, URBAN_H3_SELECTED_LAYER_ID)) {
    map.addLayer(
      {
        id: URBAN_H3_SELECTED_LAYER_ID,
        type: "line",
        source: URBAN_H3_SOURCE_ID,
        filter: ["==", ["get", "selected"], true],
        layout: { visibility: "visible" },
        paint: {
          "line-color": "rgba(103,232,249,0.98)",
          "line-width": 2.8,
        },
      },
      firstSymbolLayerId,
    );
  } else {
    map.setLayoutProperty(URBAN_H3_SELECTED_LAYER_ID, "visibility", "visible");
  }
}

function applyUrbanWardSurface(
  map: mapboxgl.Map,
  enabled: boolean,
  wardBoundaries: UrbanWardBoundariesResponse | null | undefined,
  wardGridScores: UrbanWardGridScoresResponse | null | undefined,
  wardAdaptationPriority: AdaptationPriorityWardsResponse | null | undefined,
  activeLayer: UrbanH3LayerKey,
  selectedWardUid: string | null | undefined,
  corporationFilter: GbaCorporationName | null | undefined,
  fillOpacity: number,
) {
  if (!enabled || !wardBoundaries?.wards_geojson) {
    ALL_WARD_LAYER_IDS.forEach((layerId) => {
      if (hasMapLayer(map, layerId)) {
        map.setLayoutProperty(layerId, "visibility", "none");
      }
    });
    return;
  }

  const { geojson } =
    activeLayer === "adaptation_priority"
      ? buildAdaptationPriorityGeoJson(
          wardBoundaries.wards_geojson,
          wardAdaptationPriority ?? null,
          selectedWardUid ?? null,
          corporationFilter ?? null,
        )
      : buildWardChoroplethGeoJson(
          wardBoundaries.wards_geojson,
          wardGridScores,
          activeLayer,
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

  const firstSymbolLayerId = map
    .getStyle()
    .layers?.find((layer) => layer.type === "symbol")?.id;

  const directionality: "vulnerability" | "resilience" | "diverging_lst" =
    activeLayer === "predicted_lst_anomaly"
      ? "diverging_lst"
      : activeLayer === "green_cooling_capacity" ||
          activeLayer === "network_accessibility"
        ? "resilience"
        : "vulnerability";
  const fillColorExpr = getUrbanH3FillColorExpression(activeLayer, directionality);
  const fillOpacityExpr: ExpressionSpecification = [
    "case",
    ["==", ["get", "partial"], true],
    Math.max(0.2, fillOpacity * 0.78),
    fillOpacity,
  ];

  if (!hasMapLayer(map, URBAN_WARD_FILL_LAYER_ID)) {
    map.addLayer(
      {
        id: URBAN_WARD_FILL_LAYER_ID,
        type: "fill",
        source: URBAN_WARD_SOURCE_ID,
        layout: { visibility: "visible" },
        paint: {
          "fill-antialias": true,
          "fill-color": fillColorExpr,
          "fill-opacity": fillOpacityExpr,
        },
      },
      firstSymbolLayerId,
    );
  } else {
    map.setLayoutProperty(URBAN_WARD_FILL_LAYER_ID, "visibility", "visible");
    map.setPaintProperty(URBAN_WARD_FILL_LAYER_ID, "fill-color", fillColorExpr);
    map.setPaintProperty(URBAN_WARD_FILL_LAYER_ID, "fill-opacity", fillOpacityExpr);
  }

  if (!hasMapLayer(map, URBAN_WARD_LINE_LAYER_ID)) {
    map.addLayer(
      {
        id: URBAN_WARD_LINE_LAYER_ID,
        type: "line",
        source: URBAN_WARD_SOURCE_ID,
        layout: { visibility: "visible" },
        paint: {
          "line-color": "rgba(203,213,225,0.34)",
          "line-width": 0.9,
        },
      },
      firstSymbolLayerId,
    );
  } else {
    map.setLayoutProperty(URBAN_WARD_LINE_LAYER_ID, "visibility", "visible");
  }

  if (!hasMapLayer(map, URBAN_WARD_PARTIAL_LINE_LAYER_ID)) {
    map.addLayer(
      {
        id: URBAN_WARD_PARTIAL_LINE_LAYER_ID,
        type: "line",
        source: URBAN_WARD_SOURCE_ID,
        filter: ["==", ["get", "partial"], true],
        layout: { visibility: "visible" },
        paint: {
          "line-color": "rgba(251,191,36,0.78)",
          "line-width": 1.35,
          "line-dasharray": [2, 2],
        },
      },
      firstSymbolLayerId,
    );
  } else {
    map.setLayoutProperty(
      URBAN_WARD_PARTIAL_LINE_LAYER_ID,
      "visibility",
      "visible",
    );
  }

  if (!hasMapLayer(map, URBAN_CORP_LINE_LAYER_ID)) {
    map.addLayer(
      {
        id: URBAN_CORP_LINE_LAYER_ID,
        type: "line",
        source: URBAN_CORP_SOURCE_ID,
        layout: { visibility: "visible" },
        paint: {
          "line-color": "rgba(226,232,240,0.58)",
          "line-width": 1.8,
        },
      },
      firstSymbolLayerId,
    );
  } else {
    map.setLayoutProperty(URBAN_CORP_LINE_LAYER_ID, "visibility", "visible");
  }

  if (!hasMapLayer(map, URBAN_WARD_HOVER_LAYER_ID)) {
    map.addLayer(
      {
        id: URBAN_WARD_HOVER_LAYER_ID,
        type: "line",
        source: URBAN_WARD_SOURCE_ID,
        layout: { visibility: "visible" },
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
      firstSymbolLayerId,
    );
  } else {
    map.setLayoutProperty(URBAN_WARD_HOVER_LAYER_ID, "visibility", "visible");
  }

  if (!hasMapLayer(map, URBAN_WARD_SELECTED_LAYER_ID)) {
    map.addLayer(
      {
        id: URBAN_WARD_SELECTED_LAYER_ID,
        type: "line",
        source: URBAN_WARD_SOURCE_ID,
        filter: ["==", ["get", "selected"], true],
        layout: { visibility: "visible" },
        paint: {
          "line-color": "rgba(103,232,249,0.98)",
          "line-width": 2.8,
        },
      },
      firstSymbolLayerId,
    );
  } else {
    map.setLayoutProperty(URBAN_WARD_SELECTED_LAYER_ID, "visibility", "visible");
  }

  if (!hasMapLayer(map, URBAN_WARD_LABEL_LAYER_ID)) {
    map.addLayer({
      id: URBAN_WARD_LABEL_LAYER_ID,
      type: "symbol",
      source: URBAN_WARD_SOURCE_ID,
      minzoom: 12.2,
      layout: {
        visibility: "visible",
        "text-field": ["get", "ward_name"],
        "text-size": 10.5,
        "text-max-width": 8,
        "text-allow-overlap": false,
      },
      paint: {
        "text-color": "rgba(226,232,240,0.88)",
        "text-halo-color": "rgba(9,14,22,0.9)",
        "text-halo-width": 1.2,
      },
    });
  } else {
    map.setLayoutProperty(URBAN_WARD_LABEL_LAYER_ID, "visibility", "visible");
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
}: MapboxViewProps) {
  const mapContainerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<mapboxgl.Map | null>(null);
  const markersRef = useRef<mapboxgl.Marker[]>([]);
  const regionalMarkerRef = useRef<mapboxgl.Marker | null>(null);
  const localCellMarkerRef = useRef<mapboxgl.Marker | null>(null);
  const surfaceCacheRef = useRef<Map<string, ClimateSurfaceResult>>(new Map());
  const hasFitInitialBoundsRef = useRef(false);
  const mapLoadedRef = useRef(false);
  const isApplyingSyncedViewRef = useRef(false);
  const onInspectAreaRef = useRef(onInspectArea);
  const onViewChangeRef = useRef(onViewChange);
  const onSelectCityRef = useRef(onSelectCity);
  const onSelectWardRef = useRef(onSelectWard);
  onInspectAreaRef.current = onInspectArea;
  onViewChangeRef.current = onViewChange;
  onSelectCityRef.current = onSelectCity;
  onSelectWardRef.current = onSelectWard;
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

    const map = new mapboxgl.Map({
      container: mapContainerRef.current,
      style: MAPBOX_STYLE,
      center: [77.5946, 12.9716],
      zoom: 10.6,
      minZoom: 2.0,
      maxZoom: 16,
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
      map.setFog({
        color: "rgb(3, 8, 18)",
        "high-color": "rgb(12, 55, 72)",
        "horizon-blend": 0.08,
        "space-color": "rgb(0, 2, 8)",
        "star-intensity": 0.08,
      });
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
      map.remove();
      mapRef.current = null;
      mapLoadedRef.current = false;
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

  useEffect(() => {
    const map = mapRef.current;

    if (!map) {
      return;
    }

    const updateH3 = () => {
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
        urbanH3Layer,
        selectedUrbanH3CellId,
        urbanH3Opacity,
      );
    };

    if (mapLoadedRef.current || map.isStyleLoaded()) {
      updateH3();
    } else {
      map.once("load", updateH3);
    }
  }, [
    geographyMode,
    selectedUrbanH3CellId,
    urbanH3Cells,
    urbanGridCells,
    urbanH3Enabled,
    urbanH3Layer,
    urbanH3Opacity,
    urbanWeatherCells,
    urbanLstPredictions,
    urbanLstResponse,
    urbanClimateResponse,
    urbanVulnGridScores,
    urbanAccessibilityResponse,
  ]);

  // GBA 369-ward choropleth & 5-corporation outline surface
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    const updateWards = () => {
      applyUrbanWardSurface(
        map,
        urbanH3Enabled && geographyMode === "wards",
        wardBoundaries,
        wardGridScores,
        wardAdaptationPriority,
        urbanH3Layer,
        selectedWardUid,
        corporationFilter,
        urbanH3Opacity,
      );
    };

    if (mapLoadedRef.current || map.isStyleLoaded()) {
      updateWards();
    } else {
      map.once("load", updateWards);
    }
  }, [
    corporationFilter,
    geographyMode,
    selectedWardUid,
    urbanH3Enabled,
    urbanH3Layer,
    urbanH3Opacity,
    wardAdaptationPriority,
    wardBoundaries,
    wardGridScores,
  ]);

  // Smoothly fit bounds when corporationFilter changes in GBA ward mode
  useEffect(() => {
    const map = mapRef.current;
    if (!map || geographyMode !== "wards" || !wardBoundaries?.corporations_geojson) {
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
  }, [geographyMode, urbanH3Enabled, urbanH3Layer, wardBoundaries, wardGridScores]);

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
    urbanGridCells,
    urbanH3Cells,
    urbanH3Enabled,
    urbanH3Layer,
  ]);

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
