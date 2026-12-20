"""Tests para forecasting.plots (matplotlib, archivos PNG en tmp_path)."""

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from forecasting.plots import (
    generate_all,
    plot_correlation_heatmap,
    plot_cv_results,
    plot_feature_importances,
    plot_interval_comparison,
    plot_missingness,
    plot_target_distribution,
    plot_target_series,
    plot_test_predictions,
    plot_test_residuals,
    plot_workload_vs_cpu,
)


# ---------------------------------------------------------------------------
# plot_target_series
# ---------------------------------------------------------------------------
def test_plot_target_series(tmp_path):
    n = 24
    times = pd.date_range("2026-01-01", periods=n, freq="h", tz="UTC")
    modeling = pd.DataFrame(
        {
            "period_start_utc": times,
            "cpu_avg": np.random.default_rng(0).normal(50, 10, n),
            "target_cpu_avg_next1h": np.random.default_rng(1).normal(50, 10, n),
        }
    )
    train = modeling.iloc[:16]
    validation = modeling.iloc[16:20]
    test = modeling.iloc[20:]
    path = tmp_path / "01_target_series.png"
    result = plot_target_series(modeling, train, validation, test, "target_cpu_avg_next1h", path)
    assert result == path
    assert path.is_file()
    assert path.stat().st_size > 0


# ---------------------------------------------------------------------------
# plot_target_distribution
# ---------------------------------------------------------------------------
def test_plot_target_distribution(tmp_path):
    modeling = pd.DataFrame(
        {"cpu_avg": np.random.default_rng(0).normal(50, 10, 100)}
    )
    path = tmp_path / "02_target_distribution.png"
    result = plot_target_distribution(modeling, path)
    assert result == path
    assert path.is_file()
    assert path.stat().st_size > 0


# ---------------------------------------------------------------------------
# plot_workload_vs_cpu
# ---------------------------------------------------------------------------
def test_plot_workload_vs_cpu(tmp_path):
    modeling = pd.DataFrame(
        {
            "workload_intensity": np.random.default_rng(0).uniform(10, 1000, 50),
            "cpu_avg": np.random.default_rng(1).normal(50, 10, 50),
            "peak_band": ["peak"] * 25 + ["non_peak"] * 25,
        }
    )
    path = tmp_path / "03_workload_vs_cpu.png"
    result = plot_workload_vs_cpu(modeling, path)
    assert result == path
    assert path.is_file()
    assert path.stat().st_size > 0


def test_plot_workload_vs_cpu_no_peak_band(tmp_path):
    modeling = pd.DataFrame(
        {
            "workload_intensity": np.random.default_rng(0).uniform(10, 1000, 50),
            "cpu_avg": np.random.default_rng(1).normal(50, 10, 50),
        }
    )
    path = tmp_path / "03_workload_vs_cpu.png"
    result = plot_workload_vs_cpu(modeling, path)
    assert path.is_file()


# ---------------------------------------------------------------------------
# plot_missingness
# ---------------------------------------------------------------------------
def test_plot_missingness(tmp_path):
    modeling = pd.DataFrame(
        {
            "cpu_avg": [1.0, None, 3.0, 4.0, 5.0],
            "workload_intensity": [1.0, 2.0, None, 4.0, 5.0],
            "storage_used_bytes": [100.0, 200.0, 300.0, None, 500.0],
        }
    )
    path = tmp_path / "04_missingness.png"
    result = plot_missingness(modeling, path)
    assert result == path
    assert path.is_file()
    assert path.stat().st_size > 0


# ---------------------------------------------------------------------------
# plot_correlation_heatmap
# ---------------------------------------------------------------------------
def test_plot_correlation_heatmap(tmp_path):
    X_calib = pd.DataFrame(
        np.random.default_rng(0).normal(0, 1, (20, 5)),
        columns=["a", "b", "c", "d", "e"],
    )
    path = tmp_path / "05_correlation_heatmap.png"
    result = plot_correlation_heatmap(X_calib, path)
    assert result == path
    assert path.is_file()
    assert path.stat().st_size > 0


# ---------------------------------------------------------------------------
# plot_feature_importances
# ---------------------------------------------------------------------------
def test_plot_feature_importances(tmp_path):
    importances = [
        {"feature": "a", "importance_mean": 0.5},
        {"feature": "b", "importance_mean": -0.2},
        {"feature": "c", "importance_mean": 0.1},
    ]
    selected = ["a", "c"]
    path = tmp_path / "06_feature_importances.png"
    result = plot_feature_importances(importances, selected, path)
    assert result == path
    assert path.is_file()
    assert path.stat().st_size > 0


