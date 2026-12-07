"""benchmark/questions.jsonl and fewshot_seed.jsonl: shape, distribution, leakage, gold SQL validity."""

from __future__ import annotations

import json
from collections import Counter

import pytest

from app.ai.contracts import FewShotExample
from app.eval.dataset import (
    SHOWCASE_QUESTIONS,
    DatasetError,
    filter_questions,
    load_fewshot,
    load_questions,
    normalize_question,
    parse_question,
    select_examples,
)
from app.eval.validate_questions import validate


def test_benchmark_distribution(questions):
    assert len(questions) == 150
    assert Counter(q.lang for q in questions) == {"fr": 60, "en": 50, "darija": 40}
    diff = Counter(q.difficulty for q in questions)
    assert abs(diff["easy"] / 150 - 0.40) <= 0.05
    assert abs(diff["medium"] / 150 - 0.40) <= 0.05
    assert abs(diff["hard"] / 150 - 0.20) <= 0.05
    cats = Counter(q.category for q in questions)
    assert set(cats) == {"aggregation", "filter", "join", "time", "ranking", "followup"}
    assert len({q.id for q in questions}) == 150
    assert len({normalize_question(q.question) for q in questions}) == 150


def test_showcase_questions_verbatim(questions):
    texts = {q.question: q for q in questions}
    for s in SHOWCASE_QUESTIONS:
        assert s in texts
    seven = texts[SHOWCASE_QUESTIONS[6]]
    assert seven.category == "followup"
    assert seven.context_question == SHOWCASE_QUESTIONS[0]


def test_followups_have_resolvable_context(questions):
    texts = {q.question for q in questions}
    followups = [q for q in questions if q.category == "followup"]
    assert len(followups) >= 3
    for q in followups:
        assert q.context_question in texts


def test_contract_fields_on_every_line():
    from app.eval.dataset import benchmark_path

    for line in benchmark_path().read_text(encoding="utf-8").splitlines():
        obj = json.loads(line)
        assert {"id", "lang", "question", "gold_sql", "difficulty", "category", "order_matters"} <= set(obj)
        assert isinstance(obj["order_matters"], bool)


def test_fewshot_seed_is_disjoint_from_eval_set(questions):
    seed = load_fewshot()
    assert 25 <= len(seed) <= 40
    seed_texts = {normalize_question(e.question) for e in seed}
    showcase = {normalize_question(s) for s in SHOWCASE_QUESTIONS}
    assert showcase <= seed_texts
    eval_texts = {normalize_question(q.question) for q in questions}
    assert (seed_texts & eval_texts) == showcase


def test_all_gold_sql_valid_on_demo_db(demo_db):
    report = validate(db_path=demo_db)
    assert report.errors == []
    assert report.stats["total"] == 150


def test_validator_catches_broken_questions(tmp_path, demo_db):
    bad = [
        {
            "id": "b1",
            "lang": "fr",
            "question": "x1",
            "gold_sql": "SELECT nope FROM nowhere",
            "difficulty": "easy",
            "category": "filter",
            "order_matters": False,
        },
        {
            "id": "b2",
            "lang": "fr",
            "question": "x2",
            "gold_sql": "SELECT id FROM ventes WHERE 1 = 0",
            "difficulty": "easy",
            "category": "filter",
            "order_matters": False,
        },
        {
            "id": "b3",
            "lang": "en",
            "question": "x3",
            "gold_sql": "SELECT nom, prix_unitaire_ht FROM produits ORDER BY prix_unitaire_ht DESC LIMIT 5",
            "difficulty": "easy",
            "category": "ranking",
            "order_matters": True,
        },
        {
            "id": "b4",
            "lang": "en",
            "question": "x4",
            "gold_sql": "SELECT 1",
            "difficulty": "easy",
            "category": "followup",
            "order_matters": False,
            "context_question": "not in the file",
        },
    ]
    qpath = tmp_path / "q.jsonl"
    qpath.write_text("\n".join(json.dumps(b) for b in bad), encoding="utf-8")
    fpath = tmp_path / "f.jsonl"
    fpath.write_text(json.dumps({"question": "x1", "sql": "SELECT 1"}), encoding="utf-8")
    report = validate(qpath, fpath, demo_db)
    text = "\n".join(report.errors)
    assert "b1: gold SQL failed" in text
    assert "b2: gold SQL returns 0 rows" in text
    assert "b3: tie at LIMIT 5" in text
    assert "b4: context_question not found" in text
    assert "leakage, same question as eval b1" in text
    assert "showcase #1 missing" in text
    assert not report.ok


def test_parse_question_rejects_bad_lines():
    good = {
        "id": "x",
        "lang": "fr",
        "question": "q",
        "gold_sql": "SELECT 1",
        "difficulty": "easy",
        "category": "filter",
        "order_matters": False,
    }
    assert parse_question(good).id == "x"
    for key, value in [
        ("lang", "es"),
        ("difficulty", "trivial"),
        ("category", "misc"),
        ("order_matters", "no"),
    ]:
        with pytest.raises(DatasetError):
            parse_question({**good, key: value})
    with pytest.raises(DatasetError):
        parse_question({k: v for k, v in good.items() if k != "gold_sql"})
    with pytest.raises(DatasetError):
        parse_question({**good, "category": "followup"})  # followup without context


def test_duplicate_ids_rejected(tmp_path):
    line = {
        "id": "x",
        "lang": "fr",
        "question": "q",
        "gold_sql": "SELECT 1",
        "difficulty": "easy",
        "category": "filter",
        "order_matters": False,
    }
    p = tmp_path / "q.jsonl"
    p.write_text(json.dumps(line) + "\n" + json.dumps({**line, "question": "q2"}), encoding="utf-8")
    with pytest.raises(DatasetError, match="duplicate ids"):
        load_questions(p)


def test_filter_questions(questions):
    assert len(filter_questions(questions, langs=["darija"])) == 40
    assert [q.id for q in filter_questions(questions, ids=["q002", "q001"])] == ["q001", "q002"]
    assert len(filter_questions(questions, langs=["fr"], limit=5)) == 5
    hard_en = filter_questions(questions, langs=["en"], difficulties=["hard"])
    assert hard_en and all(q.lang == "en" and q.difficulty == "hard" for q in hard_en)


def test_select_examples_excludes_the_question_itself():
    pool = [
        FewShotExample(question="Top 10 des produits les plus vendus en 2025", sql="A"),
        FewShotExample(question="Top 10 des produits les plus vendus en 2024", sql="B"),
        FewShotExample(question="Stock total par entrepôt", sql="C"),
    ]
    got = select_examples("Top 10 des produits les plus vendus en 2025", pool, k=5)
    assert [e.sql for e in got] == ["B"]
    assert select_examples("anything", pool, k=0) == []
