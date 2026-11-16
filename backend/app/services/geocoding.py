import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from app.models.schemas import LocationResult

try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None

if load_dotenv:
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")

MAPBOX_GEOCODING_TOKEN = os.getenv("MAPBOX_GEOCODING_TOKEN") or os.getenv(
    "MAPBOX_ACCESS_TOKEN",
)
NOMINATIM_USER_AGENT = os.getenv(
    "NOMINATIM_USER_AGENT",
    "future-cities-ai-dev/0.1",
)

LOCALITY_SEEDS = {
    "bengaluru": {
        "location_name": "Bengaluru",
        "region": "Karnataka",
        "latitude": 12.9716,
        "longitude": 77.5946,
        "locality": "Bengaluru",
        "district": "Bengaluru Urban",
        "city": "Bengaluru",
        "country": "India",
        "place_type": "city",
    },
    "bangalore": {
        "location_name": "Bangalore",
        "region": "Karnataka",
        "latitude": 12.9716,
        "longitude": 77.5946,
        "locality": "Bangalore",
        "district": "Bengaluru Urban",
        "city": "Bengaluru",
        "country": "India",
        "place_type": "city",
    },
    "whitefield": {
        "location_name": "Whitefield",
        "region": "Karnataka",
        "latitude": 12.9698,
        "longitude": 77.7499,
        "locality": "Whitefield",
        "district": "Bengaluru Urban",
        "city": "Bengaluru",
        "country": "India",
        "place_type": "neighborhood",
    },
    "koramangala": {
        "location_name": "Koramangala",
        "region": "Karnataka",
        "latitude": 12.9352,
        "longitude": 77.6245,
        "locality": "Koramangala",
        "district": "Bengaluru Urban",
        "city": "Bengaluru",
        "country": "India",
        "place_type": "neighborhood",
    },
    "indiranagar": {
        "location_name": "Indiranagar",
        "region": "Karnataka",
        "latitude": 12.9784,
        "longitude": 77.6408,
        "locality": "Indiranagar",
        "district": "Bengaluru Urban",
        "city": "Bengaluru",
        "country": "India",
        "place_type": "neighborhood",
    },
    "jayanagar": {
        "location_name": "Jayanagar",
        "region": "Karnataka",
        "latitude": 12.9308,
        "longitude": 77.5838,
        "locality": "Jayanagar",
        "district": "Bengaluru Urban",
        "city": "Bengaluru",
        "country": "India",
        "place_type": "neighborhood",
    },
    "hebbal": {
        "location_name": "Hebbal",
        "region": "Karnataka",
        "latitude": 13.0358,
        "longitude": 77.5970,
        "locality": "Hebbal",
        "district": "Bengaluru Urban",
        "city": "Bengaluru",
        "country": "India",
        "place_type": "neighborhood",
    },
    "electronic city": {
        "location_name": "Electronic City",
        "region": "Karnataka",
        "latitude": 12.8452,
        "longitude": 77.6602,
        "locality": "Electronic City",
        "district": "Bengaluru Urban",
        "city": "Bengaluru",
        "country": "India",
        "place_type": "neighborhood",
    },
    "hsr layout": {
        "location_name": "HSR Layout",
        "region": "Karnataka",
        "latitude": 12.9121,
        "longitude": 77.6446,
        "locality": "HSR Layout",
        "district": "Bengaluru Urban",
        "city": "Bengaluru",
        "country": "India",
        "place_type": "neighborhood",
    },
    "malleswaram": {
        "location_name": "Malleswaram",
        "region": "Karnataka",
        "latitude": 13.0031,
        "longitude": 77.5643,
        "locality": "Malleswaram",
        "district": "Bengaluru Urban",
        "city": "Bengaluru",
        "country": "India",
        "place_type": "neighborhood",
    },
    "bellandur": {
        "location_name": "Bellandur",
        "region": "Karnataka",
        "latitude": 12.9304,
        "longitude": 77.6784,
        "locality": "Bellandur",
        "district": "Bengaluru Urban",
        "city": "Bengaluru",
        "country": "India",
        "place_type": "neighborhood",
    },
    "yelahanka": {
        "location_name": "Yelahanka",
        "region": "Karnataka",
        "latitude": 13.1007,
        "longitude": 77.5963,
        "locality": "Yelahanka",
        "district": "Bengaluru Urban",
        "city": "Bengaluru",
        "country": "India",
        "place_type": "neighborhood",
    },
    "bandra": {
        "location_name": "Bandra",
        "region": "Maharashtra",
        "latitude": 19.0596,
        "longitude": 72.8295,
        "locality": "Bandra",
        "district": "Mumbai Suburban",
        "city": "Mumbai",
        "country": "India",
        "place_type": "neighborhood",
    },
    "kadikoy": {
        "location_name": "Kadikoy",
        "region": "Istanbul",
        "latitude": 40.9919,
        "longitude": 29.0252,
        "locality": "Kadikoy",
        "district": "Istanbul",
        "city": "Istanbul",
        "country": "Turkey",
        "place_type": "neighborhood",
    },
    "chelsea": {
        "location_name": "Chelsea",
        "region": "Greater London",
        "latitude": 51.4875,
        "longitude": -0.1687,
        "locality": "Chelsea",
        "district": "Greater London",
        "city": "London",
        "country": "United Kingdom",
        "place_type": "neighborhood",
    },
    "brooklyn": {
        "location_name": "Brooklyn",
        "region": "New York",
        "latitude": 40.6782,
        "longitude": -73.9442,
        "locality": "Brooklyn",
        "district": "Kings County",
        "city": "New York",
        "country": "United States",
        "place_type": "borough",
    },
}


