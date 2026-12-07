"""Offline demo provider (LLM_PROVIDER=demo, no key).

It does NOT generate SQL: it retrieves the most similar known question (validated examples from the
app, benchmark/questions.jsonl, benchmark/fewshot_seed.jsonl, then a built-in list) and returns its
reference SQL, adapted to the year / quarter / city mentioned in the new question. Follow-ups such as
"Et compare avec le T3 2024" are answered by rewriting the previous turn's SQL. Everything after the
SQL (guard, execution, charts, masking, insights) runs for real."""
from __future__ import annotations

import json
import logging
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path

import sqlglot
from sqlglot import exp

from ...config import get_settings
from ..contracts import FewShotExample, SchemaInfo, Turn
from ..periods import compare_followup_sql, quarter_bounds, shift_period, sql_quarters, sql_years
from ..text import concepts_of, content_tokens, normalize, quarters_of, years_of
from .demo_data import BUILTIN

log = logging.getLogger("querymind.ai.demo")

MATCH_THRESHOLD = 0.34
# Concepts that change what is asked (dimension or measure). When the user's question and the matched
# known question disagree on one of them, the demo engine asks for clarification instead of answering a
# different question with high confidence.
KEY_CONCEPTS = {
    "ville", "region", "produit", "client", "commercial", "categorie", "marque", "canal", "type_client",
    "mois", "jour", "trimestre", "ca", "marge", "quantite", "nombre", "moyenne", "prix", "cout", "remise",
    "salaire", "objectif", "population", "stock", "top", "bottom", "actif", "statut",
}
_TOPN_RE = re.compile(r"\b(?:top|les|the|first|premiers?|premieres?|meilleurs?|best)\s*(\d{1,3})\b|"
                      r"\b(\d{1,3})\s+(?:premiers?|premieres?|meilleurs?|best|first|top)\b", re.I)
_LIMIT_RE = re.compile(r"\bLIMIT\s+(\d+)\s*$", re.I)


@dataclass
class Known:
    question: str
    sql: str
    source: str
    context: str | None = None
    tables: set[str] = field(default_factory=set)
    feats: dict[str, float] = field(default_factory=dict)
    years: list[int] = field(default_factory=list)
    quarters: list[int] = field(default_factory=list)
    cities: set[str] = field(default_factory=set)


@dataclass
class DemoMatch:
    question: str
    sql: str
    score: float
    source: str
    notes: list[str] = field(default_factory=list)
    exact: bool = False
    mismatches: list[str] = field(default_factory=list)  # why the known question differs from the asked one
    alternatives: list[str] = field(default_factory=list)  # closest known questions (best first)


_CACHE: dict[str, list[Known]] = {}
_LOCK = threading.Lock()


def _read_jsonl(path: Path) -> list[dict]:
    out: list[dict] = []
    try:
        with path.open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(obj, dict):
                    out.append(obj)
    except OSError:
        return []
    return out


def _sql_tables(sql: str) -> set[str]:
    try:
        tree = sqlglot.parse_one(sql, read="sqlite")
    except Exception:  # noqa: BLE001
        return set()
    ctes = {(c.alias_or_name or "").lower() for c in tree.find_all(exp.CTE)}
    return {t.name.lower() for t in tree.find_all(exp.Table) if t.name and t.name.lower() not in ctes}


def features(text: str) -> dict[str, float]:
    """Weighted bag of features: canonical concepts (synonyms FR/EN/darija collapsed) + content words."""
    feats: dict[str, float] = {}
    for c in concepts_of(text):
        feats["c:" + c] = 2.0
    from ..text import _WORD_TO_CONCEPT  # local import: private map

    for t in content_tokens(text):
        if t in _WORD_TO_CONCEPT or (t + "s") in _WORD_TO_CONCEPT:
            continue
        feats["w:" + t] = 1.0
    for q in quarters_of(text):
        feats["c:trimestre"] = 2.0
        feats[f"q:{q}"] = 0.5
    return feats


def _weighted_jaccard(a: dict[str, float], b: dict[str, float]) -> float:
    keys = set(a) | set(b)
    if not keys:
        return 0.0
    num = sum(min(a.get(k, 0.0), b.get(k, 0.0)) for k in keys)
    den = sum(max(a.get(k, 0.0), b.get(k, 0.0)) for k in keys)
    return num / den if den else 0.0


def _cities_in(text: str, cities: dict[str, str]) -> set[str]:
    n = " " + normalize(text) + " "
    return {real for key, real in cities.items() if f" {key} " in n}


def _city_map(schema: SchemaInfo | None) -> dict[str, str]:
    """normalised city name -> exact DB value (from villes.nom sample values)."""
    out: dict[str, str] = {}
    if schema is None:
        return out
    for t in schema.tables:
        if t.name.lower() not in ("villes", "ville", "cities", "city"):
            continue
        for c in t.columns:
            if c.name.lower() in ("nom", "name", "ville", "city"):
                for v in c.sample_values:
                    if isinstance(v, str) and v.strip():
                        out[normalize(v)] = v
    out.setdefault("casablanca", "Casablanca")
    out.setdefault("casa", out.get("casablanca", "Casablanca"))
    return out


