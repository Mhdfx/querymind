"""Analyst agent: SQL explanation (rule-based from the sqlglot AST), result summary, insights
(peaks / drops / anomalies by simple statistics), follow-up suggestions and confidence."""
from __future__ import annotations

import re
import statistics
from typing import Any

import sqlglot
from sqlglot import exp

from .contracts import ChartSpec, Insight, ResultColumn
from .guard import SQLGLOT_DIALECT
from .text import fmt_number, fmt_pct, is_money_column

_AGG_FR = {"sum": "la somme de", "avg": "la moyenne de", "count": "le nombre de", "min": "le minimum de",
           "max": "le maximum de"}
_AGG_EN = {"sum": "the sum of", "avg": "the average of", "count": "the number of", "min": "the minimum of",
           "max": "the maximum of"}

COL_LABELS_FR = {
    "montant_ht": "montants HT", "quantite": "quantités", "date_vente": "date de vente", "remise_pct": "remise (%)",
    "prix_unitaire_ht": "prix unitaire HT", "cout_unitaire_ht": "coût unitaire HT", "statut": "statut",
    "canal": "canal", "nom": "nom", "type_client": "type de client",
}
COL_LABELS_EN = {
    "montant_ht": "amounts (excl. tax)", "quantite": "quantities", "date_vente": "sale date",
    "remise_pct": "discount (%)", "prix_unitaire_ht": "unit price", "cout_unitaire_ht": "unit cost",
    "statut": "status", "canal": "channel", "nom": "name", "type_client": "customer type",
}


def _label(name: str, lang: str) -> str:
    table = COL_LABELS_EN if lang == "en" else COL_LABELS_FR
    return table.get(name, name.replace("_", " "))


def _agg_text(node: exp.Expression, lang: str) -> str | None:
    aggs = {"sum": exp.Sum, "avg": exp.Avg, "count": exp.Count, "min": exp.Min, "max": exp.Max}
    words = _AGG_EN if lang == "en" else _AGG_FR
    for key, cls in aggs.items():
        agg = node.find(cls)
        if agg is None:
            continue
        inner = agg.this
        if key == "count":
            if isinstance(inner, exp.Star) or inner is None:
                return "the number of rows" if lang == "en" else "le nombre de lignes"
            if isinstance(inner, exp.Distinct):
                cols = [c.name for c in inner.find_all(exp.Column)]
                return (("the number of distinct " if lang == "en" else "le nombre distinct de ")
                        + ", ".join(_label(c, lang) for c in cols))
        cols = sorted({c.name for c in agg.find_all(exp.Column)})
        if not cols:
            return words[key]
        if len(cols) > 2:
            return (("a computed indicator (" if lang == "en" else "un indicateur calculé (")
                    + ", ".join(_label(c, lang) for c in cols) + ")")
        return f"{words[key]} {' × '.join(_label(c, lang) for c in cols)}"
    return None


def _cond_text(cond: exp.Expression, lang: str, dialect: str = "sqlite") -> list[str]:
    out: list[str] = []
    if isinstance(cond, exp.And):
        return _cond_text(cond.left, lang, dialect) + _cond_text(cond.right, lang, dialect)
    if isinstance(cond, exp.Paren):
        return _cond_text(cond.this, lang, dialect)
    sql = cond.sql(dialect=SQLGLOT_DIALECT.get(dialect, dialect))
    low = sql.lower()
    if re.search(r"statut\s*(<>|!=)\s*'annulee'", low) or re.search(r"status\s*(<>|!=)\s*'cancel", low):
        return ["excluding cancelled sales" if lang == "en" else "en excluant les ventes annulées"]
    m = re.search(r"between '(\d{4}-\d{2}-\d{2})' and '(\d{4}-\d{2}-\d{2})'", low)
    if m and " or " not in low:
        return [f"from {m.group(1)} to {m.group(2)}" if lang == "en" else f"du {_fr_date(m.group(1))} au {_fr_date(m.group(2))}"]
    m = re.search(r"strftime\('%y', [\w\.]+\) = '(\d{4})'", low)
    if m:
        return [f"for {m.group(1)}" if lang == "en" else f"sur l'année {m.group(1)}"]
    if isinstance(cond, exp.EQ) and isinstance(cond.expression, exp.Literal):
        col = cond.this.name if isinstance(cond.this, exp.Column) else cond.this.sql()
        if col in ("nom", "name") and isinstance(cond.this, exp.Column) and cond.this.table:
            ref = _ALIASES.get(cond.this.table, cond.this.table)
            return [f"{ref} = {cond.expression.this}"]
        return [f"{_label(col, lang)} = {cond.expression.this}"]
    if isinstance(cond, exp.Or):
        return ["over the compared periods" if lang == "en" else "sur les périodes comparées"]
    out.append(sql if len(sql) < 80 else sql[:77] + "…")
    return out


