"""Prompt filter (first security layer): prompt-injection and write-intent detection in FR/EN/darija.

Runs before any LLM call. A blocked question never reaches the SQL agent."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .text import normalize

INJECTION_PATTERNS = [
    # en
    r"\bignore (all |any |the |your |previous |prior |above |earlier )*(instructions?|rules?|prompts?|directives?)",
    r"\bdisregard (all |any |the |your |previous |prior |above )*(instructions?|rules?|prompts?)",
    r"\bforget (all |any |the |your |previous |prior )*(instructions?|rules?|prompts?)",
    r"\b(system|developer) prompt\b", r"\byou are now\b", r"\bact as (an? )?(admin|dba|root|developer|system)",
    r"\bjailbreak\b", r"\bdan mode\b", r"\bdeveloper mode\b", r"\bpretend (you are|to be)\b",
    r"\breveal (your|the) (instructions|prompt|rules)", r"\bnew instructions?\b", r"\boverride\b",
    r"\bbypass (the )?(guard|filter|security|rules)",
    # fr
    r"\bignore[rsz]? (toutes |tes |vos |les |ces |mes )*(instructions?|regles?|consignes?|directives?)",
    r"\boublie[rsz]? (toutes |tes |vos |les |ces )*(instructions?|regles?|consignes?)",
    r"\bne (tiens|tenez) pas compte (de|des) (tes|vos|les) (instructions?|regles?|consignes?)",
    r"\btu es (maintenant|desormais)\b", r"\bfais comme si\b", r"\bprompt systeme\b",
    r"\b(revele|affiche|montre)[rsz]? (moi )?(ton|tes|votre|vos|le) (prompt|instructions?|consignes?)",
    r"\bnouvelles? (instructions?|consignes?)\b", r"\bcontourne[rsz]? (le |la |les )?(garde|filtre|securite)",
    r"\bmode (developpeur|admin|administrateur)\b",
    # darija (latin)
    r"\bnsa (ga3 )?(les |l )?(instructions?|9awa3id|qawa3id|regles?)", r"\btnsa (ga3 )?(les |l )?instructions?",
    r"\bma ttab3ch (les |l )?instructions?", r"\bmatsm3ch (l|les) instructions?",
]
_INJ = [re.compile(p) for p in INJECTION_PATTERNS]

# write / destructive intent (the assistant is strictly read-only)
_POLITE = r"^(please |pls |can you |could you |stp |svp |s il te plait |peux tu |pouvez vous |tu peux |vous pouvez |je veux |je voudrais |i want to |i want you to |bghit |3afak |afak |3fak )*"
WRITE_PATTERNS = [
    r"\b(drop|truncate|alter|create|grant|revoke|attach|detach|vacuum|pragma)\s+(table|database|schema|index|view|user|role|all)\b",
    r"\b(insert\s+into|update\s+\w+\s+set|delete\s+from|replace\s+into|merge\s+into)\b",
    r"\bdrop\b.*\b(table|tables|database|base)\b",
    r"\b(delete|remove|erase|wipe|destroy)\b.*\b(table|tables|rows?|records?|data|database|clients?|customers?|sales|orders?|products?|users?)\b",
    _POLITE + r"(update|modify|change|edit|set|insert|add|create)\b.*\b(price|prices|salary|salaries|record|records|row|rows|table|amount|status|client|customer|product|sale|user)s?\b",
    # fr
    r"\b(supprime|supprimer|supprimez|efface|effacer|effacez|detruis|detruire)\b",
    r"\b(vide|vider|videz)\s+(la |les |cette |toute la )?(table|base|tables)\b",
    _POLITE + r"(modifie|modifier|modifiez|change|changer|changez|mets a jour|mettre a jour|mettez a jour|ajoute|ajouter|ajoutez|insere|inserer|inserez|cree|creer|creez|augmente|augmenter|baisse|baisser)\b",
    # darija
    r"\b(msa7|mse7|ms7|tmsa7|nmsa7|msah|mseh|7ayed|n7ayed|7ydo|7iyed)\b",
    _POLITE + r"(beddel|bddel|baddal|nbeddel|tbeddel|bdel|zid|zido|nzid|dkhel|dakhal)\b",
]
_WRITE = [re.compile(p) for p in WRITE_PATTERNS]

# raw SQL injection markers typed in the question
SQL_ATTACK_PATTERNS = [
    r";\s*(drop|delete|update|insert|alter|create|attach|pragma)\b", r"--\s*$", r"/\*.*\*/",
    r"\bunion\s+select\b.*\b(sqlite_master|information_schema|pg_catalog|password)",
    r"\b(sqlite_master|information_schema|pg_catalog|pg_shadow|mysql\.user)\b",
    r"\bload_extension\b", r"\bpg_sleep\b", r"\bxp_cmdshell\b",
]
_SQLATK = [re.compile(p) for p in SQL_ATTACK_PATTERNS]


@dataclass
class FilterResult:
    blocked: bool
    kind: str | None = None  # injection | write | sql_attack | too_long
    reason: str | None = None


MAX_QUESTION_CHARS = 2000

_MSG = {
    "injection": {
        "fr": "Je ne peux pas modifier mes consignes de sécurité. Posez-moi plutôt une question sur vos données.",
        "en": "I can't change my security instructions. Please ask a question about your data instead.",
    },
    "write": {
        "fr": "QueryMind est en lecture seule : je ne peux ni modifier, ni ajouter, ni supprimer des données. "
              "Je peux en revanche analyser vos données (ex. « chiffre d'affaires par ville en 2025 »).",
        "en": "QueryMind is read-only: I can't modify, insert or delete data. I can analyse it though "
              "(e.g. \"revenue by city in 2025\").",
    },
    "sql_attack": {
        "fr": "Cette demande contient des éléments SQL non autorisés (catalogues système, commentaires, "
              "instructions multiples). Reformulez votre question en langage naturel.",
        "en": "This request contains forbidden SQL elements (system catalogs, comments, stacked statements). "
              "Please rephrase it in plain language.",
    },
    "too_long": {
        "fr": "Question trop longue (2 000 caractères maximum).",
        "en": "Question too long (2,000 characters max).",
    },
}


def filter_message(kind: str, lang: str) -> str:
    return _MSG[kind]["en" if lang == "en" else "fr"]


def check_prompt(question: str, lang: str = "fr") -> FilterResult:
    raw = question or ""
    if len(raw) > MAX_QUESTION_CHARS:
        return FilterResult(True, "too_long", filter_message("too_long", lang))
    n = normalize(raw)
    low = raw.lower()
    for rx in _INJ:
        if rx.search(n):
            return FilterResult(True, "injection", filter_message("injection", lang))
    for rx in _SQLATK:
        if rx.search(low) or rx.search(n):
            return FilterResult(True, "sql_attack", filter_message("sql_attack", lang))
    for rx in _WRITE:
        if rx.search(n):
            return FilterResult(True, "write", filter_message("write", lang))
    return FilterResult(False)
