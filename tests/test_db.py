"""Tests para forecasting.db (usa mocks de conexión, sin PostgreSQL real)."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pandas as pd
import pytest

from forecasting.db import (
    DatabaseError,
    apply_migrations,
    connect,
    connection,
    execute_script,
    initialize_local_database,
    query,
    read_frame,
    table_row_counts,
    upsert,
)


# ---------------------------------------------------------------------------
# connect
# ---------------------------------------------------------------------------
def test_connect_empty_dsn_raises():
    with pytest.raises(DatabaseError, match="empty DSN"):
        connect("")


def test_connect_raises_database_error_on_failure(monkeypatch):
    import psycopg

    def boom(*args, **kwargs):
        raise psycopg.Error("connection failed")

    monkeypatch.setattr("forecasting.db.psycopg.connect", boom)
    with pytest.raises(DatabaseError, match="cannot connect"):
        connect("postgresql://user:pass@host:5432/db")


# ---------------------------------------------------------------------------
# query
# ---------------------------------------------------------------------------
def test_query_returns_dicts():
    conn = MagicMock()
    cur = MagicMock()
    conn.cursor.return_value.__enter__.return_value = cur
    cur.description = [SimpleNamespace(name="id"), SimpleNamespace(name="name")]
    cur.fetchall.return_value = [(1, "a"), (2, "b")]

    result = query(conn, "select id, name from t")
    assert result == [{"id": 1, "name": "a"}, {"id": 2, "name": "b"}]


def test_query_no_description_returns_empty():
    conn = MagicMock()
    cur = MagicMock()
    conn.cursor.return_value.__enter__.return_value = cur
    cur.description = None

    result = query(conn, "insert into t values (1)")
    assert result == []


# ---------------------------------------------------------------------------
# read_frame
# ---------------------------------------------------------------------------
def test_read_frame_returns_dataframe():
    conn = MagicMock()
    cur = MagicMock()
    conn.cursor.return_value.__enter__.return_value = cur
    cur.description = [SimpleNamespace(name="id"), SimpleNamespace(name="name")]
    cur.fetchall.return_value = [(1, "a"), (2, "b")]

    df = read_frame(conn, "select id, name from t")
    assert isinstance(df, pd.DataFrame)
    assert len(df) == 2
    assert list(df.columns) == ["id", "name"]


def test_read_frame_empty_returns_dataframe_with_columns():
    conn = MagicMock()
    cur = MagicMock()
    conn.cursor.return_value.__enter__.return_value = cur
    cur.description = [SimpleNamespace(name="id")]
    cur.fetchall.return_value = []

    df = read_frame(conn, "select id from t where 1=0")
    assert isinstance(df, pd.DataFrame)
    assert len(df) == 0
    assert list(df.columns) == ["id"]


# ---------------------------------------------------------------------------
# execute_script
# ---------------------------------------------------------------------------
def test_execute_script_missing_file_raises(tmp_path):
    conn = MagicMock()
    missing = tmp_path / "no_such.sql"
    with pytest.raises(DatabaseError, match="SQL script not found"):
        execute_script(conn, missing)


def test_execute_script_executes_text(tmp_path):
    conn = MagicMock()
    cur = MagicMock()
    conn.cursor.return_value.__enter__.return_value = cur
    sql_file = tmp_path / "test.sql"
    sql_file.write_text("select 1;")

    execute_script(conn, sql_file)
    cur.execute.assert_called_once_with("select 1;")


# ---------------------------------------------------------------------------
# upsert
# ---------------------------------------------------------------------------
def test_upsert_returns_total_written():
    conn = MagicMock()
    cur = MagicMock()
    conn.cursor.return_value.__enter__.return_value = cur

    rows = [(1, "a"), (2, "b"), (3, "c"), (4, "d"), (5, "e")]
    total = upsert(conn, "insert into t values (%s, %s)", rows, page_size=2)
    assert total == 5
    # con page_size=2 se llaman 3 batches: 2, 2, 1
    assert cur.executemany.call_count == 3


def test_upsert_empty_returns_zero():
    conn = MagicMock()
    total = upsert(conn, "insert into t values (%s, %s)", [])
    assert total == 0


# ---------------------------------------------------------------------------
# apply_migrations
# ---------------------------------------------------------------------------
def test_apply_migrations_returns_applied_list(tmp_path):
    conn = MagicMock()
    cur = MagicMock()
    conn.cursor.return_value.__enter__.return_value = cur

    script = tmp_path / "create_forecasting_schema.sql"
    script.write_text("create table if not exists t (id int);")

    # Monkeypatch FORECASTING_MIGRATION para usar nuestro archivo temporal
    import forecasting.db as db_mod

    original = db_mod.FORECASTING_MIGRATION
    db_mod.FORECASTING_MIGRATION = script
    try:
        result = apply_migrations(conn)
    finally:
        db_mod.FORECASTING_MIGRATION = original

    assert result == ["create_forecasting_schema.sql"]
    cur.execute.assert_called_once_with("create table if not exists t (id int);")


# ---------------------------------------------------------------------------
# initialize_local_database
# ---------------------------------------------------------------------------
def test_initialize_local_database_baseline_exists(monkeypatch):
    conn = MagicMock()
    cur = MagicMock()
    conn.cursor.return_value.__enter__.return_value = cur

    # read_frame devuelve df no vacío -> baseline ya existe
    import forecasting.db as db_mod

    orig_read_frame = db_mod.read_frame
    orig_execute_script = db_mod.execute_script
    orig_apply = db_mod.apply_migrations

    def fake_read_frame(conn, *args, **kwargs):
        return pd.DataFrame({"ok": [1]})

    def fake_execute_script(*args, **kwargs):
        raise AssertionError("execute_script should not be called")

    def fake_apply(conn):
        return ["migration_1.sql"]

    monkeypatch.setattr(db_mod, "read_frame", fake_read_frame)
    monkeypatch.setattr(db_mod, "execute_script", fake_execute_script)
    monkeypatch.setattr(db_mod, "apply_migrations", fake_apply)

    result = initialize_local_database(conn)
    assert result["baseline_applied"] is False
    assert result["migrations"] == ["migration_1.sql"]


# ---------------------------------------------------------------------------
# table_row_counts
# ---------------------------------------------------------------------------
def test_table_row_counts_empty():
    conn = MagicMock()
    cur = MagicMock()
    conn.cursor.return_value.__enter__.return_value = cur
    cur.description = [SimpleNamespace(name="table_schema"), SimpleNamespace(name="table_name")]
    cur.fetchall.return_value = []

    result = table_row_counts(conn)
    assert len(result) == 0
    assert list(result.columns) == ["table_schema", "table_name", "row_count"]


def test_table_row_counts_with_tables(monkeypatch):
    import forecasting.db as db_mod
    from psycopg import sql as pgsql

    conn = MagicMock()
    cur = MagicMock()
    conn.cursor.return_value.__enter__.return_value = cur

    # Primera consulta: lista de tablas
    cur.description = [
        SimpleNamespace(name="table_schema"),
        SimpleNamespace(name="table_name"),
    ]
    cur.fetchall.return_value = [("catalog", "metric_catalog")]

    # Monkeypatch pgsql.Identifier.as_string para evitar necesidad de conexión real
    monkeypatch.setattr(
        pgsql.Identifier,
        "as_string",
        lambda self, context=None: "catalog.metric_catalog",
    )

    orig_query = db_mod.query

    def fake_query(c, statement, params=None):
        if "count(*)" in statement:
            return [{"n": 42}]
        return orig_query(c, statement, params)

    monkeypatch.setattr(db_mod, "query", fake_query)

    result = table_row_counts(conn)
    assert len(result) == 1
    assert result.iloc[0]["table_schema"] == "catalog"
    assert result.iloc[0]["table_name"] == "metric_catalog"
    assert result.iloc[0]["row_count"] == 42
