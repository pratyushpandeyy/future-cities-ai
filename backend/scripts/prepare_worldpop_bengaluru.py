"""Prepare a Bengaluru-clipped WorldPop population raster.

WorldPop publishes country-scale GeoTIFFs. This script can either clip an
already downloaded India raster or download the India 2020 raster first, then
write only the Bengaluru subset to backend/data/cache/population/worldpop.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

try:
    from app.services.urban_grid import resolve_bengaluru_boundary
except ModuleNotFoundError:
    sys.path.append(str(Path(__file__).resolve().parents[1]))
    from app.services.urban_grid import resolve_bengaluru_boundary


BACKEND_ROOT = Path(__file__).resolve().parents[1]
WORLDPOP_INDIA_2020_URL = (
    "https://data.worldpop.org/GIS/Population/Global_2000_2020/2020/IND/"
    "ind_ppp_2020_UNadj.tif"
)
COUNTRY_CACHE = (
    BACKEND_ROOT
    / "data"
    / "cache"
    / "population"
    / "worldpop"
    / "IND"
    / "2020"
    / "ind_ppp_2020_UNadj.tif"
)
BENGALURU_CACHE = (
    BACKEND_ROOT
    / "data"
    / "cache"
    / "population"
    / "worldpop"
    / "bengaluru"
    / "worldpop_ind_ppp_2020_bengaluru.tif"
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Download/clip WorldPop India 2020 population data for Bengaluru.",
    )
    parser.add_argument(
        "--source-raster",
        type=Path,
        help="Use an already downloaded WorldPop India raster instead of downloading.",
    )
    parser.add_argument("--output", type=Path, default=BENGALURU_CACHE)
    parser.add_argument("--country-cache", type=Path, default=COUNTRY_CACHE)
    parser.add_argument("--confirm-download", action="store_true")
    parser.add_argument("--keep-country-raster", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    source = args.source_raster

    if source is None:
        if not args.confirm_download:
            print(
                "WorldPop India 2020 is a large country raster. Re-run with "
                "--confirm-download, or pass --source-raster if you already have it.",
                file=sys.stderr,
            )
            return 2
        source = download_country_raster(args.country_cache)

    if not source.is_file():
        raise FileNotFoundError(source)

    clip_to_bengaluru(source, args.output)

    if source == args.country_cache and not args.keep_country_raster:
        source.unlink(missing_ok=True)
        print(f"Removed temporary country raster: {source}")

    print(f"Bengaluru WorldPop raster ready: {args.output}")
    return 0


def download_country_raster(destination: Path) -> Path:
    if destination.is_file() and destination.stat().st_size > 0:
        print(f"Using cached country raster: {destination}")
        return destination

    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(".tif.part")
    print(f"Downloading WorldPop India 2020 from {WORLDPOP_INDIA_2020_URL}")
    request = Request(
        WORLDPOP_INDIA_2020_URL,
        headers={"User-Agent": "FutureCitiesAI-WorldPopPrep/1.0"},
    )

    try:
        with urlopen(request, timeout=900) as response:
            with temporary.open("wb") as handle:
                while True:
                    chunk = response.read(1024 * 1024 * 8)
                    if not chunk:
                        break
                    handle.write(chunk)
                    print(f"\rDownloaded {temporary.stat().st_size / 1024 / 1024:.1f} MB", end="")
        print()
        temporary.replace(destination)
        return destination
    except (OSError, TimeoutError, URLError):
        temporary.unlink(missing_ok=True)
        raise


def clip_to_bengaluru(source: Path | str, output: Path) -> None:
    try:
        import rasterio
        from rasterio.mask import mask
        from rasterio.warp import transform_geom
    except ImportError as error:
        raise RuntimeError("rasterio is required to clip WorldPop rasters.") from error

    boundary = resolve_bengaluru_boundary()
    geometry = {"type": "Polygon", "coordinates": [boundary.polygon]}
    output.parent.mkdir(parents=True, exist_ok=True)
    temp_output = output.with_suffix(".tmp.tif")

    try:
        with rasterio.Env(
            GDAL_HTTP_USERAGENT="Mozilla/5.0 (Windows NT 10.0; Win64; x64) FutureCitiesAI/1.0",
            GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
            CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif",
        ):
            with rasterio.open(source) as dataset:
                source_geometry = geometry
                if dataset.crs and dataset.crs.to_string() != "EPSG:4326":
                    source_geometry = transform_geom("EPSG:4326", dataset.crs, geometry)

                clipped, transform = mask(
                    dataset,
                    [source_geometry],
                    crop=True,
                    all_touched=True,
                )
                profile = dataset.profile.copy()
                profile.pop("blockxsize", None)
                profile.pop("blockysize", None)
                profile.update(
                    {
                        "height": clipped.shape[1],
                        "width": clipped.shape[2],
                        "transform": transform,
                        "compress": "deflate",
                        "tiled": False,
                    },
                )

                with rasterio.open(temp_output, "w", **profile) as target:
                    target.write(clipped)
        temp_output.replace(output)
    except Exception:
        temp_output.unlink(missing_ok=True)
        raise


if __name__ == "__main__":
    raise SystemExit(main())
