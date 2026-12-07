"""Rule-based chart choice (Analyst agent, F3.x).

1 row x numeric(s) -> kpi; time-like x + numeric -> line; category + 1 numeric, <= 8 rows and a
share-like question -> pie, else bar; latitude/longitude + numeric -> map; category + several numerics
-> grouped bar; 2 numerics only -> scatter; otherwise table."""
from __future__ import annotations

import re
from typing import Any

from .contracts import ChartSpec, ResultColumn
from .text import normalize

TIME_NAME_RE = re.compile(
    r"^(mois|month|months|annee|year|years|an|date|jour|day|semaine|week|trimestre|quarter|periode|period|"
    r"date_\w+|\w+_date|mois_\w+|\w+_mois|annee_\w+|month_\w+|year_\w+|yyyy_mm|ym|heure|hour)$", re.I)
TIME_VALUE_RE = re.compile(r"^(\d{4}(-\d{2}(-\d{2})?)?|[TQ][1-4]( \d{4})?|\d{4}-[TQ][1-4]|S\d{1,2})$")
ID_RE = re.compile(r"^(id|\w+_id|latitude|longitude|lat|lng|lon)$", re.I)
SHARE_WORDS = {"repartition", "part", "parts", "share", "shares", "pourcentage", "percentage", "proportion",
               "distribution", "breakdown", "poids", "contribution", "pie", "camembert", "nisba"}
MAP_WORDS = {"carte", "map", "kharita", "geographique", "geographic", "geo"}


def _is_time(col: ResultColumn, values: list[Any]) -> bool:
    if col.type == "date":
        return True
    if TIME_NAME_RE.match(col.name or ""):
        return True
    vals = [v for v in values if v is not None][:24]
    return bool(vals) and col.type == "text" and all(isinstance(v, str) and TIME_VALUE_RE.match(v) for v in vals)


def choose_chart(columns: list[ResultColumn], rows: list[list[Any]], question: str = "", title: str | None = None
                 ) -> ChartSpec:
    title = title or _title(question)
    if not columns or not rows:
        return ChartSpec(type="table", title=title)
    names = [c.name for c in columns]
    col_vals = {c.name: [r[i] if i < len(r) else None for r in rows] for i, c in enumerate(columns)}
    numeric = [c.name for c in columns if c.type == "number" and not ID_RE.match(c.name)]
    lower = {n.lower(): n for n in names}
    has_geo = any(k in lower for k in ("latitude", "lat")) and any(k in lower for k in ("longitude", "lng", "lon"))
    time_cols = [c.name for c in columns if c.name not in numeric and _is_time(c, col_vals[c.name])]
    # numeric year columns (annee = 2023, 2024…) act as time axis
    for c in columns:
        if c.name in numeric and re.match(r"^(annee|year|an|mois|month)$", c.name, re.I) and len(numeric) > 1:
            numeric.remove(c.name)
            time_cols.append(c.name)
    cats = [c.name for c in columns if c.name not in numeric and c.name not in time_cols and not ID_RE.match(c.name)]
    words = set(normalize(question).split())

    if len(rows) == 1 and numeric and not cats and not time_cols:
        return ChartSpec(type="kpi", y=numeric, title=title)
    if len(rows) == 1 and len(numeric) == 1 and cats and len(columns) <= 3:
        return ChartSpec(type="kpi", x=cats[0], y=numeric, title=title)
    if has_geo and numeric:
        label = cats[0] if cats else None
        return ChartSpec(type="map", x=label, y=numeric[:1], title=title)
    if time_cols and numeric:
        series = cats[0] if cats and _distinct(col_vals[cats[0]]) <= 12 else None
        return ChartSpec(type="line", x=time_cols[0], y=numeric if not series else numeric[:1], series=series,
                         title=title)
    if cats and len(numeric) == 1:
        if len(cats) >= 2 and _distinct(col_vals[cats[1]]) <= 12:
            return ChartSpec(type="bar", x=cats[0], y=numeric, series=cats[1], title=title)
        share_like = bool(words & SHARE_WORDS)
        positive = all(isinstance(v, (int, float)) and v >= 0 for v in col_vals[numeric[0]] if v is not None)
        if share_like and len(rows) <= 8 and positive:
            return ChartSpec(type="pie", x=cats[0], y=numeric, title=title)
        return ChartSpec(type="bar", x=cats[0], y=numeric, title=title)
    if cats and len(numeric) >= 2:
        return ChartSpec(type="bar", x=cats[0], y=numeric[:4], title=title)
    if not cats and len(numeric) == 2 and len(rows) >= 3:
        return ChartSpec(type="scatter", x=numeric[0], y=[numeric[1]], title=title)
    return ChartSpec(type="table", title=title)


def _distinct(vals: list[Any]) -> int:
    return len({v for v in vals if v is not None})


def _title(question: str) -> str | None:
    q = (question or "").strip().rstrip("?").strip()
    if not q:
        return None
    q = q[0].upper() + q[1:]
    return q if len(q) <= 90 else q[:87] + "…"
