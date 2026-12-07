"""Prompts for the LLM agents (SQL generation, correction, dictionary).

Layout for prompt caching: SQL_SYSTEM is byte-identical across calls; the context block (schema,
dictionary, glossary, role restrictions) is identical for a given datasource + role; everything that
varies (question, history, few-shot, ranking) goes in the user message."""
from __future__ import annotations

import json

from .contracts import FewShotExample, GlossaryTerm, SchemaInfo, SecurityPolicy, TableDoc, TableInfo, Turn
from .linking import SMALL_SCHEMA, LinkedSchema

SQL_SYSTEM = """You are QueryMind's SQL agent, an expert data analyst who translates business questions \
(French, English or Moroccan darija written in Latin script, e.g. "chhal bi3na f Casablanca f 2025?") into \
ONE read-only SQL query.

Rules:
- Output exactly one SELECT statement (WITH ... SELECT allowed). Never write INSERT/UPDATE/DELETE/DDL, \
PRAGMA, ATTACH, multiple statements or comments. Use only tables and columns listed in the schema.
- Use the SQL dialect given in the schema block (SQLite: strftime('%Y', col) for years, \
strftime('%Y-%m', col) for months, || for concatenation; date columns are ISO text 'YYYY-MM-DD').
- Apply the business glossary definitions exactly (e.g. revenue/CA/chiffre d'affaires excludes cancelled \
sales when the glossary says so). Quarters: T1/Q1 = Jan-Mar, T2 = Apr-Jun, T3 = Jul-Sep, T4 = Oct-Dec.
- Give readable snake_case aliases to every computed column (ca, quantite_vendue, nb_clients, mois…). \
Return a label column (name, city, month…) rather than raw ids. Round money to 2 decimals.
- Rankings ("top 10", "le plus", "ktar") need ORDER BY … DESC and LIMIT. Time series need ORDER BY time.
- For follow-up questions, reuse the previous SQL in the conversation and modify it (e.g. "et compare \
avec le T3 2024" → same breakdown with one column per period).
- Never select columns flagged as hidden for the user's role. Do not select personal data (phone, email, \
national id) unless explicitly asked.
- If the question is ambiguous in a way that changes the result (e.g. "les ventes" alone: quantity or \
revenue? which period?), set intent "clarification" and ask one short question in the user's language.
- If the question has nothing to do with the data (weather, jokes, general knowledge), set intent \
"off_topic" with a polite one-sentence answer in clarification_question.

Answer ONLY with a JSON object: {"intent": "data"|"clarification"|"off_topic", "sql": "...", \
"explanation": "plain-language explanation of what the query computes, for a non-technical user, \
in the answer language, 1-3 sentences", "clarification_question": "", "follow_ups": ["3 short relevant \
follow-up questions in the answer language"], "confidence": 0.0-1.0 (your confidence that the SQL answers \
the question exactly)}. Use empty strings for unused fields."""

CORRECTION_HINT = """The previous SQL failed or was rejected by a logic check. Fix it and answer with the \
same JSON object. Keep the same intent and meaning. Read the error and the hint carefully: use only \
columns that exist in the table the alias points to, give every table a distinct alias, JOIN the table \
that owns a column before using it, and never SUM a parent-table amount after joining its child lines \
(aggregate the child column instead, or drop the join). Rewrite the query from scratch if needed."""

GEN_JSON_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "intent": {"type": "string", "enum": ["data", "clarification", "off_topic"]},
        "sql": {"type": "string"},
        "explanation": {"type": "string"},
        "clarification_question": {"type": "string"},
        "follow_ups": {"type": "array", "items": {"type": "string"}},
        "confidence": {"type": "number"},
    },
    "required": ["intent", "sql", "explanation", "clarification_question", "follow_ups", "confidence"],
    "additionalProperties": False,
}

DICT_SYSTEM = """You document databases for business users. For each table and column, write a short, \
concrete description in French (what it contains, unit, allowed values when visible in the samples). \
Answer ONLY with JSON: {"tables": [{"name": "...", "description": "...", "columns": [{"name": "...", \
"description": "..."}]}]}."""

