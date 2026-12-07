"""Semantic lint (fan-out, duplicate alias) and DB-error hints."""
import json
from pathlib import Path

import pytest

from app.ai.contracts import ColumnInfo, SchemaInfo, TableInfo
from app.ai.lint import error_hint, semantic_lint


def _schema() -> SchemaInfo:
    def col(name, fk=None):
        return ColumnInfo(name=name, type="INTEGER", foreign_key=fk)

    return SchemaInfo(dialect="sqlite", tables=[
        TableInfo(name="villes", columns=[col("id"), col("nom")]),
        TableInfo(name="clients", columns=[col("id"), col("nom"), col("ville_id", "villes.id")]),
        TableInfo(name="produits", columns=[col("id"), col("nom"), col("cout_unitaire_ht")]),
        TableInfo(name="ventes", columns=[col("id"), col("client_id", "clients.id"), col("ville_id", "villes.id"),
                                          col("montant_ht"), col("date_vente")]),
        TableInfo(name="lignes_vente", columns=[col("id"), col("vente_id", "ventes.id"),
                                                col("produit_id", "produits.id"), col("quantite"),
                                                col("montant_ht")]),
    ])


S = _schema()


@pytest.mark.parametrize("sql", [
    "SELECT SUM(v.montant_ht) FROM ventes v JOIN lignes_vente lv ON lv.vente_id = v.id",
    "SELECT p.nom, SUM(v.montant_ht) FROM ventes v JOIN lignes_vente lv ON lv.vente_id = v.id "
    "JOIN produits p ON p.id = lv.produit_id GROUP BY p.nom",
    "SELECT AVG(ventes.montant_ht) FROM ventes JOIN lignes_vente ON lignes_vente.vente_id = ventes.id",
    "SELECT COUNT(v.id) FROM ventes v JOIN lignes_vente lv ON lv.vente_id = v.id",
])
def test_fan_out_detected(sql):
    problems = semantic_lint(sql, "sqlite", S)
    assert problems and "Fan-out" in problems[0]


@pytest.mark.parametrize("sql", [
    "SELECT SUM(v.montant_ht) FROM ventes v JOIN villes vi ON vi.id = v.ville_id",
    "SELECT SUM(lv.montant_ht) FROM ventes v JOIN lignes_vente lv ON lv.vente_id = v.id",
    "SELECT SUM((lv.montant_ht - p.cout_unitaire_ht) * lv.quantite) FROM lignes_vente lv "
    "JOIN produits p ON p.id = lv.produit_id",
    "SELECT COUNT(DISTINCT v.id) FROM ventes v JOIN lignes_vente lv ON lv.vente_id = v.id",
    "SELECT SUM(CASE WHEN v.date_vente > '2025' THEN lv.montant_ht ELSE 0 END) FROM ventes v "
    "JOIN lignes_vente lv ON lv.vente_id = v.id",
    "SELECT SUM(t.m) FROM (SELECT v.id, v.montant_ht AS m FROM ventes v) t",
])
def test_no_false_positive(sql):
    assert semantic_lint(sql, "sqlite", S) == []


def test_duplicate_alias():
    problems = semantic_lint("SELECT v.nom FROM ventes v JOIN villes v ON v.id = v.ville_id", "sqlite", S)
    assert problems and "Alias 'v'" in problems[0]


def test_error_hint_names_owner_tables_and_alias():
    hint = error_hint("no such column: v.nom", "SELECT v.nom FROM ventes AS v", "sqlite", S)
    assert "villes" in hint and "alias 'v' refers to table 'ventes'" in hint


def test_gold_sql_has_no_false_positive():
    """Every reference query of the benchmark must pass the lint (it would trigger needless corrections)."""
    from app.config import get_settings

    path = Path(get_settings().benchmark_path)
    db = Path(get_settings().demo_database_path)
    if not path.exists() or not db.exists():
        pytest.skip("benchmark or demo DB missing")
    from app.ai import extract_schema
    from app.ai.contracts import DataSourceInfo

    schema = extract_schema(DataSourceInfo(id=1, name="demo", dialect="sqlite", url=f"sqlite:///{db.as_posix()}"))
    flagged = [q["id"] for q in map(json.loads, filter(str.strip, path.read_text(encoding="utf-8").splitlines()))
               if semantic_lint(q["gold_sql"], "sqlite", schema)]
    assert flagged == []


def test_missing_year_detected():
    from app.ai.lint import missing_literals

    sql = "SELECT SUM(montant_ht) FROM ventes WHERE strftime('%Y', date_vente) = '2025'"
    assert missing_literals("Et compare avec le T3 2024", sql)
    assert missing_literals("CA en 2025 ?", sql) == []
    assert missing_literals("CA par ville", sql) == []
    assert missing_literals("Top 10 produits", "SELECT 1 LIMIT 10") == []


def test_top_n_limit_mismatch():
    from app.ai.lint import missing_literals

    assert missing_literals("Top 10 des produits", "SELECT nom FROM produits LIMIT 5")
    assert missing_literals("Top 10 des produits", "SELECT nom FROM produits LIMIT 10") == []
    assert missing_literals("top 3 villes", "SELECT nom FROM villes LIMIT 1001") == []
