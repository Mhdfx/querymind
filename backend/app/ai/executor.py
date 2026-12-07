"""Read-only query execution (CONTRACT §4 security layers).

- sqlite: `file:…?mode=ro` URI + `PRAGMA query_only=ON` + an authorizer that only allows SELECT/READ/
  FUNCTION (denies writes, PRAGMA, ATTACH, system catalogs, hidden columns, dangerous functions) +
  progress-handler timeout.
- postgres: `default_transaction_read_only=on` + `statement_timeout` session options, rolled back.
- mysql: `SET SESSION TRANSACTION READ ONLY` + `max_execution_time` + `START TRANSACTION READ ONLY`.
Rows are fetched up to `limit` (guard injects max_rows+1) so truncation can be reported."""
from __future__ import annotations

import datetime as _dt
import decimal
import re
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine, make_url

from ..config import BACKEND_DIR
from .contracts import DataSourceInfo, ResultColumn, SecurityPolicy
from .guard import DANGEROUS_FUNCTIONS, DANGEROUS_PREFIXES


class QueryExecutionError(Exception):
    """Database error while executing a (guarded) query. Message is safe to show / feed to corrector."""


class QueryTimeoutError(QueryExecutionError):
    pass


# ---------------------------------------------------------------- sqlite
def sqlite_path(ds: DataSourceInfo | str) -> Path:
    url = ds.url if isinstance(ds, DataSourceInfo) else ds
    u = make_url(url)
    db = u.database or ""
    if not db or db == ":memory:" or db.startswith("file::memory"):
        raise QueryExecutionError("Base SQLite en mémoire non supportée pour une source de données.")
    if db.startswith("file:"):
        db = db[5:].split("?", 1)[0]
    p = Path(db)
    if not p.is_absolute():
        cand = Path.cwd() / p
        p = cand if cand.exists() else (BACKEND_DIR / p)
    return p.resolve()


SQLITE_MAX_VALUE_LENGTH = 5_000_000  # bytes; largest string/blob a query may produce

_ALLOWED_SQLITE_ACTIONS = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION,
                           getattr(sqlite3, "SQLITE_RECURSIVE", 33)}


def _make_authorizer(policy: SecurityPolicy | None):
    hidden = {t.lower(): {c.lower() for c in cols} for t, cols in (policy.hidden_columns if policy else {}).items()}
    allowed_tables = ({t.lower() for t in policy.allowed_tables}
                      if policy is not None and policy.allowed_tables is not None else None)

    def authorizer(action: int, arg1: str | None, arg2: str | None, dbname: str | None, source: str | None) -> int:
        if action not in _ALLOWED_SQLITE_ACTIONS:
            return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_READ:
            table = (arg1 or "").lower()
            col = (arg2 or "").lower()
            if table.startswith("sqlite_"):
                return sqlite3.SQLITE_DENY
            if dbname not in (None, "main"):
                return sqlite3.SQLITE_DENY
            if col in hidden.get(table, set()):
                return sqlite3.SQLITE_DENY
            if allowed_tables is not None and table not in allowed_tables:
                return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_FUNCTION:
            fname = (arg2 or "").lower()
            if fname in DANGEROUS_FUNCTIONS or fname.startswith(DANGEROUS_PREFIXES):
                return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    return authorizer


def connect_sqlite_readonly(
    path: Path | str,
    policy: SecurityPolicy | None = None,
    authorizer: bool = True,
) -> sqlite3.Connection:
    """Open a SQLite database strictly read-only. With `authorizer=True` every statement other than
    a plain SELECT is refused by SQLite itself (defence in depth behind the SQL guard)."""
    p = Path(path)
    if not p.exists():
        raise QueryExecutionError(f"Fichier SQLite introuvable : {p.name}")
    uri = "file:" + p.as_posix().replace("?", "%3f").replace("#", "%23") + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, check_same_thread=False, timeout=5)
    # A single printf()/replace()/group_concat() call cannot be interrupted by the progress handler:
    # cap every string/blob SQLite may build so one call cannot allocate gigabytes (DoS).
    conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, SQLITE_MAX_VALUE_LENGTH)
    conn.execute("PRAGMA query_only = ON")
    try:
        conn.enable_load_extension(False)
    except AttributeError:
        pass
    if authorizer:
        conn.set_authorizer(_make_authorizer(policy))
    return conn


def _sqlite_creator(path: Path):
    return lambda: connect_sqlite_readonly(path, authorizer=False)


# ---------------------------------------------------------------- engines (schema introspection, pg/mysql)
_ENGINES: dict[str, Engine] = {}
_ENGINES_LOCK = threading.Lock()


def _normalize_url(ds: DataSourceInfo) -> str:
    u = make_url(ds.url)
    if ds.dialect == "postgresql" and u.drivername in ("postgresql", "postgres"):
        u = u.set(drivername="postgresql+psycopg")
    if ds.dialect == "mysql" and u.drivername == "mysql":
        u = u.set(drivername="mysql+pymysql")
    return u.render_as_string(hide_password=False)


