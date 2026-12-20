"""Tests para forecasting.validation (módulo puro, sin dependencias externas)."""

import pandas as pd
import pytest

from forecasting.validation import (
    check_duplicates,
    check_granularity,
    check_negative_counts,
    check_nulls,
    check_ranges,
    check_timestamps_utc,
    coverage_summary,
    detect_config_changes,
    detect_workload_changes,
    failed_checks,
    hourly_completeness,
    missingness_report,
    passed_checks,
    quality_status_counts,
    run_all_checks,
    target_null_report,
)


# ---------------------------------------------------------------------------
# check_timestamps_utc
# ---------------------------------------------------------------------------
def test_check_timestamps_utc_valid():
    frame = pd.DataFrame(
        {"observed_at_utc": pd.to_datetime(["2026-01-01 00:00Z", "2026-01-01 01:00Z"])}
    )
    result = check_timestamps_utc(frame)
    assert result["applicable"] is True
    assert result["passed"] is True
    assert result["unparseable"] == 0
    assert result["not_explicitly_utc"] == 0


def test_check_timestamps_utc_not_applicable():
    result = check_timestamps_utc(pd.DataFrame({"a": [1]}))
    assert result["applicable"] is False

    result = check_timestamps_utc(pd.DataFrame({"observed_at_utc": []}))
    assert result["applicable"] is False


# ---------------------------------------------------------------------------
# check_granularity
# ---------------------------------------------------------------------------
def test_check_granularity_applicable():
    times = pd.date_range("2026-01-01", periods=5, freq="1min", tz="UTC")
    frame = pd.DataFrame(
        {"observed_at_utc": times, "interval_seconds": [60] * 5}
    )
    result = check_granularity(frame)
    assert result["applicable"] is True
    assert result["expected_interval_seconds"] == 60
    assert result["passed"] is True


def test_check_granularity_not_applicable():
    result = check_granularity(pd.DataFrame({"a": [1]}))
    assert result["applicable"] is False


# ---------------------------------------------------------------------------
# check_duplicates
# ---------------------------------------------------------------------------
def test_check_duplicates_no_duplicates():
    frame = pd.DataFrame(
        {
            "metric_code": ["cpu", "cpu", "mem"],
            "observed_at_utc": pd.to_datetime(["2026-01-01", "2026-01-02", "2026-01-01"]),
        }
    )
    result = check_duplicates(frame, ("metric_code", "observed_at_utc"))
    assert result["applicable"] is True
    assert result["duplicated_rows"] == 0
    assert result["passed"] is True


def test_check_duplicates_with_duplicates():
    frame = pd.DataFrame(
        {
            "metric_code": ["cpu", "cpu", "cpu"],
            "observed_at_utc": pd.to_datetime(["2026-01-01", "2026-01-01", "2026-01-01"]),
        }
    )
    result = check_duplicates(frame, ("metric_code", "observed_at_utc"))
    assert result["applicable"] is True
    assert result["duplicated_rows"] == 3
    assert result["passed"] is False


def test_check_duplicates_keys_missing_not_applicable():
    frame = pd.DataFrame({"a": [1, 2]})
    result = check_duplicates(frame, ("metric_code", "observed_at_utc"))
    assert result["applicable"] is False


# ---------------------------------------------------------------------------
# check_nulls
# ---------------------------------------------------------------------------
def test_check_nulls_no_nulls():
    frame = pd.DataFrame({"a": [1.0, 2.0], "b": [3.0, 4.0]})
    result = check_nulls(frame, ["a", "b"])
    assert result["applicable"] is True
    assert result["passed"] is True
    assert result["null_counts"] == {"a": 0, "b": 0}


def test_check_nulls_with_nulls():
    frame = pd.DataFrame({"a": [1.0, None], "b": [3.0, 4.0]})
    result = check_nulls(frame, ["a", "b"])
    assert result["passed"] is False
    assert result["null_counts"] == {"a": 1, "b": 0}


