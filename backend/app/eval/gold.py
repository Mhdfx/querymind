"""Read-only execution of reference (gold) SQL on the demo SQLite database.

Independent from the AI engine on purpose: the benchmark must be able to score any engine."""

from __future__ import annotations

import re
import sqlite3
import threading
from pathlib import Path
from typing import Any

from app.config import get_settings


class GoldError(RuntimeError):
    pass


def demo_db_path() -> Path:
    return Path(get_settings().demo_database_path).resolve()


def connect_readonly(db_path: Path | str | None = None) -> sqlite3.Connection:
    path = Path(db_path) if db_path else demo_db_path()
    if not path.exists():
        raise GoldError(
            f"Demo database not found: {path}. Build it with `uv run python -m app.demo.generate`."
        )
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, check_same_thread=False)
    conn.execute("PRAGMA query_only = ON")
    return conn


def run_sql(conn: sqlite3.Connection, sql: str) -> tuple[list[str], list[tuple[Any, ...]]]:
    try:
        cur = conn.execute(sql)
    except sqlite3.Error as exc:
        raise GoldError(str(exc)) from exc
    if cur.description is None:
        raise GoldError("statement returns no result set")
    cols = [d[0] for d in cur.description]
    rows = [tuple(r) for r in cur.fetchall()]
    return cols, rows


_TRAILING_LIMIT = re.compile(r"\s+LIMIT\s+(\d+)\s*;?\s*$", re.I)


def split_trailing_limit(sql: str) -> tuple[str, int | None]:
    """``SELECT … LIMIT 5`` → (``SELECT …``, 5). Only a final, outer LIMIT is recognised."""
    m = _TRAILING_LIMIT.search(sql)
    if not m:
        return sql, None
    return sql[: m.start()], int(m.group(1))


class GoldExecutor:
    """Thread-safe cached executor for gold SQL (one read-only connection)."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = Path(db_path) if db_path else demo_db_path()
        self._conn = connect_readonly(self.db_path)
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[list[str], list[tuple[Any, ...]]]] = {}

    def run(self, sql: str) -> tuple[list[str], list[tuple[Any, ...]]]:
        with self._lock:
            if sql not in self._cache:
                self._cache[sql] = run_sql(self._conn, sql)
            return self._cache[sql]

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def __enter__(self) -> GoldExecutor:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
