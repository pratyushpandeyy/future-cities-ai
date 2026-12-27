"""Stage 3 — Runtime Store for Offline-Precomputed Bengaluru Accessibility Asset.

Loads `backend/data/deployment/bengaluru_accessibility/bengaluru_accessibility_r8_v1.parquet`
and verifies its SHA-256 checksum against `manifest.json` on load.
Fails closed (`AccessibilityAssetIntegrityError`) if missing or corrupt — never falls back
to live Overpass requests, OSMnx graph construction, or GraphML loading.
"""

from __future__ import annotations

from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
import time
from typing import Any

import pandas as pd

from app.models.schemas import (
    UrbanAccessibilityGridCellScore,
    UrbanAccessibilityGridScoresResponse,
)
from app.services.urban_grid import is_bengaluru_pilot_location, normalize_location


BACKEND_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DEPLOYMENT_DIR = BACKEND_ROOT / "data" / "deployment" / "bengaluru_accessibility"
DEPLOYMENT_PARQUET_FILENAME = "bengaluru_accessibility_r8_v1.parquet"
DEPLOYMENT_MANIFEST_FILENAME = "manifest.json"


class AccessibilityAssetIntegrityError(RuntimeError):
    """Raised when the packaged Bengaluru accessibility asset is missing or corrupt."""


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _opt_float(val: Any) -> float | None:
    if val is None:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


class BengaluruAccessibilityStore:
    def __init__(self, deployment_dir: Path = DEFAULT_DEPLOYMENT_DIR) -> None:
        self.deployment_dir = Path(deployment_dir)
        manifest_path = self.deployment_dir / DEPLOYMENT_MANIFEST_FILENAME
        if not manifest_path.is_file():
            raise AccessibilityAssetIntegrityError(
                f"Accessibility deployment manifest not found at {manifest_path}"
            )

        try:
            self.manifest: dict[str, Any] = json.loads(
                manifest_path.read_text(encoding="utf-8")
            )
        except Exception as exc:
            raise AccessibilityAssetIntegrityError(
                f"Failed to parse accessibility manifest {manifest_path}: {exc}"
            ) from exc

        asset_meta = self.manifest.get("asset") or {}
        filename = asset_meta.get("filename") or DEPLOYMENT_PARQUET_FILENAME
        expected_sha = asset_meta.get("sha256")
        if not expected_sha:
            raise AccessibilityAssetIntegrityError(
                "Accessibility manifest is missing asset.sha256 checksum."
            )

        parquet_path = self.deployment_dir / filename
        if not parquet_path.is_file():
            raise AccessibilityAssetIntegrityError(
                f"Accessibility deployment Parquet not found at {parquet_path}"
            )

        actual_sha = _sha256_file(parquet_path)
        if actual_sha.lower() != str(expected_sha).lower():
            raise AccessibilityAssetIntegrityError(
                f"Accessibility Parquet SHA-256 mismatch: expected {expected_sha}, got {actual_sha}"
            )

        try:
            df = pd.read_parquet(parquet_path)
        except Exception as exc:
            raise AccessibilityAssetIntegrityError(
                f"Failed to read accessibility Parquet {parquet_path}: {exc}"
            ) from exc

        expected_rows = int(self.manifest.get("expected_cell_count", 4752))
        if len(df) != expected_rows or df["h3_cell_id"].nunique() != expected_rows:
            raise AccessibilityAssetIntegrityError(
                f"Accessibility Parquet row count mismatch: expected {expected_rows} unique cells, "
                f"got {len(df)} ({df['h3_cell_id'].nunique()} unique)."
            )

        self.cells: list[UrbanAccessibilityGridCellScore] = [
            UrbanAccessibilityGridCellScore(
                h3_cell_id=str(row.h3_cell_id),
                network_accessibility_score=_opt_float(row.network_accessibility_score),
                network_connectivity_score=_opt_float(row.network_connectivity_score),
                nearest_park_walk_m=_opt_float(row.nearest_park_walk_m),
                nearest_hospital_walk_m=_opt_float(row.nearest_hospital_walk_m),
                cell_snap_distance_m=_opt_float(row.cell_snap_distance_m),
                park_snap_distance_m=_opt_float(row.park_snap_distance_m),
                hospital_snap_distance_m=_opt_float(row.hospital_snap_distance_m),
                walk_node_count=int(row.walk_node_count),
                walk_edge_length_m=float(row.walk_edge_length_m),
                park_available=bool(row.park_available),
                hospital_available=bool(row.hospital_available),
                status=str(row.status),
                score_completeness=str(getattr(row, "score_completeness", "unavailable")),
            )
            for row in df.itertuples(index=False)
        ]
        self.cells_by_id: dict[str, UrbanAccessibilityGridCellScore] = {
            c.h3_cell_id: c for c in self.cells
        }


