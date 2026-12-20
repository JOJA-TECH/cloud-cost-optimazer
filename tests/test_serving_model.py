"""Tests para forecasting.serving.model (usa tmp_path y joblib, sin dependencias externas)."""

import json
from pathlib import Path
from types import SimpleNamespace

import joblib
import numpy as np
import pytest
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import LinearRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from forecasting.serving.model import (
    ModelArtifact,
    ModelRegistry,
    discover_artifacts,
    load_artifact,
    load_registry,
)


class _FakeModel:
    """Modelo falso con predict y named_steps (para simular sklearn Pipeline)."""

    def __init__(self, value: float = 1.0):
        self.value = value
        self.named_steps = {"reg": self}

    def predict(self, X):
        return np.full(len(X), self.value)


# ---------------------------------------------------------------------------
# ModelArtifact
# ---------------------------------------------------------------------------
def test_model_artifact_properties():
    model = _FakeModel(42.0)
    metadata = {
        "model_name": "test_model",
        "model_version": "1.0.0",
        "model_kind": "random_forest",
        "feature_list": ["cpu_avg", "workload_intensity"],
        "target": "target_cpu_avg_next1h",
        "period_type": "1h",
        "prediction_interval": {"lower_offset": -2, "upper_offset": 3},
        "feature_definition_hash": "abc123",
        "dataset_hash": "def456",
        "target_transform": "level",
    }
    artifact = ModelArtifact(
        model=model,
        metadata=metadata,
        model_dir=Path("/tmp/artifacts/target_cpu_avg_next1h/1.0.0"),
        target="target_cpu_avg_next1h",
        version="1.0.0",
    )
    assert artifact.model_name == "test_model"
    assert artifact.model_version == "1.0.0"
    assert artifact.model_kind == "random_forest"
    assert artifact.period_type == "1h"
    assert artifact.feature_list == ["cpu_avg", "workload_intensity"]
    assert artifact.feature_definition_hash == "abc123"
    assert artifact.dataset_hash == "def456"
    assert artifact.target_transform == "level"
    assert artifact.interval_config == {"lower_offset": -2, "upper_offset": 3}
    assert artifact.is_differenced() is False


def test_model_artifact_is_differenced():
    from forecasting.transforms import DifferencedPredictor

    dp = DifferencedPredictor.__new__(DifferencedPredictor)
    artifact = ModelArtifact(
        model=dp,
        metadata={"target": "t", "model_version": "1", "model_kind": "rf",
                  "feature_list": ["a"], "prediction_interval": None},
        model_dir=Path("/tmp"),
        target="t",
        version="1",
    )
    assert artifact.is_differenced() is True


def test_model_artifact_predict():
    model = _FakeModel(7.5)
    artifact = ModelArtifact(
        model=model,
        metadata={"target": "t", "model_version": "1", "model_kind": "rf",
                  "feature_list": ["a"], "prediction_interval": None},
        model_dir=Path("/tmp"),
        target="t",
        version="1",
    )
    X = np.array([[1.0, 2.0], [3.0, 4.0]])
    result = artifact.predict(X)
    np.testing.assert_allclose(result, [7.5, 7.5])


# ---------------------------------------------------------------------------
# ModelRegistry
# ---------------------------------------------------------------------------
def test_model_registry_targets_and_versions():
    model = _FakeModel()
    artifact = ModelArtifact(
        model=model,
        metadata={"target": "cpu", "model_version": "1.0", "model_kind": "rf",
                  "feature_list": ["a"], "prediction_interval": None},
        model_dir=Path("/tmp/cpu/1.0"),
        target="cpu",
        version="1.0",
    )
    artifact2 = ModelArtifact(
        model=model,
        metadata={"target": "cpu", "model_version": "2.0", "model_kind": "rf",
                  "feature_list": ["a"], "prediction_interval": None},
        model_dir=Path("/tmp/cpu/2.0"),
        target="cpu",
        version="2.0",
    )
    artifact3 = ModelArtifact(
        model=model,
        metadata={"target": "mem", "model_version": "1.0", "model_kind": "rf",
                  "feature_list": ["a"], "prediction_interval": None},
        model_dir=Path("/tmp/mem/1.0"),
        target="mem",
        version="1.0",
    )

    registry = ModelRegistry(
        model_dir=Path("/tmp"),
        by_target={
            "cpu": {"1.0": artifact, "2.0": artifact2},
            "mem": {"1.0": artifact3},
        },
    )
    assert registry.targets() == ["cpu", "mem"]
    assert registry.versions("cpu") == ["1.0", "2.0"]
    assert registry.versions("mem") == ["1.0"]
    assert registry.default_version("cpu") == "2.0"
    assert registry.default_version("mem") == "1.0"
    assert registry.default_version("nonexistent") is None