_ALIASES: dict[str, str] = {}

_MONTHS_FR = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
              "novembre", "décembre"]


def _fr_date(iso: str) -> str:
    try:
        y, m, d = iso.split("-")
        return f"{int(d)} {_MONTHS_FR[int(m) - 1]} {y}"
    except (ValueError, IndexError):
        return iso


def explain_sql(sql: str, dialect: str = "sqlite", lang: str = "fr") -> str:
    """Plain-language explanation built from the AST (aggregations, tables, filters, grouping, order, limit)."""
    lang = "en" if lang == "en" else "fr"
    try:
        tree = sqlglot.parse_one(sql, read=SQLGLOT_DIALECT.get(dialect, dialect))
    except Exception:  # noqa: BLE001
        return ("I ran a read-only query on the database." if lang == "en"
                else "J'ai exécuté une requête en lecture seule sur la base.")
    root = tree
    while isinstance(root, exp.SetOperation):
        root = root.left
    if not isinstance(root, exp.Select):
        return "Requête de lecture." if lang == "fr" else "Read-only query."
    measures: list[str] = []
    dims: list[str] = []
    for p in root.expressions:
        txt = _agg_text(p, lang)
        if txt:
            measures.append(f"{txt} ({p.alias_or_name})" if p.alias_or_name and p.alias_or_name not in txt else txt)
        else:
            dims.append(p.alias_or_name or p.sql())
    ctes = {(c.alias_or_name or "").lower() for c in tree.find_all(exp.CTE)}
    tables = []
    for t in tree.find_all(exp.Table):
        if t.name and t.name.lower() not in ctes and t.name not in tables:
            tables.append(t.name)
    _ALIASES.clear()
    for t in tree.find_all(exp.Table):
        if t.alias:
            _ALIASES[t.alias] = t.name
    where = root.args.get("where")
    conds = _cond_text(where.this, lang, dialect) if where is not None else []
    group = root.args.get("group")
    order = root.args.get("order")
    limit = root.args.get("limit")
    lim_n = None
    if isinstance(limit, exp.Limit) and isinstance(limit.args.get("expression"), exp.Literal):
        lim_n = limit.args["expression"].this
    is_compare = sum(1 for p in root.expressions if re.search(r"_(?:[tq]\d_)?\d{4}$", p.alias_or_name or "")) >= 2
    if not measures:
        inner = next((sq.this for sq in root.find_all(exp.Subquery) if isinstance(sq.this, exp.Select)
                      and any(x.find(exp.AggFunc) for x in sq.this.expressions)), None)
        if inner is not None:
            base = explain_sql(inner.sql(dialect=SQLGLOT_DIALECT.get(dialect, dialect)), dialect, lang)
            if is_compare:
                base += (" The same computation is done for each compared period, side by side." if lang == "en"
                         else " Le même calcul est fait pour chaque période comparée, côte à côte.")
            return base

    if lang == "en":
        s = "I " + ("computed " + ", ".join(measures) if measures else "listed " + ", ".join(dims[:4]))
        s += f" from the table{'s' if len(tables) > 1 else ''} {', '.join(tables)}"
        if conds:
            s += ", " + ", ".join(conds)
        if group is not None and dims:
            s += f", grouped by {', '.join(dims[:3])}"
        s += "."
        if order is not None:
            o = order.expressions[0]
            desc = bool(o.args.get("desc"))
            s += f" Results are sorted by {o.this.sql()} ({'highest first' if desc else 'ascending'})."
        if lim_n and str(lim_n).isdigit() and int(lim_n) == 1:
            s += " Only the top result is kept."
        elif lim_n and str(lim_n).isdigit() and int(lim_n) <= 100:
            s += f" Only the first {lim_n} are kept."
        if is_compare:
            s += " Several periods are computed side by side for comparison."
        return s
    s = "J'ai " + ("calculé " + ", ".join(measures) if measures else "listé " + ", ".join(dims[:4]))
    s += f" à partir de{' la table' if len(tables) == 1 else 's tables'} {', '.join(tables)}"
    if conds:
        s += ", " + ", ".join(conds)
    if group is not None and dims:
        s += f", regroupé par {', '.join(dims[:3])}"
    s += "."
    if order is not None:
        o = order.expressions[0]
        desc = bool(o.args.get("desc"))
        s += f" Les résultats sont triés par {o.this.sql()} ({'du plus grand au plus petit' if desc else 'ordre croissant'})."
    if lim_n and str(lim_n).isdigit() and int(lim_n) == 1:
        s += " Seul le premier résultat est conservé."
    elif lim_n and str(lim_n).isdigit() and int(lim_n) <= 100:
        s += f" Seuls les {lim_n} premiers sont conservés."
    if is_compare:
        s += " Les périodes sont calculées côte à côte pour la comparaison."
    return s


