import type mapboxgl from "mapbox-gl";
import type { BasemapMode, MapContextOverlayState } from "./mapLayerRegistry";

export const BASEMAP_STYLE_URLS: Record<BasemapMode, string> = {
  dark: "mapbox://styles/mapbox/dark-v11",
  satellite: "mapbox://styles/mapbox/satellite-streets-v12",
  "3d": "mapbox://styles/mapbox/standard",
};

export interface BasemapOption {
  mode: BasemapMode;
  label: string;
  shortLabel: string;
  description: string;
  styleUrl: string;
  usesStandardSlots: boolean;
  defaultPitch: number;
  maxZoom: number;
}

export const BASEMAP_OPTIONS: readonly BasemapOption[] = [
  {
    mode: "dark",
    label: "Dark Analytical",
    shortLabel: "Dark",
    description:
      "Charcoal dark vector canvas with muted green park accents and crisp analytical overlays.",
    styleUrl: BASEMAP_STYLE_URLS.dark,
    usesStandardSlots: false,
    defaultPitch: 0,
    maxZoom: 18.5,
  },
  {
    mode: "satellite",
    label: "Satellite",
    shortLabel: "Satellite",
    description:
      "Aerial imagery with street labels so you can compare heat overlays against real tree canopy and roofs.",
    styleUrl: BASEMAP_STYLE_URLS.satellite,
    usesStandardSlots: false,
    defaultPitch: 0,
    maxZoom: 18.5,
  },
  {
    mode: "3d",
    label: "3D Morphology",
    shortLabel: "3D",
    description:
      "Mapbox Standard dusk lighting with realistic 3D buildings at neighbourhood zoom (z14.5+).",
    styleUrl: BASEMAP_STYLE_URLS["3d"],
    usesStandardSlots: true,
    defaultPitch: 45,
    maxZoom: 18.5,
  },
];

export function getBasemapOption(mode: BasemapMode): BasemapOption {
  return BASEMAP_OPTIONS.find((opt) => opt.mode === mode) ?? BASEMAP_OPTIONS[0];
}

export function getBasemapStyleUrl(mode: BasemapMode): string {
  return BASEMAP_STYLE_URLS[mode] ?? BASEMAP_STYLE_URLS.dark;
}

export function isStandardBasemap(mode: BasemapMode): boolean {
  return mode === "3d";
}

export function findFirstSymbolLayerId(map: mapboxgl.Map): string | undefined {
  try {
    return map.getStyle()?.layers?.find((layer) => layer.type === "symbol")?.id;
  } catch {
    return undefined;
  }
}

/**
 * Add a custom Mapbox layer respecting Mapbox GL JS v3 architecture:
 * - On Standard (`3d`): uses `slot: "middle"` (or `"top"` for labels/selection)
 *   and skips `beforeId` since Standard encapsulates basemap layers in a fragment.
 * - On Classic (`dark-v11`, `satellite-streets-v12`): inserts before the first
 *   symbol layer so road/place labels stay legible above choropleth fills.
 */
export function addCustomLayerForBasemap(
  map: mapboxgl.Map,
  layerSpec: mapboxgl.LayerSpecification,
  mode: BasemapMode,
  options?: { slot?: "bottom" | "middle" | "top"; aboveSymbols?: boolean },
): void {
  if (isStandardBasemap(mode)) {
    const slottedSpec = {
      ...layerSpec,
      slot: options?.slot ?? "middle",
    } as mapboxgl.LayerSpecification;
    // Ensure analytical fills stay legible under Standard dusk lighting
    if (
      slottedSpec.type === "fill" &&
      slottedSpec.paint &&
      !("fill-emissive-strength" in slottedSpec.paint)
    ) {
      slottedSpec.paint = {
        ...slottedSpec.paint,
        "fill-emissive-strength": 0.65,
      };
    }
    if (
      slottedSpec.type === "line" &&
      slottedSpec.paint &&
      !("line-emissive-strength" in slottedSpec.paint)
    ) {
      slottedSpec.paint = {
        ...slottedSpec.paint,
        "line-emissive-strength": 0.85,
      };
    }
    map.addLayer(slottedSpec);
    return;
  }

  const beforeId = options?.aboveSymbols ? undefined : findFirstSymbolLayerId(map);
  map.addLayer(layerSpec, beforeId);
}

export const BASEMAP_DEFAULT_OPACITY: Record<BasemapMode, number> = {
  dark: 0.64,
  satellite: 0.44,
  "3d": 0.50,
};

/**
 * Build a zoom-dependent fill-opacity expression so analytical overlays communicate
 * clearly at city/ward scale while gently fading at neighbourhood/block zoom (z13.5+)
 * so roads, parks, satellite imagery, and 3D buildings remain recognisable.
 */
