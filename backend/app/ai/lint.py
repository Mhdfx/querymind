"""Semantic lint: catches SQL that is *valid* but logically wrong, before it is executed.

Small local models (e.g. qwen2.5-coder:3b) often write queries that run but return wrong numbers.
These checks are generic (driven by the schema's foreign keys, not by the demo data):

* fan-out: SUM/AVG/COUNT over a column of a parent table while a child table (one with a foreign
  key to the parent) is joined in the same SELECT -> each parent row is counted once per child
  row (e.g. SUM(ventes.montant_ht) joined with lignes_vente).
* duplicate alias: the same alias used for two tables in one SELECT.

It also enriches database error messages with schema facts so the correction step has a real hint
(``error_hint``).
"""
from __future__ import annotations

import re

import sqlglot
from sqlglot import exp

from .contracts import SchemaInfo


def _dialect(d: str) -> str:
    return {"postgresql": "postgres"}.get(d, d)


def _scope_tables(select: exp.Select) -> list[exp.Table]:
    return [t for t in select.find_all(exp.Table) if t.find_ancestor(exp.Select) is select]


def _child_map(schema: SchemaInfo) -> dict[str, set[str]]:
    """parent table -> set of child tables (tables holding a FK to the parent)."""
    children: dict[str, set[str]] = {}
    for t in schema.tables:
        for c in t.columns:
            if c.foreign_key:
                parent = c.foreign_key.split(".")[0].lower()
                if parent != t.name.lower():
                    children.setdefault(parent, set()).add(t.name.lower())
    return children


def _columns_by_table(schema: SchemaInfo) -> dict[str, set[str]]:
    return {t.name.lower(): {c.name.lower() for c in t.columns} for t in schema.tables}


def semantic_lint(sql: str, dialect: str, schema: SchemaInfo | None) -> list[str]:
    """Return a list of problems (English, addressed to the SQL model). Empty list = looks fine."""
    if schema is None:
        return []
    try:
        tree = sqlglot.parse_one(sql, read=_dialect(dialect))
    except sqlglot.errors.ParseError:
        return []
    cols_by_table = _columns_by_table(schema)
    children = _child_map(schema)
    problems: list[str] = []

    for select in tree.find_all(exp.Select):
        tables = _scope_tables(select)
        alias_to_table: dict[str, str] = {}
        for t in tables:
            alias = (t.alias_or_name or "").lower()
            name = t.name.lower()
            if alias in alias_to_table and alias_to_table[alias] != name:
                problems.append(
                    f"Alias '{alias}' is used for two different tables ({alias_to_table[alias]} and {name}). "
                    f"Give each table its own alias, e.g. {name} AS {name[:2]}."
                )
            alias_to_table.setdefault(alias, name)
        in_scope = set(alias_to_table.values())

        for agg in select.find_all(exp.Sum, exp.Avg, exp.Count):
            if agg.find_ancestor(exp.Select) is not select:
                continue
            if isinstance(agg, exp.Count) and (agg.args.get("distinct") or isinstance(agg.this, exp.Distinct)
                                               or isinstance(agg.this, exp.Star)):
                continue
            resolved: list[tuple[exp.Column, str]] = []
            for col in agg.find_all(exp.Column):
                owner = None
                if col.table:
                    owner = alias_to_table.get(col.table.lower())
                else:
                    owners = [t for t in in_scope if col.name.lower() in cols_by_table.get(t, set())]
                    owner = owners[0] if len(owners) == 1 else None
                if owner:
                    resolved.append((col, owner))
            agg_owners = {o for _, o in resolved}
            for col, owner in resolved:
                # an expression that also uses the child's columns is computed per child row: fine
                kids = children.get(owner, set())
                joined_children = sorted(kids & in_scope)
                if joined_children and not (kids & agg_owners):
                    child = joined_children[0]
                    same_col = col.name.lower() in cols_by_table.get(child, set())
                    alt = (f" Use {child}.{col.name} instead," if same_col else "")
                    problems.append(
                        f"Fan-out: {agg.sql()} aggregates {owner}.{col.name}, but {child} (one row per "
                        f"{owner} row x many) is joined in the same SELECT, so each {owner} value is counted "
                        f"several times.{alt} or remove the join to {child} if it is not needed, or aggregate "
                        f"in a subquery first."
                    )
                    break
    # de-duplicate, keep order
    seen: set[str] = set()
    return [p for p in problems if not (p in seen or seen.add(p))]