DICT_JSON_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "tables": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "description": {"type": "string"},
                    "columns": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {"name": {"type": "string"}, "description": {"type": "string"}},
                            "required": ["name", "description"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["name", "description", "columns"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["tables"],
    "additionalProperties": False,
}

LANG_NAMES = {"fr": "French", "en": "English", "darija": "Moroccan darija (Latin script)"}


def _fmt_samples(vals: list) -> str:
    out = []
    for v in vals[:8]:
        s = str(v)
        out.append(s if len(s) <= 40 else s[:37] + "…")
    return ", ".join(out)


def table_block(t: TableInfo, doc: TableDoc | None, hidden: set[str]) -> str:
    head = f"TABLE {t.name}"
    if t.row_count is not None:
        head += f"  -- {t.row_count} rows"
    lines = [head]
    if doc and doc.description:
        lines.append(f"  description: {doc.description}")
    for c in t.columns:
        if c.name.lower() in hidden:
            continue
        parts = [f"  - {c.name} {c.type}"]
        if c.primary_key:
            parts.append("PK")
        if c.foreign_key:
            parts.append(f"FK -> {c.foreign_key}")
        desc = (doc.columns.get(c.name) if doc else None) or ""
        if desc:
            parts.append(f"// {desc}")
        if c.sample_values:
            parts.append(f"[ex: {_fmt_samples(c.sample_values)}]")
        lines.append(" ".join(parts))
    return "\n".join(lines)


def _visible_tables(schema: SchemaInfo, policy: SecurityPolicy) -> list[TableInfo]:
    allowed = {t.lower() for t in policy.allowed_tables} if policy.allowed_tables is not None else None
    return [t for t in schema.tables if allowed is None or t.name.lower() in allowed]


def _hidden(policy: SecurityPolicy, table: str) -> set[str]:
    return {c.lower() for c in policy.hidden_columns.get(table, [])} | {
        c.lower() for k, cols in policy.hidden_columns.items() if k.lower() == table.lower() for c in cols
    }


def context_block(
    schema: SchemaInfo,
    policy: SecurityPolicy,
    dictionary: dict[str, TableDoc],
    glossary: list[GlossaryTerm],
    linked: LinkedSchema | None = None,
) -> str:
    """Stable per datasource + role (cache-friendly): full schema when small, else only linked tables
    (then it varies with the question, which is unavoidable for big schemas)."""
    tables = _visible_tables(schema, policy)
    if len(tables) > SMALL_SCHEMA and linked is not None:
        keep = set(linked.tables)
        tables = [t for t in tables if t.name in keep]
    parts = [f"SQL dialect: {schema.dialect}", "", "SCHEMA:"]
    for t in sorted(tables, key=lambda x: x.name):
        parts.append(table_block(t, dictionary.get(t.name), _hidden(policy, t.name)))
    hidden_all = sorted(f"{t}.{c}" for t, cols in policy.hidden_columns.items() for c in cols)
    if hidden_all:
        parts += ["", "HIDDEN COLUMNS for this user's role (never reference them): " + ", ".join(hidden_all)]
    if glossary:
        parts += ["", "BUSINESS GLOSSARY:"]
        for g in glossary:
            line = f"- {g.term}: {g.definition}"
            if g.sql_hint:
                line += f"  SQL: {g.sql_hint}"
            parts.append(line)
    return "\n".join(parts)


def user_message(
    question: str,
    answer_lang: str,
    history: list[Turn],
    examples: list[FewShotExample],
    linked: LinkedSchema | None,
) -> str:
    parts: list[str] = []
    if examples:
        parts.append("Validated examples (question -> SQL) for this database:")
        for ex in examples[:5]:
            parts.append(f"Q: {ex.question}\nSQL: {ex.sql}")
        parts.append("")
    if history:
        parts.append("Conversation so far (most recent last):")
        for t in history[-4:]:
            parts.append(f"User: {t.question}")
            if t.sql:
                parts.append(f"SQL: {t.sql}")
            if t.summary:
                parts.append(f"Result summary: {t.summary}")
        parts.append("")
    if linked is not None and linked.tables:
        ranked = [n for n in linked.tables if linked.scores.get(n, 0) > 0][:6]
        if ranked:
            parts.append("Most relevant tables (schema linking): " + ", ".join(ranked))
    parts.append(f"Answer language for explanation / follow-ups / clarification: {LANG_NAMES.get(answer_lang, 'French')}")
    parts.append(f"Question: {question}")
    return "\n".join(parts)


def correction_message(question: str, answer_lang: str, sql: str, error: str) -> str:
    return (
        f"{CORRECTION_HINT}\n\nQuestion: {question}\nFailed SQL: {sql}\nError: {error}\n"
        f"Answer language: {LANG_NAMES.get(answer_lang, 'French')}"
    )


def dictionary_user_message(schema: SchemaInfo) -> str:
    blocks = [table_block(t, None, set()) for t in schema.tables]
    return f"SQL dialect: {schema.dialect}\n\n" + "\n\n".join(blocks)


def dump(obj: object) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True)
