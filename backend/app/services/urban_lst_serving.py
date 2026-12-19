"""Stage 7 — Reusable FastAPI Serving Layer for Frozen Bengaluru LST Models.

Wraps the Stage 6B frozen inference helpers (`TrackANowcastingPredictor` and
`TrackBStaticPredictor`) in a thread-safe singleton service that:
  - Loads and checksum-verifies frozen `.cbm` binaries once (never per request).
  - Precomputes and caches Track B (`track_b_static_v1`) predictions across all
    4,702 eligible terrestrial Bengaluru H3 r8 cells from the static feature store,
    keeping Stage 5B 2D morphology strictly separated as optional descriptive context.
  - Enforces Track A (`track_a_nowcasting_v1`) incoming-scene optical reference
    contracts (`water_fraction < 0.20`, coverage thresholds, zero LST leakage,
    no silent historical fallback).
  - Centralizes explicit Track A vs. Track B routing and fallback reporting.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import threading
from typing import Any, Literal, Sequence

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field

from app.services.urban_lst_features import CORE_ML_FEATURES
from app.services.urban_lst_inference import (
    DEFAULT_TRACK_A_DIR,
    DEFAULT_TRACK_B_DIR,
    FORBIDDEN_TARGET_COLUMNS,
    InsufficientSceneCoverageError,
    InvalidInferenceInputError,
    ModelArtifactIntegrityError,
    RAW_OPTICAL_INPUT_COLUMNS,
    TrackANowcastingPredictor,
    TrackBStaticPredictor,
    compute_file_sha256,
)
from app.services.urban_lst_morphology import (
    DEFAULT_STAGE5B_ML_DIR,
    MORPHOLOGY_ML_FEATURES,
)
from app.services.urban_lst_terrain import TERRAIN_ML_FEATURES

ModelTrackLiteral = Literal["auto", "track_a_nowcasting_v1", "track_b_static_v1"]

TARGET_DEFINITION_TEXT = (
    "Daytime Landsat 8/9 land-surface temperature anomaly (ΔLST, °C, scene-relative "
    "to Bengaluru terrestrial median at ~10:30 AM local solar time, ~100 m native TIRS "
    "resampled to 30 m and aggregated to H3 r8). NOT 2-metre air temperature, UTCI, "
    "or human thermal comfort."
)

DEFAULT_DEPLOYMENT_STATIC_DIR = (
    Path(__file__).resolve().parents[2] / "data" / "deployment" / "bengaluru_lst"
)
DEFAULT_STATIC_MANIFEST_FILENAME = "bengaluru_static_h3_r8_v1_manifest.json"

DEFAULT_CACHED_SCENES_PARQUET = (
    DEFAULT_STAGE5B_ML_DIR / "bengaluru_lst_ml_dataset_r8_stage5b.parquet"
)

SUPPORTED_LOCATION_ALIASES: frozenset[str] = frozenset(
    {"bengaluru", "bangalore", "bengaluru urban", "bengaluru, india", "bangalore, india"}
)


class DeploymentAssetIntegrityError(RuntimeError):
    """Raised when the packaged static deployment Parquet or manifest is missing or corrupt."""


# ---------------------------------------------------------------------------
# Pydantic Schemas (API Request / Response Contracts)
# ---------------------------------------------------------------------------


class DescriptiveMorphologyContext(BaseModel):
    """Descriptive 2D urban morphology context (NOT used as Track B ML inputs)."""

    building_footprint_coverage_fraction: float | None = None
    building_count_density_per_km2: float | None = None
    mean_building_footprint_area_m2: float | None = None
    median_building_footprint_area_m2: float | None = None
    building_area_iqr_m2: float | None = None
    road_length_density_km_per_km2: float | None = None
    major_road_length_density_km_per_km2: float | None = None
    intersection_density_per_km2: float | None = None
    completeness_flag: str | None = None
    note: str = (
        "Descriptive contextual layer only (2026 Microsoft Buildings + OSM Roads); "
        "excluded from Track B ML predictions."
    )


class UrbanLstCellPrediction(BaseModel):
    h3_index: str
    centroid_latitude: float | None = None
    centroid_longitude: float | None = None
    predicted_delta_lst_c: float | None = None
    status: str
    model_track: str
    model_version: str
    target_definition: str
    scene_id: str | None = None
    acquisition_date: str | None = None
    fallback_reason: str | None = None
    dominant_land_cover: str | None = None
    descriptive_morphology: DescriptiveMorphologyContext | None = None


class UrbanLstPredictionResponse(BaseModel):
    location: str
    h3_resolution: int = 8
    requested_track: str
    model_track: str
    model_version: str
    model_sha256: str | None = None
    status: str
    fallback_reason: str | None = None
    prediction_timestamp_utc: str
    target_definition: str = TARGET_DEFINITION_TEXT
    scene_id: str | None = None
    acquisition_date: str | None = None
    scene_reference_metadata: dict[str, Any] | None = None
    feature_provenance: dict[str, Any]
    disclaimers: list[str]
    total_returned: int
    valid_predictions: int
    unavailable_cells: int
    predictions: list[UrbanLstCellPrediction]


class IncomingSceneCellOpticalInput(BaseModel):
    h3_index: str = Field(min_length=5, max_length=32)
    ndvi_median: float | None = None
    ndbi_median: float | None = None
    mndwi_median: float | None = None
    albedo_median: float | None = None
    optical_valid_pixel_fraction: float | None = Field(default=None, ge=0.0, le=1.0)
    is_terrestrial_baseline_cell: bool | None = None
    # Optional inline Core-8 overrides (if omitted, joined from Bengaluru static store)
    tree_cover_fraction: float | None = None
    built_up_fraction: float | None = None
    cropland_fraction: float | None = None
    grassland_fraction: float | None = None
    shrubland_fraction: float | None = None
    bare_land_fraction: float | None = None
    water_fraction: float | None = None
    log1p_population_density_per_km2: float | None = None


class IncomingScenePredictionRequest(BaseModel):
    scene_id: str = Field(min_length=1, max_length=128)
    acquisition_date: str = Field(min_length=4, max_length=32)
    cells: list[IncomingSceneCellOpticalInput] = Field(min_length=1)
    requested_track: ModelTrackLiteral = "auto"
    allow_fallback: bool = True
    h3_indices: list[str] | None = None
    include_descriptive_morphology: bool = False
    min_terrestrial_cells: int | None = Field(default=None, ge=1)
    min_terrestrial_coverage_fraction: float | None = Field(default=None, ge=0.0, le=1.0)


class ModelTrackMetadataSummary(BaseModel):
    model_track: str
    model_name: str
    model_version: str
    feature_schema_version: str
    model_sha256: str
    feature_count: int
    features: list[str]
    requires_incoming_optical_scene: bool
    target_definition: str
    validation_summary: dict[str, Any]
    disclaimers: list[str]


class UrbanLstModelsMetadataResponse(BaseModel):
    service_status: str
    city: str = "bengaluru"
    h3_resolution: int = 8
    static_feature_store_available: bool
    eligible_terrestrial_cells: int
    water_heavy_cells_excluded: int
    cached_landsat_scenes_available: int
    available_scene_ids: list[str]
    live_satellite_ingestion_note: str
    tracks: list[ModelTrackMetadataSummary]


# ---------------------------------------------------------------------------
# Reusable Singleton Serving Service
# ---------------------------------------------------------------------------


def _clean_float(val: Any) -> float | None:
    if val is None:
        return None
    f = float(val)
    return None if not np.isfinite(f) else round(f, 6)


class UrbanLstModelService:
    """Thread-safe reusable service wrapping frozen Track A and Track B CatBoost models."""

    def __init__(
        self,
        *,
        track_a_dir: Path = DEFAULT_TRACK_A_DIR,
        track_b_dir: Path = DEFAULT_TRACK_B_DIR,
        static_deployment_dir: Path = DEFAULT_DEPLOYMENT_STATIC_DIR,
        cached_scenes_parquet: Path | None = DEFAULT_CACHED_SCENES_PARQUET,
    ) -> None:
        self.track_a_dir = Path(track_a_dir)
        self.track_b_dir = Path(track_b_dir)
        self.static_deployment_dir = Path(static_deployment_dir)
        self.cached_scenes_parquet = Path(cached_scenes_parquet) if cached_scenes_parquet is not None else None

        # Load & checksum-verify both frozen models once at initialization
        self.track_a = TrackANowcastingPredictor(self.track_a_dir)
        self.track_b = TrackBStaticPredictor(self.track_b_dir)

        self._lock = threading.Lock()
        self._static_manifest: dict[str, Any] = {}
        self._static_cells_df: pd.DataFrame | None = None
        self._static_lookup: dict[str, dict[str, Any]] = {}
        self._track_b_pred_cache: dict[str, dict[str, Any]] = {}
        self._track_a_scene_cache: dict[str, dict[str, Any]] = {}
        self._available_scenes: dict[str, str] = {}  # scene_id -> acquisition_date
        self._eligible_terrestrial_count: int = 0
        self._water_heavy_count: int = 0

        self._load_deployment_static_store_and_precompute_track_b()
        self._discover_optional_cached_scenes()

    def _load_deployment_static_store_and_precompute_track_b(self) -> None:
        """Load and checksum-verify the packaged deployment static H3 r8 Parquet (no cache fallback)."""
        manifest_path = self.static_deployment_dir / DEFAULT_STATIC_MANIFEST_FILENAME
        if not manifest_path.exists():
            raise DeploymentAssetIntegrityError(
                f"Missing Bengaluru static deployment manifest: {manifest_path}. "
                f"Refusing to fall back to experimental cache."
            )

        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise DeploymentAssetIntegrityError(
                f"Failed to parse static deployment manifest {manifest_path}: {exc}"
            ) from exc

        asset_filename = str(manifest.get("asset_filename", ""))
        expected_sha = str(manifest.get("asset_sha256", ""))
        asset_path = self.static_deployment_dir / asset_filename
        if not asset_filename or not asset_path.exists():
            raise DeploymentAssetIntegrityError(
                f"Missing Bengaluru static deployment Parquet: {asset_path}"
            )

        actual_sha = compute_file_sha256(asset_path)
        if not expected_sha or actual_sha != expected_sha:
            raise DeploymentAssetIntegrityError(
                f"SHA-256 mismatch for deployment asset {asset_path}: "
                f"expected {expected_sha}, got {actual_sha}"
            )

        expected_schema_ver = str(self.track_b.schema["schema_version"])
        asset_schema_ver = str(manifest.get("feature_schema_version", ""))
        if asset_schema_ver != expected_schema_ver:
            raise DeploymentAssetIntegrityError(
                f"Deployment asset schema version '{asset_schema_ver}' does not match "
                f"frozen Track B schema '{expected_schema_ver}'."
            )

        static_df = pd.read_parquet(asset_path)
        if int(len(static_df)) != int(manifest.get("total_rows", -1)):
            raise DeploymentAssetIntegrityError(
                f"Deployment asset row count {len(static_df)} != manifest total_rows {manifest.get('total_rows')}"
            )
        if static_df["h3_cell_id"].duplicated().any():
            raise DeploymentAssetIntegrityError("Deployment asset contains duplicate h3_cell_id rows.")
        if "h3_resolution" in static_df.columns and set(static_df["h3_resolution"].unique()) != {8}:
            raise DeploymentAssetIntegrityError(
                f"Deployment asset contains unexpected h3_resolution values: {static_df['h3_resolution'].unique()}"
            )
        forbidden = sorted(set(static_df.columns) & FORBIDDEN_TARGET_COLUMNS)
        if forbidden:
            raise DeploymentAssetIntegrityError(
                f"Deployment asset unexpectedly contains forbidden LST target columns: {forbidden}"
            )
        missing_feats = [f for f in self.track_b.model_features if f not in static_df.columns]
        if missing_feats:
            raise DeploymentAssetIntegrityError(
                f"Deployment asset missing required Track B features: {missing_feats}"
            )

        self._static_manifest = manifest
        self._static_cells_df = static_df

        terr_mask = static_df["is_terrestrial_baseline_cell"].astype(bool).to_numpy()
        non_nullable_feats = [
            f for f in self.track_b.model_features if f != "log1p_population_density_per_km2"
        ]
        feats_finite = np.all(
            np.isfinite(static_df[non_nullable_feats].to_numpy(dtype=np.float64)),
            axis=1,
        )
        predictable_mask = terr_mask & feats_finite

        self._eligible_terrestrial_count = int(predictable_mask.sum())
        self._water_heavy_count = int((~terr_mask).sum())

        # Precompute Track B predictions once across all eligible terrestrial H3 cells
        # (only the exact 13 Track B model features are passed — never morphology!)
        if predictable_mask.any():
            pred_input = static_df.loc[predictable_mask, ["h3_cell_id", *self.track_b.model_features]]
            res_b = self.track_b.predict(pred_input)
            assert res_b.predictions is not None
            pred_map = dict(
                zip(
                    res_b.predictions["h3_cell_id"].astype(str),
                    res_b.predictions["predicted_delta_lst_median_c"].astype(float),
                )
            )
        else:
            pred_map = {}

        for idx, rec in enumerate(static_df.to_dict(orient="records")):
            cid = str(rec["h3_cell_id"])
            is_terr = bool(terr_mask[idx])
            has_feats = bool(feats_finite[idx])
            self._static_lookup[cid] = rec
            if not is_terr:
                c_status = "unavailable_water_heavy"
                p_val = None
            elif not has_feats or cid not in pred_map:
                c_status = "unavailable_missing_features"
                p_val = None
            else:
                c_status = "ok"
                p_val = round(float(pred_map[cid]), 4)

            self._track_b_pred_cache[cid] = {
                "h3_index": cid,
                "centroid_latitude": _clean_float(rec.get("centroid_latitude")),
                "centroid_longitude": _clean_float(rec.get("centroid_longitude")),
                "dominant_land_cover": str(rec.get("dominant_land_cover")) if rec.get("dominant_land_cover") is not None else None,
                "is_terrestrial": is_terr,
                "predicted_delta_lst_c": p_val,
                "status": c_status,
            }

    def _discover_optional_cached_scenes(self) -> None:
        """Discover optional local historical Landsat scenes if present (never required for startup)."""
        if self.cached_scenes_parquet is None or not self.cached_scenes_parquet.exists():
            return
        scene_dates = (
            pd.read_parquet(self.cached_scenes_parquet, columns=["scene_id", "acquisition_date"])
            .drop_duplicates("scene_id")
            .sort_values("acquisition_date")
        )
        self._available_scenes = {
            str(r.scene_id): str(r.acquisition_date)
            for r in scene_dates.itertuples(index=False)
        }

    def _build_morphology_context(self, cid: str) -> DescriptiveMorphologyContext | None:
        rec = self._static_lookup.get(cid)
        if rec is None:
            return None
        return DescriptiveMorphologyContext(
            building_footprint_coverage_fraction=_clean_float(rec.get("building_footprint_coverage_fraction")),
            building_count_density_per_km2=_clean_float(rec.get("building_count_density_per_km2")),
            mean_building_footprint_area_m2=_clean_float(rec.get("mean_building_footprint_area_m2")),
            median_building_footprint_area_m2=_clean_float(rec.get("median_building_footprint_area_m2")),
            building_area_iqr_m2=_clean_float(rec.get("building_area_iqr_m2")),
            road_length_density_km_per_km2=_clean_float(rec.get("road_length_density_km_per_km2")),
            major_road_length_density_km_per_km2=_clean_float(rec.get("major_road_length_density_km_per_km2")),
            intersection_density_per_km2=_clean_float(rec.get("intersection_density_per_km2")),
            completeness_flag=(
                str(rec["morphology_completeness_flag"])
                if rec.get("morphology_completeness_flag") is not None
                else None
            ),
        )

    def get_models_metadata(self) -> UrbanLstModelsMetadataResponse:
        tracks = []
        for track_id, predictor, req_opt in [
            ("track_a_nowcasting_v1", self.track_a, True),
            ("track_b_static_v1", self.track_b, False),
        ]:
            card = predictor.card
            val_sum = {
                k: v["pooled"]
                for k, v in card.get("validation_metrics", {}).items()
                if isinstance(v, dict) and "pooled" in v
            }
            tracks.append(
                ModelTrackMetadataSummary(
                    model_track=track_id,
                    model_name=str(card["model_name"]),
                    model_version=str(card["model_version"]),
                    feature_schema_version=str(card.get("feature_schema_version", predictor.schema["schema_version"])),
                    model_sha256=str(card["artifact"]["model_binary_sha256"]),
                    feature_count=len(predictor.model_features),
                    features=list(predictor.model_features),
                    requires_incoming_optical_scene=req_opt,
                    target_definition=TARGET_DEFINITION_TEXT,
                    validation_summary=val_sum,
                    disclaimers=list(card["disclaimers"]),
                ),
            )

        return UrbanLstModelsMetadataResponse(
            service_status="ready",
            static_feature_store_available=self._static_cells_df is not None,
            eligible_terrestrial_cells=self._eligible_terrestrial_count,
            water_heavy_cells_excluded=self._water_heavy_count,
            cached_landsat_scenes_available=len(self._available_scenes),
            available_scene_ids=list(self._available_scenes.keys()),
            live_satellite_ingestion_note=(
                "Live Planetary Computer COG downloads are intentionally decoupled from synchronous "
                "HTTP requests. Use offline batch extraction (`prepare_bengaluru_landsat_optical.py`) "
                "or submit pre-aggregated H3 r8 scene optical observations to POST /api/urban-lst/predict-scene."
            ),
            tracks=tracks,
        )

    def _select_target_h3_indices(
        self,
        *,
        h3_indices: Sequence[str] | None = None,
        bbox: tuple[float, float, float, float] | None = None,
        limit: int | None = None,
    ) -> list[str]:
        if h3_indices is not None:
            # Preserve caller order, deduplicated
            seen: set[str] = set()
            ordered = []
            for cid in h3_indices:
                s = str(cid).strip()
                if s and s not in seen:
                    seen.add(s)
                    ordered.append(s)
            return ordered[:limit] if limit is not None else ordered

        # Filter from static lookup
        candidates = list(self._track_b_pred_cache.keys())
        if bbox is not None:
            min_lon, min_lat, max_lon, max_lat = bbox
            filtered = []
            for cid in candidates:
                entry = self._track_b_pred_cache[cid]
                lat = entry["centroid_latitude"]
                lon = entry["centroid_longitude"]
                if lat is not None and lon is not None and (min_lon <= lon <= max_lon) and (min_lat <= lat <= max_lat):
                    filtered.append(cid)
            candidates = filtered

        candidates.sort()
        return candidates[:limit] if limit is not None else candidates

    def _serve_track_b(
        self,
        *,
        location: str,
        requested_track: str,
        h3_indices: Sequence[str] | None,
        bbox: tuple[float, float, float, float] | None,
        limit: int | None,
        include_descriptive_morphology: bool,
        fallback_reason: str | None = None,
    ) -> UrbanLstPredictionResponse:
        target_ids = self._select_target_h3_indices(h3_indices=h3_indices, bbox=bbox, limit=limit)
        now_utc = datetime.now(timezone.utc).isoformat()
        status = "fallback_to_static" if fallback_reason else "ok"

        preds: list[UrbanLstCellPrediction] = []
        valid_n = 0
        unavail_n = 0
        for cid in target_ids:
            entry = self._track_b_pred_cache.get(cid)
            if entry is None:
                unavail_n += 1
                preds.append(
                    UrbanLstCellPrediction(
                        h3_index=cid,
                        predicted_delta_lst_c=None,
                        status="unavailable_missing_features",
                        model_track="track_b_static_v1",
                        model_version=str(self.track_b.card["model_version"]),
                        target_definition=TARGET_DEFINITION_TEXT,
                        fallback_reason=fallback_reason,
                    ),
                )
            else:
                if entry["predicted_delta_lst_c"] is not None:
                    valid_n += 1
                else:
                    unavail_n += 1
                preds.append(
                    UrbanLstCellPrediction(
                        h3_index=cid,
                        centroid_latitude=entry["centroid_latitude"],
                        centroid_longitude=entry["centroid_longitude"],
                        predicted_delta_lst_c=entry["predicted_delta_lst_c"],
                        status=entry["status"],
                        model_track="track_b_static_v1",
                        model_version=str(self.track_b.card["model_version"]),
                        target_definition=TARGET_DEFINITION_TEXT,
                        fallback_reason=fallback_reason,
                        dominant_land_cover=entry["dominant_land_cover"],
                        descriptive_morphology=(
                            self._build_morphology_context(cid) if include_descriptive_morphology else None
                        ),
                    ),
                )

        return UrbanLstPredictionResponse(
            location=location,
            requested_track=requested_track,
            model_track="track_b_static_v1",
            model_version=str(self.track_b.card["model_version"]),
            model_sha256=str(self.track_b.card["artifact"]["model_binary_sha256"]),
            status=status,
            fallback_reason=fallback_reason,
            prediction_timestamp_utc=now_utc,
            feature_provenance={
                "feature_schema_version": str(self.track_b.schema["schema_version"]),
                "features": list(self.track_b.model_features),
                "sources": ["ESA WorldCover 2021 (10m)", "WorldPop 2020 (100m)", "Copernicus DEM GLO-30 (30m)"],
                "uses_satellite_optical_inputs": False,
                "cached_static_predictions": True,
            },
            disclaimers=list(self.track_b.card["disclaimers"]),
            total_returned=len(preds),
            valid_predictions=valid_n,
            unavailable_cells=unavail_n,
            predictions=preds,
        )

    def _get_or_compute_cached_scene_track_a(self, scene_id: str) -> dict[str, Any]:
        with self._lock:
            if scene_id in self._track_a_scene_cache:
                return self._track_a_scene_cache[scene_id]

        if self.cached_scenes_parquet is None or not self.cached_scenes_parquet.exists():
            raise InsufficientSceneCoverageError(
                f"Optional local historical scene cache not available; cannot load cached scene '{scene_id}'. "
                f"Submit incoming optical scene features to POST /api/urban-lst/predict-scene instead."
            )

        scene_df = pd.read_parquet(
            self.cached_scenes_parquet,
            filters=[("scene_id", "==", scene_id)],
        )
        if len(scene_df) == 0:
            raise InsufficientSceneCoverageError(f"Requested scene_id '{scene_id}' not found in Bengaluru scene cache.")

        acq_date = str(scene_df["acquisition_date"].iloc[0])
        res = self.track_a.predict_scene(scene_df, scene_id=scene_id, strict=True)
        assert res.predictions is not None
        pred_map = dict(
            zip(
                res.predictions["h3_cell_id"].astype(str),
                res.predictions["predicted_delta_lst_median_c"],
            )
        )
        terr_map = dict(
            zip(
                res.predictions["h3_cell_id"].astype(str),
                res.predictions["is_terrestrial_baseline_cell"].astype(bool),
            )
        )
        cached_entry = {
            "scene_id": scene_id,
            "acquisition_date": acq_date,
            "metadata": res.metadata,
            "pred_map": pred_map,
            "terr_map": terr_map,
        }
        with self._lock:
            self._track_a_scene_cache[scene_id] = cached_entry
        return cached_entry

    def get_predictions(
        self,
        *,
        location: str = "bengaluru",
        requested_track: ModelTrackLiteral = "auto",
        scene_id: str | None = None,
        h3_indices: Sequence[str] | None = None,
        bbox: tuple[float, float, float, float] | None = None,
        limit: int | None = 500,
        include_descriptive_morphology: bool = False,
        allow_fallback: bool = True,
    ) -> UrbanLstPredictionResponse:
        loc_norm = location.strip().lower()
        if loc_norm not in SUPPORTED_LOCATION_ALIASES:
            raise InvalidInferenceInputError(
                f"Frozen LST models are calibrated strictly for Bengaluru (got location='{location}')."
            )

        # Explicit Track B request
        if requested_track == "track_b_static_v1":
            return self._serve_track_b(
                location=location,
                requested_track=requested_track,
                h3_indices=h3_indices,
                bbox=bbox,
                limit=limit,
                include_descriptive_morphology=include_descriptive_morphology,
                fallback_reason=None,
            )

        # Auto or Explicit Track A request
        if scene_id is None:
            reason = "No incoming or cached satellite optical scene_id provided for Track A."
            if requested_track == "auto" and allow_fallback:
                return self._serve_track_b(
                    location=location,
                    requested_track=requested_track,
                    h3_indices=h3_indices,
                    bbox=bbox,
                    limit=limit,
                    include_descriptive_morphology=include_descriptive_morphology,
                    fallback_reason=reason,
                )
            return UrbanLstPredictionResponse(
                location=location,
                requested_track=requested_track,
                model_track="track_a_nowcasting_v1",
                model_version=str(self.track_a.card["model_version"]),
                model_sha256=str(self.track_a.card["artifact"]["model_binary_sha256"]),
                status="unavailable_no_optical_scene",
                fallback_reason=reason,
                prediction_timestamp_utc=datetime.now(timezone.utc).isoformat(),
                feature_provenance={
                    "feature_schema_version": str(self.track_a.schema["schema_version"]),
                    "features": list(self.track_a.model_features),
                    "requires_incoming_optical_scene": True,
                },
                disclaimers=list(self.track_a.card["disclaimers"]),
                total_returned=0,
                valid_predictions=0,
                unavailable_cells=0,
                predictions=[],
            )

        # Try serving Track A from cached scene
        try:
            scene_bundle = self._get_or_compute_cached_scene_track_a(scene_id)
        except InsufficientSceneCoverageError as exc:
            if requested_track == "auto" and allow_fallback:
                return self._serve_track_b(
                    location=location,
                    requested_track=requested_track,
                    h3_indices=h3_indices,
                    bbox=bbox,
                    limit=limit,
                    include_descriptive_morphology=include_descriptive_morphology,
                    fallback_reason=str(exc),
                )
            return UrbanLstPredictionResponse(
                location=location,
                requested_track=requested_track,
                model_track="track_a_nowcasting_v1",
                model_version=str(self.track_a.card["model_version"]),
                model_sha256=str(self.track_a.card["artifact"]["model_binary_sha256"]),
                status="unavailable_insufficient_scene_coverage",
                fallback_reason=str(exc),
                prediction_timestamp_utc=datetime.now(timezone.utc).isoformat(),
                scene_id=scene_id,
                feature_provenance={
                    "feature_schema_version": str(self.track_a.schema["schema_version"]),
                    "features": list(self.track_a.model_features),
                    "requires_incoming_optical_scene": True,
                },
                disclaimers=list(self.track_a.card["disclaimers"]),
                total_returned=0,
                valid_predictions=0,
                unavailable_cells=0,
                predictions=[],
            )

        target_ids = self._select_target_h3_indices(h3_indices=h3_indices, bbox=bbox, limit=limit)
        now_utc = datetime.now(timezone.utc).isoformat()
        pred_map = scene_bundle["pred_map"]
        terr_map = scene_bundle["terr_map"]

        preds: list[UrbanLstCellPrediction] = []
        valid_n = 0
        unavail_n = 0
        for cid in target_ids:
            static_rec = self._static_lookup.get(cid)
            raw_p = pred_map.get(cid)
            is_terr = terr_map.get(cid, True)
            p_val = _clean_float(raw_p) if (raw_p is not None and is_terr) else None
            if p_val is not None:
                valid_n += 1
                c_status = "ok"
            elif static_rec is None:
                unavail_n += 1
                c_status = "unavailable_missing_features"
            elif not is_terr:
                unavail_n += 1
                c_status = "unavailable_water_heavy"
            else:
                unavail_n += 1
                c_status = "unavailable_masked_in_scene"

            preds.append(
                UrbanLstCellPrediction(
                    h3_index=cid,
                    centroid_latitude=_clean_float(static_rec.get("centroid_latitude")) if static_rec else None,
                    centroid_longitude=_clean_float(static_rec.get("centroid_longitude")) if static_rec else None,
                    predicted_delta_lst_c=round(p_val, 4) if p_val is not None else None,
                    status=c_status,
                    model_track="track_a_nowcasting_v1",
                    model_version=str(self.track_a.card["model_version"]),
                    target_definition=TARGET_DEFINITION_TEXT,
                    scene_id=scene_bundle["scene_id"],
                    acquisition_date=scene_bundle["acquisition_date"],
                    dominant_land_cover=str(static_rec["dominant_land_cover"]) if (static_rec and static_rec.get("dominant_land_cover") is not None) else None,
                    descriptive_morphology=(
                        self._build_morphology_context(cid) if include_descriptive_morphology else None
                    ),
                ),
            )

        return UrbanLstPredictionResponse(
            location=location,
            requested_track=requested_track,
            model_track="track_a_nowcasting_v1",
            model_version=str(self.track_a.card["model_version"]),
            model_sha256=str(self.track_a.card["artifact"]["model_binary_sha256"]),
            status="ok",
            fallback_reason=None,
            prediction_timestamp_utc=now_utc,
            scene_id=scene_bundle["scene_id"],
            acquisition_date=scene_bundle["acquisition_date"],
            scene_reference_metadata=scene_bundle["metadata"],
            feature_provenance={
                "feature_schema_version": str(self.track_a.schema["schema_version"]),
                "features": list(self.track_a.model_features),
                "sources": ["ESA WorldCover 2021 (10m)", "WorldPop 2020 (100m)", "Landsat 8/9 C2 L2 SR_B2..SR_B7 (30m)"],
                "uses_satellite_optical_inputs": True,
                "terrestrial_rule": "is_terrestrial_baseline_cell == True (fallback water_fraction < 0.20)",
            },
            disclaimers=list(self.track_a.card["disclaimers"]),
            total_returned=len(preds),
            valid_predictions=valid_n,
            unavailable_cells=unavail_n,
            predictions=preds,
        )

    def predict_incoming_scene(
        self,
        request: IncomingScenePredictionRequest,
    ) -> UrbanLstPredictionResponse:
        """Run Track A on caller-submitted H3 r8 incoming optical scene features, with explicit routing/fallback."""
        if request.requested_track == "track_b_static_v1":
            cell_ids = request.h3_indices or [c.h3_index for c in request.cells]
            return self._serve_track_b(
                location="bengaluru",
                requested_track=request.requested_track,
                h3_indices=cell_ids,
                bbox=None,
                limit=None,
                include_descriptive_morphology=request.include_descriptive_morphology,
                fallback_reason=None,
            )

        # Build DataFrame joining static Core-8 features where caller did not supply inline overrides
        rows: list[dict[str, Any]] = []
        for c in request.cells:
            cid = c.h3_index.strip()
            static_rec = self._static_lookup.get(cid, {})
            rec: dict[str, Any] = {
                "h3_cell_id": cid,
                "ndvi_median": np.nan if c.ndvi_median is None else float(c.ndvi_median),
                "ndbi_median": np.nan if c.ndbi_median is None else float(c.ndbi_median),
                "mndwi_median": np.nan if c.mndwi_median is None else float(c.mndwi_median),
                "albedo_median": np.nan if c.albedo_median is None else float(c.albedo_median),
            }
            if c.optical_valid_pixel_fraction is not None:
                rec["optical_valid_pixel_fraction"] = float(c.optical_valid_pixel_fraction)
            if c.is_terrestrial_baseline_cell is not None:
                rec["is_terrestrial_baseline_cell"] = bool(c.is_terrestrial_baseline_cell)

            for core_col in CORE_ML_FEATURES:
                inline_val = getattr(c, core_col)
                if inline_val is not None:
                    rec[core_col] = float(inline_val)
                elif core_col in static_rec and static_rec[core_col] is not None:
                    rec[core_col] = float(static_rec[core_col])
                else:
                    rec[core_col] = np.nan
            rows.append(rec)

        scene_df = pd.DataFrame(rows)
        # Drop is_terrestrial_baseline_cell if partially missing so TrackANowcastingPredictor applies fallback cleanly
        if "is_terrestrial_baseline_cell" in scene_df.columns and scene_df["is_terrestrial_baseline_cell"].isna().any():
            # Keep explicit flags where provided, fallback to water_fraction < 0.20 where None
            fallback_flags = scene_df["water_fraction"].to_numpy(dtype=np.float64) < 0.20
            explicit_series = scene_df["is_terrestrial_baseline_cell"]
            scene_df["is_terrestrial_baseline_cell"] = [
                bool(ev) if pd.notna(ev) else bool(fb)
                for ev, fb in zip(explicit_series, fallback_flags)
            ]

        try:
            res = self.track_a.predict_scene(
                scene_df,
                scene_id=request.scene_id,
                min_terrestrial_cells=request.min_terrestrial_cells,
                min_terrestrial_coverage_fraction=request.min_terrestrial_coverage_fraction,
                strict=True,
            )
        except InsufficientSceneCoverageError as exc:
            if request.requested_track == "auto" and request.allow_fallback:
                cell_ids = request.h3_indices or [c.h3_index for c in request.cells]
                return self._serve_track_b(
                    location="bengaluru",
                    requested_track=request.requested_track,
                    h3_indices=cell_ids,
                    bbox=None,
                    limit=None,
                    include_descriptive_morphology=request.include_descriptive_morphology,
                    fallback_reason=str(exc),
                )
            return UrbanLstPredictionResponse(
                location="bengaluru",
                requested_track=request.requested_track,
                model_track="track_a_nowcasting_v1",
                model_version=str(self.track_a.card["model_version"]),
                model_sha256=str(self.track_a.card["artifact"]["model_binary_sha256"]),
                status="unavailable_insufficient_scene_coverage",
                fallback_reason=str(exc),
                prediction_timestamp_utc=datetime.now(timezone.utc).isoformat(),
                scene_id=request.scene_id,
                acquisition_date=request.acquisition_date,
                feature_provenance={
                    "feature_schema_version": str(self.track_a.schema["schema_version"]),
                    "features": list(self.track_a.model_features),
                    "requires_incoming_optical_scene": True,
                },
                disclaimers=list(self.track_a.card["disclaimers"]),
                total_returned=0,
                valid_predictions=0,
                unavailable_cells=0,
                predictions=[],
            )

        assert res.predictions is not None
        filter_set = set(request.h3_indices) if request.h3_indices else None
        now_utc = datetime.now(timezone.utc).isoformat()
        preds: list[UrbanLstCellPrediction] = []
        valid_n = 0
        unavail_n = 0

        for row in res.predictions.itertuples(index=False):
            cid = str(row.h3_cell_id)
            if filter_set is not None and cid not in filter_set:
                continue
            is_terr = bool(row.is_terrestrial_baseline_cell)
            p_val = _clean_float(row.predicted_delta_lst_median_c) if is_terr else None
            if p_val is not None:
                valid_n += 1
                c_status = "ok"
            elif not is_terr:
                unavail_n += 1
                c_status = "unavailable_water_heavy"
            else:
                unavail_n += 1
                c_status = "unavailable_masked_in_scene"

            static_rec = self._static_lookup.get(cid)
            preds.append(
                UrbanLstCellPrediction(
                    h3_index=cid,
                    centroid_latitude=_clean_float(static_rec.get("centroid_latitude")) if static_rec else None,
                    centroid_longitude=_clean_float(static_rec.get("centroid_longitude")) if static_rec else None,
                    predicted_delta_lst_c=round(p_val, 4) if p_val is not None else None,
                    status=c_status,
                    model_track="track_a_nowcasting_v1",
                    model_version=str(self.track_a.card["model_version"]),
                    target_definition=TARGET_DEFINITION_TEXT,
                    scene_id=request.scene_id,
                    acquisition_date=request.acquisition_date,
                    dominant_land_cover=str(static_rec["dominant_land_cover"]) if (static_rec and static_rec.get("dominant_land_cover") is not None) else None,
                    descriptive_morphology=(
                        self._build_morphology_context(cid) if request.include_descriptive_morphology else None
                    ),
                ),
            )

        return UrbanLstPredictionResponse(
            location="bengaluru",
            requested_track=request.requested_track,
            model_track="track_a_nowcasting_v1",
            model_version=str(self.track_a.card["model_version"]),
            model_sha256=str(self.track_a.card["artifact"]["model_binary_sha256"]),
            status="ok",
            fallback_reason=None,
            prediction_timestamp_utc=now_utc,
            scene_id=request.scene_id,
            acquisition_date=request.acquisition_date,
            scene_reference_metadata=res.metadata,
            feature_provenance={
                "feature_schema_version": str(self.track_a.schema["schema_version"]),
                "features": list(self.track_a.model_features),
                "sources": ["ESA WorldCover 2021 (10m)", "WorldPop 2020 (100m)", "Incoming Landsat 8/9 C2 L2 Optical Scene"],
                "uses_satellite_optical_inputs": True,
                "terrestrial_rule": "is_terrestrial_baseline_cell == True (fallback water_fraction < 0.20)",
            },
            disclaimers=list(self.track_a.card["disclaimers"]),
            total_returned=len(preds),
            valid_predictions=valid_n,
            unavailable_cells=unavail_n,
            predictions=preds,
        )


# Module-level thread-safe singleton registry
_SERVICE_LOCK = threading.Lock()
_SERVICE_INSTANCE: UrbanLstModelService | None = None


def get_urban_lst_service() -> UrbanLstModelService:
    """Return the process-wide singleton UrbanLstModelService (loads models once)."""
    global _SERVICE_INSTANCE
    if _SERVICE_INSTANCE is None:
        with _SERVICE_LOCK:
            if _SERVICE_INSTANCE is None:
                _SERVICE_INSTANCE = UrbanLstModelService()
    return _SERVICE_INSTANCE


def reset_urban_lst_service_cache() -> None:
    """Reset singleton cache (intended strictly for unit tests)."""
    global _SERVICE_INSTANCE
    with _SERVICE_LOCK:
        _SERVICE_INSTANCE = None
