import json
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, Mock

import pandas as pd
import pytest

from forecasting import importer as imp
from forecasting.config import Settings


def test_import_keeps_resource_boundaries_and_orphan_load(monkeypatch):
    start = datetime(2026, 1, 1, tzinfo=UTC)
    finish = start + timedelta(hours=1)
    bounds = {"min_ts": start, "max_ts": finish}
    run = {"started_at_utc": start, "finished_at_utc": finish, "status": "ok"}
    experiment = dict(run, experiment_uid="experiment", resource_uid="primary")
    collector = dict(
        run,
        source="monitor",
        rows_written=3,
        error_message=None,
        collector_run_uid="c1",
    )
    workload = dict(
        run,
        workload_run_uid="w1",
        concurrency=1,
        operations_total=9,
        errors_total=0,
        workload_class="mixed",
        duration_seconds=3600,
    )
    query = Mock(
        side_effect=[
            [experiment],
            [],
            [],
            [collector],
            [workload],
            [{"resource_id": 8}],
            [],
        ]
    )
    monkeypatch.setattr(imp, "query", query)
    resources = pd.DataFrame(
        [dict(bounds, resource_uid=key) for key in ("primary", "secondary")]
    )
    readings = pd.DataFrame(
        [
            {
                "metric_code": code,
                "observed_at_utc": start,
                "value": 5,
                "interval_seconds": 60,
                "source": "workload_self",
                "quality_status": "usable",
                "quality_warnings": [],
                "source_payload_json": {"value": 5},
            }
            for code in ("cpu_percent", "successful_operations", "unsupported")
        ]
    )
    samples = pd.DataFrame(
        [
            {
                "metric_code": "query_duration_sample_ms",
                "observed_at_utc": start,
                "value": 8,
                "source": "db",
                "source_sample_id": 1,
            }
        ]
    )
    stats = pd.DataFrame(
        [{"timestamp_utc": start, "cpu": 5, "data_io": 2, "log_write": 3, "memory": 4}]
    )
    percentiles = pd.DataFrame(
        [{"period_start_utc": start, "metric_code": "cpu_percent", "n": 2, "value": 8}]
    )
    hourly = pd.DataFrame(
        [
            {
                "timestamp_utc": stamp,
                "metric_code": code,
                "source": "monitor",
                "n": 2,
                "avg_value": value,
                "min_value": value,
                "max_value": value,
                "sum_value": value * 2,
            }
            for stamp, value in ((start, 5), (finish, 9))
            for code in (
                "cpu_percent",
                "storage_used_bytes",
                "successful_operations",
                "failed_operations",
                "offered_operations",
                "deadlock",
            )
        ]
    )
    runs = pd.DataFrame([dict(run, workload_run_id=12, class_code="mixed")])
    cycles = pd.DataFrame(
        [
            {"timestamp_utc": ts, "intensity": 2, "offered": 5}
            for ts in (start, finish + timedelta(minutes=1))
        ]
    )
    empty = pd.DataFrame()
    frames = Mock(
        side_effect=[
            resources,
            readings,
            samples,
            stats,
            percentiles,
            hourly,
            runs,
            cycles,
            runs,
            empty,
            empty,
            empty,
            empty,
            empty,
            pd.DataFrame([bounds]),
        ]
    )
    monkeypatch.setattr(imp, "read_frame", frames)
    conn = MagicMock()
    cursor = conn.cursor.return_value.__enter__.return_value
    cursor.fetchone.side_effect = [(7,), (13,)]
    report = imp.import_real_data(Mock(), conn, Settings(experiment_uid="experiment"))
    assert report.resource_id == 7
    assert report.metric_readings == 2
    assert report.metric_samples == report.db_resource_stats == 1
    assert report.skipped_metric_codes == ["unsupported"]
    assert report.hourly_features == report.workload_cycles == 2
    assert report.extra_resources[0]["resource_id"] == 8
    assert report.extra_resources[0]["metric_readings"] == 0
    assert report.as_dict()["period_end_utc"] == finish.isoformat()
    writes = {
        call.args[0].split()[2]: call.args[1]
        for call in cursor.executemany.call_args_list
    }
    first, second = writes["feat.feature_snapshot"]
    assert first["cpu_avg"] == 5 and first["workload_run_id"] == 12
    assert json.loads(first["coverage_json"])["cpu_percent"] == 2
    assert second["storage_growth_bytes"] == 4
    assert second["workload_class"] == "unknown"
    assert [row[0] for row in cursor.executemany.call_args.args[1]] == [12, 13]


@pytest.mark.parametrize("uid", ["", "missing"])
def test_import_requires_source_experiment(monkeypatch, uid):
    monkeypatch.setattr(imp, "query", Mock(return_value=[]))
    conn = MagicMock()
    with pytest.raises(ValueError, match="experiment"):
        imp.import_real_data(Mock(), conn, Settings(experiment_uid=uid))
    conn.cursor.assert_not_called()