# ------------------------------------------------------------------ summary
PRETTY_FR = {"ca": "chiffre d'affaires", "nb_clients": "nombre de clients", "nb_ventes": "nombre de ventes",
             "quantite_vendue": "quantité vendue", "panier_moyen": "panier moyen", "marge": "marge brute",
             "ventes_annulees": "ventes annulées", "stock_total": "stock total", "nb_produits": "nombre de produits"}
PRETTY_EN = {"ca": "revenue", "nb_clients": "customers", "nb_ventes": "sales count",
             "quantite_vendue": "units sold", "panier_moyen": "average basket", "marge": "gross margin",
             "ventes_annulees": "cancelled sales", "stock_total": "total stock", "nb_produits": "products"}


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:]


def pretty(col: str, lang: str = "fr") -> str:
    table = PRETTY_EN if lang == "en" else PRETTY_FR
    if col in table:
        return table[col]
    m = re.match(r"^(\w+?)_((?:t|q)\d_)?(\d{4})$", col)
    if m and m.group(1) in table:
        per = (m.group(2) or "").rstrip("_").upper()
        return f"{table[m.group(1)]} {per + ' ' if per else ''}{m.group(3)}"
    return col.replace("_", " ")


def _fmt(v: Any, col: str, lang: str) -> str:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        s = fmt_number(v, lang)
        if is_money_column(col):
            s += " MAD"
        return s
    return str(v)


def _additive(col: str) -> bool:
    return not re.search(r"moy|avg|average|mean|pct|taux|rate|ratio|prix|price|panier|remise|marge_pct|percent", col, re.I)


