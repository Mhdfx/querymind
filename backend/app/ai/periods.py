"""Period helpers: quarter bounds, rewriting the period literals of a SQL query, and building a
"compare with period B" follow-up query from a previous query (used by the offline demo mode)."""
from __future__ import annotations

import re

import sqlglot
from sqlglot import exp

_Q_BOUNDS = {1: ("01-01", "03-31"), 2: ("04-01", "06-30"), 3: ("07-01", "09-30"), 4: ("10-01", "12-31")}
_LIT_RE = re.compile(r"'(\d{4})((?:-\d{2}){1,2})?'")


def quarter_bounds(year: int, q: int) -> tuple[str, str]:
    a, b = _Q_BOUNDS[q]
    return f"{year}-{a}", f"{year}-{b}"


def sql_years(sql: str) -> list[int]:
    return sorted({int(m.group(1)) for m in _LIT_RE.finditer(sql or "") if 1990 <= int(m.group(1)) <= 2100})


def sql_quarters(sql: str) -> list[int]:
    out = set()
    for m in _LIT_RE.finditer(sql or ""):
        md = (m.group(2) or "").lstrip("-")
        for q, (a, b) in _Q_BOUNDS.items():
            if md == a:
                # only count it when the matching end bound is also present
                if re.search(rf"'\d{{4}}-{b}'", sql):
                    out.add(q)
    return sorted(out)


def shift_period(sql: str, from_year: int | None, to_year: int | None,
                 from_q: int | None = None, to_q: int | None = None) -> str:
    """Rewrite date/year string literals: year from_year→to_year, quarter bounds from_q→to_q."""

    def repl(m: re.Match) -> str:
        year, rest = m.group(1), m.group(2) or ""
        if from_year is not None and to_year is not None and int(year) == from_year:
            year = str(to_year)
        if from_q and to_q and from_q != to_q and rest.count("-") == 2:
            md = rest.lstrip("-")
            fa, fb = _Q_BOUNDS[from_q]
            ta, tb = _Q_BOUNDS[to_q]
            if md == fa:
                rest = "-" + ta
            elif md == fb:
                rest = "-" + tb
        return f"'{year}{rest}'"

    return _LIT_RE.sub(repl, sql)


def period_label(year: int | None, q: int | None) -> str:
    parts = []
    if q:
        parts.append(f"t{q}")
    if year:
        parts.append(str(year))
    return "_".join(parts) or "periode"


def compare_followup_sql(prev_sql: str, to_year: int | None, to_q: int | None, dialect: str = "sqlite") -> str | None:
    """Turn the previous query (period A) into a side-by-side comparison with period B.

    Works for a grouped query (dimension + measures) and for a single-value KPI query."""
    years = sql_years(prev_sql)
    if len(years) != 1:
        return None
    from_year = years[0]
    qs = sql_quarters(prev_sql)
    from_q = qs[0] if len(qs) == 1 else None
    if to_q and not from_q:
        return None  # previous query is not quarterly: cannot map the quarter safely
    to_year = to_year or from_year
    to_q = to_q or from_q
    if to_year == from_year and to_q == from_q:
        return None
    other_sql = shift_period(prev_sql, from_year, to_year, from_q, to_q)
    read = {"postgresql": "postgres"}.get(dialect, dialect)
    try:
        tree = sqlglot.parse_one(prev_sql, read=read)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(tree, exp.Select):
        return None
    names = [p.alias_or_name for p in tree.expressions]
    if not names or any(not n or n == "*" for n in names):
        return None
    aggs = [bool(p.find(exp.AggFunc)) for p in tree.expressions]
    la, lb = period_label(from_year, from_q), period_label(to_year, to_q)
    a_sql = prev_sql.strip().rstrip(";")
    b_sql = other_sql.strip().rstrip(";")
    if all(aggs):
        cols = [f"(SELECT {n} FROM ({a_sql})) AS {n}_{la}" for n in names]
        cols += [f"(SELECT {n} FROM ({b_sql})) AS {n}_{lb}" for n in names]
        return "SELECT " + ", ".join(cols)
    dims = [n for n, a in zip(names, aggs, strict=True) if not a]
    meas = [n for n, a in zip(names, aggs, strict=True) if a]
    if not meas:
        return None
    sel = [f"a.{d}" for d in dims] + [f"a.{m} AS {m}_{la}" for m in meas] + [f"b.{m} AS {m}_{lb}" for m in meas]
    conds = []
    for d in dims:
        if from_year != to_year and _is_time_dim([d]) and not re.search(r"annee|year", d, re.I):
            conds.append(f"SUBSTR(a.{d}, 6) = SUBSTR(b.{d}, 6)")  # 'YYYY-MM' -> align on the month
        else:
            conds.append(f"a.{d} = b.{d}")
    on = " AND ".join(conds)
    tree_b = sqlglot.parse_one(b_sql, read=read)
    # drop LIMIT on the comparison side so every dimension of A finds its counterpart
    tree_b.set("limit", None)
    b_sql = tree_b.sql(dialect=read)
    order = f" ORDER BY a.{meas[0]} DESC" if tree.args.get("order") is not None and not _is_time_dim(dims) else (
        f" ORDER BY a.{dims[0]}" if dims else "")
    return f"SELECT {', '.join(sel)} FROM ({a_sql}) a LEFT JOIN ({b_sql}) b ON {on}{order}"


def _is_time_dim(dims: list[str]) -> bool:
    return any(re.search(r"mois|month|date|annee|year|jour|day|trimestre|quarter|semaine|week", d, re.I) for d in dims)