export function buildAnalyticalFillOpacityExpression(
  userOpacity: number,
  mode: BasemapMode,
  isPartialCase = false,
): mapboxgl.ExpressionSpecification {
  const modeScale = mode === "satellite" ? 0.68 : mode === "3d" ? 0.74 : 1.0;
  const cityOpacity = Math.max(0.12, Math.min(0.92, userOpacity * modeScale));
  const hoodOpacity = Math.max(0.1, cityOpacity * 0.72);
  const blockOpacity = Math.max(0.08, cityOpacity * 0.52);

  if (!isPartialCase) {
    return [
      "interpolate",
      ["linear"],
      ["zoom"],
      10,
      cityOpacity,
      13.5,
      hoodOpacity,
      16,
      blockOpacity,
    ] as mapboxgl.ExpressionSpecification;
  }

  return [
    "interpolate",
    ["linear"],
    ["zoom"],
    10,
    ["case", ["==", ["get", "partial"], true], Math.max(0.12, cityOpacity * 0.78), cityOpacity],
    13.5,
    ["case", ["==", ["get", "partial"], true], Math.max(0.1, hoodOpacity * 0.78), hoodOpacity],
    16,
    ["case", ["==", ["get", "partial"], true], Math.max(0.08, blockOpacity * 0.78), blockOpacity],
  ] as mapboxgl.ExpressionSpecification;
}

/**
 * Toggle street network visibility on Classic or Standard styles without
 * re-running full basemap paint overrides.
 */
export function applyStreetNetworkVisibility(
  map: mapboxgl.Map,
  mode: BasemapMode,
  visible: boolean,
): void {
  if (isStandardBasemap(mode)) {
    try {
      map.setConfigProperty("basemap", "showRoadLabels", visible);
    } catch {
      // Ignore transient style swap
    }
    return;
  }

  let layers: mapboxgl.LayerSpecification[] = [];
  try {
    layers = map.getStyle()?.layers ?? [];
  } catch {
    return;
  }
  const vis = visible ? "visible" : "none";
  for (const layer of layers) {
    const id = layer.id.toLowerCase();
    if (
      (id.includes("road") || id.includes("bridge") || id.includes("tunnel")) &&
      !id.includes("future-cities")
    ) {
      try {
        map.setLayoutProperty(layer.id, "visibility", vis);
      } catch {
        // Ignore locked layers
      }
    }
  }
}

/**
 * Apply basemap-specific cartographic enhancements safely after `style.load`.
 * - Dark Analytical: subtle green vegetation/park accents, muted blue water, clean roads.
 * - 3D Morphology (Standard): dusk lighting preset, 3D objects controlled by overlay state.
 * - Satellite: preserve crisp aerial imagery; toggle road visibility if requested.
 */
export function applyBasemapEnhancements(
  map: mapboxgl.Map,
  mode: BasemapMode,
  contextOverlays: MapContextOverlayState,
): void {
  if (isStandardBasemap(mode)) {
    try {
      map.setConfigProperty("basemap", "lightPreset", "dusk");
      map.setConfigProperty("basemap", "show3dObjects", contextOverlays.buildings3d || mode === "3d");
      map.setConfigProperty("basemap", "showRoadLabels", contextOverlays.streetNetwork);
      map.setConfigProperty("basemap", "showPlaceLabels", true);
      map.setConfigProperty("basemap", "showPointOfInterestLabels", false);
    } catch {
      // Standard config properties may not be ready during transient teardown
    }
    return;
  }

  applyStreetNetworkVisibility(map, mode, contextOverlays.streetNetwork);

  // Dark Analytical green cartographic accents for vegetation/parks and muted blue water
  if (mode !== "dark") {
    return;
  }

  let layers: mapboxgl.LayerSpecification[] = [];
  try {
    layers = map.getStyle()?.layers ?? [];
  } catch {
    return;
  }

  for (const layer of layers) {
    const id = layer.id.toLowerCase();
    if (layer.type === "fill") {
      if (id === "landuse" || id.includes("park") || id.includes("green")) {
        try {
          map.setPaintProperty(layer.id, "fill-color", "rgba(16, 68, 48, 0.58)");
        } catch {
          // Ignore expression-incompatible layer
        }
      } else if (id === "water") {
        try {
          map.setPaintProperty(layer.id, "fill-color", "#0c2238");
        } catch {
          // Ignore
        }
      }
    }
  }
}

/**
 * Smoothly transition camera pitch when entering/exiting 3D Morphology mode
 * without resetting the user's current centre or zoom.
 */
export function syncCameraForBasemap(
  map: mapboxgl.Map,
  mode: BasemapMode,
  allow3dPitch: boolean,
): void {
  try {
    const targetPitch = mode === "3d" && allow3dPitch ? 45 : 0;
    if (Math.abs(map.getPitch() - targetPitch) > 1) {
      map.easeTo({
        pitch: targetPitch,
        duration: 450,
        essential: true,
      });
    }
    if (mode === "3d" && allow3dPitch && map.getZoom() < 13.8) {
      // Gently hint closer only if user explicitly entered 3D mode while zoomed out?
      // Preserve exact camera position per Stage 12 requirement #11 (do NOT override zoom).
    }
  } catch {
    // Ignore transient map teardown
  }
}
