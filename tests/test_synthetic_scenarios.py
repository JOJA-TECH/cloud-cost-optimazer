"""Tests para forecasting.synthetic.scenarios (curvas de carga sintéticas)."""

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
import yaml

from forecasting.config import Settings
from forecasting.synthetic.scenarios import (
    ScenarioConfig,
    _apply_noise,
    _clip,
    build_mandatory_scenarios,
    build_workload_curve,
    load_scenario_configs,
)


# ---------------------------------------------------------------------------
# ScenarioConfig
# ---------------------------------------------------------------------------
def test_scenario_config_defaults():
    c = ScenarioConfig(
        scenario_id="test",
        scenario_type="low_stable",
        seed=42,
        base_intensity_ops_min=100.0,
    )
    assert c.scenario_id == "test"
    assert c.scenario_type == "low_stable"
    assert c.seed == 42
    assert c.base_intensity_ops_min == 100.0
    assert c.amplitude_ops_min == 0.0
    assert c.period_minutes == 360.0
    assert c.max_intensity_ops_min == 500.0
    assert c.concurrency == 2
    assert c.batch_size == 50
    assert c.horizon_hours == 168


def test_scenario_config_as_dict():
    c = ScenarioConfig(
        scenario_id="test",
        scenario_type="periodic",
        seed=7,
        base_intensity_ops_min=50.0,
        amplitude_ops_min=20.0,
    )
    d = c.as_dict()
    assert d["scenario_id"] == "test"
    assert d["scenario_type"] == "periodic"
    assert d["seed"] == 7
    assert d["base_intensity_ops_min"] == 50.0
    assert d["amplitude_ops_min"] == 20.0


# ---------------------------------------------------------------------------
# build_workload_curve
# ---------------------------------------------------------------------------
def test_build_workload_curve_low_stable():
    config = ScenarioConfig(
        scenario_id="test",
        scenario_type="low_stable",
        seed=42,
        base_intensity_ops_min=100.0,
        horizon_hours=1,
    )
    df = build_workload_curve(config, step_minutes=60)
    assert len(df) == 1
    assert "ts" in df.columns
    assert "workload_intensity" in df.columns
    assert "formula" in df.columns
    assert df["workload_intensity"].iloc[0] == 100.0


def test_build_workload_curve_periodic():
    config = ScenarioConfig(
        scenario_id="test",
        scenario_type="periodic",
        seed=42,
        base_intensity_ops_min=100.0,
        amplitude_ops_min=50.0,
        period_minutes=120.0,
        horizon_hours=1,
    )
    df = build_workload_curve(config, step_minutes=60)
    assert len(df) == 1
    # base=100, sin(0)=0, so curve=100
    assert df["workload_intensity"].iloc[0] == 100.0


def test_build_workload_curve_spike():
    config = ScenarioConfig(
        scenario_id="test",
        scenario_type="spike",
        seed=42,
        base_intensity_ops_min=100.0,
        params={
            "spikes": [
                {"center_min": 0, "width_min": 60, "amplitude": 200.0}
            ]
        },
        horizon_hours=1,
    )
    df = build_workload_curve(config, step_minutes=60)
    # At center_min=0, spike=200*exp(0)=200, curve=100+200=300
    assert df["workload_intensity"].iloc[0] == 300.0


def test_build_workload_curve_increasing():
    config = ScenarioConfig(
        scenario_id="test",
        scenario_type="increasing",
        seed=42,
        base_intensity_ops_min=100.0,
        params={"rate_per_hour": 10.0, "max_intensity": 500.0},
        horizon_hours=2,
    )
    df = build_workload_curve(config, step_minutes=60)
    # t=0: 100, t=1h: min(100+10, 500)=110
    assert df["workload_intensity"].iloc[0] == 100.0
    assert df["workload_intensity"].iloc[1] == 110.0


def test_build_workload_curve_decreasing():
    config = ScenarioConfig(
        scenario_id="test",
        scenario_type="decreasing",
        seed=42,
        base_intensity_ops_min=100.0,
        params={"rate_per_hour": 10.0, "min_intensity": 50.0},
        horizon_hours=2,
    )
    df = build_workload_curve(config, step_minutes=60)
    # t=0: 100, t=1h: max(100-10, 50)=90
    assert df["workload_intensity"].iloc[0] == 100.0
    assert df["workload_intensity"].iloc[1] == 90.0


