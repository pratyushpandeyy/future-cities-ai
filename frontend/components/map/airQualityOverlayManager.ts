import type mapboxgl from "mapbox-gl";
import type { AirQualityOverviewResponse } from "@/lib/api";
import type {
  BasemapMode,
  MapContextOverlayState,
} from "@/components/map/mapLayerRegistry";
import { addCustomLayerForBasemap } from "@/components/map/basemapManager";

const AQ_MODEL_SOURCE_ID = "future-cities-aq-cams-grid-source";
const AQ_MODEL_FILL_LAYER_ID = "future-cities-aq-cams-grid-fill";
const AQ_MODEL_LINE_LAYER_ID = "future-cities-aq-cams-grid-line";
const AQ_MODEL_LABEL_LAYER_ID = "future-cities-aq-cams-grid-label";

const AQ_STATION_SOURCE_ID = "future-cities-aq-stations-source";
const AQ_STATION_CIRCLE_LAYER_ID = "future-cities-aq-stations-circle";
const AQ_STATION_LABEL_LAYER_ID = "future-cities-aq-stations-label";

function hasLayer(map: mapboxgl.Map, id: string): boolean {
  try {
    return Boolean(map.getLayer(id));
  } catch {
    return false;
  }
}

export function applyAirQualityOverlays(
  map: mapboxgl.Map,
  overview: AirQualityOverviewResponse | null | undefined,
  contextOverlays: MapContextOverlayState,
  basemapMode: BasemapMode,
): void {
  // 1. Coarse native CAMS atmospheric-model grid (~40 km squares, never upsampled to H3)
  const showModel =
    Boolean(contextOverlays.airQualityModelGrid) &&
    Boolean(overview?.model_grid_geojson?.features?.length);

  if (!showModel || !overview) {
    [
      AQ_MODEL_FILL_LAYER_ID,
      AQ_MODEL_LINE_LAYER_ID,
      AQ_MODEL_LABEL_LAYER_ID,
    ].forEach((id) => {
      if (hasLayer(map, id)) map.setLayoutProperty(id, "visibility", "none");
    });
  } else {
    const src = map.getSource(AQ_MODEL_SOURCE_ID) as
      | mapboxgl.GeoJSONSource
      | undefined;
    if (src) {
      src.setData(overview.model_grid_geojson);
    } else {
      map.addSource(AQ_MODEL_SOURCE_ID, {
        type: "geojson",
        data: overview.model_grid_geojson,
      });
    }

    if (!hasLayer(map, AQ_MODEL_FILL_LAYER_ID)) {
      addCustomLayerForBasemap(
        map,
        {
          id: AQ_MODEL_FILL_LAYER_ID,
          type: "fill",
          source: AQ_MODEL_SOURCE_ID,
          layout: { visibility: "visible" },
          paint: {
            "fill-color": [
              "interpolate",
              ["linear"],
              ["coalesce", ["get", "pm2_5_ug_m3"], 0],
              0,
              "rgba(34, 197, 94, 0.14)",
              30,
              "rgba(234, 179, 8, 0.18)",
              60,
              "rgba(249, 115, 22, 0.22)",
              90,
              "rgba(239, 68, 68, 0.26)",
            ],
          },
        },
        basemapMode,
        { slot: "top", aboveSymbols: false },
      );
    } else {
      map.setLayoutProperty(AQ_MODEL_FILL_LAYER_ID, "visibility", "visible");
    }

    if (!hasLayer(map, AQ_MODEL_LINE_LAYER_ID)) {
      addCustomLayerForBasemap(
        map,
        {
          id: AQ_MODEL_LINE_LAYER_ID,
          type: "line",
          source: AQ_MODEL_SOURCE_ID,
          layout: { visibility: "visible" },
          paint: {
            "line-color": "rgba(250, 204, 21, 0.85)",
            "line-width": 1.6,
            "line-dasharray": [5, 3],
          },
        },
        basemapMode,
        { slot: "top", aboveSymbols: true },
      );
    } else {
      map.setLayoutProperty(AQ_MODEL_LINE_LAYER_ID, "visibility", "visible");
    }

    if (!hasLayer(map, AQ_MODEL_LABEL_LAYER_ID)) {
      addCustomLayerForBasemap(
        map,
        {
          id: AQ_MODEL_LABEL_LAYER_ID,
          type: "symbol",
          source: AQ_MODEL_SOURCE_ID,
          layout: {
            visibility: "visible",
            "text-field": [
              "concat",
              "CAMS ~40km\nPM2.5: ",
              ["to-string", ["coalesce", ["get", "pm2_5_ug_m3"], "N/A"]],
              " µg/m³",
            ],
            "text-size": 10,
            "text-allow-overlap": false,
          },
          paint: {
            "text-color": "#FEF08A",
            "text-halo-color": "rgba(9, 14, 22, 0.94)",
            "text-halo-width": 1.5,
          },
        },
        basemapMode,
        { slot: "top", aboveSymbols: true },
      );
    } else {
      map.setLayoutProperty(AQ_MODEL_LABEL_LAYER_ID, "visibility", "visible");
    }
  }

  // 2. Real CPCB / KSPCB CAAQMS ground monitoring station points
  const showStations =
    Boolean(contextOverlays.airQualityStations) &&
    Boolean(overview?.stations_geojson?.features?.length);

  if (!showStations || !overview) {
    [AQ_STATION_CIRCLE_LAYER_ID, AQ_STATION_LABEL_LAYER_ID].forEach((id) => {
      if (hasLayer(map, id)) map.setLayoutProperty(id, "visibility", "none");
    });
  } else {
    const src = map.getSource(AQ_STATION_SOURCE_ID) as
      | mapboxgl.GeoJSONSource
      | undefined;
    if (src) {
      src.setData(overview.stations_geojson);
    } else {
      map.addSource(AQ_STATION_SOURCE_ID, {
        type: "geojson",
        data: overview.stations_geojson,
      });
    }

    if (!hasLayer(map, AQ_STATION_CIRCLE_LAYER_ID)) {
      addCustomLayerForBasemap(
        map,
        {
          id: AQ_STATION_CIRCLE_LAYER_ID,
          type: "circle",
          source: AQ_STATION_SOURCE_ID,
          layout: { visibility: "visible" },
          paint: {
            "circle-radius": 6.5,
            "circle-color": [
              "case",
              ["boolean", ["get", "inside_gba"], true],
              "#22D3EE",
              "#F59E0B",
            ],
            "circle-stroke-color": "#090E16",
            "circle-stroke-width": 2,
          },
        },
        basemapMode,
        { slot: "top", aboveSymbols: true },
      );
    } else {
      map.setLayoutProperty(AQ_STATION_CIRCLE_LAYER_ID, "visibility", "visible");
    }

    if (!hasLayer(map, AQ_STATION_LABEL_LAYER_ID)) {
      addCustomLayerForBasemap(
        map,
        {
          id: AQ_STATION_LABEL_LAYER_ID,
          type: "symbol",
          source: AQ_STATION_SOURCE_ID,
          minzoom: 9.5,
          layout: {
            visibility: "visible",
            "text-field": ["concat", ["get", "name"], " (", ["get", "operator"], ")"],
            "text-size": 10,
            "text-offset": [0, 1.3],
            "text-anchor": "top",
            "text-allow-overlap": false,
          },
          paint: {
            "text-color": "#A5F3FC",
            "text-halo-color": "rgba(9, 14, 22, 0.94)",
            "text-halo-width": 1.4,
          },
        },
        basemapMode,
        { slot: "top", aboveSymbols: true },
      );
    } else {
      map.setLayoutProperty(AQ_STATION_LABEL_LAYER_ID, "visibility", "visible");
    }
  }
}
