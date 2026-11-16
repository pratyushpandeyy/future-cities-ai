from functools import lru_cache
from typing import Any

from app.models.schemas import RegionBoundaryResponse, UrbanGridCell, UrbanGridResponse
from app.services.boundaries import (
    extract_boundary_name,
    extract_polygon_ring,
    infer_boundary_climate_region,
    load_boundary_geojson,
)
from app.services.simulation import resolve_location

try:
    import h3  # type: ignore
except ImportError:  # pragma: no cover - exercised when dependency is not installed locally.
    h3 = None


BENGALURU_ALIASES = {
    "bangalore",
    "bengaluru",
    "bengaluru urban",
    "bangalore urban",
    "whitefield",
    "koramangala",
    "indiranagar",
    "jayanagar",
    "hebbal",
    "electronic city",
    "hsr layout",
    "malleswaram",
    "bellandur",
    "yelahanka",
}

DEFAULT_BENGALURU_H3_RESOLUTION = 8
MIN_H3_RESOLUTION = 6
MAX_H3_RESOLUTION = 10


def get_urban_grid(location: str, resolution: int | None = None) -> UrbanGridResponse:
    """Return the high-resolution pilot grid for supported urban regions.

    v1 is deliberately scoped to Bengaluru. Other locations continue through the
    global boundary/scenario systems and receive a graceful disabled response.
    """

    normalized_location = normalize_location(location)

    if not is_bengaluru_pilot_location(normalized_location):
        return UrbanGridResponse(
            location=location,
            supported=False,
            cell_count=0,
            cells=[],
            generation_mode="unsupported_city_global_mode",
            message=(
                "High-resolution urban grid mode is currently enabled only for "
                "the Bengaluru pilot. Global search and scenario scoring still apply."
            ),
        )

    requested_resolution = normalize_resolution(resolution)
    return cached_bengaluru_grid(requested_resolution)


@lru_cache(maxsize=8)
def cached_bengaluru_grid(resolution: int) -> UrbanGridResponse:
    boundary = resolve_bengaluru_boundary()
    boundary_ring = sanitize_ring(boundary.polygon)

    if not boundary_ring:
        return UrbanGridResponse(
            location="Bengaluru",
            supported=True,
            parent_city="Bengaluru",
            boundary_id=boundary.db_boundary_id,
            boundary_name=boundary.boundary_name,
            boundary_source=boundary.boundary_source,
            resolution=resolution,
            cell_count=0,
            cells=[],
            generation_mode="boundary_unavailable",
            cache_key=f"bengaluru:{resolution}:empty",
            message="Bengaluru boundary could not be resolved for urban grid generation.",
        )

    raw_cells = (
        build_h3_cells(boundary_ring, resolution)
        if h3 is not None
        else build_deterministic_fallback_cells(boundary_ring, resolution)
    )
    filtered_cells = [
        cell.model_copy(update={"boundary_id": boundary.db_boundary_id})
        for cell in raw_cells
        if point_in_polygon(
            longitude=cell.centroid_longitude,
            latitude=cell.centroid_latitude,
            polygon=boundary_ring,
        )
    ]

    return UrbanGridResponse(
        location="Bengaluru",
        supported=True,
        parent_city="Bengaluru",
        boundary_id=boundary.db_boundary_id,
        boundary_name=boundary.boundary_name,
        boundary_source=boundary.boundary_source,
        resolution=resolution,
        cell_count=len(filtered_cells),
        cells=filtered_cells,
        generation_mode="h3_polyfill" if h3 is not None else "deterministic_fallback_grid",
        cache_key=f"bengaluru:{boundary.db_boundary_id or boundary.boundary_name}:{resolution}",
        message=(
            "Bengaluru high-resolution pilot grid generated from the resolved "
            "administrative boundary."
        ),
    )


def build_h3_cells(
    boundary_ring: list[list[float]],
    resolution: int,
) -> list[UrbanGridCell]:
    h3_cell_ids = h3_polygon_to_cells(boundary_ring, resolution)
    cells = []

    for h3_cell_id in sorted(h3_cell_ids):
        latitude, longitude = h3_cell_centroid(h3_cell_id)
        polygon = h3_cell_polygon(h3_cell_id)

        cells.append(
            UrbanGridCell(
                h3_cell_id=h3_cell_id,
                centroid_latitude=round(latitude, 6),
                centroid_longitude=round(longitude, 6),
                polygon=polygon,
                parent_city="Bengaluru",
                boundary_id=None,
                resolution=resolution,
            ),
        )

    return cells


def resolve_bengaluru_boundary() -> RegionBoundaryResponse:
    """Resolve the pilot boundary through the existing local boundary helpers.

    The global boundary service still supports DB/local/online/simulated fallback,
    but it can be slow against a large unindexed local PostGIS table. For this
    pilot endpoint we use the known Bengaluru Urban seed boundary directly and
    keep the response shape compatible with normal region-boundary responses.
    """

    boundary_file = "bangalore_urban.geojson"
    geojson = load_boundary_geojson(boundary_file)
    polygon = extract_polygon_ring(geojson)

    return RegionBoundaryResponse(
        location=resolve_location("Bengaluru"),
        boundary_source="real_geojson",
        boundary_name=extract_boundary_name(geojson) or "Bengaluru Urban",
        boundary_match_reason="high-resolution pilot local GeoJSON boundary",
        climate_region_type=infer_boundary_climate_region(boundary_file),
        db_boundary_id=None,
        polygon=polygon,
        geojson=geojson,
    )


