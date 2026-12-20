"""Tests para forecasting.features (módulo puro, sin dependencias externas)."""

import numpy as np
import pandas as pd
import pytest

from forecasting.features import (
    CALENDAR_FEATURES,
    DEFAULT_LAGS,
    DEFAULT_ROLLINGS,
    FeatureSpec,
    add_derived_features,
    build_modeling_frame,
    dataset_hash,
    feature_columns,
    feature_definition_hash,
    file_hash,
    intensity_band,
    impute_optional,
    peak_band,
)


# ---------------------------------------------------------------------------
# intensity_band
# ---------------------------------------------------------------------------
def test_intensity_band_buckets():
    s = pd.Series([0.0, 50.0, 100.0, 250.0, 500.0, 1000.0, 1500.0, np.nan])
    result = intensity_band(s)
    expected = [
        "lt_100",
        "lt_100",
        "lt_250",
        "lt_500",
        "lt_1000",
        "gte_1000",
        "gte_1000",
        "unknown",
    ]
    assert result.tolist() == expected


def test_intensity_band_custom_edges():
    s = pd.Series([5.0, 15.0, 25.0])
    result = intensity_band(s, edges=(0, 10, 20))
    assert result.tolist() == ["lt_10", "lt_20", "gte_20"]


# ---------------------------------------------------------------------------
# peak_band
# ---------------------------------------------------------------------------
def test_peak_band():
    hours = pd.Series([8, 9, 12, 17, 18, 23])
    result = peak_band(hours)
    assert result.tolist() == ["non_peak", "peak", "peak", "peak", "non_peak", "non_peak"]


# ---------------------------------------------------------------------------
# FeatureSpec
# ---------------------------------------------------------------------------
def test_feature_spec_defaults():
    spec = FeatureSpec()
    assert "cpu_avg" in spec.required
    assert "workload_intensity" in spec.required
    assert spec.lags == DEFAULT_LAGS
    assert spec.rollings == DEFAULT_ROLLINGS


def test_feature_spec_derived_names():
    spec = FeatureSpec(lags={"cpu_avg": (1, 2)}, rollings={"cpu_avg": (3,)})
    names = spec.derived_names()
    assert "cpu_avg_lag_1h" in names
    assert "cpu_avg_lag_2h" in names
    assert "cpu_avg_rolling_3h" in names
    assert "hour_sin" in names


def test_feature_spec_from_mapping():
    data = {"required": ["cpu_avg"], "lags": {"cpu_avg": (1,)}, "calendar": ["hour_sin"]}
    spec = FeatureSpec.from_mapping(data)
    assert spec.required == ("cpu_avg",)
    assert spec.lags == {"cpu_avg": (1,)}
    assert spec.calendar == ("hour_sin",)


# ---------------------------------------------------------------------------
# add_derived_features
# ---------------------------------------------------------------------------
def test_add_derived_features_lags_and_rollings():
    frame = pd.DataFrame(
        {
            "period_start_utc": pd.date_range("2026-01-01", periods=5, freq="h", tz="UTC"),
            "cpu_avg": [10.0, 20.0, 30.0, 40.0, 50.0],
            "workload_intensity": [1.0, 2.0, 3.0, 4.0, 5.0],
        }
    )
    out = add_derived_features(frame)
    assert "cpu_avg_lag_1h" in out.columns
    assert "cpu_avg_lag_2h" in out.columns
    assert "cpu_avg_lag_3h" in out.columns
    assert "cpu_avg_rolling_3h" in out.columns
    assert "cpu_avg_rolling_6h" in out.columns
    assert "hour_sin" in out.columns
    assert "hour_cos" in out.columns
    assert "day_of_week" in out.columns
    assert "is_peak_hour" in out.columns


def test_add_derived_features_missing_base_skipped():
    frame = pd.DataFrame(
        {
            "period_start_utc": pd.date_range("2026-01-01", periods=3, freq="h", tz="UTC"),
            "cpu_avg": [1.0, 2.0, 3.0],
        }
    )
    out = add_derived_features(frame)
    # workload_intensity no existe, no debe crear lags de workload_intensity
    assert "workload_intensity_lag_1h" not in out.columns