@lru_cache(maxsize=1)
def get_bengaluru_accessibility_store(
    deployment_dir: str = str(DEFAULT_DEPLOYMENT_DIR),
) -> BengaluruAccessibilityStore:
    return BengaluruAccessibilityStore(Path(deployment_dir))


def clear_bengaluru_accessibility_store_cache() -> None:
    get_bengaluru_accessibility_store.cache_clear()


def get_urban_accessibility_grid_scores(
    *,
    location: str = "bengaluru",
    h3_resolution: int = 8,
    limit: int = 5000,
    h3_index: str | None = None,
) -> UrbanAccessibilityGridScoresResponse:
    started = time.perf_counter()
    normalized = normalize_location(location)

    if not is_bengaluru_pilot_location(normalized):
        return UrbanAccessibilityGridScoresResponse(
            location=location,
            supported=False,
            h3_resolution=h3_resolution,
            distance_method="walking_network_shortest_path",
            cell_count=0,
            data_quality="unsupported_city",
            warnings=["Precomputed walking-network accessibility is currently available for Bengaluru only."],
            generation_time_ms=round((time.perf_counter() - started) * 1000, 2),
            message="Bengaluru pilot only.",
        )

    if h3_resolution != 8:
        return UrbanAccessibilityGridScoresResponse(
            location=location,
            supported=False,
            h3_resolution=h3_resolution,
            distance_method="walking_network_shortest_path",
            cell_count=0,
            data_quality="unsupported_resolution",
            warnings=["Precomputed Bengaluru walking-network accessibility is packaged at H3 resolution 8 only."],
            generation_time_ms=round((time.perf_counter() - started) * 1000, 2),
            message="Requires H3 resolution 8.",
        )

    store = get_bengaluru_accessibility_store()
    clean_h3 = h3_index.strip() if h3_index and h3_index.strip() else None
    if clean_h3 is not None:
        matched = store.cells_by_id.get(clean_h3)
        if matched is None:
            raise LookupError(
                f"Unknown or unsupported H3 cell '{clean_h3}' for Bengaluru accessibility (r8)."
            )
        selected = [matched]
    else:
        selected = store.cells[: max(1, min(int(limit), len(store.cells)))]
    manifest = store.manifest

    return UrbanAccessibilityGridScoresResponse(
        location=location,
        supported=True,
        parent_city="Bengaluru",
        h3_resolution=8,
        schema_version=str(manifest.get("schema_version", "bengaluru_accessibility_v1")),
        generated_at_utc=manifest.get("generated_at_utc"),
        distance_method=str(manifest.get("distance_method", "walking_network_shortest_path")),
        asset_sha256=str((manifest.get("asset") or {}).get("sha256", "")),
        cell_count=len(selected),
        coverage_diagnostics=manifest.get("coverage_diagnostics", {}),
        methodology=manifest.get("methodology", {}),
        provenance={
            "walking_network": manifest.get("walking_network_provenance", {}),
            "destinations": manifest.get("destination_provenance", {}),
        },
        cells=selected,
        limitations=list(manifest.get("limitations", [])),
        data_quality="deployment_parquet_verified",
        generation_time_ms=round((time.perf_counter() - started) * 1000, 2),
        message=(
            "Bengaluru H3 r8 walking-network accessibility served from the SHA-256 verified "
            "offline deployment Parquet (zero runtime Overpass or GraphML calls)."
        ),
    )
