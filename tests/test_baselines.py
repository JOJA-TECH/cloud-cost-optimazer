"""Tests para forecasting.baselines (módulo puro, sin dependencias externas)."""

import numpy as np
import pandas as pd
import pytest

from forecasting.baselines import (
    BaselineSpec,
    add_group_bands,
    baseline_predictions,
    build_baselines,
    moving_average,
    naive_last,
    predict_baseline,
    seasonal_naive,
)


@pytest.fixture
def series():
    return pd.Series([10.0, 20.0, 30.0, 40.0, 50.0], name="cpu_avg")


# ---------------------------------------------------------------------------
# naive_last
# ---------------------------------------------------------------------------
def test_naive_last_returns_same_values(series):
    result = naive_last(series)
    np.testing.assert_allclose(result, series.to_numpy(dtype=float))


def test_naive_last_empty_series():
    result = naive_last(pd.Series([], dtype=float))
    assert len(result) == 0


# ---------------------------------------------------------------------------
# moving_average
# ---------------------------------------------------------------------------
def test_moving_average_default_window(series):
    result = moving_average(series)
    # window=3: [10], [10,20]=15, [10,20,30]=20, [20,30,40]=30, [30,40,50]=40
    expected = np.array([10.0, 15.0, 20.0, 30.0, 40.0])
    np.testing.assert_allclose(result, expected)


def test_moving_average_custom_window(series):
    result = moving_average(series, window=2)
    expected = np.array([10.0, 15.0, 25.0, 35.0, 45.0])
    np.testing.assert_allclose(result, expected)


def test_moving_average_with_nans():
    s = pd.Series([1.0, np.nan, 3.0, np.nan, 5.0])
    result = moving_average(s, window=3)
    # idx0: [1] -> 1; idx1: [1,nan]->1; idx2: [1,nan,3]->2; idx3:[nan,3,nan]->3; idx4:[3,nan,5]->4
    expected = np.array([1.0, 1.0, 2.0, 3.0, 4.0])
    np.testing.assert_allclose(result, expected)


def test_moving_average_window_1_returns_series(series):
    result = moving_average(series, window=1)
    np.testing.assert_allclose(result, series.to_numpy(dtype=float))


# ---------------------------------------------------------------------------
# seasonal_naive
# ---------------------------------------------------------------------------
def test_seasonal_naive_default_period(series):
    result = seasonal_naive(series, period=1)
    # source = index + 1 - 1 = index: devuelve la misma serie
    np.testing.assert_allclose(result, series.to_numpy(dtype=float))


def test_seasonal_naive_period_larger_than_series():
    s = pd.Series([10.0, 20.0, 30.0, 40.0, 50.0], name="cpu_avg")
    result = seasonal_naive(s, period=100)
    assert np.all(np.isnan(result))


def test_seasonal_naive_empty_series():
    result = seasonal_naive(pd.Series([], dtype=float))
    assert len(result) == 0


# ---------------------------------------------------------------------------
# predict_baseline
# ---------------------------------------------------------------------------
def test_predict_baseline_naive_last(series):
    spec = BaselineSpec("naive_last", "naive_last", {})
    result = predict_baseline(spec, series)
    np.testing.assert_allclose(result, series.to_numpy(dtype=float))


def test_predict_baseline_moving_average(series):
    spec = BaselineSpec("moving_average", "moving_average", {"window": 2})
    result = predict_baseline(spec, series)
    expected = np.array([10.0, 15.0, 25.0, 35.0, 45.0])
    np.testing.assert_allclose(result, expected)


def test_predict_baseline_seasonal_naive(series):
    spec = BaselineSpec("seasonal_naive", "seasonal_naive", {"period": 1})
    result = predict_baseline(spec, series)
    np.testing.assert_allclose(result, series.to_numpy(dtype=float))


def test_predict_baseline_unknown_kind_raises():
    spec = BaselineSpec("x", "unknown_kind", {})
    with pytest.raises(ValueError, match="unknown baseline kind"):
        predict_baseline(spec, pd.Series([1.0, 2.0]))


# ---------------------------------------------------------------------------
# build_baselines
# ---------------------------------------------------------------------------
def test_build_baselines_returns_catalogue():
    series = pd.Series([1.0, 2.0, 3.0])
    specs = build_baselines(series)
    assert set(specs.keys()) == {"naive_last", "moving_average", "seasonal_naive"}
    assert specs["naive_last"].kind == "naive_last"
    assert specs["moving_average"].params == {"window": 3}
    assert specs["seasonal_naive"].params == {"period": 24}


def test_build_baselines_custom_period():
    specs = build_baselines(pd.Series([1.0, 2.0]), seasonal_period=12)
    assert specs["seasonal_naive"].params == {"period": 12}


# ---------------------------------------------------------------------------
# baseline_predictions
# ---------------------------------------------------------------------------
def test_baseline_predictions_output_columns():
    frame = pd.DataFrame(
        {
            "period_start_utc": pd.date_range("2026-01-01", periods=5, freq="h", tz="UTC"),
            "cpu_avg": [10.0, 20.0, 30.0, 40.0, 50.0],
        }
    )
    out = baseline_predictions(frame, target="target_cpu_avg_next1h")
    assert "period_start_utc" in out.columns
    assert "pred_naive_last" in out.columns
    assert "pred_moving_average" in out.columns
    assert "pred_seasonal_naive" in out.columns
    assert len(out) == 5


# ---------------------------------------------------------------------------
# add_group_bands
# ---------------------------------------------------------------------------
def test_add_group_bands_intensity_and_peak():
    frame = pd.DataFrame(
        {
            "workload_intensity": [0.2, 0.5, 0.9],
            "period_start_utc": pd.to_datetime(
                ["2026-01-01 02:00", "2026-01-01 10:00", "2026-01-01 14:00"], utc=True
            ),
        }
    )
    out = add_group_bands(frame)
    assert "intensity_band" in out.columns
    assert "peak_band" in out.columns


def test_add_group_bands_missing_columns_are_filled():
    frame = pd.DataFrame({"workload_class": ["a", None], "quality_status": [None, "b"]})
    out = add_group_bands(frame)
    assert out["workload_class"].tolist() == ["a", "unknown"]
    assert out["quality_status"].tolist() == ["unknown", "b"]
