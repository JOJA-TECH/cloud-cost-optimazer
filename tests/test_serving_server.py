"""Tests para forecasting.serving.server (gRPC servicer con mocks)."""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import grpc
import pytest

from forecasting.serving.server import (
    ForecastServicer,
    build_server,
    context_default_target,
)
from forecasting.serving.engine import InferenceError


def _make_request(**overrides):
    """Crea un request fake con los campos del proto."""
    defaults = {
        "request_id": "req-1",
        "model_version": "1.0.0",
        "model_name": "m",
        "algorithm": "random_forest",
        "hours": 720,
        "target": "target_cpu_avg_next1h",
        "horizon_minutes": 60,
        "resource_uid": "res-1",
        "dataset_hash": "",
        "cutoff_time": None,
    }
    defaults.update(overrides)
    req = SimpleNamespace(**defaults)
    req.HasField = lambda name: False
    return req


def _make_context():
    """Crea un context fake con abort que lanza RuntimeError para detener la ejecución."""
    context = MagicMock()
    context.abort.side_effect = RuntimeError("grpc abort")
    return context


# ---------------------------------------------------------------------------
# ForecastServicer._build_response
# ---------------------------------------------------------------------------
def test_build_response_ok():
    servicer = ForecastServicer.__new__(ForecastServicer)
    payload = {
        "resource_uid": "res-1",
        "target": "target_cpu_avg_next1h",
        "unit": "percent",
        "horizon_minutes": 60,
        "status": "ok",
        "experimental": True,
        "request_id": "req-1",
        "generated_at_utc": datetime(2026, 1, 1, 10, 5, tzinfo=UTC),
        "model_name": "m",
        "model_version": "1.0.0",
        "forecast_uid": "uid-123",
    }
    resp = ForecastServicer._build_response(payload)
    assert resp.resource_uid == "res-1"
    assert resp.target == "target_cpu_avg_next1h"
    assert resp.unit == "percent"
    assert resp.horizon_minutes == 60
    assert resp.status == "ok"
    assert resp.experimental is True
    assert resp.request_id == "req-1"
    assert resp.model_name == "m"
    assert resp.model_version == "1.0.0"
    assert resp.forecast_uid == "uid-123"


def test_build_response_without_value():
    servicer = ForecastServicer.__new__(ForecastServicer)
    payload = {
        "resource_uid": "res-1",
        "target": "t",
        "unit": "percent",
        "horizon_minutes": 60,
        "status": "insufficient_data",
        "experimental": True,
        "request_id": "",
        "generated_at_utc": datetime(2026, 1, 1, 10, 0, tzinfo=UTC),
        "model_name": "m",
        "model_version": "1.0.0",
    }
    resp = ForecastServicer._build_response(payload)
    assert resp.status == "insufficient_data"
    assert resp.forecast_uid == ""


# ---------------------------------------------------------------------------
# context_default_target
# ---------------------------------------------------------------------------
def test_context_default_target_returns_first():
    engine = MagicMock()
    engine.targets.return_value = ["cpu", "mem"]
    assert context_default_target(engine) == "cpu"


def test_context_default_target_empty():
    engine = MagicMock()
    engine.targets.return_value = []
    assert context_default_target(engine) == ""


# ---------------------------------------------------------------------------
# ForecastServicer.Predict
# ---------------------------------------------------------------------------
def test_predict_success():
    engine = MagicMock()
    artifact = MagicMock()
    engine.get_artifact.return_value = artifact
    engine.default_version.return_value = "1.0.0"
    engine.validate_target_horizon.return_value = None
    reader = MagicMock()
    reader.resource_exists.return_value = True
    engine.predict.return_value = {
        "resource_uid": "res-1",
        "target": "target_cpu_avg_next1h",
        "unit": "percent",
        "horizon_minutes": 60,
        "status": "ok",
        "experimental": True,
        "request_id": "req-1",
        "generated_at_utc": datetime(2026, 1, 1, 10, 0, tzinfo=UTC),
        "model_name": "m",
        "model_version": "1.0.0",
        "forecast_uid": "",
    }

    servicer = ForecastServicer(engine=engine, reader=reader, writer=None)
    request = _make_request()
    context = _make_context()

    resp = servicer.Predict(request, context)
    assert resp.status == "ok"
    assert resp.model_name == "m"
    engine.get_artifact.assert_called_with("target_cpu_avg_next1h", "1.0.0")
    engine.validate_target_horizon.assert_called_with(
        "target_cpu_avg_next1h", 60, "1.0.0"
    )
    reader.resource_exists.assert_called_with("res-1")
    engine.predict.assert_called_once()


def test_predict_artifact_not_found():
    engine = MagicMock()
    engine.get_artifact.return_value = None
    engine.default_version.return_value = None
    reader = MagicMock()

    servicer = ForecastServicer(engine=engine, reader=reader, writer=None)
    request = _make_request()
    context = _make_context()

    try:
        servicer.Predict(request, context)
    except RuntimeError:
        pass
    context.abort.assert_called_once()


def test_predict_invalid_argument():
    engine = MagicMock()
    artifact = MagicMock()
    engine.get_artifact.return_value = artifact
    engine.default_version.return_value = "1.0.0"
    engine.validate_target_horizon.side_effect = InferenceError("bad horizon")
    reader = MagicMock()
    reader.resource_exists.return_value = True

    servicer = ForecastServicer(engine=engine, reader=reader, writer=None)
    request = _make_request()
    context = _make_context()

    try:
        servicer.Predict(request, context)
    except RuntimeError:
        pass
    context.abort.assert_called_once()


