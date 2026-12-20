"""Tests para forecasting.synthetic.provenance (datos sintéticos puros)."""

from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import pytest

from forecasting.synthetic.provenance import (
    PROVENANCE_COLUMNS,
    SyntheticManifest,
    build_manifest,
    verify_provenance,
)


# ---------------------------------------------------------------------------
# SyntheticManifest
# ---------------------------------------------------------------------------
def test_synthetic_manifest_defaults():
    m = SyntheticManifest(
        dataset_hash="abc",
        feature_definition_hash="def",
        source_schema_hash="ghi",
        code_commit="jkl",
        branch="main",
        created_at_utc="2026-01-01T00:00:00+00:00",
        random_seed=42,
        row_count=100,
    )
    assert m.source_type == "synthetic"
    assert m.experiment_uid == ""
    assert m.period_start_utc is None
    assert m.period_end_utc is None
    assert m.scenarios == []


def test_synthetic_manifest_to_dict():
    m = SyntheticManifest(
        dataset_hash="abc",
        feature_definition_hash="def",
        source_schema_hash="ghi",
        code_commit="jkl",
        branch="main",
        created_at_utc="2026-01-01T00:00:00+00:00",
        random_seed=42,
        row_count=100,
        experiment_uid="exp-1",
        scenarios=[{"name": "A"}],
    )
    d = m.to_dict()
    assert d["dataset_hash"] == "abc"
    assert d["source_type"] == "synthetic"
    assert d["experiment_uid"] == "exp-1"
    assert d["scenarios"] == [{"name": "A"}]


def test_synthetic_manifest_save(tmp_path):
    m = SyntheticManifest(
        dataset_hash="abc",
        feature_definition_hash="def",
        source_schema_hash="ghi",
        code_commit="jkl",
        branch="main",
        created_at_utc="2026-01-01T00:00:00+00:00",
        random_seed=42,
        row_count=100,
    )
    path = tmp_path / "manifest.json"
    m.save(path)
    assert path.is_file()
    content = path.read_text()
    assert "abc" in content
    assert "100" in content


# ---------------------------------------------------------------------------
# verify_provenance
# ---------------------------------------------------------------------------
def test_verify_provenance_complete():
    frame = pd.DataFrame({c: [1, 2, 3] for c in PROVENANCE_COLUMNS})
    result = verify_provenance(frame)
    assert result["missing_columns"] == []
    assert result["complete"] is True


def test_verify_provenance_missing_columns():
    frame = pd.DataFrame({"row_origin": [1], "scenario_id": [2]})
    result = verify_provenance(frame)
    assert len(result["missing_columns"]) > 0
    assert result["complete"] is False


def test_verify_provenance_with_nulls():
    frame = pd.DataFrame({c: [1.0, None, 3.0] for c in PROVENANCE_COLUMNS})
    result = verify_provenance(frame)
    assert result["complete"] is False
    assert all(v > 0 for v in result["null_counts"].values())


# ---------------------------------------------------------------------------
# build_manifest
# ---------------------------------------------------------------------------
def test_build_manifest_basic():
    frame = pd.DataFrame(
        {"period_start_utc": pd.date_range("2026-01-01", periods=5, freq="h", tz="UTC")}
    )
    m = build_manifest(
        frame=frame,
        dataset_hash="abc",
        feature_definition_hash="def",
        source_schema_hash="ghi",
        code_commit="jkl",
        branch="main",
        random_seed=42,
        experiment_uid="exp-1",
        scenarios=[{"name": "A"}],
    )
    assert m.dataset_hash == "abc"
    assert m.random_seed == 42
    assert m.row_count == 5
    assert m.experiment_uid == "exp-1"
    assert m.scenarios == [{"name": "A"}]
    assert m.period_start_utc is not None
    assert m.period_end_utc is not None


def test_build_manifest_empty_frame():
    m = build_manifest(
        frame=pd.DataFrame(),
        dataset_hash="abc",
        feature_definition_hash="def",
        source_schema_hash="ghi",
        code_commit="jkl",
        branch="main",
        random_seed=42,
        experiment_uid="exp-1",
        scenarios=[],
    )
    assert m.row_count == 0
    assert m.period_start_utc is None
    assert m.period_end_utc is None
