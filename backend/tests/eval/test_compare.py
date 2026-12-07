"""Comparative study (spec §6.4) with fake engines, with and without an ablation hook."""

from __future__ import annotations

import asyncio

from app.eval import compare
from app.eval.dataset import filter_questions

from .conftest import FakeEngine

IDS = ["q001", "q002", "q003", "q005", "q008", "q016"]


def test_parse_provider_spec():
    assert compare.parse_provider_spec("anthropic") == ("anthropic", None)
    assert compare.parse_provider_spec("ollama:qwen2.5-coder:7b") == ("ollama", "qwen2.5-coder:7b")


def test_study_without_engine_hook(questions, demo_db, tmp_path):
    subset = filter_questions(questions, ids=IDS)
    engine = FakeEngine(demo_db, questions, corrected={"q002"}, errors={"q008"})
    study = asyncio.run(
        compare.run_study(
            subset,
            questions,
            providers=[("anthropic", None), ("ollama", None)],
            answer_fn=engine,
            db_path=str(demo_db),
        )
    )
    assert study["meta"]["engine_ablation_hook"] is False
    assert [r["config"] for r in study["providers"]] == [
        "anthropic/claude-opus-5-5",
        "ollama/qwen2.5-coder:3b",
    ]
    methods = {r["config"]: r["method"] for r in study["prompting"]}
    assert methods == {"simple prompt": "emulated", "RAG on schema": "run", "RAG + dynamic few-shot": "run"}
    no_corr, with_corr = study["correction"]
    assert no_corr["method"] == "derived"
    assert with_corr["metrics"]["ex_count"] == 5
    assert no_corr["metrics"]["ex_count"] == 4  # q002 only succeeded after a correction
    assert set(study["language"]["anthropic/claude-opus-5-5"]) == {"fr", "en", "darija"}
    # emulated simple prompt really strips few-shot, glossary and dictionary
    assert any(c.examples == [] and c.glossary == [] and c.dictionary == {} for c in engine.contexts)
    json_path, md_path = compare.write_study(study, tmp_path)
    md = md_path.read_text(encoding="utf-8")
    assert "Simple prompt vs RAG" in md and "emulated" in md and "derived" in md
    assert json_path.exists()


def test_study_with_engine_hook(questions, demo_db):
    subset = filter_questions(questions, ids=IDS[:2])
    engine = FakeEngine(demo_db, questions)
    seen = []

    async def hooked(ctx, ablation=None):
        seen.append(dict(ablation or {}))
        return await engine(ctx)

    study = asyncio.run(
        compare.run_study(
            subset, questions, providers=[("demo", None)], answer_fn=hooked, db_path=str(demo_db)
        )
    )
    assert study["meta"]["engine_ablation_hook"] is True
    assert {r["method"] for r in study["prompting"]} == {"run"}
    assert study["correction"][0]["method"] == "run"
    assert compare.SIMPLE_PROMPT in seen and compare.SCHEMA_RAG in seen
    assert compare.NO_CORRECTION in seen and compare.FULL in seen


def test_derived_no_correction():
    recs = [
        {
            "ex": True,
            "ex_first_attempt": True,
            "ex_relaxed": True,
            "valid_sql": True,
            "valid_sql_first_attempt": True,
            "attempts": 1,
            "latency_ms": 10,
            "tokens": {"input": 1, "output": 1},
            "cost_usd": 0.0,
            "status": "ok",
        },
        {
            "ex": True,
            "ex_first_attempt": False,
            "ex_relaxed": True,
            "valid_sql": True,
            "valid_sql_first_attempt": False,
            "attempts": 2,
            "latency_ms": 20,
            "tokens": {"input": 1, "output": 1},
            "cost_usd": 0.0,
            "status": "ok",
        },
    ]
    m = compare.derived_no_correction(recs)
    assert m["ex"] == 0.5 and m["valid_sql_rate"] == 0.5 and m["self_correction_gain"] == 0.0