def geocode_location(query: str, parent_location: str | None = None) -> LocationResult | None:
    cleaned_query = build_geocoder_query(query, parent_location)

    if not cleaned_query:
        return None

    seeded_result = geocode_seeded_locality(cleaned_query)

    if seeded_result:
        return seeded_result

    if MAPBOX_GEOCODING_TOKEN:
        mapbox_result = geocode_with_mapbox(cleaned_query)

        if mapbox_result:
            return mapbox_result

    return geocode_with_nominatim(cleaned_query)


def geocode_location_suggestions(
    query: str,
    parent_location: str | None = None,
    limit: int = 6,
) -> list[LocationResult]:
    cleaned_query = build_geocoder_query(query, parent_location)

    if len(cleaned_query) < 2:
        return []

    seeded_results = geocode_seeded_suggestions(cleaned_query)
    if seeded_results:
        return dedupe_location_results(seeded_results)[:limit]

    if MAPBOX_GEOCODING_TOKEN:
        mapbox_results = geocode_with_mapbox_many(cleaned_query, limit=limit)

        if mapbox_results:
            return dedupe_location_results(seeded_results + mapbox_results)[:limit]

    return dedupe_location_results(
        seeded_results + geocode_with_nominatim_many(cleaned_query, limit=limit),
    )[:limit]


def build_geocoder_query(query: str, parent_location: str | None = None) -> str:
    cleaned_query = query.strip()
    cleaned_parent = (parent_location or "").strip()

    if not cleaned_query:
        return cleaned_parent

    if not cleaned_parent:
        return cleaned_query

    if cleaned_parent.lower() in cleaned_query.lower():
        return cleaned_query

    return f"{cleaned_query}, {cleaned_parent}"


def geocode_seeded_locality(query: str) -> LocationResult | None:
    normalized = query.lower()

    for key, seed in LOCALITY_SEEDS.items():
        if key in normalized:
            return location_result_from_seed(key, seed)

    return None


def geocode_seeded_suggestions(query: str) -> list[LocationResult]:
    normalized = query.lower()

    return [
        location_result_from_seed(key, seed)
        for key, seed in LOCALITY_SEEDS.items()
        if normalized in key or key in normalized
    ]


