"""Tests para forecasting.synthetic.generator (datos sintéticos puros)."""

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from forecasting.config import Settings
from forecasting.synthetic.generator import (
    ScenarioRunInfo,
    add_provenance,
    evaluate_workload_support,
    generate_all,
    generate_one,
)
from forecasting.synthetic.response_model import (
    ResponseModel,
    ResponseTarget,
)


# ---------------------------------------------------------------------------
# ScenarioRunInfo
# ---------------------------------------------------------------------------
def test_scenario_run_info():
    info = ScenarioRunInfo(
        scenario_run_uid="uid-1",
        scenario_id="test_scenario",
        scenario_type="low_stable",
        base_experiment_uid="exp-1",
        base_resource_uid="res-1",
        generation_seed=42,
        formula="base=100",
        parameter_json={"key": "value"},
        calibration_model_id="model_v1",
        calibration_model_version="1.0.0",
        started_at_utc="2026-01-01T00:00:00+00:00",
        ended_at_utc="2026-01-02T00:00:00+00:00",
        row_count=100,
        workload_range=[10.0, 100.0],
        observed_support_range=[0.0, 500.0],
        within_observed_support=True,
    )
    assert info.scenario_run_uid == "uid-1"
    assert info.scenario_id == "test_scenario"
    assert info.row_count == 100
    assert info.within_observed_support is True


def test_scenario_run_info_as_dict():
    info = ScenarioRunInfo(
        scenario_run_uid="uid-1",
        scenario_id="test",
        scenario_type="low_stable",
        base_experiment_uid="exp-1",
        base_resource_uid="res-1",
        generation_seed=42,
        formula="base=100",
        parameter_json={},
        calibration_model_id=None,
        calibration_model_version=None,
        started_at_utc="2026-01-01T00:00:00+00:00",
        ended_at_utc="2026-01-01T01:00:00+00:00",
        row_count=10,
    )
    d = info.as_dict()
    assert d["scenario_run_uid"] == "uid-1"
    assert d["row_count"] == 10
    assert d["calibration_model_id"] is None


# ---------------------------------------------------------------------------
# evaluate_workload_support
# ---------------------------------------------------------------------------
def test_evaluate_workload_support_within():
    curve = pd.DataFrame({"workload_intensity": [50.0, 100.0, 150.0]})
    model = ResponseModel()
    model.observed_support = {"workload_intensity": [0.0, 200.0]}
    result = evaluate_workload_support(curve, model)
    assert result["scenario_min"] == 50.0
    assert result["scenario_max"] == 150.0
    assert result["observed_min"] == 0.0
    assert result["observed_max"] == 200.0
    assert result["within_observed_support"] is True


def test_evaluate_workload_support_outside():
    curve = pd.DataFrame({"workload_intensity": [50.0, 600.0]})
    model = ResponseModel()
    model.observed_support = {"workload_intensity": [0.0, 200.0]}
    result = evaluate_workload_support(curve, model)
    assert result["within_observed_support"] is False


def test_evaluate_workload_support_empty_curve():
    curve = pd.DataFrame({"workload_intensity": []})
    model = ResponseModel()
    model.observed_support = {"workload_intensity": [0.0, 200.0]}
    result = evaluate_workload_support(curve, model)
    assert result["within_observed_support"] is None


def test_evaluate_workload_support_no_observed():
    curve = pd.DataFrame({"workload_intensity": [50.0, 100.0]})
    model = ResponseModel()
    model.observed_support = {}
    result = evaluate_workload_support(curve, model)
    assert result["within_observed_support"] is None


