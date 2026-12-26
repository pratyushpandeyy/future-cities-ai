"""Stage 12.5 — Build exact EPSG:32643 H3 r8 crosswalks for metropolitan admin levels.

Computes exact polygon-to-H3 r8 spatial intersections in EPSG:32643 (WGS 84 / UTM 43N)
for all four Stage 12.4 non-GBA administrative levels:
  - taluk (12 units)
  - municipality (13 units)
  - gram_panchayat (191 units)
  - village (1,600 units)

Outputs under backend/data/deployment/bengaluru_metro_admin/:
  - bengaluru_metro_admin_r8_crosswalk_v1.parquet
  - crosswalk_manifest.json
"""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import geopandas as gpd
import pandas as pd
from shapely.geometry import Polygon, shape
from shapely.strtree import STRtree
from shapely.validation import make_valid

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.urban_grid import get_urban_grid

DEPLOY_DIR = BACKEND_DIR / "data" / "deployment" / "bengaluru_metro_admin"
UTM_CRS = "EPSG:32643"
WGS84_CRS = "EPSG:4326"
TYPICAL_H3_R8_AREA_KM2 = 0.74

LEVEL_FILES: list[tuple[str, str]] = [
    ("taluk", "bengaluru_metro_taluks_v1.geojson"),
    ("municipality", "bengaluru_metro_municipalities_v1.geojson"),
    ("gram_panchayat", "bengaluru_metro_gram_panchayats_v1.geojson"),
    ("village", "bengaluru_metro_villages_v1.geojson"),
]


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 256), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> None:
    grid = get_urban_grid("bengaluru", 8)
    print(f"Loaded canonical Bengaluru H3 r8 grid: {grid.cell_count} cells")

    cell_ids: list[str] = []
    cell_polys_wgs: list[Polygon] = []
    for c in grid.cells:
        # UrbanGridCell.polygon is [[lon, lat], ...]
        ring = [(float(pt[0]), float(pt[1])) for pt in c.polygon]
        poly = Polygon(ring)
        if not poly.is_valid:
            poly = make_valid(poly)
        cell_ids.append(c.h3_cell_id)
        cell_polys_wgs.append(poly)

    h3_gdf = gpd.GeoDataFrame(
        {"h3_cell_id": cell_ids},
        geometry=cell_polys_wgs,
        crs=WGS84_CRS,
    ).to_crs(UTM_CRS)
    h3_geoms_utm = list(h3_gdf.geometry)
    h3_areas_km2 = [float(g.area) / 1e6 for g in h3_geoms_utm]
    tree = STRtree(h3_geoms_utm)

    rows: list[dict[str, Any]] = []
    level_stats: dict[str, Any] = {}

    for level_key, filename in LEVEL_FILES:
        path = DEPLOY_DIR / filename
        fc = json.loads(path.read_text(encoding="utf-8"))
        feats = fc.get("features", [])
        wgs_geoms = [shape(f["geometry"]) for f in feats]
        props_list = [f["properties"] for f in feats]
        gdf_utm = gpd.GeoDataFrame(
            {"idx": list(range(len(feats)))},
            geometry=wgs_geoms,
            crs=WGS84_CRS,
        ).to_crs(UTM_CRS)

        level_rows = 0
        units_with_h3 = 0
        sub_h3_units = 0
        multi_cell_units = 0
        full_grid_covered_units = 0
        partial_grid_covered_units = 0

        for i, prop in enumerate(props_list):
            admin_id = str(prop["admin_id"])
            geom_utm = gdf_utm.geometry.iloc[i]
            if not geom_utm.is_valid:
                geom_utm = make_valid(geom_utm)
            # Use exact stored area_km2 if positive, else UTM area
            unit_area_km2 = float(prop.get("area_km2") or 0.0)
            if unit_area_km2 <= 0.0:
                unit_area_km2 = float(geom_utm.area) / 1e6
            if unit_area_km2 <= 0.0:
                continue

            if unit_area_km2 < TYPICAL_H3_R8_AREA_KM2:
                sub_h3_units += 1

            cand_indices = tree.query(geom_utm, predicate="intersects")
            unit_overlaps: list[tuple[str, float, float]] = []
            for ci in cand_indices:
                h_geom = h3_geoms_utm[int(ci)]
                inter = geom_utm.intersection(h_geom)
                if inter.is_empty:
                    continue
                ov_km2 = float(inter.area) / 1e6
                if ov_km2 < 1e-6:
                    continue
                unit_overlaps.append(
                    (cell_ids[int(ci)], ov_km2, h3_areas_km2[int(ci)])
                )

            if not unit_overlaps:
                continue
            units_with_h3 += 1
            if len(unit_overlaps) > 1:
                multi_cell_units += 1

            total_ov_km2 = sum(x[1] for x in unit_overlaps)
            cov_frac = min(1.0, total_ov_km2 / unit_area_km2)
            if cov_frac >= 0.95:
                full_grid_covered_units += 1
            else:
                partial_grid_covered_units += 1

            for cid, ov_km2, cell_area_km2 in unit_overlaps:
                cell_frac = min(1.0, ov_km2 / cell_area_km2) if cell_area_km2 > 0 else 0.0
                rows.append(
                    {
                        "admin_level": level_key,
                        "admin_id": admin_id,
                        "h3_cell_id": cid,
                        "overlap_area_km2": round(ov_km2, 6),
                        "unit_area_weight": round(min(1.0, ov_km2 / unit_area_km2), 6),
                        "cell_area_fraction": round(cell_frac, 6),
                        "is_boundary_cell": bool(cell_frac < 0.999),
                    }
                )
                level_rows += 1

        level_stats[level_key] = {
            "total_units": len(feats),
            "units_intersecting_h3_grid": units_with_h3,
            "units_without_h3_overlap": len(feats) - units_with_h3,
            "crosswalk_rows": level_rows,
            "multi_cell_units": multi_cell_units,
            "sub_h3_r8_units": sub_h3_units,
            "units_with_ge_95pct_h3_coverage": full_grid_covered_units,
            "units_with_partial_h3_coverage": partial_grid_covered_units,
        }
        print(
            f"  {level_key}: {len(feats)} units -> {units_with_h3} with H3 overlap, "
            f"{level_rows} rows, {sub_h3_units} sub-r8 units, "
            f"{full_grid_covered_units} >=95% covered / {partial_grid_covered_units} partial"
        )

    out_df = pd.DataFrame(rows)
    assert not out_df.duplicated(subset=["admin_level", "admin_id", "h3_cell_id"]).any()
    assert (out_df["overlap_area_km2"] > 0.0).all()

    out_parquet = DEPLOY_DIR / "bengaluru_metro_admin_r8_crosswalk_v1.parquet"
    out_df.to_parquet(out_parquet, index=False)

    manifest = {
        "schema_version": "bengaluru_metro_admin_crosswalk_v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "h3_resolution": 8,
        "canonical_h3_cell_count": grid.cell_count,
        "projection_crs_for_areas": UTM_CRS,
        "crosswalk_parquet": {
            "filename": out_parquet.name,
            "size_bytes": out_parquet.stat().st_size,
            "sha256": _sha256(out_parquet),
            "row_count": len(out_df),
            "columns": list(out_df.columns),
        },
        "level_stats": level_stats,
    }
    manifest_path = DEPLOY_DIR / "crosswalk_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(
        f"Saved {out_parquet.name} ({out_parquet.stat().st_size / 1024:.1f} KB, "
        f"{len(out_df)} rows) + {manifest_path.name}"
    )


if __name__ == "__main__":
    main()
