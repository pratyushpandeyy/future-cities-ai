"""Verified deployment-asset store for Bengaluru WorldClim v2.1 CMIP6 projections.

Loads the compact two-table Parquet deployment asset from
`backend/data/deployment/bengaluru_climate/` once, verifies manifest schema and
SHA-256 checksums (fail-closed), and serves all 4 SSPs × 3 GCMs × 4 periods ×
12 months without touching `backend/data/raw/worldclim/`.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import threading
from typing import Any

import numpy as np
import pandas as pd

from app.services.climate_data.ssp_resolution import SUPPORTED_SSPS

BACKEND_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DEPLOYMENT_CLIMATE_DIR = (
    BACKEND_ROOT / "data" / "deployment" / "bengaluru_climate"
)
MANIFEST_FILENAME = "manifest.json"
EXPECTED_SCHEMA_VERSION = "bengaluru_worldclim_cmip6_v1"
EXPECTED_MODELS = ("MPI-ESM1-2-HR", "MIROC6", "CNRM-CM6-1")
EXPECTED_PERIODS = ("2021-2040", "2041-2060", "2061-2080", "2081-2100")
EXPECTED_MONTHS = tuple(range(1, 13))
ENSEMBLE_MODEL_ALIASES = frozenset({"", "ensemble", "ensemble_median", "3gcm_ensemble_median"})
ENSEMBLE_DESCRIPTION = (
    "Three-GCM WorldClim CMIP6 subset ensemble "
    "(MPI-ESM1-2-HR, MIROC6, CNRM-CM6-1), not the complete CMIP6 multi-model ensemble."
)
REQUIRED_PIXEL_COLUMNS = (
    "native_row",
    "native_col",
    "model",
    "scenario",
    "period",
    "month",
    "tmax_c",
    "tmin_c",
    "prec_mm",
)
REQUIRED_CROSSWALK_COLUMNS = (
    "h3_cell_id",
    "centroid_latitude",
    "centroid_longitude",
    "native_row",
    "native_col",
    "pixel_center_latitude",
    "pixel_center_longitude",
)


class ClimateDeploymentAssetIntegrityError(RuntimeError):
    """Raised when the Bengaluru climate deployment asset is missing or corrupt."""


@dataclass(frozen=True)
class PixelClimateStat:
    value: float | None
    native_row: int
    native_col: int
    model: str
    is_ensemble: bool
    ensemble_median: float | None = None
    ensemble_mean: float | None = None
    ensemble_min: float | None = None
    ensemble_max: float | None = None
    gcm_count: int = 1
    models_used: tuple[str, ...] = ()


def compute_file_sha256(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


class BengaluruClimateDeploymentStore:
    """Thread-safe, checksum-verified in-memory store for Bengaluru CMIP6 climate."""

    def __init__(self, asset_dir: Path = DEFAULT_DEPLOYMENT_CLIMATE_DIR) -> None:
        self.asset_dir = Path(asset_dir)
        self._manifest: dict[str, Any] = {}
        self._crosswalk: dict[str, tuple[int, int]] = {}
        self._transform: tuple[float, float, float, float, float, float] = (
            1.0, 0.0, 0.0, 0.0, -1.0, 0.0
        )
        self._global_shape: tuple[int, int] = (0, 0)
        self._available_models: tuple[str, ...] = ()
        self._available_scenarios: tuple[str, ...] = ()
        self._available_periods: tuple[str, ...] = ()
        self._available_months: tuple[int, ...] = ()
        # (scenario, period, month, model) -> {(row, col): (tmax_c, tmin_c, prec_mm)}
        self._pixel_index: dict[
            tuple[str, str, int, str],
            dict[tuple[int, int], tuple[float | None, float | None, float | None]],
        ] = {}
        self._load_and_verify()

    @property
    def manifest(self) -> dict[str, Any]:
        return self._manifest

    @property
    def available_models(self) -> tuple[str, ...]:
        return self._available_models

    @property
    def available_scenarios(self) -> tuple[str, ...]:
        return self._available_scenarios

    @property
    def available_periods(self) -> tuple[str, ...]:
        return self._available_periods

    @property
    def available_months(self) -> tuple[int, ...]:
        return self._available_months

    def _load_and_verify(self) -> None:
        manifest_path = self.asset_dir / MANIFEST_FILENAME
        if not manifest_path.is_file():
            raise ClimateDeploymentAssetIntegrityError(
                f"Bengaluru climate deployment manifest not found: {manifest_path}"
            )

        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise ClimateDeploymentAssetIntegrityError(
                f"Failed to parse Bengaluru climate manifest {manifest_path}: {exc}"
            ) from exc

        if manifest.get("schema_version") != EXPECTED_SCHEMA_VERSION:
            raise ClimateDeploymentAssetIntegrityError(
                f"Unexpected climate manifest schema_version "
                f"'{manifest.get('schema_version')}' (expected '{EXPECTED_SCHEMA_VERSION}')."
            )

        assets = manifest.get("assets") or {}
        pixels_meta = assets.get("pixels") or {}
        crosswalk_meta = assets.get("crosswalk") or {}

        pixels_path = self.asset_dir / str(pixels_meta.get("filename", ""))
        crosswalk_path = self.asset_dir / str(crosswalk_meta.get("filename", ""))
        for label, path, meta in (
            ("pixels", pixels_path, pixels_meta),
            ("crosswalk", crosswalk_path, crosswalk_meta),
        ):
            if not path.is_file():
                raise ClimateDeploymentAssetIntegrityError(
                    f"Missing climate deployment {label} asset: {path}"
                )
            expected_sha = meta.get("sha256")
            if not expected_sha:
                raise ClimateDeploymentAssetIntegrityError(
                    f"Missing sha256 checksum for {label} in climate manifest."
                )
            actual_sha = compute_file_sha256(path)
            if actual_sha != expected_sha:
                raise ClimateDeploymentAssetIntegrityError(
                    f"Checksum mismatch for {path.name}: expected {expected_sha}, got {actual_sha}."
                )

        pixels_df = pd.read_parquet(pixels_path)
        crosswalk_df = pd.read_parquet(crosswalk_path)

        missing_px_cols = [c for c in REQUIRED_PIXEL_COLUMNS if c not in pixels_df.columns]
        if missing_px_cols:
            raise ClimateDeploymentAssetIntegrityError(
                f"Climate pixels Parquet missing required columns: {missing_px_cols}"
            )
        missing_cw_cols = [c for c in REQUIRED_CROSSWALK_COLUMNS if c not in crosswalk_df.columns]
        if missing_cw_cols:
            raise ClimateDeploymentAssetIntegrityError(
                f"Climate crosswalk Parquet missing required columns: {missing_cw_cols}"
            )

        if len(pixels_df) != int(pixels_meta.get("row_count", -1)):
            raise ClimateDeploymentAssetIntegrityError(
                f"Climate pixels row count mismatch: {len(pixels_df)} != {pixels_meta.get('row_count')}"
            )
        if len(crosswalk_df) != int(crosswalk_meta.get("row_count", -1)):
            raise ClimateDeploymentAssetIntegrityError(
                f"Climate crosswalk row count mismatch: {len(crosswalk_df)} != {crosswalk_meta.get('row_count')}"
            )

        found_models = tuple(sorted(str(m) for m in pixels_df["model"].unique()))
        found_scenarios = tuple(sorted(str(s) for s in pixels_df["scenario"].unique()))
        found_periods = tuple(sorted(str(p) for p in pixels_df["period"].unique()))
        found_months = tuple(sorted(int(m) for m in pixels_df["month"].unique()))

        for label, actual, expected in (
            ("models", set(found_models), set(EXPECTED_MODELS)),
            ("scenarios", set(found_scenarios), set(SUPPORTED_SSPS)),
            ("periods", set(found_periods), set(EXPECTED_PERIODS)),
            ("months", set(found_months), set(EXPECTED_MONTHS)),
        ):
            missing_vals = expected - actual
            if missing_vals:
                raise ClimateDeploymentAssetIntegrityError(
                    f"Climate deployment asset missing required {label}: {sorted(missing_vals)}"
                )

        dataset_meta = manifest.get("dataset") or {}
        transform_vals = dataset_meta.get("global_transform")
        global_shape = dataset_meta.get("global_shape")
        if not isinstance(transform_vals, list) or len(transform_vals) != 6:
            raise ClimateDeploymentAssetIntegrityError(
                "Climate manifest missing valid 6-element dataset.global_transform."
            )
        if not isinstance(global_shape, list) or len(global_shape) != 2:
            raise ClimateDeploymentAssetIntegrityError(
                "Climate manifest missing valid 2-element dataset.global_shape."
            )

        self._manifest = manifest
        self._transform = tuple(float(v) for v in transform_vals)  # type: ignore[assignment]
        self._global_shape = (int(global_shape[0]), int(global_shape[1]))
        self._available_models = tuple(m for m in EXPECTED_MODELS if m in found_models)
        self._available_scenarios = tuple(s for s in SUPPORTED_SSPS if s in found_scenarios)
        self._available_periods = tuple(p for p in EXPECTED_PERIODS if p in found_periods)
        self._available_months = found_months

        # Build H3 r8 crosswalk lookup
        self._crosswalk = {
            str(cell_id): (int(row), int(col))
            for cell_id, row, col in zip(
                crosswalk_df["h3_cell_id"],
                crosswalk_df["native_row"],
                crosswalk_df["native_col"],
            )
        }

        # Build fast lookup index by (scenario, period, month, model) without per-element pd.isna overhead
        pixel_index: dict[
            tuple[str, str, int, str],
            dict[tuple[int, int], tuple[float | None, float | None, float | None]],
        ] = {}
        isfinite = math.isfinite
        scenarios_col = pixels_df["scenario"].astype(str).tolist()
        periods_col = pixels_df["period"].astype(str).tolist()
        months_col = pixels_df["month"].to_numpy(dtype=np.int64).tolist()
        models_col = pixels_df["model"].astype(str).tolist()
        rows_col = pixels_df["native_row"].to_numpy(dtype=np.int64).tolist()
        cols_col = pixels_df["native_col"].to_numpy(dtype=np.int64).tolist()
        tmax_col = pixels_df["tmax_c"].to_numpy(dtype=np.float64).tolist()
        tmin_col = pixels_df["tmin_c"].to_numpy(dtype=np.float64).tolist()
        prec_col = pixels_df["prec_mm"].to_numpy(dtype=np.float64).tolist()

        for sc, per, mo, mod, r, c, tmax, tmin, prec in zip(
            scenarios_col,
            periods_col,
            months_col,
            models_col,
            rows_col,
            cols_col,
            tmax_col,
            tmin_col,
            prec_col,
        ):
            key = (sc, per, mo, mod)
            cell_map = pixel_index.get(key)
            if cell_map is None:
                cell_map = {}
                pixel_index[key] = cell_map
            cell_map[(r, c)] = (
                tmax if isfinite(tmax) else None,
                tmin if isfinite(tmin) else None,
                prec if isfinite(prec) else None,
            )
        self._pixel_index = pixel_index

    def resolve_pixel_for_cell(
        self,
        *,
        h3_cell_id: str,
        centroid_latitude: float,
        centroid_longitude: float,
    ) -> tuple[int, int] | None:
        """Resolve native WorldClim (row, col) using exact crosswalk or affine transform."""
        mapped = self._crosswalk.get(h3_cell_id)
        if mapped is not None:
            return mapped

        # Affine transform: x = c + col * a, y = f + row * e (north-up, b=d=0)
        a, _b, c, _d, e, f = self._transform
        col = int(math.floor((centroid_longitude - c) / a))
        row = int(math.floor((centroid_latitude - f) / e))
        height, width = self._global_shape
        if 0 <= row < height and 0 <= col < width:
            return (row, col)
        return None

    def query_cells(
        self,
        *,
        cells: list[tuple[str, float, float]],
        scenario: str,
        period: str,
        month: int,
        model: str | None = None,
    ) -> dict[str, dict[str, PixelClimateStat]]:
        """Query tmax, tmin, prec for a list of (h3_cell_id, lat, lon) cells.

        Returns:
            {
                "tmax": {h3_cell_id: PixelClimateStat, ...},
                "tmin": {h3_cell_id: PixelClimateStat, ...},
                "prec": {h3_cell_id: PixelClimateStat, ...},
            }
        """
        normalized_model = (model or "").strip()
        is_ensemble = normalized_model.lower() in ENSEMBLE_MODEL_ALIASES

        if not is_ensemble:
            if normalized_model not in self._available_models:
                return {"tmax": {}, "tmin": {}, "prec": {}}
            target_models = (normalized_model,)
        else:
            target_models = self._available_models

        model_maps: list[
            tuple[str, dict[tuple[int, int], tuple[float | None, float | None, float | None]]]
        ] = []
        for gcm in target_models:
            cell_map = self._pixel_index.get((scenario, period, int(month), gcm))
            if cell_map is not None:
                model_maps.append((gcm, cell_map))

        if not model_maps:
            return {"tmax": {}, "tmin": {}, "prec": {}}

        results: dict[str, dict[str, PixelClimateStat]] = {
            "tmax": {},
            "tmin": {},
            "prec": {},
        }
        var_indices = (("tmax", 0), ("tmin", 1), ("prec", 2))
        # Deduplicate per native pixel (~197 pixels vs 4,752 H3 cells) since PixelClimateStat is frozen
        pixel_cache: dict[
            tuple[int, int],
            tuple[PixelClimateStat | None, PixelClimateStat | None, PixelClimateStat | None],
        ] = {}

        for cell_id, lat, lon in cells:
            rc = self.resolve_pixel_for_cell(
                h3_cell_id=cell_id,
                centroid_latitude=lat,
                centroid_longitude=lon,
            )
            if rc is None:
                continue

            cached_triple = pixel_cache.get(rc)
            if cached_triple is None:
                row, col = rc
                built: list[PixelClimateStat | None] = [None, None, None]
                for _var_name, idx in var_indices:
                    contributing_models: list[str] = []
                    values: list[float] = []
                    for gcm, cell_map in model_maps:
                        triple = cell_map.get(rc)
                        if triple is None:
                            continue
                        val = triple[idx]
                        if val is None or not math.isfinite(val):
                            continue
                        contributing_models.append(gcm)
                        values.append(val)

                    if not values:
                        continue

                    if not is_ensemble:
                        built[idx] = PixelClimateStat(
                            value=values[0],
                            native_row=row,
                            native_col=col,
                            model=contributing_models[0],
                            is_ensemble=False,
                            gcm_count=1,
                            models_used=(contributing_models[0],),
                        )
                    else:
                        n_vals = len(values)
                        if n_vals == 3:
                            a, b, c = sorted(values)
                            median_val = b
                            min_val = a
                            max_val = c
                            mean_val = (a + b + c) / 3.0
                        else:
                            arr = np.asarray(values, dtype=np.float64)
                            median_val = float(np.median(arr))
                            mean_val = float(np.mean(arr))
                            min_val = float(np.min(arr))
                            max_val = float(np.max(arr))
                        built[idx] = PixelClimateStat(
                            value=median_val,
                            native_row=row,
                            native_col=col,
                            model="ensemble_median",
                            is_ensemble=True,
                            ensemble_median=median_val,
                            ensemble_mean=mean_val,
                            ensemble_min=min_val,
                            ensemble_max=max_val,
                            gcm_count=n_vals,
                            models_used=tuple(contributing_models),
                        )
                cached_triple = (built[0], built[1], built[2])
                pixel_cache[rc] = cached_triple

            if cached_triple[0] is not None:
                results["tmax"][cell_id] = cached_triple[0]
            if cached_triple[1] is not None:
                results["tmin"][cell_id] = cached_triple[1]
            if cached_triple[2] is not None:
                results["prec"][cell_id] = cached_triple[2]

        return results


_STORE_LOCK = threading.Lock()
_STORE_SINGLETON: BengaluruClimateDeploymentStore | None = None


def get_bengaluru_climate_store(
    asset_dir: Path | None = None,
) -> BengaluruClimateDeploymentStore:
    """Return the verified singleton Bengaluru climate deployment store."""
    global _STORE_SINGLETON
    if asset_dir is not None:
        return BengaluruClimateDeploymentStore(asset_dir=asset_dir)
    if _STORE_SINGLETON is None:
        with _STORE_LOCK:
            if _STORE_SINGLETON is None:
                _STORE_SINGLETON = BengaluruClimateDeploymentStore()
    return _STORE_SINGLETON


def reset_bengaluru_climate_store() -> None:
    """Clear the singleton store (used in tests)."""
    global _STORE_SINGLETON
    with _STORE_LOCK:
        _STORE_SINGLETON = None
