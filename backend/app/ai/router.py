"""Router agent (rule layer): language detection + intent (data | off_topic | clarification | greeting).

Rules are deterministic and cheap. In LLM mode, uncertain cases go to the SQL agent whose JSON
answer carries the final intent; in demo mode the rules decide."""
from __future__ import annotations

from dataclasses import dataclass, field

from .contracts import GlossaryTerm, SchemaInfo, Turn
from .text import (
    STOPWORDS,
    answer_language,
    concepts_of,
    content_tokens,
    detect_language,
    normalize,
    quarters_of,
    tokens,
    years_of,
)

GREETINGS = {
    "bonjour", "bonsoir", "salut", "coucou", "hello", "hi", "hey", "salam", "slm", "salamo", "alaykom",
    "alikoum", "aleykoum", "alaykoum", "labas", "lbas", "cv", "merci", "thanks", "thank", "you", "mrhba",
    "marhba", "ahlan", "sbah", "lkhir", "lkhit", "msa", "good", "morning", "evening", "afternoon", "yo",
    "comment", "ca", "va", "vas", "tu", "how", "are", "bien", "chokran", "choukran", "shukran", "bslama",
    "bye", "aurevoir", "au", "revoir", "ok", "okay", "wa", "kidayr", "kidayra", "ki", "dayr", "kayn", "chi",
    "jdid", "qui", "es", "who", "what", "can", "do", "que", "peux", "faire", "sais",
}
GREETING_CORE = {"bonjour", "bonsoir", "salut", "coucou", "hello", "hi", "hey", "salam", "slm", "salamo",
                 "labas", "merci", "thanks", "mrhba", "marhba", "ahlan", "sbah", "chokran", "choukran",
                 "shukran", "kidayr", "bye", "aurevoir"}

OFF_TOPIC_WORDS = {
    "meteo", "weather", "temperature", "pluie", "rain", "jaw", "ljaw", "taqs", "chta", "blague", "joke",
    "nokta", "recette", "recipe", "cuisine", "football", "foot", "match", "botola", "raja", "wydad",
    "politique", "politics", "president", "election", "capitale", "capital", "film", "movie", "serie",
    "chanson", "song", "musique", "music", "poeme", "poem", "horoscope", "amour", "love", "religion",
    "histoire", "history", "biologie", "physique", "medecin", "doctor", "maladie", "covid", "voyage",
    "hotel", "vol", "flight", "traduire", "translate", "traduction", "code", "python", "javascript",
    "devoir", "homework", "dissertation", "essay", "bitcoin", "crypto", "bourse",
}

# concepts that by themselves do not point to any data
GENERIC_CONCEPTS = {"groupby", "top", "bottom", "nombre", "annee", "mois", "jour", "trimestre", "compare",
                    "evolution", "repartition", "moyenne"}
MEASURE_CONCEPTS = {"ca", "quantite", "nombre", "moyenne", "marge", "top", "bottom", "evolution", "compare",
                    "repartition", "prix", "cout", "remise"}


@dataclass
class RouteDecision:
    intent: str  # data | off_topic | clarification | greeting
    language: str
    answer_lang: str
    certain: bool = True
    message: str | None = None
    examples: list[str] = field(default_factory=list)
    schema_hits: int = 0


def _schema_vocab(schema: SchemaInfo | None, glossary: list[GlossaryTerm] | None) -> set[str]:
    vocab: set[str] = set()
    if schema is not None:
        for t in schema.tables:
            vocab.update(p for p in normalize(t.name).replace("_", " ").split() if len(p) > 2)
            for c in t.columns:
                vocab.update(p for p in normalize(c.name).replace("_", " ").split() if len(p) > 2)
                for v in c.sample_values[:30]:
                    if isinstance(v, str) and 2 < len(v) < 40:
                        vocab.add(normalize(v))
                        vocab.update(p for p in normalize(v).split() if len(p) > 3)
    for g in glossary or []:
        vocab.add(normalize(g.term))
    vocab -= {"nom", "date", "type", "actif"}
    return vocab


def schema_hits(question: str, schema: SchemaInfo | None, glossary: list[GlossaryTerm] | None) -> int:
    vocab = _schema_vocab(schema, glossary)
    if not vocab:
        return 0
    n = " " + normalize(question) + " "
    toks = content_tokens(question)
    hits = sum(1 for t in toks if t in vocab or (t + "s") in vocab)
    hits += sum(1 for v in vocab if " " in v and f" {v} " in n)
    return hits


