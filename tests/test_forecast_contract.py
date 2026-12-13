from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pandas as pd
import pytest

from forecasting.serving.engine import InferenceEngine, InferenceError
from forecasting.serving.server import ForecastServicer


def test_cutoff_and_interval_match_persisted_prediction():
    times = pd.date_range("2026-10-01", periods=10, freq="h", tz="UTC")
    reader = Mock()
    reader.fetch_hourly_features.return_value = pd.DataFrame(
        {"period_start_utc": times, "cpu_avg": range(10), "workload_intensity": 3.0}
    )
    artifact = SimpleNamespace(
        model_name="test", model_version="1.0.0", target="target_cpu_avg_next1h",
        feature_list=["cpu_avg"], predict=lambda x: x["cpu_avg"],
        interval_config={"lower_offset": -2, "upper_offset": 3, "formal_guarantee_level": .9},
    )
    registry, writer = Mock(), Mock()
    registry.get.return_value = artifact
    writer.persist_forecast.return_value = uuid4()
    engine = InferenceEngine(registry, reader, writer, 120, 60)
    args = (str(uuid4()), artifact.target, 60, "test", times[7].isoformat())
    payload = engine.predict(*args, now=times[9].to_pydatetime())
    response = ForecastServicer._build_response(payload)
    stored = writer.persist_forecast.call_args.kwargs
    assert response.forecast_uid == str(writer.persist_forecast.return_value)
    assert stored["period_start_utc"] == times[8] == payload["period_start_utc"]
    assert response.value.value == stored["y_pred"] == 7
    assert response.interval.lower == stored["y_lower"] == 5
    assert response.interval.upper == stored["y_upper"] == 10
    assert stored["alpha"] == pytest.approx(.1)

    writer.persist_forecast.side_effect = RuntimeError("offline")
    with pytest.raises(InferenceError, match="persistence"):
        engine.predict(*args, now=times[9].to_pydatetime())
