"""Benchmark files: ``benchmark/questions.jsonl`` (CONTRACT §7) and ``benchmark/fewshot_seed.jsonl``."""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from app.ai.contracts import FewShotExample
from app.config import get_settings

LANGS = ("fr", "en", "darija")
DIFFICULTIES = ("easy", "medium", "hard")
CATEGORIES = ("aggregation", "filter", "join", "time", "ranking", "followup")
REQUIRED_FIELDS = ("id", "lang", "question", "gold_sql", "difficulty", "category", "order_matters")

# The 7 showcase questions (frontend/src/lib/showcase.ts) — must appear verbatim in the benchmark.
SHOWCASE_QUESTIONS: tuple[str, ...] = (
    "Quel est le chiffre d'affaires par ville au 3e trimestre 2025 ?",
    "Top 10 des produits les plus vendus en 2025",
    "Monthly revenue trend in 2024",
    "Which sales rep had the highest revenue in 2025?",
    "chhal bi3na f Casablanca f 2025?",
    "achno homa les categories li jabo ktar CA?",
    "Et compare avec le T3 2024",
)


class DatasetError(ValueError):
    pass


@dataclass(frozen=True)
class BenchQuestion:
    id: str
    lang: str
    question: str
    gold_sql: str
    difficulty: str
    category: str
    order_matters: bool = False
    context_question: str | None = None  # follow-ups: the previous question of the conversation

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        if d["context_question"] is None:
            d.pop("context_question")
        return d


def benchmark_path() -> Path:
    return Path(get_settings().benchmark_path)


def fewshot_path() -> Path:
    return benchmark_path().parent / "fewshot_seed.jsonl"


def results_dir() -> Path:
    return benchmark_path().parent / "results"


def _read_jsonl(path: Path) -> list[tuple[int, dict[str, Any]]]:
    out: list[tuple[int, dict[str, Any]]] = []
    with path.open(encoding="utf-8") as f:
        for n, line in enumerate(f, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError as exc:
                raise DatasetError(f"{path.name}:{n}: invalid JSON ({exc})") from exc
            if not isinstance(obj, dict):
                raise DatasetError(f"{path.name}:{n}: expected a JSON object")
            out.append((n, obj))
    return out


def parse_question(obj: dict[str, Any], where: str = "") -> BenchQuestion:
    missing = [k for k in REQUIRED_FIELDS if k not in obj]
    if missing:
        raise DatasetError(f"{where}missing field(s) {missing}")
    if obj["lang"] not in LANGS:
        raise DatasetError(f"{where}bad lang {obj['lang']!r}")
    if obj["difficulty"] not in DIFFICULTIES:
        raise DatasetError(f"{where}bad difficulty {obj['difficulty']!r}")
    if obj["category"] not in CATEGORIES:
        raise DatasetError(f"{where}bad category {obj['category']!r}")
    if not isinstance(obj["order_matters"], bool):
        raise DatasetError(f"{where}order_matters must be a boolean")
    if not str(obj["question"]).strip() or not str(obj["gold_sql"]).strip():
        raise DatasetError(f"{where}empty question or gold_sql")
    ctx = obj.get("context_question")
    if obj["category"] == "followup" and not ctx:
        raise DatasetError(f"{where}followup question without context_question")
    return BenchQuestion(
        id=str(obj["id"]),
        lang=obj["lang"],
        question=str(obj["question"]),
        gold_sql=str(obj["gold_sql"]),
        difficulty=obj["difficulty"],
        category=obj["category"],
        order_matters=obj["order_matters"],
        context_question=ctx or None,
    )


def load_questions(path: Path | str | None = None) -> list[BenchQuestion]:
    path = Path(path) if path else benchmark_path()
    questions = [parse_question(obj, f"{path.name}:{n}: ") for n, obj in _read_jsonl(path)]
    ids = [q.id for q in questions]
    dup = {i for i in ids if ids.count(i) > 1}
    if dup:
        raise DatasetError(f"duplicate ids: {sorted(dup)}")
    return questions


def load_fewshot(path: Path | str | None = None) -> list[FewShotExample]:
    path = Path(path) if path else fewshot_path()
    if not path.exists():
        return []
    out = []
    for n, obj in _read_jsonl(path):
        q, s = obj.get("question"), obj.get("sql")
        if not q or not s:
            raise DatasetError(f"{path.name}:{n}: expected {{question, sql}}")
        out.append(FewShotExample(question=q, sql=s))
    return out


def filter_questions(
    questions: list[BenchQuestion],
    *,
    langs: list[str] | None = None,
    ids: list[str] | None = None,
    difficulties: list[str] | None = None,
    categories: list[str] | None = None,
    limit: int | None = None,
) -> list[BenchQuestion]:
    out = questions
    if ids:
        wanted = set(ids)
        out = [q for q in out if q.id in wanted]
    if langs:
        out = [q for q in out if q.lang in langs]
    if difficulties:
        out = [q for q in out if q.difficulty in difficulties]
    if categories:
        out = [q for q in out if q.category in categories]
    if limit is not None and limit >= 0:
        out = out[:limit]
    return out


# ---------------------------------------------------------------- few-shot selection (no leakage)

_STOP = {
    "le", "la", "les", "de", "des", "du", "un", "une", "et", "en", "par", "pour", "dans", "sur", "au",
    "aux", "the", "of", "by", "in", "on", "a", "an", "and", "to", "for", "is", "what", "quel", "quelle",
    "quels", "quelles", "est", "qui", "que", "dyal", "f", "l", "d", "w", "li",
}  # fmt: skip


def normalize_question(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return " ".join(re.findall(r"[a-z0-9]+", text))


def _tokens(text: str) -> set[str]:
    return {t for t in normalize_question(text).split() if len(t) > 1 and t not in _STOP}


def select_examples(question: str, pool: list[FewShotExample], k: int = 5) -> list[FewShotExample]:
    """Top-k most similar few-shot examples (Jaccard on tokens), the same as core's retrieval.

    The question itself is always excluded from the pool (leave-one-out) so the benchmark never
    hands the model its own gold answer."""
    if k <= 0 or not pool:
        return []
    target = normalize_question(question)
    q = _tokens(question)
    scored = []
    for i, ex in enumerate(pool):
        if normalize_question(ex.question) == target:
            continue
        t = _tokens(ex.question)
        score = len(q & t) / len(q | t) if q and t else 0.0
        if score > 0:
            scored.append((-score, i, ex))
    scored.sort(key=lambda s: (s[0], s[1]))
    return [ex for _, _, ex in scored[:k]]
