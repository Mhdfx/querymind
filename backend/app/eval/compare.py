"""Comparative study of the spec §6.4 ("étude comparative").

    uv run python -m app.eval.compare --providers anthropic,ollama:qwen2.5-coder:7b [--limit N] ...

Four studies, all on the same question set:

1. **providers** — proprietary API vs local open-source model: EX, latency, cost (one full run per
   ``--providers`` entry, ``provider[:model]``).
2. **prompting** — simple prompt vs RAG on the schema vs RAG + dynamic few-shot (first provider).
3. **self-correction** — with vs without the correction loop (first provider).
4. **language** — French vs English vs darija (per-language breakdown of the full run).

Ablations are requested from the engine with ``answer_question(ctx, ablation={...})`` and the keys
``schema_linking``, ``few_shot``, ``self_correction`` (booleans). When the engine does not accept an
``ablation`` argument, the runner falls back to what it can control from the ``AskContext``:

- *RAG without few-shot*: ``examples=[]`` — exact.
- *simple prompt*: no few-shot, no glossary, no semantic dictionary — **approximate** (the engine's
  own schema linking still runs); flagged ``method: "emulated"``.
- *without self-correction*: derived from the full run (a question counts as correct only if its
  first SQL was) — exact, because the corrector only runs after an execution error; flagged
  ``method: "derived"``.
Writes ``benchmark/results/compare_<UTC timestamp>.json`` and ``.md``.
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.eval.dataset import results_dir
from app.eval.run_benchmark import (
    AnswerFn,
    _ms,
    _pct,
    _progress_printer,
    _usd,
    build_parser,
    load_answer_fn,
    render_markdown,
    resolve_llm,
    run_benchmark,
    select_from_args,
    summarize,
    supports_ablation,
)

STUDIES = ("providers", "prompting", "correction", "language")
FULL = {"schema_linking": True, "few_shot": True, "self_correction": True}
SIMPLE_PROMPT = {"schema_linking": False, "few_shot": False, "self_correction": True}
SCHEMA_RAG = {"schema_linking": True, "few_shot": False, "self_correction": True}
NO_CORRECTION = {"schema_linking": True, "few_shot": True, "self_correction": False}


def parse_provider_spec(spec: str) -> tuple[str, str | None]:
    """``anthropic`` → (anthropic, None); ``ollama:qwen2.5-coder:7b`` → (ollama, qwen2.5-coder:7b)."""
    provider, _, model = spec.strip().partition(":")
    return provider.strip().lower(), (model.strip() or None)


def derived_no_correction(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Metrics of a run as if the self-correction loop were disabled (from a full run's records)."""
    derived = []
    for r in records:
        first = dict(r)
        first["ex"] = r["ex_first_attempt"]
        first["ex_relaxed"] = bool(r["ex_relaxed"] and r["attempts"] <= 1)
        first["valid_sql"] = r.get("valid_sql_first_attempt", False)
        first["attempts"] = min(r["attempts"], 1)
        derived.append(first)
    return summarize(derived)


def _row(name: str, metrics: dict[str, Any], method: str, note: str = "") -> dict[str, Any]:
    return {"config": name, "method": method, "note": note, "metrics": metrics}


async def run_study(
    questions,
    all_questions,
    *,
    providers: list[tuple[str, str | None]],
    studies: tuple[str, ...] = STUDIES,
    answer_fn: AnswerFn | None = None,
    db_path: str | None = None,
    concurrency: int = 4,
    timeout_s: float = 180.0,
    progress=None,
) -> dict[str, Any]:
    answer_fn = answer_fn or load_answer_fn()
    hook = supports_ablation(answer_fn)
    common = dict(
        all_questions=all_questions,
        db_path=db_path,
        answer_fn=answer_fn,
        concurrency=concurrency,
        timeout_s=timeout_s,
        progress=progress,
    )
    out: dict[str, Any] = {
        "meta": {
            "timestamp": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "n_questions": len(questions),
            "engine_ablation_hook": hook,
            "studies": list(studies),
        },
        "runs": {},
        "providers": [],
        "prompting": [],
        "correction": [],
        "language": {},
    }
    full_runs: dict[str, dict[str, Any]] = {}
    for provider, model in providers:
        llm = resolve_llm(provider, model)
        key = f"{llm.provider}/{llm.model}"
        report = await run_benchmark(questions, llm=llm, ablation=FULL if hook else None, **common)
        full_runs[key] = report
        out["runs"][f"full:{key}"] = report
        out["providers"].append(_row(key, report["metrics"], "run"))
    primary_key = next(iter(full_runs))
    primary = full_runs[primary_key]
    primary_llm = resolve_llm(*providers[0])

    if "prompting" in studies:
        if hook:
            simple = await run_benchmark(
                questions,
                llm=primary_llm,
                ablation=SIMPLE_PROMPT,
                use_fewshot=False,
                use_glossary=False,
                use_dictionary=False,
                **common,
            )
            simple_method, simple_note = "run", ""
        else:
            simple = await run_benchmark(
                questions,
                llm=primary_llm,
                use_fewshot=False,
                use_glossary=False,
                use_dictionary=False,
                **common,
            )
            simple_method = "emulated"
            simple_note = (
                "engine has no ablation hook: no few-shot/glossary/dictionary, schema linking still on"
            )
        rag = await run_benchmark(
            questions, llm=primary_llm, ablation=SCHEMA_RAG if hook else None, use_fewshot=False, **common
        )
        out["runs"][f"simple_prompt:{primary_key}"] = simple
        out["runs"][f"schema_rag:{primary_key}"] = rag
        out["prompting"] = [
            _row("simple prompt", simple["metrics"], simple_method, simple_note),
            _row("RAG on schema", rag["metrics"], "run"),
            _row("RAG + dynamic few-shot", primary["metrics"], "run"),
        ]

    if "correction" in studies:
        if hook:
            nc = await run_benchmark(questions, llm=primary_llm, ablation=NO_CORRECTION, **common)
            out["runs"][f"no_correction:{primary_key}"] = nc
            out["correction"] = [_row("without self-correction", nc["metrics"], "run")]
        else:
            out["correction"] = [
                _row(
                    "without self-correction",
                    derived_no_correction(primary["questions"]),
                    "derived",
                    "first-attempt results of the full run",
                )
            ]
        out["correction"].append(_row("with self-correction", primary["metrics"], "run"))

    if "language" in studies:
        out["language"] = {key: rep["by_lang"] for key, rep in full_runs.items()}
    return out


