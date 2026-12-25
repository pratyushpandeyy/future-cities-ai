import { fetchBackendJson, type ApiRequestOptions } from "./config";

export type BengaluruSearchResultType =
  | "ward"
  | "locality"
  | "street"
  | "landmark"
  | "geocoded";

export interface BengaluruSearchResult {
  id: string;
  name: string;
  subtitle: string;
  latitude: number;
  longitude: number;
  resultType: BengaluruSearchResultType;
  wardUid?: string | null;
  corporation?: string | null;
  provider: "gba_wards" | "backend_geocoder" | "mapbox_geocoding" | "quick_suggestion";
  zoom: number;
}

interface BackendLocationResult {
  location_name: string;
  region?: string | null;
  latitude: number;
  longitude: number;
  locality?: string | null;
  district?: string | null;
  city?: string | null;
  country?: string | null;
  hierarchy_label?: string | null;
  place_type?: string | null;
  geocoder_provider?: string | null;
}

interface BackendWardsListResponse {
  wards: Array<{
    gba_ward_uid: string;
    ward_name: string;
    corporation: string;
    assembly_constituency?: string | null;
    centroid_latitude: number;
    centroid_longitude: number;
  }>;
}

// Strict Bengaluru metropolitan bounding box [minLon, minLat, maxLon, maxLat]
export const BENGALURU_SEARCH_BBOX: readonly [number, number, number, number] = [
  77.32, 12.72, 77.88, 13.25,
];

export function isWithinBengaluruBounds(lat: number, lon: number): boolean {
  const [minLon, minLat, maxLon, maxLat] = BENGALURU_SEARCH_BBOX;
  return (
    Number.isFinite(lat) &&
    Number.isFinite(lon) &&
    lon >= minLon &&
    lon <= maxLon &&
    lat >= minLat &&
    lat <= maxLat
  );
}

function classifyPlaceType(
  rawType: string | null | undefined,
): BengaluruSearchResultType {
  const t = (rawType ?? "").toLowerCase();
  if (t.includes("ward")) return "ward";
  if (t.includes("street") || t.includes("address") || t.includes("road")) {
    return "street";
  }
  if (t.includes("poi") || t.includes("landmark") || t.includes("park")) {
    return "landmark";
  }
  if (
    t.includes("neighborhood") ||
    t.includes("neighbourhood") ||
    t.includes("locality") ||
    t.includes("suburb") ||
    t.includes("place") ||
    t.includes("district")
  ) {
    return "locality";
  }
  return "geocoded";
}

const GENERIC_BENGALURU_TOKENS = new Set([
  "bengaluru",
  "bangalore",
  "karnataka",
  "india",
  "road",
  "rd",
  "street",
  "st",
  "nagar",
  "nagara",
  "layout",
  "main",
  "cross",
  "stage",
  "phase",
  "sector",
  "ward",
  "area",
  "circle",
  "gate",
]);

function normalizeAliasQuery(q: string): string {
  const lower = q.trim().toLowerCase();
  if (lower === "mg road" || lower === "m.g. road" || lower === "m g road") {
    return "Mahatma Gandhi Road";
  }
  if (lower.includes("shantala")) {
    return q.replace(/shantala/gi, "Shanthala");
  }
  return q;
}

function matchesSignificantQueryToken(
  rawQuery: string,
  candidateText: string,
): boolean {
  const normCandidate = candidateText.toLowerCase().replace(/[^a-z0-9\s]/g, " ");
  const expanded = normalizeAliasQuery(rawQuery)
    .toLowerCase()
    .replace(/[^a-z0-9\s]/g, " ");
  const rawTokens = expanded
    .split(/\s+/)
    .filter((t) => t.length >= 2);
  const significant = rawTokens.filter(
    (t) => t.length >= 3 && !GENERIC_BENGALURU_TOKENS.has(t),
  );
  const tokensToCheck = significant.length > 0 ? significant : rawTokens;
  if (tokensToCheck.length === 0) return false;
  return tokensToCheck.some((tok) => normCandidate.includes(tok));
}
function zoomForResultType(t: BengaluruSearchResultType): number {
  switch (t) {
    case "street":
    case "landmark":
      return 14.8;
    case "ward":
      return 13.6;
    case "locality":
      return 13.5;
    default:
      return 13.2;
  }
}

