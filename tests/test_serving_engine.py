"""Tests para forecasting.serving.engine (mocks de registry/reader/writer, sin DB)."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

import pandas as pd
import pytest

from forecasting.serving.engine import InferenceEngine, InferenceError
from forecasting.serving.model import ModelArtifact


def _make_artifact(target="target_cpu_avg_next1h", version="1.0.0", value=7.0):
    """Crea un ModelArtifact con un modelo falso que predice `value`."""
    model = SimpleNamespace(predict=lambda X: [value] * len(X))
    metadata = {
        "model_name": "test_model",
        "model_version": version,
        "model_kind": "random_forest",
        "feature_list": ["cpu_avg", "workload_intensity"],
        "target": target,
        "period_type": "1h",
        "prediction_interval": {"lower_offset": -2, "upper_offset": 3, "formal_guarantee_level": 0.8},
        "feature_definition_hash": "abc",
        "dataset_hash": "def",
        "target_transform": "level",
    }
    return ModelArtifact(
        model=model,
        metadata=metadata,
        model_dir=None,
        target=target,
        version=version,
    )


def _make_engine(artifact=None, reader=None, writer=None, max_stale_minutes=120,
                supported_horizon_minutes=60):
    registry = MagicMock()
    if artifact is not None:
        registry.get.return_value = artifact
        registry.targets.return_value = [artifact.target]
        registry.versions.return_value = [artifact.version]
        registry.default_version.return_value = artifact.version
    else:
        registry.get.return_value = None
        registry.targets.return_value = []
        registry.versions.return_value = []
        registry.default_version.return_value = None

    if reader is None:
        reader = MagicMock()

    if writer is None:
        writer = MagicMock()
        writer.persist_forecast.return_value = "some-uuid"

    return InferenceEngine(
        registry=registry,
        reader=reader,
        writer=writer,
        max_stale_minutes=max_stale_minutes,
        supported_horizon_minutes=supported_horizon_minutes,
    )


def _make_history_frame(n=8, end_time=None):
    """Crea un DataFrame con historial suficiente para _validate_history."""
    if end_time is None:
        end_time = pd.Timestamp("2026-01-01 10:00", tz="UTC")
    times = pd.date_range(end=end_time, periods=n, freq="h", tz="UTC")
    return pd.DataFrame(
        {
            "period_start_utc": times,
            "cpu_avg": [10.0 + i for i in range(n)],
            "workload_intensity": [1.0 + i * 0.1 for i in range(n)],
        }
    )


# ---------------------------------------------------------------------------
# __init__ / get_artifact / targets / versions / default_version
# ---------------------------------------------------------------------------
def test_engine_init_stores_fields():
    engine = _make_engine()
    assert engine.max_stale_minutes == 120
    assert engine.supported_horizon_minutes == 60


def test_engine_get_artifact_returns_none_when_registry_none():
    engine = InferenceEngine(
        registry=None, reader=MagicMock(), writer=MagicMock(),
        max_stale_minutes=120, supported_horizon_minutes=60,
    )
    assert engine.get_artifact("cpu") is None


def test_engine_targets_empty_when_registry_none():
    engine = InferenceEngine(
        registry=None, reader=MagicMock(), writer=MagicMock(),
        max_stale_minutes=120, supported_horizon_minutes=60,
    )
    assert engine.targets() == []


def test_engine_versions_empty_when_registry_none():
    engine = InferenceEngine(
        registry=None, reader=MagicMock(), writer=MagicMock(),
        max_stale_minutes=120, supported_horizon_minutes=60,
    )
    assert engine.versions("cpu") == []


def test_engine_default_version_none_when_registry_none():
    engine = InferenceEngine(
        registry=None, reader=MagicMock(), writer=MagicMock(),
        max_stale_minutes=120, supported_horizon_minutes=60,
    )
    assert engine.default_version("cpu") is None


def test_engine_get_artifact_with_registry():
    artifact = _make_artifact()
    engine = _make_engine(artifact=artifact)
    result = engine.get_artifact("target_cpu_avg_next1h")
    assert result is artifact


# ---------------------------------------------------------------------------
# validate_target_horizon
# ---------------------------------------------------------------------------
def test_validate_target_horizon_success():
    artifact = _make_artifact()
    engine = _make_engine(artifact=artifact)
    engine.validate_target_horizon("target_cpu_avg_next1h", 60)
    # No debe lanzar


def test_validate_target_horizon_artifact_not_found():
    engine = _make_engine(artifact=None)
    with pytest.raises(InferenceError, match="not loaded"):
        engine.validate_target_horizon("cpu", 60)


def test_validate_target_horizon_target_mismatch():
    artifact = _make_artifact(target="target_cpu_avg_next1h")
    engine = _make_engine(artifact=artifact)
    with pytest.raises(InferenceError, match="unsupported target"):
        engine.validate_target_horizon("target_mem_next1h", 60)


def test_validate_target_horizon_unsupported_horizon():
    artifact = _make_artifact()
    engine = _make_engine(artifact=artifact)
    with pytest.raises(InferenceError, match="unsupported horizon"):
        engine.validate_target_horizon("target_cpu_avg_next1h", 120)


# ---------------------------------------------------------------------------
# _validate_history
# ---------------------------------------------------------------------------
def test_validate_history_empty():
    ok, reason = InferenceEngine._validate_history(pd.DataFrame())
    assert ok is False
    assert reason == "insufficient_data"


def test_validate_history_not_monotonic():
    df = _make_history_frame(8)
    df.loc[5, "period_start_utc"] = pd.Timestamp("2026-01-01 00:00", tz="UTC")
    ok, reason = InferenceEngine._validate_history(df)
    assert ok is False


def test_validate_history_duplicates():
    df = _make_history_frame(8)
    df.loc[5, "period_start_utc"] = df.loc[4, "period_start_utc"]
    ok, reason = InferenceEngine._validate_history(df)
    assert ok is False


def test_validate_history_insufficient_rows():
    df = _make_history_frame(3)  # menos de REQUIRED_HISTORY_HOURS + 1 = 7
    ok, reason = InferenceEngine._validate_history(df)
    assert ok is False


def test_validate_history_ok():
    df = _make_history_frame(8)
    ok, reason = InferenceEngine._validate_history(df)
    assert ok is True
    assert reason == "ok"


# ---------------------------------------------------------------------------
# _is_stale
# ---------------------------------------------------------------------------
def test_is_stale_false_for_recent_data():
    engine = _make_engine(max_stale_minutes=120)
    last_ts = pd.Timestamp("2026-01-01 10:00", tz="UTC")
    now = datetime(2026, 1, 1, 10, 30, tzinfo=UTC)
    assert engine._is_stale(last_ts, now) is False


def test_is_stale_true_for_old_data():
    engine = _make_engine(max_stale_minutes=120)
    last_ts = pd.Timestamp("2026-01-01 08:00", tz="UTC")
    now = datetime(2026, 1, 1, 10, 30, tzinfo=UTC)
    assert engine._is_stale(last_ts, now) is True


# ---------------------------------------------------------------------------
# _build_interval
# ---------------------------------------------------------------------------
def test_build_interval_with_config():
    artifact = _make_artifact()
    engine = _make_engine(artifact=artifact)
    interval = engine._build_interval(artifact, 10.0)
    assert interval is not None
    assert interval["lower"] == 8.0   # 10 + (-2)
    assert interval["upper"] == 13.0  # 10 + 3
    assert interval["nominal_coverage"] == 0.8


def test_build_interval_no_config():
    artifact = _make_artifact()
    artifact.metadata["prediction_interval"] = None
    engine = _make_engine(artifact=artifact)
    assert engine._build_interval(artifact, 10.0) is None


def test_build_interval_offsets_none():
    artifact = _make_artifact()
    artifact.metadata["prediction_interval"] = {"lower_offset": None, "upper_offset": 3}
    engine = _make_engine(artifact=artifact)
    assert engine._build_interval(artifact, 10.0) is None


def test_build_interval_invalid_coverage():
    artifact = _make_artifact()
    artifact.metadata["prediction_interval"] = {
        "lower_offset": -2, "upper_offset": 3, "formal_guarantee_level": 1.5
    }
    engine = _make_engine(artifact=artifact)
    assert engine._build_interval(artifact, 10.0) is None


# ---------------------------------------------------------------------------
# _response
# ---------------------------------------------------------------------------
def test_response_ok_includes_value():
    artifact = _make_artifact()
    engine = _make_engine(artifact=artifact)
    payload = engine._response(
        artifact, "res-1", "cpu", 60, "req-1",
        status="ok", value=42.0,
        period_start_utc=pd.Timestamp("2026-01-01 10:00", tz="UTC"),
    )
    assert payload["status"] == "ok"
    assert payload["value"] == 42.0
    assert payload["resource_uid"] == "res-1"
    assert payload["target"] == "cpu"
    assert payload["horizon_minutes"] == 60
    assert payload["request_id"] == "req-1"


def test_response_insufficient_data_no_value():
    artifact = _make_artifact()
    engine = _make_engine(artifact=artifact)
    payload = engine._response(
        artifact, "res-1", "cpu", 60, None,
        status="insufficient_data",
    )
    assert payload["status"] == "insufficient_data"
    assert "value" not in payload
    assert payload["request_id"] == ""


# ---------------------------------------------------------------------------
# predict - artifact not found
# ---------------------------------------------------------------------------
def test_predict_artifact_not_found():
    engine = _make_engine(artifact=None)
    engine.reader.fetch_hourly_features.return_value = _make_history_frame(8)
    with pytest.raises(InferenceError, match="not available"):
        engine.predict("res-1", "target_cpu_avg_next1h", 60, "req-1", None)


# ---------------------------------------------------------------------------
# predict - insufficient data (empty frame)
# ---------------------------------------------------------------------------
def test_predict_insufficient_data_empty_frame():
    artifact = _make_artifact()
    engine = _make_engine(artifact=artifact)
    engine.reader.fetch_hourly_features.return_value = pd.DataFrame()
    result = engine.predict("res-1", "target_cpu_avg_next1h", 60, "req-1", None)
    assert result["status"] == "insufficient_data"


# ---------------------------------------------------------------------------
# predict - stale data
# ---------------------------------------------------------------------------
def test_predict_stale_data():
    artifact = _make_artifact()
    engine = _make_engine(artifact=artifact, max_stale_minutes=60)
    old_frame = _make_history_frame(8)
    old_frame["period_start_utc"] = pd.date_range(
        "2026-01-01", periods=8, freq="h", tz="UTC"
    ) - timedelta(hours=5)  # datos de hace 5 horas
    engine.reader.fetch_hourly_features.return_value = old_frame
    now = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    result = engine.predict("res-1", "target_cpu_avg_next1h", 60, "req-1", None, now=now)
    assert result["status"] == "stale_data"


# ---------------------------------------------------------------------------
# predict - success path
# ---------------------------------------------------------------------------
def test_predict_success():
    artifact = _make_artifact(value=42.0)
    engine = _make_engine(artifact=artifact)
    engine.reader.fetch_hourly_features.return_value = _make_history_frame(8)
    now = datetime(2026, 1, 1, 10, 0, tzinfo=UTC)
    result = engine.predict("res-1", "target_cpu_avg_next1h", 60, "req-1", None, now=now)
    assert result["status"] == "ok"
    assert result["value"] == 42.0
    assert result["resource_uid"] == "res-1"
    assert result["target"] == "target_cpu_avg_next1h"
    assert result["horizon_minutes"] == 60
    assert result["request_id"] == "req-1"
    # El writer debe haberse llamado para persistir
    engine.writer.persist_forecast.assert_called_once()


# ---------------------------------------------------------------------------
# predict - writer failure raises InferenceError
# ---------------------------------------------------------------------------
def test_predict_writer_failure_raises():
    artifact = _make_artifact()
    writer = MagicMock()
    writer.persist_forecast.side_effect = RuntimeError("persistence error")
    engine = _make_engine(artifact=artifact, writer=writer)
    engine.reader.fetch_hourly_features.return_value = _make_history_frame(8)
    now = datetime(2026, 1, 1, 10, 0, tzinfo=UTC)
    with pytest.raises(InferenceError, match="persistence"):
        engine.predict("res-1", "target_cpu_avg_next1h", 60, "req-1", None, now=now)
