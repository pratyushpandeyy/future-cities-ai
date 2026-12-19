"""Stage 6B — Standalone Deterministic Inference Helpers for Frozen Bengaluru LST Models.

Provides two strictly separated predictors:
  1. TrackANowcastingPredictor (12 features: Core 8 + Scene-Relative Optical 4)
     - Enforces the incoming-scene terrestrial optical median reference contract.
     - Never uses LST targets to compute optical references.
     - Never silently falls back to historical medians when scene coverage is inadequate.
  2. TrackBStaticPredictor (13 features: Core 8 + Copernicus GLO-30 Terrain 5)
     - Operates strictly without satellite optical imagery.
     - Intended as a static structural baseline for daytime Landsat ΔLST, NOT a
       causal intervention model or validated future-climate forecast.

These utilities are intentionally standalone and not wired into FastAPI routes yet.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from typing import Any, Sequence

from catboost import CatBoostRegressor
import numpy as np
import pandas as pd

DEFAULT_MODELS_ROOT = Path(__file__).resolve().parents[2] / "models" / "bengaluru_lst"
DEFAULT_TRACK_A_DIR = DEFAULT_MODELS_ROOT / "track_a_nowcasting_v1"
DEFAULT_TRACK_B_DIR = DEFAULT_MODELS_ROOT / "track_b_static_v1"

RAW_OPTICAL_INPUT_COLUMNS: tuple[str, ...] = (
    "ndvi_median",
    "ndbi_median",
    "mndwi_median",
    "albedo_median",
)

OPTICAL_TO_DELTA: dict[str, str] = {
    "ndvi_median": "delta_ndvi",
    "ndbi_median": "delta_ndbi",
    "mndwi_median": "delta_mndwi",
    "albedo_median": "delta_albedo",
}

FORBIDDEN_TARGET_COLUMNS: frozenset[str] = frozenset(
    {
        "lst_mean_c",
        "lst_median_c",
        "lst_std_c",
        "delta_lst_mean_c",
        "delta_lst_median_c",
        "scene_terrestrial_mean_baseline_c",
        "scene_terrestrial_median_baseline_c",
    },
)


class ModelArtifactIntegrityError(RuntimeError):
    """Raised when a frozen model binary or metadata fails checksum/schema checks."""


class InvalidInferenceInputError(ValueError):
    """Raised when inference inputs violate the frozen feature schema."""


class InsufficientSceneCoverageError(ValueError):
    """Raised when an incoming Landsat scene lacks sufficient terrestrial optical coverage."""


@dataclass(frozen=True)
class InferenceResult:
    status: str
    model_name: str
    model_version: str
    model_sha256: str
    predictions: pd.DataFrame | None
    metadata: dict[str, Any]
    disclaimers: list[str]


def compute_file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def load_and_verify_frozen_artifact(
    model_dir: Path,
) -> tuple[CatBoostRegressor, dict[str, Any], dict[str, Any]]:
    """Load frozen CatBoost binary, feature schema, and model card, verifying SHA-256."""
    model_dir = Path(model_dir)
    model_path = model_dir / "model.cbm"
    schema_path = model_dir / "feature_schema.json"
    card_path = model_dir / "model_card.json"

    for p in (model_path, schema_path, card_path):
        if not p.exists():
            raise ModelArtifactIntegrityError(f"Missing frozen artefact file: {p}")

    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    card = json.loads(card_path.read_text(encoding="utf-8"))

    expected_sha = str(card.get("artifact", {}).get("model_binary_sha256", ""))
    actual_sha = compute_file_sha256(model_path)
    if not expected_sha or expected_sha != actual_sha:
        raise ModelArtifactIntegrityError(
            f"SHA-256 mismatch for {model_path}: expected {expected_sha}, got {actual_sha}"
        )

    model = CatBoostRegressor()
    model.load_model(str(model_path))

    # Verify CatBoost internal feature names match frozen schema order exactly
    model_feats = list(model.feature_names_)
    schema_feats = list(schema["model_features"])
    if model_feats != schema_feats:
        raise ModelArtifactIntegrityError(
            f"Model feature order {model_feats} does not match feature_schema.json {schema_feats}"
        )

    return model, schema, card


class TrackANowcastingPredictor:
    """Deterministic inference helper for Track A (12-feature satellite-backed nowcasting).

    Enforces the incoming-scene terrestrial optical median reference contract:
      delta_X = cell_X - median_terrestrial(X | incoming_scene)
    """

    def __init__(self, model_dir: Path = DEFAULT_TRACK_A_DIR) -> None:
        self.model_dir = Path(model_dir)
        self.model, self.schema, self.card = load_and_verify_frozen_artifact(self.model_dir)
        self.model_features: list[str] = list(self.schema["model_features"])
        self.core_features: list[str] = list(self.schema["core_features"])
        self.raw_optical_columns: list[str] = list(self.schema["required_raw_optical_columns"])
        contract = self.schema["scene_reference_contract"]
        self.default_min_terrestrial_cells: int = int(contract["min_terrestrial_cells"])
        self.default_min_terrestrial_coverage: float = float(contract["min_terrestrial_coverage_fraction"])
        self.default_min_optical_valid_pixel_fraction: float = float(contract["min_optical_valid_pixel_fraction"])

    def predict_scene(
        self,
        scene_df: pd.DataFrame,
        *,
        scene_id: str | None = None,
        min_terrestrial_cells: int | None = None,
        min_terrestrial_coverage_fraction: float | None = None,
        strict: bool = True,
        reject_unexpected_columns: bool = False,
    ) -> InferenceResult:
        """Compute incoming-scene terrestrial optical medians, derive delta_* features, and predict ΔLST."""
        if scene_df is None or len(scene_df) == 0:
            raise InvalidInferenceInputError("Input scene_df must contain at least one H3 cell row.")

        required_cols = set(self.core_features) | set(self.raw_optical_columns) | {"h3_cell_id"}
        missing = sorted(required_cols - set(scene_df.columns))
        if missing:
            raise InvalidInferenceInputError(f"Track A missing required input columns: {missing}")

        if reject_unexpected_columns:
            allowed = required_cols | {
                "scene_id",
                "is_terrestrial_baseline_cell",
                "optical_valid_pixel_fraction",
            }
            unexpected = sorted(set(scene_df.columns) - allowed)
            if unexpected:
                raise InvalidInferenceInputError(f"Unexpected columns in Track A input: {unexpected}")

        if scene_df["h3_cell_id"].duplicated().any():
            raise InvalidInferenceInputError("Input scene_df contains duplicate h3_cell_id rows for a single scene.")

        # Never touch any LST target columns even if present in caller DataFrame
        work = scene_df.drop(columns=[c for c in FORBIDDEN_TARGET_COLUMNS if c in scene_df.columns]).copy()

        # Identify terrestrial baseline cells identically to Stage 1B/2A/5A
        if "is_terrestrial_baseline_cell" in work.columns:
            is_terr = work["is_terrestrial_baseline_cell"].astype(bool).to_numpy()
        else:
            # Canonical Stage 1B rule: terrestrial cell has water_fraction < 0.20
            is_terr = (work["water_fraction"].to_numpy(dtype=np.float64) < 0.20)

        if "optical_valid_pixel_fraction" in work.columns:
            opt_px_ok = (
                work["optical_valid_pixel_fraction"].to_numpy(dtype=np.float64)
                >= self.default_min_optical_valid_pixel_fraction
            )
        else:
            opt_px_ok = np.ones(len(work), dtype=bool)

        opt_mat = work[self.raw_optical_columns].to_numpy(dtype=np.float64)
        opt_finite = np.all(np.isfinite(opt_mat), axis=1)
        valid_terr_mask = is_terr & opt_px_ok & opt_finite

        total_terr_cells = int(is_terr.sum())
        valid_terr_cells = int(valid_terr_mask.sum())
        terr_cov_frac = (valid_terr_cells / total_terr_cells) if total_terr_cells > 0 else 0.0

        req_cells = (
            self.default_min_terrestrial_cells if min_terrestrial_cells is None else int(min_terrestrial_cells)
        )
        req_cov = (
            self.default_min_terrestrial_coverage
            if min_terrestrial_coverage_fraction is None
            else float(min_terrestrial_coverage_fraction)
        )

        if valid_terr_cells < req_cells or terr_cov_frac < req_cov:
            msg = (
                f"Insufficient incoming-scene terrestrial optical coverage for Track A inference: "
                f"valid_terrestrial_cells={valid_terr_cells} (required >= {req_cells}), "
                f"coverage_fraction={terr_cov_frac:.4f} (required >= {req_cov:.2f}). "
                f"Track A refuses to silently substitute historical medians."
            )
            if strict:
                raise InsufficientSceneCoverageError(msg)
            return InferenceResult(
                status="unavailable_insufficient_scene_coverage",
                model_name=str(self.card["model_name"]),
                model_version=str(self.card["model_version"]),
                model_sha256=str(self.card["artifact"]["model_binary_sha256"]),
                predictions=None,
                metadata={
                    "scene_id": scene_id,
                    "reason": msg,
                    "total_terrestrial_cells": total_terr_cells,
                    "valid_terrestrial_cells": valid_terr_cells,
                    "terrestrial_coverage_fraction": round(terr_cov_frac, 6),
                },
                disclaimers=list(self.card["disclaimers"]),
            )

        # Compute incoming-scene terrestrial reference medians (strictly from valid terrestrial cells)
        scene_refs: dict[str, float] = {}
        for col in self.raw_optical_columns:
            ref_med = float(np.median(work.loc[valid_terr_mask, col].to_numpy(dtype=np.float64)))
            scene_refs[col] = round(ref_med, 6)
            delta_col = OPTICAL_TO_DELTA[col]
            work[delta_col] = work[col].to_numpy(dtype=np.float64) - ref_med

        # Reject non-finite values in non-nullable core features (only log1p_population_density may be NaN)
        for col in self.core_features:
            if col == "log1p_population_density_per_km2":
                continue
            vals = work[col].to_numpy(dtype=np.float64)
            if np.any(~np.isfinite(vals)):
                raise InvalidInferenceInputError(f"Non-finite values found in required non-nullable feature '{col}'.")

        X = work[self.model_features].astype(np.float64)
        preds = self.model.predict(X)
        # Mask cells with missing optical data as NaN predictions (never fabricate)
        preds = np.where(opt_finite, preds, np.nan)

        out_df = pd.DataFrame(
            {
                "h3_cell_id": work["h3_cell_id"].astype(str).to_numpy(),
                "is_terrestrial_baseline_cell": is_terr,
                "predicted_delta_lst_median_c": np.round(preds, 4),
            },
            index=work.index,
        )

        return InferenceResult(
            status="ok",
            model_name=str(self.card["model_name"]),
            model_version=str(self.card["model_version"]),
            model_sha256=str(self.card["artifact"]["model_binary_sha256"]),
            predictions=out_df,
            metadata={
                "scene_id": scene_id,
                "n_rows": int(len(out_df)),
                "n_valid_predictions": int(np.isfinite(preds).sum()),
                "total_terrestrial_cells": total_terr_cells,
                "valid_terrestrial_cells": valid_terr_cells,
                "terrestrial_coverage_fraction": round(terr_cov_frac, 6),
                "scene_terrestrial_optical_medians": scene_refs,
                "feature_order": self.model_features,
            },
            disclaimers=list(self.card["disclaimers"]),
        )


class TrackBStaticPredictor:
    """Deterministic inference helper for Track B (13-feature static structural baseline).

    Operates strictly without any satellite optical imagery.
    """

    def __init__(self, model_dir: Path = DEFAULT_TRACK_B_DIR) -> None:
        self.model_dir = Path(model_dir)
        self.model, self.schema, self.card = load_and_verify_frozen_artifact(self.model_dir)
        self.model_features: list[str] = list(self.schema["model_features"])

    def predict(
        self,
        cells_df: pd.DataFrame,
        *,
        reject_unexpected_columns: bool = False,
    ) -> InferenceResult:
        if cells_df is None or len(cells_df) == 0:
            raise InvalidInferenceInputError("Input cells_df must contain at least one H3 cell row.")

        required_cols = set(self.model_features) | {"h3_cell_id"}
        missing = sorted(required_cols - set(cells_df.columns))
        if missing:
            raise InvalidInferenceInputError(f"Track B missing required input columns: {missing}")

        if reject_unexpected_columns:
            unexpected = sorted(set(cells_df.columns) - required_cols)
            if unexpected:
                raise InvalidInferenceInputError(f"Unexpected columns in Track B input: {unexpected}")

        # Verify non-nullable features are finite (only log1p_population_density_per_km2 allows native NaN)
        for col in self.model_features:
            if col == "log1p_population_density_per_km2":
                continue
            vals = cells_df[col].to_numpy(dtype=np.float64)
            if np.any(~np.isfinite(vals)):
                raise InvalidInferenceInputError(f"Non-finite values found in required Track B feature '{col}'.")

        X = cells_df[self.model_features].astype(np.float64)
        preds = self.model.predict(X)

        out_df = pd.DataFrame(
            {
                "h3_cell_id": cells_df["h3_cell_id"].astype(str).to_numpy(),
                "predicted_delta_lst_median_c": np.round(preds, 4),
            },
            index=cells_df.index,
        )

        return InferenceResult(
            status="ok",
            model_name=str(self.card["model_name"]),
            model_version=str(self.card["model_version"]),
            model_sha256=str(self.card["artifact"]["model_binary_sha256"]),
            predictions=out_df,
            metadata={
                "n_rows": int(len(out_df)),
                "n_valid_predictions": int(np.isfinite(preds).sum()),
                "uses_satellite_optical_inputs": False,
                "feature_order": self.model_features,
            },
            disclaimers=list(self.card["disclaimers"]),
        )