/**
 * Search arbitrary Bengaluru localities, official GBA wards, streets, and landmarks.
 * Combines:
 * 1. Official 369 GBA wards (`/api/urban-wards?search=...`)
 * 2. Existing backend geocoding (`/api/search/suggestions?query=...&parent_location=Bengaluru`)
 * 3. Mapbox Geocoding v5 bounded to Bengaluru bbox when NEXT_PUBLIC_MAPBOX_TOKEN is present
 *
 * Never falls back to a default location (such as Shantala Nagar) on empty results.
 */
export async function searchBengaluruLocations(
  rawQuery: string,
  options?: ApiRequestOptions & { mapboxToken?: string },
): Promise<BengaluruSearchResult[]> {
  const q = rawQuery.trim();
  if (q.length < 2) {
    return [];
  }
  const effectiveQuery = normalizeAliasQuery(q);

  const results: BengaluruSearchResult[] = [];
  const seenKeys = new Set<string>();

  const pushUnique = (item: BengaluruSearchResult) => {
    if (!isWithinBengaluruBounds(item.latitude, item.longitude)) {
      return;
    }
    const dedupKey = `${item.name.trim().toLowerCase()}|${item.latitude.toFixed(3)}|${item.longitude.toFixed(3)}`;
    if (seenKeys.has(dedupKey)) return;
    seenKeys.add(dedupKey);
    results.push(item);
  };

  // 1. Official 369 GBA Wards (fast local backend lookup)
  const wardsPromise = fetchBackendJson<BackendWardsListResponse>(
    `/api/urban-wards?search=${encodeURIComponent(effectiveQuery)}`,
    { method: "GET" },
    { cacheTtlMs: 5 * 60 * 1000, timeoutMs: 8000, ...options },
  ).catch(() => null);

  // 2. Existing backend geocoder (Mapbox/Nominatim + seeds)
  const backendGeoPromise = fetchBackendJson<BackendLocationResult[]>(
    `/api/search/suggestions?query=${encodeURIComponent(effectiveQuery)}&parent_location=Bengaluru&limit=6`,
    { method: "GET" },
    { cacheTtlMs: 5 * 60 * 1000, timeoutMs: 8000, ...options },
  ).catch(() => null);

  // 3. Mapbox Geocoding v5 bounded strictly to Bengaluru bbox (covers arbitrary localities/roads/POIs)
  const token =
    options?.mapboxToken ?? process.env.NEXT_PUBLIC_MAPBOX_TOKEN ?? "";
  const mapboxPromise = token
    ? (async () => {
        try {
          const fetchImpl = options?.fetchImpl ?? fetch;
          const bbox = BENGALURU_SEARCH_BBOX.join(",");
          const url =
            `https://api.mapbox.com/geocoding/v5/mapbox.places/${encodeURIComponent(
              `${effectiveQuery}, Bengaluru`,
            )}.json` +
            `?access_token=${encodeURIComponent(token)}` +
            `&country=IN&bbox=${bbox}&proximity=77.5946,12.9716&limit=6` +
            `&types=locality,neighborhood,place,address,poi`;
          const res = await fetchImpl(url, {
            method: "GET",
            signal: options?.signal,
          });
          if (!res.ok) return null;
          return (await res.json()) as {
            features?: Array<{
              id: string;
              text: string;
              place_name: string;
              relevance?: number;
              place_type?: string[];
              center?: [number, number];
            }>;
          };
        } catch {
          return null;
        }
      })()
    : Promise.resolve(null);

  const [wardsResp, backendGeoResp, mapboxResp] = await Promise.all([
    wardsPromise,
    backendGeoPromise,
    mapboxPromise,
  ]);

  // Prioritize official GBA ward matches
  if (wardsResp?.wards) {
    for (const w of wardsResp.wards.slice(0, 6)) {
      pushUnique({
        id: `ward:${w.gba_ward_uid}`,
        name: w.ward_name,
        subtitle: `GBA Ward · ${w.corporation} Corporation`,
        latitude: w.centroid_latitude,
        longitude: w.centroid_longitude,
        resultType: "ward",
        wardUid: w.gba_ward_uid,
        corporation: w.corporation,
        provider: "gba_wards",
        zoom: zoomForResultType("ward"),
      });
    }
  }

  // Add Mapbox Geocoding results (strict relevance & query-token filter prevents gibberish matches)
  if (mapboxResp?.features) {
    for (const feat of mapboxResp.features) {
      if (!feat.center || feat.center.length < 2) continue;
      if (typeof feat.relevance === "number" && feat.relevance < 0.65) continue;
      if (
        !matchesSignificantQueryToken(q, `${feat.text} ${feat.place_name}`)
      ) {
        continue;
      }
      const [lon, lat] = feat.center;
      const rType = classifyPlaceType(feat.place_type?.[0]);
      if (
        feat.text.trim().toLowerCase() === "bengaluru" &&
        q.toLowerCase() !== "bengaluru" &&
        q.toLowerCase() !== "bangalore"
      ) {
        continue;
      }
      pushUnique({
        id: `mapbox:${feat.id}`,
        name: feat.text,
        subtitle: feat.place_name.replace(/,\s*India$/i, ""),
        latitude: lat,
        longitude: lon,
        resultType: rType,
        provider: "mapbox_geocoding",
        zoom: zoomForResultType(rType),
      });
    }
  }

  // Add backend geocoder suggestions (also token-checked to prevent generic city fallback)
  if (Array.isArray(backendGeoResp)) {
    for (const loc of backendGeoResp) {
      if (
        loc.location_name.trim().toLowerCase() === "bengaluru" &&
        q.toLowerCase() !== "bengaluru" &&
        q.toLowerCase() !== "bangalore"
      ) {
        continue;
      }
      if (
        !matchesSignificantQueryToken(
          q,
          `${loc.location_name} ${loc.hierarchy_label ?? ""}`,
        )
      ) {
        continue;
      }
      const rType = classifyPlaceType(loc.place_type);
      pushUnique({
        id: `backend:${loc.location_name}:${loc.latitude.toFixed(4)}:${loc.longitude.toFixed(4)}`,
        name: loc.location_name,
        subtitle: loc.hierarchy_label ?? `${loc.city ?? "Bengaluru"}, Karnataka`,
        latitude: loc.latitude,
        longitude: loc.longitude,
        resultType: rType,
        provider: "backend_geocoder",
        zoom: zoomForResultType(rType),
      });
    }
  }

  return results.slice(0, 8);
}

