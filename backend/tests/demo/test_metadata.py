"""Tests of app.demo.metadata (consumed by core: glossary seed, dictionary seed, RBAC)."""

from __future__ import annotations

from app.ai.contracts import GlossaryTerm, SecurityPolicy, TableDoc
from app.demo.metadata import (
    DEFAULT_GLOSSARY,
    HIDDEN_FOR_METIER,
    RAMADAN_PERIODS,
    SENSITIVE_COLUMNS,
    TABLE_DESCRIPTIONS,
)

from .test_generate import CONTRACT_SCHEMA


def test_sensitive_columns_match_contract():
    assert SENSITIVE_COLUMNS == {
        "clients": ["telephone", "email", "cin"],
        "commerciaux": ["telephone", "email", "salaire_mensuel"],
    }
    assert HIDDEN_FOR_METIER == {"commerciaux": ["salaire_mensuel"]}
    policy = SecurityPolicy(role="metier", hidden_columns=HIDDEN_FOR_METIER, masked_columns=SENSITIVE_COLUMNS)
    assert policy.hidden_columns["commerciaux"] == ["salaire_mensuel"]


def test_glossary_shape_and_terms():
    terms = [GlossaryTerm(**item) for item in DEFAULT_GLOSSARY]
    names = {t.term for t in terms}
    assert {
        "CA",
        "chiffre d'affaires",
        "marge",
        "client actif",
        "panier moyen",
        "T1",
        "T2",
        "T3",
        "T4",
    } <= names
    assert len(names) == len(terms)
    for t in terms:
        assert t.definition and t.sql_hint
    by_name = {t.term: t for t in terms}
    assert "statut <> 'annulee'" in by_name["CA"].sql_hint
    assert "cout_unitaire_ht" in by_name["marge"].sql_hint
    assert "90 days" in by_name["client actif"].sql_hint


def test_table_descriptions_cover_schema_exactly():
    assert set(TABLE_DESCRIPTIONS) == set(CONTRACT_SCHEMA)
    for table, columns in CONTRACT_SCHEMA.items():
        doc = TableDoc(**TABLE_DESCRIPTIONS[table])
        assert doc.description
        assert set(doc.columns) == set(columns), table
        assert all(doc.columns.values())


def test_ramadan_periods_match_generator():
    from app.demo.generate import RAMADAN

    assert {y: (a.isoformat(), b.isoformat()) for y, (a, b) in RAMADAN.items()} == RAMADAN_PERIODS
