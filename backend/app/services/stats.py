"""Admin usage statistics (F8.x): totals, success rate, latency p90, tokens, per-day, feedback."""

from __future__ import annotations

import math
from collections import Counter
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import AuditLog, Message, utcnow

BY_DAY_WINDOW = 30


def percentile(values: list[int], pct: float) -> int:
    """Nearest-rank percentile (0 for an empty list)."""
    if not values:
        return 0
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100 * len(ordered)))
    return int(ordered[rank - 1])


def compute_stats(db: Session) -> dict:
    rows = db.execute(
        select(
            AuditLog.status, AuditLog.latency_ms, AuditLog.tokens_input, AuditLog.tokens_output, AuditLog.at
        ).where(AuditLog.kind == "ask")
    ).all()
    total = len(rows)
    ok = sum(1 for r in rows if r.status == "ok")
    answered = sum(1 for r in rows if r.status != "error")
    latencies = [int(r.latency_ms or 0) for r in rows]
    tokens_in = sum(int(r.tokens_input or 0) for r in rows)
    tokens_out = sum(int(r.tokens_output or 0) for r in rows)

    today = utcnow().date()
    start = today - timedelta(days=BY_DAY_WINDOW - 1)
    per_day = Counter(r.at.date() for r in rows if r.at is not None and r.at.date() >= start)
    by_day = [
        {"day": (start + timedelta(days=i)).isoformat(), "count": per_day.get(start + timedelta(days=i), 0)}
        for i in range(BY_DAY_WINDOW)
    ]

    feedback = dict(
        db.execute(
            select(Message.feedback, func.count())
            .where(Message.feedback.is_not(None))
            .group_by(Message.feedback)
        ).all()
    )
    return {
        "questions_total": total,
        "success_rate": round(ok / total, 4) if total else 0.0,
        "answered_rate": round(answered / total, 4) if total else 0.0,
        "avg_latency_ms": round(sum(latencies) / total) if total else 0,
        "p50_latency_ms": percentile(latencies, 50),
        "p90_latency_ms": percentile(latencies, 90),
        "tokens_total": tokens_in + tokens_out,
        "tokens_input": tokens_in,
        "tokens_output": tokens_out,
        "by_status": dict(Counter(r.status for r in rows)),
        "by_day": by_day,
        "feedback_up": int(feedback.get(1, 0)),
        "feedback_down": int(feedback.get(-1, 0)),
    }
