import type { UrbanH3LayerKey } from "@/lib/api/mockClient";
import { DELTA_LST_COLOR_DOMAIN } from "@/lib/api";

export type BasemapMode = "dark" | "satellite" | "3d";

export type GisLayerGroupKey =
  | "climate"
  | "vulnerability"
  | "urban_morphology"
  | "accessibility"
  | "administrative";

export type EpistemicClass =
  | "Measured Remote Sensing"
  | "Modelled ML"
  | "Projected Climate"
  | "Proxy"
  | "Normative Index"
  | "Vector Basemap"
  | "Administrative";

export type MetroAdminOverlayKey =
  | "municipalityBoundaries"
  | "gramPanchayatBoundaries"
  | "villageBoundaries"
  | "talukBoundaries";

export type ContextOverlayKey =
  | "gbaBoundary"
  | "corporationBoundaries"
  | "wardBoundaries"
  | "municipalityBoundaries"
  | "gramPanchayatBoundaries"
  | "villageBoundaries"
  | "talukBoundaries"
  | "airQualityStations"
  | "airQualityModelGrid"
  | "h3Grid"
  | "buildingFootprints"
  | "buildings3d"
  | "streetNetwork";

export interface MapContextOverlayState {
  gbaBoundary: boolean;
  corporationBoundaries: boolean;
  wardBoundaries: boolean;
  municipalityBoundaries: boolean;
  gramPanchayatBoundaries: boolean;
  villageBoundaries: boolean;
  talukBoundaries: boolean;
  airQualityStations: boolean;
  airQualityModelGrid: boolean;
  h3Grid: boolean;
  buildingFootprints: boolean;
  buildings3d: boolean;
  streetNetwork: boolean;
}

export const METRO_ADMIN_OVERLAY_TO_LEVEL: Record<
  MetroAdminOverlayKey,
  "municipality" | "gram_panchayat" | "village" | "taluk"
> = {
  municipalityBoundaries: "municipality",
  gramPanchayatBoundaries: "gram_panchayat",
  villageBoundaries: "village",
  talukBoundaries: "taluk",
};

export const METRO_ADMIN_LEVEL_TO_OVERLAY: Record<
  "municipality" | "gram_panchayat" | "village" | "taluk",
  MetroAdminOverlayKey
> = {
  municipality: "municipalityBoundaries",
  gram_panchayat: "gramPanchayatBoundaries",
  village: "villageBoundaries",
  taluk: "talukBoundaries",
};

export const DEFAULT_CONTEXT_OVERLAYS: MapContextOverlayState = {
  gbaBoundary: true,
  corporationBoundaries: true,
  wardBoundaries: true,
  municipalityBoundaries: false,
  gramPanchayatBoundaries: false,
  villageBoundaries: false,
  talukBoundaries: false,
  airQualityStations: false,
  airQualityModelGrid: false,
  h3Grid: false,
  buildingFootprints: true,
  buildings3d: false,
  streetNetwork: true,
};

export interface GisAnalyticalLayerSpec {
  key: UrbanH3LayerKey;
  kind: "analytical";
  label: string;
  shortLabel: string;
  group: GisLayerGroupKey;
  epistemicClass: EpistemicClass;
  source: string;
  referenceYear: string;
  nativeResolution: string;
  unit: string;
  zoomRange: string;
  note: string;
  scenarioDependent: boolean;
  wardSupported: boolean;
  h3Supported: boolean;
  dotClass: string;
  rampClass: string;
  lowLabel: string;
  midLabel: string;
  highLabel: string;
}

export interface GisContextLayerSpec {
  key: ContextOverlayKey;
  kind: "context";
  label: string;
  group: GisLayerGroupKey;
  epistemicClass: EpistemicClass;
  source: string;
  referenceYear: string;
  nativeResolution: string;
  zoomRange: string;
  note: string;
}

export interface GisFutureLayerSpec {
  key: string;
  kind: "future";
  label: string;
  group: GisLayerGroupKey;
  epistemicClass: EpistemicClass;
  source: string;
  referenceYear: string;
  nativeResolution: string;
  zoomRange: string;
  note: string;
  statusLabel: string;
}

export type GisLayerSpec =
  | GisAnalyticalLayerSpec
  | GisContextLayerSpec
  | GisFutureLayerSpec;

