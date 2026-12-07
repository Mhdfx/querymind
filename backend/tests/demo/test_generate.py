"""Tests of the demo database generator against CONTRACT.md §3."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

import pytest

from app.demo import generate
from app.demo.generate import TABLES, build_demo_db, ensure_demo_db, generate_rows, main, row_counts

from .conftest import scalar

# CONTRACT.md §3 — exact table and column names, in order.
CONTRACT_SCHEMA: dict[str, list[str]] = {
    "regions": ["id", "nom"],
    "villes": ["id", "nom", "region_id", "latitude", "longitude", "population"],
    "categories": ["id", "nom"],
    "produits": ["id", "nom", "categorie_id", "marque", "prix_unitaire_ht", "cout_unitaire_ht", "actif"],
    "clients": ["id", "nom", "type_client", "ville_id", "telephone", "email", "cin", "date_inscription"],
    "commerciaux": [
        "id",
        "nom",
        "prenom",
        "ville_id",
        "telephone",
        "email",
        "date_embauche",
        "objectif_mensuel_ht",
        "salaire_mensuel",
    ],
    "entrepots": ["id", "nom", "ville_id"],
    "stocks": ["id", "produit_id", "entrepot_id", "quantite", "seuil_alerte", "date_maj"],
    "ventes": ["id", "date_vente", "client_id", "commercial_id", "ville_id", "canal", "statut", "montant_ht"],
    "lignes_vente": [
        "id",
        "vente_id",
        "produit_id",
        "quantite",
        "prix_unitaire_ht",
        "remise_pct",
        "montant_ht",
    ],
}

FOREIGN_KEYS = [
    ("villes", "region_id", "regions"),
    ("produits", "categorie_id", "categories"),
    ("clients", "ville_id", "villes"),
    ("commerciaux", "ville_id", "villes"),
    ("entrepots", "ville_id", "villes"),
    ("stocks", "produit_id", "produits"),
    ("stocks", "entrepot_id", "entrepots"),
    ("ventes", "client_id", "clients"),
    ("ventes", "commercial_id", "commerciaux"),
    ("ventes", "ville_id", "villes"),
    ("lignes_vente", "vente_id", "ventes"),
    ("lignes_vente", "produit_id", "produits"),
]

NOT_CANCELLED = "statut <> 'annulee'"


# ---------- schema ----------


def test_schema_matches_contract(con):
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert set(CONTRACT_SCHEMA) <= tables
    assert set(TABLES) == set(CONTRACT_SCHEMA)
    for table, columns in CONTRACT_SCHEMA.items():
        info = con.execute(f"PRAGMA table_info({table})").fetchall()
        assert [c[1] for c in info] == columns, table
        pk = [c[1] for c in info if c[5]]
        assert pk == ["id"], table


def test_declared_foreign_keys(con):
    for table, column, target in FOREIGN_KEYS:
        fks = {(r[3], r[2], r[4]) for r in con.execute(f"PRAGMA foreign_key_list({table})")}
        assert (column, target, "id") in fks, (table, column)


def test_indexes_on_foreign_keys_and_date(con):
    indexed: set[tuple[str, str]] = set()
    for name, table in con.execute("SELECT name, tbl_name FROM sqlite_master WHERE type = 'index'"):
        for row in con.execute(f"PRAGMA index_info('{name}')"):
            indexed.add((table, row[2]))
    assert ("ventes", "date_vente") in indexed
    for table, column, _target in FOREIGN_KEYS:
        assert (table, column) in indexed, (table, column)


# ---------- volumes ----------


def test_row_counts(demo_build, con):
    path, counts = demo_build
    assert counts == row_counts(path)
    assert counts["regions"] == 12
    assert 24 <= counts["villes"] <= 30
    assert counts["categories"] >= 8
    assert 130 <= counts["produits"] <= 170
    assert counts["clients"] == 1500
    assert 28 <= counts["commerciaux"] <= 32
    assert counts["entrepots"] == 8
    assert counts["stocks"] == counts["produits"] * counts["entrepots"]
    assert 32_000 <= counts["ventes"] <= 38_000
    assert counts["lignes_vente"] >= 80_000
    assert sum(counts.values()) >= 100_000


def test_lines_per_sale(con):
    lo, hi = con.execute(
        "SELECT MIN(n), MAX(n) FROM (SELECT COUNT(*) n FROM lignes_vente GROUP BY vente_id)"
    ).fetchone()
    assert (lo, hi) == (1, 5)
    # every sale has at least one line
    assert scalar(con, "SELECT COUNT(*) FROM ventes WHERE id NOT IN (SELECT vente_id FROM lignes_vente)") == 0


# ---------- money consistency ----------


def test_vente_amount_equals_sum_of_lines(con):
    bad = scalar(
        con,
        """
        SELECT COUNT(*) FROM ventes v
        JOIN (SELECT vente_id, SUM(montant_ht) s FROM lignes_vente GROUP BY vente_id) l ON l.vente_id = v.id
        WHERE abs(v.montant_ht - round(l.s, 2)) > 0.001""",
    )
    assert bad == 0


def test_line_amount_formula_matches_sql_round(con):
    bad = scalar(
        con,
        """
        SELECT COUNT(*) FROM lignes_vente
        WHERE montant_ht <> round(quantite * prix_unitaire_ht * (1 - remise_pct / 100.0), 2)""",
    )
    assert bad == 0


def test_prices_and_costs_make_sense(con):
    assert (
        scalar(
            con,
            "SELECT COUNT(*) FROM produits WHERE cout_unitaire_ht >= prix_unitaire_ht OR cout_unitaire_ht <= 0",
        )
        == 0
    )
    assert scalar(con, "SELECT COUNT(*) FROM lignes_vente WHERE quantite <= 0 OR prix_unitaire_ht <= 0") == 0
    assert scalar(con, "SELECT COUNT(*) FROM lignes_vente WHERE remise_pct < 0 OR remise_pct > 15") == 0
    # appliances cost more than food
    food, appliance = (
        scalar(
            con,
            "SELECT AVG(p.prix_unitaire_ht) FROM produits p JOIN categories c ON c.id = p.categorie_id "
            "WHERE c.nom = ?",
            (name,),
        )
        for name in ("Alimentation", "Électroménager")
    )
    assert appliance > 20 * food
    assert scalar(con, "SELECT COUNT(*) FROM produits WHERE actif = 0") >= 1


# ---------- referential integrity & domains ----------


def test_foreign_key_integrity(con):
    assert con.execute("PRAGMA foreign_key_check").fetchall() == []
    for table, column, target in FOREIGN_KEYS:
        orphans = scalar(
            con,
            f"SELECT COUNT(*) FROM {table} t LEFT JOIN {target} x ON x.id = t.{column} WHERE x.id IS NULL",
        )
        assert orphans == 0, (table, column)


def test_enumerations(con):
    assert {r[0] for r in con.execute("SELECT DISTINCT canal FROM ventes")} == {
        "magasin",
        "en_ligne",
        "grossiste",
    }
    assert {r[0] for r in con.execute("SELECT DISTINCT statut FROM ventes")} == {
        "livree",
        "annulee",
        "en_cours",
    }
    assert {r[0] for r in con.execute("SELECT DISTINCT type_client FROM clients")} == {
        "particulier",
        "entreprise",
        "revendeur",
    }
    assert {r[0] for r in con.execute("SELECT DISTINCT actif FROM produits")} <= {0, 1}


def test_dates_in_period_and_iso(con):
    lo, hi = con.execute("SELECT MIN(date_vente), MAX(date_vente) FROM ventes").fetchone()
    assert lo >= "2023-01-01" and hi <= "2025-12-31"
    assert lo <= "2023-01-03" and hi >= "2025-12-29"
    assert (
        scalar(
            con,
            "SELECT COUNT(*) FROM ventes WHERE date(date_vente) IS NULL OR date(date_vente) <> date_vente",
        )
        == 0
    )
    # a sale never precedes the client's registration
    assert (
        scalar(
            con,
            "SELECT COUNT(*) FROM ventes v JOIN clients c ON c.id = v.client_id "
            "WHERE v.date_vente < c.date_inscription",
        )
        == 0
    )


def test_status_shares(con):
    total = scalar(con, "SELECT COUNT(*) FROM ventes")
    cancelled = scalar(con, "SELECT COUNT(*) FROM ventes WHERE statut = 'annulee'") / total
    pending = scalar(con, "SELECT COUNT(*) FROM ventes WHERE statut = 'en_cours'") / total
    assert 0.025 <= cancelled <= 0.06
    assert 0.005 <= pending <= 0.03
    assert scalar(con, "SELECT MIN(date_vente) FROM ventes WHERE statut = 'en_cours'") >= "2025-12-01"


def test_moroccan_identity_formats(con):
    phone = re.compile(r"^0[67]\d{8}$")
    cin = re.compile(r"^[A-Z]{1,2}\d{6}$")
    email = re.compile(r"^[a-z0-9._-]+@[a-z0-9.-]+\.[a-z]{2,}$")
    for tel, mail, cin_value, ctype in con.execute("SELECT telephone, email, cin, type_client FROM clients"):
        assert phone.match(tel), tel
        assert email.match(mail), mail
        if ctype == "entreprise":
            assert cin_value is None
        else:
            assert cin.match(cin_value), cin_value
    for tel, mail in con.execute("SELECT telephone, email FROM commerciaux"):
        assert phone.match(tel) and email.match(mail)
    assert scalar(con, "SELECT COUNT(DISTINCT email) FROM clients") == scalar(
        con, "SELECT COUNT(*) FROM clients"
    )


def test_geography(con):
    regions = {r[0] for r in con.execute("SELECT nom FROM regions")}
    assert {"Casablanca-Settat", "Rabat-Salé-Kénitra", "Marrakech-Safi", "Souss-Massa"} <= regions
    # every region has at least one city; coordinates inside Morocco's bounding box
    assert scalar(con, "SELECT COUNT(*) FROM regions WHERE id NOT IN (SELECT region_id FROM villes)") == 0
    assert (
        scalar(
            con,
            "SELECT COUNT(*) FROM villes WHERE latitude NOT BETWEEN 20 AND 36 "
            "OR longitude NOT BETWEEN -17.5 AND -1",
        )
        == 0
    )
    lat, lon = con.execute("SELECT latitude, longitude FROM villes WHERE nom = 'Casablanca'").fetchone()
    assert abs(lat - 33.57) < 0.05 and abs(lon + 7.59) < 0.05
    top4 = [
        r[0]
        for r in con.execute(
            "SELECT vi.nom FROM ventes v JOIN villes vi ON vi.id = v.ville_id GROUP BY vi.nom ORDER BY COUNT(*) DESC LIMIT 5"
        )
    ]
    assert top4[0] == "Casablanca"
    assert {"Rabat", "Marrakech", "Tanger"} <= set(top4)


# ---------- business story ----------


def _ca_by(con, expr: str, where: str = "") -> dict[str, float]:
    sql = f"SELECT {expr} k, SUM(montant_ht) FROM ventes WHERE {NOT_CANCELLED} {where} GROUP BY k"
    return dict(con.execute(sql).fetchall())


def test_yearly_growth(con):
    ca = _ca_by(con, "substr(date_vente, 1, 4)")
    for prev, cur in (("2023", "2024"), ("2024", "2025")):
        assert 1.04 <= ca[cur] / ca[prev] <= 1.20, (prev, cur, ca)


def test_seasonality(con):
    months = _ca_by(con, "substr(date_vente, 6, 2)")
    assert months["12"] == max(months.values())  # Q4 peak
    assert months["12"] > 1.5 * months["02"]
    assert months["07"] + months["08"] > months["01"] + months["02"]  # summer > winter lull
    # back to school: stationery in September vs average month
    papeterie = _ca_by(
        con,
        "substr(date_vente, 6, 2)",
        "AND id IN (SELECT lv.vente_id FROM lignes_vente lv JOIN produits p ON p.id = lv.produit_id "
        "JOIN categories c ON c.id = p.categorie_id WHERE c.nom = 'Papeterie')",
    )
    assert papeterie["09"] == max(papeterie.values())


def test_ramadan_food_peak(con):
    def food_per_day(start: str, end: str) -> float:
        total = scalar(
            con,
            """
            SELECT SUM(lv.montant_ht) FROM lignes_vente lv JOIN ventes v ON v.id = lv.vente_id
            JOIN produits p ON p.id = lv.produit_id JOIN categories c ON c.id = p.categorie_id
            WHERE v.statut <> 'annulee' AND c.nom = 'Alimentation' AND v.date_vente BETWEEN ? AND ?""",
            (start, end),
        )
        days = scalar(con, "SELECT julianday(?) - julianday(?) + 1", (end, start))
        return total / days

    ramadan = food_per_day("2024-03-12", "2024-04-09")
    baseline = food_per_day("2024-01-08", "2024-02-28")
    assert ramadan > 1.4 * baseline


def test_planted_anomalies(con):
    # spike: Agadir July 2024 vs the other months of 2024
    agadir = dict(
        con.execute("""
        SELECT substr(v.date_vente, 1, 7), COUNT(*) FROM ventes v JOIN villes vi ON vi.id = v.ville_id
        WHERE vi.nom = 'Agadir' AND v.date_vente LIKE '2024-%' GROUP BY 1""").fetchall()
    )
    others = [n for m, n in agadir.items() if m != "2024-07"]
    assert agadir["2024-07"] > 3 * (sum(others) / len(others))
    # drop: Oujda February 2025
    oujda = dict(
        con.execute("""
        SELECT substr(v.date_vente, 1, 7), COUNT(*) FROM ventes v JOIN villes vi ON vi.id = v.ville_id
        WHERE vi.nom = 'Oujda' AND v.date_vente BETWEEN '2024-11-01' AND '2025-04-30' GROUP BY 1""").fetchall()
    )
    assert oujda["2025-02"] < 0.4 * oujda["2025-01"]
    # exceptional wholesale order in Fès
    row = con.execute("""
        SELECT v.date_vente, vi.nom, v.canal, v.montant_ht FROM ventes v JOIN villes vi ON vi.id = v.ville_id
        ORDER BY v.montant_ht DESC LIMIT 1""").fetchone()
    assert row[:3] == ("2025-05-14", "Fès", "grossiste") and row[3] > 500_000
    # stocks below alert threshold, incl. a stock-out of an active product
    assert scalar(con, "SELECT COUNT(*) FROM stocks WHERE quantite < seuil_alerte") >= 20
    assert (
        scalar(
            con,
            """
        SELECT COUNT(*) FROM stocks s JOIN produits p ON p.id = s.produit_id JOIN entrepots e ON e.id = s.entrepot_id
        WHERE p.nom = 'Climatiseur inverter 12000 BTU' AND e.nom LIKE '%Marrakech%' AND s.quantite = 0""",
        )
        == 1
    )


def test_glossary_queries_run(con):
    ca = scalar(con, f"SELECT SUM(montant_ht) FROM ventes WHERE {NOT_CANCELLED}")
    marge = scalar(
        con,
        """
        SELECT SUM((lv.prix_unitaire_ht * (1 - lv.remise_pct / 100.0) - p.cout_unitaire_ht) * lv.quantite)
        FROM lignes_vente lv JOIN produits p ON p.id = lv.produit_id JOIN ventes v ON v.id = lv.vente_id
        WHERE v.statut <> 'annulee'""",
    )
    actifs = scalar(
        con,
        """
        SELECT COUNT(DISTINCT client_id) FROM ventes WHERE statut <> 'annulee'
        AND date_vente >= date((SELECT MAX(date_vente) FROM ventes), '-90 days')""",
    )
    assert ca > 100_000_000
    assert 0.05 * ca < marge < 0.4 * ca
    assert 300 <= actifs <= 1500


# ---------- determinism, atomic build, ensure_demo_db, CLI ----------


def test_determinism(con):
    again = generate_rows(generate.SEED)
    for table in TABLES:
        stored = con.execute(f"SELECT * FROM {table} ORDER BY id").fetchall()
        assert stored == [tuple(r) for r in again[table]], table


def test_different_seed_differs():
    a = generate_rows(1)
    assert a["clients"][:50] != generate_rows(generate.SEED)["clients"][:50]


def test_ensure_demo_db_builds_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    target = tmp_path / "sub" / "demo.sqlite"
    calls: list[Path] = []
    real_build = generate.build_demo_db

    def counting_build(path=None, seed=generate.SEED):
        calls.append(Path(path))
        return real_build(path, seed)

    monkeypatch.setattr(generate, "build_demo_db", counting_build)
    result = ensure_demo_db(str(target))
    assert result == str(target.resolve()) and Path(result).is_absolute()
    assert len(calls) == 1 and target.exists()
    assert ensure_demo_db(str(target)) == result
    assert len(calls) == 1  # already valid: not rebuilt
    assert list(target.parent.iterdir()) == [target]  # no temp file left behind

    target.write_bytes(b"not a sqlite file")  # corrupt -> rebuilt
    ensure_demo_db(str(target))
    assert len(calls) == 2
    assert row_counts(target)["ventes"] > 30_000


def test_ensure_demo_db_default_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, demo_path: Path):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "demo_database_path", str(demo_path))
    assert ensure_demo_db() == str(demo_path.resolve())


def test_failed_build_keeps_previous_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    target = tmp_path / "demo.sqlite"
    target.write_bytes(b"previous")

    def boom(path, rows):
        sqlite3.connect(path).close()
        raise RuntimeError("disk full")

    monkeypatch.setattr(generate, "_write_db", boom)
    with pytest.raises(RuntimeError):
        build_demo_db(target)
    assert target.read_bytes() == b"previous"
    assert list(tmp_path.iterdir()) == [target]


def test_cli_main(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch):
    target = tmp_path / "cli.sqlite"
    assert main(["--path", str(target)]) == 0
    out = capsys.readouterr().out
    assert "built" in out and "ventes" in out and "TOTAL" in out

    def fail(*_a, **_k):
        raise AssertionError("should not rebuild without --force")

    monkeypatch.setattr(generate, "build_demo_db", fail)
    assert main(["--path", str(target)]) == 0
    assert "already present" in capsys.readouterr().out