def location_result_from_seed(
    key: str,
    seed: dict[str, object],
) -> LocationResult:
    hierarchy_label = build_hierarchy_label(
        [
            str(seed.get("locality") or ""),
            str(seed.get("district") or ""),
            str(seed.get("city") or ""),
            str(seed.get("region") or ""),
            str(seed.get("country") or ""),
        ],
    )

    return LocationResult(
        location_name=str(seed["location_name"]),
        region=str(seed["region"]),
        climate_zone="Seeded locality climate cell",
        latitude=float(seed["latitude"]),
        longitude=float(seed["longitude"]),
        locality=seed.get("locality"),
        district=seed.get("district"),
        city=seed.get("city"),
        country=seed.get("country"),
        hierarchy_label=hierarchy_label,
        place_type=str(seed.get("place_type") or "locality"),
        geocoder_provider="seeded_locality",
        geocoder_metadata={"seed_key": key, "source": "mvp_locality_catalog"},
        known=True,
        extrapolated=False,
        location_id=f"seed-{key}",
    )


def geocode_with_mapbox(query: str) -> LocationResult | None:
    results = geocode_with_mapbox_many(query, limit=1)

    return results[0] if results else None


def geocode_with_mapbox_many(query: str, limit: int = 6) -> list[LocationResult]:
    encoded_query = quote(query)
    params = urlencode(
        {
            "access_token": MAPBOX_GEOCODING_TOKEN,
            "limit": max(1, min(limit, 10)),
            "types": "country,region,district,place,locality,neighborhood",
        },
    )
    url = (
        "https://api.mapbox.com/geocoding/v5/mapbox.places/"
        f"{encoded_query}.json?{params}"
    )
    payload = fetch_json(url)

    if not payload:
        return []

    features = payload.get("features") or []

    if not features:
        return []

    results = []

    for feature in features:
        location = location_result_from_mapbox_feature(feature, query)

        if location and is_suggestable_location(location):
            results.append(location)

    return results


def location_result_from_mapbox_feature(
    feature: dict,
    query: str,
) -> LocationResult | None:
    center = feature.get("center") or []

    if len(center) < 2:
        return None

    context = feature.get("context") or []
    properties = feature.get("properties") or {}
    place_type = get_primary_place_type(feature.get("place_type"))
    locality = feature.get("text") if place_type in {"locality", "neighborhood"} else None
    district = (
        extract_context_text(context, "district")
        or (feature.get("text") if place_type == "district" else None)
    )
    city = (
        extract_context_text(context, "place")
        or (feature.get("text") if place_type == "place" else None)
    )
    region = (
        extract_context_text(context, "region")
        or district
        or city
        or feature.get("place_name")
        or "Mapped region unavailable"
    )
    country = extract_context_text(context, "country")
    hierarchy_label = build_hierarchy_label(
        [locality, district, city, region, country],
    )

    return LocationResult(
        location_name=feature.get("text") or query,
        region=region,
        climate_zone="Geocoded regional climate cell",
        latitude=float(center[1]),
        longitude=float(center[0]),
        locality=locality,
        district=district,
        city=city,
        country=country,
        hierarchy_label=hierarchy_label,
        place_type=place_type,
        geocoder_provider="mapbox",
        geocoder_metadata={
            "mapbox_id": feature.get("id"),
            "place_name": feature.get("place_name"),
            "accuracy": properties.get("accuracy"),
            "relevance": feature.get("relevance"),
            "place_types": feature.get("place_type") or [],
        },
        bbox=feature.get("bbox"),
        known=True,
        extrapolated=False,
        location_id=feature.get("id") or slugify(query),
    )


def geocode_with_nominatim(query: str) -> LocationResult | None:
    results = geocode_with_nominatim_many(query, limit=1)

    return results[0] if results else None


def geocode_with_nominatim_many(query: str, limit: int = 6) -> list[LocationResult]:
    params = urlencode(
        {
            "q": query,
            "format": "jsonv2",
            "addressdetails": 1,
            "limit": max(1, min(limit, 10)),
        },
    )
    url = f"https://nominatim.openstreetmap.org/search?{params}"
    payload = fetch_json(url, user_agent=NOMINATIM_USER_AGENT)

    if not payload:
        return []

    results = []

    for result in payload:
        location = location_result_from_nominatim_result(result, query)

        if location and is_suggestable_location(location):
            results.append(location)

    return results


