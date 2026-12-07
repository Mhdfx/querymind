"""Benchmark runner (CONTRACT §7).

    uv run python -m app.eval.run_benchmark [--provider demo|anthropic|ollama] [--model M]
        [--limit N] [--lang fr[,en]] [--ids q001,q002] [--difficulty hard] [--category time]
        [--concurrency 4] [--no-fewshot] [--out DIR]

For every question it builds an ``AskContext`` exactly like core does for an admin on the demo
datasource (glossary + semantic dictionary from ``app.demo.metadata``, top-5 similar few-shot
examples from ``benchmark/fewshot_seed.jsonl`` with the question itself excluded, history for
follow-ups), calls ``app.ai.answer_question`` and compares the returned rows with the gold SQL
result (see ``app.eval.matching``). Writes ``benchmark/results/<UTC timestamp>.json`` and ``.md``.

Metrics: EX (strict, headline), EX relaxed (extra columns allowed), valid SQL rate, self-correction
gain (EX final − EX counting only first-attempt successes), median / p90 latency, tokens, cost per
question, breakdowns per language / difficulty / category.
"""

from __future__ import annotations

import argparse
import asyncio
import inspect
import json
import math
import sys
import time
from collections.abc import Awaitable, Callable, Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.ai.contracts import (
    AskContext,
    AskResult,
    DataSourceInfo,
    FewShotExample,
    GlossaryTerm,
    LLMSettings,
    SecurityPolicy,
    TableDoc,
    Turn,
)
from app.config import get_settings
from app.eval.dataset import (
    BenchQuestion,
    filter_questions,
    load_fewshot,
    load_questions,
    results_dir,
    select_examples,
)
from app.eval.gold import GoldError, GoldExecutor
from app.eval.matching import results_match, results_match_relaxed
from app.eval.pricing import cost_usd

AnswerFn = Callable[..., Awaitable[AskResult] | AskResult]

DEFAULT_MODELS = {"demo": "demo", "anthropic": "claude-opus-5-5", "ollama": "qwen2.5-coder:3b"}
DEFAULT_CONCURRENCY = 4
DEFAULT_TIMEOUT_S = 180.0
DEFAULT_MAX_ROWS = 100_000  # high on purpose: truncation must never decide EX
FEWSHOT_K = 5
DEMO_DATASOURCE_ID = 1


# ---------------------------------------------------------------- context building


def demo_datasource(db_path: Path | str | None = None) -> DataSourceInfo:
    from app.demo.metadata import DEMO_DATASOURCE_NAME

    path = Path(db_path or get_settings().demo_database_path).resolve()
    return DataSourceInfo(
        id=DEMO_DATASOURCE_ID,
        name=DEMO_DATASOURCE_NAME,
        dialect="sqlite",
        url=f"sqlite:///{path.as_posix()}",
    )


def admin_policy(max_rows: int = DEFAULT_MAX_ROWS) -> SecurityPolicy:
    """Role admin on the demo datasource: nothing hidden, nothing masked (core's default)."""
    return SecurityPolicy(
        role="admin",
        allowed_tables=None,
        hidden_columns={},
        masked_columns={},
        max_rows=max_rows,
        timeout_s=get_settings().query_timeout_s,
    )


def demo_glossary() -> list[GlossaryTerm]:
    from app.demo.metadata import DEFAULT_GLOSSARY

    return [GlossaryTerm(**item) for item in DEFAULT_GLOSSARY]


def demo_dictionary() -> dict[str, TableDoc]:
    from app.demo.metadata import TABLE_DESCRIPTIONS

    return {t: TableDoc(**doc, validated=True) for t, doc in TABLE_DESCRIPTIONS.items()}


def resolve_llm(provider: str | None, model: str | None, fast_model: str | None = None) -> LLMSettings:
    settings = get_settings()
    provider = (provider or settings.llm_provider or "demo").lower()
    if provider not in DEFAULT_MODELS:
        raise ValueError(f"unknown provider {provider!r} (expected one of {sorted(DEFAULT_MODELS)})")
    env_model = settings.llm_model if provider == (settings.llm_provider or "").lower() else ""
    model = model or env_model or DEFAULT_MODELS[provider]
    env_fast = settings.llm_fast_model if provider == (settings.llm_provider or "").lower() else ""
    return LLMSettings(provider=provider, model=model, fast_model=fast_model or env_fast or None)  # type: ignore[arg-type]


