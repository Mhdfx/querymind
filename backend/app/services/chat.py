"""Chat orchestration: context -> AI engine -> persistence (message, conversation, audit)."""

from __future__ import annotations

import inspect
import logging
import re
import time
from collections.abc import AsyncIterator
from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.ai.contracts import AskContext, AskResult, ChartSpec, QueryResult
from app.db.models import Conversation, DataSource, FewShotExample, Message, User, utcnow
from app.services.ai_bridge import AIUnavailable, get_ai_function
from app.services.audit import log_result
from app.services.context import build_context

log = logging.getLogger("querymind.chat")

DEFAULT_TITLE = "Nouvelle conversation"
TITLE_MAX = 60


def make_title(question: str) -> str:
    text = re.sub(r"\s+", " ", question).strip()
    if len(text) <= TITLE_MAX:
        return text or DEFAULT_TITLE
    cut = text[:TITLE_MAX].rsplit(" ", 1)[0] or text[:TITLE_MAX]
    return cut.rstrip(" ,;:.?!") + "…"


def error_result(ctx: AskContext, message: str, started: float | None = None) -> AskResult:
    return AskResult(
        status="error",
        question=ctx.question,
        error=message,
        latency_ms=int((time.perf_counter() - started) * 1000) if started else 0,
        provider=ctx.llm.provider,
        model=ctx.llm.model,
        demo_mode=ctx.llm.provider == "demo",
    )


def coerce_result(value: Any) -> AskResult:
    if isinstance(value, AskResult):
        return value
    if hasattr(value, "model_dump"):
        value = value.model_dump()
    return AskResult.model_validate(value)


def get_datasource_or_404(db: Session, datasource_id: int) -> DataSource:
    ds = db.get(DataSource, datasource_id)
    if ds is None:
        raise HTTPException(status_code=404, detail="Datasource not found")
    return ds


def get_owned_conversation(db: Session, user: User, conversation_id: int) -> Conversation:
    conv = db.get(Conversation, conversation_id)
    if conv is None or conv.user_id != user.id:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return conv


def prepare(
    db: Session, user: User, question: str, datasource_id: int, conversation_id: int | None, ui_language: str
) -> AskContext:
    question = (question or "").strip()
    if not question:
        raise HTTPException(status_code=422, detail="Question is empty")
    ds = get_datasource_or_404(db, datasource_id)
    conv = get_owned_conversation(db, user, conversation_id) if conversation_id is not None else None
    return build_context(db, user, ds, question, conv, ui_language)


def persist(
    db: Session,
    *,
    user_id: int,
    user_email: str,
    datasource_id: int,
    conversation_id: int | None,
    result: AskResult,
) -> Message:
    now = utcnow()
    conv = db.get(Conversation, conversation_id) if conversation_id is not None else None
    if conv is None:
        conv = Conversation(user_id=user_id, datasource_id=datasource_id, title=make_title(result.question))
        db.add(conv)
        db.flush()
    elif conv.title == DEFAULT_TITLE or not conv.messages:
        conv.title = make_title(result.question)
    conv.updated_at = now
    conv.datasource_id = datasource_id
    msg = Message(conversation_id=conv.id, question=result.question, result=result.model_dump(mode="json"))
    db.add(msg)
    log_result(
        db, user_id=user_id, user_email=user_email, datasource_id=datasource_id, result=result, commit=False
    )
    db.commit()
    db.refresh(msg)
    return msg


async def run_ask(ctx: AskContext) -> AskResult:
    started = time.perf_counter()
    try:
        answer_question = get_ai_function("answer_question")
    except AIUnavailable as exc:
        return error_result(ctx, str(exc), started)
    try:
        raw = answer_question(ctx)
        if inspect.isawaitable(raw):
            raw = await raw
        result = coerce_result(raw)
    except Exception as exc:  # noqa: BLE001
        log.exception("answer_question failed")
        return error_result(ctx, f"Erreur interne du moteur IA : {exc}", started)
    if not result.question:
        result.question = ctx.question
    return result


def _result_from_event(event: dict[str, Any]) -> Any:
    for key in ("result", "message", "answer", "data"):
        if event.get(key) is not None:
            return event[key]
    return {k: v for k, v in event.items() if k != "type"}


async def _aiter(gen: Any) -> AsyncIterator[Any]:
    if hasattr(gen, "__aiter__"):
        async for item in gen:
            yield item
    else:  # tolerate a sync generator
        for item in gen:
            yield item


