"""Validate benchmark/questions.jsonl and benchmark/fewshot_seed.jsonl against the demo DB.

    uv run python -m app.eval.validate_questions [--questions P] [--fewshot P] [--db P] [--strict]

Checks: schema of every line, unique ids/questions, the 7 showcase questions present verbatim,
follow-up context resolvable, every gold SQL runs read-only and returns >= 1 row, determinism
(same result with ``PRAGMA reverse_unordered_selects`` on/off, no tie at a final ``LIMIT n``),
distribution (150 = 60 fr / 50 en / 40 darija, ~40/40/20 % difficulty), and no leakage between the
few-shot seed and the evaluation set (no shared question, no identical result, showcase excepted).
Exit code 1 when an error is found (warnings do not fail unless --strict).
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.eval.dataset import (
    SHOWCASE_QUESTIONS,
    BenchQuestion,
    DatasetError,
    benchmark_path,
    load_fewshot,
    load_questions,
    normalize_question,
)
from app.eval.gold import GoldError, connect_readonly, run_sql, split_trailing_limit
from app.eval.matching import normalize_row, results_match

EXPECTED_TOTAL = 150
EXPECTED_LANGS = {"fr": 60, "en": 50, "darija": 40}
EXPECTED_DIFFICULTY_SHARE = {"easy": 0.40, "medium": 0.40, "hard": 0.20}
DIFFICULTY_TOLERANCE = 0.06
MAX_GOLD_ROWS = 1000


@dataclass
class ValidationReport:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.errors


def _run(conn: sqlite3.Connection, sql: str, reverse: bool = False) -> tuple[list[str], list[tuple]]:
    conn.execute(f"PRAGMA reverse_unordered_selects = {'ON' if reverse else 'OFF'}")
    try:
        return run_sql(conn, sql)
    finally:
        conn.execute("PRAGMA reverse_unordered_selects = OFF")


def _limit_tie(conn: sqlite3.Connection, sql: str) -> str | None:
    """If the query ends with ORDER BY … LIMIT n, check row n and row n+1 are not tied."""
    base, n = split_trailing_limit(sql)
    if n is None or "order by" not in base.lower():
        return None
    _, rows = run_sql(conn, f"{base} LIMIT {n + 1}")
    if len(rows) <= n:
        return None
    last, nxt = rows[n - 1], rows[n]
    nums_last = [v for v in last if isinstance(v, (int, float))]
    nums_next = [v for v in nxt if isinstance(v, (int, float))]
    if nums_last and nums_last == nums_next:
        return f"tie at LIMIT {n}: {last!r} vs {nxt!r}"
    return None


def check_questions(
    questions: list[BenchQuestion], conn: sqlite3.Connection, report: ValidationReport
) -> dict[str, tuple[list[str], list[tuple]]]:
    results: dict[str, tuple[list[str], list[tuple]]] = {}
    by_text = {}
    for q in questions:
        key = normalize_question(q.question)
        if key in by_text:
            report.errors.append(f"{q.id}: duplicate question (same as {by_text[key]})")
        by_text[key] = q.id
    texts = {q.question for q in questions}
    for i, text in enumerate(SHOWCASE_QUESTIONS, start=1):
        if text not in texts:
            report.errors.append(f"showcase #{i} missing verbatim: {text!r}")
    for q in questions:
        if q.question == SHOWCASE_QUESTIONS[6]:
            if q.category != "followup" or q.context_question != SHOWCASE_QUESTIONS[0]:
                report.errors.append(f"{q.id}: showcase #7 must be a followup of showcase #1")
        if q.context_question and q.context_question not in texts:
            report.errors.append(f"{q.id}: context_question not found in the benchmark")
        if q.context_question == q.question:
            report.errors.append(f"{q.id}: context_question is the question itself")
        if '"' in q.gold_sql:
            report.warnings.append(f"{q.id}: gold_sql contains double quotes (identifier quoting?)")
        try:
            cols, rows = _run(conn, q.gold_sql)
        except GoldError as exc:
            report.errors.append(f"{q.id}: gold SQL failed: {exc}")
            continue
        results[q.id] = (cols, rows)
        if not rows:
            report.errors.append(f"{q.id}: gold SQL returns 0 rows")
            continue
        if len(rows) > MAX_GOLD_ROWS:
            report.errors.append(f"{q.id}: gold SQL returns {len(rows)} rows (> {MAX_GOLD_ROWS})")
        if len(rows) == 1 and all(v is None for v in rows[0]):
            report.errors.append(f"{q.id}: gold SQL returns only NULL")
        _, rev = _run(conn, q.gold_sql, reverse=True)
        if not results_match(rows, rev, order_matters=q.order_matters):
            report.errors.append(f"{q.id}: non-deterministic result (reverse_unordered_selects differs)")
        tie = _limit_tie(conn, q.gold_sql)
        if tie:
            report.errors.append(f"{q.id}: {tie}")
    return results


def check_distribution(questions: list[BenchQuestion], report: ValidationReport) -> None:
    n = len(questions)
    langs = Counter(q.lang for q in questions)
    diffs = Counter(q.difficulty for q in questions)
    cats = Counter(q.category for q in questions)
    report.stats.update(total=n, by_lang=dict(langs), by_difficulty=dict(diffs), by_category=dict(cats))
    if n != EXPECTED_TOTAL:
        report.warnings.append(f"{n} questions (expected {EXPECTED_TOTAL})")
    for lang, want in EXPECTED_LANGS.items():
        if langs.get(lang, 0) != want:
            report.warnings.append(f"{langs.get(lang, 0)} {lang} questions (expected {want})")
    for d, share in EXPECTED_DIFFICULTY_SHARE.items():
        got = diffs.get(d, 0) / n if n else 0
        if abs(got - share) > DIFFICULTY_TOLERANCE:
            report.warnings.append(f"difficulty {d}: {got:.0%} (expected ~{share:.0%})")
    for cat in ("aggregation", "filter", "join", "time", "ranking", "followup"):
        if not cats.get(cat):
            report.warnings.append(f"no question in category {cat}")


def check_fewshot(
    fewshot_path: Path,
    questions: list[BenchQuestion],
    gold: dict[str, tuple[list[str], list[tuple]]],
    conn: sqlite3.Connection,
    report: ValidationReport,
) -> None:
    if not fewshot_path.exists():
        report.warnings.append(f"few-shot seed not found: {fewshot_path}")
        return
    try:
        examples = load_fewshot(fewshot_path)
    except DatasetError as exc:
        report.errors.append(f"few-shot seed: {exc}")
        return
    report.stats["fewshot"] = len(examples)
    showcase = {normalize_question(s) for s in SHOWCASE_QUESTIONS}
    eval_by_text = {normalize_question(q.question): q.id for q in questions}
    seen: set[str] = set()
    fs_results = []
    for n, ex in enumerate(examples, start=1):
        key = normalize_question(ex.question)
        if key in seen:
            report.errors.append(f"few-shot #{n}: duplicate question {ex.question!r}")
        seen.add(key)
        if key in eval_by_text and key not in showcase:
            report.errors.append(
                f"few-shot #{n}: leakage, same question as eval {eval_by_text[key]}: {ex.question!r}"
            )
        try:
            cols, rows = run_sql(conn, ex.sql)
        except GoldError as exc:
            report.errors.append(f"few-shot #{n}: SQL failed: {exc}")
            continue
        if not rows:
            report.errors.append(f"few-shot #{n}: SQL returns 0 rows")
        fs_results.append((n, key, cols, rows))
    for i, text in enumerate(SHOWCASE_QUESTIONS, start=1):
        if normalize_question(text) not in seen:
            report.warnings.append(f"few-shot seed lacks showcase #{i}")
    # result-level leakage: an eval question answered by exactly the same result as a seed example
    eval_index: dict[tuple, list[str]] = {}
    for q in questions:
        if q.id not in gold or normalize_question(q.question) in showcase:
            continue
        cols, rows = gold[q.id]
        sig = (len(cols), tuple(sorted(Counter(normalize_row(r) for r in rows).items())))
        eval_index.setdefault(sig, []).append(q.id)
    for n, key, cols, rows in fs_results:
        if key in showcase:
            continue
        sig = (len(cols), tuple(sorted(Counter(normalize_row(r) for r in rows).items())))
        if sig in eval_index:
            report.errors.append(
                f"few-shot #{n}: leakage, identical result to eval {', '.join(eval_index[sig])}"
            )


def validate(
    questions_path: Path | str | None = None,
    fewshot_path: Path | str | None = None,
    db_path: Path | str | None = None,
) -> ValidationReport:
    report = ValidationReport()
    qpath = Path(questions_path) if questions_path else benchmark_path()
    fpath = Path(fewshot_path) if fewshot_path else benchmark_path().parent / "fewshot_seed.jsonl"
    try:
        questions = load_questions(qpath)
    except (DatasetError, OSError) as exc:
        report.errors.append(f"cannot load questions: {exc}")
        return report
    conn = connect_readonly(db_path)
    try:
        check_distribution(questions, report)
        gold = check_questions(questions, conn, report)
        check_fewshot(fpath, questions, gold, conn, report)
    finally:
        conn.close()
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--questions", help="questions.jsonl (default: settings.benchmark_path)")
    ap.add_argument("--fewshot", help="fewshot_seed.jsonl (default: next to questions.jsonl)")
    ap.add_argument("--db", help="demo SQLite file (default: settings.demo_database_path)")
    ap.add_argument("--strict", action="store_true", help="fail on warnings too")
    args = ap.parse_args(argv)
    report = validate(args.questions, args.fewshot, args.db)
    for e in report.errors:
        print(f"ERROR   {e}")
    for w in report.warnings:
        print(f"WARNING {w}")
    print(f"stats: {report.stats}")
    failed = bool(report.errors) or (args.strict and bool(report.warnings))
    print("FAILED" if failed else "OK")
    return 1 if failed else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
