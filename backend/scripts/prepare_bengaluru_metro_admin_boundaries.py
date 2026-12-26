"""Stage 12.4 — Offline preprocessing for Bengaluru Metropolitan administrative boundaries.

Builds validated, simplified, checksummed GeoJSON deployment assets for administrative
levels covering the canonical Bengaluru analytical study extent (~3,597 km² local seed
polygon, 4,752 H3 r8 cells):
  1. Taluks (KGIS / KSRSAC, Government of Karnataka)
  2. Municipalities & Town Panchayats (MoHUA Swachh Bharat Mission / LGD ULBs, excluding
     superseded BBMP which is represented by the official 2025 GBA 369-ward layer)
  3. Gram Panchayats (Ministry of Panchayati Raj / LGD Panchayats)
  4. Villages (KGIS / KSRSAC, Government of Karnataka)

Output directory: backend/data/deployment/bengaluru_metro_admin/
"""

from __future__ import annotations

import hashlib
import json
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import geopandas as gpd
import pandas as pd
from shapely.geometry import MultiPolygon, Polygon, mapping, shape
from shapely.ops import unary_union
from shapely.validation import make_valid

REPO_ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = REPO_ROOT / "backend" / "data" / "raw" / "bengaluru_admin"
DEPLOY_DIR = REPO_ROOT / "backend" / "data" / "deployment" / "bengaluru_metro_admin"
STUDY_BOUNDARY_PATH = REPO_ROOT / "backend" / "data" / "boundaries" / "bangalore_urban.geojson"
GBA_CORPS_PATH = (
    REPO_ROOT
    / "backend"
    / "data"
    / "deployment"
    / "bengaluru_gba_wards"
    / "bengaluru_gba_5_corporations_v1.geojson"
)

UTM_CRS = "EPSG:32643"
WGS84_CRS = "EPSG:4326"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 256), b""):
            h.update(chunk)
    return h.hexdigest()


def _parse_kml_html_attrs(description: Any) -> dict[str, str]:
    if not description:
        return {}
    pairs = re.findall(r"<td>([^<]+)</td>\s*<td>([^<]*)</td>", str(description))
    return {k.strip(): v.strip() for k, v in pairs}


def _to_polygonal(geom: Any) -> Polygon | MultiPolygon | None:
    if geom is None or geom.is_empty:
        return None
    if not geom.is_valid:
        geom = make_valid(geom)
    if geom.geom_type == "Polygon":
        return geom
    if geom.geom_type == "MultiPolygon":
        return geom
    if geom.geom_type == "GeometryCollection":
        polys = [
            g for g in geom.geoms if g.geom_type in {"Polygon", "MultiPolygon"} and not g.is_empty
        ]
        if not polys:
            return None
        merged = unary_union(polys)
        return merged if merged.geom_type in {"Polygon", "MultiPolygon"} else None
    return None


def _strip_z(geom: Any) -> Any:
    """Drop Z coordinates if present (KML geometries often have 3D Z=0)."""
    from shapely import force_2d

    return force_2d(geom)


def _round_coords(obj: Any, decimals: int = 5) -> Any:
    if isinstance(obj, list):
        if obj and isinstance(obj[0], (int, float)):
            return [round(float(x), decimals) for x in obj[:2]]
        return [_round_coords(x, decimals) for x in obj]
    return obj


def _read_kmz_layer(kmz_path: Path, layer: str | None = None) -> gpd.GeoDataFrame:
    with zipfile.ZipFile(kmz_path) as zf:
        kml_names = [n for n in zf.namelist() if n.lower().endswith(".kml")]
        if not kml_names:
            raise ValueError(f"No KML file inside {kmz_path}")
        kml_path = kmz_path.with_suffix(".kml")
        if not kml_path.exists():
            kml_path.write_bytes(zf.read(kml_names[0]))
    kwargs: dict[str, Any] = {"driver": "KML"}
    if layer:
        kwargs["layer"] = layer
    gdf = gpd.read_file(kml_path, **kwargs)
    if gdf.crs is None:
        gdf = gdf.set_crs(WGS84_CRS)
    else:
        gdf = gdf.to_crs(WGS84_CRS)
    return gdf


