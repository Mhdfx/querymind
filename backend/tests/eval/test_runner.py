"""Benchmark runner with a fake engine: metrics, context building, robustness, report files, CLI."""

from __future__ import annotations

import asyncio
import json

import pytest

from app.ai.contracts import LLMSettings
from app.eval import run_benchmark as rb
from app.eval.dataset import SHOWCASE_QUESTIONS, filter_questions
from app.eval.pricing import cost_usd, price_for

from .conftest import FakeEngine

OPUS = LLMSettings(provider="anthropic", model="claude-opus-5-5")
IDS = ["q001", "q002", "q003", "q005", "q007", "q008", "q009", "q016", "q019", "q021"]


def _run(questions, engine, demo_db, **kw):
    return asyncio.run(
        rb.run_benchmark(questions, llm=kw.pop("llm", OPUS), db_path=demo_db, answer_fn=engine, **kw)
    )


def test_metrics_with_scripted_engine(questions, demo_db):
    subset = filter_questions(questions, ids=IDS)
    engine = FakeEngine(
        demo_db,
        questions,
        wrong={"q008"},
        errors={"q009"},
        corrected={"q016", "q019"},
        columns_extra={"q021"},
    )
    report = _run(subset, engine, demo_db, all_questions=questions)
    m = report["metrics"]
    assert m["n"] == 10
    assert m["ex_count"] == 7  # 10 - wrong - error - extra column
    assert m["ex"] == pytest.approx(0.7)
    assert m["ex_relaxed"] == pytest.approx(0.8)  # extra column passes relaxed
    assert m["ex_first_attempt"] == pytest.approx(0.5)  # the 2 corrected ones do not count
    assert m["self_correction_gain"] == pytest.approx(0.2)
    assert m["valid_sql_rate"] == pytest.approx(0.9)
    assert m["valid_sql_rate_first_attempt"] == pytest.approx(0.7)
    assert m["corrected_questions"] == 3 and m["corrected_and_correct"] == 2
    assert m["tokens_input"] == 10_000 and m["tokens_output"] == 2_000
    assert m["cost_usd_per_question"] == pytest.approx((1000 * 4 + 200 * 20) / 1e6)
    assert m["latency_ms_median"] is not None and m["latency_ms_p90"] >= m["latency_ms_median"]
    assert m["statuses"] == {"ok": 9, "error": 1}
    assert set(report["by_lang"]) == {"fr", "en", "darija"}
    assert list(report["by_difficulty"]) == ["easy", "medium"]  # fixed display order, only present keys
    recs = {r["id"]: r for r in report["questions"]}
    assert recs["q009"]["status"] == "error" and not recs["q009"]["valid_sql"]
    assert recs["q016"]["ex"] and not recs["q016"]["ex_first_attempt"]
    assert [r["id"] for r in report["questions"]] == IDS  # input order kept despite concurrency


def test_context_like_core_admin(questions, demo_db):
    subset = filter_questions(questions, ids=["q001", "q007", "q003"])
    engine = FakeEngine(demo_db, questions)
    _run(subset, engine, demo_db, all_questions=questions)
    ctx = {c.question: c for c in engine.contexts}
    first = ctx[SHOWCASE_QUESTIONS[0]]
    assert (
        first.policy.role == "admin"
        and first.policy.masked_columns == {}
        and first.policy.hidden_columns == {}
    )
    assert first.policy.max_rows >= 10_000
    assert first.datasource.dialect == "sqlite" and first.datasource.url.endswith("demo_distribution.sqlite")
    assert any(t.term == "CA" for t in first.glossary)
    assert "ventes" in first.dictionary and first.dictionary["ventes"].validated
    assert first.examples and all(e.question != first.question for e in first.examples)  # no leakage
    assert len(first.examples) <= rb.FEWSHOT_K
    assert first.history == []
    follow = ctx[SHOWCASE_QUESTIONS[6]]
    assert len(follow.history) == 1
    assert follow.history[0].question == SHOWCASE_QUESTIONS[0]
    assert "2025-07-01" in follow.history[0].sql
    assert ctx["Monthly revenue trend in 2024"].ui_language == "en"
    assert first.ui_language == "fr"


def test_no_fewshot_glossary_dictionary_switches(questions, demo_db):
    subset = filter_questions(questions, ids=["q001"])
    engine = FakeEngine(demo_db, questions)
    report = _run(subset, engine, demo_db, use_fewshot=False, use_glossary=False, use_dictionary=False)
    ctx = engine.contexts[0]
    assert ctx.examples == [] and ctx.glossary == [] and ctx.dictionary == {}
    assert report["meta"]["fewshot"] is False


def test_engine_exception_and_timeout_do_not_stop_the_run(questions, demo_db):
    subset = filter_questions(questions, ids=["q001", "q002", "q003"])
    good = FakeEngine(demo_db, questions)

    async def flaky(ctx):
        if ctx.question == subset[0].question:
            raise RuntimeError("boom")
        if ctx.question == subset[1].question:
            await asyncio.sleep(5)
        return await good(ctx)

    report = _run(subset, flaky, demo_db, timeout_s=0.5)
    recs = {r["id"]: r for r in report["questions"]}
    assert recs["q001"]["status"] == "exception" and "boom" in recs["q001"]["error"]
    assert "timeout" in recs["q002"]["error"]
    assert recs["q003"]["ex"]
    assert report["metrics"]["ex_count"] == 1


