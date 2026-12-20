"""Tests para forecasting.training_cli (mocks de argparse y training)."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# main - train command success
# ---------------------------------------------------------------------------
def test_cli_train_success():
    from forecasting import training_cli

    mock_result = {
        "training_run_id": "run-123",
        "model_version_id": 42,
        "model_name": "cpu_model",
        "model_version": "1.0.0",
        "mae": 0.5,
        "training_rows": 100,
        "artefact_path": "/tmp/model.joblib",
    }

    with patch.object(training_cli, "train_model", return_value=mock_result):
        with patch.object(
            training_cli.sys, "argv",
            ["training_cli", "train", "--resource-uid", "res-1",
             "--model-name", "cpu_model", "--model-version", "1.0.0"],
        ):
            rc = training_cli.main()
    assert rc == 0


# ---------------------------------------------------------------------------
# main - train command ValueError
# ---------------------------------------------------------------------------
def test_cli_train_value_error():
    from forecasting import training_cli

    with patch.object(
        training_cli, "train_model",
        side_effect=ValueError("bad resource"),
    ):
        with patch.object(
            training_cli.sys, "argv",
            ["training_cli", "train", "--resource-uid", "bad",
             "--model-name", "cpu_model", "--model-version", "1.0.0"],
        ):
            rc = training_cli.main()
    assert rc == 1


# ---------------------------------------------------------------------------
# main - promote command success
# ---------------------------------------------------------------------------
def test_cli_promote_success():
    from forecasting import training_cli

    mock_result = {
        "model_name": "cpu_model",
        "model_version": "1.0.0",
        "model_version_id": 42,
        "stage": "champion",
    }

    with patch.object(training_cli, "promote_model", return_value=mock_result):
        with patch.object(
            training_cli.sys, "argv",
            ["training_cli", "promote",
             "--model-name", "cpu_model", "--model-version", "1.0.0"],
        ):
            rc = training_cli.main()
    assert rc == 0


# ---------------------------------------------------------------------------
# main - promote command ValueError
# ---------------------------------------------------------------------------
def test_cli_promote_value_error():
    from forecasting import training_cli

    with patch.object(
        training_cli, "promote_model",
        side_effect=ValueError("not found"),
    ):
        with patch.object(
            training_cli.sys, "argv",
            ["training_cli", "promote",
             "--model-name", "cpu_model", "--model-version", "99.0"],
        ):
            rc = training_cli.main()
    assert rc == 1


# ---------------------------------------------------------------------------
# main - list command empty
# ---------------------------------------------------------------------------
def test_cli_list_empty():
    from forecasting import training_cli

    with patch.object(training_cli, "list_models", return_value=[]):
        with patch.object(
            training_cli.sys, "argv",
            ["training_cli", "list"],
        ):
            rc = training_cli.main()
    assert rc == 0


# ---------------------------------------------------------------------------
# main - list command with models
# ---------------------------------------------------------------------------
def test_cli_list_with_models(capsys):
    from forecasting import training_cli

    models = [
        {
            "model_name": "cpu_model",
            "version": "1.0.0",
            "stage": "champion",
            "algorithm": "random_forest",
            "metrics_summary": {"mae": 0.5},
            "training_rows": 100,
        }
    ]
    with patch.object(training_cli, "list_models", return_value=models):
        with patch.object(
            training_cli.sys, "argv",
            ["training_cli", "list"],
        ):
            rc = training_cli.main()
    assert rc == 0
    captured = capsys.readouterr()
    assert "cpu_model" in captured.out
    assert "champion" in captured.out