_NO_COL = re.compile(r"no such column:\s*(?:(\w+)\.)?(\w+)", re.I)
_AMBIG = re.compile(r"ambiguous column name:\s*(?:(\w+)\.)?(\w+)", re.I)
_NO_TABLE = re.compile(r"no such table:\s*(\w+)", re.I)


def error_hint(error: str, sql: str, dialect: str, schema: SchemaInfo | None) -> str:
    """Turn a raw DB error into an actionable hint using the real schema."""
    if schema is None:
        return ""
    cols_by_table = _columns_by_table(schema)
    aliases: dict[str, str] = {}
    try:
        tree = sqlglot.parse_one(sql, read=_dialect(dialect))
        for t in tree.find_all(exp.Table):
            aliases.setdefault((t.alias_or_name or "").lower(), t.name.lower())
    except sqlglot.errors.ParseError:
        pass
    alias_txt = ", ".join(f"{a} = {t}" for a, t in aliases.items() if a != t) or "none"
    hints: list[str] = []
    m = _NO_COL.search(error) or _AMBIG.search(error)
    if m:
        qual, colname = (m.group(1) or "").lower(), m.group(2).lower()
        owners = sorted(t for t, cols in cols_by_table.items() if colname in cols)
        if owners:
            hints.append(f"Column '{colname}' exists only in table(s): {', '.join(owners)}.")
        else:
            hints.append(f"No table has a column named '{colname}'.")
        if qual and qual in aliases:
            hints.append(f"In your query, alias '{qual}' refers to table '{aliases[qual]}', whose columns are: "
                         f"{', '.join(sorted(cols_by_table.get(aliases[qual], set())))}.")
        if owners and not (set(owners) & set(aliases.values())):
            hints.append(f"You must JOIN one of {', '.join(owners)} (use its foreign key) to use '{colname}'.")
    m = _NO_TABLE.search(error)
    if m:
        hints.append(f"Table '{m.group(1)}' does not exist. Existing tables: {', '.join(sorted(cols_by_table))}.")
    if hints:
        hints.append(f"Aliases in your query: {alias_txt}. Every table must have a distinct alias.")
    return " ".join(hints)


_TOP = re.compile(r"\btop\s*(\d{1,3})\b", re.I)
_LIMIT = re.compile(r"\bLIMIT\s+(\d+)", re.I)
_YEAR = re.compile(r"(?<!\d)(19\d{2}|20\d{2})(?!\d)")


def missing_literals(question: str, sql: str) -> list[str]:
    """Years written in the question must appear in the SQL (catches follow-ups that keep the old period,
    e.g. "Et compare avec le T3 2024" answered with 2025 dates)."""
    problems: list[str] = []
    top = _TOP.search(question)
    if top:
        n = int(top.group(1))
        limits = [int(x) for x in _LIMIT.findall(sql)]
        if limits and n not in limits and min(limits) < n:
            problems.append(f"The question asks for the top {n} but the SQL uses LIMIT {min(limits)}. Use LIMIT {n}.")
    missing = sorted({y for y in _YEAR.findall(question) if y not in sql})
    if not missing:
        return problems
    return problems + [f"The question asks about {', '.join(missing)} but the SQL never uses "
            f"{'this year' if len(missing) == 1 else 'these years'}. Filter on the period the user asked for "
            f"(for a comparison, include both periods)."]