def test_check_nulls_column_not_present_skipped():
    frame = pd.DataFrame({"a": [1.0, 2.0]})
    result = check_nulls(frame, ["a", "missing"])
    assert result["null_counts"] == {"a": 0}


# ---------------------------------------------------------------------------
# check_ranges
# ---------------------------------------------------------------------------
def test_check_ranges_all_valid():
    frame = pd.DataFrame({"cpu_percent": [10.0, 50.0, 90.0]})
    result = check_ranges(frame, {"cpu_percent": (0.0, 100.0)})
    assert result["applicable"] is True
    assert result["passed"] is True


def test_check_ranges_violations():
    frame = pd.DataFrame({"cpu_percent": [10.0, 150.0, -5.0]})
    result = check_ranges(frame, {"cpu_percent": (0.0, 100.0)})
    assert result["passed"] is False
    assert result["by_metric"]["cpu_percent"]["out_of_range_rows"] == 2


def test_check_ranges_column_missing_skipped():
    frame = pd.DataFrame({"a": [1.0]})
    result = check_ranges(frame, {"cpu_percent": (0.0, 100.0)})
    assert result["applicable"] is False


# ---------------------------------------------------------------------------
# check_negative_counts
# ---------------------------------------------------------------------------
def test_check_negative_counts_ok():
    frame = pd.DataFrame({"sessions_count": [1, 2, 3]})
    result = check_negative_counts(frame, ["sessions_count"])
    assert result["passed"] is True


def test_check_negative_counts_violation():
    frame = pd.DataFrame({"sessions_count": [1, -2, 3]})
    result = check_negative_counts(frame, ["sessions_count"])
    assert result["passed"] is False
    assert result["by_metric"]["sessions_count"] == 1


# ---------------------------------------------------------------------------
# hourly_completeness
# ---------------------------------------------------------------------------
def test_hourly_completeness():
    times = pd.to_datetime(
        ["2026-01-01 00:00Z"] * 60 + ["2026-01-01 01:00Z"] * 30
    )
    frame = pd.DataFrame(
        {"observed_at_utc": times, "metric_code": ["cpu"] * 90}
    )
    result = hourly_completeness(frame, expected_per_hour=60)
    assert len(result) == 2
    assert result.iloc[0]["coverage"] == 1.0
    assert bool(result.iloc[0]["complete"]) is True
    assert result.iloc[1]["coverage"] == 0.5
    assert bool(result.iloc[1]["complete"]) is False


def test_hourly_completeness_empty():
    result = hourly_completeness(pd.DataFrame())
    assert len(result) == 0


# ---------------------------------------------------------------------------
# quality_status_counts
# ---------------------------------------------------------------------------
def test_quality_status_counts():
    frame = pd.DataFrame(
        {"quality_status": ["ok", "ok", "invalid", None]}
    )
    result = quality_status_counts(frame)
    assert result["applicable"] is True
    assert result["invalid_rows"] == 1
    assert result["passed"] is False


def test_quality_status_counts_not_applicable():
    result = quality_status_counts(pd.DataFrame({"a": [1]}))
    assert result["applicable"] is False


# ---------------------------------------------------------------------------
# detect_workload_changes
# ---------------------------------------------------------------------------
def test_detect_workload_changes():
    frame = pd.DataFrame(
        {
            "period_start_utc": pd.to_datetime(
                ["2026-01-01", "2026-01-02", "2026-01-03"], utc=True
            ),
            "workload_class": ["low", "low", "high"],
        }
    )
    result = detect_workload_changes(frame)
    assert result["applicable"] is True
    assert result["n_changes"] == 1
    assert "low" in result["distinct_classes"]
    assert "high" in result["distinct_classes"]


def test_detect_workload_changes_not_applicable():
    result = detect_workload_changes(pd.DataFrame({"a": [1]}))
    assert result["applicable"] is False