def h3_polygon_to_cells(boundary_ring: list[list[float]], resolution: int) -> list[str]:
    open_ring = boundary_ring[:-1] if boundary_ring[0] == boundary_ring[-1] else boundary_ring
    lat_lng_ring = [(latitude, longitude) for longitude, latitude in open_ring]

    if hasattr(h3, "LatLngPoly") and hasattr(h3, "polygon_to_cells"):
        polygon = h3.LatLngPoly(lat_lng_ring)
        return [str(cell) for cell in h3.polygon_to_cells(polygon, resolution)]

    if hasattr(h3, "h3shape_to_cells") and hasattr(h3, "LatLngPoly"):
        polygon = h3.LatLngPoly(lat_lng_ring)
        return [str(cell) for cell in h3.h3shape_to_cells(polygon, resolution)]

    if hasattr(h3, "polyfill"):
        geojson_polygon = {"type": "Polygon", "coordinates": [boundary_ring]}
        return [
            str(cell)
            for cell in h3.polyfill(geojson_polygon, resolution, geo_json_conformant=True)
        ]

    return []


def h3_cell_centroid(h3_cell_id: str) -> tuple[float, float]:
    if hasattr(h3, "cell_to_latlng"):
        latitude, longitude = h3.cell_to_latlng(h3_cell_id)
        return float(latitude), float(longitude)

    latitude, longitude = h3.h3_to_geo(h3_cell_id)
    return float(latitude), float(longitude)


def h3_cell_polygon(h3_cell_id: str) -> list[list[float]]:
    if hasattr(h3, "cell_to_boundary"):
        boundary = h3.cell_to_boundary(h3_cell_id)
        polygon = [[round(longitude, 6), round(latitude, 6)] for latitude, longitude in boundary]
    else:
        boundary = h3.h3_to_geo_boundary(h3_cell_id, geo_json=True)
        polygon = [[round(longitude, 6), round(latitude, 6)] for longitude, latitude in boundary]

    if polygon and polygon[0] != polygon[-1]:
        polygon.append(polygon[0])

    return polygon


def build_deterministic_fallback_cells(
    boundary_ring: list[list[float]],
    resolution: int,
) -> list[UrbanGridCell]:
    west, south, east, north = polygon_bbox(boundary_ring)
    grid_size = {6: 14, 7: 22, 8: 34, 9: 48, 10: 64}.get(resolution, 34)
    longitude_step = (east - west) / grid_size
    latitude_step = (north - south) / grid_size
    cells = []

    for row in range(grid_size):
        for column in range(grid_size):
            cell_west = west + (column * longitude_step)
            cell_east = cell_west + longitude_step
            cell_south = south + (row * latitude_step)
            cell_north = cell_south + latitude_step
            centroid_latitude = (cell_south + cell_north) / 2
            centroid_longitude = (cell_west + cell_east) / 2

            if not point_in_polygon(
                longitude=centroid_longitude,
                latitude=centroid_latitude,
                polygon=boundary_ring,
            ):
                continue

            cells.append(
                UrbanGridCell(
                    h3_cell_id=f"h3-fallback-r{resolution}-{row:03d}-{column:03d}",
                    centroid_latitude=round(centroid_latitude, 6),
                    centroid_longitude=round(centroid_longitude, 6),
                    polygon=[
                        [round(cell_west, 6), round(cell_north, 6)],
                        [round(cell_east, 6), round(cell_north, 6)],
                        [round(cell_east, 6), round(cell_south, 6)],
                        [round(cell_west, 6), round(cell_south, 6)],
                        [round(cell_west, 6), round(cell_north, 6)],
                    ],
                    parent_city="Bengaluru",
                    resolution=resolution,
                ),
            )

    return cells


def is_bengaluru_pilot_location(normalized_location: str) -> bool:
    return any(alias in normalized_location for alias in BENGALURU_ALIASES)


def normalize_location(location: str) -> str:
    return " ".join(location.strip().lower().replace(",", " ").split())


def normalize_resolution(resolution: int | None) -> int:
    if resolution is None:
        return DEFAULT_BENGALURU_H3_RESOLUTION

    return max(MIN_H3_RESOLUTION, min(MAX_H3_RESOLUTION, int(resolution)))


def sanitize_ring(polygon: list[list[float]]) -> list[list[float]]:
    ring = [
        [float(point[0]), float(point[1])]
        for point in polygon
        if isinstance(point, list | tuple) and len(point) >= 2
    ]

    if ring and ring[0] != ring[-1]:
        ring.append(ring[0])

    return ring


def polygon_bbox(polygon: list[list[float]]) -> tuple[float, float, float, float]:
    longitudes = [point[0] for point in polygon]
    latitudes = [point[1] for point in polygon]
    return min(longitudes), min(latitudes), max(longitudes), max(latitudes)


def point_in_polygon(
    *,
    longitude: float,
    latitude: float,
    polygon: list[list[float]],
) -> bool:
    inside = False
    point_count = len(polygon)

    if point_count < 4:
        return False

    previous_longitude, previous_latitude = polygon[-1]

    for current_longitude, current_latitude in polygon:
        intersects = (current_latitude > latitude) != (previous_latitude > latitude)

        if intersects:
            slope_longitude = (
                (previous_longitude - current_longitude)
                * (latitude - current_latitude)
                / ((previous_latitude - current_latitude) or 1e-12)
                + current_longitude
            )

            if longitude < slope_longitude:
                inside = not inside

        previous_longitude, previous_latitude = current_longitude, current_latitude

    return inside


def urban_grid_cache_info() -> dict[str, Any]:
    cache_info = cached_bengaluru_grid.cache_info()
    return {
        "hits": cache_info.hits,
        "misses": cache_info.misses,
        "maxsize": cache_info.maxsize,
        "currsize": cache_info.currsize,
    }
