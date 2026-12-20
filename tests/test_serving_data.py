"""Tests para forecasting.serving.data (mocks de DB, sin PostgreSQL real)."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pandas as pd
import pytest

from forecasting.serving.data import (
    FEATURE_SNAPSHOT_COLUMNS,
    ForecastWriter,
    FeatureStoreReader,
    HORIZON_TO_STEP,
    TARGET_TO_METRIC,
)


# ---------------------------------------------------------------------------
# FeatureStoreReader
# ---------------------------------------------------------------------------
def test_reader_empty_dsn_raises():
    with pytest.raises(Exception, match="FORECAST_DATA_DSN is not configured"):
        FeatureStoreReader("")


def test_reader_feature_snapshot_columns():
    assert "period_start_utc" in FEATURE_SNAPSHOT_COLUMNS
    assert "cpu_avg" in FEATURE_SNAPSHOT_COLUMNS
    assert "workload_intensity" in FEATURE_SNAPSHOT_COLUMNS


# ---------------------------------------------------------------------------
# ForecastWriter
# ---------------------------------------------------------------------------
def test_writer_empty_dsn_raises():
    with pytest.raises(Exception, match="FORECAST_DATA_DSN is not configured"):
        ForecastWriter("")


# ---------------------------------------------------------------------------
# TARGET_TO_METRIC / HORIZON_TO_STEP
# ---------------------------------------------------------------------------
def test_target_to_metric_mapping():
    assert TARGET_TO_METRIC["target_cpu_avg_next1h"] == "cpu_avg"
    assert TARGET_TO_METRIC["target_workload_next1h"] == "workload_intensity"
    assert TARGET_TO_METRIC["target_storage_next1h"] == "storage_used_bytes"


def test_horizon_to_step_mapping():
    assert HORIZON_TO_STEP[60] == (1, "1h")
