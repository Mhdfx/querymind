"""Result masking (F6.x): sensitive columns are masked for restricted roles.

Output columns are traced back to source columns through the guarded AST (aliases, sub-queries and
CTEs are followed conservatively: anything derived from a masked column is masked, except when it is
only counted)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from sqlglot import exp

from .contracts import ResultColumn, SchemaInfo, SecurityPolicy

_EMAIL_RE = re.compile(r"^([^@\s]+)@(.+)$")


def mask_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return "***"
    s = str(value)
    m = _EMAIL_RE.match(s)
    if m:
        return f"{m.group(1)[:1]}***@{m.group(2)}"
    digits = re.sub(r"\D", "", s)
    if len(digits) >= 6 and len(digits) >= len(s) * 0.6:  # phone-like
        return s[:2] + "*" * max(3, len(s) - 4) + s[-2:]
    if len(s) <= 4:
        return "***"
    return s[:1] + "*" * (len(s) - 3) + s[-2:]


def _only_under_count(col: exp.Column, stop: exp.Expression) -> bool:
    node = col.parent
    while node is not None:
        if isinstance(node, exp.Count):
            return True
        if node is stop:
            break
        node = node.parent
    return False


_WORD_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


@dataclass
class _Out:
    tainted: bool
    name: str | None = None
    unknown: bool = False  # variable-length segment (star over a table whose columns are unknown)


class _Tracer:
    """Per-output-position taint tracing through sub-queries, CTEs (and their column lists), set operations
    (every branch) and `*` / `t.*` projections. Anything it cannot resolve is treated as tainted."""

    def __init__(self, root: exp.Expression, masked: dict[str, set[str]], schema: SchemaInfo | None) -> None:
        self.root = root
        self.masked = masked
        self.names: set[str] = {c for cols in masked.values() for c in cols}
        self.opaque = False  # a tainted derived output has no stable name (e.g. `email || ''`)
        self.ctes: dict[str, exp.Expression] = {}
        for cte in root.find_all(exp.CTE):
            if cte.alias_or_name:
                self.ctes[cte.alias_or_name.lower()] = cte
        self.table_cols: dict[str, list[str]] = {}
        if schema is not None:
            self.table_cols = {t.name.lower(): [c.name for c in t.columns] for t in schema.tables}

    # ------------------------------------------------------------------ expression taint
    def col_tainted(self, col: exp.Column) -> bool:
        name = (col.name or "").lower()
        if name in self.names:
            return True
        return self.opaque and not _WORD_RE.match(col.name or "")

    def expr_tainted(self, expr: exp.Expression) -> bool:
        if isinstance(expr, exp.Column) and not isinstance(expr.this, exp.Star):
            return self.col_tainted(expr)
        for col in expr.find_all(exp.Column):
            if isinstance(col.this, exp.Star):
                continue
            if self.col_tainted(col) and not _only_under_count(col, expr):
                return True
        return False

    # ------------------------------------------------------------------ output positions
    @staticmethod
    def _rename(outs: list[_Out], alias: exp.Expression | None) -> list[_Out]:
        cols = alias.args.get("columns") if isinstance(alias, exp.TableAlias) else None
        if not cols:
            return outs
        if any(o.unknown for o in outs):
            return [_Out(any(o.tainted for o in outs), None, unknown=True)]
        return [_Out(o.tainted, (cols[i].name if i < len(cols) else o.name)) for i, o in enumerate(outs)]

    def source_outputs(self, src: exp.Expression, depth: int) -> list[_Out]:
        if depth > 12:
            return [_Out(True, None, unknown=True)]
        alias = src.args.get("alias")
        if isinstance(src, exp.Table) and isinstance(src.this, exp.Identifier):
            name = (src.name or "").lower()
            if name in self.ctes and not src.db:
                cte = self.ctes[name]
                outs = self._rename(self.outputs(cte.this, depth + 1), cte.args.get("alias"))
                return self._rename(outs, alias)
            masked = self.masked.get(name, set())
            cols = self.table_cols.get(name)
            if cols is None:
                return [_Out(bool(masked), None, unknown=True)]
            return self._rename([_Out(c.lower() in masked, c) for c in cols], alias)
        if isinstance(src, exp.Subquery):
            return self._rename(self.outputs(src.this, depth + 1), alias)
        # VALUES, table functions, LATERAL…: unknown shape
        return [_Out(self.expr_tainted(src), None, unknown=True)]

    def outputs(self, q: exp.Expression, depth: int = 0) -> list[_Out]:
        while isinstance(q, (exp.Subquery, exp.Paren)) and isinstance(q.this, exp.Expression):
            q = q.this
        if depth > 12:
            return [_Out(True, None, unknown=True)]
        if isinstance(q, exp.SetOperation):
            left = self.outputs(q.left, depth + 1)
            right = self.outputs(q.right, depth + 1)
            if any(o.unknown for o in left + right) or len(left) != len(right):
                return [_Out(any(o.tainted for o in left + right), None, unknown=True)]
            return [_Out(a.tainted or b.tainted, a.name) for a, b in zip(left, right, strict=True)]
        if not isinstance(q, exp.Select):
            return [_Out(self.expr_tainted(q), None, unknown=True)]
        from_ = q.args.get("from") or q.args.get("from_")
        srcs = ([from_.this] if from_ is not None else []) + [j.this for j in (q.args.get("joins") or [])]
        out: list[_Out] = []
        for proj in q.expressions:
            is_star = isinstance(proj, exp.Star)
            is_tstar = isinstance(proj, exp.Column) and isinstance(proj.this, exp.Star)
            if is_star or is_tstar:
                tq = (proj.table or "").lower() if is_tstar else ""
                chosen = [s for s in srcs if not tq or (getattr(s, "alias_or_name", "") or "").lower() == tq]
                if not chosen:
                    out.append(_Out(True, None, unknown=True))
                for s in chosen:
                    out.extend(self.source_outputs(s, depth + 1))
                continue
            inner = proj.this if isinstance(proj, exp.Alias) else proj
            if isinstance(proj, exp.Alias):
                name = proj.alias
            elif isinstance(proj, exp.Column):
                name = proj.name
            else:
                name = None
            out.append(_Out(self.expr_tainted(inner), name))
        return out

    # ------------------------------------------------------------------ fixpoint over derived names
    def propagate(self) -> None:
        for _ in range(8):
            before = (len(self.names), self.opaque)
            for al in self.root.find_all(exp.Alias):
                name = (al.alias or "").lower()
                if name and name not in self.names and self.expr_tainted(al.this):
                    self.names.add(name)
            derived: list[tuple[exp.Expression, exp.Expression | None]] = []
            for node in self.root.find_all(exp.CTE, exp.Subquery):
                derived.append((node.this, node.args.get("alias")))
            for t in self.root.find_all(exp.Table):
                al = t.args.get("alias")
                if isinstance(al, exp.TableAlias) and al.args.get("columns"):
                    derived.append((t, None))
            for body, alias in derived:
                if isinstance(body, exp.Table):
                    outs = self.source_outputs(body, 1)
                else:
                    outs = self._rename(self.outputs(body, 1), alias)
                for o in outs:
                    if not o.tainted:
                        continue
                    if o.name:
                        self.names.add(o.name.lower())
                    else:
                        self.opaque = True
            if (len(self.names), self.opaque) == before:
                break


def masked_output_indices(
    expression: exp.Expression | None,
    column_names: list[str],
    policy: SecurityPolicy,
    tables_used: list[str],
    schema: SchemaInfo | None = None,
) -> set[int]:
    used = {x.lower() for x in tables_used}
    masked = {t.lower(): {c.lower() for c in cols} for t, cols in policy.masked_columns.items() if t.lower() in used}
    masked = {t: cols for t, cols in masked.items() if cols}
    if not masked:
        return set()
    n = len(column_names)
    if expression is None:
        names = {c for cols in masked.values() for c in cols}
        return {i for i, c in enumerate(column_names) if c.lower() in names}
    tracer = _Tracer(expression, masked, schema)
    tracer.propagate()
    outs = tracer.outputs(expression)
    flags: list[bool]
    unknown = [o for o in outs if o.unknown]
    if not unknown and len(outs) == n:
        flags = [o.tainted for o in outs]
    elif len(unknown) == 1 and len(outs) - 1 <= n:
        k = outs.index(unknown[0])
        width = n - (len(outs) - 1)
        flags = [o.tainted for o in outs[:k]] + [unknown[0].tainted] * width + [o.tainted for o in outs[k + 1:]]
    else:  # cannot align output positions: all-or-nothing
        flags = [any(o.tainted for o in outs)] * n
    return {i for i, name in enumerate(column_names) if flags[i] or name.lower() in tracer.names}


def apply_masking(
    columns: list[ResultColumn],
    rows: list[list[Any]],
    expression: exp.Expression | None,
    policy: SecurityPolicy,
    tables_used: list[str],
    schema: SchemaInfo | None = None,
) -> tuple[list[ResultColumn], list[list[Any]], list[str]]:
    idx = masked_output_indices(expression, [c.name for c in columns], policy, tables_used, schema)
    if not idx:
        return columns, rows, []
    new_cols = [ResultColumn(name=c.name, type="text") if i in idx else c for i, c in enumerate(columns)]
    new_rows = [[mask_value(v) if i in idx else v for i, v in enumerate(r)] for r in rows]
    return new_cols, new_rows, [columns[i].name for i in sorted(idx)]