def readonly_engine(ds: DataSourceInfo, timeout_s: float = 10.0) -> Engine:
    """SQLAlchemy engine whose connections are read-only (used for schema introspection)."""
    key = f"{ds.dialect}|{ds.url}|{timeout_s}"
    with _ENGINES_LOCK:
        eng = _ENGINES.get(key)
        if eng is not None:
            return eng
        if ds.dialect == "sqlite":
            path = sqlite_path(ds)
            eng = create_engine("sqlite://", creator=_sqlite_creator(path))
        elif ds.dialect == "postgresql":
            ms = int(timeout_s * 1000)
            eng = create_engine(
                _normalize_url(ds), pool_pre_ping=True, pool_size=3, max_overflow=2,
                connect_args={"options": f"-c default_transaction_read_only=on -c statement_timeout={ms}",
                              "connect_timeout": 5},
            )
        elif ds.dialect == "mysql":
            ms = int(timeout_s * 1000)
            eng = create_engine(
                _normalize_url(ds), pool_pre_ping=True, pool_size=3, max_overflow=2,
                connect_args={"init_command": "SET SESSION TRANSACTION READ ONLY",
                              "connect_timeout": 5},
            )
        else:
            raise QueryExecutionError(f"Dialecte non supporté : {ds.dialect}")
        _ENGINES[key] = eng
        return eng


def dispose_engines() -> None:
    with _ENGINES_LOCK:
        for eng in _ENGINES.values():
            eng.dispose()
        _ENGINES.clear()


@contextmanager
def readonly_connection(ds: DataSourceInfo, policy: SecurityPolicy | None = None) -> Iterator[Any]:
    """DB-API connection with every read-only layer applied. Always rolled back and closed."""
    timeout_s = policy.timeout_s if policy else 10.0
    if ds.dialect == "sqlite":
        conn = connect_sqlite_readonly(sqlite_path(ds), policy)
        try:
            yield conn
        finally:
            conn.close()
        return
    eng = readonly_engine(ds, timeout_s)
    raw = eng.raw_connection()
    try:
        cur = raw.cursor()
        if ds.dialect == "postgresql":
            cur.execute("SET TRANSACTION READ ONLY")
        else:  # mysql
            cur.execute("SET SESSION TRANSACTION READ ONLY")
            cur.execute(f"SET SESSION max_execution_time = {int(timeout_s * 1000)}")
            cur.execute("START TRANSACTION READ ONLY")
        cur.close()
        yield raw
    finally:
        try:
            raw.rollback()
        finally:
            raw.close()


# ---------------------------------------------------------------- execution
_DATE_RE = re.compile(r"^\d{4}-\d{2}(-\d{2})?([ T]\d{2}:\d{2}(:\d{2}(\.\d+)?)?)?$")


def _convert(v: Any) -> Any:
    if v is None or isinstance(v, (str, int, bool)):
        return v
    if isinstance(v, float):
        if v != v or v in (float("inf"), float("-inf")):
            return None
        return round(v, 2) if abs(v) >= 1 else round(v, 6)
    if isinstance(v, decimal.Decimal):
        return _convert(float(v))
    if isinstance(v, (_dt.datetime, _dt.date, _dt.time)):
        return v.isoformat()
    if isinstance(v, (bytes, bytearray, memoryview)):
        return "<binaire>"
    return str(v)


def infer_column_type(name: str, values: list[Any]) -> str:
    vals = [v for v in values if v is not None]
    if not vals:
        return "text"
    if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vals):
        return "number"
    if all(isinstance(v, str) and _DATE_RE.match(v) for v in vals[:50]):
        return "date"
    return "text"


def execute_readonly(
    ds: DataSourceInfo, sql: str, policy: SecurityPolicy, limit: int | None = None
) -> tuple[list[ResultColumn], list[list[Any]], bool]:
    """Execute an already-guarded SELECT. Returns (columns, rows[:max_rows], truncated)."""
    max_rows = max(1, int(policy.max_rows))
    fetch_n = (limit or (max_rows + 1))
    fetch_n = min(fetch_n, max_rows + 1)
    timeout_s = float(policy.timeout_s or 10.0)
    started = time.monotonic()
    try:
        with readonly_connection(ds, policy) as conn:
            if ds.dialect == "sqlite":
                deadline = started + timeout_s
                conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 2000)
            cur = conn.cursor()
            cur.execute(sql)
            if cur.description is None:
                raise QueryExecutionError("La requête ne renvoie aucun résultat tabulaire.")
            names = [d[0] for d in cur.description]
            raw_rows = cur.fetchmany(fetch_n)
            cur.close()
    except QueryExecutionError:
        raise
    except sqlite3.OperationalError as e:
        if "interrupted" in str(e).lower():
            raise QueryTimeoutError(f"Délai d'exécution dépassé ({timeout_s:g} s).") from e
        raise QueryExecutionError(str(e)) from e
    except sqlite3.DatabaseError as e:
        raise QueryExecutionError(str(e)) from e
    except Exception as e:  # noqa: BLE001 - driver specific errors (psycopg, pymysql)
        msg = str(getattr(e, "orig", e) or e).strip().splitlines()[0] if str(e) else type(e).__name__
        if "timeout" in msg.lower() or "canceling statement" in msg.lower() or "max_execution_time" in msg.lower():
            raise QueryTimeoutError(f"Délai d'exécution dépassé ({timeout_s:g} s).") from e
        raise QueryExecutionError(msg) from e

    truncated = len(raw_rows) > max_rows
    rows = [[_convert(v) for v in r] for r in raw_rows[:max_rows]]
    # de-duplicate column names (frontend keys on them)
    seen: dict[str, int] = {}
    uniq: list[str] = []
    for n in names:
        n = str(n)
        if n in seen:
            seen[n] += 1
            n = f"{n}_{seen[n]}"
        else:
            seen[n] = 1
        uniq.append(n)
    columns = [ResultColumn(name=n, type=infer_column_type(n, [r[i] for r in rows])) for i, n in enumerate(uniq)]
    return columns, rows, truncated