def _load_known() -> list[Known]:
    settings = get_settings()
    bench = Path(settings.benchmark_path)
    key = str(bench)
    mtimes = []
    for p in (bench, bench.parent / "fewshot_seed.jsonl"):
        try:
            mtimes.append(f"{p.stat().st_mtime_ns}")
        except OSError:
            mtimes.append("-")
    key += "|" + "|".join(mtimes)
    with _LOCK:
        if key in _CACHE:
            return _CACHE[key]
    items: list[Known] = []
    for obj in _read_jsonl(bench.parent / "fewshot_seed.jsonl"):
        q, s = obj.get("question"), obj.get("sql") or obj.get("gold_sql")
        if q and s:
            items.append(Known(q, s, "fewshot"))
    for obj in _read_jsonl(bench):
        q, s = obj.get("question"), obj.get("gold_sql") or obj.get("sql")
        if q and s:
            items.append(Known(q, s, "benchmark", context=obj.get("context_question") or obj.get("context") or obj.get("previous_question")))
    for q, s, ctxq in BUILTIN:
        items.append(Known(q, s, "builtin", context=ctxq))
    for k in items:
        _prepare(k)
    with _LOCK:
        _CACHE.clear()
        _CACHE[key] = items
    return items


def _prepare(k: Known) -> None:
    k.tables = _sql_tables(k.sql)
    k.feats = features(k.question)
    k.years = years_of(k.question)
    k.quarters = quarters_of(k.question)


FOLLOWUP_START = re.compile(
    r"^(et|and|w|ou|or|meme|same|pareil|idem|compare|compar|maintenant|now|daba|what about|how about|"
    r"et pour|et en|et si|wach|o)\b")


def is_followup(question: str, history: list[Turn]) -> bool:
    if not history:
        return False
    n = normalize(question)
    if FOLLOWUP_START.match(n):
        return True
    toks = content_tokens(question)
    concepts = concepts_of(question) - {"compare", "annee", "trimestre", "mois", "groupby"}
    return len(toks) <= 3 and not concepts