export const GIS_LAYER_GROUPS: ReadonlyArray<{
  key: GisLayerGroupKey;
  title: string;
  defaultExpanded: boolean;
}> = [
  { key: "climate", title: "Climate", defaultExpanded: true },
  { key: "vulnerability", title: "Vulnerability", defaultExpanded: true },
  { key: "urban_morphology", title: "Urban Morphology", defaultExpanded: false },
  { key: "accessibility", title: "Accessibility", defaultExpanded: false },
  { key: "administrative", title: "Administrative", defaultExpanded: false },
];

export const BUILDING_HEIGHT_PROVENANCE_DISCLOSURE =
  "3D building heights combine mapped and inferred/default building data. They are indicative visual context, not a verified LiDAR building-height survey.";

export const TRACK_B_LIMITATION_DISCLOSURE =
  "Daytime (~10:30 AM) Landsat land-surface temperature anomaly (ΔLST), not 2m air temperature or UTCI. Static diagnostic (combined 2025 deployment reference R² ≈ 0.20); independent of CMIP6 future scenario controls.";

export const GIS_ANALYTICAL_LAYERS: readonly GisAnalyticalLayerSpec[] = [
  // CLIMATE
  {
    key: "heat_hazard",
    kind: "analytical",
    label: "CMIP6 Heat Hazard",
    shortLabel: "CMIP6 Heat Hazard",
    group: "climate",
    epistemicClass: "Projected Climate",
    source: "WorldClim v2.1 CMIP6 (3-GCM subset)",
    referenceYear: "2021–2100 (20-yr periods)",
    nativeResolution: "2.5 arc-min (~4.5 km)",
    unit: "0–100 hazard index",
    zoomRange: "z9 – z18",
    note: "Coarse macro-climate projection mapped onto H3/ward join units; values repeat across neighbouring cells.",
    scenarioDependent: true,
    wardSupported: true,
    h3Supported: true,
    dotClass: "bg-orange-500",
    rampClass: "bg-gradient-to-r from-[#FEF08A] via-[#EA580C] to-[#7F1D1D]",
    lowLabel: "0 (Lower)",
    midLabel: "50",
    highLabel: "100 (Extreme)",
  },
  {
    key: "predicted_lst_anomaly",
    kind: "analytical",
    label: "Daytime Surface Temperature (ΔLST)",
    shortLabel: "Track B Surface ΔLST",
    group: "climate",
    epistemicClass: "Modelled ML",
    source: "Frozen CatBoost Track B on Landsat 8/9 C2 L2",
    referenceYear: "2021–2025 (Mar–May)",
    nativeResolution: "~100m native TIRS → H3 r8",
    unit: "°C scene-relative daytime ΔLST",
    zoomRange: "z9 – z18",
    note: TRACK_B_LIMITATION_DISCLOSURE,
    scenarioDependent: false,
    wardSupported: true,
    h3Supported: true,
    dotClass: "bg-amber-400",
    rampClass: "bg-gradient-to-r from-[#0EA5E9] via-[#94A3B8] to-[#B91C1C]",
    lowLabel: `≤ ${DELTA_LST_COLOR_DOMAIN.minC.toFixed(1)} °C`,
    midLabel: "0.0 °C (median)",
    highLabel: `≥ +${DELTA_LST_COLOR_DOMAIN.maxC.toFixed(1)} °C`,
  },
  {
    key: "viirs_day_lst",
    kind: "analytical",
    label: "VIIRS Daytime LST (2021–2025)",
    shortLabel: "VIIRS Day LST",
    group: "climate",
    epistemicClass: "Measured Remote Sensing",
    source: "NASA VIIRS VNP21A2.002 (8-Day TES, ~1:30 PM LST)",
    referenceYear: "2021–2025 (229 composites)",
    nativeResolution: "~926.6 m native Sinusoidal grid",
    unit: "°C observed daytime LST",
    zoomRange: "z9 – z16",
    note: "Historical observed daytime satellite LST (not 2m air temperature or future projection). Native ~926.6 m pixels are never upsampled.",
    scenarioDependent: false,
    wardSupported: true,
    h3Supported: true,
    dotClass: "bg-amber-500",
    rampClass: "bg-gradient-to-r from-[#38BDF8] via-[#F59E0B] to-[#991B1B]",
    lowLabel: "≤ 26 °C",
    midLabel: "34 °C",
    highLabel: "≥ 42 °C",
  },
  {
    key: "viirs_night_lst",
    kind: "analytical",
    label: "VIIRS Nighttime LST (2021–2025)",
    shortLabel: "VIIRS Night LST",
    group: "climate",
    epistemicClass: "Measured Remote Sensing",
    source: "NASA VIIRS VNP21A2.002 (8-Day TES, ~1:30 AM LST)",
    referenceYear: "2021–2025 (229 composites)",
    nativeResolution: "~926.6 m native Sinusoidal grid",
    unit: "°C observed nighttime LST",
    zoomRange: "z9 – z16",
    note: "Historical observed nighttime satellite LST (not 2m air temperature, UTCI, or human thermal comfort). Native ~926.6 m pixels are never upsampled.",
    scenarioDependent: false,
    wardSupported: true,
    h3Supported: true,
    dotClass: "bg-indigo-400",
    rampClass: "bg-gradient-to-r from-[#1E3A8A] via-[#9333EA] to-[#F59E0B]",
    lowLabel: "≤ 16 °C",
    midLabel: "21 °C",
    highLabel: "≥ 26 °C",
  },
  {
    key: "viirs_day_night_diff",
    kind: "analytical",
    label: "VIIRS Day–Night LST Diff (2021–2025)",
    shortLabel: "VIIRS Day−Night",
    group: "climate",
    epistemicClass: "Measured Remote Sensing",
    source: "NASA VIIRS VNP21A2.002 (Day minus Night LST)",
    referenceYear: "2021–2025 (229 composites)",
    nativeResolution: "~926.6 m native Sinusoidal grid",
    unit: "°C diurnal LST contrast",
    zoomRange: "z9 – z16",
    note: "Daytime minus nighttime radiative surface temperature. A smaller difference does not by itself establish poor nighttime thermal comfort.",
    scenarioDependent: false,
    wardSupported: true,
    h3Supported: true,
    dotClass: "bg-cyan-400",
    rampClass: "bg-gradient-to-r from-[#0F766E] via-[#38BDF8] to-[#F59E0B]",
    lowLabel: "≤ 6 °C",
    midLabel: "13 °C",
    highLabel: "≥ 20 °C",
  },

  // VULNERABILITY
  {
    key: "adaptation_priority",
    kind: "analytical",
    label: "Adaptation Priority Index (API)",
    shortLabel: "Adaptation Priority (API)",
    group: "vulnerability",
    epistemicClass: "Normative Index",
    source: "Stage 7 4-Dimension Index (H, E, S, A)",
    referenceYear: "Scenario-aware + 2020–2026 baselines",
    nativeResolution: "369 GBA Wards (H3 r8 + ~4.5 km CMIP6)",
    unit: "0–100 priority score",
    zoomRange: "z9 – z16",
    note: "Equal-weight 0.25H + 0.25E + 0.25S + 0.25A (excludes Composite Vulnerability). Fixed thresholds: ≥70 Very High, 55–70 High, 40–55 Moderate.",
    scenarioDependent: true,
    wardSupported: true,
    h3Supported: false,
    dotClass: "bg-red-500",
    rampClass: "bg-gradient-to-r from-[#334155] via-[#F59E0B] via-[#EA580C] to-[#DC2626]",
    lowLabel: "<40 Low",
    midLabel: "55 High",
    highLabel: "≥70 Very High",
  },
  {
    key: "composite_heat_vulnerability",
    kind: "analytical",
    label: "Composite Thermal Vulnerability",
    shortLabel: "Composite Vulnerability",
    group: "vulnerability",
    epistemicClass: "Normative Index",
    source: "IPCC Hazard × Sensitivity × Adaptive Capacity",
    referenceYear: "Scenario-aware + 2020–2021 baselines",
    nativeResolution: "Multi-resolution join (10m – 4.5 km)",
    unit: "0–100 vulnerability index",
    zoomRange: "z9 – z18",
    note: "Composite thermal screening index across available hazard, sensitivity, cooling, and exposure dimensions.",
    scenarioDependent: true,
    wardSupported: true,
    h3Supported: true,
    dotClass: "bg-rose-500",
    rampClass: "bg-gradient-to-r from-[#334155] via-[#A855F7] to-[#881337]",
    lowLabel: "0 (Low)",
    midLabel: "50",
    highLabel: "100 (High)",
  },
  {
    key: "heat_sensitivity_proxy",
    kind: "analytical",
    label: "Surface Heat Sensitivity",
    shortLabel: "Surface Heat Sensitivity",
    group: "vulnerability",
    epistemicClass: "Measured Remote Sensing",
    source: "ESA WorldCover 2021 v200",
    referenceYear: "2021",
    nativeResolution: "10m native → H3 r8 / Ward",
    unit: "0–100 sensitivity proxy",
    zoomRange: "z9 – z18",
    note: "Surface heat-retention sensitivity proxy from built-up, bare land, tree canopy, low vegetation, and water fractions.",
    scenarioDependent: false,
    wardSupported: true,
    h3Supported: true,
    dotClass: "bg-amber-600",
    rampClass: "bg-gradient-to-r from-[#475569] via-[#D97706] to-[#7C2D12]",
    lowLabel: "0 (Low)",
    midLabel: "50",
    highLabel: "100 (High)",
  },
  {
    key: "green_cooling_capacity",
    kind: "analytical",
    label: "Green & Blue Cooling",
    shortLabel: "Green & Blue Cooling",
    group: "vulnerability",
    epistemicClass: "Proxy",
    source: "ESA WorldCover 2021 v200",
    referenceYear: "2021",
    nativeResolution: "10m native → H3 r8 / Ward",
    unit: "0–100 cooling capacity",
    zoomRange: "z9 – z18",
    note: "Tree canopy, non-canopy vegetation, water, and pervious surface cooling capacity proxy (higher = stronger cooling).",
    scenarioDependent: false,
    wardSupported: true,
    h3Supported: true,
    dotClass: "bg-emerald-400",
    rampClass: "bg-gradient-to-r from-[#78350F] via-[#65A30D] to-[#047857]",
    lowLabel: "0 (Lower)",
    midLabel: "50",
    highLabel: "100 (Stronger)",
  },
  {
    key: "population_exposure",
    kind: "analytical",
    label: "Population Exposure (2020)",
    shortLabel: "Population Exposure",
    group: "vulnerability",
    epistemicClass: "Proxy",
    source: "WorldPop 2020 UN-adjusted",
    referenceYear: "2020",
    nativeResolution: "~100m native → H3 r8 / Ward",
    unit: "0–100 exposure index",
    zoomRange: "z9 – z18",
    note: "Baseline 2020 log-scaled population density exposure index; not a census headcount or future demographic projection.",
    scenarioDependent: false,
    wardSupported: true,
    h3Supported: true,
    dotClass: "bg-violet-400",
    rampClass: "bg-gradient-to-r from-[#1E293B] via-[#8B5CF6] to-[#F0ABFC]",
    lowLabel: "0 (Low)",
    midLabel: "50",
    highLabel: "100 (Dense)",
  },

  // ACCESSIBILITY
  {
    key: "network_accessibility",
    kind: "analytical",
    label: "Overall Accessibility",
    shortLabel: "Overall Accessibility",
    group: "accessibility",
    epistemicClass: "Proxy",
    source: "Offline 2026 OSM Walking Network",
    referenceYear: "2026 snapshot",
    nativeResolution: "OSM pedestrian graph → H3 r8 / Ward",
    unit: "0–100 access score",
    zoomRange: "z9 – z18",
    note: "Composite pedestrian walking-network accessibility (45% connectivity, 35% hospital walk, 20% park walk). Missing cells remain unavailable.",
    scenarioDependent: false,
    wardSupported: true,
    h3Supported: true,
    dotClass: "bg-teal-400",
    rampClass: "bg-gradient-to-r from-[#334155] via-[#06B6D4] to-[#2DD4BF]",
    lowLabel: "0 (Lower)",
    midLabel: "50",
    highLabel: "100 (Higher)",
  },
  {
    key: "park_accessibility",
    kind: "analytical",
    label: "Park Accessibility",
    shortLabel: "Park Accessibility",
    group: "accessibility",
    epistemicClass: "Proxy",
    source: "Offline 2026 OSM Parks & Walking Graph",
    referenceYear: "2026 snapshot",
    nativeResolution: "OSM pedestrian network → H3 r8 / Ward",
    unit: "Walk proximity score (0–2,000 m)",
    zoomRange: "z10 – z18",
    note: "Sub-metric from precomputed shortest-path walking distance to nearest mapped park/recreation space (2,000 m cap; area-weighted in GBA Wards mode).",
    scenarioDependent: false,
    wardSupported: true,
    h3Supported: true,
    dotClass: "bg-emerald-500",
    rampClass: "bg-gradient-to-r from-[#334155] via-[#10B981] to-[#6EE7B7]",
    lowLabel: "≥2.0 km",
    midLabel: "1.0 km",
    highLabel: "0 m (Near)",
  },
  {
    key: "healthcare_accessibility",
    kind: "analytical",
    label: "Healthcare Accessibility",
    shortLabel: "Healthcare Accessibility",
    group: "accessibility",
    epistemicClass: "Proxy",
    source: "Offline 2026 OSM Hospitals & Walking Graph",
    referenceYear: "2026 snapshot",
    nativeResolution: "OSM pedestrian network → H3 r8 / Ward",
    unit: "Walk proximity score (0–5,000 m)",
    zoomRange: "z10 – z18",
    note: "Sub-metric from precomputed shortest-path walking distance to nearest mapped hospital (5,000 m cap; area-weighted in GBA Wards mode).",
    scenarioDependent: false,
    wardSupported: true,
    h3Supported: true,
    dotClass: "bg-sky-400",
    rampClass: "bg-gradient-to-r from-[#334155] via-[#0284C7] to-[#7DD3FC]",
    lowLabel: "≥5.0 km",
    midLabel: "2.5 km",
    highLabel: "0 m (Near)",
  },
  {
    key: "street_connectivity",
    kind: "analytical",
    label: "Street Connectivity",
    shortLabel: "Street Connectivity",
    group: "accessibility",
    epistemicClass: "Proxy",
    source: "Offline 2026 OSM Pedestrian Graph",
    referenceYear: "2026 snapshot",
    nativeResolution: "OSM intersection density → H3 r8 / Ward",
    unit: "0–100 connectivity score",
    zoomRange: "z10 – z18",
    note: "Sub-metric measuring pedestrian street-network connectivity (area-weighted in GBA Wards mode); disconnected/unmapped cells remain unavailable.",
    scenarioDependent: false,
    wardSupported: true,
    h3Supported: true,
    dotClass: "bg-cyan-400",
    rampClass: "bg-gradient-to-r from-[#334155] via-[#0891B2] to-[#67E8F9]",
    lowLabel: "0 (Sparse)",
    midLabel: "50",
    highLabel: "100 (Connected)",
  },
];

