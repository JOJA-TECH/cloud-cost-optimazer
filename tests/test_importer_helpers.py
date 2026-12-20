"""Tests para funciones puras de forecasting.importer (sin dependencias de DB)."""

from datetime import datetime, timezone

import pandas as pd
import pytest

from forecasting.importer import (
    CATALOG_SOURCE_BY_KIND,
    EXPECTED_READINGS_PER_HOUR,
    EXTRA_METRIC_CATALOG,
    ImportReport,
    METRIC_MAP,
    SAMPLE_METRIC_MAP,
    SOURCE_PRIORITY,
    _as_utc,
    _iso,
    _now,
)


# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------
def test_metric_map():
    assert "cpu_percent" in METRIC_MAP
    assert METRIC_MAP["cpu_percent"] == "cpu_percent"
    assert METRIC_MAP["deadlock_count"] == "deadlock"


def test_sample_metric_map():
    assert "query_duration_sample_ms" in SAMPLE_METRIC_MAP
    assert SAMPLE_METRIC_MAP["query_duration_sample_ms"] == "query_duration_ms"


def test_source_priority():
    assert SOURCE_PRIORITY["azure_monitor"] == 0
    assert SOURCE_PRIORITY["sql_diagnostics"] == 1


def test_catalog_source_by_kind():
    assert CATALOG_SOURCE_BY_KIND["azure_monitor"] == "azure_monitor"
    assert CATALOG_SOURCE_BY_KIND["sql_diagnostics"] == "database_watcher"


def test_extra_metric_catalog():
    assert len(EXTRA_METRIC_CATALOG) > 0
    codes = [c[0] for c in EXTRA_METRIC_CATALOG]
    assert "memory_percent" in codes
    assert "workload_intensity" in codes


def test_expected_readings_per_hour():
    assert EXPECTED_READINGS_PER_HOUR == 60


# ---------------------------------------------------------------------------
# ImportReport
# ---------------------------------------------------------------------------
def test_import_report_defaults():
    report = ImportReport()
    assert report.experiment_uid == ""
    assert report.resource_uid == ""
    assert report.resource_id is None
    assert report.metric_readings == 0
    assert report.hourly_features == 0
    assert report.skipped_metric_codes is None
    assert report.extra_resources is None


def test_import_report_as_dict():
    report = ImportReport(
        experiment_uid="exp-1",
        resource_uid="res-1",
        resource_id=42,
        metric_readings=100,
        metric_samples=50,
        skipped_metric_codes=["code1"],
        extra_resources=[{"a": 1}],
    )
    d = report.as_dict()
    assert d["experiment_uid"] == "exp-1"
    assert d["resource_uid"] == "res-1"
    assert d["resource_id"] == 42
    assert d["metric_readings"] == 100
    assert d["metric_samples"] == 50
    assert d["skipped_metric_codes"] == ["code1"]
    assert d["extra_resources"] == [{"a": 1}]


# ---------------------------------------------------------------------------
# _now
# ---------------------------------------------------------------------------
def test_now():
    result = _now()
    assert isinstance(result, datetime)
    assert result.tzinfo == timezone.utc


# ---------------------------------------------------------------------------
# _as_utc
# ---------------------------------------------------------------------------
def test_as_utc_none():
    assert _as_utc(None) is None


def test_as_utc_datetime_naive():
    dt = datetime(2026, 1, 1, 10, 0, 0)
    result = _as_utc(dt)
    assert result.tzinfo == timezone.utc
    assert result.hour == 10


def test_as_utc_datetime_aware():
    dt = datetime(2026, 1, 1, 10, 0, 0, tzinfo=timezone.utc)
    result = _as_utc(dt)
    assert result == dt


def test_as_utc_timestamp():
    result = _as_utc("2026-01-01T10:00:00Z")
    assert result is not None
    assert result.hour == 10


# ---------------------------------------------------------------------------
# _iso
# ---------------------------------------------------------------------------
def test_iso_none():
    assert _iso(None) is None


def test_iso_datetime():
    dt = datetime(2026, 1, 1, 10, 0, 0, tzinfo=timezone.utc)
    result = _iso(dt)
    assert "2026-01-01T10:00:00" in result


def test_iso_timestamp_string():
    result = _iso("2026-01-01T10:00:00Z")
    assert "2026-01-01T10:00:00" in result
