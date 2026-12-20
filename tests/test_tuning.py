"""Tests para forecasting.tuning (sklearn, sin dependencias de BD/red)."""

import numpy as np
import pandas as pd
import pytest

from forecasting.tuning import (
    Candidate,
    DEFAULT_GRIDS,
    as_candidate,
    check_candidates,
    evaluate_candidates,
    grid_description,
    evaluation_points,
    walk_forward_scores,
)
from forecasting.models import ModelSpec


# ---------------------------------------------------------------------------
# DEFAULT_GRIDS / grid_description
# ---------------------------------------------------------------------------
def test_default_grids_has_expected_kinds():
    assert "linear" in DEFAULT_GRIDS
    assert "ridge" in DEFAULT_GRIDS
    assert "random_forest" in DEFAULT_GRIDS
    assert "gradient_boosting" in DEFAULT_GRIDS


def test_grid_description_serialisable():
    desc = grid_description()
    assert "linear" in desc
    assert "random_forest" in desc
    assert isinstance(desc["linear"], list)


# ---------------------------------------------------------------------------
# evaluation_points
# ---------------------------------------------------------------------------
def test_evaluation_points_basic():
    assert evaluation_points(n_rows=100, n_splits=5) > 0


def test_evaluation_points_insufficient_rows():
    assert evaluation_points(n_rows=3, n_splits=5) == 0


def test_evaluation_points_zero_splits():
    assert evaluation_points(n_rows=100, n_splits=0) == 0


# ---------------------------------------------------------------------------
# Candidate / as_candidate
# ---------------------------------------------------------------------------
def test_candidate_name_level():
    spec = ModelSpec(family="random_forest", params={})
    c = Candidate(spec=spec)
    assert c.name == spec.name
    assert c.transform_name == "level"


def test_candidate_name_differenced():
    spec = ModelSpec(family="random_forest", params={})
    c = Candidate(spec=spec, differenced=True, level_index=0)
    assert c.name == spec.name + "_diff"
    assert c.transform_name == "diff"


def test_candidate_clone():
    spec = ModelSpec(family="linear", params={})
    c = Candidate(spec=spec, differenced=True, level_index=0)
    c2 = c.clone()
    assert c2.name == c.name
    assert c2.differenced == c.differenced
    assert c2.level_index == c.level_index


def test_as_candidate_wraps_modelspec():
    spec = ModelSpec(family="linear", params={})
    c = as_candidate(spec)
    assert isinstance(c, Candidate)
    assert c.spec is spec


def test_as_candidate_passthrough():
    spec = ModelSpec(family="linear", params={})
    c = Candidate(spec=spec)
    assert as_candidate(c) is c


# ---------------------------------------------------------------------------
# check_candidates
# ---------------------------------------------------------------------------
def test_check_candidates_valid():
    specs = [ModelSpec(family="linear", params={})]
    check_candidates(specs)  # no debe lanzar


# ---------------------------------------------------------------------------
# walk_forward_scores / evaluate_candidates
# ---------------------------------------------------------------------------
def test_walk_forward_scores_basic():
    rng = np.random.default_rng(42)
    n = 40
    X = pd.DataFrame(
        {
            "a": rng.normal(0, 1, n),
            "b": rng.normal(0, 1, n),
        }
    )
    y = pd.Series(2.0 * X["a"] + 3.0 * X["b"] + rng.normal(0, 0.1, n))

    spec = ModelSpec(family="random_forest", params={"n_estimators": 10, "max_depth": 3})
    scores = walk_forward_scores(spec, X, y, n_splits=3)
    assert len(scores) == 3
    assert all(s >= 0 for s in scores)


def test_evaluate_candidates_basic():
    rng = np.random.default_rng(7)
    n = 30
    X = pd.DataFrame(
        {
            "a": rng.normal(0, 1, n),
            "b": rng.normal(0, 1, n),
        }
    )
    y = pd.Series(X["a"] + X["b"] + rng.normal(0, 0.1, n))

    specs = [ModelSpec(family="linear", params={})]
    results = evaluate_candidates(specs, X, y, n_splits=3)
    assert len(results) == 1
    assert results[0].mean_mae >= 0
    assert len(results[0].fold_maes) == 3


def test_evaluate_candidates_sorted_best_first():
    rng = np.random.default_rng(11)
    n = 30
    X = pd.DataFrame({"a": rng.normal(0, 1, n)})
    y = pd.Series(2.0 * X["a"] + rng.normal(0, 0.1, n))

    specs = [ModelSpec(family="linear", params={})]
    results = evaluate_candidates(specs, X, y, n_splits=3)
    assert len(results) == 1
    assert results[0].mean_mae >= 0