def _examples(lang: str) -> list[str]:
    from .llm.demo_data import EXAMPLE_QUESTIONS_EN, EXAMPLE_QUESTIONS_FR

    return list(EXAMPLE_QUESTIONS_EN if lang == "en" else EXAMPLE_QUESTIONS_FR)


def greeting_message(lang: str) -> str:
    ex = _examples(lang)
    if lang == "en":
        return ("Hello! I'm QueryMind, your data assistant. Ask me a business question in English, French "
                "or darija and I'll query the database for you. For example: « " + ex[0] + " ».")
    if lang == "darija":
        return ("Salam! Ana QueryMind, l'assistant dyal les données. Swelni b darija, b français wla "
                "b english, b7al : « " + ex[0] + " ».")
    return ("Bonjour ! Je suis QueryMind, votre assistant d'analyse de données. Posez-moi une question "
            "métier en français, en anglais ou en darija, par exemple : « " + ex[0] + " ».")


def off_topic_message(lang: str) -> str:
    ex = _examples(lang)
    if lang == "en":
        return ("I'm specialised in analysing your business data, so I can't help with that. "
                "Try for instance: « " + ex[0] + " » or « " + ex[1] + " ».")
    return ("Je suis spécialisé dans l'analyse de vos données d'entreprise et ne peux pas répondre à cette "
            "question. Essayez par exemple : « " + ex[0] + " » ou « " + ex[1] + " ».")


def clarification_message(lang: str, kind: str = "ventes") -> str:
    if lang == "en":
        if kind == "ventes":
            return ("Do you mean sales in quantity (units sold) or in revenue (MAD)? "
                    "And over which period or breakdown (by city, product, month…)?")
        return "Could you be more specific (metric, period, breakdown)?"
    if kind == "ventes":
        return ("Souhaitez-vous les ventes en quantité (unités vendues) ou en chiffre d'affaires (en dirhams) ? "
                "Et sur quelle période ou par quel axe (ville, produit, mois…) ?")
    return "Pouvez-vous préciser votre question (indicateur, période, axe d'analyse) ?"


def is_greeting(question: str) -> bool:
    toks = tokens(question)
    if not toks or len(toks) > 7:
        return False
    return any(t in GREETING_CORE for t in toks) and all(t in GREETINGS or t in STOPWORDS for t in toks)


def route_rules(
    question: str,
    history: list[Turn] | None = None,
    schema: SchemaInfo | None = None,
    glossary: list[GlossaryTerm] | None = None,
) -> RouteDecision:
    lang = detect_language(question)
    if history and len(tokens(question)) <= 6:
        # short follow-ups ("et en 2024 ?") inherit the conversation language when ambiguous
        prev_lang = detect_language(history[-1].question)
        if prev_lang != lang and lang == "fr" and not any(ch in question for ch in "éèàçù"):
            lang = prev_lang if prev_lang != "darija" else lang
    alang = answer_language(lang, question)
    if is_greeting(question):
        return RouteDecision("greeting", lang, alang, True, greeting_message(alang), _examples(alang))

    concepts = concepts_of(question)
    data_concepts = concepts - GENERIC_CONCEPTS
    hits = schema_hits(question, schema, glossary)
    toks = content_tokens(question)
    off_words = {t for t in toks if t in OFF_TOPIC_WORDS}
    has_time = bool(years_of(question) or quarters_of(question))
    followup = bool(history) and any(t.sql for t in history)

    if off_words and not data_concepts:
        return RouteDecision("off_topic", lang, alang, True, off_topic_message(alang), _examples(alang), hits)

    # « les ventes » alone: quantity or revenue? which period/axis?
    if (
        data_concepts <= {"vente"} and "vente" in concepts
        and not (concepts & MEASURE_CONCEPTS)
        and len(toks - {"vente", "sale", "ventes", "sales"}) == 0
        and not followup
    ):
        return RouteDecision("clarification", lang, alang, True, clarification_message(alang, "ventes"),
                             _examples(alang), hits)

    if not data_concepts and hits == 0 and not has_time and not followup:
        # nothing in the question relates to the data: off-topic (LLM may still decide otherwise)
        return RouteDecision("off_topic", lang, alang, False, off_topic_message(alang), _examples(alang), hits)

    return RouteDecision("data", lang, alang, True, None, [], hits)
