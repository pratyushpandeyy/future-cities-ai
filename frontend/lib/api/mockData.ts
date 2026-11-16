import type { MapCityNodeData } from "@/components/MapCityNode";

export const knownCityNodes: MapCityNodeData[] = [
  {
    name: "Bangalore",
    region: "Bengaluru Urban / Deccan Plateau",
    longitude: 77.5946,
    latitude: 12.9716,
    x: 50,
    y: 50,
    livabilityScore: 88,
    heatRisk: "Medium",
    floodRisk: "Moderate",
    greenCover: "22%",
    futureSummary:
      "Central Bengaluru balances historic canopy corridors with dense commercial activity across the ~900m Deccan plateau.",
    sportsCultureImpact:
      "Cubbon Park, Chinnaswamy precinct, and transit-linked districts benefit from shaded pedestrian corridors.",
    accent: "bg-emerald-400/20",
  },
  {
    name: "Whitefield",
    region: "Eastern IT Corridor / Mahadevapura",
    longitude: 77.7499,
    latitude: 12.9698,
    x: 78,
    y: 49,
    livabilityScore: 76,
    heatRisk: "Elevated",
    floodRisk: "Moderate",
    greenCover: "14%",
    futureSummary:
      "Rapid built-up expansion in the eastern IT corridor increases daytime heat retention and impervious runoff pressure.",
    sportsCultureImpact:
      "Tech campuses and Purple Line metro stations require cool roofs, lake buffer restoration, and shaded last-mile access.",
    accent: "bg-amber-400/20",
  },
  {
    name: "Koramangala",
    region: "Southeast Valley Corridor / K&C",
    longitude: 77.6245,
    latitude: 12.9352,
    x: 58,
    y: 62,
    livabilityScore: 82,
    heatRisk: "Medium",
    floodRisk: "Elevated",
    greenCover: "21%",
    futureSummary:
      "Mixed-use neighborhoods along the Koramangala-Challaghatta valley combine strong street connectivity with monsoon drainage sensitivity.",
    sportsCultureImpact:
      "High walkability and startup hubs benefit from blue-green stormwater upgrades and street-tree canopy retention.",
    accent: "bg-cyan-400/20",
  },
  {
    name: "Jayanagar",
    region: "Southern Canopy Core / Bengaluru",
    longitude: 77.5838,
    latitude: 12.9308,
    x: 46,
    y: 64,
    livabilityScore: 90,
    heatRisk: "Low",
    floodRisk: "Low",
    greenCover: "34%",
    futureSummary:
      "Planned avenues, mature street trees, and park access provide one of Bengaluru's strongest neighborhood thermal buffers.",
    sportsCultureImpact:
      "Walkable residential blocks and parks support resilient outdoor comfort for families and older adults.",
    accent: "bg-emerald-400/20",
  },
  {
    name: "Indiranagar",
    region: "East-Central Bengaluru",
    longitude: 77.6408,
    latitude: 12.9784,
    x: 61,
    y: 46,
    livabilityScore: 84,
    heatRisk: "Medium",
    floodRisk: "Moderate",
    greenCover: "24%",
    futureSummary:
      "Dense transit-connected blocks with moderate canopy cover; localized heat sensitivity rises along commercial avenues.",
    sportsCultureImpact:
      "Active evening dining and metro-linked foot traffic benefit from shaded sidewalks and urban cooling buffers.",
    accent: "bg-sky-300/20",
  },
  {
    name: "Hebbal",
    region: "Northern Lake Belt / Bengaluru",
    longitude: 77.597,
    latitude: 13.0358,
    x: 51,
    y: 28,
    livabilityScore: 85,
    heatRisk: "Medium",
    floodRisk: "Moderate",
    greenCover: "26%",
    futureSummary:
      "Anchored by the Hebbal-Nagavara lake chain and northern growth corridors with moderate evaporative cooling capacity.",
    sportsCultureImpact:
      "Lakefront ecology and airport corridor transit nodes require wetland buffer protection.",
    accent: "bg-cyan-400/20",
  },
  {
    name: "Electronic City",
    region: "Southern Tech Corridor / Bengaluru",
    longitude: 77.6602,
    latitude: 12.8452,
    x: 66,
    y: 84,
    livabilityScore: 77,
    heatRisk: "Elevated",
    floodRisk: "Moderate",
    greenCover: "16%",
    futureSummary:
      "High impervious campus footprint increases afternoon surface thermal sensitivity compared to central canopy wards.",
    sportsCultureImpact:
      "Commuter corridors and campus precincts benefit from cool-pavement and urban forestry interventions.",
    accent: "bg-rose-400/20",
  },
];

export const climateLayerNames = [
  "Heat Risk",
  "Flood Risk",
  "Outdoor Comfort",
  "Air Quality",
  "Green Cover",
  "Livability Stress",
  "Water Stress",
  "Culture/Sports Lens",
] as const;

export const scenarioYears = [2025, 2030, 2040, 2050];

export const predictedWarmingByYear: Record<number, number> = {
  2025: 1.4,
  2030: 1.7,
  2040: 2.1,
  2050: 2.7,
};
