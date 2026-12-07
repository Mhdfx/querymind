"""Builds the AskContext handed to the stateless AI engine."""

from __future__ import annotations

import re
import unicodedata

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.contracts import (
    AskContext,
    FewShotExample,
    GlossaryTerm,
    SecurityPolicy,
    TableDoc,
    Turn,
)
from app.db.models import Conversation, DataSource, DictionaryEntry, Message, User
from app.db.models import FewShotExample as FewShotRow
from app.db.models import GlossaryTerm as GlossaryRow
from app.services.llm import effective_llm
from app.services.security import policy_for
from app.services.serializers import datasource_info

HISTORY_TURNS = 5
TOP_K_EXAMPLES = 5
_STOP = {
    "le",
    "la",
    "les",
    "de",
    "des",
    "du",
    "un",
    "une",
    "et",
    "en",
    "par",
    "pour",
    "dans",
    "sur",
    "au",
    "aux",
    "the",
    "of",
    "by",
    "in",
    "on",
    "a",
    "an",
    "and",
    "to",
    "for",
    "is",
    "what",
    "quel",
    "quelle",
    "quels",
    "quelles",
    "est",
    "qui",
    "que",
    "chhal",
    "dyal",
    "f",
    "l",
    "d",
}


def tokenize(text: str) -> set[str]:
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return {t for t in re.findall(r"[a-z0-9]+", text) if len(t) > 1 and t not in _STOP}


def similarity(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def top_examples(
    db: Session, datasource_id: int, question: str, k: int = TOP_K_EXAMPLES
) -> list[FewShotExample]:
    q = tokenize(question)
    rows = db.scalars(select(FewShotRow).where(FewShotRow.datasource_id == datasource_id)).all()
    scored = []
    for row in rows:
        score = similarity(q, tokenize(row.question))
        if score <= 0:
            continue
        bonus = 0.05 if row.source == "validated" else 0.0  # human-validated pairs win ties
        scored.append((score + bonus, row.id, row))
    scored.sort(key=lambda t: (-t[0], -t[1]))
    return [FewShotExample(question=r.question, sql=r.sql) for _, _, r in scored[:k]]


def history_for(db: Session, conversation: Conversation | None, n: int = HISTORY_TURNS) -> list[Turn]:
    if conversation is None:
        return []
    msgs = db.scalars(
        select(Message).where(Message.conversation_id == conversation.id).order_by(Message.id.desc()).limit(n)
    ).all()
    turns = []
    for m in reversed(msgs):
        r = m.result or {}
        turns.append(Turn(question=m.question, sql=r.get("sql"), summary=r.get("summary")))
    return turns


def glossary_for(db: Session, datasource_id: int) -> list[GlossaryTerm]:
    rows = db.scalars(
        select(GlossaryRow).where(GlossaryRow.datasource_id == datasource_id).order_by(GlossaryRow.id)
    )
    return [GlossaryTerm(term=r.term, definition=r.definition, sql_hint=r.sql_hint) for r in rows]


def dictionary_for(
    db: Session, datasource_id: int, policy: SecurityPolicy | None = None, validated_only: bool = False
) -> dict[str, TableDoc]:
    rows = db.scalars(
        select(DictionaryEntry)
        .where(DictionaryEntry.datasource_id == datasource_id)
        .order_by(DictionaryEntry.table_name)
    )
    out: dict[str, TableDoc] = {}
    for r in rows:
        if validated_only and not r.validated:
            continue  # unreviewed drafts never reach the AI
        if (
            policy is not None
            and policy.allowed_tables is not None
            and r.table_name not in policy.allowed_tables
        ):
            continue
        hidden = set(policy.hidden_columns.get(r.table_name, [])) if policy is not None else set()
        cols = {c: d for c, d in (r.columns or {}).items() if c not in hidden}
        out[r.table_name] = TableDoc(description=r.description or "", columns=cols, validated=r.validated)
    return out


def build_context(
    db: Session,
    user: User,
    datasource: DataSource,
    question: str,
    conversation: Conversation | None = None,
    ui_language: str = "fr",
) -> AskContext:
    policy = policy_for(user, datasource, db)
    return AskContext(
        question=question,
        datasource=datasource_info(datasource),
        policy=policy,
        llm=effective_llm(db),
        history=history_for(db, conversation),
        glossary=glossary_for(db, datasource.id),
        dictionary=dictionary_for(db, datasource.id, policy, validated_only=True),
        examples=top_examples(db, datasource.id, question),
        ui_language="en" if ui_language == "en" else "fr",
    )