def _table(rows: list[dict[str, Any]], label: str) -> list[str]:
    lines = [
        f"| {label} | method | n | EX | valid SQL | median latency | p90 latency | tokens/q | cost/q |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        m = r["metrics"]
        lines.append(
            f"| {r['config']} | {r['method']} | {m['n']} | {_pct(m['ex'])} | {_pct(m['valid_sql_rate'])} | "
            f"{_ms(m['latency_ms_median'])} | {_ms(m['latency_ms_p90'])} | {m['tokens_per_question']} | "
            f"{_usd(m['cost_usd_per_question'])} |"
        )
    notes = [f"- *{r['config']}*: {r['note']}" for r in rows if r.get("note")]
    return lines + ([""] + notes if notes else [])


def render_compare_markdown(study: dict[str, Any]) -> str:
    meta = study["meta"]
    lines = [
        f"# QueryMind comparative study (spec §6.4) — {meta['timestamp']}",
        "",
        f"{meta['n_questions']} questions · engine ablation hook: {'yes' if meta['engine_ablation_hook'] else 'no'}",
        "",
    ]
    if study["providers"]:
        lines += [
            "## 1. Proprietary API vs local model",
            "",
            *_table(study["providers"], "provider/model"),
            "",
        ]
    if study["prompting"]:
        lines += [
            "## 2. Simple prompt vs RAG vs RAG + few-shot",
            "",
            *_table(study["prompting"], "prompting"),
            "",
        ]
    if study["correction"]:
        lines += ["## 3. With and without self-correction", "", *_table(study["correction"], "loop"), ""]
    if study["language"]:
        lines += [
            "## 4. French vs English vs darija",
            "",
            "| run | lang | n | EX | valid SQL | median latency |",
            "|---|---|---|---|---|---|",
        ]
        for key, by_lang in study["language"].items():
            for lang, m in by_lang.items():
                lines.append(
                    f"| {key} | {lang} | {m['n']} | {_pct(m['ex'])} | {_pct(m['valid_sql_rate'])} | "
                    f"{_ms(m['latency_ms_median'])} |"
                )
        lines.append("")
    return "\n".join(lines)


def write_study(study: dict[str, Any], out_dir: Path | str | None = None) -> tuple[Path, Path]:
    out = Path(out_dir) if out_dir else results_dir()
    out.mkdir(parents=True, exist_ok=True)
    stem = "compare_" + datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    json_path, md_path = out / f"{stem}.json", out / f"{stem}.md"
    json_path.write_text(json.dumps(study, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    md = render_compare_markdown(study)
    # full per-run reports appended for traceability
    for name, rep in study["runs"].items():
        md += f"\n\n---\n\n<!-- run {name} -->\n\n" + render_markdown(rep)
    md_path.write_text(md, encoding="utf-8")
    return json_path, md_path


def main(argv: list[str] | None = None) -> int:
    ap = build_parser("QueryMind comparative study (spec §6.4).")
    ap.add_argument("--providers", help="comma-separated provider[:model] list (default: --provider)")
    ap.add_argument("--studies", default=",".join(STUDIES), help=f"subset of {','.join(STUDIES)}")
    args = ap.parse_args(argv)
    specs = [s for s in (args.providers or "").split(",") if s.strip()]
    providers = [parse_provider_spec(s) for s in specs] or [(args.provider or "", args.model)]
    providers = [(p or None, m) for p, m in providers]  # type: ignore[misc]
    studies = tuple(s.strip() for s in args.studies.split(",") if s.strip() in STUDIES)
    all_q, selected = select_from_args(args)
    if not selected:
        print("No question matches the filters.")
        return 2
    try:
        answer_fn = load_answer_fn()
    except RuntimeError as exc:
        print(f"ERROR: {exc}")
        return 3
    study = asyncio.run(
        run_study(
            selected,
            all_q,
            providers=providers,  # type: ignore[arg-type]
            studies=studies,
            answer_fn=answer_fn,
            db_path=args.db,
            concurrency=args.concurrency,
            timeout_s=args.timeout,
            progress=_progress_printer(args.quiet),
        )
    )
    json_path, md_path = write_study(study, args.out)
    print(render_compare_markdown(study))
    print(f"written: {json_path}\n         {md_path}")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