def test_model_registry_get():
    model = _FakeModel()
    artifact = ModelArtifact(
        model=model,
        metadata={"target": "cpu", "model_version": "1.0", "model_kind": "rf",
                  "feature_list": ["a"], "prediction_interval": None},
        model_dir=Path("/tmp/cpu/1.0"),
        target="cpu",
        version="1.0",
    )
    registry = ModelRegistry(
        model_dir=Path("/tmp"),
        by_target={"cpu": {"1.0": artifact}},
    )
    assert registry.get("cpu") is artifact
    assert registry.get("cpu", "1.0") is artifact
    assert registry.get("cpu", "99.0") is None
    assert registry.get("nonexistent") is None


def test_model_registry_has_target():
    model = _FakeModel()
    artifact = ModelArtifact(
        model=model,
        metadata={"target": "cpu", "model_version": "1.0", "model_kind": "rf",
                  "feature_list": ["a"], "prediction_interval": None},
        model_dir=Path("/tmp/cpu/1.0"),
        target="cpu",
        version="1.0",
    )
    registry = ModelRegistry(
        model_dir=Path("/tmp"),
        by_target={"cpu": {"1.0": artifact}},
    )
    assert registry.has_target("cpu") is True
    assert registry.has_target("mem") is False


# ---------------------------------------------------------------------------
# load_artifact
# ---------------------------------------------------------------------------
def _make_artifact_dir(tmp_path: Path, target: str = "cpu", version: str = "1.0.0"):
    artifact_dir = tmp_path / target / version
    artifact_dir.mkdir(parents=True)
    # Envolver en Pipeline para que tenga named_steps (requerido por _validate_object)
    model = Pipeline(
        [
            ("scaler", StandardScaler(with_mean=False)),
            ("reg", RandomForestRegressor(n_estimators=5, random_state=42)),
        ]
    )
    joblib.dump(model, artifact_dir / "model.joblib")
    metadata = {
        "model_name": "test_model",
        "model_version": version,
        "model_kind": "random_forest",
        "feature_list": ["cpu_avg", "workload_intensity"],
        "target": target,
        "period_type": "1h",
        "prediction_interval": {"lower_offset": -2, "upper_offset": 3},
        "dataset_hash": "def",
        "target_transform": "level",
    }
    (artifact_dir / "model_metadata.json").write_text(json.dumps(metadata))
    return artifact_dir


def test_load_artifact_success(tmp_path):
    artifact_dir = _make_artifact_dir(tmp_path)
    artifact = load_artifact(artifact_dir)
    assert artifact.target == "cpu"
    assert artifact.version == "1.0.0"
    assert artifact.model_name == "test_model"
    assert artifact.feature_list == ["cpu_avg", "workload_intensity"]


def test_load_artifact_missing_model_file(tmp_path):
    artifact_dir = tmp_path / "cpu" / "1.0.0"
    artifact_dir.mkdir(parents=True)
    (artifact_dir / "model_metadata.json").write_text("{}")
    with pytest.raises(Exception, match="model artifact not found"):
        load_artifact(artifact_dir)


def test_load_artifact_missing_metadata(tmp_path):
    artifact_dir = tmp_path / "cpu" / "1.0.0"
    artifact_dir.mkdir(parents=True)
    joblib.dump(RandomForestRegressor(), artifact_dir / "model.joblib")
    with pytest.raises(Exception, match="model metadata not found"):
        load_artifact(artifact_dir)


def test_load_artifact_invalid_metadata(tmp_path):
    artifact_dir = tmp_path / "cpu" / "1.0.0"
    artifact_dir.mkdir(parents=True)
    joblib.dump(RandomForestRegressor(), artifact_dir / "model.joblib")
    (artifact_dir / "model_metadata.json").write_text(json.dumps({"model_name": "x"}))
    with pytest.raises(Exception, match="metadata missing required fields"):
        load_artifact(artifact_dir)


# ---------------------------------------------------------------------------
# discover_artifacts
# ---------------------------------------------------------------------------
def test_discover_artifacts_empty_dir(tmp_path):
    result = discover_artifacts(tmp_path)
    assert result == []


def test_discover_artifacts_nonexistent_dir(tmp_path):
    result = discover_artifacts(tmp_path / "no_such_dir")
    assert result == []


def test_discover_artifacts_finds_artifacts(tmp_path):
    _make_artifact_dir(tmp_path, "cpu", "1.0.0")
    _make_artifact_dir(tmp_path, "mem", "1.0.0")
    artifacts = discover_artifacts(tmp_path)
    assert len(artifacts) == 2
    targets = {a.target for a in artifacts}
    assert targets == {"cpu", "mem"}


# ---------------------------------------------------------------------------
# load_registry
# ---------------------------------------------------------------------------
def test_load_registry_from_directory(tmp_path):
    _make_artifact_dir(tmp_path, "cpu", "1.0.0")
    _make_artifact_dir(tmp_path, "cpu", "2.0.0")
    registry = load_registry(tmp_path)
    assert registry.targets() == ["cpu"]
    assert registry.versions("cpu") == ["1.0.0", "2.0.0"]
    assert registry.default_version("cpu") == "2.0.0"
