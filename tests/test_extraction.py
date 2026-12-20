"""Tests para forecasting.extraction (funciones puras + mocks de read_frame)."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pandas as pd
import pytest

from forecasting.extraction import (
    BASE_COLUMNS,
    TARGET_COLUMNS,
    TemporalSplit,
    extract_training_base,
    extract_hourly_features,
    iter_targets,
    split_summary,
    temporal_split,
    walk_forward_splits,
)


# ---------------------------------------------------------------------------
# TemporalSplit
# ---------------------------------------------------------------------------
def test_temporal_split_properties():
    frame = pd.DataFrame(
        {
            "period_start_utc": pd.to_datetime(
                ["2026-01-01", "2026-01-02", "2026-01-03"], utc=True
            ),
            "a": [1.0, 2.0, 3.0],
        }
    )
    ts = TemporalSplit("train", frame)
    assert ts.name == "train"
    assert ts.rows == 3
    assert ts.period_start == "2026-01-01 00:00:00+00:00"
    assert ts.period_end == "2026-01-03 00:00:00+00:00"


def test_temporal_split_empty():
    ts = TemporalSplit("empty", pd.DataFrame())
    assert ts.rows == 0
    assert ts.period_start is None
    assert ts.period_end is None


# ---------------------------------------------------------------------------
# temporal_split
# ---------------------------------------------------------------------------
def test_temporal_split_ratios():
    n = 100
    frame = pd.DataFrame(
        {
            "period_start_utc": pd.date_range("2026-01-01", periods=n, freq="h", tz="UTC"),
            "a": range(n),
        }
    )
    splits = temporal_split(frame, train=0.7, validation=0.15, test=0.15)
    assert set(splits.keys()) == {"train", "validation", "test"}
    assert len(splits["train"].frame) == 70
    assert len(splits["validation"].frame) == 15
    assert len(splits["test"].frame) == 15
    # Orden temporal: train tiene las fechas más antiguas
    assert splits["train"].frame["period_start_utc"].iloc[-1] <= splits["validation"].frame["period_start_utc"].iloc[0]
    assert splits["validation"].frame["period_start_utc"].iloc[-1] <= splits["test"].frame["period_start_utc"].iloc[0]


def test_temporal_split_invalid_ratios_raises():
    frame = pd.DataFrame({"a": [1.0, 2.0]})
    with pytest.raises(ValueError, match="split ratios must sum to 1"):
        temporal_split(frame, train=0.5, validation=0.3, test=0.3)


def test_temporal_split_empty_frame():
    result = temporal_split(
        pd.DataFrame({"period_start_utc": pd.Series([], dtype="datetime64[ns, UTC]")}),
        train=0.7, validation=0.15, test=0.15,
    )
    assert set(result.keys()) == {"train", "validation", "test"}
    assert all(len(s.frame) == 0 for s in result.values())


# ---------------------------------------------------------------------------
# walk_forward_splits
# ---------------------------------------------------------------------------
def test_walk_forward_splits_basic():
    n = 20
    frame = pd.DataFrame(
        {
            "period_start_utc": pd.date_range("2026-01-01", periods=n, freq="h", tz="UTC"),
            "a": range(n),
        }
    )
    splits = walk_forward_splits(frame, n_splits=3, min_train=5, validation_size=3)
    assert len(splits) == 3
    # Split 0: train=5, val=3
    assert len(splits[0][0]) == 5
    assert len(splits[0][1]) == 3
    # Split 1: train=8, val=3
    assert len(splits[1][0]) == 8
    assert len(splits[1][1]) == 3


def test_walk_forward_splits_stops_when_validation_exceeds_total():
    n = 10
    frame = pd.DataFrame(
        {
            "period_start_utc": pd.date_range("2026-01-01", periods=n, freq="h", tz="UTC"),
            "a": range(n),
        }
    )
    splits = walk_forward_splits(frame, n_splits=10, min_train=5, validation_size=3)
    # Split 0: train=5, val=3 -> validation_end=8 <= 10 ✓
    # Split 1: train=8, val=3 -> validation_end=11 > 10 ✗ break
    assert len(splits) == 1


# ---------------------------------------------------------------------------
# split_summary
# ---------------------------------------------------------------------------
def test_split_summary():
    frame = pd.DataFrame(
        {
            "period_start_utc": pd.to_datetime(
                ["2026-01-01", "2026-01-02"], utc=True
            ),
            "a": [1.0, 2.0],
        }
    )
    ts = TemporalSplit("train", frame)
    summary = split_summary({"train": ts})
    assert summary == {
        "train": {
            "rows": 2,
            "period_start_utc": "2026-01-01 00:00:00+00:00",
            "period_end_utc": "2026-01-02 00:00:00+00:00",
        }
    }


# ---------------------------------------------------------------------------
# iter_targets
# ---------------------------------------------------------------------------
def test_iter_targets_available():
    frame = pd.DataFrame(
        {
            "target_cpu_avg_next1h": [1.0, 2.0, None],
            "target_workload_next1h": [None, None, None],
            "other": [1.0, 2.0, 3.0],
        }
    )
    result = iter_targets(frame, ["target_cpu_avg_next1h", "target_workload_next1h", "nonexistent"])
    assert result == ["target_cpu_avg_next1h"]


def test_iter_targets_empty():
    result = iter_targets(pd.DataFrame(), ["a", "b"])
    assert result == []


# ---------------------------------------------------------------------------
# extract_training_base (con mock de read_frame)
# ---------------------------------------------------------------------------
def test_extract_training_base_selects_available_columns(monkeypatch):
    import forecasting.extraction as ext_mod

    conn = MagicMock()
    cur = MagicMock()
    conn.cursor.return_value.__enter__.return_value = cur

    # Primera consulta: columnas disponibles
    cur.description = [SimpleNamespace(name="column_name")]
    cur.fetchall.return_value = [
        ("period_start_utc",),
        ("cpu_avg",),
        ("target_cpu_avg_next1h",),
        ("other_col",),
    ]

    def fake_read_frame(c, statement, params=None):
        if "information_schema.columns" in statement:
            return pd.DataFrame(
                {
                    "column_name": [
                        "period_start_utc",
                        "cpu_avg",
                        "target_cpu_avg_next1h",
                        "other_col",
                    ]
                }
            )
        # Segunda consulta: datos
        return pd.DataFrame(
            {
                "period_start_utc": pd.to_datetime(
                    ["2026-01-01", "2026-01-02"], utc=True
                ),
                "cpu_avg": [10.0, 20.0],
                "target_cpu_avg_next1h": [11.0, 21.0],
            }
        )

    monkeypatch.setattr(ext_mod, "read_frame", fake_read_frame)

    result = extract_training_base(conn, resource_id=1)
    assert len(result) == 2
    assert "cpu_avg" in result.columns
    assert "target_cpu_avg_next1h" in result.columns
    assert "other_col" not in result.columns  # no está en BASE_COLUMNS


def test_extract_training_base_no_columns_raises(monkeypatch):
    import forecasting.extraction as ext_mod

    conn = MagicMock()

    def fake_read_frame(c, statement, params=None):
        if "information_schema.columns" in statement:
            return pd.DataFrame({"column_name": ["unrelated_col"]})
        return pd.DataFrame()

    monkeypatch.setattr(ext_mod, "read_frame", fake_read_frame)

    with pytest.raises(ValueError, match="does not expose the expected columns"):
        extract_training_base(conn, resource_id=1)


# ---------------------------------------------------------------------------
# extract_hourly_features (con mock de read_frame)
# ---------------------------------------------------------------------------
def test_extract_hourly_features(monkeypatch):
    import forecasting.extraction as ext_mod

    conn = MagicMock()

    def fake_read_frame(c, statement, params=None):
        return pd.DataFrame(
            {
                "period_start_utc": pd.to_datetime(
                    ["2026-01-01 00:00", "2026-01-01 01:00"], utc=True
                ),
                "cpu_avg": [10.0, 20.0],
            }
        )

    monkeypatch.setattr(ext_mod, "read_frame", fake_read_frame)

    result = extract_hourly_features(conn, resource_id=1)
    assert len(result) == 2
    assert "cpu_avg" in result.columns