def build_context(
    q: BenchQuestion,
    *,
    datasource: DataSourceInfo,
    policy: SecurityPolicy,
    llm: LLMSettings,
    glossary: list[GlossaryTerm],
    dictionary: dict[str, TableDoc],
    fewshot_pool: list[FewShotExample],
    gold_by_question: dict[str, str],
    fewshot_k: int = FEWSHOT_K,
) -> AskContext:
    history: list[Turn] = []
    if q.context_question:
        history.append(Turn(question=q.context_question, sql=gold_by_question.get(q.context_question)))
    examples = select_examples(q.question, fewshot_pool, k=fewshot_k)
    return AskContext(
        question=q.question,
        datasource=datasource,
        policy=policy,
        llm=llm,
        history=history,
        glossary=glossary,
        dictionary=dictionary,
        examples=examples,
        ui_language="en" if q.lang == "en" else "fr",
    )


# ---------------------------------------------------------------- engine access


def load_answer_fn() -> AnswerFn:
    """Lazy import of the AI engine (built in parallel by another module)."""
    try:
        from app.ai import answer_question  # type: ignore[attr-defined]
    except Exception as exc:  # noqa: BLE001 - report any import problem clearly
        raise RuntimeError(
            f"AI engine not importable (app.ai.answer_question): {type(exc).__name__}: {exc}"
        ) from exc
    return answer_question


def supports_ablation(fn: Callable[..., Any]) -> bool:
    """True when the engine accepts ``answer_question(ctx, ablation={...})``."""
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False
    return "ablation" in params or any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())


async def _call(fn: AnswerFn, ctx: AskContext, ablation: dict[str, bool] | None) -> AskResult:
    res = fn(ctx, ablation=ablation) if ablation is not None else fn(ctx)
    if inspect.isawaitable(res):
        res = await res
    if isinstance(res, dict):
        res = AskResult(**res)
    return res


# ---------------------------------------------------------------- per-question evaluation


def evaluate(
    q: BenchQuestion,
    result: AskResult | None,
    gold: tuple[list[str], list[tuple]] | None,
    *,
    wall_ms: int,
    llm: LLMSettings,
    error: str | None = None,
    gold_error: str | None = None,
) -> dict[str, Any]:
    rec: dict[str, Any] = {
        "id": q.id,
        "lang": q.lang,
        "difficulty": q.difficulty,
        "category": q.category,
        "question": q.question,
        "gold_sql": q.gold_sql,
        "gold_row_count": len(gold[1]) if gold else None,
        "pred_sql": None,
        "status": "exception" if error else None,
        "intent": None,
        "attempts": 0,
        "valid_sql": False,
        "ex": False,
        "ex_relaxed": False,
        "ex_first_attempt": False,
        "pred_row_count": None,
        "truncated": False,
        "latency_ms": wall_ms,
        "tokens": {"input": 0, "output": 0},
        "cost_usd": cost_usd(llm.provider, llm.model, 0, 0),
        "error": error or gold_error,
    }
    if result is None:
        return rec
    tokens = {
        "input": int((result.tokens or {}).get("input", 0) or 0),
        "output": int((result.tokens or {}).get("output", 0) or 0),
    }
    rec.update(
        pred_sql=result.sql,
        status=result.status,
        intent=result.intent,
        attempts=int(result.attempts or 0),
        pred_row_count=result.row_count if result.status == "ok" else None,
        truncated=bool(result.truncated),
        latency_ms=int(result.latency_ms) if result.latency_ms and result.latency_ms > 0 else wall_ms,
        tokens=tokens,
        cost_usd=cost_usd(
            result.provider or llm.provider, result.model or llm.model, tokens["input"], tokens["output"]
        ),
        model=result.model,
        provider=result.provider,
        demo_mode=result.demo_mode,
        error=result.error or gold_error,
    )
    executed = result.status == "ok" and bool(result.sql)
    rec["valid_sql"] = executed
    if executed and gold is not None and not result.truncated:
        gcols, grows = gold
        pcols = [c.name for c in result.columns] or None
        rec["ex"] = results_match(
            grows, result.rows, order_matters=q.order_matters, gold_columns=gcols, pred_columns=pcols
        )
        rec["ex_relaxed"] = rec["ex"] or results_match_relaxed(
            grows, result.rows, order_matters=q.order_matters
        )
    # attempts == 1 means no self-correction happened: the first SQL is the final one
    rec["ex_first_attempt"] = bool(rec["ex"] and rec["attempts"] <= 1)
    rec["valid_sql_first_attempt"] = bool(executed and rec["attempts"] <= 1)
    return rec


