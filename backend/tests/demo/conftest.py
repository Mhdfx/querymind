"""Shared fixtures for the demo-database tests: one build per test session (≈3 s)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.demo.generate import build_demo_db


@pytest.fixture(scope="session")
def demo_build(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict[str, int]]:
    path = tmp_path_factory.mktemp("demo") / "demo_distribution.sqlite"
    counts = build_demo_db(path)
    return path, counts


@pytest.fixture(scope="session")
def demo_path(demo_build: tuple[Path, dict[str, int]]) -> Path:
    return demo_build[0]


@pytest.fixture()
def con(demo_path: Path):
    connection = sqlite3.connect(f"file:{demo_path.as_posix()}?mode=ro", uri=True)
    try:
        yield connection
    finally:
        connection.close()


def scalar(connection: sqlite3.Connection, sql: str, params: tuple = ()):
    return connection.execute(sql, params).fetchone()[0]