# ---------------------------------------------------------------------------
# add_provenance
# ---------------------------------------------------------------------------
def test_add_provenance():
    config = SimpleNamespace(
        scenario_id="test_scenario",
        scenario_type="low_stable",
        seed=42,
        noise_distribution="truncated_normal",
    )
    frame = pd.DataFrame(
        {
            "cpu_avg": [10.0, 20.0, 30.0],
            "workload_intensity": [1.0, 2.0, 3.0],
        }
    )
    model = ResponseModel()
    model.metadata_ = {"model_name": "response_model_v1"}

    result = add_provenance(
        frame=frame,
        config=config,
        scenario_run_uid="run-1",
        base_experiment_uid="exp-1",
        base_resource_uid="res-1",
        source_start="2026-01-01",
        source_end="2026-01-02",
        response_model=model,
    )
    assert result["row_origin"].tolist() == ["synthetic_scenario"] * 3
    assert result["scenario_id"].tolist() == ["test_scenario"] * 3
    assert result["scenario_run_uid"].tolist() == ["run-1"] * 3
    assert result["base_experiment_uid"].tolist() == ["exp-1"] * 3
    assert result["base_resource_uid"].tolist() == ["res-1"] * 3
    assert result["generation_seed"].tolist() == [42] * 3
    assert result["noise_model"].tolist() == ["truncated_normal"] * 3
    assert result["calibration_model_id"].tolist() == ["response_model_v1"] * 3
    assert result["source_window_start_utc"].tolist() == ["2026-01-01"] * 3


# ---------------------------------------------------------------------------
# generate_one
# ---------------------------------------------------------------------------
def test_generate_one(tmp_path):
    n = 10
    times = pd.date_range("2026-01-01", periods=n, freq="h", tz="UTC")
    rng = np.random.default_rng(42)
    hourly = pd.DataFrame(
        {
            "period_start_utc": times,
            "workload_intensity": rng.uniform(10, 500, n),
            "cpu_avg": rng.uniform(20, 80, n),
        }
    )
    settings = Settings(
        random_seed=42,
        experiment_uid="exp-1",
        resource_uid="res-1",
    )

    model = ResponseModel.fit(hourly, settings)

    config = SimpleNamespace(
        scenario_id="test_gen",
        scenario_type="low_stable",
        seed=42,
        base_intensity_ops_min=100.0,
        amplitude_ops_min=0.0,
        period_minutes=360.0,
        noise_distribution="truncated_normal",
        noise_scale=0.0,
        min_intensity_ops_min=0.0,
        max_intensity_ops_min=500.0,
        params={},
        horizon_hours=1,
    )
    config.as_dict = lambda: {
        "scenario_id": config.scenario_id,
        "scenario_type": config.scenario_type,
        "seed": config.seed,
        "base_intensity_ops_min": config.base_intensity_ops_min,
        "amplitude_ops_min": config.amplitude_ops_min,
        "period_minutes": config.period_minutes,
        "noise_distribution": config.noise_distribution,
        "noise_scale": config.noise_scale,
        "min_intensity_ops_min": config.min_intensity_ops_min,
        "max_intensity_ops_min": config.max_intensity_ops_min,
        "concurrency": config.concurrency if hasattr(config, "concurrency") else 2,
        "batch_size": config.batch_size if hasattr(config, "batch_size") else 50,
        "horizon_hours": config.horizon_hours,
        "params": config.params,
    }

    info, frame = generate_one(
        config=config,
        response_model=model,
        settings=settings,
        base_experiment_uid="exp-1",
        base_resource_uid="res-1",
        source_window_start_utc="2026-01-01",
        source_window_end_utc="2026-01-02",
        output_dir=tmp_path,
        write_csv=False,
        write_parquet=False,
    )
    assert info.scenario_id == "test_gen"
    assert info.row_count == len(frame)
    assert "cpu_avg" in frame.columns
    assert "row_origin" in frame.columns
    assert info.workload_range is not None


# ---------------------------------------------------------------------------
# generate_all
# ---------------------------------------------------------------------------
def test_generate_all(tmp_path):
    n = 10
    times = pd.date_range("2026-01-01", periods=n, freq="h", tz="UTC")
    rng = np.random.default_rng(42)
    hourly = pd.DataFrame(
        {
            "period_start_utc": times,
            "workload_intensity": rng.uniform(10, 500, n),
            "cpu_avg": rng.uniform(20, 80, n),
        }
    )
    settings = Settings(
        random_seed=42,
        experiment_uid="exp-1",
        resource_uid="res-1",
    )

    model = ResponseModel.fit(hourly, settings)

    result = generate_all(
        hourly=hourly,
        response_model=model,
        settings=settings,
        output_dir=tmp_path,
    )
    assert "frame" in result
    assert "summary" in result
    assert "runs" in result
    assert len(result["summary"]) == 8  # 8 mandatory scenarios
    assert not result["frame"].empty