# ---------------------------------------------------------------- metrics


def percentile(values: list[float], p: float) -> float | None:
    """Linear-interpolated percentile (p in [0, 100])."""
    if not values:
        return None
    xs = sorted(values)
    if len(xs) == 1:
        return float(xs[0])
    k = (len(xs) - 1) * p / 100.0
    lo, hi = math.floor(k), math.ceil(k)
    return float(xs[lo] + (xs[hi] - xs[lo]) * (k - lo))


def _rate(n: int, d: int) -> float | None:
    return round(n / d, 4) if d else None


def summarize(records: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(records)
    ex = sum(r["ex"] for r in records)
    ex_first = sum(r["ex_first_attempt"] for r in records)
    valid = sum(r["valid_sql"] for r in records)
    valid_first = sum(r.get("valid_sql_first_attempt", False) for r in records)
    lat = [r["latency_ms"] for r in records if r.get("latency_ms") is not None]
    tin = sum(r["tokens"]["input"] for r in records)
    tout = sum(r["tokens"]["output"] for r in records)
    costs = [r["cost_usd"] for r in records]
    known_costs = [c for c in costs if c is not None]
    corrected = [r for r in records if r["attempts"] > 1]
    statuses: dict[str, int] = {}
    for r in records:
        statuses[str(r["status"])] = statuses.get(str(r["status"]), 0) + 1
    ex_rate, ex_first_rate = _rate(ex, n), _rate(ex_first, n)
    return {
        "n": n,
        "ex": ex_rate,
        "ex_count": ex,
        "ex_relaxed": _rate(sum(r["ex_relaxed"] for r in records), n),
        "ex_first_attempt": ex_first_rate,
        "self_correction_gain": round(ex_rate - ex_first_rate, 4) if n else None,
        "valid_sql_rate": _rate(valid, n),
        "valid_sql_rate_first_attempt": _rate(valid_first, n),
        "valid_sql_gain": _rate(valid - valid_first, n),
        "corrected_questions": len(corrected),
        "corrected_and_correct": sum(r["ex"] for r in corrected),
        "mean_attempts": round(sum(r["attempts"] for r in records) / n, 3) if n else None,
        "latency_ms_median": percentile(lat, 50),
        "latency_ms_p90": percentile(lat, 90),
        "latency_ms_mean": round(sum(lat) / len(lat), 1) if lat else None,
        "under_8s_rate": _rate(sum(1 for x in lat if x < 8000), len(lat)),
        "tokens_input": tin,
        "tokens_output": tout,
        "tokens_per_question": round((tin + tout) / n, 1) if n else None,
        "cost_usd_total": round(sum(known_costs), 6) if len(known_costs) == n else None,
        "cost_usd_per_question": round(sum(known_costs) / n, 6) if n and len(known_costs) == n else None,
        "statuses": statuses,
    }


def breakdown(records: list[dict[str, Any]], key: str, order: Iterable[str] | None = None) -> dict[str, Any]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for r in records:
        groups.setdefault(r[key], []).append(r)
    keys = [k for k in order if k in groups] if order else sorted(groups)
    keys += [k for k in sorted(groups) if k not in keys]
    return {k: summarize(groups[k]) for k in keys}


# ---------------------------------------------------------------- run


async def run_benchmark(
    questions: list[BenchQuestion],
    *,
    llm: LLMSettings,
    all_questions: list[BenchQuestion] | None = None,
    db_path: Path | str | None = None,
    answer_fn: AnswerFn | None = None,
    fewshot_pool: list[FewShotExample] | None = None,
    use_fewshot: bool = True,
    use_glossary: bool = True,
    use_dictionary: bool = True,
    ablation: dict[str, bool] | None = None,
    concurrency: int = DEFAULT_CONCURRENCY,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    max_rows: int = DEFAULT_MAX_ROWS,
    progress: Callable[[dict[str, Any], int, int], None] | None = None,
) -> dict[str, Any]:
    """Run the benchmark and return the full report (meta, metrics, breakdowns, per-question)."""
    answer_fn = answer_fn or load_answer_fn()
    pass_ablation = ablation if (ablation is not None and supports_ablation(answer_fn)) else None
    pool = (fewshot_pool if fewshot_pool is not None else load_fewshot()) if use_fewshot else []
    datasource = demo_datasource(db_path)
    policy = admin_policy(max_rows)
    glossary = demo_glossary() if use_glossary else []
    dictionary = demo_dictionary() if use_dictionary else {}
    gold_by_question = {q.question: q.gold_sql for q in (all_questions or questions)}
    sem = asyncio.Semaphore(max(1, concurrency))
    records: list[dict[str, Any] | None] = [None] * len(questions)
    done = 0
    started = time.monotonic()

    with GoldExecutor(db_path) as gold_exec:

        async def one(i: int, q: BenchQuestion) -> None:
            nonlocal done
            gold, gold_error = None, None
            try:
                gold = await asyncio.to_thread(gold_exec.run, q.gold_sql)
            except GoldError as exc:
                gold_error = f"gold SQL failed: {exc}"
            ctx = build_context(
                q,
                datasource=datasource,
                policy=policy,
                llm=llm,
                glossary=glossary,
                dictionary=dictionary,
                fewshot_pool=pool,
                gold_by_question=gold_by_question,
            )
            async with sem:
                t0 = time.monotonic()
                result, error = None, None
                try:
                    result = await asyncio.wait_for(_call(answer_fn, ctx, pass_ablation), timeout_s)
                except TimeoutError:
                    error = f"timeout after {timeout_s:g} s"
                except Exception as exc:  # noqa: BLE001 - one failing question must not stop the run
                    error = f"{type(exc).__name__}: {exc}"
                wall_ms = int((time.monotonic() - t0) * 1000)
            rec = evaluate(q, result, gold, wall_ms=wall_ms, llm=llm, error=error, gold_error=gold_error)
            records[i] = rec
            done += 1
            if progress:
                progress(rec, done, len(questions))

        await asyncio.gather(*(one(i, q) for i, q in enumerate(questions)))

    recs = [r for r in records if r is not None]
    return {
        "meta": {
            "timestamp": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "provider": llm.provider,
            "model": llm.model,
            "fast_model": llm.fast_model,
            "n_questions": len(recs),
            "concurrency": concurrency,
            "fewshot": bool(pool),
            "glossary": use_glossary,
            "dictionary": use_dictionary,
            "ablation": ablation,
            "ablation_passed_to_engine": pass_ablation is not None,
            "duration_s": round(time.monotonic() - started, 1),
            "db": str(datasource.url),
        },
        "metrics": summarize(recs),
        "by_lang": breakdown(recs, "lang", ("fr", "en", "darija")),
        "by_difficulty": breakdown(recs, "difficulty", ("easy", "medium", "hard")),
        "by_category": breakdown(recs, "category"),
        "questions": recs,
    }


# ---------------------------------------------------------------- output


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{100 * x:.1f} %"


def _ms(x: float | None) -> str:
    return "n/a" if x is None else f"{x / 1000:.2f} s"


def _usd(x: float | None) -> str:
    return "n/a" if x is None else f"${x:.4f}"


def _table(groups: dict[str, Any], label: str) -> list[str]:
    lines = [
        f"| {label} | n | EX | EX relaxed | valid SQL | self-corr. gain | median latency | cost/q |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for k, m in groups.items():
        lines.append(
            f"| {k} | {m['n']} | {_pct(m['ex'])} | {_pct(m['ex_relaxed'])} | {_pct(m['valid_sql_rate'])} | "
            f"{_pct(m['self_correction_gain'])} | {_ms(m['latency_ms_median'])} | {_usd(m['cost_usd_per_question'])} |"
        )
    return lines


def render_markdown(report: dict[str, Any]) -> str:
    meta, m = report["meta"], report["metrics"]
    lines = [
        f"# QueryMind benchmark — {meta['timestamp']}",
        "",
        f"Provider **{meta['provider']}**, model **{meta['model']}**"
        + (f" (fast: {meta['fast_model']})" if meta.get("fast_model") else "")
        + f" · {meta['n_questions']} questions · few-shot {'on' if meta['fewshot'] else 'off'}"
        + (f" · ablation {meta['ablation']}" if meta.get("ablation") else "")
        + f" · {meta['duration_s']} s",
        "",
    ]
    if meta["provider"] == "demo":
        lines += [
            "> Demo mode: the offline provider retrieves the reference SQL of the closest known "
            "question. These numbers test the pipeline, not a language model.",
            "",
        ]
    lines += [
        "| metric | value | target (spec §6.2) |",
        "|---|---|---|",
        f"| Execution Accuracy (EX) | {_pct(m['ex'])} ({m['ex_count']}/{m['n']}) | 85 % |",
        f"| EX relaxed (extra columns allowed) | {_pct(m['ex_relaxed'])} | |",
        f"| EX without self-correction | {_pct(m['ex_first_attempt'])} | |",
        f"| Self-correction gain | {_pct(m['self_correction_gain'])} | measured |",
        f"| Valid SQL rate | {_pct(m['valid_sql_rate'])} (first attempt {_pct(m['valid_sql_rate_first_attempt'])}) | 95 % |",
        f"| Questions corrected (attempts > 1) | {m['corrected_questions']} ({m['corrected_and_correct']} correct) | |",
        f"| Median latency | {_ms(m['latency_ms_median'])} | < 5 s |",
        f"| p90 latency | {_ms(m['latency_ms_p90'])} | < 8 s |",
        f"| Tokens (in / out) | {m['tokens_input']} / {m['tokens_output']} ({m['tokens_per_question']} per q) | |",
        f"| Cost | {_usd(m['cost_usd_total'])} total, {_usd(m['cost_usd_per_question'])} per question | measured |",
        f"| Statuses | {', '.join(f'{k}: {v}' for k, v in m['statuses'].items())} | |",
        "",
        "## By language",
        "",
        *_table(report["by_lang"], "lang"),
        "",
        "## By difficulty",
        "",
        *_table(report["by_difficulty"], "difficulty"),
        "",
        "## By category",
        "",
        *_table(report["by_category"], "category"),
        "",
    ]
    failures = [r for r in report["questions"] if not r["ex"]]
    if failures:
        lines += ["## Failures", "", "| id | lang | status | question | error |", "|---|---|---|---|---|"]
        for r in failures:
            err = (
                (r.get("error") or ("wrong result" if r["valid_sql"] else ""))
                .replace("|", "/")
                .replace("\n", " ")
            )
            q = r["question"].replace("|", "/")
            lines.append(f"| {r['id']} | {r['lang']} | {r['status']} | {q} | {err[:140]} |")
        lines.append("")
    return "\n".join(lines)


def write_report(
    report: dict[str, Any], out_dir: Path | str | None = None, stem: str | None = None
) -> tuple[Path, Path]:
    out = Path(out_dir) if out_dir else results_dir()
    out.mkdir(parents=True, exist_ok=True)
    stem = stem or datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    json_path = out / f"{stem}.json"
    md_path = out / f"{stem}.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    md_path.write_text(render_markdown(report), encoding="utf-8")
    return json_path, md_path


# ---------------------------------------------------------------- CLI


def _csv(values: list[str] | None) -> list[str] | None:
    if not values:
        return None
    out = [v.strip() for item in values for v in item.split(",") if v.strip()]
    return out or None


def build_parser(description: str | None = None) -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=description or "Run the QueryMind Text-to-SQL benchmark.")
    ap.add_argument("--provider", help="demo | anthropic | ollama (default: LLM_PROVIDER)")
    ap.add_argument("--model", help="model id (default: LLM_MODEL or the provider default)")
    ap.add_argument("--fast-model", help="cheaper model for routing/explanations")
    ap.add_argument("--limit", type=int, help="run only the first N (after filters)")
    ap.add_argument("--lang", action="append", help="fr, en, darija (repeat or comma-separate)")
    ap.add_argument("--ids", action="append", help="question ids, e.g. q001,q007")
    ap.add_argument("--difficulty", action="append", help="easy, medium, hard")
    ap.add_argument("--category", action="append", help="aggregation, filter, join, time, ranking, followup")
    ap.add_argument("--concurrency", type=int, default=DEFAULT_CONCURRENCY)
    ap.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S, help="seconds per question")
    ap.add_argument("--no-fewshot", action="store_true", help="do not give few-shot examples")
    ap.add_argument("--questions", help="questions.jsonl path (default: settings.benchmark_path)")
    ap.add_argument("--db", help="demo SQLite path (default: settings.demo_database_path)")
    ap.add_argument("--out", help="results directory (default: benchmark/results)")
    ap.add_argument("--quiet", action="store_true")
    return ap


