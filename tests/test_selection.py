"""Tests para forecasting.selection (módulo puro, sin dependencias de BD/red)."""

import numpy as np
import pandas as pd
import pytest

from forecasting.models import ModelSpec
from forecasting.selection import (
    COLLINEARITY_THRESHOLD,
    MIN_SELECTED,
    VARIANCE_EPS,
    SelectionReport,
    collinearity_prune,
    select_features,
    variance_prune,
)


# ---------------------------------------------------------------------------
# variance_prune
# ---------------------------------------------------------------------------
def test_variance_prune_drops_constant_columns():
    X = pd.DataFrame(
        {
            "constant": [5.0, 5.0, 5.0, 5.0],
            "varying": [1.0, 2.0, 3.0, 4.0],
            "also_constant": [0.0, 0.0, 0.0, 0.0],
        }
    )
    dropped = variance_prune(X)
    assert set(dropped) == {"constant", "also_constant"}


def test_variance_prune_keeps_varying_columns():
    X = pd.DataFrame({"a": [1.0, 2.0], "b": [3.0, 4.0]})
    assert variance_prune(X) == []


def test_variance_prune_empty_dataframe():
    X = pd.DataFrame()
    assert variance_prune(X) == []


def test_variance_prune_all_nan_column():
    X = pd.DataFrame({"all_nan": [np.nan, np.nan, np.nan]})
    dropped = variance_prune(X)
    assert "all_nan" in dropped


# ---------------------------------------------------------------------------
# collinearity_prune
# ---------------------------------------------------------------------------
def test_collinearity_prune_drops_exact_duplicates():
    X = pd.DataFrame(
        {
            "a": [1.0, 2.0, 3.0, 4.0],
            "b": [1.0, 2.0, 3.0, 4.0],  # exact duplicate of a
            "c": [5.0, 1.0, 9.0, 2.0],  # uncorrelated with a
        }
    )
    dropped = collinearity_prune(X, ["a", "b", "c"])
    assert dropped == {"b": "a"}


def test_collinearity_prune_drops_perfect_negative():
    X = pd.DataFrame(
        {
            "a": [1.0, 2.0, 3.0, 4.0],
            "b": [-1.0, -2.0, -3.0, -4.0],  # perfect negative of a
            "c": [5.0, 1.0, 9.0, 2.0],  # uncorrelated with a
        }
    )
    dropped = collinearity_prune(X, ["a", "b", "c"])
    assert dropped == {"b": "a"}


def test_collinearity_prune_keeps_uncorrelated():
    X = pd.DataFrame(
        {
            "a": [1.0, 2.0, 3.0, 4.0],
            "b": [4.0, 3.0, 2.0, 1.0],  # correlated but not perfectly
            "c": [1.0, 1.0, 1.0, 1.0],  # constant (caught by variance first, but here we test corr)
        }
    )
    dropped = collinearity_prune(X, ["a", "b", "c"])
    # c is constant, correlation with anything is 0.0 (safe_corr returns 0.0)
    assert "c" not in dropped


def test_collinearity_prune_custom_threshold():
    X = pd.DataFrame(
        {
            "a": [1.0, 2.0, 3.0, 4.0],
            "b": [1.001, 2.002, 3.003, 4.004],  # highly correlated but not perfect
        }
    )
    # Con umbral bajo, se considera colineal
    dropped = collinearity_prune(X, ["a", "b"], threshold=0.99)
    assert "b" in dropped


# ---------------------------------------------------------------------------
# SelectionReport
# ---------------------------------------------------------------------------
def test_selection_report_as_dict():
    report = SelectionReport(
        method="test",
        max_features=5,
        n_candidates=10,
        n_rows_calibration=20,
        n_folds=3,
        dropped_variance=["const_col"],
        dropped_collinear={"dup_col": "base_col"},
        importances=[{"feature": "x", "importance_mean": 0.5}],
        selected=["x", "y", "z"],
        notes=["test note"],
    )
    d = report.as_dict()
    assert d["method"] == "test"
    assert d["max_features"] == 5
    assert d["n_candidates"] == 10
    assert d["n_rows_calibration"] == 20
    assert d["n_folds"] == 3
    assert d["dropped_variance"] == ["const_col"]
    assert d["dropped_collinear"] == {"dup_col": "base_col"}
    assert d["selected"] == ["x", "y", "z"]
    assert d["notes"] == ["test note"]


# ---------------------------------------------------------------------------
# select_features
# ---------------------------------------------------------------------------
def test_select_features_simple_case():
    rng = np.random.default_rng(42)
    n = 40
    X = pd.DataFrame(
        {
            "a": np.arange(n, dtype=float),
            "b": np.arange(n, dtype=float),
            "c": rng.normal(0, 1, n),
            "d": rng.normal(0, 1, n),
            "e": rng.normal(0, 1, n),
            "constant": [1.0] * n,
        }
    )
    y = pd.Series(X["a"] * 2.0 + rng.normal(0, 0.1, n))
    specs = [ModelSpec(family="random_forest", params={})]

    selected, report = select_features(X, y, specs, max_features=5)
    # "constant" es constante, debe ser eliminado por varianza
    assert "constant" not in selected
    assert len(selected) >= MIN_SELECTED
    assert isinstance(report, SelectionReport)


def test_select_features_all_constant_columns():
    X = pd.DataFrame(
        {
            "a": [1.0, 1.0, 1.0, 1.0, 1.0],
            "b": [2.0, 2.0, 2.0, 2.0, 2.0],
        }
    )
    y = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0])
    specs = [ModelSpec(family="random_forest", params={})]

    selected, report = select_features(X, y, specs, max_features=5)
    # Todas las columnas son constantes, se conservan todas como fallback
    assert len(selected) == len(X.columns)


def test_select_features_min_selected_floor():
    rng = np.random.default_rng(7)
    n = 24
    X = pd.DataFrame(
        {
            "a": rng.normal(0, 1, n),
            "b": rng.normal(0, 1, n),
            "c": rng.normal(0, 1, n),
            "d": rng.normal(0, 1, n),
        }
    )
    y = pd.Series(rng.normal(0, 1, n))  # ruido puro: ninguna característica predice y
    specs = [ModelSpec(family="random_forest", params={})]

    selected, report = select_features(X, y, specs, max_features=1)
    # Debe devolver una lista válida (puede ser menor a MIN_SELECTED si todo es ruido)
    assert isinstance(selected, list)
    assert len(selected) >= 1
    assert isinstance(report, SelectionReport)
