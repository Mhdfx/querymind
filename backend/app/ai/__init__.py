"""QueryMind AI engine (stateless). Public API — CONTRACT §4.

    answer_question(ctx)          -> AskResult
    stream_answer(ctx)            -> async iterator of {"type": "stage", ...} then {"type": "result", "result": AskResult}
    extract_schema(ds)            -> SchemaInfo
    generate_dictionary(ds, schema, llm) -> dict[str, TableDoc]
    run_readonly(ds, sql, policy) -> QueryResult   (guard + execute + mask)
    check_connection(ds)          -> (ok, message)
"""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

from .contracts import (
    AskContext,
    AskResult,
    DataSourceInfo,
    LLMSettings,
    QueryResult,
    SchemaInfo,
    SecurityPolicy,
    TableDoc,
)
from .dictionary import generate_dictionary
from .executor import execute_readonly
from .graph import run_pipeline
from .guard import guard_sql
from .masking import apply_masking
from .schema import check_connection, extract_schema

__all__ = [
    "answer_question",
    "check_connection",
    "extract_schema",
    "generate_dictionary",
    "run_readonly",
    "stream_answer",
]


async def answer_question(ctx: AskContext) -> AskResult:
    return await run_pipeline(ctx)


async def stream_answer(ctx: AskContext) -> AsyncIterator[dict]:
    queue: asyncio.Queue = asyncio.Queue()
    task = asyncio.create_task(run_pipeline(ctx, emit=queue.put_nowait))
    while True:
        getter = asyncio.create_task(queue.get())
        done, _ = await asyncio.wait({getter, task}, return_when=asyncio.FIRST_COMPLETED)
        if getter in done:
            yield getter.result()
            continue
        getter.cancel()
        break
    while not queue.empty():
        yield queue.get_nowait()
    result = await task
    yield {"type": "result", "result": result}


def run_readonly(ds: DataSourceInfo, sql: str, policy: SecurityPolicy) -> QueryResult:
    """Guard + read-only execution + masking (widget refresh, exports, analyst corrections).
    Raises GuardError when the SQL is rejected, QueryExecutionError on database errors."""
    schema = extract_schema(ds)
    g = guard_sql(sql, ds.dialect, policy, schema)
    cols, rows, truncated = execute_readonly(ds, g.sql, policy, g.limit)
    cols, rows, masked = apply_masking(cols, rows, g.expression, policy, g.tables, schema)
    return QueryResult(columns=cols, rows=rows, row_count=len(rows), truncated=truncated, masked_columns=masked,
                       sql=g.sql)


# re-exported for type hints of callers
_ = (LLMSettings, SchemaInfo, TableDoc)
