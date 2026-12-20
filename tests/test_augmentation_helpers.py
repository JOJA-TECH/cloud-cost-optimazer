"""Tests para las funciones puras de forecasting.augmentation (sin dependencias de DB)."""

import numpy as np
import pandas as pd
import pytest
from sklearn.linear_model import LinearRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from forecasting.augmentation import (
    _build_matrix,
    _compare_experiments,
    _naive_scale,
    _run_experiment,
)
from forecasting.config import Settings
from forecasting.features import FeatureSpec
from forecasting.models import fit_model, predict_model
from forecasting.evaluation import evaluate


# ---------------------------------------------------------------------------
# _build_matrix
# ---------------------------------------------------------------------------
def test_build_matrix():
    frame = pd.DataFrame(
        {
            "a": [1.0, 2.0, 3.0],
            "b": [4.0, 5.0, 6.0],
            "target": [10.0, 20.0, 30.0],
        }
    )
    X, y = _build_matrix(frame, ["a", "b"], "target")
    assert list(X.columns) == ["a", "b"]
    assert X["a"].tolist() == [1.0, 2.0, 3.0]
    assert X["b"].tolist() == [4.0, 5.0, 6.0]
    assert y.tolist() == [10.0, 20.0, 30.0]


def test_build_matrix_single_column():
    frame = pd.DataFrame({"a": [1.0, 2.0], "target": [3.0, 4.0]})
    X, y = _build_matrix(frame, ["a"], "target")
    assert list(X.columns) == ["a"]
    assert y.tolist() == [3.0, 4.0]


# ---------------------------------------------------------------------------
# _naive_scale
# ---------------------------------------------------------------------------
def test_naive_scale_basic():
    series = pd.Series([1.0, 2.0, 4.0, 7.0])
    result = _naive_scale(series)
    # diffs: [1, 2, 3], mean = 2.0
    assert result == pytest.approx(2.0)


def test_naive_scale_too_short():
    series = pd.Series([1.0])
    result = _naive_scale(series)
    assert np.isnan(result)


def test_naive_scale_constant():
    series = pd.Series([5.0, 5.0, 5.0])
    result = _naive_scale(series)
    assert result == 0.0


# ---------------------------------------------------------------------------
# _compare_experiments
# ---------------------------------------------------------------------------
def test_compare_experiments_basic():
    results = {
        "A_real_only": {
            "test_metrics": {
                "model_a": {"mae": 2.0},
                "model_b": {"mae": 1.5},
            }
        },
        "B_real_plus_synthetic": {
            "test_metrics": {
                "model_a": {"mae": 1.4},
                "model_b": {"mae": 1.3},
            }
        },
        "C_real_plus_calibrated": {
            "test_metrics": {
                "model_a": {"mae": 1.9},
                "model_b": {"mae": 1.7},
            }
        },
    }
    verdict = _compare_experiments(results)
    assert verdict["improves_B_over_A"] is True  # 1.3 < 1.5 * 0.98 = 1.47
    assert verdict["improves_C_over_A"] is False  # 1.7 > 1.47
    assert verdict["degrades_B"] is False
    assert verdict["degrades_C"] is True  # 1.7 > 1.5 * 1.02 = 1.53
    assert verdict["test_maes"]["A"] == 1.5
    assert verdict["test_maes"]["B"] == 1.3
    assert verdict["test_maes"]["C"] == 1.7


def test_compare_experiments_degrades():
    results = {
        "A_real_only": {
            "test_metrics": {
                "model_a": {"mae": 2.0},
            }
        },
        "B_real_plus_synthetic": {
            "test_metrics": {
                "model_a": {"mae": 2.1},
            }
        },
        "C_real_plus_calibrated": {
            "test_metrics": {
                "model_a": {"mae": 1.9},
            }
        },
    }
    verdict = _compare_experiments(results)
    assert verdict["improves_B_over_A"] is False  # 2.1 > 2.0 * 0.98 = 1.96
    assert verdict["degrades_B"] is True  # 2.1 > 2.0 * 1.02 = 2.04
    assert verdict["improves_C_over_A"] is True  # 1.9 < 1.96
    assert verdict["degrades_C"] is False


def test_compare_experiments_empty_metrics():
    results = {
        "A_real_only": {"test_metrics": {}},
        "B_real_plus_synthetic": {"test_metrics": {}},
        "C_real_plus_calibrated": {"test_metrics": {}},
    }
    verdict = _compare_experiments(results)
    assert verdict["test_maes"]["A"] == float("inf")
    assert verdict["test_maes"]["B"] == float("inf")
    assert verdict["test_maes"]["C"] == float("inf")
    assert verdict["recommendation"] == "reject_augmentation"


# ---------------------------------------------------------------------------
# _run_experiment
# ---------------------------------------------------------------------------
def _make_simple_frame(n=20):
    """Crea un frame simple con features y target para _run_experiment."""
    rng = np.random.default_rng(42)
    return pd.DataFrame(
        {
            "period_start_utc": pd.date_range("2026-01-01", periods=n, freq="h", tz="UTC"),
            "cpu_avg": rng.uniform(20, 80, n),
            "workload_intensity": rng.uniform(10, 100, n),
            "cpu_avg_lag_1h": rng.uniform(20, 80, n),
            "cpu_avg_lag_2h": rng.uniform(20, 80, n),
            "cpu_avg_rolling_3h": rng.uniform(20, 80, n),
            "target_cpu_avg_next1h": rng.uniform(20, 80, n),
        }
    )


def test_run_experiment_basic():
    n = 24
    train = _make_simple_frame(n)
    val = _make_simple_frame(8)
    test = _make_simple_frame(6)

    spec = FeatureSpec()
    settings_seed = 42

    result = _run_experiment(
        train_frame=train,
        val_frame=val,
        test_frame=test,
        target="target_cpu_avg_next1h",
        spec=spec,
        seed=settings_seed,
    )
    assert "validation_metrics" in result
    assert "test_metrics" in result
    assert "selected_model" in result
    assert "imputation" in result
    assert len(result["validation_metrics"]) > 0
    assert len(result["test_metrics"]) > 0


def test_run_experiment_insufficient_train():
    """Cuando train tiene menos de 5 filas, no se ajusta modelo y retorna error."""
    train = pd.DataFrame(
        {
            "period_start_utc": pd.date_range("2026-01-01", periods=3, freq="h", tz="UTC"),
            "cpu_avg": [1.0, 2.0, 3.0],
            "workload_intensity": [1.0, 2.0, 3.0],
            "cpu_avg_lag_1h": [1.0, 2.0, 3.0],
            "cpu_avg_lag_2h": [1.0, 2.0, 3.0],
            "cpu_avg_rolling_3h": [1.0, 2.0, 3.0],
            "target_cpu_avg_next1h": [1.0, 2.0, 3.0],
        }
    )
    val = _make_simple_frame(8)
    test = _make_simple_frame(6)

    spec = FeatureSpec()
    result = _run_experiment(
        train_frame=train,
        val_frame=val,
        test_frame=test,
        target="target_cpu_avg_next1h",
        spec=spec,
        seed=42,
    )
    assert "error" in result
    assert result["error"] == "no model fitted"
