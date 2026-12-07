"""Audit trail: every ask / correction is logged (CONTRACT §4 security layer 'audit')."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.ai.contracts import AskResult
from app.db.models import AuditLog


def log_result(
    db: Session,
    *,
    user_id: int | None,
    user_email: str | None,
    datasource_id: int | None,
    result: AskResult,
    kind: str = "ask",
    commit: bool = True,
) -> AuditLog:
    tokens = result.tokens or {}
    entry = AuditLog(
        user_id=user_id,
        user_email=user_email,
        datasource_id=datasource_id,
        kind=kind,
        question=result.question,
        sql=result.sql,
        status=result.status,
        latency_ms=int(result.latency_ms or 0),
        tokens_input=int(tokens.get("input", 0) or 0),
        tokens_output=int(tokens.get("output", 0) or 0),
        error=result.error,
    )
    db.add(entry)
    if commit:
        db.commit()
    return entry


def audit_out(a: AuditLog) -> dict:
    from app.services.serializers import iso

    return {
        "id": a.id,
        "at": iso(a.at),
        "user_email": a.user_email,
        "datasource_id": a.datasource_id,
        "kind": a.kind,
        "question": a.question,
        "sql": a.sql,
        "status": a.status,
        "latency_ms": a.latency_ms,
        "tokens": (a.tokens_input or 0) + (a.tokens_output or 0),
        "tokens_input": a.tokens_input,
        "tokens_output": a.tokens_output,
        "error": a.error,
    }
