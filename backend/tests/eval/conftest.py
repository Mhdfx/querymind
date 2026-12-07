"""Fixtures for the benchmark tests: a fresh demo DB (deterministic, same data as the real file)
and a fake AI engine that answers from the gold SQL. No network, no LLM."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.ai.contracts import AskContext, AskResult, ResultColumn
from app.demo.generate import build_demo_db
from app.eval.dataset import load_questions


@pytest.fixture(scope="session")
def demo_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("eval_demo") / "demo_distribution.sqlite"
    build_demo_db(path)
    return path


@pytest.fixture(scope="session")
def questions():
    return load_questions()


class FakeEngine:
    """Answers with the gold SQL of the question, with scripted deviations:

    wrong: ids answered with a wrong result; errors: ids answered with status=error after 3 attempts;
    corrected: ids answered correctly but after 2 attempts; columns_extra: ids answered with an
    extra column (strict EX fails, relaxed EX passes)."""

    def __init__(
        self,
        db: Path,
        questions,
        *,
        wrong=(),
        errors=(),
        corrected=(),
        columns_extra=(),
        tokens=(1000, 200),
        model="claude-opus-5-5",
        provider="anthropic",
    ):
        self.db = db
        self.by_question = {q.question: q for q in questions}
        self.wrong, self.errors, self.corrected = set(wrong), set(errors), set(corrected)
        self.columns_extra = set(columns_extra)
        self.tokens, self.model, self.provider = tokens, model, provider
        self.contexts: list[AskContext] = []

    def _rows(self, sql: str):
        con = sqlite3.connect(f"file:{self.db.as_posix()}?mode=ro", uri=True)
        try:
            cur = con.execute(sql)
            cols = [d[0] for d in cur.description]
            return cols, [list(r) for r in cur.fetchall()]
        finally:
            con.close()

    async def __call__(self, ctx: AskContext) -> AskResult:
        self.contexts.append(ctx)
        q = self.by_question[ctx.question]
        base = dict(
            question=ctx.question,
            language=q.lang,
            provider=self.provider,
            model=self.model,
            tokens={"input": self.tokens[0], "output": self.tokens[1]},
            latency_ms=1000 + 100 * len(self.contexts),
        )
        if q.id in self.errors:
            return AskResult(
                status="error", sql="SELECT nope FROM nowhere", attempts=3, error="no such table", **base
            )
        sql = q.gold_sql
        if q.id in self.wrong:
            sql = "SELECT 'wrong' AS x"
        if q.id in self.columns_extra:
            sql = f"SELECT t.*, 42 AS extra FROM ({q.gold_sql}) t"
        cols, rows = self._rows(sql)
        return AskResult(
            status="ok",
            sql=sql,
            columns=[ResultColumn(name=c, type="text") for c in cols],
            rows=rows,
            row_count=len(rows),
            attempts=2 if q.id in self.corrected else 1,
            **base,
        )
