"""Tests para forecasting.serving.config (variables de entorno, sin dependencias externas)."""

import os
from pathlib import Path

import pytest

from forecasting.serving.config import (
    DEFAULT_GRPC_ADDR,
    DEFAULT_MAX_STALE_MINUTES,
    DEFAULT_SUPPORTED_HORIZON_MINUTES,
    ServingSettings,
    _env,
    _is_loopback,
    load_settings,
)


# ---------------------------------------------------------------------------
# _env
# ---------------------------------------------------------------------------
def test_env_returns_default_when_missing(monkeypatch):
    monkeypatch.delenv("NONEXISTENT_VAR", raising=False)
    assert _env("NONEXISTENT_VAR", "default") == "default"


def test_env_returns_value_when_present(monkeypatch):
    monkeypatch.setenv("MY_VAR", "my_value")
    assert _env("MY_VAR", "default") == "my_value"


# ---------------------------------------------------------------------------
# _is_loopback
# ---------------------------------------------------------------------------
def test_is_loopback():
    assert _is_loopback("127.0.0.1") is True
    assert _is_loopback("::1") is True
    assert _is_loopback("localhost") is True
    assert _is_loopback("127.0.0.2") is True
    assert _is_loopback("0.0.0.0") is False
    assert _is_loopback("192.168.1.1") is False


# ---------------------------------------------------------------------------
# ServingSettings
# ---------------------------------------------------------------------------
def test_serving_settings_is_loopback_property():
    s = ServingSettings(
        grpc_addr="127.0.0.1:50051",
        model_dir=Path("/tmp"),
        data_dsn="",
        max_stale_minutes=120,
        supported_horizon_minutes=60,
        max_receive_message_mb=4,
        max_concurrent_streams=100,
        db_timeout_seconds=10,
        tls_mode="disabled",
        tls_cert_file=None,
        tls_key_file=None,
        tls_ca_file=None,
        default_model_version="",
        default_target="",
    )
    assert s.is_loopback is True
    assert s.require_tls() is False


def test_serving_settings_require_tls_non_loopback():
    s = ServingSettings(
        grpc_addr="10.0.0.1:50051",
        model_dir=Path("/tmp"),
        data_dsn="",
        max_stale_minutes=120,
        supported_horizon_minutes=60,
        max_receive_message_mb=4,
        max_concurrent_streams=100,
        db_timeout_seconds=10,
        tls_mode="disabled",
        tls_cert_file=None,
        tls_key_file=None,
        tls_ca_file=None,
        default_model_version="",
        default_target="",
    )
    assert s.is_loopback is False
    assert s.require_tls() is True


def test_serving_settings_require_tls_mode_required():
    s = ServingSettings(
        grpc_addr="127.0.0.1:50051",
        model_dir=Path("/tmp"),
        data_dsn="",
        max_stale_minutes=120,
        supported_horizon_minutes=60,
        max_receive_message_mb=4,
        max_concurrent_streams=100,
        db_timeout_seconds=10,
        tls_mode="required",
        tls_cert_file="/tmp/cert.pem",
        tls_key_file="/tmp/key.pem",
        tls_ca_file=None,
        default_model_version="",
        default_target="",
    )
    assert s.require_tls() is True


# ---------------------------------------------------------------------------
# load_settings
# ---------------------------------------------------------------------------
def test_load_settings_defaults(monkeypatch, tmp_path):
    # Limpiar variables de entorno relevantes
    for key in [
        "FORECAST_GRPC_ADDR", "FORECAST_MODEL_DIR", "FORECAST_DATA_DSN",
        "FORECAST_MAX_STALE_MINUTES", "FORECAST_SUPPORTED_HORIZON_MINUTES",
        "FORECAST_MAX_RECEIVE_MESSAGE_MB", "FORECAST_MAX_CONCURRENT_STREAMS",
        "FORECAST_DB_TIMEOUT_SECONDS", "FORECAST_TLS_MODE",
        "FORECAST_TLS_CERT_FILE", "FORECAST_TLS_KEY_FILE", "FORECAST_TLS_CA_FILE",
        "FORECAST_MODEL_VERSION", "FORECAST_DEFAULT_TARGET",
    ]:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("FORECAST_MODEL_DIR", str(tmp_path))

    s = load_settings()
    assert s.grpc_addr == DEFAULT_GRPC_ADDR
    assert s.model_dir == tmp_path
    assert s.max_stale_minutes == DEFAULT_MAX_STALE_MINUTES
    assert s.supported_horizon_minutes == DEFAULT_SUPPORTED_HORIZON_MINUTES
    assert s.tls_mode == "disabled"
    assert s.require_tls() is False