def test_sync_engine_and_dict_results_are_accepted(questions, demo_db):
    subset = filter_questions(questions, ids=["q010"])
    engine = FakeEngine(demo_db, questions)

    def sync_engine(ctx):
        return asyncio.run(engine(ctx)).model_dump()

    async def call_in_thread(ctx):
        return await asyncio.to_thread(sync_engine, ctx)

    report = _run(subset, call_in_thread, demo_db)
    assert report["metrics"]["ex_count"] == 1


def test_ablation_only_passed_when_supported(questions, demo_db):
    subset = filter_questions(questions, ids=["q001"])
    engine = FakeEngine(demo_db, questions)
    seen = []

    async def with_hook(ctx, ablation=None):
        seen.append(ablation)
        return await engine(ctx)

    assert rb.supports_ablation(with_hook) and not rb.supports_ablation(engine.__call__)
    _run(subset, with_hook, demo_db, ablation={"few_shot": False})
    assert seen == [{"few_shot": False}]
    report = _run(subset, engine, demo_db, ablation={"few_shot": False})  # no hook: not passed, no crash
    assert report["meta"]["ablation_passed_to_engine"] is False


def test_demo_provider_costs_nothing(questions, demo_db):
    subset = filter_questions(questions, ids=["q001"])
    engine = FakeEngine(demo_db, questions, provider="demo", model="demo")
    report = _run(subset, engine, demo_db, llm=LLMSettings(provider="demo", model="demo"))
    assert report["metrics"]["cost_usd_total"] == 0


def test_pricing_table():
    assert price_for("anthropic", "claude-opus-5-5") == (4.0, 20.0)
    assert price_for("anthropic", "claude-sonnet-5-5") == (2.0, 10.0)
    assert price_for("anthropic", "claude-haiku-5-5") == (0.10, 0.50)
    assert price_for("anthropic", "claude-opus-5-5-20261001") == (4.0, 20.0)
    assert price_for("ollama", "qwen2.5-coder:3b") == (0.0, 0.0)
    assert price_for("demo", "demo") == (0.0, 0.0)
    assert price_for("anthropic", "some-other-model") is None
    assert cost_usd("anthropic", "claude-opus-5-5", 1_000_000, 1_000_000) == pytest.approx(24.0)
    assert cost_usd("anthropic", "claude-haiku-5-5", 2_000_000, 0) == pytest.approx(0.2)


def test_percentile():
    assert rb.percentile([], 50) is None
    assert rb.percentile([5], 90) == 5
    assert rb.percentile([1, 2, 3, 4], 50) == pytest.approx(2.5)
    assert rb.percentile(list(range(1, 11)), 90) == pytest.approx(9.1)


def test_resolve_llm_defaults():
    assert rb.resolve_llm("anthropic", None).model  # LLM_MODEL from env or the provider default
    assert rb.resolve_llm("ollama", "llama3").model == "llama3"
    assert rb.resolve_llm("demo", None).provider == "demo"
    with pytest.raises(ValueError):
        rb.resolve_llm("openai", None)


def test_report_files(questions, demo_db, tmp_path):
    subset = filter_questions(questions, ids=["q001", "q008"])
    report = _run(subset, FakeEngine(demo_db, questions, wrong={"q008"}), demo_db)
    json_path, md_path = rb.write_report(report, tmp_path, stem="t")
    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert data["metrics"]["ex_count"] == 1
    md = md_path.read_text(encoding="utf-8")
    assert "Execution Accuracy" in md and "## By language" in md and "q008" in md


def test_cli_main(monkeypatch, questions, demo_db, tmp_path, capsys):
    engine = FakeEngine(demo_db, questions, provider="demo", model="demo")
    monkeypatch.setattr(rb, "load_answer_fn", lambda: engine)
    code = rb.main(
        [
            "--provider",
            "demo",
            "--lang",
            "darija",
            "--limit",
            "3",
            "--db",
            str(demo_db),
            "--out",
            str(tmp_path),
            "--concurrency",
            "2",
        ]
    )
    assert code == 0
    files = sorted(p.suffix for p in tmp_path.iterdir())
    assert files == [".json", ".md"]
    out = capsys.readouterr().out
    assert "EX 100.0 % (3/3)" in out


def test_cli_reports_missing_engine(monkeypatch, demo_db, tmp_path):
    def missing():
        raise RuntimeError("AI engine not importable")

    monkeypatch.setattr(rb, "load_answer_fn", missing)
    assert rb.main(["--limit", "1", "--db", str(demo_db), "--out", str(tmp_path)]) == 3
    assert rb.main(["--ids", "q999", "--db", str(demo_db)]) == 2
