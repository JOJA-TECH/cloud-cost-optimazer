"""Tests para forecasting.evaluation (métricas puras con numpy/pandas)."""

import numpy as np
import pandas as pd
import pytest

from forecasting.evaluation import (
    EPS,
    ResidualInterval,
    evaluate,
    grouped_evaluation,
    interval_metrics,
    leakage_report,
    mae,
    mape,
    mase,
    naive_scale,
    outlier_report,
    residual_interval,
    rmse,
    smape,
    stationarity_test,
    summarise,
    unit_coherence,
)


# ---------------------------------------------------------------------------
# mae
# ---------------------------------------------------------------------------
def test_mae_basic():
    y_true = np.array([1.0, 2.0, 3.0])
    y_pred = np.array([1.5, 2.5, 2.5])
    assert mae(y_true, y_pred) == pytest.approx(0.5)


def test_mae_perfect():
    y_true = np.array([1.0, 2.0, 3.0])
    assert mae(y_true, y_true) == 0.0


# ---------------------------------------------------------------------------
# rmse
# ---------------------------------------------------------------------------
def test_rmse_basic():
    y_true = np.array([1.0, 2.0, 3.0])
    y_pred = np.array([2.0, 2.0, 2.0])
    expected = ((1.0 + 0.0 + 1.0) / 3.0) ** 0.5
    assert rmse(y_true, y_pred) == pytest.approx(expected)


# ---------------------------------------------------------------------------
# smape
# ---------------------------------------------------------------------------
def test_smape_basic():
    y_true = np.array([10.0, 20.0])
    y_pred = np.array([10.0, 25.0])
    result = smape(y_true, y_pred)
    assert result >= 0.0


def test_smape_both_zero():
    y_true = np.array([0.0, 0.0])
    y_pred = np.array([0.0, 0.0])
    assert smape(y_true, y_pred) == 0.0


# ---------------------------------------------------------------------------
# mape
# ---------------------------------------------------------------------------
def test_mape_basic():
    y_true = np.array([10.0, 20.0, 30.0])
    y_pred = np.array([10.0, 20.0, 30.0])
    assert mape(y_true, y_pred) == 0.0


def test_mape_all_zero_returns_nan():
    y_true = np.array([0.0, 0.0])
    y_pred = np.array([1.0, 2.0])
    assert np.isnan(mape(y_true, y_pred))


# ---------------------------------------------------------------------------
# naive_scale
# ---------------------------------------------------------------------------
def test_naive_scale_basic():
    s = pd.Series([1.0, 2.0, 4.0, 7.0])
    result = naive_scale(s)
    # diffs: [1, 2, 3], mean = 2.0
    assert result == pytest.approx(2.0)


def test_naive_scale_too_short():
    s = pd.Series([1.0])
    assert np.isnan(naive_scale(s))


# ---------------------------------------------------------------------------
# mase
# ---------------------------------------------------------------------------
def test_mase_basic():
    y_true = np.array([1.0, 2.0, 3.0])
    y_pred = np.array([1.5, 2.5, 2.5])
    scale = 1.0
    assert mase(y_true, y_pred, scale) == pytest.approx(0.5)


def test_mase_zero_scale():
    y_true = np.array([1.0, 2.0])
    y_pred = np.array([1.5, 2.5])
    assert np.isnan(mase(y_true, y_pred, 0.0))


# ---------------------------------------------------------------------------
# evaluate
# ---------------------------------------------------------------------------
def test_evaluate_basic():
    y_true = [1.0, 2.0, 3.0]
    y_pred = [1.0, 2.0, 3.0]
    m = evaluate(y_true, y_pred)
    assert m["n"] == 3
    assert m["mae"] == 0.0
    assert m["rmse"] == 0.0
    assert m["smape"] == 0.0


def test_evaluate_with_scale():
    y_true = [1.0, 2.0, 3.0]
    y_pred = [1.0, 2.0, 3.0]
    m = evaluate(y_true, y_pred, scale=1.0)
    assert m["mase"] == 0.0


def test_evaluate_include_mape():
    y_true = [10.0, 20.0, 30.0]
    y_pred = [10.0, 20.0, 30.0]
    m = evaluate(y_true, y_pred, include_mape=True)
    assert "mape" in m
    assert m["mape"] == 0.0


def test_evaluate_empty():
    m = evaluate([], [])
    assert m["n"] == 0
    assert np.isnan(m["mae"])


def test_evaluate_filters_non_finite():
    y_true = [1.0, np.nan, 3.0]
    y_pred = [1.0, 2.0, 3.0]
    m = evaluate(y_true, y_pred)
    assert m["n"] == 2  # NaN filtrado