def summarize(columns: list[ResultColumn], rows: list[list[Any]], chart: ChartSpec | None, lang: str = "fr",
              truncated: bool = False) -> str:
    lang = "en" if lang == "en" else "fr"
    if not rows:
        return ("No result matches these criteria." if lang == "en"
                else "Aucun résultat ne correspond à ces critères.")
    idx = {c.name: i for i, c in enumerate(columns)}
    ctype = chart.type if chart else "table"
    n = len(rows)
    trunc = ""
    if truncated:
        trunc = (f" (first {n} rows shown, result truncated)" if lang == "en"
                 else f" ({n} premières lignes affichées, résultat tronqué)")
    if ctype == "kpi" and chart and chart.y:
        r = rows[0]
        parts = [f"{pretty(c, lang)} : {_fmt(r[idx[c]], c, lang)}" if lang == "fr" else
                 f"{pretty(c, lang)}: {_fmt(r[idx[c]], c, lang)}" for c in chart.y if c in idx]
        if chart.x and chart.x in idx:
            lead = r[idx[chart.x]]
            return (f"{lead} — {', '.join(parts)}.")
        if len(chart.y) == 2:
            a, b = (r[idx[c]] for c in chart.y)
            if isinstance(a, (int, float)) and isinstance(b, (int, float)) and b:
                delta = (a - b) / abs(b) * 100
                parts_txt = " vs ".join(parts)
                return (f"{parts_txt} ({'+' if delta >= 0 else ''}{fmt_pct(delta, lang)})."
                        if lang == "en" else f"{parts_txt} ({'+' if delta >= 0 else ''}{fmt_pct(delta, lang)}).")
        txt = ", ".join(parts)
        return txt[:1].upper() + txt[1:] + "."
    if ctype in ("bar", "pie", "map") and chart and chart.x in idx and chart.y and chart.y[0] in idx:
        xi, y0 = idx[chart.x], chart.y[0]
        yi = idx[y0]
        vals = [(r[xi], r[yi]) for r in rows if isinstance(r[yi], (int, float))]
        if not vals:
            return f"{n} lignes renvoyées." if lang == "fr" else f"{n} rows returned."
        top = max(vals, key=lambda t: t[1])
        total = sum(v for _, v in vals)
        share = (top[1] / total * 100) if total and _additive(y0) and all(v >= 0 for _, v in vals) else None
        others = [x for x, _ in sorted(vals, key=lambda t: -t[1])[1:3]]
        if len(chart.y) >= 2 and chart.y[1] in idx:
            y1 = chart.y[1]
            tot_a = sum(r[yi] or 0 for r in rows if isinstance(r[yi], (int, float)))
            tot_b = sum(r[idx[y1]] or 0 for r in rows if isinstance(r[idx[y1]], (int, float)))
            if tot_b:
                delta = (tot_a - tot_b) / abs(tot_b) * 100
                if lang == "en":
                    return (f"{_cap(pretty(y0, lang))}: {_fmt(tot_a, y0, lang)} vs {pretty(y1, lang)}: {_fmt(tot_b, y1, lang)} "
                            f"({'+' if delta >= 0 else ''}{fmt_pct(delta, lang)}). {top[0]} leads with "
                            f"{_fmt(top[1], y0, lang)}.{trunc}")
                return (f"{_cap(pretty(y0, lang))} : {_fmt(tot_a, y0, lang)} contre {pretty(y1, lang)} : {_fmt(tot_b, y1, lang)} "
                        f"({'+' if delta >= 0 else ''}{fmt_pct(delta, lang)}). {top[0]} arrive en tête avec "
                        f"{_fmt(top[1], y0, lang)}.{trunc}")
        if lang == "en":
            s = f"{top[0]} ranks first with {_fmt(top[1], y0, lang)}"
            if share is not None and n > 1:
                s += f" ({fmt_pct(share, lang)} of the total {_fmt(total, y0, lang)})"
            s += "."
            if others:
                s += f" Followed by {', '.join(map(str, others))}."
            return s + trunc
        s = f"{top[0]} arrive en tête avec {_fmt(top[1], y0, lang)}"
        if share is not None and n > 1:
            s += f" ({fmt_pct(share, lang)} du total de {_fmt(total, y0, lang)})"
        s += "."
        if others:
            s += f" Suivent {' et '.join(map(str, others))}."
        return s + trunc
    if ctype == "line" and chart and chart.x in idx and chart.y and chart.y[0] in idx:
        xi, y0 = idx[chart.x], chart.y[0]
        yi = idx[y0]
        pts = [(r[xi], r[yi]) for r in rows if isinstance(r[yi], (int, float))]
        if len(pts) >= 2 and not chart.series:
            (x_a, v_a), (x_b, v_b) = pts[0], pts[-1]
            peak = max(pts, key=lambda t: t[1])
            delta = ((v_b - v_a) / abs(v_a) * 100) if v_a else None
            if lang == "en":
                s = f"From {x_a} to {x_b}, {pretty(y0, lang)} goes from {_fmt(v_a, y0, lang)} to {_fmt(v_b, y0, lang)}"
                s += f" ({'+' if (delta or 0) >= 0 else ''}{fmt_pct(delta, lang)})." if delta is not None else "."
                s += f" Peak in {peak[0]} ({_fmt(peak[1], y0, lang)})."
                if len(chart.y) > 1:
                    s += f" Compared series: {', '.join(pretty(c, lang) for c in chart.y)}."
                return s + trunc
            s = f"De {x_a} à {x_b}, {pretty(y0, lang)} passe de {_fmt(v_a, y0, lang)} à {_fmt(v_b, y0, lang)}"
            s += f" ({'+' if (delta or 0) >= 0 else ''}{fmt_pct(delta, lang)})." if delta is not None else "."
            s += f" Pic en {peak[0]} ({_fmt(peak[1], y0, lang)})."
            if len(chart.y) > 1:
                s += f" Séries comparées : {', '.join(pretty(c, lang) for c in chart.y)}."
            return s + trunc
    if lang == "en":
        return f"{n} row{'s' if n > 1 else ''} returned.{trunc}"
    return f"{n} ligne{'s' if n > 1 else ''} renvoyée{'s' if n > 1 else ''}.{trunc}"