# ---------------------------------------------------------------------------
# plot_test_predictions
# ---------------------------------------------------------------------------
def test_plot_test_predictions(tmp_path):
    n = 7
    periods = pd.date_range("2026-01-01", periods=n, freq="h", tz="UTC")
    y_true = np.array([10.0, 11.0, 12.0, 13.0, 14.0, 15.0, 16.0])
    pred = np.array([10.2, 10.8, 12.1, 12.9, 14.2, 14.8, 15.9])
    lower = pred - 2.0
    upper = pred + 2.0
    baseline_predictions = {"naive_last": pred - 1.0, "moving_average": pred + 0.5}
    path = tmp_path / "07_test_predictions.png"
    result = plot_test_predictions(
        periods,
        y_true,
        pred,
        lower,
        upper,
        baseline_predictions,
        "random_forest",
        path,
    )
    assert result == path
    assert path.is_file()
    assert path.stat().st_size > 0


# ---------------------------------------------------------------------------
# plot_cv_results
# ---------------------------------------------------------------------------
def test_plot_cv_results(tmp_path):
    cv_rows = [
        {"name": "linear_lags", "cv_mae_mean": 2.5, "target_transform": "level"},
        {"name": "rf_d4_l2_diff", "cv_mae_mean": 1.8, "target_transform": "diff"},
    ]
    path = tmp_path / "08_cv_results.png"
    result = plot_cv_results(cv_rows, path)
    assert result == path
    assert path.is_file()
    assert path.stat().st_size > 0


# ---------------------------------------------------------------------------
# plot_test_residuals
# ---------------------------------------------------------------------------
def test_plot_test_residuals(tmp_path):
    periods = pd.date_range("2026-01-01", periods=7, freq="h", tz="UTC")
    residuals = np.array([0.5, -0.3, 1.2, -0.8, 0.1, 2.0, -1.5])
    path = tmp_path / "09_test_residuals.png"
    result = plot_test_residuals(periods, residuals, path)
    assert result == path
    assert path.is_file()
    assert path.stat().st_size > 0


# ---------------------------------------------------------------------------
# plot_interval_comparison
# ---------------------------------------------------------------------------
def test_plot_interval_comparison(tmp_path):
    interval_summary = [
        {"label": "jackknife+", "half_width": 3.5, "coverage": 0.80},
        {"label": "split conformal", "half_width": 4.2, "coverage": 0.78},
    ]
    path = tmp_path / "10_interval_comparison.png"
    result = plot_interval_comparison(interval_summary, path)
    assert result == path
    assert path.is_file()
    assert path.stat().st_size > 0


# ---------------------------------------------------------------------------
# generate_all
# ---------------------------------------------------------------------------
def test_generate_all(tmp_path):
    n = 30
    times = pd.date_range("2026-01-01", periods=n, freq="h", tz="UTC")
    modeling = pd.DataFrame(
        {
            "period_start_utc": times,
            "cpu_avg": np.random.default_rng(0).normal(50, 10, n),
            "workload_intensity": np.random.default_rng(1).uniform(10, 100, n),
            "peak_band": ["peak"] * (n // 2) + ["non_peak"] * (n // 2),
            "target_cpu_avg_next1h": np.random.default_rng(2).normal(50, 10, n),
        }
    )
    train = modeling.iloc[:21]
    validation = modeling.iloc[21:24]
    test = modeling.iloc[24:]

    X_calib = pd.DataFrame(
        np.random.default_rng(0).normal(0, 1, (20, 3)), columns=["a", "b", "c"]
    )

    class _SelectionReport:
        importances = [
            {"feature": "a", "importance_mean": 0.5},
            {"feature": "b", "importance_mean": 0.2},
        ]
        selected = ["a", "b"]

    cv_results = [
        SimpleNamespace(
            name="linear_lags",
            cv_mae_mean=2.0,
            target_transform="level",
            as_row=lambda: {"name": "linear_lags", "cv_mae_mean": 2.0, "target_transform": "level"},
        )
    ]

    y_test_true = np.array([10.0, 11.0, 12.0, 13.0, 14.0, 15.0])
    pred_test = np.array([10.2, 10.8, 12.1, 12.9, 14.2, 14.8])
    lower = pred_test - 2.0
    upper = pred_test + 2.0
    baseline_predictions = {"naive_last": pred_test - 1.0}
    interval_summary = [
        {"label": "jackknife+", "half_width": 3.5, "coverage": 0.80},
    ]

    results = generate_all(
        tmp_path,
        modeling=modeling,
        train=train,
        validation=validation,
        test=test,
        target="target_cpu_avg_next1h",
        X_calib=X_calib,
        selection_report=_SelectionReport(),
        cv_results=cv_results,
        y_test_true=y_test_true,
        pred_test=pred_test,
        lower=lower,
        upper=upper,
        baseline_predictions=baseline_predictions,
        model_label="random_forest",
        interval_summary=interval_summary,
    )
    assert len(results) == 10
    for p in results:
        assert p.is_file()
        assert p.stat().st_size > 0
