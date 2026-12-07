"""Fixtures for the AI engine tests: a small SQLite DB with the CONTRACT §3 schema (subset of rows)."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.ai.contracts import AskContext, DataSourceInfo, LLMSettings, SecurityPolicy
from app.ai.schema import clear_schema_cache
from app.config import get_settings

SCHEMA_SQL = """
CREATE TABLE regions (id INTEGER PRIMARY KEY, nom TEXT NOT NULL);
CREATE TABLE villes (id INTEGER PRIMARY KEY, nom TEXT NOT NULL, region_id INTEGER NOT NULL REFERENCES regions(id),
  latitude REAL NOT NULL, longitude REAL NOT NULL, population INTEGER NOT NULL);
CREATE TABLE categories (id INTEGER PRIMARY KEY, nom TEXT NOT NULL);
CREATE TABLE produits (id INTEGER PRIMARY KEY, nom TEXT NOT NULL, categorie_id INTEGER NOT NULL REFERENCES categories(id),
  marque TEXT NOT NULL, prix_unitaire_ht REAL NOT NULL, cout_unitaire_ht REAL NOT NULL, actif INTEGER NOT NULL DEFAULT 1);
CREATE TABLE clients (id INTEGER PRIMARY KEY, nom TEXT NOT NULL, type_client TEXT NOT NULL,
  ville_id INTEGER NOT NULL REFERENCES villes(id), telephone TEXT, email TEXT, cin TEXT, date_inscription TEXT NOT NULL);
CREATE TABLE commerciaux (id INTEGER PRIMARY KEY, nom TEXT NOT NULL, prenom TEXT NOT NULL,
  ville_id INTEGER NOT NULL REFERENCES villes(id), telephone TEXT, email TEXT, date_embauche TEXT NOT NULL,
  objectif_mensuel_ht REAL NOT NULL, salaire_mensuel REAL NOT NULL);
CREATE TABLE entrepots (id INTEGER PRIMARY KEY, nom TEXT NOT NULL, ville_id INTEGER NOT NULL REFERENCES villes(id));
CREATE TABLE stocks (id INTEGER PRIMARY KEY, produit_id INTEGER NOT NULL REFERENCES produits(id),
  entrepot_id INTEGER NOT NULL REFERENCES entrepots(id), quantite INTEGER NOT NULL, seuil_alerte INTEGER NOT NULL,
  date_maj TEXT NOT NULL);
CREATE TABLE ventes (id INTEGER PRIMARY KEY, date_vente TEXT NOT NULL, client_id INTEGER NOT NULL REFERENCES clients(id),
  commercial_id INTEGER NOT NULL REFERENCES commerciaux(id), ville_id INTEGER NOT NULL REFERENCES villes(id),
  canal TEXT NOT NULL, statut TEXT NOT NULL, montant_ht REAL NOT NULL);
CREATE TABLE lignes_vente (id INTEGER PRIMARY KEY, vente_id INTEGER NOT NULL REFERENCES ventes(id),
  produit_id INTEGER NOT NULL REFERENCES produits(id), quantite INTEGER NOT NULL, prix_unitaire_ht REAL NOT NULL,
  remise_pct REAL NOT NULL DEFAULT 0, montant_ht REAL NOT NULL);
