import type mapboxgl from "mapbox-gl";
import type {
  AdminBoundariesResponse,
  AdminUnitProperties,
  MetroAdminLevelKey,
} from "@/lib/api";
import {
  METRO_ADMIN_LEVEL_TO_OVERLAY,
  type BasemapMode,
  type MapContextOverlayState,
} from "@/components/map/mapLayerRegistry";
import { addCustomLayerForBasemap } from "@/components/map/basemapManager";

interface MetroAdminLevelVisualSpec {
  level: MetroAdminLevelKey;
  sourceId: string;
  fillLayerId: string;
  lineLayerId: string;
  selectedLineLayerId: string;
  labelLayerId: string;
  lineColor: string;
  lineWidth: number;
  lineDasharray?: number[];
  fillColor: string;
  labelColor: string;
  labelMinZoom: number;
}

export const METRO_ADMIN_VISUAL_SPECS: readonly MetroAdminLevelVisualSpec[] = [
  {
    level: "taluk",
    sourceId: "future-cities-metro-admin-taluk-source",
    fillLayerId: "future-cities-metro-admin-taluk-fill",
    lineLayerId: "future-cities-metro-admin-taluk-line",
    selectedLineLayerId: "future-cities-metro-admin-taluk-selected",
    labelLayerId: "future-cities-metro-admin-taluk-label",
    lineColor: "rgba(251, 113, 133, 0.90)", // Rose-coral (distinct from emerald GBA)
    lineWidth: 2.0,
    lineDasharray: [4, 2],
    fillColor: "rgba(251, 113, 133, 0.20)",
    labelColor: "#FECDD3",
    labelMinZoom: 8.5,
  },
  {
    level: "gram_panchayat",
    sourceId: "future-cities-metro-admin-gp-source",
    fillLayerId: "future-cities-metro-admin-gp-fill",
    lineLayerId: "future-cities-metro-admin-gp-line",
    selectedLineLayerId: "future-cities-metro-admin-gp-selected",
    labelLayerId: "future-cities-metro-admin-gp-label",
    lineColor: "rgba(56, 189, 248, 0.80)", // Sky-blue
    lineWidth: 1.35,
    fillColor: "rgba(56, 189, 248, 0.18)",
    labelColor: "#BAE6FD",
    labelMinZoom: 11.2,
  },
  {
    level: "village",
    sourceId: "future-cities-metro-admin-village-source",
    fillLayerId: "future-cities-metro-admin-village-fill",
    lineLayerId: "future-cities-metro-admin-village-line",
    selectedLineLayerId: "future-cities-metro-admin-village-selected",
    labelLayerId: "future-cities-metro-admin-village-label",
    lineColor: "rgba(167, 139, 250, 0.72)", // Soft violet
    lineWidth: 1.0,
    lineDasharray: [2, 2],
    fillColor: "rgba(167, 139, 250, 0.18)",
    labelColor: "#DDD6FE",
    labelMinZoom: 12.6,
  },
  {
    level: "municipality",
    sourceId: "future-cities-metro-admin-municipality-source",
    fillLayerId: "future-cities-metro-admin-municipality-fill",
    lineLayerId: "future-cities-metro-admin-municipality-line",
    selectedLineLayerId: "future-cities-metro-admin-municipality-selected",
    labelLayerId: "future-cities-metro-admin-municipality-label",
    lineColor: "rgba(245, 158, 11, 0.95)", // Amber-gold (prominent non-GBA ULBs)
    lineWidth: 2.2,
    fillColor: "rgba(245, 158, 11, 0.22)",
    labelColor: "#FDE68A",
    labelMinZoom: 9.8,
  },
];

function hasLayer(map: mapboxgl.Map, id: string): boolean {
  try {
    return Boolean(map.getLayer(id));
  } catch {
    return false;
  }
}

