"""Read-only executor: even raw writes through the executor's own connection must fail."""
from __future__ import annotations

import sqlite3
import time

import pytest

from app.ai import check_connection, run_readonly
from app.ai.contracts import DataSourceInfo, GuardError, SecurityPolicy
from app.ai.executor import (
    QueryExecutionError,
    QueryTimeoutError,
    connect_sqlite_readonly,
    execute_readonly,
    readonly_connection,
    sqlite_path,
)

WRITES = [
    "DELETE FROM ventes",
    "UPDATE produits SET prix_unitaire_ht = 0",
    "INSERT INTO regions VALUES (999, 'x')",
    "DROP TABLE ventes",
    "CREATE TABLE evil (x INT)",
    "ALTER TABLE ventes ADD COLUMN x INT",
    "PRAGMA query_only = OFF",
    "ATTACH DATABASE ':memory:' AS evil",
]


def _count(path) -> int:
    conn = sqlite3.connect(path)
    try:
        return conn.execute("SELECT COUNT(*) FROM ventes").fetchone()[0]
    finally:
        conn.close()


@pytest.mark.parametrize("sql", WRITES)
def test_raw_write_on_executor_connection_fails(ds, sql) -> None:
    path = sqlite_path(ds)
    before = _count(path)
    with readonly_connection(ds, SecurityPolicy(role="admin")) as conn:
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute(sql)
            conn.commit()
    assert _count(path) == before


@pytest.mark.parametrize("sql", ["DELETE FROM ventes", "INSERT INTO regions VALUES (998, 'y')", "DROP TABLE ventes"])
def test_write_fails_even_without_authorizer(ds, sql) -> None:
    """Second layer: the connection itself is opened with mode=ro + query_only."""
    path = sqlite_path(ds)
    before = _count(path)
    conn = connect_sqlite_readonly(path, authorizer=False)
    try:
        with pytest.raises(sqlite3.OperationalError):
            conn.execute(sql)
            conn.commit()
    finally:
        conn.close()
    assert _count(path) == before


def test_execute_readonly_rejects_unguarded_write(ds) -> None:
    with pytest.raises(QueryExecutionError):
        execute_readonly(ds, "DELETE FROM ventes", SecurityPolicy(role="admin"))


def test_authorizer_blocks_hidden_column_and_catalog(ds, metier_policy) -> None:
    with pytest.raises(QueryExecutionError):
        execute_readonly(ds, "SELECT salaire_mensuel FROM commerciaux", metier_policy)
    with pytest.raises(QueryExecutionError):
        execute_readonly(ds, "SELECT name FROM sqlite_master", SecurityPolicy(role="admin"))


def test_truncation_detected(ds) -> None:
    pol = SecurityPolicy(role="admin", max_rows=5)
    cols, rows, truncated = execute_readonly(ds, "SELECT id FROM ventes LIMIT 6", pol, limit=6)
    assert len(rows) == 5 and truncated
    cols, rows, truncated = execute_readonly(ds, "SELECT id FROM villes LIMIT 6", pol, limit=6)
    assert len(rows) == 4 and not truncated
    assert cols[0].type == "number"


def test_timeout_via_progress_handler(ds) -> None:
    pol = SecurityPolicy(role="admin", timeout_s=0.2)
    slow = ("WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c WHERE x < 100000000) "
            "SELECT COUNT(*) FROM c")
    t0 = time.monotonic()
    with pytest.raises(QueryTimeoutError):
        execute_readonly(ds, slow, pol)
    assert time.monotonic() - t0 < 5


def test_run_readonly_guard_execute_mask(ds, metier_policy) -> None:
    res = run_readonly(ds, "SELECT nom, telephone, email FROM clients ORDER BY id", metier_policy)
    assert res.row_count == 4
    assert set(res.masked_columns) == {"telephone", "email"}
    assert all("***" in r[1] or "*" in r[1] for r in res.rows)
    assert res.rows[0][0] == "Karim Alaoui"
    assert res.sql.endswith("LIMIT 1001")
    with pytest.raises(GuardError):
        run_readonly(ds, "DELETE FROM ventes", metier_policy)


def test_check_connection(ds, tmp_path) -> None:
    ok, msg = check_connection(ds)
    assert ok and "lecture seule" in msg
    bad = DataSourceInfo(id=5, name="x", dialect="sqlite", url="sqlite:///" + (tmp_path / "missing.sqlite").as_posix())
    ok, msg = check_connection(bad)
    assert not ok


def test_missing_file_is_not_created(tmp_path) -> None:
    p = tmp_path / "nope.sqlite"
    with pytest.raises(QueryExecutionError):
        connect_sqlite_readonly(p)
    assert not p.exists()