function pointInRing(lon: number, lat: number, ring: number[][]): boolean {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const xi = ring[i][0];
    const yi = ring[i][1];
    const xj = ring[j][0];
    const yj = ring[j][1];
    const intersect =
      yi > lat !== yj > lat &&
      lon < ((xj - xi) * (lat - yi)) / (yj - yi || 1e-12) + xi;
    if (intersect) inside = !inside;
  }
  return inside;
}

function pointInPolygonRings(lon: number, lat: number, rings: number[][][]): boolean {
  if (!rings.length || !pointInRing(lon, lat, rings[0])) return false;
  for (let i = 1; i < rings.length; i++) {
    if (pointInRing(lon, lat, rings[i])) return false; // inside hole
  }
  return true;
}

/**
 * Resolve the exact containing GBA ward UID for a geocoded (lat, lon) coordinate
 * using the verified 369-ward GeoJSON. Returns `null` if the coordinate lies outside
 * GBA municipal limits (never fabricates a ward).
 */
export function findContainingWardUid(
  lat: number,
  lon: number,
  wardsGeoJson: GeoJSON.FeatureCollection | null | undefined,
): string | null {
  if (!wardsGeoJson?.features) return null;
  for (const feat of wardsGeoJson.features) {
    const geom = feat.geometry;
    const uid = (feat.properties as Record<string, unknown> | null)?.gba_ward_uid;
    if (!geom || !uid) continue;
    if (geom.type === "Polygon") {
      if (pointInPolygonRings(lon, lat, geom.coordinates)) {
        return String(uid);
      }
    } else if (geom.type === "MultiPolygon") {
      for (const poly of geom.coordinates) {
        if (pointInPolygonRings(lon, lat, poly)) {
          return String(uid);
        }
      }
    }
  }
  return null;
}
