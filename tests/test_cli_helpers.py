"""Tests para las funciones helper de forecasting.cli (sin dependencias de DB)."""

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from forecasting import cli


# ---------------------------------------------------------------------------
# _utc_now
# ---------------------------------------------------------------------------
def test_utc_now():
    result = cli._utc_now()
    # Debe ser una cadena ISO con zona horaria
    assert "+00:00" in result or result.endswith("Z")
    assert "T" in result


# ---------------------------------------------------------------------------
# _write_json
# ---------------------------------------------------------------------------
def test_write_json(tmp_path):
    path = tmp_path / "test.json"
    cli._write_json(path, {"a": 1, "b": [2, 3]})
    assert path.is_file()
    data = json.loads(path.read_text())
    assert data == {"a": 1, "b": [2, 3]}


def test_write_json_creates_parent_dirs(tmp_path):
    path = tmp_path / "subdir" / "deep" / "test.json"
    cli._write_json(path, {"x": 1})
    assert path.is_file()


# ---------------------------------------------------------------------------
# _write_frame
# ---------------------------------------------------------------------------
def test_write_frame(tmp_path):
    path = tmp_path / "test.csv"
    df = pd.DataFrame({"a": [1, 2], "b": [3.0, 4.0]})
    cli._write_frame(path, df)
    assert path.is_file()
    df2 = pd.read_csv(path)
    assert len(df2) == 2
    assert list(df2.columns) == ["a", "b"]


# ---------------------------------------------------------------------------
# _git
# ---------------------------------------------------------------------------
def test_git_returns_string(monkeypatch):
    monkeypatch.setattr(
        cli.subprocess, "run", MagicMock(return_value=SimpleNamespace(stdout="abc123\n"))
    )
    result = cli._git("rev-parse", "HEAD")
    assert result == "abc123"


def test_git_returns_empty_on_error(monkeypatch):
    def boom(*args, **kwargs):
        raise Exception("git not found")

    monkeypatch.setattr(cli.subprocess, "run", boom)
    result = cli._git("rev-parse", "HEAD")
    assert result == ""


# ---------------------------------------------------------------------------
# _git_context
# ---------------------------------------------------------------------------
def test_git_context(monkeypatch):
    monkeypatch.setattr(
        cli.subprocess, "run", MagicMock(return_value=SimpleNamespace(stdout="abc123\n"))
    )
    ctx = cli._git_context()
    assert "code_commit" in ctx
    assert "branch" in ctx


# ---------------------------------------------------------------------------
# _source_schema_hash
# ---------------------------------------------------------------------------
def test_source_schema_hash_exists():
    result = cli._source_schema_hash()
    # Debe ser un hash SHA-256 de 64 caracteres o string vacío si no existe el archivo
    assert result == "" or len(result) == 64


# ---------------------------------------------------------------------------
# _real_model_readme
# ---------------------------------------------------------------------------
def test_real_model_readme():
    model_name = "rf_model"
    target = "target_cpu_avg_next1h"
    test_metrics = {
        "rf_model": {"mae": 0.5, "rmse": 0.7, "smape": 5.0, "mase": 0.8}
    }
    manifest = {
        "row_count": 100,
        "period_start_utc": "2026-01-01",
        "period_end_utc": "2026-01-02",
        "dataset_hash": "abc123",
    }
    metadata = {
        "target": target,
        "random_seed": 42,
        "target_transform": "level",
        "feature_definition_hash": "def456",
        "model_selection": {"n_splits": 5, "n_evaluation_points": 30},
    }

    result = cli._real_model_readme(model_name, target, test_metrics, manifest, metadata)
    assert model_name in result
    assert target in result
    assert "# Modelo real" in result
    assert "## Métricas en el test real" in result


def test_real_model_readme_with_interval():
    model_name = "rf_model"
    target = "target_cpu_avg_next1h"
    test_metrics = {
        "rf_model": {"mae": 0.5, "rmse": 0.7, "smape": 5.0, "mase": 0.8}
    }
    manifest = {
        "row_count": 100,
        "period_start_utc": "2026-01-01",
        "period_end_utc": "2026-01-02",
        "dataset_hash": "abc123",
    }
    metadata = {
        "target": target,
        "random_seed": 42,
        "target_transform": "level",
        "feature_definition_hash": "def456",
        "model_selection": {"n_splits": 5},
        "prediction_interval": {
            "primary_method": "jackknife+",
            "formal_guarantee_level": 0.8,
            "measured_coverage_on_test": 0.75,
            "half_width": 3.5,
            "nominal_coverage": 0.8,
            "finite_sample_rank": 5,
            "n_calibration_scores": 10,
            "guarantee": "P(y en [pred - q, pred + q]) >= 80%",
        },
    }

    result = cli._real_model_readme(model_name, target, test_metrics, manifest, metadata)
    assert "## Intervalo de predicción" in result
    assert "jackknife+" in result
