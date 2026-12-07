"""Schema agent: schema linking.

Accent-insensitive lexical scoring of each table against the question, using table/column names,
the semantic dictionary, the business glossary, sample values and a FR/EN/darija synonym map
(text.CONCEPTS), then FK neighbours. Small schemas (<= SMALL_SCHEMA tables) are kept whole but
ranked; bigger ones are cut to the top-k + FK neighbours."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .contracts import GlossaryTerm, SchemaInfo, SecurityPolicy, TableDoc, TableInfo, Turn
from .text import concepts_of, content_tokens, normalize

SMALL_SCHEMA = 15
TOP_K = 6

# concept -> column-name fragments that carry it (generic, not tied to the demo DB)
CONCEPT_COLUMNS: dict[str, tuple[str, ...]] = {
    "ca": ("montant", "amount", "revenue", "total", "ca", "chiffre", "prix"),
    "vente": ("vente", "sale", "order", "commande", "montant"),
    "quantite": ("quantite", "quantity", "qty", "qte"),
    "ville": ("ville", "city", "latitude", "longitude"),
    "region": ("region",),
    "produit": ("produit", "product", "article", "item"),
    "client": ("client", "customer"),
    "commercial": ("commercial", "rep", "vendeur", "seller", "employe"),
    "categorie": ("categorie", "category", "famille"),
    "marque": ("marque", "brand"),
    "stock": ("stock", "quantite", "seuil", "entrepot", "warehouse"),
    "mois": ("date",), "annee": ("date",), "trimestre": ("date",), "jour": ("date",), "evolution": ("date",),
    "marge": ("cout", "cost", "prix", "remise"),
    "canal": ("canal", "channel"),
    "statut": ("statut", "status"),
    "type_client": ("type_client", "type"),
    "objectif": ("objectif", "target"),
    "prix": ("prix", "price"),
    "cout": ("cout", "cost"),
    "remise": ("remise", "discount"),
    "population": ("population",),
    "moyenne": ("montant", "amount"),
    "salaire": ("salaire", "salary"),
    "actif": ("actif", "active"),
}


@dataclass
class LinkedSchema:
    tables: list[str]  # ranked, selected tables (allowed for the role)
    scores: dict[str, float] = field(default_factory=dict)
    reasons: dict[str, list[str]] = field(default_factory=dict)


def _name_parts(name: str) -> set[str]:
    parts = {p for p in normalize(name.replace("_", " ")).split() if len(p) > 1}
    stems = {p[:-1] for p in parts if len(p) > 4 and p.endswith("s")}
    return parts | stems | {normalize(name)}


def _table_concepts(t: TableInfo, doc: TableDoc | None) -> set[str]:
    out = concepts_of(t.name.replace("_", " "))
    if doc and doc.description:
        out |= concepts_of(doc.description) & {"vente", "produit", "client", "commercial", "ville", "region",
                                               "categorie", "stock"}
    return out


def _fk_graph(schema: SchemaInfo) -> dict[str, set[str]]:
    g: dict[str, set[str]] = {t.name: set() for t in schema.tables}
    for t in schema.tables:
        for c in t.columns:
            if c.foreign_key:
                ref = c.foreign_key.split(".", 1)[0]
                if ref in g:
                    g[t.name].add(ref)
                    g[ref].add(t.name)
    return g


def _connect(selected: list[str], graph: dict[str, set[str]]) -> list[str]:
    """Add the intermediate tables needed to join the selected tables (BFS shortest paths)."""
    out = list(selected)
    if len(selected) < 2:
        return out
    anchor = selected[0]
    for target in selected[1:]:
        prev: dict[str, str | None] = {anchor: None}
        queue = [anchor]
        while queue and target not in prev:
            cur = queue.pop(0)
            for nb in sorted(graph.get(cur, ())):
                if nb not in prev:
                    prev[nb] = cur
                    queue.append(nb)
        node = prev.get(target) if target in prev else None
        while node is not None and node != anchor:
            if node not in out:
                out.append(node)
            node = prev.get(node)
    return out


def link_schema(
    question: str,
    schema: SchemaInfo,
    dictionary: dict[str, TableDoc] | None = None,
    glossary: list[GlossaryTerm] | None = None,
    history: list[Turn] | None = None,
    policy: SecurityPolicy | None = None,
    top_k: int = TOP_K,
) -> LinkedSchema:
    dictionary = dictionary or {}
    allowed = {t.lower() for t in policy.allowed_tables} if policy and policy.allowed_tables is not None else None
    tables = [t for t in schema.tables if allowed is None or t.name.lower() in allowed]
    q_norm = " " + normalize(question) + " "
    q_concepts = concepts_of(question)
    q_toks = content_tokens(question)
    hist_text = " ".join(t.question for t in (history or [])[-2:])
    hist_sql = " ".join((t.sql or "") for t in (history or [])[-2:]).lower()

    # glossary terms present in the question -> tables cited in their SQL hint / definition
    gloss_tables: dict[str, list[str]] = {}
    for g in glossary or []:
        term = normalize(g.term)
        if term and f" {term} " in q_norm:
            blob = ((g.sql_hint or "") + " " + g.definition).lower()
            for t in tables:
                if re.search(rf"\b{re.escape(t.name.lower())}\b", blob):
                    gloss_tables.setdefault(t.name, []).append(g.term)

    scores: dict[str, float] = {}
    reasons: dict[str, list[str]] = {}
    for t in tables:
        doc = dictionary.get(t.name)
        s = 0.0
        why: list[str] = []
        tparts = _name_parts(t.name)
        if q_toks & tparts:
            s += 3.0
            why.append("nom de table")
        tc = _table_concepts(t, doc) & q_concepts
        if tc:
            s += 3.0 * len(tc)
            why.append("synonyme:" + ",".join(sorted(tc)))
        col_hits = 0
        for c in t.columns:
            cparts = _name_parts(c.name)
            if q_toks & cparts:
                col_hits += 1
            for concept in q_concepts:
                if any(frag in normalize(c.name) for frag in CONCEPT_COLUMNS.get(concept, ())):
                    col_hits += 0.5
                    break
            for v in c.sample_values[:30]:
                if isinstance(v, str) and len(v) > 2 and f" {normalize(v)} " in q_norm:
                    s += 2.5
                    why.append(f"valeur:{v}")
                    break
        if col_hits:
            s += min(col_hits, 4)
            why.append("colonnes")
        if doc:
            words = content_tokens(doc.description + " " + " ".join(doc.columns.values()))
            overlap = len(q_toks & words)
            if overlap:
                s += min(0.5 * overlap, 2.0)
                why.append("dictionnaire")
        if t.name in gloss_tables:
            s += 3.0
            why.append("glossaire:" + ",".join(gloss_tables[t.name]))
        if hist_sql and re.search(rf"\b{re.escape(t.name.lower())}\b", hist_sql):
            s += 1.0
            why.append("historique")
        elif hist_text and (content_tokens(hist_text) & tparts):
            s += 0.5
        scores[t.name] = round(s, 2)
        reasons[t.name] = why

    ranked = sorted(tables, key=lambda t: (-scores[t.name], -(t.row_count or 0), t.name))
    names = [t.name for t in ranked]
    if len(tables) <= SMALL_SCHEMA:
        selected = names
    else:
        top = [n for n in names if scores[n] > 0][:top_k] or names[:top_k]
        graph = _fk_graph(schema)
        selected = _connect(top, graph)
        for n in list(top):  # 1-hop FK neighbours of the top tables (lookup tables)
            for nb in sorted(graph.get(n, ())):
                if nb not in selected and len(selected) < top_k + 4 and scores.get(nb, 0) > 0:
                    selected.append(nb)
        if allowed is not None:
            selected = [n for n in selected if n.lower() in allowed]
    return LinkedSchema(tables=selected, scores=scores, reasons=reasons)
