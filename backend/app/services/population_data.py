from __future__ import annotations

import os
import math
from dataclasses import dataclass
from pathlib import Path

from app.models.schemas import UrbanGridCell
from app.services.environmental_data import BACKEND_ROOT


WORLDPOP_PUBLISHER = "WorldPop, University of Southampton"
WORLDPOP_DATASET = "WorldPop unconstrained individual countries 2020"
WORLDPOP_REFERENCE_YEAR = 2020
WORLDPOP_NATIVE_RESOLUTION = "approximately 100m"
WORLDPOP_SEMANTICS = "population_count_per_pixel"


@dataclass(frozen=True)
class PopulationRasterSource:
    path: Path
    provider: str
    publisher: str
    dataset: str
    reference_year: int
    native_spatial_resolution: str
    value_semantics: str


@dataclass(frozen=True)
class PopulationCellEstimate:
    h3_cell_id: str
    estimated_population: float
    population_density_per_km2: float
    cell_area_km2: float
    source: PopulationRasterSource
    aggregation_method: str
    pixel_count_used: int


def find_worldpop_bengaluru_raster() -> PopulationRasterSource | None:
    configured = os.getenv("WORLDPOP_BENGALURU_RASTER_PATH") or os.getenv(
        "URBAN_POPULATION_RASTER_PATH",
    )
    if configured:
        path = Path(configured)
        if path.is_file() and path.stat().st_size > 0:
            return worldpop_source(path)

    search_roots = [
        BACKEND_ROOT / "data" / "cache" / "population" / "worldpop" / "bengaluru",
        BACKEND_ROOT / "data" / "cache" / "population" / "worldpop" / "IND" / "2020",
        BACKEND_ROOT / "data" / "raw" / "worldpop",
    ]
    for root in search_roots:
        if not root.exists():
            continue

        matches = sorted(
            [
                *root.rglob("*ppp*2020*.tif"),
                *root.rglob("*pop*2020*.tif"),
                *root.rglob("*.tif"),
            ],
        )
        for path in matches:
            if path.is_file() and path.stat().st_size > 0:
                return worldpop_source(path)

    return None


def sample_worldpop_population_cells(
    cells: list[UrbanGridCell],
    *,
    source: PopulationRasterSource | None = None,
) -> tuple[dict[str, PopulationCellEstimate], list[str], PopulationRasterSource | None]:
    raster_source = source or find_worldpop_bengaluru_raster()
    if raster_source is None:
        return {}, ["WorldPop Bengaluru raster is unavailable."], None

    try:
        import rasterio
        from rasterio.features import geometry_mask
        from rasterio.windows import from_bounds
        from rasterio.warp import transform_geom
    except ImportError:
        return {}, ["rasterio is required for WorldPop population aggregation."], raster_source

    estimates: dict[str, PopulationCellEstimate] = {}
    warnings: list[str] = []

    try:
        with rasterio.open(raster_source.path) as dataset:
            for cell in cells:
                geometry = {
                    "type": "Polygon",
                    "coordinates": [cell.polygon],
                }
                source_geometry = geometry
                if dataset.crs and dataset.crs.to_string() != "EPSG:4326":
                    source_geometry = transform_geom(
                        "EPSG:4326",
                        dataset.crs,
                        geometry,
                    )

                bounds = geometry_bounds(source_geometry)
                window = from_bounds(*bounds, transform=dataset.transform)
                window = window.round_offsets().round_lengths()
                if window.width <= 0 or window.height <= 0:
                    continue

                data = dataset.read(1, window=window, masked=True)
                if data.size == 0:
                    continue

                mask = geometry_mask(
                    [source_geometry],
                    out_shape=data.shape,
                    transform=dataset.window_transform(window),
                    invert=True,
                    all_touched=True,
                )
                selected = data[mask]
                valid_values = selected.compressed() if hasattr(selected, "compressed") else selected
                valid_values = valid_values[valid_values >= 0]
                pixel_count = int(valid_values.size)
                if pixel_count == 0:
                    continue

                estimated_population = float(valid_values.sum())
                area_km2 = h3_cell_area_km2(cell)
                density = estimated_population / area_km2 if area_km2 > 0 else 0.0
                estimates[cell.h3_cell_id] = PopulationCellEstimate(
                    h3_cell_id=cell.h3_cell_id,
                    estimated_population=round(estimated_population, 3),
                    population_density_per_km2=round(density, 3),
                    cell_area_km2=round(area_km2, 6),
                    source=raster_source,
                    aggregation_method="zonal_sum_population_count_pixels_all_touched",
                    pixel_count_used=pixel_count,
                )
    except (OSError, RuntimeError, ValueError) as error:
        warnings.append(f"WorldPop population aggregation failed: {error}")

    return estimates, warnings, raster_source


def geometry_bounds(geometry: dict[str, object]) -> tuple[float, float, float, float]:
    rings = geometry.get("coordinates", [])
    coordinates = []
    for ring in rings:
        coordinates.extend(ring)

    xs = [float(point[0]) for point in coordinates]
    ys = [float(point[1]) for point in coordinates]
    return min(xs), min(ys), max(xs), max(ys)


def h3_cell_area_km2(cell: UrbanGridCell) -> float:
    try:
        import h3  # type: ignore

        if hasattr(h3, "cell_area") and not cell.h3_cell_id.startswith("h3-fallback"):
            return float(h3.cell_area(cell.h3_cell_id, unit="km^2"))
    except (ImportError, ValueError):
        pass

    return approximate_polygon_area_km2(cell.polygon)


def approximate_polygon_area_km2(polygon: list[list[float]]) -> float:
    if len(polygon) < 4:
        return 0.0

    average_latitude = sum(point[1] for point in polygon) / len(polygon)
    km_per_degree_longitude = 111.32 * max(
        0.1,
        abs(math.cos(math.radians(average_latitude))),
    )
    km_per_degree_latitude = 110.57
    projected = [
        (point[0] * km_per_degree_longitude, point[1] * km_per_degree_latitude)
        for point in polygon
    ]
    area = 0.0
    for index, (x1, y1) in enumerate(projected):
        x2, y2 = projected[(index + 1) % len(projected)]
        area += (x1 * y2) - (x2 * y1)

    return abs(area) / 2.0


def worldpop_source(path: Path) -> PopulationRasterSource:
    return PopulationRasterSource(
        path=path,
        provider="worldpop",
        publisher=WORLDPOP_PUBLISHER,
        dataset=WORLDPOP_DATASET,
        reference_year=WORLDPOP_REFERENCE_YEAR,
        native_spatial_resolution=WORLDPOP_NATIVE_RESOLUTION,
        value_semantics=WORLDPOP_SEMANTICS,
    )