"""


def build_fixture_db(path: Path) -> Path:
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA_SQL)
    conn.executemany("INSERT INTO regions VALUES (?, ?)", [(1, "Casablanca-Settat"), (2, "Rabat-Salé-Kénitra"),
                                                           (3, "Marrakech-Safi"), (4, "Fès-Meknès")])
    conn.executemany("INSERT INTO villes VALUES (?, ?, ?, ?, ?, ?)", [
        (1, "Casablanca", 1, 33.5731, -7.5898, 3360000), (2, "Rabat", 2, 34.0209, -6.8416, 580000),
        (3, "Marrakech", 3, 31.6295, -7.9811, 930000), (4, "Fès", 4, 34.0181, -5.0078, 1110000)])
    conn.executemany("INSERT INTO categories VALUES (?, ?)", [(1, "Alimentation"), (2, "Électronique"),
                                                              (3, "Informatique")])
    conn.executemany("INSERT INTO produits VALUES (?, ?, ?, ?, ?, ?, ?)", [
        (1, "Huile d'olive 1 L", 1, "Lesieur", 80.0, 55.0, 1), (2, "Téléviseur 50\"", 2, "Samsung", 5200.0, 4100.0, 1),
        (3, "Ordinateur portable", 3, "HP", 7400.0, 6000.0, 1), (4, "Thé vert 500 g", 1, "Sultan", 35.0, 22.0, 1)])
    conn.executemany("INSERT INTO clients VALUES (?, ?, ?, ?, ?, ?, ?, ?)", [
        (1, "Karim Alaoui", "particulier", 1, "0612345678", "karim.alaoui@gmail.com", "BE123456", "2023-02-01"),
        (2, "Atlas Distribution SARL", "entreprise", 2, "0522456789", "contact@atlas.ma", "AB654321", "2023-05-11"),
        (3, "Superette Nour", "revendeur", 3, "0700112233", "nour@hotmail.com", "EE998877", "2024-01-20"),
        (4, "Salma Bennani", "particulier", 4, "0655443322", "salma.b@yahoo.fr", "C445566", "2024-06-02")])
    conn.executemany("INSERT INTO commerciaux VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", [
        (1, "Benabdellah", "Mustapha", 1, "0611111111", "m.benabdellah@distri.ma", "2020-01-01", 300000, 12000),
        (2, "Wahbi", "Said", 2, "0622222222", "s.wahbi@distri.ma", "2021-03-01", 250000, 11000)])
    conn.executemany("INSERT INTO entrepots VALUES (?, ?, ?)", [(1, "Entrepôt Casablanca", 1), (2, "Entrepôt Fès", 4)])
    conn.executemany("INSERT INTO stocks VALUES (?, ?, ?, ?, ?, ?)", [
        (1, 1, 1, 500, 100, "2025-12-31"), (2, 2, 1, 3, 10, "2025-12-31"), (3, 3, 2, 40, 5, "2025-12-31"),
        (4, 4, 2, 0, 50, "2025-12-31")])
    ventes, lignes = [], []
    vid, lid = 0, 0
    # deterministic sales over 2024-2025 (every month, every city)
    for year in (2024, 2025):
        for month in range(1, 13):
            for ville in (1, 2, 3, 4):
                for k in range(ville):  # Casablanca gets the most sales
                    vid += 1
                    statut = "annulee" if (vid % 17 == 0) else "livree"
                    prod = (vid + k) % 4 + 1
                    qty = 1 + (vid + month) % 5
                    price = {1: 80.0, 2: 5200.0, 3: 7400.0, 4: 35.0}[prod]
                    montant = round(qty * price * (1 + 0.1 * (year - 2024)), 2)
                    day = 1 + (vid * 7) % 27
                    ventes.append((vid, f"{year}-{month:02d}-{day:02d}", (vid % 4) + 1, (vid % 2) + 1, ville,
                                   ("magasin", "en_ligne", "grossiste")[vid % 3], statut, montant))
                    lid += 1
                    lignes.append((lid, vid, prod, qty, price, 0.0, montant))
    conn.executemany("INSERT INTO ventes VALUES (?, ?, ?, ?, ?, ?, ?, ?)", ventes)
    conn.executemany("INSERT INTO lignes_vente VALUES (?, ?, ?, ?, ?, ?, ?)", lignes)
    conn.commit()
    conn.close()
    return path


@pytest.fixture(scope="session")
def fixture_db(tmp_path_factory) -> Path:
    return build_fixture_db(tmp_path_factory.mktemp("qm") / "fixture.sqlite")


@pytest.fixture()
def ds(fixture_db: Path) -> DataSourceInfo:
    clear_schema_cache()
    return DataSourceInfo(id=99, name="fixture", dialect="sqlite", url="sqlite:///" + fixture_db.as_posix())


@pytest.fixture(scope="session")
def demo_db() -> Path | None:
    p = Path(get_settings().demo_database_path)
    return p if p.exists() and p.stat().st_size > 100_000 else None


@pytest.fixture()
def demo_ds(demo_db) -> DataSourceInfo:
    if demo_db is None:
        pytest.skip("demo database not generated (run `uv run python -m app.demo.generate`)")
    return DataSourceInfo(id=1, name="Distribution Maroc (démo)", dialect="sqlite", url="sqlite:///" + demo_db.as_posix())


ADMIN = SecurityPolicy(role="admin")
METIER = SecurityPolicy(
    role="metier",
    hidden_columns={"commerciaux": ["salaire_mensuel"]},
    masked_columns={"clients": ["telephone", "email", "cin"], "commerciaux": ["telephone", "email", "salaire_mensuel"]},
)


@pytest.fixture()
def admin_policy() -> SecurityPolicy:
    return ADMIN.model_copy(deep=True)


@pytest.fixture()
def metier_policy() -> SecurityPolicy:
    return METIER.model_copy(deep=True)


def make_ctx(question: str, ds: DataSourceInfo, policy: SecurityPolicy | None = None, **kw) -> AskContext:
    return AskContext(question=question, datasource=ds, policy=policy or METIER.model_copy(deep=True),
                      llm=kw.pop("llm", LLMSettings()), **kw)
