import type mapboxgl from "mapbox-gl";
import {
  addCustomLayerForBasemap,
  isStandardBasemap,
} from "./basemapManager";
import type { BasemapMode, MapContextOverlayState } from "./mapLayerRegistry";

export const BUILDING_FOOTPRINT_LINE_LAYER_ID =
  "future-cities-building-footprints-line";
export const BUILDING_3D_EXTRUSION_LAYER_ID =
  "future-cities-buildings-3d-extrusion";

export const BUILDING_FOOTPRINT_MIN_ZOOM = 13.5;
export const BUILDING_3D_MIN_ZOOM = 14.5;

function hasLayer(map: mapboxgl.Map, layerId: string): boolean {
  try {
    return Boolean(map.getStyle()?.layers?.some((l) => l.id === layerId));
  } catch {
    return false;
  }
}

function hasCompositeBuildingSource(map: mapboxgl.Map): boolean {
  try {
    return Boolean(map.getSource("composite"));
  } catch {
    return false;
  }
}

/**
 * Manage zoom-gated 2D building footprints (z13.5+) and 3D building extrusions
 * (z14.5+) using Mapbox's existing vector tiles — zero raw GeoJSON downloads.
 *
 * - On Mapbox Standard (`3d` mode): native 3D buildings are controlled via
 *   `map.setConfigProperty("basemap", "show3dObjects", ...)`.
 * - On Classic styles (`dark-v11`, `satellite-streets-v12`): adds lightweight
 *   vector `line` (z13.5+) and `fill-extrusion` (z14.5+) layers bound to the
 *   built-in `composite` / `building` source-layer.
 */
export function applyMorphologyLayers(
  map: mapboxgl.Map,
  mode: BasemapMode,
  contextOverlays: MapContextOverlayState,
  isMobileViewport = false,
): void {
  const allow3d = !isMobileViewport && (contextOverlays.buildings3d || mode === "3d");

  if (isStandardBasemap(mode)) {
    try {
      map.setConfigProperty("basemap", "show3dObjects", allow3d);
    } catch {
      // Ignore during style transition
    }
    return;
  }

  if (!hasCompositeBuildingSource(map)) {
    return;
  }

  // 1. Neighbourhood-scale 2D building footprint outlines (zoom >= 13.5)
  const showFootprints = contextOverlays.buildingFootprints;
  if (!hasLayer(map, BUILDING_FOOTPRINT_LINE_LAYER_ID)) {
    if (showFootprints) {
      addCustomLayerForBasemap(
        map,
        {
          id: BUILDING_FOOTPRINT_LINE_LAYER_ID,
          type: "line",
          source: "composite",
          "source-layer": "building",
          minzoom: BUILDING_FOOTPRINT_MIN_ZOOM,
          layout: {
            visibility: "visible",
          },
          paint: {
            "line-color":
              mode === "satellite"
                ? "rgba(226, 232, 240, 0.34)"
                : "rgba(148, 163, 184, 0.28)",
            "line-width": [
              "interpolate",
              ["linear"],
              ["zoom"],
              13.5,
              0.4,
              16,
              0.9,
            ],
          },
        },
        mode,
      );
    }
  } else {
    map.setLayoutProperty(
      BUILDING_FOOTPRINT_LINE_LAYER_ID,
      "visibility",
      showFootprints ? "visible" : "none",
    );
  }

  // 2. Block/street-scale 3D building extrusion (zoom >= 14.5, desktop only)
  if (!hasLayer(map, BUILDING_3D_EXTRUSION_LAYER_ID)) {
    if (allow3d) {
      addCustomLayerForBasemap(
        map,
        {
          id: BUILDING_3D_EXTRUSION_LAYER_ID,
          type: "fill-extrusion",
          source: "composite",
          "source-layer": "building",
          filter: ["==", "extrude", "true"],
          minzoom: BUILDING_3D_MIN_ZOOM,
          layout: {
            visibility: "visible",
          },
          paint: {
            "fill-extrusion-color": [
              "case",
              ["has", "height"],
              "#293548",
              "#1e293b",
            ],
            "fill-extrusion-height": [
              "interpolate",
              ["linear"],
              ["zoom"],
              14.5,
              0,
              15.2,
              ["coalesce", ["get", "height"], 6],
            ],
            "fill-extrusion-base": [
              "interpolate",
              ["linear"],
              ["zoom"],
              14.5,
              0,
              15.2,
              ["coalesce", ["get", "min_height"], 0],
            ],
            "fill-extrusion-opacity": 0.62,
          },
        },
        mode,
      );
    }
  } else {
    map.setLayoutProperty(
      BUILDING_3D_EXTRUSION_LAYER_ID,
      "visibility",
      allow3d ? "visible" : "none",
    );
  }
}