def _clean_title(val: Any) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ""
    text = re.sub(r"\s+", " ", str(val)).strip()
    if not text or text.lower() in {"none", "nan", "null", "--"}:
        return ""
    if text.isupper():
        # Preserve acronyms like CMC, TMC, TP, OG
        titled = text.title()
        for acr in ("Cmc", "Tmc", "Tp", "Og", "Ulb", "Gba", "Bbmp"):
            titled = re.sub(rf"\b{acr}\b", acr.upper(), titled)
        return titled
    return text


def _build_geojson_features(
    gdf: gpd.GeoDataFrame,
    study_poly_utm: Any,
    gba_union_utm: Any,
    simplify_tol_deg: float,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Validate, compute exact UTM areas, simplify for display, and build FeatureCollection."""
    raw_invalid = 0
    post_invalid = 0
    features: list[dict[str, Any]] = []
    valid_geoms_utm: list[Any] = []

    gdf_utm = gdf.to_crs(UTM_CRS)

    for idx in range(len(gdf)):
        row = gdf.iloc[idx]
        geom_wgs = _strip_z(row.geometry)
        if geom_wgs is None or geom_wgs.is_empty:
            continue
        if not geom_wgs.is_valid:
            raw_invalid += 1
        repaired_wgs = _to_polygonal(geom_wgs)
        if repaired_wgs is None or repaired_wgs.is_empty:
            continue
        if not repaired_wgs.is_valid:
            post_invalid += 1
            continue

        geom_utm = _to_polygonal(_strip_z(gdf_utm.iloc[idx].geometry))
        if geom_utm is None or geom_utm.is_empty:
            continue
        area_km2 = round(float(geom_utm.area) / 1e6, 3)
        if area_km2 <= 0.0:
            continue

        overlap_study = geom_utm.intersection(study_poly_utm)
        if overlap_study.is_empty or (overlap_study.area / 1e6) < 0.001:
            continue
        valid_geoms_utm.append(overlap_study)

        overlap_gba_km2 = (
            float(geom_utm.intersection(gba_union_utm).area) / 1e6
            if gba_union_utm is not None
            else 0.0
        )
        intersects_gba = overlap_gba_km2 > 0.01
        outside_gba = (area_km2 - overlap_gba_km2) > 0.01

        disp = repaired_wgs.simplify(simplify_tol_deg, preserve_topology=True)
        disp = _to_polygonal(disp) or repaired_wgs
        rep_pt = repaired_wgs.representative_point()

        props = {k: v for k, v in row.items() if k != "geometry"}
        props["area_km2"] = area_km2
        props["intersects_gba"] = intersects_gba
        props["outside_gba"] = outside_gba
        props["centroid_lon"] = round(float(rep_pt.x), 5)
        props["centroid_lat"] = round(float(rep_pt.y), 5)

        geom_dict = mapping(disp)
        geom_dict["coordinates"] = _round_coords(geom_dict["coordinates"], decimals=5)

        features.append(
            {
                "type": "Feature",
                "properties": props,
                "geometry": geom_dict,
            }
        )

    study_area_km2 = float(study_poly_utm.area) / 1e6
    covered_km2 = (
        float(unary_union(valid_geoms_utm).area) / 1e6 if valid_geoms_utm else 0.0
    )
    coverage_pct = round(min(100.0, (covered_km2 / study_area_km2) * 100.0), 2)

    fc = {
        "type": "FeatureCollection",
        "features": features,
    }
    stats = {
        "feature_count": len(features),
        "raw_invalid_geometries": raw_invalid,
        "post_repair_invalid_geometries": post_invalid,
        "study_extent_covered_km2": round(covered_km2, 2),
        "study_extent_coverage_pct": coverage_pct,
        "simplify_tolerance_deg": simplify_tol_deg,
    }
    return fc, stats


def build_taluks(study_poly_wgs: Any) -> gpd.GeoDataFrame:
    # Read district names by KGISDistrictCode from District Boundary layer
    dist_gdf = _read_kmz_layer(RAW_DIR / "TalukMap_Karnataka.kmz", layer="District Boundary")
    dist_by_code: dict[str, str] = {}
    for _, r in dist_gdf.iterrows():
        attrs = _parse_kml_html_attrs(r.get("description"))
        code = attrs.get("KGISDistrictCode", "")
        name = attrs.get("KGISDistrictName") or str(r.get("Name") or "")
        if code and name:
            dist_by_code[code] = _clean_title(name)

    taluk_gdf = _read_kmz_layer(RAW_DIR / "TalukMap_Karnataka.kmz", layer="Taluk Boundary")
    taluk_gdf = taluk_gdf[taluk_gdf.intersects(study_poly_wgs)].copy()

    records: list[dict[str, Any]] = []
    for _, r in taluk_gdf.iterrows():
        attrs = _parse_kml_html_attrs(r.get("description"))
        tcode = attrs.get("KGISTalukCode") or str(r.get("id") or "")
        tname = _clean_title(attrs.get("KGISTalukName") or r.get("Name"))
        # Normalize minor KGIS spacing quirk "Bangalore(East)" -> "Bangalore (East)"
        tname = re.sub(r"([A-Za-z])\(", r"\1 (", tname)
        dcode = attrs.get("KGISDistrictCode") or (tcode[:2] if len(tcode) >= 2 else "")
        dname = dist_by_code.get(dcode, _clean_title(attrs.get("KGISDistrictName")))
        records.append(
            {
                "source_code": tcode,
                "name": tname,
                "parent_district": dname or None,
                "geometry": _to_polygonal(_strip_z(r.geometry)),
            }
        )

    df = gpd.GeoDataFrame(records, geometry="geometry", crs=WGS84_CRS)
    df = df[df.geometry.notna()].copy()
    # Dissolve split multi-part KML taluk records (e.g., Anekal, Kanakapura) by source_code
    dissolved = df.dissolve(by="source_code", as_index=False, aggfunc="first")
    dissolved["admin_id"] = dissolved["source_code"].apply(lambda c: f"taluk:kgis:{c}")
    dissolved["admin_level"] = "taluk"
    dissolved["admin_level_label"] = "Taluk"
    dissolved["subtype"] = "Taluk (Sub-district)"
    dissolved["parent_taluk"] = None
    dissolved["parent_block"] = None
    dissolved["source_name"] = "KGIS / KSRSAC (Government of Karnataka)"
    dissolved["reference_date"] = "KGIS Official State Layer (mirrored via DataMeet)"
    return dissolved.sort_values("name").reset_index(drop=True)


def build_municipalities(study_poly_wgs: Any) -> gpd.GeoDataFrame:
    ulbs = gpd.read_parquet(RAW_DIR / "SBM_ULBs.parquet")
    ulbs = ulbs.set_crs(WGS84_CRS) if ulbs.crs is None else ulbs.to_crs(WGS84_CRS)
    hit = ulbs[ulbs.intersects(study_poly_wgs)].copy()

    records: list[dict[str, Any]] = []
    for _, r in hit.iterrows():
        ulb_code = str(r.get("ulbcode") or "").strip()
        raw_name = str(r.get("ulbnm") or "").strip()
        # Exclude erstwhile BBMP (superseded by official 2025 GBA 369-ward layer)
        if ulb_code == "803162" or "BRUHAT BENGALURU" in raw_name.upper():
            continue
        name = _clean_title(raw_name)
        subtype = "Urban Local Body (ULB)"
        upper_name = raw_name.upper()
        if "(CMC" in upper_name:
            subtype = "City Municipal Council (CMC)"
        elif "(TMC" in upper_name:
            subtype = "Town Municipal Council (TMC)"
        elif "(TP" in upper_name:
            subtype = "Town Panchayat (TP)"

        dist = _clean_title(r.get("distnm"))
        dist_code = str(r.get("distcode") or "").strip()
        if not dist:
            dist = {"572": "Bengaluru Urban", "583": "Bengaluru Rural", "584": "Ramanagara"}.get(
                dist_code, ""
            )
        dist = dist.replace("Bangalore ", "Bengaluru ")

        records.append(
            {
                "source_code": ulb_code,
                "name": name,
                "subtype": subtype,
                "parent_district": dist or None,
                "geometry": _to_polygonal(_strip_z(r.geometry)),
            }
        )

    df = gpd.GeoDataFrame(records, geometry="geometry", crs=WGS84_CRS)
    df = df[df.geometry.notna()].copy()
    dissolved = df.dissolve(by="source_code", as_index=False, aggfunc="first")
    dissolved["admin_id"] = dissolved["source_code"].apply(lambda c: f"municipality:lgd:{c}")
    dissolved["admin_level"] = "municipality"
    dissolved["admin_level_label"] = "Municipality / Town Panchayat"
    dissolved["parent_taluk"] = None
    dissolved["parent_block"] = None
    dissolved["source_name"] = "MoHUA Swachh Bharat Mission / LGD ULBs"
    dissolved["reference_date"] = "LGD / SBM Official Urban Boundaries"
    return dissolved.sort_values("name").reset_index(drop=True)


def build_gram_panchayats(study_poly_wgs: Any) -> gpd.GeoDataFrame:
    gp_path = RAW_DIR / "lgd_gram_panchayats_bengaluru_region.parquet"
    if not gp_path.exists():
        return gpd.GeoDataFrame(columns=["geometry"], crs=WGS84_CRS)
    gps = gpd.read_parquet(gp_path)
    gps = gps.set_crs(WGS84_CRS) if gps.crs is None else gps.to_crs(WGS84_CRS)
    hit = gps[gps.intersects(study_poly_wgs)].copy()

    records: list[dict[str, Any]] = []
    for _, r in hit.iterrows():
        gp_code = str(r.get("gpcode") or r.get("gp_code") or r.get("OBJECTID") or "").strip()
        gp_name = _clean_title(r.get("gpname") or r.get("gp_name"))
        if not gp_name:
            continue
        records.append(
            {
                "source_code": gp_code,
                "name": gp_name,
                "parent_district": _clean_title(r.get("dtname")) or None,
                "parent_taluk": _clean_title(r.get("sdtname")) or None,
                "parent_block": _clean_title(r.get("blkname")) or None,
                "geometry": _to_polygonal(_strip_z(r.geometry)),
            }
        )

    df = gpd.GeoDataFrame(records, geometry="geometry", crs=WGS84_CRS)
    df = df[df.geometry.notna()].copy()
    dissolved = df.dissolve(by="source_code", as_index=False, aggfunc="first")
    dissolved["admin_id"] = dissolved["source_code"].apply(lambda c: f"gram_panchayat:lgd:{c}")
    dissolved["admin_level"] = "gram_panchayat"
    dissolved["admin_level_label"] = "Gram Panchayat"
    dissolved["subtype"] = "Gram Panchayat"
    dissolved["source_name"] = "Ministry of Panchayati Raj / LGD Panchayats"
    dissolved["reference_date"] = "LGD Official Gram Panchayat Boundaries"
    return dissolved.sort_values("name").reset_index(drop=True)


def build_villages(study_poly_wgs: Any) -> gpd.GeoDataFrame:
    kmz_files = [
        ("village_BengaluruUrban.kmz", "Bengaluru Urban"),
        ("village_BengaluruRural.kmz", "Bengaluru Rural"),
        ("village_Ramanagara.kmz", "Ramanagara"),
        ("village_Kolara.kmz", "Kolar"),
        ("village_Chikkaballapura.kmz", "Chikkaballapura"),
    ]
    records: list[dict[str, Any]] = []
    for fname, fallback_dist in kmz_files:
        path = RAW_DIR / fname
        if not path.exists():
            continue
        gdf = _read_kmz_layer(path)
        hit = gdf[gdf.intersects(study_poly_wgs)].copy()
        for _, r in hit.iterrows():
            attrs = _parse_kml_html_attrs(r.get("description"))
            vcode = attrs.get("KGISVill_1") or attrs.get("KGISVillageCode") or str(r.get("Name") or "")
            vname = _clean_title(
                attrs.get("KGISVill_2")
                or attrs.get("KGISVillageName")
                or attrs.get("VillageName")
                or r.get("Name")
            )
            if not vname:
                continue
            dist = _clean_title(attrs.get("KGISDistri") or attrs.get("KGISDistrictName")) or fallback_dist
            hobli = attrs.get("KGISHobliI") or attrs.get("KGISHobliName") or None
            records.append(
                {
                    "source_code": vcode,
                    "name": vname,
                    "parent_district": dist,
                    "parent_taluk": None,
                    "parent_block": f"Hobli {hobli}" if hobli and str(hobli).isdigit() else (str(hobli) if hobli else None),
                    "geometry": _to_polygonal(_strip_z(r.geometry)),
                }
            )

    df = gpd.GeoDataFrame(records, geometry="geometry", crs=WGS84_CRS)
    df = df[df.geometry.notna()].copy()
    dissolved = df.dissolve(by="source_code", as_index=False, aggfunc="first")
    dissolved["admin_id"] = dissolved["source_code"].apply(lambda c: f"village:kgis:{c}")
    dissolved["admin_level"] = "village"
    dissolved["admin_level_label"] = "Village"
    dissolved["subtype"] = "Revenue Village"
    dissolved["source_name"] = "KGIS / KSRSAC (Government of Karnataka)"
    dissolved["reference_date"] = "KGIS Official Village Layer (mirrored via DataMeet)"
    return dissolved.sort_values("name").reset_index(drop=True)


def main() -> None:
    DEPLOY_DIR.mkdir(parents=True, exist_ok=True)

    study_geojson = json.loads(STUDY_BOUNDARY_PATH.read_text(encoding="utf-8"))
    study_poly_wgs = shape(study_geojson["features"][0]["geometry"])
    study_gdf = gpd.GeoDataFrame([{"id": "study"}], geometry=[study_poly_wgs], crs=WGS84_CRS)
    study_poly_utm = study_gdf.to_crs(UTM_CRS).geometry.iloc[0]

    gba_gdf = gpd.read_file(GBA_CORPS_PATH).to_crs(UTM_CRS)
    gba_union_utm = unary_union(gba_gdf.geometry.tolist())

    level_specs = [
        (
            "taluk",
            "bengaluru_metro_taluks_v1.geojson",
            build_taluks,
            0.0004,
            {
                "publisher": "Karnataka State Remote Sensing Applications Centre (KSRSAC) — KGIS",
                "distributor": "DataMeet KGIS Mirror (github.com/datameet/kgis)",
                "source_url": "https://kgis.ksrsac.in/kgis/downloads.aspx",
                "mirror_url": "https://raw.githubusercontent.com/datameet/kgis/master/TalukMap_Karnataka/TalukMap_Karnataka.kmz",
                "license_status": "Public Government of Karnataka KGIS download; attribution to KSRSAC/KGIS and DataMeet retained.",
            },
        ),
        (
            "municipality",
            "bengaluru_metro_municipalities_v1.geojson",
            build_municipalities,
            0.00025,
            {
                "publisher": "Ministry of Housing and Urban Affairs (MoHUA) — Swachh Bharat Mission / LGD",
                "distributor": "Indian Admin Boundaries Mirror (github.com/ramSeraph/indian_admin_boundaries)",
                "source_url": "https://lgdirectory.gov.in/",
                "mirror_url": "https://github.com/ramSeraph/indian_admin_boundaries/releases/download/urban/SBM_ULBs.parquet",
                "license_status": "Public Government of India SBM/LGD urban boundary dataset; erstwhile BBMP excluded as superseded by 2025 GBA 369 wards.",
            },
        ),
        (
            "gram_panchayat",
            "bengaluru_metro_gram_panchayats_v1.geojson",
            build_gram_panchayats,
            0.0003,
            {
                "publisher": "Ministry of Panchayati Raj (MoPR) — Local Government Directory (LGD)",
                "distributor": "Indian Admin Boundaries Mirror (github.com/ramSeraph/indian_admin_boundaries)",
                "source_url": "https://lgdirectory.gov.in/",
                "mirror_url": "https://github.com/ramSeraph/indian_admin_boundaries/releases/download/panchayats/LGD_panchayats.parquet",
                "license_status": "Public Government of India LGD Gram Panchayat boundaries; covers rural panchayat jurisdictions outside urban municipal limits.",
            },
        ),
        (
            "village",
            "bengaluru_metro_villages_v1.geojson",
            build_villages,
            0.00025,
            {
                "publisher": "Karnataka State Remote Sensing Applications Centre (KSRSAC) — KGIS",
                "distributor": "DataMeet KGIS Mirror (github.com/datameet/kgis)",
                "source_url": "https://kgis.ksrsac.in/kgis/downloads.aspx",
                "mirror_url": "https://github.com/datameet/kgis/tree/master/village",
                "license_status": "Public Government of Karnataka KGIS village boundaries (Bengaluru Urban, Bengaluru Rural, Ramanagara, Kolar, Chikkaballapura).",
            },
        ),
    ]

    manifest_levels: dict[str, Any] = {}
    for level_key, filename, builder, tol_deg, provenance in level_specs:
        print(f"Building {level_key}...")
        gdf = builder(study_poly_wgs)
        if gdf.empty:
            manifest_levels[level_key] = {
                "available": False,
                "filename": None,
                "feature_count": 0,
                "provenance": provenance,
            }
            continue
        fc, stats = _build_geojson_features(
            gdf=gdf,
            study_poly_utm=study_poly_utm,
            gba_union_utm=gba_union_utm,
            simplify_tol_deg=tol_deg,
        )
        out_path = DEPLOY_DIR / filename
        out_path.write_text(
            json.dumps(fc, separators=(",", ":"), ensure_ascii=False),
            encoding="utf-8",
        )
        size_bytes = out_path.stat().st_size
        manifest_levels[level_key] = {
            "available": True,
            "filename": filename,
            "size_bytes": size_bytes,
            "sha256": _sha256(out_path),
            "validation": stats,
            "provenance": provenance,
        }
        print(
            f"  -> {filename}: {stats['feature_count']} features, "
            f"{size_bytes / 1024:.1f} KB, coverage={stats['study_extent_coverage_pct']}%"
        )

    manifest = {
        "schema_version": "bengaluru_metro_admin_v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "analytical_study_extent": {
            "source_file": "backend/data/boundaries/bangalore_urban.geojson",
            "source_tag": "local_seed_geojson",
            "description": (
                "Custom 9-vertex analytical study polygon (bbox [77.24, 12.69, 77.91, 13.30], "
                "3,597.44 km² polygon / 4,752 H3 r8 cells ≈ 3,502 km²). Spans parts of "
                "Bengaluru Urban, Bengaluru Rural, Ramanagara, Kolar, and a small southern "
                "fringe touching Tamil Nadu (Krishnagiri). Not an official statutory boundary."
            ),
            "polygon_area_km2": round(float(study_poly_utm.area) / 1e6, 2),
            "gba_municipal_area_km2": round(float(gba_union_utm.area) / 1e6, 2),
        },
        "projection_crs_for_areas": UTM_CRS,
        "display_geojson_crs": WGS84_CRS,
        "levels": manifest_levels,
    }
    manifest_path = DEPLOY_DIR / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote manifest: {manifest_path}")


if __name__ == "__main__":
    main()