export const GIS_CONTEXT_LAYERS: readonly GisContextLayerSpec[] = [
  // CLIMATE — AIR QUALITY (strictly separated: real ground stations vs coarse ~40 km CAMS grid)
  {
    key: "airQualityStations",
    kind: "context",
    label: "AQ Monitoring Stations (CPCB/KSPCB)",
    group: "climate",
    epistemicClass: "Measured Remote Sensing",
    source: "CPCB / KSPCB CAAQMS Station Registry",
    referenceYear: "Operational station locations",
    nativeResolution: "11 point stations (10 GBA · 1 outer)",
    zoomRange: "z9 – z18",
    note: "Real CPCB/KSPCB CAAQMS monitoring station locations. Point stations do not represent area-wide pollution across outer Gram Panchayats or villages.",
  },
  {
    key: "airQualityModelGrid",
    kind: "context",
    label: "AQ Model Grid (CAMS ~40 km)",
    group: "climate",
    epistemicClass: "Modelled ML",
    source: "Open-Meteo Air Quality / CAMS Global",
    referenceYear: "Live hourly atmospheric model",
    nativeResolution: "9 coarse ~40 km native nodes (never H3)",
    zoomRange: "z8.5 – z16",
    note: "Coarse native CAMS Global atmospheric-model cells (PM2.5, PM10, NO2, O3). Displayed at native coarse resolution without upsampling to H3 r8.",
  },

  // URBAN MORPHOLOGY
  {
    key: "buildingFootprints",
    kind: "context",
    label: "Building Footprints",
    group: "urban_morphology",
    epistemicClass: "Vector Basemap",
    source: "Mapbox Streets v8 / OpenStreetMap",
    referenceYear: "Continuous vector tiles",
    nativeResolution: "Individual building polygons",
    zoomRange: "z13.5 – z18.5",
    note: "Subtle 2D building footprint outlines fade in at neighbourhood zoom without loading raw city-wide GeoJSON.",
  },
  {
    key: "buildings3d",
    kind: "context",
    label: "Building Heights / 3D Buildings",
    group: "urban_morphology",
    epistemicClass: "Vector Basemap",
    source: "Mapbox Standard / Streets v8 Buildings",
    referenceYear: "Continuous vector tiles",
    nativeResolution: "Vector building extrusions",
    zoomRange: "z14.5 – z18.5",
    note: BUILDING_HEIGHT_PROVENANCE_DISCLOSURE,
  },
  {
    key: "streetNetwork",
    kind: "context",
    label: "Street Network",
    group: "urban_morphology",
    epistemicClass: "Vector Basemap",
    source: "Mapbox Streets / OpenStreetMap",
    referenceYear: "Continuous vector tiles",
    nativeResolution: "Vector road & street graph",
    zoomRange: "z10 – z18.5",
    note: "Muted cartographic road network and street labels for orientation beneath analytical overlays.",
  },

  // ADMINISTRATIVE
  {
    key: "gbaBoundary",
    kind: "context",
    label: "GBA Boundary",
    group: "administrative",
    epistemicClass: "Administrative",
    source: "Govt. of Karnataka UDD Gazette (Nov/Dec 2025)",
    referenceYear: "2025 delimitation",
    nativeResolution: "Official 717.21 km² boundary",
    zoomRange: "z9 – z18",
    note: "Outer Greater Bengaluru Authority municipal boundary derived from the 5-corporation union.",
  },
  {
    key: "corporationBoundaries",
    kind: "context",
    label: "Corporation Boundaries",
    group: "administrative",
    epistemicClass: "Administrative",
    source: "Govt. of Karnataka UDD Gazette (Nov/Dec 2025)",
    referenceYear: "2025 delimitation",
    nativeResolution: "5 GBA City Corporations",
    zoomRange: "z9 – z18",
    note: "Bengaluru Central, East, North, South, and West corporation boundaries.",
  },
  {
    key: "wardBoundaries",
    kind: "context",
    label: "GBA Ward Boundaries",
    group: "administrative",
    epistemicClass: "Administrative",
    source: "Govt. of Karnataka UDD Gazette (OpenCity/BharAtlas)",
    referenceYear: "2025 delimitation",
    nativeResolution: "369 official GBA wards",
    zoomRange: "z10 – z18",
    note: "Stackable administrative ward outlines inside GBA; remains toggleable even when viewing H3 resolution-8 analytical cells.",
  },
  {
    key: "municipalityBoundaries",
    kind: "context",
    label: "Municipalities & Town Panchayats",
    group: "administrative",
    epistemicClass: "Administrative",
    source: "MoHUA Swachh Bharat Mission / LGD ULBs",
    referenceYear: "Official LGD ULB layer",
    nativeResolution: "13 non-GBA CMCs / TMCs / TPs",
    zoomRange: "z9.5 – z18",
    note: "Urban Local Bodies outside GBA (e.g., Devanahalli, Hosakote, Anekal, Nelamangala, Chandapura). Reference & navigation overlay only; no fabricated climate scores.",
  },
  {
    key: "gramPanchayatBoundaries",
    kind: "context",
    label: "Gram Panchayats",
    group: "administrative",
    epistemicClass: "Administrative",
    source: "Ministry of Panchayati Raj / LGD",
    referenceYear: "Official LGD GP layer",
    nativeResolution: "191 Gram Panchayats (72.5% of extent)",
    zoomRange: "z10 – z18",
    note: "Rural Gram Panchayat boundaries outside municipal limits across Bengaluru Urban, Rural, Ramanagara, and Kolar. Reference & navigation overlay only.",
  },
  {
    key: "villageBoundaries",
    kind: "context",
    label: "Revenue Villages",
    group: "administrative",
    epistemicClass: "Administrative",
    source: "KGIS / KSRSAC (Govt. of Karnataka)",
    referenceYear: "KGIS official village layer",
    nativeResolution: "1,600 Karnataka villages (98.5% of extent)",
    zoomRange: "z11.5 – z18",
    note: "Revenue village boundaries from KGIS (excludes ~1.5% southern fringe in Tamil Nadu). Loaded on demand; reference & navigation overlay only.",
  },
  {
    key: "talukBoundaries",
    kind: "context",
    label: "Taluks (Sub-Districts)",
    group: "administrative",
    epistemicClass: "Administrative",
    source: "KGIS / KSRSAC (Govt. of Karnataka)",
    referenceYear: "KGIS official taluk layer",
    nativeResolution: "12 Karnataka taluks (98.5% of extent)",
    zoomRange: "z8.5 – z18",
    note: "Sub-district taluk boundaries spanning Bengaluru Urban, Rural, Ramanagara, and Kolar. Reference & navigation overlay only.",
  },
  {
    key: "h3Grid",
    kind: "context",
    label: "H3 Grid (r8 Wireframe)",
    group: "administrative",
    epistemicClass: "Administrative",
    source: "Canonical Bengaluru H3 r8 Analytical Grid",
    referenceYear: "Static join grid",
    nativeResolution: "4,752 cells (~0.74 km² each)",
    zoomRange: "z10.5 – z18",
    note: "Analytical hexagon join grid wireframe; H3 is a common spatial join grid and does not increase native dataset resolution.",
  },
];

