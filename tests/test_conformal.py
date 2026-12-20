"""Tests para forecasting.conformal (módulo puro, sin dependencias externas)."""

import numpy as np
import pandas as pd
import pytest

from forecasting.conformal import (
    ConformalInterval,
    conformal_rank,
    jackknife_plus_interval,
    jackknife_plus_scores,
    split_conformal_interval,
)


# ---------------------------------------------------------------------------
# conformal_rank
# ---------------------------------------------------------------------------
def test_conformal_rank_basic():
    assert conformal_rank(n=10, coverage=0.80) == 9   # ceil(11*0.8)=ceil(8.8)=9
    assert conformal_rank(n=100, coverage=0.95) == 96  # ceil(101*0.95)=ceil(95.95)=96


def test_conformal_rank_clamped_to_n():
    assert conformal_rank(n=5, coverage=0.99) == 5   # ceil(6*0.99)=ceil(5.94)=6 -> clamped a 5


def test_conformal_rank_clamped_to_1():
    assert conformal_rank(n=10, coverage=0.01) == 1  # ceil(11*0.01)=ceil(0.11)=1


def test_conformal_rank_invalid_n():
    with pytest.raises(ValueError, match="n must be >= 1"):
        conformal_rank(n=0, coverage=0.8)


def test_conformal_rank_invalid_coverage():
    with pytest.raises(ValueError, match="coverage must be strictly between 0 and 1"):
        conformal_rank(n=10, coverage=0.0)
    with pytest.raises(ValueError, match="coverage must be strictly between 0 and 1"):
        conformal_rank(n=10, coverage=1.0)


# ---------------------------------------------------------------------------
# split_conformal_interval
# ---------------------------------------------------------------------------
def test_split_conformal_symmetric_basic():
    residuals = [1.0, 2.0, 3.0, 4.0, 5.0]
    interval = split_conformal_interval(residuals, coverage=0.80, symmetric=True)
    assert interval.method == "split_conformal"
    assert interval.nominal_coverage == 0.80
    assert interval.alpha == pytest.approx(0.2)
    assert interval.n_scores == 5
    # scores ordenados: [1,2,3,4,5], k=ceil(6*0.8)=ceil(4.8)=5, q=5
    assert interval.lower_offset == -5.0
    assert interval.upper_offset == 5.0


def test_split_conformal_symmetric_applies_to_predictions():
    residuals = [1.0, 2.0, 3.0, 4.0, 5.0]
    interval = split_conformal_interval(residuals, coverage=0.80, symmetric=True)
    lower, upper = interval.apply(np.array([10.0, 20.0]))
    np.testing.assert_allclose(lower, [5.0, 15.0])
    np.testing.assert_allclose(upper, [15.0, 25.0])


def test_split_conformal_empty_residuals_degenerate():
    interval = split_conformal_interval([], coverage=0.80)
    assert interval.n_scores == 0
    assert interval.lower_offset == 0.0
    assert interval.upper_offset == 0.0
    assert "degenerado" in interval.guarantee


def test_split_conformal_asymmetric():
    residuals = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0]
    interval = split_conformal_interval(residuals, coverage=0.80, symmetric=False)
    assert interval.method == "split_conformal_asymmetric"
    assert interval.n_scores == 10
    assert interval.lower_offset < interval.upper_offset


# ---------------------------------------------------------------------------
# jackknife_plus_scores
# ---------------------------------------------------------------------------
def test_jackknife_plus_scores_returns_n_scores():
    X = pd.DataFrame({"x": [1.0, 2.0, 3.0, 4.0, 5.0]})
    y = pd.Series([2.0, 4.0, 6.0, 8.0, 10.0])

    def fit_predict(X_tr, y_tr, X_pred):
        # modelo: y = 2*x, refitado (falso) devolviendo 2*x_pred
        return 2.0 * X_pred.to_numpy(dtype=float).flatten()

    scores = jackknife_plus_scores(fit_predict, X, y)
    assert len(scores) == 5
    # como el modelo predice exactamente 2*x, los scores deben ser ~0
    np.testing.assert_allclose(scores, np.zeros(5), atol=1e-9)


def test_jackknife_plus_scores_less_than_2_returns_empty():
    X = pd.DataFrame({"x": [1.0]})
    y = pd.Series([2.0])

    def fit_predict(X_tr, y_tr, X_pred):
        return np.array([0.0])

    scores = jackknife_plus_scores(fit_predict, X, y)
    assert len(scores) == 0


# ---------------------------------------------------------------------------
# jackknife_plus_interval
# ---------------------------------------------------------------------------
def test_jackknife_plus_interval_basic():
    scores = [1.0, 2.0, 3.0, 4.0, 5.0]
    interval = jackknife_plus_interval(scores, coverage=0.80)
    assert interval.method == "jackknife_plus"
    assert interval.n_scores == 5
    # k=ceil(6*0.8)=5, q=5
    assert interval.lower_offset == -5.0
    assert interval.upper_offset == 5.0


def test_jackknife_plus_interval_empty_scores_degenerate():
    interval = jackknife_plus_interval([], coverage=0.80)
    assert interval.n_scores == 0
    assert interval.lower_offset == 0.0
    assert interval.upper_offset == 0.0


# ---------------------------------------------------------------------------
# ConformalInterval
# ---------------------------------------------------------------------------
def test_conformal_interval_half_width():
    interval = ConformalInterval(
        method="test",
        lower_offset=-3.0,
        upper_offset=5.0,
        nominal_coverage=0.8,
        alpha=0.2,
        n_scores=10,
        finite_sample_rank=5,
        clamped=False,
        guarantee="test",
    )
    assert interval.half_width == 5.0


def test_conformal_interval_as_dict():
    interval = ConformalInterval(
        method="split_conformal",
        lower_offset=-2.0,
        upper_offset=2.0,
        nominal_coverage=0.8,
        alpha=0.2,
        n_scores=5,
        finite_sample_rank=4,
        clamped=False,
        guarantee="g",
    )
    d = interval.as_dict()
    assert d["method"] == "split_conformal"
    assert d["lower_offset"] == -2.0
    assert d["upper_offset"] == 2.0
    assert d["half_width"] == 2.0
    assert d["n_calibration_scores"] == 5
