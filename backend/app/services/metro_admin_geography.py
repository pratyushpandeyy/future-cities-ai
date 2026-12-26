"""Stage 12.4 — Metropolitan Administrative Geography Service.

Serves validated administrative boundary overlays covering the Bengaluru analytical
study extent across five distinct administrative levels:
  - gba_ward (369 official 2025 GBA wards — delegates to existing GBA ward store)
  - municipality (13 non-GBA Municipalities / CMCs / TMCs / Town Panchayats — MoHUA SBM/LGD)
  - gram_panchayat (191 Gram Panchayats — MoPR / LGD)
  - village (1,600 Revenue Villages — KGIS / KSRSAC Govt. of Karnataka)
  - taluk (12 Taluks — KGIS / KSRSAC Govt. of Karnataka)

Administrative geography is kept strictly separate from H3 analytical scores.
No climate or vulnerability metrics are fabricated for non-GBA administrative units.
"""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.services.urban_ward_aggregation import get_urban_ward_boundaries

MetroAdminLevelKey = Literal[
    "municipality",
    "gram_panchayat",
    "village",
    "taluk",
]

AdminLevelKey = Literal[
    "gba_ward",
    "municipality",
    "gram_panchayat",
    "village",
    "taluk",
]

SUPPORTED_ADMIN_LEVELS: tuple[AdminLevelKey, ...] = (
    "gba_ward",
    "municipality",
    "gram_panchayat",
    "village",
    "taluk",
)

ADMIN_LEVEL_LABELS: dict[AdminLevelKey, str] = {
    "gba_ward": "GBA Wards",
    "municipality": "Municipalities / Town Panchayats",
    "gram_panchayat": "Gram Panchayats",
    "village": "Villages",
    "taluk": "Taluks",
}

DEFAULT_METRO_ADMIN_DIR = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "deployment"
    / "bengaluru_metro_admin"
)


class MetroAdminAssetIntegrityError(RuntimeError):
    """Raised when a metropolitan administrative boundary asset fails checksum or schema checks."""


class AdminLevelCatalogItem(BaseModel):
    level: AdminLevelKey
    label: str
    available: bool
    status: Literal["ok", "unavailable"]
    unavailable_reason: str | None = None
    feature_count: int = 0
    study_extent_coverage_pct: float | None = None
    study_extent_covered_km2: float | None = None
    publisher: str | None = None
    distributor: str | None = None
    source_url: str | None = None
    license_status: str | None = None
    reference_note: str | None = None


class AdminLevelsCatalogResponse(BaseModel):
    schema_version: str
    analytical_study_extent: dict[str, Any]
    levels: list[AdminLevelCatalogItem]


class AdminBoundariesResponse(BaseModel):
    status: Literal["ok", "unavailable"]
    available: bool
    unavailable_reason: str | None = None
    admin_level: AdminLevelKey
    admin_level_label: str
    feature_count: int
    total_level_features: int
    bbox_applied: list[float] | None = None
    outside_gba_only: bool = False
    study_extent_coverage_pct: float | None = None
    provenance: dict[str, Any] = Field(default_factory=dict)
    geojson: dict[str, Any]


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 256), b""):
            h.update(chunk)
    return h.hexdigest()


def _feature_bbox(geometry: dict[str, Any]) -> tuple[float, float, float, float] | None:
    """Compute [min_lon, min_lat, max_lon, max_lat] for a GeoJSON Polygon/MultiPolygon."""
    coords = geometry.get("coordinates")
    if not coords:
        return None
    min_x = float("inf")
    min_y = float("inf")
    max_x = float("-inf")
    max_y = float("-inf")

    def _walk(node: Any) -> None:
        nonlocal min_x, min_y, max_x, max_y
        if isinstance(node, list) and node:
            first = node[0]
            if isinstance(first, (int, float)) and len(node) >= 2:
                x, y = float(node[0]), float(node[1])
                if x < min_x:
                    min_x = x
                if x > max_x:
                    max_x = x
                if y < min_y:
                    min_y = y
                if y > max_y:
                    max_y = y
            else:
                for child in node:
                    _walk(child)

    _walk(coords)
    if min_x == float("inf"):
        return None
    return (min_x, min_y, max_x, max_y)