export function applyMetroAdminOverlays(
  map: mapboxgl.Map,
  boundariesByLevel: Partial<Record<MetroAdminLevelKey, AdminBoundariesResponse>>,
  contextOverlays: MapContextOverlayState,
  selectedAdminUnitId: string | null | undefined,
  basemapMode: BasemapMode,
): void {
  for (const spec of METRO_ADMIN_VISUAL_SPECS) {
    const overlayKey = METRO_ADMIN_LEVEL_TO_OVERLAY[spec.level];
    const enabled = Boolean(contextOverlays[overlayKey]);
    const resp = boundariesByLevel[spec.level];
    const hasFeatures =
      enabled &&
      Boolean(resp?.available) &&
      (resp?.geojson?.features?.length ?? 0) > 0;

    if (!hasFeatures || !resp) {
      [
        spec.fillLayerId,
        spec.lineLayerId,
        spec.selectedLineLayerId,
        spec.labelLayerId,
      ].forEach((id) => {
        if (hasLayer(map, id)) {
          map.setLayoutProperty(id, "visibility", "none");
        }
      });
      continue;
    }

    const existingSource = map.getSource(spec.sourceId) as
      | mapboxgl.GeoJSONSource
      | undefined;
    if (existingSource) {
      existingSource.setData(resp.geojson as GeoJSON.FeatureCollection);
    } else {
      map.addSource(spec.sourceId, {
        type: "geojson",
        data: resp.geojson as GeoJSON.FeatureCollection,
      });
    }

    const selectedFilter: mapboxgl.FilterSpecification = [
      "==",
      ["get", "admin_id"],
      selectedAdminUnitId ?? "",
    ];

    if (!hasLayer(map, spec.fillLayerId)) {
      addCustomLayerForBasemap(
        map,
        {
          id: spec.fillLayerId,
          type: "fill",
          source: spec.sourceId,
          layout: { visibility: "visible" },
          paint: {
            "fill-color": spec.fillColor,
            "fill-opacity": [
              "case",
              ["==", ["get", "admin_id"], selectedAdminUnitId ?? ""],
              0.24,
              0.03,
            ],
          },
        },
        basemapMode,
      );
    } else {
      map.setLayoutProperty(spec.fillLayerId, "visibility", "visible");
      map.setPaintProperty(spec.fillLayerId, "fill-opacity", [
        "case",
        ["==", ["get", "admin_id"], selectedAdminUnitId ?? ""],
        0.24,
        0.03,
      ]);
    }

    if (!hasLayer(map, spec.lineLayerId)) {
      addCustomLayerForBasemap(
        map,
        {
          id: spec.lineLayerId,
          type: "line",
          source: spec.sourceId,
          layout: {
            visibility: "visible",
            "line-join": "round",
            "line-cap": "round",
          },
          paint: {
            "line-color": spec.lineColor,
            "line-width": spec.lineWidth,
            ...(spec.lineDasharray
              ? { "line-dasharray": spec.lineDasharray }
              : {}),
          },
        },
        basemapMode,
        { slot: "top", aboveSymbols: true },
      );
    } else {
      map.setLayoutProperty(spec.lineLayerId, "visibility", "visible");
    }

    if (!hasLayer(map, spec.selectedLineLayerId)) {
      addCustomLayerForBasemap(
        map,
        {
          id: spec.selectedLineLayerId,
          type: "line",
          source: spec.sourceId,
          filter: selectedFilter,
          layout: { visibility: "visible" },
          paint: {
            "line-color": "#FFFFFF",
            "line-width": spec.lineWidth + 1.4,
          },
        },
        basemapMode,
        { slot: "top", aboveSymbols: true },
      );
    } else {
      map.setLayoutProperty(spec.selectedLineLayerId, "visibility", "visible");
      map.setFilter(spec.selectedLineLayerId, selectedFilter);
    }

    if (!hasLayer(map, spec.labelLayerId)) {
      addCustomLayerForBasemap(
        map,
        {
          id: spec.labelLayerId,
          type: "symbol",
          source: spec.sourceId,
          minzoom: spec.labelMinZoom,
          layout: {
            visibility: "visible",
            "text-field": ["get", "name"],
            "text-size": 10.5,
            "text-max-width": 10,
            "text-allow-overlap": false,
          },
          paint: {
            "text-color": spec.labelColor,
            "text-halo-color": "rgba(9, 14, 22, 0.92)",
            "text-halo-width": 1.4,
          },
        },
        basemapMode,
        { slot: "top", aboveSymbols: true },
      );
    } else {
      map.setLayoutProperty(spec.labelLayerId, "visibility", "visible");
    }
  }
}

export function extractAdminUnitFromFeature(
  feature: mapboxgl.GeoJSONFeature | undefined,
): AdminUnitProperties | null {
  const props = feature?.properties;
  if (!props || !props.admin_id || !props.name || !props.admin_level) {
    return null;
  }
  const toBool = (v: unknown) => v === true || v === "true";
  const toNum = (v: unknown) => {
    const n = Number(v);
    return Number.isFinite(n) ? n : null;
  };
  return {
    admin_id: String(props.admin_id),
    name: String(props.name),
    admin_level: String(props.admin_level) as AdminUnitProperties["admin_level"],
    admin_level_label: String(props.admin_level_label ?? props.admin_level),
    subtype: props.subtype ? String(props.subtype) : null,
    parent_district: props.parent_district ? String(props.parent_district) : null,
    parent_taluk: props.parent_taluk ? String(props.parent_taluk) : null,
    parent_block: props.parent_block ? String(props.parent_block) : null,
    source_code: props.source_code ? String(props.source_code) : null,
    source_name: String(props.source_name ?? ""),
    reference_date: String(props.reference_date ?? ""),
    area_km2: toNum(props.area_km2),
    intersects_gba: toBool(props.intersects_gba),
    outside_gba: toBool(props.outside_gba),
    centroid_lon: toNum(props.centroid_lon),
    centroid_lat: toNum(props.centroid_lat),
  };
}
