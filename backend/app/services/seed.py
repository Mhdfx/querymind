"""Idempotent startup seeding: users, role permissions, demo datasource, glossary, dictionary,
few-shot examples. Safe to run on every startup."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.security import hash_password
from app.config import get_settings
from app.db.models import DataSource, DictionaryEntry, FewShotExample, GlossaryTerm, User
from app.services import demo_bridge
from app.services.security import seed_default_permissions

log = logging.getLogger("querymind.seed")

DEMO_DATASOURCE_NAME = "Distribution Maroc (démo)"
SEED_PASSWORD = "password"
SEED_USERS = [
    {"email": "admin@querymind.ma", "name": "Admin QueryMind", "role": "admin"},
    {"email": "analyste@querymind.ma", "name": "Salma Analyste", "role": "analyst"},
    {"email": "metier@querymind.ma", "name": "Youssef Manager", "role": "metier"},
]


def sqlite_url(path: Path) -> str:
    return f"sqlite:///{path.resolve().as_posix()}"


MIN_ADMIN_PASSWORD = 12


def seed_users(db: Session) -> None:
    """Dev: the three demo accounts (password "password"). Elsewhere: never the well-known password —
    only the admin account, and only when ADMIN_PASSWORD is configured."""
    settings = get_settings()
    existing = set(db.scalars(select(User.email)).all())
    if settings.app_env == "dev":
        users, password = SEED_USERS, SEED_PASSWORD
    else:
        password = settings.admin_password
        if len(password) < MIN_ADMIN_PASSWORD:
            if not existing:
                log.warning(
                    "APP_ENV=%s: no account seeded. Set ADMIN_PASSWORD (>= %d chars) to create %s.",
                    settings.app_env, MIN_ADMIN_PASSWORD, SEED_USERS[0]["email"],
                )
            return
        users = [u for u in SEED_USERS if u["role"] == "admin"]
    for u in users:
        if u["email"] not in existing:
            db.add(
                User(
                    email=u["email"],
                    name=u["name"],
                    role=u["role"],
                    password_hash=hash_password(password),
                )
            )
    db.commit()


def ensure_demo_datasource(db: Session, build_demo: bool = True) -> DataSource:
    path = demo_bridge.ensure_demo_db() if build_demo else Path(get_settings().demo_database_path)
    url = sqlite_url(path)
    ds = db.scalar(select(DataSource).where(DataSource.is_demo.is_(True)).order_by(DataSource.id))
    if ds is None:
        ds = DataSource(name=DEMO_DATASOURCE_NAME, dialect="sqlite", url=url, is_demo=True)
        db.add(ds)
    elif ds.url != url:
        ds.url = url  # e.g. repo moved / docker volume
    db.commit()
    if not path.exists():
        log.warning("Demo database %s does not exist yet (run `uv run python -m app.demo.generate`)", path)
    return ds


def seed_glossary(db: Session, ds: DataSource) -> int:
    existing = {
        t.lower() for t in db.scalars(select(GlossaryTerm.term).where(GlossaryTerm.datasource_id == ds.id))
    }
    added = 0
    for term in demo_bridge.default_glossary():
        if term.term.lower() in existing:
            continue
        db.add(
            GlossaryTerm(
                datasource_id=ds.id, term=term.term, definition=term.definition, sql_hint=term.sql_hint
            )
        )
        existing.add(term.term.lower())
        added += 1
    db.commit()
    return added


def seed_dictionary(db: Session, ds: DataSource) -> int:
    existing = set(
        db.scalars(select(DictionaryEntry.table_name).where(DictionaryEntry.datasource_id == ds.id))
    )
    added = 0
    for table, doc in demo_bridge.table_descriptions().items():
        if table in existing:
            continue
        db.add(
            DictionaryEntry(
                datasource_id=ds.id,
                table_name=table,
                description=doc.description,
                columns=doc.columns,
                validated=True,
            )
        )
        added += 1
    db.commit()
    return added


def fewshot_seed_path() -> Path:
    return Path(get_settings().benchmark_path).parent / "fewshot_seed.jsonl"


def seed_fewshot(db: Session, ds: DataSource, path: Path | None = None) -> int:
    path = path or fewshot_seed_path()
    if not path.exists():
        return 0
    existing = set(db.scalars(select(FewShotExample.question).where(FewShotExample.datasource_id == ds.id)))
    added = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        question = item.get("question")
        sql = item.get("sql") or item.get("gold_sql")
        if not question or not sql or question in existing:
            continue
        db.add(FewShotExample(datasource_id=ds.id, question=question, sql=sql, source="seed"))
        existing.add(question)
        added += 1
    db.commit()
    return added


def seed_all(db: Session, build_demo: bool = True) -> None:
    seed_users(db)
    seed_default_permissions(db)
    ds = ensure_demo_datasource(db, build_demo=build_demo)
    seed_glossary(db, ds)
    seed_dictionary(db, ds)
    seed_fewshot(db, ds)
