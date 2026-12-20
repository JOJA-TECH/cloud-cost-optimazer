import json
from argparse import Namespace
from unittest.mock import MagicMock, Mock

import numpy as np
import pandas as pd
import pytest

from forecasting import cli, importer
from forecasting.config import Settings


def test_train_real_round_trip(tmp_path, monkeypatch):
    settings = Settings(artifacts_dir=str(tmp_path))
    rng = np.random.default_rng(8)
    cpu = rng.uniform(15, 60, 72)
    hours = pd.date_range("2026-02-01", periods=len(cpu), freq="h", tz="UTC")
    frame = pd.DataFrame(
        {
            "period_start_utc": hours,
            "period_end_utc": hours + pd.Timedelta(hours=1),
            "cpu_avg": cpu,
            "workload_intensity": cpu * 4,
            settings.target: pd.Series(cpu).shift(-1),
        }
    )
    monkeypatch.setattr(cli, "connect", MagicMock())
    monkeypatch.setattr(
        cli, "read_frame", Mock(return_value=pd.DataFrame({"resource_id": [1]}))
    )
    monkeypatch.setattr(cli, "table_row_counts", Mock(return_value=pd.DataFrame()))
    monkeypatch.setattr(cli, "extract_training_base", Mock(return_value=frame))
    monkeypatch.setattr(
        cli.tn, "DEFAULT_GRIDS", {"linear": [{}], "ridge": [{"alpha": 2}]}
    )
    args = Namespace(
        output_dir=tmp_path, seed=8, target=None, coverage=0.9, cv_splits=3
    )
    assert cli.cmd_train_real(args, settings) == 0
    meta = json.loads((tmp_path / "model_metadata.json").read_text())
    predictions = pd.read_csv(tmp_path / "predictions_test.csv")
    assert len(predictions) == meta["test_rows"] > 0
    assert (predictions.y_upper >= predictions.y_lower).all()
    assert settings.target not in meta["feature_list"]
    with pytest.raises(ValueError, match="target"):
        cli.md.build_matrix(frame, [settings.target], settings.target)


def test_profile_pipeline_writes_inventory_and_stops_on_error(tmp_path, monkeypatch):
    settings = Settings(artifacts_dir=str(tmp_path), resource_uid="primary")
    times = pd.date_range("2026-01-01", periods=24, freq="h", tz="UTC")
    hourly = pd.DataFrame(
        {
            "period_start_utc": times,
            "period_end_utc": times + pd.Timedelta(hours=1),
            "cpu_avg": range(24),
            "workload_class": "mixed",
            "resource_uid": "primary",
            "experiment_uid": "demo",
        }
    )
    readings = pd.DataFrame(
        {
            "observed_at_utc": times,
            "metric_code": "cpu_percent",
            "source": "monitor",
            "interval_seconds": 3600,
            "value": range(24),
            "quality_status": "usable",
        }
    )
    resources = pd.DataFrame(
        {"resource_id": [4, 9], "resource_uid": ["other", "primary"]}
    )
    monkeypatch.setattr(cli, "connect", MagicMock())
    monkeypatch.setattr(cli, "source_connection", MagicMock())
    monkeypatch.setattr(
        cli,
        "initialize_local_database",
        Mock(
            return_value={
                "baseline_applied": True,
                "migrations": ["001"],
            }
        ),
    )
    monkeypatch.setattr(cli, "table_row_counts", Mock(return_value=pd.DataFrame()))
    monkeypatch.setattr(
        importer,
        "import_real_data",
        Mock(
            return_value=importer.ImportReport(
                experiment_uid="demo",
                resource_uid="primary",
            )
        ),
    )
    monkeypatch.setattr(
        cli,
        "read_frame",
        Mock(side_effect=[resources, readings, readings[:2].copy(), hourly]),
    )
    extract = Mock(return_value=hourly)
    monkeypatch.setattr(cli, "extract_hourly_features", extract)
    monkeypatch.setattr(cli, "extract_training_base", Mock(return_value=hourly))
    monkeypatch.setattr(cli, "cmd_train_real", Mock(return_value=3))
    generate = Mock()
    monkeypatch.setattr(cli, "cmd_generate_scenarios", generate)
    assert cli.cmd_run_all(Namespace(output_dir=None), settings) == 3
    generate.assert_not_called()
    assert extract.call_args.args[1] == 9
    profile = json.loads((tmp_path / "real_data_profile.json").read_text())
    assert profile["resource_id"] == 9
    assert profile["counts"] == {
        "metric_readings": 24,
        "metric_samples": 2,
        "hourly_features": 24,
        "training_rows": 24,
    }
    inventory = pd.read_csv(tmp_path / "real_profile/real_metric_inventory.csv")
    assert inventory["timestamps"].tolist() == [24]


def test_model_documentation_and_lineage(monkeypatch):
    settings = Settings()
    manifest = {
        "period_start_utc": "2026-01-01",
        "period_end_utc": "2026-01-02",
        "row_count": 24,
        "dataset_hash": "dataset-01",
    }
    metadata = {
        "target": settings.target,
        "feature_list": ["cpu_avg"],
        "feature_definition_hash": "features-01",
        "random_seed": 42,
        "model_name": "ridge",
        "hyperparameters": {"alpha": 2},
        "target_transform": "diff",
        "model_selection": {"n_splits": 4},
        "prediction_interval": {
            "formal_guarantee_level": 0.9,
            "measured_coverage_on_test": 0.8,
        },
        "prediction_interval_alternates": {
            "split": {"half_width": 2.0, "measured_coverage_on_test": 0.7}
        },
    }
    text = cli._real_model_readme(
        "ridge", settings.target, {"ridge": {"mae": 1.5}}, manifest, metadata
    )
    for item in ("dataset-01", "features-01", "4 folds", "1.5000", "80%"):
        assert item in text
    connection = MagicMock()
    cursor = connection.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
    cursor.fetchone.side_effect = [(7,), (23,)]
    monkeypatch.setattr(cli, "connect", connection)
    cli._register_lineage(settings=settings, metadata=metadata, manifest=manifest)
    assert any("dataset-01" in call.args[1] for call in cursor.execute.call_args_list)
    assert "ridge" in cursor.execute.call_args.args[1]
