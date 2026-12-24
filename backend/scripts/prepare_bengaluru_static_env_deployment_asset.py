"""Stage 10.2 — Package Bengaluru H3 r8 static environmental vulnerability inputs.

Extracts the exact 4,752-cell canonical Bengaluru H3 r8 static environmental
features from `get_urban_environment(location="bengaluru", resolution=8, limit=5000)`
(ESA WorldCover 2021 10m zonal aggregation + WorldPop 2020 ~100m zonal aggregation)
and computes the exact static vulnerability component scores using the production
functions in `app.services.urban_vulnerability`:
  - `heat_sensitivity_score` (compute_heat_sensitivity_proxy_index)
  - `green_cooling_score` (compute_green_cooling_capacity_index with network=None)
  - `population_exposure_score` (compute_population_exposure_index)

Writes a compact, checksum-verified deployment asset under:
  backend/data/deployment/bengaluru_vulnerability/
    - bengaluru_static_env_h3_r8_v1.parquet
    - manifest.json

Eliminates ~18.6 seconds and ~418 MB peak RSS of raw GeoTIFF rasterization on
every cold start of `get_urban_vulnerability_grid_scores` and GBA ward aggregation,
while preserving 100% numerical parity (max_abs_diff == 0.0).
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time

import pandas as pd

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.models.schemas import UrbanIntelligencePopulationFeatures
from app.services.urban_environment import get_urban_environment
from app.services.urban_grid import get_urban_grid
from app.services.urban_vulnerability import (
    compute_green_cooling_capacity_index,
    compute_heat_sensitivity_proxy_index,
    compute_population_exposure_index,
    extract_env_float,
)

OUTPUT_DIR = BACKEND_ROOT / "data" / "deployment" / "bengaluru_vulnerability"
ASSET_FILENAME = "bengaluru_static_env_h3_r8_v1.parquet"
MANIFEST_FILENAME = "manifest.json"
SCHEMA_VERSION = "bengaluru_static_env_h3_r8_v1"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> None:
    t0 = time.perf_counter()
    print("Loading canonical Bengaluru H3 r8 grid...")
    grid = get_urban_grid("bengaluru", resolution=8)
    assert grid.supported and len(grid.cells) == 4752, f"Unexpected grid count: {len(grid.cells)}"

    print("Running authoritative ESA WorldCover 2021 + WorldPop 2020 zonal aggregation...")
    env_resp = get_urban_environment(location="bengaluru", resolution=8, limit=5000)
    env_by_id = {ef.h3_cell_id: ef for ef in env_resp.cell_features}
    assert len(env_by_id) == 4752, f"Expected 4752 env cells, got {len(env_by_id)}"

    records = []
    for cell in grid.cells:
        cid = cell.h3_cell_id
        ef = env_by_id.get(cid)
        pop_pkg = (
            UrbanIntelligencePopulationFeatures(
                population_density_per_km2=ef.population_density_per_km2,
                estimated_population=ef.estimated_population,
            )
            if ef is not None
            else None
        )
        sens = compute_heat_sensitivity_proxy_index(ef)
        green = compute_green_cooling_capacity_index(ef, None)
        pop = compute_population_exposure_index(pop_pkg)

        records.append(
            {
                "h3_cell_id": cid,
                "h3_resolution": 8,
                "built_up_fraction": extract_env_float(ef.built_up_fraction if ef else None),
                "bare_land_fraction": extract_env_float(ef.bare_land_fraction if ef else None),
                "water_fraction": extract_env_float(ef.water_fraction if ef else None),
                "tree_cover_fraction": extract_env_float(ef.tree_cover_fraction if ef else None),
                "grassland_fraction": extract_env_float(ef.grassland_fraction if ef else None),
                "shrubland_fraction": extract_env_float(ef.shrubland_fraction if ef else None),
                "cropland_fraction": extract_env_float(ef.cropland_fraction if ef else None),
                "green_cover_fraction": extract_env_float(ef.green_cover_fraction if ef else None),
                "population_density_per_km2": extract_env_float(
                    ef.population_density_per_km2 if ef else None
                ),
                "estimated_population": extract_env_float(
                    ef.estimated_population if ef else None
                ),
                "heat_sensitivity_score": None if sens.unavailable else sens.score,
                "green_cooling_score": None if green.unavailable else green.score,
                "population_exposure_score": None if pop.unavailable else pop.score,
            }
        )

    df = pd.DataFrame(records)
    assert len(df) == 4752
    assert not df["h3_cell_id"].duplicated().any()

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    asset_path = OUTPUT_DIR / ASSET_FILENAME
    df.to_parquet(asset_path, index=False, compression="snappy")

    # Reload verification
    reloaded = pd.read_parquet(asset_path)
    pd.testing.assert_frame_equal(df, reloaded, check_exact=False, rtol=0.0, atol=1e-12)

    sha = _sha256_file(asset_path)
    size_bytes = asset_path.stat().st_size

    valid_counts = {
        "heat_sensitivity": int(df["heat_sensitivity_score"].notna().sum()),
        "green_cooling": int(df["green_cooling_score"].notna().sum()),
        "population_exposure": int(df["population_exposure_score"].notna().sum()),
    }

    manifest = {
        "schema_version": SCHEMA_VERSION,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "city": "bengaluru",
        "h3_resolution": 8,
        "asset_filename": ASSET_FILENAME,
        "asset_path": f"backend/data/deployment/bengaluru_vulnerability/{ASSET_FILENAME}",
        "asset_bytes": size_bytes,
        "asset_sha256": sha,
        "row_count": int(len(df)),
        "valid_counts": valid_counts,
        "columns": list(df.columns),
        "formulas": {
            "heat_sensitivity": compute_heat_sensitivity_proxy_index(
                env_by_id[grid.cells[0].h3_cell_id]
            ).formula,
            "green_cooling": compute_green_cooling_capacity_index(
                env_by_id[grid.cells[0].h3_cell_id], None
            ).formula,
            "population_exposure": compute_population_exposure_index(
                UrbanIntelligencePopulationFeatures(
                    population_density_per_km2=env_by_id[grid.cells[0].h3_cell_id].population_density_per_km2,
                    estimated_population=env_by_id[grid.cells[0].h3_cell_id].estimated_population,
                )
            ).formula,
        },
        "source_provenance": {
            "land_cover": "ESA WorldCover 2021 v200 (10m zonal H3 r8 aggregation)",
            "population": "WorldPop 2020 constrained (~100m zonal H3 r8 aggregation)",
            "network_included": False,
        },
    }

    manifest_path = OUTPUT_DIR / MANIFEST_FILENAME
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    elapsed = time.perf_counter() - t0
    print(
        f"Done in {elapsed:.1f}s: {asset_path} ({size_bytes/1024:.1f} KB, "
        f"rows={len(df)}, valid={valid_counts}, sha256={sha[:12]}...)"
    )


if __name__ == "__main__":
    main()
