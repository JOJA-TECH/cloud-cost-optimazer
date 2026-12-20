"""Tests para forecasting.training (mocks de DB, datos sintéticos puros)."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest

from forecasting import training


# ---------------------------------------------------------------------------
# Cursor falso para evitar problemas con MagicMock side_effect + tuples
# ---------------------------------------------------------------------------
class _FakeCursor:
    def __init__(self, fetchone_results, fetchall_rows, description=None):
        self._fetchone_iter = list(fetchone_results or [])
        self.fetchall_rows = list(fetchall_rows or [])
        self.description = description or []
        self.executed = []

    def execute(self, *args, **kwargs):
        self.executed.append(args[0] if args else "")

    def fetchone(self):
        if self._fetchone_iter:
            return self._fetchone_iter.pop(0)
        return None

    def fetchall(self):
        return self.fetchall_rows

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


def _make_conn(fetchone_results=None, fetchall_rows=None, description=None):
    conn = MagicMock()
    conn.__enter__.return_value = conn  # with psycopg.connect(...) as conn: devuelve conn mismo
    cur = _FakeCursor(fetchone_results, fetchall_rows, description)
    conn.cursor.return_value.__enter__.return_value = cur
    return conn, cur


# ---------------------------------------------------------------------------
# _compute_dataset_hash
# ---------------------------------------------------------------------------
def test_compute_dataset_hash_deterministic():
    X = pd.DataFrame({"a": [1.0, 2.0], "b": [3.0, 4.0]})
    y = pd.Series([5.0, 6.0])
    h1 = training._compute_dataset_hash(X, y, ["a", "b"], "target_cpu_avg_next1h")
    h2 = training._compute_dataset_hash(X, y, ["a", "b"], "target_cpu_avg_next1h")
    assert h1 == h2
    assert len(h1) == 64


def test_compute_dataset_hash_changes_with_data():
    X1 = pd.DataFrame({"a": [1.0, 2.0]})
    X2 = pd.DataFrame({"a": [1.0, 3.0]})
    y = pd.Series([5.0, 6.0])
    h1 = training._compute_dataset_hash(X1, y, ["a"], "target_cpu_avg_next1h")
    h2 = training._compute_dataset_hash(X2, y, ["a"], "target_cpu_avg_next1h")
    assert h1 != h2


# ---------------------------------------------------------------------------
# list_models
# ---------------------------------------------------------------------------
def test_list_models():
    conn, cur = _make_conn(
        fetchone_results=None,
        fetchall_rows=[(1, "m1"), (2, "m2")],
        description=[
            SimpleNamespace(name="model_version_id"),
            SimpleNamespace(name="model_name"),
        ],
    )

    with patch("forecasting.training.psycopg.connect", return_value=conn):
        result = training.list_models()
    assert len(result) == 2
    assert result[0]["model_version_id"] == 1
    assert result[0]["model_name"] == "m1"


# ---------------------------------------------------------------------------
# promote_model
# ---------------------------------------------------------------------------
def test_promote_model_success():
    conn, cur = _make_conn(
        fetchone_results=[(True, None), (1,)],
        fetchall_rows=[],
    )

    with patch("forecasting.training.psycopg.connect", return_value=conn):
        result = training.promote_model(model_name="m", model_version="1.0.0")
    assert result["stage"] == "champion"
    assert result["model_version_id"] == 1


def test_promote_model_not_eligible():
    conn, cur = _make_conn(
        fetchone_results=[(False, "mae too high")],
        fetchall_rows=[],
    )

    with patch("forecasting.training.psycopg.connect", return_value=conn):
        with pytest.raises(ValueError, match="not eligible for promotion"):
            training.promote_model(model_name="m", model_version="1.0.0")


# ---------------------------------------------------------------------------
# _build_training_matrix
# ---------------------------------------------------------------------------
def test_build_training_matrix_basic():
    n = 20
    times = pd.date_range("2026-01-01", periods=n, freq="h", tz="UTC")
    df = pd.DataFrame(
        {
            "period_start_utc": times,
            "cpu_avg": [10.0 + i for i in range(n)],
            "workload_intensity": [1.0 + i * 0.1 for i in range(n)],
            "storage_growth_bytes": [100.0 + i for i in range(n)],
            "cpu_max": [None] * n,
            "data_io_avg": [None] * n,
            "is_peak_hour": [False] * n,
        }
    )
    X, y, feature_cols = training._build_training_matrix(df, "target_cpu_avg_next1h")
    assert len(X) > 0
    assert len(y) == len(X)
    assert len(feature_cols) > 0
    assert y.notna().sum() > 0


# ---------------------------------------------------------------------------
# train_model (mocks de DB y _load_features/_build_training_matrix)
# ---------------------------------------------------------------------------
def _make_train_model_conn():
    """Conn mock para train_model: modelo no existe, dataset no existe."""
    conn = MagicMock()
    conn.__enter__.return_value = conn

    # Cursor 1: chequear modelo existente
    cur1 = _FakeCursor(fetchone_results=[None], fetchall_rows=[])
    # Cursor 2: chequear dataset, insert dataset, insert run, insert model_version
    cur2 = _FakeCursor(
        fetchone_results=[None, (1,), (1,), (1,)],
        fetchall_rows=[],
    )
    conn.cursor.return_value.__enter__.side_effect = [cur1, cur2]
    return conn


def test_train_model_success(tmp_path):
    n = 30
    times = pd.date_range("2026-01-01", periods=n, freq="h", tz="UTC")
    df = pd.DataFrame(
        {
            "period_start_utc": times,
            "cpu_avg": [10.0 + i for i in range(n)],
            "workload_intensity": [1.0 + i * 0.1 for i in range(n)],
            "storage_growth_bytes": [100.0 + i for i in range(n)],
            "is_peak_hour": [False] * n,
        }
    )

    X = pd.DataFrame(
        {
            "cpu_avg": [10.0 + i for i in range(25)],
            "workload_intensity": [1.0 + i * 0.1 for i in range(25)],
            "storage_growth_bytes": [100.0 + i for i in range(25)],
        }
    )
    y = pd.Series([11.0 + i for i in range(25)])

    conn = _make_train_model_conn()

    with patch("forecasting.training.psycopg.connect", return_value=conn):
        with patch.object(training, "_load_features", return_value=df):
            with patch.object(
                training, "_build_training_matrix", return_value=(X, y, list(X.columns))
            ):
                result = training.train_model(
                    resource_uid="res-1",
                    target="target_cpu_avg_next1h",
                    model_name="m",
                    model_version="1.0.0",
                    model_dir=str(tmp_path),
                    algorithm="linear",
                )

    assert result["model_name"] == "m"
    assert result["model_version"] == "1.0.0"
    assert "mae" in result
    assert result["training_rows"] > 0

    artefact_dir = tmp_path / "target_cpu_avg_next1h" / "1.0.0"
    assert (artefact_dir / "model.joblib").is_file()
    assert (artefact_dir / "model_metadata.json").is_file()


def test_train_model_insufficient_data_raises():
    conn = _make_train_model_conn()
    conn.cursor.return_value.__enter__.side_effect = [
        _FakeCursor(fetchone_results=[None], fetchall_rows=[]),
    ]

    with patch("forecasting.training.psycopg.connect", return_value=conn):
        with patch.object(training, "_load_features", return_value=pd.DataFrame()):
            with pytest.raises(ValueError, match="insufficient data"):
                training.train_model(
                    resource_uid="res-1",
                    target="target_cpu_avg_next1h",
                    model_name="m",
                    model_version="1.0.0",
                )