def test_predict_resource_not_found():
    engine = MagicMock()
    artifact = MagicMock()
    engine.get_artifact.return_value = artifact
    engine.default_version.return_value = "1.0.0"
    engine.validate_target_horizon.return_value = None
    reader = MagicMock()
    reader.resource_exists.return_value = False

    servicer = ForecastServicer(engine=engine, reader=reader, writer=None)
    request = _make_request()
    context = _make_context()

    try:
        servicer.Predict(request, context)
    except RuntimeError:
        pass
    context.abort.assert_called_once()


def test_predict_resource_lookup_fails():
    engine = MagicMock()
    artifact = MagicMock()
    engine.get_artifact.return_value = artifact
    engine.default_version.return_value = "1.0.0"
    engine.validate_target_horizon.return_value = None
    reader = MagicMock()
    reader.resource_exists.side_effect = Exception("db down")

    servicer = ForecastServicer(engine=engine, reader=reader, writer=None)
    request = _make_request()
    context = _make_context()

    try:
        servicer.Predict(request, context)
    except RuntimeError:
        pass
    context.abort.assert_called_once()


def test_predict_inference_error():
    engine = MagicMock()
    artifact = MagicMock()
    engine.get_artifact.return_value = artifact
    engine.default_version.return_value = "1.0.0"
    engine.validate_target_horizon.return_value = None
    reader = MagicMock()
    reader.resource_exists.return_value = True
    engine.predict.side_effect = InferenceError("model failed")

    servicer = ForecastServicer(engine=engine, reader=reader, writer=None)
    request = _make_request()
    context = _make_context()

    try:
        servicer.Predict(request, context)
    except RuntimeError:
        pass
    context.abort.assert_called_once()


# ---------------------------------------------------------------------------
# ForecastServicer.GetModelInfo
# ---------------------------------------------------------------------------
def test_get_model_info_success():
    engine = MagicMock()
    engine.targets.return_value = ["target_cpu_avg_next1h"]
    artifact = MagicMock()
    artifact.model_name = "m"
    artifact.model_version = "1.0.0"
    artifact.target = "target_cpu_avg_next1h"
    artifact.supported_horizon_minutes = 60
    artifact.feature_list = ["cpu_avg", "workload_intensity"]
    artifact.interval_config = {"primary_method": "jackknife+"}
    engine.get_artifact.return_value = artifact
    engine.versions.return_value = ["1.0.0", "2.0.0"]
    engine.default_version.return_value = "2.0.0"

    servicer = ForecastServicer(engine=engine, reader=MagicMock(), writer=None)
    request = SimpleNamespace()
    context = _make_context()

    resp = servicer.GetModelInfo(request, context)
    assert resp.model_name == "m"
    assert resp.model_version == "1.0.0"
    assert resp.target == "target_cpu_avg_next1h"
    assert resp.ready is True
    assert resp.experimental is True


def test_get_model_info_no_target():
    engine = MagicMock()
    engine.targets.return_value = []
    engine.get_artifact.return_value = None

    servicer = ForecastServicer(engine=engine, reader=MagicMock(), writer=None)
    request = SimpleNamespace()
    context = _make_context()

    try:
        servicer.GetModelInfo(request, context)
    except RuntimeError:
        pass
    context.abort.assert_called_once()


# ---------------------------------------------------------------------------
# ForecastServicer.Train
# ---------------------------------------------------------------------------
def test_train_success():
    engine = MagicMock()
    reader = MagicMock()
    writer = None

    with patch("forecasting.serving.server.train_model") as mock_train:
        mock_train.return_value = {
            "training_run_id": 1,
            "model_version_id": 2,
            "model_name": "m",
            "model_version": "1.0.0",
            "mae": 0.5,
            "training_rows": 100,
            "artefact_path": "/tmp/model.joblib",
        }

        servicer = ForecastServicer(engine=engine, reader=reader, writer=writer)
        request = _make_request()
        context = _make_context()

        resp = servicer.Train(request, context)
        assert resp.status == "ok"
        assert resp.training_run_id == 1


def test_train_insufficient_data():
    engine = MagicMock()
    reader = MagicMock()
    writer = None

    with patch("forecasting.serving.server.train_model") as mock_train:
        mock_train.side_effect = ValueError("insufficient data")

        servicer = ForecastServicer(engine=engine, reader=reader, writer=writer)
        request = _make_request()
        context = _make_context()

        resp = servicer.Train(request, context)
        assert resp.status == "insufficient_data"


# ---------------------------------------------------------------------------
# build_server
# ---------------------------------------------------------------------------
def test_build_server():
    engine = MagicMock()
    engine.targets.return_value = ["cpu"]
    reader = MagicMock()
    writer = None
    settings = MagicMock()
    settings.max_concurrent_streams = 10
    settings.max_receive_message_mb = 4
    settings.require_tls.return_value = False
    settings.is_loopback.return_value = True
    settings.grpc_addr = "127.0.0.1:50051"
    settings.tls_key_file = ""
    settings.tls_cert_file = ""
    settings.tls_ca_file = ""

    with patch("forecasting.serving.server.grpc.server") as mock_grpc_server:
        mock_server = MagicMock()
        mock_grpc_server.return_value = mock_server
        with patch(
            "forecasting.serving.server.forecast_pb2_grpc.add_ForecastServiceServicer_to_server"
        ):
            result = build_server(engine, reader, writer, settings)
    assert result == mock_server
