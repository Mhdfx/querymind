"""Semantic dictionary generation (F1.4): business descriptions of tables and columns.

LLM mode: one structured-output call. Demo mode / LLM failure: heuristic French descriptions from
names, types and sample values (validated=False either way: an admin reviews them)."""
from __future__ import annotations

import logging

from .contracts import DataSourceInfo, LLMSettings, SchemaInfo, TableDoc, TableInfo
from .llm import LLMError, get_provider, parse_json_object
from .prompts import DICT_JSON_SCHEMA, DICT_SYSTEM, dictionary_user_message

log = logging.getLogger("querymind.ai.dictionary")

_COL_HINTS = [
    ("id", "Identifiant unique"),
    ("nom", "Nom"), ("prenom", "Prénom"), ("email", "Adresse e-mail (donnée personnelle)"),
    ("telephone", "Numéro de téléphone (donnée personnelle)"), ("cin", "Numéro de CIN (donnée personnelle)"),
    ("date", "Date"), ("montant", "Montant en dirhams (MAD)"), ("prix", "Prix en dirhams (MAD)"),
    ("cout", "Coût en dirhams (MAD)"), ("quantite", "Quantité (unités)"), ("remise", "Remise en pourcentage"),
    ("statut", "Statut"), ("canal", "Canal de vente"), ("latitude", "Latitude GPS"),
    ("longitude", "Longitude GPS"), ("population", "Nombre d'habitants"), ("salaire", "Salaire mensuel (MAD)"),
    ("objectif", "Objectif (MAD)"), ("seuil", "Seuil d'alerte"), ("actif", "Indicateur actif (1) / inactif (0)"),
    ("marque", "Marque"), ("type", "Type / catégorie"),
]


def _heuristic_table(t: TableInfo) -> TableDoc:
    cols: dict[str, str] = {}
    for c in t.columns:
        n = c.name.lower()
        desc = None
        if c.foreign_key:
            desc = f"Référence vers {c.foreign_key}"
        else:
            for frag, d in _COL_HINTS:
                if n == frag or n.startswith(frag + "_") or n.endswith("_" + frag) or (len(frag) > 3 and frag in n):
                    desc = d
                    break
        desc = desc or c.name.replace("_", " ").capitalize()
        if c.sample_values and not c.primary_key and not c.foreign_key and "personnelle" not in desc:
            ex = ", ".join(str(v) for v in c.sample_values[:4])
            desc += f" (ex. : {ex})"
        cols[c.name] = desc
    rows = f" — {t.row_count} lignes" if t.row_count is not None else ""
    return TableDoc(description=f"Table « {t.name.replace('_', ' ')} »{rows}.", columns=cols, validated=False)


def heuristic_dictionary(schema: SchemaInfo) -> dict[str, TableDoc]:
    out: dict[str, TableDoc] = {}
    try:  # curated descriptions for the demo database when table names match
        from ..demo.metadata import TABLE_DESCRIPTIONS  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        TABLE_DESCRIPTIONS = {}  # noqa: N806
    for t in schema.tables:
        cur = TABLE_DESCRIPTIONS.get(t.name) if isinstance(TABLE_DESCRIPTIONS, dict) else None
        if isinstance(cur, dict) and cur.get("description"):
            cols = {c.name: str((cur.get("columns") or {}).get(c.name) or "") for c in t.columns}
            base = _heuristic_table(t)
            cols = {k: v or base.columns.get(k, "") for k, v in cols.items()}
            out[t.name] = TableDoc(description=str(cur["description"]), columns=cols, validated=False)
        else:
            out[t.name] = _heuristic_table(t)
    return out


async def generate_dictionary(ds: DataSourceInfo, schema: SchemaInfo, llm: LLMSettings) -> dict[str, TableDoc]:
    fallback = heuristic_dictionary(schema)
    provider = get_provider(llm)
    if provider is None:
        return fallback
    try:
        resp = await provider.complete(system_static=DICT_SYSTEM, messages=[
            {"role": "user", "content": dictionary_user_message(schema)}], max_tokens=8000,
            json_schema=DICT_JSON_SCHEMA, fast=True)
        data = parse_json_object(resp.text)
    except LLMError as e:
        log.warning("dictionary generation fell back to heuristics: %s", e)
        return fallback
    known = {t.name: t for t in schema.tables}
    out = dict(fallback)
    for item in data.get("tables") or []:
        name = str(item.get("name") or "")
        if name not in known:
            continue
        cols = {str(c.get("name")): str(c.get("description") or "") for c in item.get("columns") or []
                if str(c.get("name")) in {x.name for x in known[name].columns}}
        merged = {c.name: cols.get(c.name) or fallback[name].columns.get(c.name, "") for c in known[name].columns}
        out[name] = TableDoc(description=str(item.get("description") or fallback[name].description),
                             columns=merged, validated=False)
    return out