# ---------------------------------------------------------------------------
# detect_config_changes
# ---------------------------------------------------------------------------
def test_detect_config_changes_stable():
    frame = pd.DataFrame(
        {
            "period_start_utc": pd.to_datetime(
                ["2026-01-01", "2026-01-02"], utc=True
            ),
            "sku_id": ["sku1", "sku1"],
            "compute_model": ["m1", "m1"],
            "capacity_vcores": [4, 4],
        }
    )
    result = detect_config_changes(frame)
    assert result["applicable"] is True
    assert result["stable"] is True
    assert result["n_changes"] == 0


def test_detect_config_changes_unstable():
    frame = pd.DataFrame(
        {
            "period_start_utc": pd.to_datetime(
                ["2026-01-01", "2026-01-02"], utc=True
            ),
            "sku_id": ["sku1", "sku2"],
            "compute_model": ["m1", "m1"],
            "capacity_vcores": [4, 4],
        }
    )
    result = detect_config_changes(frame)
    assert result["stable"] is False
    assert result["n_changes"] == 1


def test_detect_config_changes_not_applicable():
    result = detect_config_changes(pd.DataFrame({"a": [1]}))
    assert result["applicable"] is False


# ---------------------------------------------------------------------------
# target_null_report
# ---------------------------------------------------------------------------
def test_target_null_report():
    frame = pd.DataFrame(
        {"target_a": [1.0, 2.0, None], "target_b": [4.0, 5.0, 6.0]}
    )
    result = target_null_report(frame, ["target_a", "target_b"])
    assert result["applicable"] is True
    assert result["by_target"]["target_a"]["nulls"] == 1
    assert result["by_target"]["target_a"]["non_null"] == 2
    assert result["by_target"]["target_b"]["nulls"] == 0


def test_target_null_report_column_missing_skipped():
    frame = pd.DataFrame({"a": [1.0]})
    result = target_null_report(frame, ["a", "missing"])
    assert "missing" not in result["by_target"]


# ---------------------------------------------------------------------------
# missingness_report
# ---------------------------------------------------------------------------
def test_missingness_report():
    frame = pd.DataFrame({"a": [1.0, None, 3.0], "b": [4.0, 5.0, 6.0]})
    result = missingness_report(frame, ["a", "b"])
    assert len(result) == 2
    assert result.iloc[0]["nulls"] == 1
    assert result.iloc[1]["nulls"] == 0


def test_missingness_report_column_missing_skipped():
    frame = pd.DataFrame({"a": [1.0]})
    result = missingness_report(frame, ["a", "missing"])
    assert len(result) == 1


# ---------------------------------------------------------------------------
# coverage_summary
# ---------------------------------------------------------------------------
def test_coverage_summary():
    times = pd.to_datetime(["2026-01-01", "2026-01-02"], utc=True)
    frame = pd.DataFrame({"period_start_utc": times})
    result = coverage_summary(frame)
    assert result["applicable"] is True
    assert result["windows"] == 2
    assert result["duration_hours"] == 24.0


def test_coverage_summary_empty():
    result = coverage_summary(pd.DataFrame())
    assert result["applicable"] is False


# ---------------------------------------------------------------------------
# run_all_checks / passed_checks / failed_checks
# ---------------------------------------------------------------------------
def test_run_all_checks_basic():
    readings = pd.DataFrame(
        {
            "observed_at_utc": pd.to_datetime(
                ["2026-01-01 00:00Z", "2026-01-01 01:00Z"], utc=True
            ),
            "metric_code": ["cpu", "cpu"],
            "value": [10.0, 20.0],
        }
    )
    hourly = pd.DataFrame(
        {
            "period_start_utc": pd.to_datetime(["2026-01-01", "2026-01-02"], utc=True),
            "workload_class": ["low", "low"],
        }
    )
    report = run_all_checks(readings, hourly)
    assert "timestamps_utc" in report
    assert "granularity" in report
    assert "duplicates" in report


def test_passed_and_failed_checks():
    report = {
        "check_a": {"applicable": True, "passed": True},
        "check_b": {"applicable": True, "passed": False},
        "check_c": {"applicable": False, "passed": True},
    }
    assert passed_checks(report) == ["check_a"]
    assert failed_checks(report) == ["check_b"]