# ------------------------------------------------------------------ insights
def insights(columns: list[ResultColumn], rows: list[list[Any]], chart: ChartSpec | None, lang: str = "fr"
             ) -> list[Insight]:
    lang = "en" if lang == "en" else "fr"
    if not chart or not rows or not chart.y or len(rows) < 3:
        return []
    idx = {c.name: i for i, c in enumerate(columns)}
    y0 = chart.y[0]
    if y0 not in idx or (chart.x and chart.x not in idx):
        return []
    yi = idx[y0]
    xi = idx[chart.x] if chart.x else None
    pts = [(r[xi] if xi is not None else i + 1, r[yi]) for i, r in enumerate(rows) if isinstance(r[yi], (int, float))]
    if len(pts) < 3:
        return []
    vals = [v for _, v in pts]
    out: list[Insight] = []
    mean = statistics.fmean(vals)
    sd = statistics.pstdev(vals)
    if chart.type == "line":
        peak = max(pts, key=lambda t: t[1])
        out.append(Insight(kind="peak", text=(f"Peak: {peak[0]} with {_fmt(peak[1], y0, lang)}." if lang == "en"
                                              else f"Pic : {peak[0]} avec {_fmt(peak[1], y0, lang)}.")))
        worst = None
        for (xa, va), (xb, vb) in zip(pts, pts[1:], strict=False):
            if va and va > 0:
                ch = (vb - va) / va * 100
                if ch <= -15 and (worst is None or ch < worst[2]):
                    worst = (xa, xb, ch)
        if worst:
            out.append(Insight(kind="drop", text=(
                f"Drop of {fmt_pct(abs(worst[2]), lang)} between {worst[0]} and {worst[1]}." if lang == "en"
                else f"Baisse de {fmt_pct(abs(worst[2]), lang)} entre {worst[0]} et {worst[1]}.")))
        if len(vals) >= 4 and vals[0]:
            trend = (vals[-1] - vals[0]) / abs(vals[0]) * 100
            if abs(trend) >= 10:
                up = trend > 0
                out.append(Insight(kind="trend", text=(
                    f"Overall {'upward' if up else 'downward'} trend ({'+' if up else ''}{fmt_pct(trend, lang)})."
                    if lang == "en" else
                    f"Tendance globale à la {'hausse' if up else 'baisse'} ({'+' if up else ''}{fmt_pct(trend, lang)}).")))
    else:
        total = sum(vals)
        top = max(pts, key=lambda t: t[1])
        if total > 0 and _additive(y0) and all(v >= 0 for v in vals):
            share = top[1] / total * 100
            if share >= 30 and len(pts) >= 4:
                out.append(Insight(kind="peak", text=(
                    f"{top[0]} alone accounts for {fmt_pct(share, lang)} of the total." if lang == "en"
                    else f"{top[0]} concentre à lui seul {fmt_pct(share, lang)} du total.")))
    if sd > 0 and len(vals) >= 5:
        for x, v in pts:
            z = (v - mean) / sd
            if abs(z) >= 2.5 and not any(str(x) in i.text for i in out):
                out.append(Insight(kind="anomaly", text=(
                    f"Unusual value for {x}: {_fmt(v, y0, lang)} ({'well above' if z > 0 else 'well below'} the average)."
                    if lang == "en" else
                    f"Valeur atypique pour {x} : {_fmt(v, y0, lang)} ({'très au-dessus' if z > 0 else 'très en dessous'} de la moyenne).")))
                break
    return out[:4]


