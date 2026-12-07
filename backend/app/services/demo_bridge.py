"""Late-bound, tolerant access to the demo module (app.demo, built by another module)."""

from __future__ import annotations

import importlib
import logging
from pathlib import Path
from typing import Any

from app.ai.contracts import GlossaryTerm, TableDoc
from app.config import get_settings

log = logging.getLogger("querymind.demo")

# Fallback copy of CONTRACT §3 (used if app.demo.metadata is missing).
FALLBACK_SENSITIVE_COLUMNS: dict[str, list[str]] = {
    "clients": ["telephone", "email", "cin"],
    "commerciaux": ["telephone", "email", "salaire_mensuel"],
}
SALARY_COLUMNS: dict[str, list[str]] = {"commerciaux": ["salaire_mensuel"]}


def _metadata() -> Any | None:
    try:
        return importlib.import_module("app.demo.metadata")
    except Exception as exc:  # noqa: BLE001
        log.info("app.demo.metadata not available: %s", exc)
        return None


def _to_table_map(value: Any) -> dict[str, list[str]]:
    """Normalize {table: [cols]} | {table: col} | ["table.col", ...] | [(table, col), ...]."""
    out: dict[str, list[str]] = {}
    if isinstance(value, dict):
        for table, cols in value.items():
            if isinstance(cols, str):
                cols = [cols]
            out.setdefault(str(table), []).extend(str(c) for c in cols)
    elif isinstance(value, (list, tuple, set, frozenset)):
        for item in value:
            if isinstance(item, str) and "." in item:
                table, col = item.split(".", 1)
            elif isinstance(item, (list, tuple)) and len(item) == 2:
                table, col = item
            else:
                continue
            out.setdefault(str(table), []).append(str(col))
    return {t: sorted(set(c)) for t, c in out.items()}


def sensitive_columns() -> dict[str, list[str]]:
    meta = _metadata()
    value = getattr(meta, "SENSITIVE_COLUMNS", None) if meta else None
    mapped = _to_table_map(value) if value is not None else {}
    return mapped or {t: list(c) for t, c in FALLBACK_SENSITIVE_COLUMNS.items()}


def hidden_for_metier() -> dict[str, list[str]]:
    meta = _metadata()
    value = getattr(meta, "HIDDEN_FOR_METIER", None) if meta else None
    mapped = _to_table_map(value) if value is not None else {}
    return mapped or {t: list(c) for t, c in SALARY_COLUMNS.items()}


def default_glossary() -> list[GlossaryTerm]:
    meta = _metadata()
    raw = getattr(meta, "DEFAULT_GLOSSARY", None) if meta else None
    terms: list[GlossaryTerm] = []
    if isinstance(raw, dict):  # {term: definition} or {term: {definition, sql_hint}}
        raw = [
            {"term": k, **v} if isinstance(v, dict) else {"term": k, "definition": str(v)}
            for k, v in raw.items()
        ]
    for item in raw or []:
        try:
            if isinstance(item, GlossaryTerm):
                terms.append(item)
            elif isinstance(item, dict):
                terms.append(GlossaryTerm.model_validate(item))
            elif isinstance(item, (list, tuple)) and len(item) >= 2:
                terms.append(
                    GlossaryTerm(
                        term=item[0], definition=item[1], sql_hint=item[2] if len(item) > 2 else None
                    )
                )
            elif hasattr(item, "term"):
                terms.append(GlossaryTerm.model_validate(item, from_attributes=True))
        except Exception as exc:  # noqa: BLE001
            log.warning("Skipping invalid glossary item %r: %s", item, exc)
    return terms


def table_descriptions() -> dict[str, TableDoc]:
    meta = _metadata()
    raw = getattr(meta, "TABLE_DESCRIPTIONS", None) if meta else None
    docs: dict[str, TableDoc] = {}
    if not isinstance(raw, dict):
        return docs
    for table, value in raw.items():
        try:
            if isinstance(value, TableDoc):
                doc = value.model_copy()
            elif isinstance(value, str):
                doc = TableDoc(description=value)
            elif isinstance(value, dict):
                doc = TableDoc.model_validate(value)
            else:
                doc = TableDoc.model_validate(value, from_attributes=True)
            doc.validated = True
            docs[str(table)] = doc
        except Exception as exc:  # noqa: BLE001
            log.warning("Skipping invalid table description %r: %s", table, exc)
    return docs


def ensure_demo_db() -> Path:
    """Build the demo DB if needed (app.demo.generate.ensure_demo_db). Returns its path."""
    default = Path(get_settings().demo_database_path)
    try:
        module = importlib.import_module("app.demo.generate")
        fn = module.ensure_demo_db
    except Exception as exc:  # noqa: BLE001
        log.warning("Demo generator unavailable (%s); demo datasource registered without building it", exc)
        return default
    try:
        result = fn(str(default))
    except Exception as exc:  # noqa: BLE001
        log.exception("ensure_demo_db() failed: %s", exc)
        return default
    if isinstance(result, (str, Path)):
        return Path(result)
    return default