def _bboxes_intersect(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> bool:
    return not (a[2] < b[0] or a[0] > b[2] or a[3] < b[1] or a[1] > b[3])


@lru_cache(maxsize=4)
def _load_manifest(asset_dir_str: str) -> dict[str, Any]:
    asset_dir = Path(asset_dir_str)
    manifest_path = asset_dir / "manifest.json"
    if not manifest_path.exists():
        raise MetroAdminAssetIntegrityError(
            f"Metropolitan admin geography manifest missing at {manifest_path}"
        )
    return json.loads(manifest_path.read_text(encoding="utf-8"))


@lru_cache(maxsize=16)
def _load_indexed_level_features(
    asset_dir_str: str,
    level: AdminLevelKey,
) -> tuple[list[tuple[dict[str, Any], tuple[float, float, float, float] | None]], dict[str, Any]]:
    """Lazy-load, verify SHA-256 checksum, and pre-index feature bboxes for one level."""
    if level == "gba_ward":
        raw_fc = get_urban_ward_boundaries()
        indexed: list[tuple[dict[str, Any], tuple[float, float, float, float] | None]] = []
        for feat in raw_fc.get("features", []):
            props = dict(feat.get("properties") or {})
            ward_uid = str(props.get("gba_ward_uid") or "")
            standardized = {
                **props,
                "admin_id": f"gba_ward:{ward_uid}",
                "name": props.get("ward_name") or ward_uid,
                "admin_level": "gba_ward",
                "admin_level_label": "GBA Ward",
                "subtype": f"GBA {props.get('corporation', '')} Corporation Ward".strip(),
                "parent_district": "Bengaluru Urban",
                "parent_taluk": props.get("corporation"),
                "parent_block": props.get("assembly_constituency"),
                "source_code": ward_uid,
                "source_name": "Government of Karnataka UDD — GBA 2025 Final Delimitation",
                "reference_date": "2025-11-19 / 2025-12-01",
                "intersects_gba": True,
                "outside_gba": False,
            }
            norm_feat = {
                "type": "Feature",
                "properties": standardized,
                "geometry": feat.get("geometry"),
            }
            indexed.append((norm_feat, _feature_bbox(feat.get("geometry") or {})))
        meta = {
            "available": True,
            "study_extent_coverage_pct": 19.93,
            "provenance": {
                "publisher": "Government of Karnataka, Urban Development Department (UDD) — GBA",
                "distributor": "OpenCity / Oorvani Foundation & BharAtlas",
                "source_url": "https://data.opencity.in/dataset/gba-wards-delimitation-2025",
                "license_status": "Official Government of Karnataka UDD Gazette notification (Nov/Dec 2025).",
            },
        }
        return indexed, meta

    manifest = _load_manifest(asset_dir_str)
    level_meta = (manifest.get("levels") or {}).get(level)
    if not level_meta or not level_meta.get("available") or not level_meta.get("filename"):
        return [], {"available": False, "provenance": (level_meta or {}).get("provenance") or {}}

    asset_path = Path(asset_dir_str) / level_meta["filename"]
    if not asset_path.exists():
        raise MetroAdminAssetIntegrityError(
            f"Admin geography asset missing for level '{level}': {asset_path}"
        )
    expected_sha = level_meta.get("sha256")
    if expected_sha:
        actual_sha = _sha256_file(asset_path)
        if actual_sha != expected_sha:
            raise MetroAdminAssetIntegrityError(
                f"SHA-256 mismatch for {asset_path.name}: expected {expected_sha}, got {actual_sha}"
            )

    fc = json.loads(asset_path.read_text(encoding="utf-8"))
    indexed = [
        (feat, _feature_bbox(feat.get("geometry") or {}))
        for feat in fc.get("features", [])
    ]
    validation = level_meta.get("validation") or {}
    return indexed, {
        "available": True,
        "study_extent_coverage_pct": validation.get("study_extent_coverage_pct"),
        "provenance": level_meta.get("provenance") or {},
    }


def parse_bbox_param(bbox_str: str | None) -> tuple[float, float, float, float] | None:
    if bbox_str is None or not bbox_str.strip():
        return None
    parts = [p.strip() for p in bbox_str.split(",")]
    if len(parts) != 4:
        raise ValueError("bbox must have 4 comma-separated floats: min_lon,min_lat,max_lon,max_lat")
    try:
        min_lon, min_lat, max_lon, max_lat = (float(p) for p in parts)
    except ValueError as exc:
        raise ValueError("bbox values must be valid numbers") from exc
    if min_lon >= max_lon or min_lat >= max_lat:
        raise ValueError("bbox must satisfy min_lon < max_lon and min_lat < max_lat")
    if not (-180 <= min_lon <= 180 and -180 <= max_lon <= 180 and -90 <= min_lat <= 90 and -90 <= max_lat <= 90):
        raise ValueError("bbox coordinates out of WGS84 range")
    return (min_lon, min_lat, max_lon, max_lat)


def get_admin_levels_catalog(
    asset_dir: Path = DEFAULT_METRO_ADMIN_DIR,
) -> AdminLevelsCatalogResponse:
    manifest = _load_manifest(str(asset_dir))
    levels_map = manifest.get("levels") or {}
    items: list[AdminLevelCatalogItem] = []

    # Always include GBA Wards first
    gba_area = (manifest.get("analytical_study_extent") or {}).get("gba_municipal_area_km2", 716.84)
    study_area = (manifest.get("analytical_study_extent") or {}).get("polygon_area_km2", 3597.44)
    gba_pct = round((float(gba_area) / float(study_area)) * 100.0, 2) if study_area else 19.93
    items.append(
        AdminLevelCatalogItem(
            level="gba_ward",
            label=ADMIN_LEVEL_LABELS["gba_ward"],
            available=True,
            status="ok",
            feature_count=369,
            study_extent_coverage_pct=gba_pct,
            study_extent_covered_km2=round(float(gba_area), 2),
            publisher="Government of Karnataka, Urban Development Department (UDD) — GBA",
            distributor="OpenCity / Oorvani Foundation & BharAtlas",
            source_url="https://data.opencity.in/dataset/gba-wards-delimitation-2025",
            license_status="Official Government of Karnataka UDD Gazette notification (Nov/Dec 2025).",
            reference_note="Primary municipal ward framework inside GBA (5 City Corporations, 369 wards).",
        )
    )

    for level_key in ("municipality", "gram_panchayat", "village", "taluk"):
        meta = levels_map.get(level_key) or {}
        avail = bool(meta.get("available"))
        val = meta.get("validation") or {}
        prov = meta.get("provenance") or {}
        items.append(
            AdminLevelCatalogItem(
                level=level_key,
                label=ADMIN_LEVEL_LABELS[level_key],
                available=avail,
                status="ok" if avail else "unavailable",
                unavailable_reason=(
                    None
                    if avail
                    else f"No verified boundary dataset available for '{ADMIN_LEVEL_LABELS[level_key]}'."
                ),
                feature_count=int(val.get("feature_count") or 0),
                study_extent_coverage_pct=val.get("study_extent_coverage_pct"),
                study_extent_covered_km2=val.get("study_extent_covered_km2"),
                publisher=prov.get("publisher"),
                distributor=prov.get("distributor"),
                source_url=prov.get("source_url"),
                license_status=prov.get("license_status"),
                reference_note=(
                    "Geographic reference & navigation overlay only; no fabricated climate or vulnerability scores."
                ),
            )
        )

    return AdminLevelsCatalogResponse(
        schema_version=str(manifest.get("schema_version") or "bengaluru_metro_admin_v1"),
        analytical_study_extent=manifest.get("analytical_study_extent") or {},
        levels=items,
    )


def get_admin_boundaries(
    level: str,
    bbox: tuple[float, float, float, float] | None = None,
    outside_gba_only: bool = False,
    asset_dir: Path = DEFAULT_METRO_ADMIN_DIR,
) -> AdminBoundariesResponse:
    if level not in SUPPORTED_ADMIN_LEVELS:
        raise ValueError(
            f"Unsupported administrative level '{level}'. Supported levels: {', '.join(SUPPORTED_ADMIN_LEVELS)}"
        )
    typed_level: AdminLevelKey = level  # type: ignore[assignment]
    indexed, meta = _load_indexed_level_features(str(asset_dir), typed_level)

    if not meta.get("available"):
        return AdminBoundariesResponse(
            status="unavailable",
            available=False,
            unavailable_reason=(
                f"No verified administrative boundary dataset is currently available for "
                f"'{ADMIN_LEVEL_LABELS[typed_level]}'."
            ),
            admin_level=typed_level,
            admin_level_label=ADMIN_LEVEL_LABELS[typed_level],
            feature_count=0,
            total_level_features=0,
            bbox_applied=list(bbox) if bbox else None,
            outside_gba_only=outside_gba_only,
            study_extent_coverage_pct=None,
            provenance=meta.get("provenance") or {},
            geojson={"type": "FeatureCollection", "features": []},
        )

    selected: list[dict[str, Any]] = []
    for feat, fbbox in indexed:
        if outside_gba_only and not (feat.get("properties") or {}).get("outside_gba", True):
            continue
        if bbox is not None and fbbox is not None and not _bboxes_intersect(fbbox, bbox):
            continue
        selected.append(feat)

    return AdminBoundariesResponse(
        status="ok",
        available=True,
        unavailable_reason=None,
        admin_level=typed_level,
        admin_level_label=ADMIN_LEVEL_LABELS[typed_level],
        feature_count=len(selected),
        total_level_features=len(indexed),
        bbox_applied=list(bbox) if bbox else None,
        outside_gba_only=outside_gba_only,
        study_extent_coverage_pct=meta.get("study_extent_coverage_pct"),
        provenance=meta.get("provenance") or {},
        geojson={"type": "FeatureCollection", "features": selected},
    )