# ---------------------------------------------------------------------------
# build_modeling_frame
# ---------------------------------------------------------------------------
def test_build_modeling_frame_drops_null_required():
    frame = pd.DataFrame(
        {
            "period_start_utc": pd.date_range("2026-01-01", periods=4, freq="h", tz="UTC"),
            "cpu_avg": [1.0, None, 3.0, 4.0],
            "workload_intensity": [1.0, 2.0, 3.0, 4.0],
        }
    )
    out = build_modeling_frame(frame, target="target")
    # La fila con cpu_avg=None se descarta
    assert len(out) == 3


def test_build_modeling_frame_adds_bands():
    frame = pd.DataFrame(
        {
            "period_start_utc": pd.date_range("2026-01-01", periods=3, freq="h", tz="UTC"),
            "cpu_avg": [1.0, 2.0, 3.0],
            "workload_intensity": [10.0, 200.0, 600.0],
        }
    )
    out = build_modeling_frame(frame, target="target")
    assert "intensity_band" in out.columns
    assert "peak_band" in out.columns


def test_build_modeling_frame_missing_flags():
    frame = pd.DataFrame(
        {
            "period_start_utc": pd.date_range("2026-01-01", periods=2, freq="h", tz="UTC"),
            "cpu_avg": [1.0, 2.0],
            "workload_intensity": [1.0, 2.0],
            "cpu_max": [None, 10.0],
        }
    )
    out = build_modeling_frame(frame, target="target")
    assert "feature_missing_cpu_max" in out.columns


# ---------------------------------------------------------------------------
# feature_columns
# ---------------------------------------------------------------------------
def test_feature_columns():
    frame = pd.DataFrame(
        {
            "cpu_avg": [1.0, 2.0],
            "workload_intensity": [1.0, 2.0],
            "cpu_avg_lag_1h": [0.0, 1.0],
            "feature_missing_cpu_max": [0, 1],
        }
    )
    cols = feature_columns(frame)
    assert "cpu_avg" in cols
    assert "workload_intensity" in cols
    assert "cpu_avg_lag_1h" in cols
    assert "feature_missing_cpu_max" in cols


# ---------------------------------------------------------------------------
# impute_optional
# ---------------------------------------------------------------------------
def test_impute_optional_fills_with_train_median():
    train = pd.DataFrame({"cpu_max": [1.0, 3.0, 5.0]})
    target = pd.DataFrame({"cpu_max": [None, 2.0, None]})
    out, report = impute_optional(train, target, ["cpu_max"])
    # mediana de train es 3.0
    assert out["cpu_max"].tolist() == [3.0, 2.0, 3.0]
    assert report["imputed"]["cpu_max"]["rows_imputed"] == 2


def test_impute_optional_column_not_in_target_skipped():
    train = pd.DataFrame({"cpu_max": [1.0, 2.0]})
    target = pd.DataFrame({"cpu_avg": [1.0, 2.0]})
    out, report = impute_optional(train, target, ["cpu_max"])
    assert report["imputed"] == {}


# ---------------------------------------------------------------------------
# feature_definition_hash / dataset_hash / file_hash
# ---------------------------------------------------------------------------
def test_feature_definition_hash_is_deterministic():
    h1 = feature_definition_hash(["cpu_avg"])
    h2 = feature_definition_hash(["cpu_avg"])
    assert h1 == h2
    assert len(h1) == 64  # SHA-256 hex


def test_feature_definition_hash_changes_with_columns():
    h1 = feature_definition_hash(["cpu_avg"])
    h2 = feature_definition_hash(["cpu_avg", "workload_intensity"])
    assert h1 != h2


def test_dataset_hash_is_deterministic():
    frame = pd.DataFrame({"a": [1, 2, 3], "b": [4.0, 5.0, 6.0]})
    h1 = dataset_hash(frame)
    h2 = dataset_hash(frame)
    assert h1 == h2


def test_file_hash(tmp_path):
    p = tmp_path / "test.txt"
    p.write_text("hello world")
    h = file_hash(str(p))
    assert len(h) == 64
    # Mismo archivo, mismo hash
    assert file_hash(str(p)) == h
