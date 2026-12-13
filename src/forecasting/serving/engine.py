# Online inference engine for the forecasting artifact.
# Builds the input matrix from observed feature-store rows (no future labels),
# validates temporal quality, and runs the loaded artifact once per request.
# Supports multiple targets (metrics) and versions so different models can be
# served and inferred independently.

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import numpy as np
import pandas as pd

from forecasting.features import (
    FeatureSpec,
    add_derived_features,
    build_modeling_frame,
    feature_columns,
)
from forecasting.serving.data import (
    REQUIRED_HISTORY_HOURS,
    FeatureStoreReader,
    ForecastWriter,
)
from forecasting.serving.model import ModelArtifact, ModelRegistry


class InferenceError(RuntimeError):
    # Raised when a prediction cannot be produced.
    pass


class InferenceEngine:
    def __init__(
        self,
        registry: ModelRegistry,
        reader: FeatureStoreReader,
        writer: ForecastWriter | None,
        max_stale_minutes: int,
        supported_horizon_minutes: int,
    ) -> None:
        self.registry = registry
        self.reader = reader
        self.writer = writer
        self.max_stale_minutes = max_stale_minutes
        self.supported_horizon_minutes = supported_horizon_minutes
        self.spec = FeatureSpec()

    # ------------------------------------------------------------------ #
    # artifact resolution
    # ------------------------------------------------------------------ #
    def get_artifact(self, target: str, version: str | None = None) -> ModelArtifact | None:
        """Return the artifact for ``target``/``version``.

        When ``version`` is None the default (latest) version for the target is
        used.
        """
        if self.registry is None:
            return None
        return self.registry.get(target, version)

    def targets(self) -> list[str]:
        if self.registry is None:
            return []
        return self.registry.targets()

    def versions(self, target: str) -> list[str]:
        if self.registry is None:
            return []
        return self.registry.versions(target)

    def default_version(self, target: str) -> str | None:
        if self.registry is None:
            return None
        return self.registry.default_version(target)

    # ------------------------------------------------------------------ #
    # request validation
    # ------------------------------------------------------------------ #
    def validate_target_horizon(
        self, target: str, horizon_minutes: int, version: str | None = None
    ) -> None:
        artifact = self.get_artifact(target, version)
        if artifact is None:
            raise InferenceError(
                "target %r / version %r is not loaded" % (target, version)
            )
        if target != artifact.target:
            raise InferenceError(
                "unsupported target %r; artifact serves %r" % (target, artifact.target)
            )
        if horizon_minutes != self.supported_horizon_minutes:
            raise InferenceError(
                "unsupported horizon %d min; only %d min is supported"
                % (horizon_minutes, self.supported_horizon_minutes)
            )

    # ------------------------------------------------------------------ #
    # data quality
    # ------------------------------------------------------------------ #
    @staticmethod
    def _validate_history(frame: pd.DataFrame) -> tuple[bool, str]:
        # Check ordering, duplicates and sufficient rows. Contiguity is NOT
        # required: real-world telemetry (e.g. lab experiments, intermittent
        # collectors) can have gaps. Lags/rolling windows naturally produce
        # NaN after a gap, and the sklearn imputer fills them.
        if frame.empty:
            return False, "insufficient_data"

        ts = frame["period_start_utc"]
        if not ts.is_monotonic_increasing:
            return False, "insufficient_data"

        if ts.duplicated().any():
            return False, "insufficient_data"

        tail = frame.tail(REQUIRED_HISTORY_HOURS + 1)
        if len(tail) < REQUIRED_HISTORY_HOURS + 1:
            return False, "insufficient_data"

        return True, "ok"

    def _is_stale(self, last_ts: pd.Timestamp, now: datetime) -> bool:
        age_minutes = (now - last_ts.to_pydatetime()).total_seconds() / 60.0
        return age_minutes > self.max_stale_minutes

    # ------------------------------------------------------------------ #
    # feature matrix
    # ------------------------------------------------------------------ #
    def build_input_matrix(
        self,
        frame: pd.DataFrame,
        cutoff: pd.Timestamp | None,
        artifact: ModelArtifact,
    ) -> tuple[Any, str]:
        # Build the single-row input matrix for the latest usable window.
        # Returns (X, status). X is None when data is insufficient/stale.
        if frame.empty:
            return None, "insufficient_data"

        if cutoff is not None:
            frame = frame[frame["period_start_utc"] <= cutoff].reset_index(drop=True)
            if frame.empty:
                return None, "insufficient_data"

        enriched = add_derived_features(frame.copy(), self.spec)
        modeling = build_modeling_frame(enriched, artifact.target, self.spec)

        if modeling.empty or modeling["period_start_utc"].iloc[-1] != frame["period_start_utc"].iloc[-1]:
            return None, "insufficient_data"

        # Name-mapping + missing-flag derivation: ensure every feature the
        # model expects is present in the modeling frame. This bridges
        # training (training.py) and serving (features.py) which use slightly
        # different derived-column names.
        alias_map = {
            "storage_growth_lag_1h": "storage_growth_bytes_lag_1h",
        }
        for column in artifact.feature_list:
            # 1. Already available as a feature.
            if column in feature_columns(modeling, self.spec):
                continue
            # 2. Try alias mapping (different derived-column names).
            alias = alias_map.get(column)
            if alias and alias in modeling.columns:
                modeling[column] = modeling[alias]
                continue
            # 3. Column exists in modeling frame but feature_columns() skipped
            #    it (not in spec.required/spec.optional). Keep it; the final
            #    X = last[artifact.feature_list] can still select it.
            if column in modeling.columns:
                continue
            # 4. Derive missing flags for optional columns that exist but lack
            #    their flag counterpart.
            if column.startswith("feature_missing_"):
                base = column[len("feature_missing_"):]
                if base in modeling.columns and column not in modeling.columns:
                    modeling[column] = modeling[base].isna().astype(int)
                    continue
            return None, "insufficient_data"

        # Recompute the last row AFTER all columns have been materialised.
        last = modeling.tail(1)

        required_nan = [
            c
            for c in ("cpu_avg", "workload_intensity")
            if c in last.columns and bool(last[c].isna().any())
        ]
        if required_nan:
            return None, "insufficient_data"

        X = last[artifact.feature_list].copy()
        return X, "ok"

    def predict(
        self,
        resource_uid: str,
        target: str,
        horizon_minutes: int,
        request_id: str | None,
        cutoff_time: str | None,
        model_version: str | None = None,
        dataset_hash: str | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        # Run one prediction and return a response payload dict.
        now = now or datetime.now(UTC)
        artifact = self.get_artifact(target, model_version)
        if artifact is None:
            raise InferenceError(
                "target %r / version %r is not available"
                % (target, model_version)
            )

        self.validate_target_horizon(target, horizon_minutes, model_version)

        cutoff = None
        if cutoff_time:
            cutoff = pd.to_datetime(cutoff_time, utc=True)

        frame = self.reader.fetch_hourly_features(resource_uid)
        # Apply the cutoff before freshness checks and timestamping the output.
        if cutoff is not None and not frame.empty:
            frame = frame[frame["period_start_utc"] <= cutoff].reset_index(drop=True)

        if frame.empty:
            return self._response(
                artifact,
                resource_uid,
                target,
                horizon_minutes,
                request_id,
                status="insufficient_data",
            )

        last_ts = frame["period_start_utc"].iloc[-1]
        if self._is_stale(last_ts, now):
            return self._response(
                artifact,
                resource_uid,
                target,
                horizon_minutes,
                request_id,
                status="stale_data",
            )

        ok, _ = self._validate_history(frame)
        if not ok:
            return self._response(
                artifact,
                resource_uid,
                target,
                horizon_minutes,
                request_id,
                status="insufficient_data",
            )

        X, status = self.build_input_matrix(frame, None, artifact)
        if X is None:
            return self._response(
                artifact,
                resource_uid,
                target,
                horizon_minutes,
                request_id,
                status=status,
            )

        # Convert Inf -> NaN so the trained imputer handles missing values;
        # never impute with constants that differ from training.
        X = X.replace([np.inf, -np.inf], np.nan)

        try:
            values = artifact.predict(X)
        except Exception as exc:
            raise InferenceError("model prediction failed: %s" % exc) from exc

        value = float(np.asarray(values).reshape(-1)[0])
        if not np.isfinite(value):
            raise InferenceError("model produced a non-finite prediction")

        period_start = frame["period_start_utc"].iloc[-1]
        period_future = period_start + pd.Timedelta(hours=1)

        # Persist the forecast in ml.forecast (idempotent) when a writer is
        # configured. The forecast_uid is returned to the caller so Go can
        # use it as the shared public reference.
        forecast_uid: UUID | None = None
        interval = self._build_interval(artifact, value)
        if status == "ok" and self.writer is not None:
            try:
                forecast_uid = self.writer.persist_forecast(
                    resource_uid=resource_uid,
                    target=target,
                    model_name=artifact.model_name,
                    model_version=artifact.model_version,
                    horizon_minutes=horizon_minutes,
                    period_start_utc=period_future,
                    y_pred=value,
                    y_lower=interval["lower"] if interval else None,
                    y_upper=interval["upper"] if interval else None,
                    alpha=1.0 - interval["nominal_coverage"] if interval else 0.0,
                    dataset_hash=dataset_hash,
                )
            except Exception as exc:
                raise InferenceError("forecast persistence failed") from exc

        return self._response(
            artifact,
            resource_uid,
            target,
            horizon_minutes,
            request_id,
            status="ok",
            value=value,
            period_start_utc=period_future,
            interval=interval,
            forecast_uid=forecast_uid,
        )

    # ------------------------------------------------------------------ #
    # response assembly
    # ------------------------------------------------------------------ #
    def _response(
        self,
        artifact: ModelArtifact,
        resource_uid: str,
        target: str,
        horizon_minutes: int,
        request_id: str | None,
        *,
        status: str,
        value: float | None = None,
        period_start_utc: pd.Timestamp | None = None,
        interval: dict[str, Any] | None = None,
        forecast_uid: UUID | None = None,
    ) -> dict[str, Any]:
        now = datetime.now(UTC)
        payload: dict[str, Any] = {
            "resource_uid": resource_uid,
            "target": target,
            "unit": "percent",
            "horizon_minutes": horizon_minutes,
            "generated_at_utc": now,
            "model_name": artifact.model_name,
            "model_version": artifact.model_version,
            "status": status,
            "experimental": True,
            "request_id": request_id or "",
            "interval": interval,
            "forecast_uid": str(forecast_uid) if forecast_uid is not None else "",
        }
        if status == "ok" and value is not None:
            payload["value"] = value
        if period_start_utc is not None:
            payload["period_start_utc"] = period_start_utc
        return payload

    def _build_interval(self, artifact: ModelArtifact, value: float) -> dict[str, Any] | None:
        config = artifact.interval_config
        if not config:
            return None
        lower_offset = config.get("lower_offset")
        upper_offset = config.get("upper_offset")
        if lower_offset is None or upper_offset is None:
            return None
        try:
            lo = float(value + float(lower_offset))
            hi = float(value + float(upper_offset))
        except (TypeError, ValueError):
            return None
        if not (np.isfinite(lo) and np.isfinite(hi)):
            return None
        coverage = float(config.get("formal_guarantee_level", 0.0))
        if not 0 < coverage < 1 or lo > hi:
            return None
        return {
            "lower": lo,
            "upper": hi,
            "method": str(config.get("primary_method", "conformal")),
            "nominal_coverage": coverage,
        }
