"""Tests para forecasting.config (módulo puro, sin dependencias externas)."""

import os
import tempfile
from pathlib import Path

import pytest

from forecasting.config import DEFAULTS, Settings, load_env_file, load_settings, redact_dsn


# ---------------------------------------------------------------------------
# redact_dsn
# ---------------------------------------------------------------------------
def test_redact_dsn_hides_password():
    dsn = "postgresql://user:secret@host:5432/db"
    assert redact_dsn(dsn) == "postgresql://user:***@host:5432/db"


def test_redact_dsn_no_password_returns_unchanged():
    dsn = "postgresql://user@host:5432/db"
    assert redact_dsn(dsn) == dsn


def test_redact_dsn_empty_returns_empty():
    assert redact_dsn("") == ""


# ---------------------------------------------------------------------------
# load_env_file
# ---------------------------------------------------------------------------
def test_load_env_file_parses_key_value(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("FOO=bar\nBAZ=qux\n")
    values = load_env_file(env_file)
    assert values == {"FOO": "bar", "BAZ": "qux"}


def test_load_env_file_ignores_comments_and_blanks(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("# comentario\n\nFOO=bar\n   \n")
    values = load_env_file(env_file)
    assert values == {"FOO": "bar"}


def test_load_env_file_strips_quotes(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text('FOO="bar"\nBAZ=\'qux\'\n')
    values = load_env_file(env_file)
    assert values == {"FOO": "bar", "BAZ": "qux"}


def test_load_env_file_nonexistent_returns_empty(tmp_path):
    missing = tmp_path / "no_such_file.env"
    assert load_env_file(missing) == {}


def test_load_env_file_does_not_override_env(monkeypatch, tmp_path):
    monkeypatch.setenv("EXISTING_VAR", "from_env")
    env_file = tmp_path / ".env"
    env_file.write_text("EXISTING_VAR=from_file\n")
    values = load_env_file(env_file)
    assert values == {}  # no sobrescribe variables ya en el entorno


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------
def test_settings_defaults():
    s = Settings()
    assert s.experiment_uid == ""
    assert s.random_seed == 42
    assert s.resource_name == "cco-lab-sql-database"
    assert s.target == "target_cpu_avg_next1h"
    assert s.postgres_port == 55432


def test_settings_with_overrides():
    s = Settings(random_seed=7, target="target_storage_next1h")
    s2 = s.with_overrides(random_seed=99, resource_uid="abc-123")
    assert s2.random_seed == 99
    assert s2.resource_uid == "abc-123"
    assert s2.target == "target_storage_next1h"  # no se sobrescribió


def test_settings_artifacts_path_property():
    s = Settings(artifacts_dir="/tmp/artifacts")
    assert s.artifacts_path == Path("/tmp/artifacts")


# ---------------------------------------------------------------------------
# load_settings
# ---------------------------------------------------------------------------
def test_load_settings_defaults_no_file():
    s = load_settings(use_env=False)
    assert s.random_seed == 42
    assert s.target == "target_cpu_avg_next1h"
    assert s.split == dict(DEFAULTS["split"])


def test_load_settings_from_yaml(tmp_path):
    yaml_file = tmp_path / "config.yaml"
    yaml_file.write_text(
        "random_seed: 123\ntarget: target_storage_next1h\nsplit: {train: 0.6, validation: 0.2, test: 0.2}\n"
    )
    s = load_settings(config_path=yaml_file, use_env=False)
    assert s.random_seed == 123
    assert s.target == "target_storage_next1h"
    assert s.split["train"] == 0.6


def test_load_settings_overrides():
    s = load_settings(use_env=False, random_seed=5, target="custom_target")
    assert s.random_seed == 5
    assert s.target == "custom_target"


def test_deafults_have_required_keys():
    for key in ("experiment_uid", "target", "period_type", "random_seed"):
        assert key in DEFAULTS