export const GIS_FUTURE_LAYERS: readonly GisFutureLayerSpec[] = [
  {
    key: "historical_heat_patterns",
    kind: "future",
    label: "Historical Heat Patterns (Day/Night)",
    group: "climate",
    epistemicClass: "Measured Remote Sensing",
    source: "VIIRS VNP21A1D/N (Planned Stage 13)",
    referenceYear: "2015–2025 (planned)",
    nativeResolution: "750m native / 1 km grid (macro-scale only)",
    zoomRange: "z9 – z13",
    note: "Deferred to Stage 13 research: daytime vs. nighttime surface heat retention at explicit 1 km / corporation scale.",
    statusLabel: "Planned",
  },
  {
    key: "built_up_density_context",
    kind: "future",
    label: "Built-up Density & Land Cover (Cell Drawer)",
    group: "urban_morphology",
    epistemicClass: "Measured Remote Sensing",
    source: "ESA WorldCover 2021 + MS Buildings 2026",
    referenceYear: "2021 / 2026",
    nativeResolution: "10m / H3 r8 (inspectable in drawer)",
    zoomRange: "Drawer & Dossier",
    note: "Built-up, tree canopy, water fractions and 2D building footprint metrics are available in the Ward/Cell inspector; dedicated choropleth planned.",
    statusLabel: "In Drawer",
  },
];