async def stream_events(ctx: AskContext) -> AsyncIterator[tuple[str, Any]]:
    """Normalizes app.ai.stream_answer into ('stage', event)… then exactly one
    ('result', AskResult) — or ('error', AskResult) when the engine itself failed."""
    started = time.perf_counter()
    try:
        stream_answer = get_ai_function("stream_answer")
    except AIUnavailable as exc:
        yield "error", error_result(ctx, str(exc), started)
        return
    result: AskResult | None = None
    error: str | None = None
    try:
        gen = stream_answer(ctx)
        if inspect.isawaitable(gen):
            gen = await gen
        async for event in _aiter(gen):
            if isinstance(event, AskResult):
                result = event
                continue
            if not isinstance(event, dict):
                continue
            etype = event.get("type")
            if etype == "result":
                result = coerce_result(_result_from_event(event))
            elif etype == "error":
                error = str(event.get("error") or "Erreur inconnue")
            else:
                yield "stage", event
    except Exception as exc:  # noqa: BLE001
        log.exception("stream_answer failed")
        error = f"Erreur interne du moteur IA : {exc}"
    if result is None:
        yield "error", error_result(ctx, error or "Le moteur IA n'a renvoyé aucun résultat", started)
        return
    if not result.question:
        result.question = ctx.question
    yield "result", result


def _reanalyze(question: str, qr: QueryResult, dialect: str, language: str) -> dict[str, Any]:
    """Recompute everything derived from the SQL/result (chart, explanation, summary, insights,
    follow-ups) so a corrected answer never shows text that describes the previous query."""
    lang = "en" if language == "en" else "fr"
    try:
        from app.ai.analyst import explain_sql, follow_ups, insights, summarize
        from app.ai.charts import choose_chart
        from app.ai.text import years_of

        chart = choose_chart(qr.columns, qr.rows, question)
        return {
            "chart": chart,
            "sql_explanation": explain_sql(qr.sql, dialect, lang),
            "summary": summarize(qr.columns, qr.rows, chart, lang, qr.truncated),
            "insights": insights(qr.columns, qr.rows, chart, lang),
            "follow_ups": follow_ups(question, qr.columns, qr.rows, chart, lang,
                                     years_of(question) or years_of(qr.sql)),
        }
    except Exception:  # noqa: BLE001 - never fail a correction because of the narrative layer
        log.exception("re-analysis of a corrected answer failed")
        note = "Corrected manually." if lang == "en" else "Requête corrigée manuellement."
        return {"chart": ChartSpec(type="table"), "sql_explanation": note, "summary": note,
                "insights": [], "follow_ups": []}


def apply_correction(
    db: Session, user: User, msg: Message, ds: DataSource, sql: str, qr: QueryResult, latency_ms: int
) -> Message:
    """Replace the message's SQL/result with the corrected one and store a validated few-shot pair."""
    old = coerce_result({"status": "error", "question": msg.question} | (msg.result or {}))
    analysis = _reanalyze(msg.question, qr, ds.dialect, old.language)
    new = old.model_copy(
        update=analysis | {
            "status": "ok",
            "intent": "data",
            "sql": qr.sql or sql,
            "columns": qr.columns,
            "rows": qr.rows,
            "row_count": qr.row_count,
            "truncated": qr.truncated,
            "masked_columns": qr.masked_columns,
            "error": None,
            "clarification_question": None,
            "confidence": 1.0,
            "latency_ms": latency_ms,
            "tokens": {"input": 0, "output": 0},
        }
    )
    payload = new.model_dump(mode="json") | {"corrected": True, "corrected_by": user.email}
    msg.result = payload
    existing = (
        db.query(FewShotExample)
        .filter(FewShotExample.datasource_id == ds.id, FewShotExample.question == msg.question)
        .first()
    )
    if existing is None:
        db.add(
            FewShotExample(
                datasource_id=ds.id, question=msg.question, sql=sql, source="validated", created_by=user.id
            )
        )
    else:
        existing.sql, existing.source, existing.created_by = sql, "validated", user.id
    log_result(
        db,
        user_id=user.id,
        user_email=user.email,
        datasource_id=ds.id,
        result=new,
        kind="correct",
        commit=False,
    )
    db.commit()
    db.refresh(msg)
    return msg