def location_result_from_nominatim_result(
    result: dict,
    query: str,
) -> LocationResult | None:
    address = result.get("address") or {}
    place_type = detect_nominatim_place_type(result, address)
    locality = first_present(
        address,
        [
            "neighbourhood",
            "suburb",
            "quarter",
            "city_district",
            "borough",
            "residential",
        ],
    )
    district = first_present(address, ["county", "state_district", "district"])
    city = first_present(
        address,
        ["city", "town", "village", "municipality", "hamlet"],
    )
    region = (
        address.get("state")
        or address.get("region")
        or district
        or city
        or result.get("display_name")
        or "Mapped region unavailable"
    )
    country = address.get("country")
    location_name = (
        locality
        or city
        or result.get("name")
        or query
    )
    hierarchy_label = build_hierarchy_label(
        [locality, district, city, region, country],
    )

    if "lat" not in result or "lon" not in result:
        return None

    return LocationResult(
        location_name=location_name,
        region=region,
        climate_zone="Geocoded regional climate cell",
        latitude=float(result["lat"]),
        longitude=float(result["lon"]),
        locality=locality,
        district=district,
        city=city,
        country=country,
        hierarchy_label=hierarchy_label,
        place_type=place_type,
        geocoder_provider="nominatim",
        geocoder_metadata={
            "osm_id": result.get("osm_id"),
            "osm_type": result.get("osm_type"),
            "class": result.get("class"),
            "type": result.get("type"),
            "importance": result.get("importance"),
            "display_name": result.get("display_name"),
        },
        bbox=parse_nominatim_bounding_box(result.get("boundingbox")),
        known=True,
        extrapolated=False,
        location_id=f"osm-{result.get('osm_type', 'place')}-{result.get('osm_id', slugify(query))}",
    )


def fetch_json(url: str, user_agent: str | None = None) -> object | None:
    headers = {}

    if user_agent:
        headers["User-Agent"] = user_agent

    try:
        request = Request(url, headers=headers)

        with urlopen(request, timeout=4) as response:
            return json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, ValueError, OSError):
        return None


def extract_context_text(context: list[dict], context_type: str) -> str | None:
    for item in context:
        item_id = item.get("id", "")

        if item_id.startswith(context_type):
            return item.get("text")

    return None


def get_primary_place_type(place_types: list[str] | None) -> str | None:
    if not place_types:
        return None

    return place_types[0]


def first_present(address: dict, keys: list[str]) -> str | None:
    for key in keys:
        value = address.get(key)

        if value:
            return value

    return None


def build_hierarchy_label(parts: list[str | None]) -> str | None:
    unique_parts = []

    for part in parts:
        if part and part not in unique_parts:
            unique_parts.append(part)

    if not unique_parts:
        return None

    return " / ".join(unique_parts)


def dedupe_location_results(results: list[LocationResult]) -> list[LocationResult]:
    deduped = []
    seen = set()

    for result in results:
        key = (
            result.location_name.lower(),
            result.region.lower(),
            round(result.latitude, 4),
            round(result.longitude, 4),
        )

        if key in seen:
            continue

        seen.add(key)
        deduped.append(result)

    return deduped


def is_suggestable_location(location: LocationResult) -> bool:
    place_type = (location.place_type or "").lower()

    if place_type in {
        "neighborhood",
        "locality",
        "suburb",
        "quarter",
        "district",
        "borough",
        "county",
        "place",
        "city",
        "town",
        "village",
        "municipality",
        "region",
        "state",
        "province",
        "country",
    }:
        return True

    return False


def detect_nominatim_place_type(result: dict, address: dict) -> str:
    if first_present(address, ["neighbourhood", "suburb", "quarter", "city_district"]):
        return "neighborhood"

    if first_present(address, ["borough", "county", "state_district", "district"]):
        return "district"

    if first_present(address, ["city", "town", "village", "municipality"]):
        return "place"

    return str(result.get("type") or result.get("class") or "location")


def parse_nominatim_bounding_box(value: list[str] | None) -> list[float] | None:
    if not value or len(value) != 4:
        return None

    south, north, west, east = value

    return [float(west), float(south), float(east), float(north)]


def slugify(value: str) -> str:
    return value.strip().lower().replace(" ", "-")