export function getAnalyticalLayerSpec(
  key: UrbanH3LayerKey,
): GisAnalyticalLayerSpec {
  return (
    GIS_ANALYTICAL_LAYERS.find((item) => item.key === key) ??
    GIS_ANALYTICAL_LAYERS[0]
  );
}

export function isLayerCompatibleWithGeography(
  layer: UrbanH3LayerKey,
  geographyMode: "h3" | "wards",
): boolean {
  const spec = getAnalyticalLayerSpec(layer);
  return geographyMode === "wards" ? spec.wardSupported : spec.h3Supported;
}

/**
 * Decoupled primary analytical layer selection (Stage 12.3):
 * Changing the analytical layer NEVER silently switches the user's geography mode.
 * Returns whether the selected layer is compatible with the active geography so
 * the UI can show an explicit user-initiated switch prompt when incompatible
 * (e.g., Adaptation Priority Index in Metropolitan H3 View).
 */
export function selectPrimaryAnalyticalLayer(
  nextLayer: UrbanH3LayerKey,
  currentGeographyMode: "h3" | "wards",
): {
  activeLayer: UrbanH3LayerKey;
  geographyMode: "h3" | "wards";
  compatible: boolean;
} {
  return {
    activeLayer: nextLayer,
    geographyMode: currentGeographyMode,
    compatible: isLayerCompatibleWithGeography(nextLayer, currentGeographyMode),
  };
}