class DemoEngine:
    """Nearest-question retrieval with entity adaptation."""

    def known(self, examples: list[FewShotExample] | None = None) -> list[Known]:
        base = _load_known()
        extra: list[Known] = []
        for ex in examples or []:
            k = Known(ex.question, ex.sql, "example")
            _prepare(k)
            extra.append(k)
        return extra + base

    def match(
        self,
        question: str,
        history: list[Turn] | None = None,
        schema: SchemaInfo | None = None,
        examples: list[FewShotExample] | None = None,
        dialect: str = "sqlite",
    ) -> DemoMatch | None:
        history = history or []
        cities = _city_map(schema)
        q_years, q_quarters = years_of(question), quarters_of(question)
        q_cities = _cities_in(question, cities)
        followup = is_followup(question, history)
        prev = next((t for t in reversed(history) if t.sql), None)

        # 1) follow-up "compare with <period>" → rewrite the previous SQL
        if followup and prev is not None and (q_years or q_quarters) and "compare" in concepts_of(question):
            sql = compare_followup_sql(prev.sql or "", q_years[-1] if q_years else None,
                                       q_quarters[-1] if q_quarters else None, dialect)
            if sql:
                return DemoMatch(question=question, sql=sql, score=0.9, source="followup",
                                 notes=["comparaison construite à partir de la question précédente"])

        # 2) follow-up that only changes the period ("Et pour 2025 ?", "w f 2023?") → shift previous SQL
        if followup and prev is not None and (q_years or q_quarters) and "compare" not in concepts_of(question):
            p_years, p_q = sql_years(prev.sql or ""), sql_quarters(prev.sql or "")
            if len(p_years) == 1 and len(q_years) <= 1 and len(q_quarters) <= 1 and not (q_quarters and not p_q):
                to_y = q_years[0] if q_years else p_years[0]
                to_q = q_quarters[0] if q_quarters else (p_q[0] if p_q else None)
                shifted = shift_period(prev.sql or "", p_years[0], to_y, p_q[0] if p_q else None, to_q)
                if shifted != prev.sql:
                    return DemoMatch(question=question, sql=shifted, score=0.85, source="followup",
                                     notes=["période adaptée à partir de la question précédente"])

        known_tables = {t.name.lower() for t in schema.tables} if schema else None
        q_feats = features(question)
        if followup and prev is not None:
            for k, v in features(prev.question).items():
                q_feats.setdefault(k, v * 0.5)

        best: tuple[float, Known] | None = None
        ranked: list[tuple[float, Known]] = []
        for k in self.known(examples):
            if known_tables is not None and k.tables and not k.tables <= known_tables:
                continue
            score = _weighted_jaccard(q_feats, k.feats)
            if k.context:
                if followup and prev is not None:
                    score = 0.6 * score + 0.4 * _weighted_jaccard(features(prev.question), features(k.context))
                else:
                    score *= 0.6  # a follow-up pair without a conversation is a poor fit
            if bool(q_years) != bool(k.years):
                score -= 0.06
            if bool(q_quarters) != bool(k.quarters):
                score -= 0.08
            if k.source == "example":
                score += 0.03
            if normalize(k.question) == normalize(question):
                score = 1.0
            ranked.append((score, k))
            if best is None or score > best[0]:
                best = (score, k)
        if best is None or best[0] < MATCH_THRESHOLD:
            return None
        score, k = best
        exact = normalize(k.question) == normalize(question)
        sql, notes = self.adapt(k, question, q_years, q_quarters, q_cities, cities)
        alternatives: list[str] = []
        for _, kk in sorted(ranked, key=lambda x: -x[0]):
            if kk.question not in alternatives:
                alternatives.append(kk.question)
            if len(alternatives) >= 3:
                break
        mismatches = [] if exact else self.mismatches(question, k, sql, schema, followup and prev is not None)
        return DemoMatch(question=k.question, sql=sql, score=round(min(score, 1.0), 3), source=k.source, notes=notes,
                         exact=exact, mismatches=mismatches, alternatives=alternatives)

    @staticmethod
    def mismatches(question: str, k: Known, sql: str, schema: SchemaInfo | None, followup: bool) -> list[str]:
        """Key differences between the asked question and the known one the SQL was taken from."""
        out: list[str] = []
        q_c = concepts_of(question)
        k_c = concepts_of(k.question) | (concepts_of(k.context) if (k.context and followup) else set())
        for c in sorted((q_c ^ k_c) & KEY_CONCEPTS):
            out.append(c)
        q_years = years_of(question)
        s_years = sql_years(sql)
        if q_years and not set(q_years) <= set(s_years):
            out.append("année")
        if s_years and not q_years and not followup:
            out.append("année")
        m = _TOPN_RE.search(normalize(question))
        if m:
            n = int(m.group(1) or m.group(2))
            lm = _LIMIT_RE.search(sql.strip())
            if not lm or int(lm.group(1)) != n:
                out.append("top")
        if schema is not None:
            cols = {normalize(c.name) for t in schema.tables for c in t.columns}
            sql_n = normalize(sql)
            for tok in content_tokens(question):
                if tok in cols and tok not in sql_n and len(tok) > 3:
                    out.append(tok)
        return list(dict.fromkeys(out))

    @staticmethod
    def adapt(k: Known, question: str, q_years: list[int], q_quarters: list[int], q_cities: set[str],
              cities: dict[str, str]) -> tuple[str, list[str]]:
        sql, notes = k.sql, []
        s_years = sql_years(sql)
        if len(q_years) == 1 and len(s_years) == 1 and q_years[0] != s_years[0] and len(k.years) <= 1:
            sql = shift_period(sql, s_years[0], q_years[0])
            notes.append(f"année adaptée : {q_years[0]}")
        s_q = sql_quarters(sql)
        if len(q_quarters) == 1 and len(s_q) == 1 and q_quarters[0] != s_q[0]:
            sql = shift_period(sql, None, None, s_q[0], q_quarters[0])
            notes.append(f"trimestre adapté : T{q_quarters[0]}")
        elif len(q_quarters) == 1 and not s_q and len(sql_years(sql)) == 1:
            y = sql_years(sql)[0]
            a, b = quarter_bounds(y, q_quarters[0])
            pat = re.compile(r"strftime\('%Y',\s*([\w\.]+)\)\s*=\s*'(\d{4})'", re.I)
            m = pat.search(sql)
            if m:
                sql = pat.sub(f"{m.group(1)} BETWEEN '{a}' AND '{b}'", sql, count=1)
                notes.append(f"trimestre ajouté : T{q_quarters[0]}")
        m = _TOPN_RE.search(normalize(question))
        lm = _LIMIT_RE.search(sql.strip())
        if m and lm:
            n = int(m.group(1) or m.group(2))
            if 0 < n != int(lm.group(1)):
                sql = sql.strip()[: lm.start()] + f"LIMIT {n}"
                notes.append(f"limite adaptée : {n}")
        if len(q_cities) == 1:
            target = next(iter(q_cities))
            in_sql = [real for real in set(cities.values()) if f"'{real.replace(chr(39), chr(39) * 2)}'" in sql]
            if len(in_sql) == 1 and in_sql[0] != target:
                sql = sql.replace(f"'{in_sql[0]}'", "'" + target.replace("'", "''") + "'")
                notes.append(f"ville adaptée : {target}")
        return sql, notes

    def examples_for_help(self, lang: str) -> list[str]:
        from .demo_data import EXAMPLE_QUESTIONS_EN, EXAMPLE_QUESTIONS_FR

        return EXAMPLE_QUESTIONS_EN if lang == "en" else EXAMPLE_QUESTIONS_FR


_ENGINE = DemoEngine()


def get_demo_engine() -> DemoEngine:
    return _ENGINE
