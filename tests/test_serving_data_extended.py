"""Tests extendidos para forecasting.serving.data (mocks simplificados)."""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from forecasting.serving.data import (
    FeatureStoreReader,
    ForecastWriter,
    HORIZON_TO_STEP,
    TARGET_TO_METRIC,
)


# ---------------------------------------------------------------------------
# FeatureStoreReader.resource_exists (mock read_frame a nivel de módulo)
# ---------------------------------------------------------------------------
def test_resource_exists_true(monkeypatch):
    import forecasting.serving.data as data_mod

    monkeypatch.setattr(
        data_mod,
        "read_frame",
        lambda conn, *args, **kwargs: pd.DataFrame({"ok": [1]}),
    )
    reader = FeatureStoreReader("postgresql://user:pass@host:5432/db")
    reader.connect = MagicMock()
    conn = MagicMock()
    reader.connect.return_value.__enter__.return_value = conn
    conn.cursor.return_value.__enter__.return_value = MagicMock()

    assert reader.resource_exists("res-1") is True


def test_resource_exists_false(monkeypatch):
    import forecasting.serving.data as data_mod

    monkeypatch.setattr(
        data_mod,
        "read_frame",
        lambda conn, *args, **kwargs: pd.DataFrame(),
    )
    reader = FeatureStoreReader("postgresql://user:pass@host:5432/db")
    reader.connect = MagicMock()
    conn = MagicMock()
    reader.connect.return_value.__enter__.return_value = conn
    conn.cursor.return_value.__enter__.return_value = MagicMock()

    assert reader.resource_exists("res-1") is False


# ---------------------------------------------------------------------------
# FeatureStoreReader.fetch_hourly_features
# ---------------------------------------------------------------------------
def test_fetch_hourly_features(monkeypatch):
    import forecasting.serving.data as data_mod

    monkeypatch.setattr(
        data_mod,
        "read_frame",
        lambda conn, *args, **kwargs: pd.DataFrame(
            {
                "period_start_utc": pd.to_datetime(
                    ["2026-01-01 00:00", "2026-01-01 01:00"], utc=True
                ),
                "cpu_avg": [10.0, 20.0],
                "workload_intensity": [1.0, 2.0],
            }
        ),
    )
    reader = FeatureStoreReader("postgresql://user:pass@host:5432/db")
    reader.connect = MagicMock()
    conn = MagicMock()
    reader.connect.return_value.__enter__.return_value = conn
    conn.cursor.return_value.__enter__.return_value = MagicMock()

    result = reader.fetch_hourly_features("res-1")
    assert len(result) == 2
    assert "cpu_avg" in result.columns


# ---------------------------------------------------------------------------
# ForecastWriter.resolve_resource_id
# ---------------------------------------------------------------------------
def test_resolve_resource_id(monkeypatch):
    import forecasting.serving.data as data_mod

    monkeypatch.setattr(
        data_mod,
        "query",
        lambda conn, *args, **kwargs: [{"resource_id": 42}],
    )
    writer = ForecastWriter("postgresql://user:pass@host:5432/db")
    writer.connect = MagicMock()
    conn = MagicMock()
    writer.connect.return_value.__enter__.return_value = conn
    conn.cursor.return_value.__enter__.return_value = MagicMock()

    assert writer.resolve_resource_id("res-1") == 42


def test_resolve_resource_id_not_found(monkeypatch):
    import forecasting.serving.data as data_mod

    monkeypatch.setattr(
        data_mod,
        "query",
        lambda conn, *args, **kwargs: [],
    )
    writer = ForecastWriter("postgresql://user:pass@host:5432/db")
    writer.connect = MagicMock()
    conn = MagicMock()
    writer.connect.return_value.__enter__.return_value = conn
    conn.cursor.return_value.__enter__.return_value = MagicMock()

    with pytest.raises(data_mod.FeatureStoreError, match="resource not found"):
        writer.resolve_resource_id("res-1")


# ---------------------------------------------------------------------------
# ForecastWriter.resolve_model_version_id
# ---------------------------------------------------------------------------
def test_resolve_model_version_id_found(monkeypatch):
    import forecasting.serving.data as data_mod

    monkeypatch.setattr(
        data_mod,
        "query",
        lambda conn, *args, **kwargs: [{"model_version_id": 7}],
    )
    writer = ForecastWriter("postgresql://user:pass@host:5432/db")
    writer.connect = MagicMock()
    conn = MagicMock()
    writer.connect.return_value.__enter__.return_value = conn
    conn.cursor.return_value.__enter__.return_value = MagicMock()

    assert writer.resolve_model_version_id("my_model", "3.2.1") == 7


def test_resolve_model_version_id_not_found(monkeypatch):
    import forecasting.serving.data as data_mod

    monkeypatch.setattr(
        data_mod,
        "query",
        lambda conn, *args, **kwargs: [],
    )
    writer = ForecastWriter("postgresql://user:pass@host:5432/db")
    writer.connect = MagicMock()
    conn = MagicMock()
    writer.connect.return_value.__enter__.return_value = conn
    conn.cursor.return_value.__enter__.return_value = MagicMock()

    with pytest.raises(data_mod.FeatureStoreError, match="unregistered model"):
        writer.resolve_model_version_id("my_model", "3.2.1")


# ---------------------------------------------------------------------------
# ForecastWriter.persist_forecast (camino feliz)
# ---------------------------------------------------------------------------
def test_persist_forecast_happy_path(monkeypatch):
    from uuid import UUID
    import forecasting.serving.data as data_mod

    monkeypatch.setattr(
        data_mod,
        "query",
        MagicMock(side_effect=[[{"resource_id": 1}], [{"model_version_id": 7}]]),
    )
    monkeypatch.setattr(
        data_mod,
        "uuid4",
        lambda: UUID("12345678-1234-5678-1234-567812345678"),
    )

    writer = ForecastWriter("postgresql://user:pass@host:5432/db")
    writer.connect = MagicMock()
    conn = MagicMock()
    writer.connect.return_value.__enter__.return_value = conn
    cur = MagicMock()
    conn.cursor.return_value.__enter__.return_value = cur
    cur.fetchone.return_value = (UUID("12345678-1234-5678-1234-567812345678"),)

    result = writer.persist_forecast(
        resource_uid="res-1",
        target="target_cpu_avg_next1h",
        model_name="m",
        model_version="1.0.0",
        horizon_minutes=60,
        period_start_utc=datetime(2026, 1, 1, tzinfo=UTC),
        y_pred=42.0,
        y_lower=40.0,
        y_upper=45.0,
        alpha=0.2,
    )
    assert str(result) == "12345678-1234-5678-1234-567812345678"
    assert cur.execute.call_args.args[1][:3] == (str(result), 7, 1)
    conn.commit.assert_called_once()


# ---------------------------------------------------------------------------
# TARGET_TO_METRIC / HORIZON_TO_STEP
# ---------------------------------------------------------------------------
def test_target_to_metric_all():
    assert TARGET_TO_METRIC["target_cpu_avg_next1h"] == "cpu_avg"
    assert TARGET_TO_METRIC["target_workload_next1h"] == "workload_intensity"
    assert TARGET_TO_METRIC["target_storage_next1h"] == "storage_used_bytes"


def test_horizon_to_step_all():
    assert HORIZON_TO_STEP[60] == (1, "1h")