# ---------------------------------------------------------------------------
# residual_interval
# ---------------------------------------------------------------------------
def test_residual_interval_basic():
    residuals = [1.0, 2.0, 3.0, 4.0, 5.0]
    interval = residual_interval(residuals, coverage=0.80)
    assert interval.n_residuals == 5
    assert interval.coverage == 0.80
    assert interval.lower_offset < interval.upper_offset


def test_residual_interval_empty():
    interval = residual_interval([], coverage=0.80)
    assert interval.n_residuals == 0
    assert interval.lower_offset == 0.0
    assert interval.upper_offset == 0.0


def test_residual_interval_apply():
    residuals = [1.0, 2.0, 3.0, 4.0, 5.0]
    interval = residual_interval(residuals, coverage=0.80)
    lower, upper = interval.apply(np.array([10.0, 20.0]))
    assert len(lower) == 2
    assert len(upper) == 2


# ---------------------------------------------------------------------------
# interval_metrics
# ---------------------------------------------------------------------------
def test_interval_metrics_basic():
    y_true = [1.0, 2.0, 3.0]
    lower = [0.5, 1.5, 2.5]
    upper = [1.5, 2.5, 3.5]
    m = interval_metrics(y_true, lower, upper)
    assert m["interval_coverage"] == 1.0  # todos dentro
    assert m["n"] == 3


def test_interval_metrics_empty():
    m = interval_metrics([], [], [])
    assert m["n"] == 0
    assert np.isnan(m["interval_coverage"])


# ---------------------------------------------------------------------------
# grouped_evaluation
# ---------------------------------------------------------------------------
def test_grouped_evaluation():
    frame = pd.DataFrame(
        {
            "y_true": [1.0, 2.0, 3.0, 4.0],
            "y_pred": [1.0, 2.0, 3.0, 4.0],
            "workload_class": ["low", "low", "high", "high"],
        }
    )
    results = grouped_evaluation(
        frame, y_true_col="y_true", y_pred_col="y_pred",
        group_keys=["workload_class"],
    )
    assert len(results) == 2
    groups = {r["value"] for r in results}
    assert groups == {"low", "high"}
    for r in results:
        assert r["mae"] == 0.0


def test_grouped_evaluation_missing_key_skipped():
    frame = pd.DataFrame({"y_true": [1.0], "y_pred": [1.0]})
    results = grouped_evaluation(
        frame, y_true_col="y_true", y_pred_col="y_pred",
        group_keys=["nonexistent_column"],
    )
    assert results == []


# ---------------------------------------------------------------------------
# outlier_report
# ---------------------------------------------------------------------------
def test_outlier_report_basic():
    residuals = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 100.0]
    report = outlier_report(residuals)
    assert report["available"] is True
    assert report["n_outliers"] >= 0


def test_outlier_report_too_few():
    report = outlier_report([1.0, 2.0, 3.0])
    assert report["available"] is False


# ---------------------------------------------------------------------------
# unit_coherence
# ---------------------------------------------------------------------------
def test_unit_coherence_coherent():
    result = unit_coherence([10.0, 20.0, 30.0], lower=0.0, upper=100.0, unit="percent", name="cpu")
    assert result["coherent"] is True
    assert result["out_of_range_rows"] == 0


def test_unit_coherence_not_coherent():
    result = unit_coherence([10.0, 150.0, 30.0], lower=0.0, upper=100.0, unit="percent", name="cpu")
    assert result["coherent"] is False
    assert result["out_of_range_rows"] == 1


# ---------------------------------------------------------------------------
# summarise
# ---------------------------------------------------------------------------
def test_summarise_basic():
    entries = [{"a": 1, "b": 2}, {"a": 3, "b": 4}]
    df = summarise(entries)
    assert len(df) == 2
    assert list(df.columns) == ["a", "b"]


def test_summarise_empty():
    df = summarise([])
    assert len(df) == 0


# ---------------------------------------------------------------------------
# leakage_report
# ---------------------------------------------------------------------------
def test_leakage_report_no_leakage():
    frame = pd.DataFrame(
        {
            "period_start_utc": pd.date_range("2026-01-01", periods=5, freq="h", tz="UTC"),
            "cpu_avg": [10.0, 20.0, 30.0, 40.0, 50.0],
            "workload_intensity": [1.0, 2.0, 3.0, 4.0, 5.0],
        }
    )
    result = leakage_report(frame, ["cpu_avg"], cutoff_index=2)
    assert result["available"] is True
    assert result["no_leakage"] is True


def test_leakage_report_cutoff_out_of_range():
    frame = pd.DataFrame({"a": [1.0, 2.0]})
    result = leakage_report(frame, ["a"], cutoff_index=0)
    assert result["available"] is False