def test_build_workload_curve_bursty():
    config = ScenarioConfig(
        scenario_id="test",
        scenario_type="bursty",
        seed=42,
        base_intensity_ops_min=100.0,
        params={
            "burst_length_min": 30,
            "idle_length_min": 30,
            "burst_intensity": 500.0,
            "idle_intensity": 50.0,
        },
        horizon_hours=1,
    )
    df = build_workload_curve(config, step_minutes=30)
    # t=0: in_burst (0 % 60 < 30) -> 500
    # t=30: not in_burst (30 % 60 < 30 is False) -> 50
    assert df["workload_intensity"].iloc[0] == 500.0
    assert df["workload_intensity"].iloc[1] == 50.0


def test_build_workload_curve_unknown_type_raises():
    config = ScenarioConfig(
        scenario_id="test",
        scenario_type="unknown_type",
        seed=42,
        base_intensity_ops_min=100.0,
        horizon_hours=1,
    )
    with pytest.raises(ValueError, match="unknown scenario_type"):
        build_workload_curve(config, step_minutes=60)


def test_build_workload_curve_clipping():
    config = ScenarioConfig(
        scenario_id="test",
        scenario_type="increasing",
        seed=42,
        base_intensity_ops_min=100.0,
        params={"rate_per_hour": 1000.0, "max_intensity": 500.0},
        horizon_hours=1,
    )
    df = build_workload_curve(config, step_minutes=30)
    # t=0min: 100, t=30min: min(100 + 1000*0.5, 500) = min(600, 500) = 500
    assert df["workload_intensity"].iloc[0] == 100.0
    assert df["workload_intensity"].iloc[1] == 500.0


# ---------------------------------------------------------------------------
# _apply_noise
# ---------------------------------------------------------------------------
def test_apply_noise_zero_scale():
    values = np.array([1.0, 2.0, 3.0])
    result = _apply_noise(values, 0.0, "normal", 42)
    np.testing.assert_allclose(result, values)


def test_apply_noise_normal():
    values = np.zeros(100)
    result = _apply_noise(values, 1.0, "normal", 42)
    assert result.std() > 0  # ruido añadido


# ---------------------------------------------------------------------------
# _clip
# ---------------------------------------------------------------------------
def test_clip():
    values = np.array([-10.0, 0.0, 50.0, 100.0, 200.0])
    result = _clip(values, 0.0, 100.0)
    np.testing.assert_allclose(result, [0.0, 0.0, 50.0, 100.0, 100.0])


# ---------------------------------------------------------------------------
# build_mandatory_scenarios
# ---------------------------------------------------------------------------
def test_build_mandatory_scenarios():
    settings = Settings(random_seed=42)
    scenarios = build_mandatory_scenarios(settings)
    assert len(scenarios) == 8
    ids = {s.scenario_id for s in scenarios}
    assert "low_stable_01" in ids
    assert "high_stable_01" in ids
    assert "periodic_01" in ids
    assert "bursty_01" in ids
    assert "spike_01" in ids
    assert "increasing_01" in ids
    assert "decreasing_01" in ids
    assert "mixed_01" in ids


# ---------------------------------------------------------------------------
# load_scenario_configs
# ---------------------------------------------------------------------------
def test_load_scenario_configs(tmp_path):
    yaml_content = """
scenarios:
  - scenario_id: test_1
    scenario_type: low_stable
    seed: 1
    base_intensity_ops_min: 100.0
  - scenario_id: test_2
    scenario_type: periodic
    seed: 2
    base_intensity_ops_min: 200.0
    amplitude_ops_min: 50.0
"""
    path = tmp_path / "scenarios.yaml"
    path.write_text(yaml_content)
    configs = load_scenario_configs(path)
    assert len(configs) == 2
    assert configs[0].scenario_id == "test_1"
    assert configs[1].scenario_id == "test_2"


def test_load_scenario_configs_not_found():
    with pytest.raises(FileNotFoundError, match="scenario config not found"):
        load_scenario_configs("/nonexistent/path.yaml")


def test_load_scenario_configs_missing_key(tmp_path):
    path = tmp_path / "bad.yaml"
    path.write_text("other_key: value\n")
    with pytest.raises(ValueError, match="YAML must contain a 'scenarios' key"):
        load_scenario_configs(path)