def test_load_settings_custom_values(monkeypatch, tmp_path):
    monkeypatch.setenv("FORECAST_MODEL_DIR", str(tmp_path))
    monkeypatch.setenv("FORECAST_GRPC_ADDR", "0.0.0.0:9090")
    monkeypatch.setenv("FORECAST_MAX_STALE_MINUTES", "30")
    monkeypatch.setenv("FORECAST_TLS_MODE", "required")
    monkeypatch.setenv("FORECAST_TLS_CERT_FILE", "/tmp/cert.pem")
    monkeypatch.setenv("FORECAST_TLS_KEY_FILE", "/tmp/key.pem")

    s = load_settings()
    assert s.grpc_addr == "0.0.0.0:9090"
    assert s.max_stale_minutes == 30
    assert s.tls_mode == "required"
    assert s.require_tls() is True


def test_load_settings_missing_model_dir_raises(monkeypatch):
    for key in ["FORECAST_MODEL_DIR"]:
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(ValueError, match="FORECAST_MODEL_DIR is required"):
        load_settings()


def test_load_settings_model_dir_not_directory_raises(monkeypatch, tmp_path):
    monkeypatch.setenv("FORECAST_MODEL_DIR", str(tmp_path / "nonexistent"))
    with pytest.raises(ValueError, match="is not a directory"):
        load_settings()


def test_load_settings_non_local_without_tls_raises(monkeypatch, tmp_path):
    monkeypatch.setenv("FORECAST_MODEL_DIR", str(tmp_path))
    monkeypatch.setenv("FORECAST_GRPC_ADDR", "10.0.0.1:50051")
    monkeypatch.setenv("FORECAST_TLS_MODE", "disabled")
    with pytest.raises(ValueError, match="non-local gRPC listener requires"):
        load_settings()


def test_load_settings_tls_required_without_cert_raises(monkeypatch, tmp_path):
    monkeypatch.setenv("FORECAST_MODEL_DIR", str(tmp_path))
    monkeypatch.setenv("FORECAST_TLS_MODE", "required")
    monkeypatch.setenv("FORECAST_TLS_CERT_FILE", "")
    monkeypatch.setenv("FORECAST_TLS_KEY_FILE", "/tmp/key.pem")
    with pytest.raises(ValueError, match="FORECAST_TLS_CERT_FILE is required"):
        load_settings()


def test_load_settings_tls_required_without_key_raises(monkeypatch, tmp_path):
    monkeypatch.setenv("FORECAST_MODEL_DIR", str(tmp_path))
    monkeypatch.setenv("FORECAST_TLS_MODE", "required")
    monkeypatch.setenv("FORECAST_TLS_CERT_FILE", "/tmp/cert.pem")
    monkeypatch.setenv("FORECAST_TLS_KEY_FILE", "")
    with pytest.raises(ValueError, match="FORECAST_TLS_KEY_FILE is required"):
        load_settings()


def test_load_settings_invalid_int_uses_default(monkeypatch, tmp_path):
    monkeypatch.setenv("FORECAST_MODEL_DIR", str(tmp_path))
    monkeypatch.setenv("FORECAST_MAX_STALE_MINUTES", "not_a_number")
    s = load_settings()
    assert s.max_stale_minutes == DEFAULT_MAX_STALE_MINUTES