def select_from_args(args: argparse.Namespace) -> tuple[list[BenchQuestion], list[BenchQuestion]]:
    all_q = load_questions(args.questions)
    selected = filter_questions(
        all_q,
        langs=_csv(args.lang),
        ids=_csv(args.ids),
        difficulties=_csv(args.difficulty),
        categories=_csv(args.category),
        limit=args.limit,
    )
    return all_q, selected


def _progress_printer(quiet: bool) -> Callable[[dict[str, Any], int, int], None] | None:
    if quiet:
        return None

    def show(rec: dict[str, Any], done: int, total: int) -> None:
        mark = "OK " if rec["ex"] else ("~  " if rec["ex_relaxed"] else "-- ")
        err = f"  [{rec['status']}: {(rec.get('error') or '')[:60]}]" if not rec["valid_sql"] else ""
        print(
            f"[{done:>3}/{total}] {mark}{rec['id']} {rec['lang']:<6} {rec['latency_ms']:>6} ms  {rec['question'][:70]}{err}",
            flush=True,
        )

    return show


def print_summary(report: dict[str, Any]) -> None:
    m = report["metrics"]
    print()
    print(
        f"EX {_pct(m['ex'])} ({m['ex_count']}/{m['n']}) · relaxed {_pct(m['ex_relaxed'])} · "
        f"valid SQL {_pct(m['valid_sql_rate'])} · self-correction gain {_pct(m['self_correction_gain'])}"
    )
    print(
        f"latency median {_ms(m['latency_ms_median'])} · p90 {_ms(m['latency_ms_p90'])} · "
        f"tokens {m['tokens_input']}/{m['tokens_output']} · cost/q {_usd(m['cost_usd_per_question'])}"
    )
    for lang, lm in report["by_lang"].items():
        print(f"  {lang:<7} EX {_pct(lm['ex'])} (n={lm['n']})")


def main(argv: list[str] | None = None) -> int:
    args = build_parser(__doc__.splitlines()[0] if __doc__ else None).parse_args(argv)
    llm = resolve_llm(args.provider, args.model, args.fast_model)
    all_q, selected = select_from_args(args)
    if not selected:
        print("No question matches the filters.")
        return 2
    try:
        answer_fn = load_answer_fn()
    except RuntimeError as exc:
        print(f"ERROR: {exc}")
        return 3
    if not args.quiet:
        print(
            f"Running {len(selected)} questions with {llm.provider}/{llm.model} (concurrency {args.concurrency})"
        )
    report = asyncio.run(
        run_benchmark(
            selected,
            llm=llm,
            all_questions=all_q,
            db_path=args.db,
            answer_fn=answer_fn,
            use_fewshot=not args.no_fewshot,
            concurrency=args.concurrency,
            timeout_s=args.timeout,
            progress=_progress_printer(args.quiet),
        )
    )
    json_path, md_path = write_report(report, args.out)
    print_summary(report)
    print(f"\nwritten: {json_path}\n         {md_path}")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