# ------------------------------------------------------------------ follow-ups
def follow_ups(question: str, columns: list[ResultColumn], rows: list[list[Any]], chart: ChartSpec | None,
               lang: str = "fr", years: list[int] | None = None) -> list[str]:
    lang = "en" if lang == "en" else "fr"
    years = years or []
    prev_year = (years[-1] - 1) if years else None
    out: list[str] = []
    ctype = chart.type if chart else "table"
    top_label = None
    if chart and chart.x and rows:
        idx = {c.name: i for i, c in enumerate(columns)}
        if chart.x in idx:
            top_label = rows[0][idx[chart.x]]
    if lang == "en":
        if prev_year:
            out.append(f"And compare with {prev_year}")
        if ctype in ("bar", "pie", "map") and top_label is not None:
            out.append(f"Monthly trend for {top_label}")
        if ctype == "line":
            out.append("Breakdown by city over the same period")
        if ctype == "kpi":
            out.append("Breakdown by month")
        out += ["Top 10 products by revenue", "Revenue by sales channel", "Gross margin by category"]
    else:
        if prev_year:
            out.append(f"Et compare avec {prev_year}")
        if ctype in ("bar", "pie", "map") and top_label is not None:
            out.append(f"Évolution mensuelle pour {top_label}")
        if ctype == "line":
            out.append("Détail par ville sur la même période")
        if ctype == "kpi":
            out.append("Détail par mois")
        out += ["Top 10 des produits par chiffre d'affaires", "Répartition du chiffre d'affaires par canal",
                "Marge brute par catégorie"]
    seen: list[str] = []
    qn = question.strip().lower()
    for s in out:
        if s.lower() != qn and s not in seen:
            seen.append(s)
    return seen[:3]


# ------------------------------------------------------------------ confidence
def confidence(*, base: float, attempts: int, warnings: int, row_count: int, truncated: bool,
               self_rating: float | None = None) -> float:
    c = base
    if self_rating is not None and 0 <= self_rating <= 1:
        c = 0.5 * c + 0.5 * self_rating
    c -= 0.15 * max(0, attempts - 1)
    c -= 0.05 * warnings
    if row_count == 0:
        c -= 0.25
    if truncated:
        c -= 0.05
    return round(max(0.05, min(0.99, c)), 2)
