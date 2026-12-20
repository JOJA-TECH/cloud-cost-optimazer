"""Tests para forecasting.synthetic.response_model (datos sintéticos puros)."""

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from sklearn.pipeline import Pipeline

from forecasting.config import Settings
from forecasting.synthetic.response_model import (
    DEFAULT_TARGETS,
    ResponseModel,
    ResponseTarget,
)


# ---------------------------------------------------------------------------
# ResponseTarget
# ---------------------------------------------------------------------------
def test_response_target():
    t = ResponseTarget("cpu_avg", 0.0, 100.0, "percent", "workload_intensity")
    assert t.name == "cpu_avg"
    assert t.lower == 0.0
    assert t.upper == 100.0
    assert t.unit == "percent"
    assert t.feature == "workload_intensity"


def test_response_target_as_dict():
    t = ResponseTarget("cpu_avg", 0.0, 100.0, "percent")
    d = t.as_dict()
    assert d == {
        "name": "cpu_avg",
        "lower": 0.0,
        "upper": 100.0,
        "unit": "percent",
        "feature": "workload_intensity",
    }


# ---------------------------------------------------------------------------
# DEFAULT_TARGETS
# ---------------------------------------------------------------------------
def test_default_targets():
    assert len(DEFAULT_TARGETS) == 8
    names = {t.name for t in DEFAULT_TARGETS}
    assert "cpu_avg" in names
    assert "memory_percent" in names
    assert "error_rate" in names


# ---------------------------------------------------------------------------
# ResponseModel
# ---------------------------------------------------------------------------
def test_response_model_defaults():
    m = ResponseModel()
    assert m.target_models == {}
    assert m.feature_names == []
    assert m.clipped_counts == {}
    assert m.residuals == {}
    assert m.metadata_ == {}
    assert m.observed_support == {}
    assert len(m.targets) == len(DEFAULT_TARGETS)


def test_response_model_fit_basic():
    n = 50
    times = pd.date_range("2026-01-01", periods=n, freq="h", tz="UTC")
    rng = np.random.default_rng(42)
    hourly = pd.DataFrame(
        {
            "period_start_utc": times,
            "workload_intensity": rng.uniform(10, 500, n),
            "cpu_avg": rng.uniform(20, 80, n),
            "memory_percent": rng.uniform(30, 70, n),
        }
    )
    settings = Settings(random_seed=42)

    model = ResponseModel.fit(hourly, settings)
    assert isinstance(model, ResponseModel)
    assert model.feature_names == ["workload_intensity"] * len(DEFAULT_TARGETS)
    assert "workload_intensity" in model.observed_support


def test_response_model_fit_skips_missing_target():
    n = 30
    times = pd.date_range("2026-01-01", periods=n, freq="h", tz="UTC")
    rng = np.random.default_rng(42)
    hourly = pd.DataFrame(
        {
            "period_start_utc": times,
            "workload_intensity": rng.uniform(10, 500, n),
            # no cpu_avg column
        }
    )
    settings = Settings(random_seed=42)

    model = ResponseModel.fit(hourly, settings)
    # cpu_avg not in frame, should be skipped with warning
    assert "cpu_avg" not in model.target_models


def test_response_model_fit_insufficient_data():
    n = 3
    times = pd.date_range("2026-01-01", periods=n, freq="h", tz="UTC")
    hourly = pd.DataFrame(
        {
            "period_start_utc": times,
            "workload_intensity": [10.0, 20.0, 30.0],
            "cpu_avg": [20.0, 30.0, 40.0],
        }
    )
    settings = Settings(random_seed=42)

    model = ResponseModel.fit(hourly, settings)
    # Less than 5 valid observations, should skip
    assert "cpu_avg" not in model.target_models


def test_response_model_predict():
    n = 30
    times = pd.date_range("2026-01-01", periods=n, freq="h", tz="UTC")
    rng = np.random.default_rng(42)
    hourly = pd.DataFrame(
        {
            "period_start_utc": times,
            "workload_intensity": rng.uniform(10, 500, n),
            "cpu_avg": rng.uniform(20, 80, n),
        }
    )
    settings = Settings(random_seed=42)

    model = ResponseModel.fit(hourly, settings)

    # Predict on a scenario frame
    scenario = pd.DataFrame(
        {
            "period_start_utc": pd.date_range(
                "2026-02-01", periods=5, freq="h", tz="UTC"
            ),
            "workload_intensity": [100.0, 200.0, 300.0, 400.0, 500.0],
        }
    )
    result = model.predict(scenario, settings)
    assert "cpu_avg" in result.columns
    assert len(result) == 5
    # Values should be clipped to [0, 100]
    assert result["cpu_avg"].min() >= 0.0
    assert result["cpu_avg"].max() <= 100.0


def test_response_model_metadata():
    m = ResponseModel()
    m.targets = [ResponseTarget("cpu_avg", 0.0, 100.0, "percent")]
    m.feature_names = ["workload_intensity"]
    m.clipped_counts = {"cpu_avg": 3}
    m.metadata_ = {"cpu_avg": {"model_kind": "ridge"}}
    m.observed_support = {"workload_intensity": [10.0, 500.0]}

    meta = m.metadata()
    assert meta["targets"]["cpu_avg"]["name"] == "cpu_avg"
    assert meta["feature_names"] == ["workload_intensity"]
    assert meta["clipped_counts"] == {"cpu_avg": 3}
    assert meta["per_target"]["cpu_avg"]["model_kind"] == "ridge"
    assert meta["observed_support"]["workload_intensity"] == [10.0, 500.0]


def test_response_model_save_load(tmp_path):
    m = ResponseModel()
    m.targets = [ResponseTarget("cpu_avg", 0.0, 100.0, "percent")]
    path = tmp_path / "model.joblib"
    m.save(path)
    assert path.is_file()

    loaded = ResponseModel.load(path)
    assert isinstance(loaded, ResponseModel)
    assert len(loaded.targets) == 1
