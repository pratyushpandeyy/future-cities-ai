from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class GeoTiffPointSample:
    value: float
    row: int
    column: int
    band: int
    crs: str
    nodata: float | None


def sample_geotiff_point(
    path: Path,
    *,
    latitude: float,
    longitude: float,
    band: int,
) -> GeoTiffPointSample | None:
    try:
        import rasterio
        from rasterio.warp import transform
    except ImportError:
        return None

    with rasterio.open(path) as dataset:
        if band < 1 or band > dataset.count:
            raise ValueError(
                f"Band {band} is outside this raster's 1-{dataset.count} range",
            )

        x, y = longitude, latitude

        if dataset.crs and dataset.crs.to_string() != "EPSG:4326":
            transformed_x, transformed_y = transform(
                "EPSG:4326",
                dataset.crs,
                [longitude],
                [latitude],
            )
            x, y = transformed_x[0], transformed_y[0]

        if not (
            dataset.bounds.left <= x <= dataset.bounds.right
            and dataset.bounds.bottom <= y <= dataset.bounds.top
        ):
            return None

        row, column = dataset.index(x, y)
        sampled = next(
            dataset.sample([(x, y)], indexes=band, masked=True),
        )[0]

        if getattr(sampled, "mask", False):
            return None

        value = float(sampled)

        if dataset.nodata is not None and value == float(dataset.nodata):
            return None

        return GeoTiffPointSample(
            value=value,
            row=row,
            column=column,
            band=band,
            crs=dataset.crs.to_string() if dataset.crs else "unknown",
            nodata=float(dataset.nodata) if dataset.nodata is not None else None,
        )


def sample_geotiff_points(
    path: Path,
    points: list[tuple[str, float, float]],
    *,
    band: int,
) -> dict[str, GeoTiffPointSample]:
    """Bulk sample a GeoTIFF once for many latitude/longitude points.

    The returned dict is keyed by the caller's point/cell id. This is used by
    H3 urban climate endpoints so one climate raster is not reopened for every
    H3 cell.
    """

    try:
        import rasterio
        from rasterio.warp import transform
    except ImportError:
        return {}

    with rasterio.open(path) as dataset:
        if band < 1 or band > dataset.count:
            raise ValueError(
                f"Band {band} is outside this raster's 1-{dataset.count} range",
            )

        transformed_points = []
        if dataset.crs and dataset.crs.to_string() != "EPSG:4326":
            longitudes = [longitude for _, _latitude, longitude in points]
            latitudes = [latitude for _, latitude, _longitude in points]
            transformed_x, transformed_y = transform(
                "EPSG:4326",
                dataset.crs,
                longitudes,
                latitudes,
            )
            transformed_points = [
                (cell_id, y, x)
                for (cell_id, _latitude, _longitude), x, y in zip(
                    points,
                    transformed_x,
                    transformed_y,
                )
            ]
        else:
            transformed_points = list(points)

        valid_points = [
            (cell_id, latitude, longitude)
            for cell_id, latitude, longitude in transformed_points
            if (
                dataset.bounds.left <= longitude <= dataset.bounds.right
                and dataset.bounds.bottom <= latitude <= dataset.bounds.top
            )
        ]

        samples: dict[str, GeoTiffPointSample] = {}
        if not valid_points:
            return samples

        coordinates = [(longitude, latitude) for _, latitude, longitude in valid_points]
        for (cell_id, latitude, longitude), sampled in zip(
            valid_points,
            dataset.sample(coordinates, indexes=band, masked=True),
        ):
            value = sampled[0]

            if getattr(value, "mask", False):
                continue

            numeric_value = float(value)

            if dataset.nodata is not None and numeric_value == float(dataset.nodata):
                continue

            row, column = dataset.index(longitude, latitude)
            samples[cell_id] = GeoTiffPointSample(
                value=numeric_value,
                row=row,
                column=column,
                band=band,
                crs=dataset.crs.to_string() if dataset.crs else "unknown",
                nodata=float(dataset.nodata) if dataset.nodata is not None else None,
            )

        return samples
