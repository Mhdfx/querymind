"""Deterministic generator of the demo SQLite database "Distribution Maroc" (CONTRACT.md §3).

Usage::

    uv run python -m app.demo.generate            # build if missing, print row counts
    uv run python -m app.demo.generate --force    # rebuild from scratch
    uv run python -m app.demo.generate --path some/file.sqlite

Everything is driven by a single ``random.Random(42)`` and hand-written Moroccan reference lists
(regions, cities with real coordinates, names, brands, Ramadan/Aïd dates), so the output is
byte-for-byte reproducible and does not depend on the Faker version.

Built-in "story" for insights (documented in HANDOFF):
- yearly growth ~10 %, Q4 peak (December), summer peak (July-August), Ramadan food peak,
  Eid clothing peak (last 10 days of Ramadan), back-to-school stationery peak (September),
  Black Friday electronics peak, appliance peak before Aïd al-Adha;
- anomaly 1: sales spike in Agadir in July 2024 (~5x a normal month);
- anomaly 2: sales drop in Oujda in February 2025 (~-80 %);
- anomaly 3: one exceptional wholesale order in Fès on 2025-05-14 (> 500 000 MAD);
- anomaly 4: stocks below alert threshold, incl. a total stock-out of the Gree air conditioner
  in the Marrakech warehouse and Lesieur oil far below threshold in Casablanca;
- 5 discontinued products (actif = 0) and products launched during the period (iPhone 15…).
"""

from __future__ import annotations

import argparse
import math
import os
import random
import sqlite3
import sys
import time
import unicodedata
from bisect import bisect_right
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from itertools import accumulate
from pathlib import Path

SEED = 42
START_DATE = date(2023, 1, 1)
END_DATE = date(2025, 12, 31)
TARGET_BASE_SALES = 34_600  # + spike / outlier ≈ 35k ventes
N_CLIENTS = 1500

TABLES = [
    "regions",
    "villes",
    "categories",
    "produits",
    "clients",
    "commerciaux",
    "entrepots",
    "stocks",
    "ventes",
    "lignes_vente",
]

SCHEMA_SQL = """
CREATE TABLE regions (
    id INTEGER PRIMARY KEY,
    nom TEXT NOT NULL
);
CREATE TABLE villes (
    id INTEGER PRIMARY KEY,
    nom TEXT NOT NULL,
    region_id INTEGER NOT NULL REFERENCES regions(id),
    latitude REAL NOT NULL,
    longitude REAL NOT NULL,
    population INTEGER NOT NULL
);
CREATE TABLE categories (
    id INTEGER PRIMARY KEY,
    nom TEXT NOT NULL
);
CREATE TABLE produits (
    id INTEGER PRIMARY KEY,
    nom TEXT NOT NULL,
    categorie_id INTEGER NOT NULL REFERENCES categories(id),
    marque TEXT NOT NULL,
    prix_unitaire_ht REAL NOT NULL,
    cout_unitaire_ht REAL NOT NULL,
    actif INTEGER NOT NULL DEFAULT 1 CHECK (actif IN (0, 1))
);
CREATE TABLE clients (
    id INTEGER PRIMARY KEY,
    nom TEXT NOT NULL,
    type_client TEXT NOT NULL CHECK (type_client IN ('particulier', 'entreprise', 'revendeur')),
    ville_id INTEGER NOT NULL REFERENCES villes(id),
    telephone TEXT,
    email TEXT,
    cin TEXT,
    date_inscription TEXT NOT NULL
);
CREATE TABLE commerciaux (
    id INTEGER PRIMARY KEY,
    nom TEXT NOT NULL,
    prenom TEXT NOT NULL,
    ville_id INTEGER NOT NULL REFERENCES villes(id),
    telephone TEXT,
    email TEXT,
    date_embauche TEXT NOT NULL,
    objectif_mensuel_ht REAL NOT NULL,
    salaire_mensuel REAL NOT NULL
);
CREATE TABLE entrepots (
    id INTEGER PRIMARY KEY,
    nom TEXT NOT NULL,
    ville_id INTEGER NOT NULL REFERENCES villes(id)
);
CREATE TABLE stocks (
    id INTEGER PRIMARY KEY,
    produit_id INTEGER NOT NULL REFERENCES produits(id),
    entrepot_id INTEGER NOT NULL REFERENCES entrepots(id),
    quantite INTEGER NOT NULL,
    seuil_alerte INTEGER NOT NULL,
    date_maj TEXT NOT NULL
);
CREATE TABLE ventes (
    id INTEGER PRIMARY KEY,
    date_vente TEXT NOT NULL,
    client_id INTEGER NOT NULL REFERENCES clients(id),
    commercial_id INTEGER NOT NULL REFERENCES commerciaux(id),
    ville_id INTEGER NOT NULL REFERENCES villes(id),
    canal TEXT NOT NULL CHECK (canal IN ('magasin', 'en_ligne', 'grossiste')),
    statut TEXT NOT NULL CHECK (statut IN ('livree', 'annulee', 'en_cours')),
    montant_ht REAL NOT NULL
);
CREATE TABLE lignes_vente (
    id INTEGER PRIMARY KEY,
    vente_id INTEGER NOT NULL REFERENCES ventes(id),
    produit_id INTEGER NOT NULL REFERENCES produits(id),
    quantite INTEGER NOT NULL,
    prix_unitaire_ht REAL NOT NULL,
    remise_pct REAL NOT NULL DEFAULT 0,
    montant_ht REAL NOT NULL
);
"""

INDEX_SQL = """
CREATE INDEX idx_villes_region ON villes(region_id);
CREATE INDEX idx_produits_categorie ON produits(categorie_id);
CREATE INDEX idx_clients_ville ON clients(ville_id);
CREATE INDEX idx_commerciaux_ville ON commerciaux(ville_id);
CREATE INDEX idx_entrepots_ville ON entrepots(ville_id);
CREATE INDEX idx_stocks_produit ON stocks(produit_id);
CREATE INDEX idx_stocks_entrepot ON stocks(entrepot_id);
CREATE INDEX idx_ventes_date ON ventes(date_vente);
CREATE INDEX idx_ventes_client ON ventes(client_id);
CREATE INDEX idx_ventes_commercial ON ventes(commercial_id);
CREATE INDEX idx_ventes_ville ON ventes(ville_id);
CREATE INDEX idx_ventes_statut ON ventes(statut);
CREATE INDEX idx_lignes_vente_vente ON lignes_vente(vente_id);
CREATE INDEX idx_lignes_vente_produit ON lignes_vente(produit_id);
"""

# --------------------------------------------------------------------------------------------
# Reference data
# --------------------------------------------------------------------------------------------

REGIONS = [
    "Tanger-Tétouan-Al Hoceïma",
    "L'Oriental",
    "Fès-Meknès",
    "Rabat-Salé-Kénitra",
    "Béni Mellal-Khénifra",
    "Casablanca-Settat",
    "Marrakech-Safi",
    "Drâa-Tafilalet",
    "Souss-Massa",
    "Guelmim-Oued Noun",
    "Laâyoune-Sakia El Hamra",
    "Dakhla-Oued Ed-Dahab",
]

# (nom, region index 1-based, latitude, longitude, population (RGPH 2014, approx.), commercial weight)
CITIES = [
    ("Casablanca", 6, 33.5731, -7.5898, 3_359_818, 1.6),
    ("Rabat", 4, 34.0209, -6.8416, 577_827, 1.5),
    ("Marrakech", 7, 31.6295, -7.9811, 928_850, 1.4),
    ("Tanger", 1, 35.7595, -5.8340, 947_952, 1.4),
    ("Fès", 3, 34.0331, -5.0003, 1_112_072, 1.0),
    ("Salé", 4, 34.0531, -6.7985, 890_403, 0.65),
    ("Meknès", 3, 33.8935, -5.5473, 632_079, 0.9),
    ("Oujda", 2, 34.6814, -1.9086, 494_252, 0.9),
    ("Kénitra", 4, 34.2610, -6.5802, 431_282, 0.9),
    ("Agadir", 9, 30.4278, -9.5981, 421_844, 1.1),
    ("Tétouan", 1, 35.5889, -5.3626, 380_787, 0.9),
    ("Témara", 4, 33.9287, -6.9063, 313_510, 0.8),
    ("Safi", 7, 32.2994, -9.2372, 308_508, 0.85),
    ("Mohammedia", 6, 33.6861, -7.3829, 208_612, 1.0),
    ("Khouribga", 5, 32.8811, -6.9063, 196_196, 0.85),
    ("El Jadida", 6, 33.2316, -8.5007, 194_934, 1.0),
    ("Béni Mellal", 5, 32.3373, -6.3498, 192_676, 0.9),
    ("Nador", 2, 35.1681, -2.9335, 161_726, 1.0),
    ("Settat", 6, 33.0010, -7.6166, 142_250, 0.9),
    ("Laâyoune", 11, 27.1253, -13.1625, 217_732, 0.9),
    ("Guelmim", 10, 28.9870, -10.0574, 118_318, 0.85),
    ("Dakhla", 12, 23.6848, -15.9580, 106_277, 0.9),
    ("Errachidia", 8, 31.9314, -4.4246, 92_374, 0.85),
    ("Essaouira", 7, 31.5085, -9.7595, 77_966, 1.0),
    ("Ouarzazate", 8, 30.9189, -6.8936, 71_067, 0.9),
    ("Al Hoceïma", 1, 35.2517, -3.9372, 56_716, 1.0),
]

CIN_PREFIXES = {
    "Casablanca": ["BE", "BH", "BJ", "BK", "BL", "BB"],
    "Mohammedia": ["T", "TA"],
    "Settat": ["W", "WA"],
    "El Jadida": ["M", "MC"],
    "Rabat": ["A", "AB", "AD"],
    "Salé": ["AE", "AA"],
    "Témara": ["AE", "AD"],
    "Kénitra": ["G", "GA", "GK"],
    "Marrakech": ["E", "EE", "EA"],
    "Safi": ["H", "HH"],
    "Essaouira": ["N", "NA"],
    "Fès": ["C", "CD", "CB"],
    "Meknès": ["D", "DA", "DN"],
    "Tanger": ["K", "KB", "KA"],
    "Tétouan": ["L", "LC"],
    "Al Hoceïma": ["R"],
    "Oujda": ["F", "FA", "FB"],
    "Nador": ["S"],
    "Agadir": ["J", "JA", "JB", "JE"],
    "Béni Mellal": ["I", "IA"],
    "Khouribga": ["Q", "QA"],
    "Errachidia": ["U", "UA"],
    "Ouarzazate": ["PB"],
    "Guelmim": ["JY"],
    "Laâyoune": ["SH", "SJ"],
    "Dakhla": ["VA"],
}

FIRST_NAMES_M = [
    "Mohammed",
    "Ahmed",
    "Youssef",
    "Omar",
    "Hamza",
    "Mehdi",
    "Ayoub",
    "Anas",
    "Amine",
    "Khalid",
    "Rachid",
    "Said",
    "Hassan",
    "Hicham",
    "Karim",
    "Nabil",
    "Abdelali",
    "Abdellah",
    "Mustapha",
    "Driss",
    "Brahim",
    "Ismail",
    "Othmane",
    "Zakaria",
    "Soufiane",
    "Yassine",
    "Reda",
    "Adil",
    "Tarik",
    "Jamal",
    "Abderrahim",
    "Noureddine",
    "Aziz",
    "Badr",
    "Ilyas",
    "Walid",
    "Hakim",
    "Lahcen",
    "Mounir",
    "Saad",
    "Taha",
    "Bilal",
    "Imad",
    "Abdelkader",
    "Larbi",
    "Moulay Ali",
    "Abdessamad",
    "Hamid",
    "Fouad",
    "Najib",
]
FIRST_NAMES_F = [
    "Fatima Zahra",
    "Khadija",
    "Aicha",
    "Salma",
    "Meryem",
    "Imane",
    "Houda",
    "Sanaa",
    "Nadia",
    "Laila",
    "Samira",
    "Hanane",
    "Zineb",
    "Asmae",
    "Kawtar",
    "Oumaima",
    "Hajar",
    "Soukaina",
    "Ghizlane",
    "Loubna",
    "Nora",
    "Hiba",
    "Wiam",
    "Yasmine",
    "Rim",
    "Siham",
    "Btissam",
    "Najat",
    "Malika",
    "Rajae",
    "Latifa",
    "Amal",
    "Ikram",
    "Chaimae",
    "Hafsa",
    "Dounia",
    "Sara",
    "Ibtissam",
    "Majda",
    "Widad",
    "Nisrine",
    "Khaoula",
    "Mariam",
    "Lamia",
    "Rachida",
    "Zahra",
    "Hayat",
    "Bouchra",
    "Naima",
    "Jihane",
]
LAST_NAMES = [
    "Alaoui",
    "Benali",
    "El Idrissi",
    "Bennani",
    "Tazi",
    "Chraibi",
    "Berrada",
    "Fassi Fihri",
    "El Amrani",
    "Ouazzani",
    "Benjelloun",
    "Lahlou",
    "Sqalli",
    "Kettani",
    "Bouzidi",
    "El Mansouri",
    "Ait Ouahmane",
    "Ait Lahcen",
    "Oubella",
    "Ouhammou",
    "Boutaleb",
    "Chakir",
    "Ziani",
    "Hajji",
    "Naciri",
    "Filali",
    "Rahmouni",
    "Sabri",
    "Belhaj",
    "Haddad",
    "Mernissi",
    "Zemmouri",
    "El Ouafi",
    "Bakkali",
    "Harrak",
    "Saidi",
    "Jebbari",
    "El Kadiri",
    "Laaroussi",
    "Moutawakil",
    "Bouhlal",
    "Lamrani",
    "Daoudi",
    "Tahiri",
    "Guessous",
    "Sefrioui",
    "Cherkaoui",
    "Rifi",
    "Soussi",
    "Doukkali",
    "Marrakchi",
    "Slaoui",
    "Zniber",
    "Sebti",
    "Mekouar",
    "Kabbaj",
    "Lazrak",
    "Hakimi",
    "El Fassi",
    "Amrani",
    "Benkirane",
    "Bensouda",
    "Bouazza",
    "Chahid",
    "Ennaji",
    "Ezzahraoui",
    "Gharbi",
    "Hamdaoui",
    "Idrissi",
    "Jaafari",
    "Kadiri",
    "Lamghari",
    "Mansouri",
    "Naji",
    "Ouali",
    "Qasmi",
    "Raji",
    "Semlali",
    "Tounsi",
    "Wahbi",
    "Yacoubi",
    "Zerouali",
    "Ait Benhaddou",
    "Akesbi",
    "Benabdellah",
    "Bennis",
    "Bouchikhi",
    "El Alami",
    "El Baz",
    "El Hamri",
    "Essafi",
    "Fikri",
    "Habbouli",
    "Iraqi",
    "Lyoussi",
    "Mouline",
    "Nejjar",
    "Ouhssain",
    "Sahraoui",
    "Tadlaoui",
]
COMPANY_WORDS = [
    "Atlas",
    "Sahara",
    "Maghreb",
    "Anfa",
    "Oasis",
    "Argane",
    "Medina",
    "Andalous",
    "Zagora",
    "Toubkal",
    "Rif",
    "Souss",
    "Chaouia",
    "Al Boughaz",
    "Bouregreg",
    "Tensift",
    "Ifrane",
    "Majorelle",
]
COMPANY_ACTIVITIES = [
    "Distribution",
    "Négoce",
    "Services",
    "Industries",
    "Trading",
    "Équipement",
    "Import Export",
    "BTP",
    "Hôtellerie",
    "Conseil",
    "Logistique",
    "Agro",
    "Pharma Distribution",
    "Immobilier",
]
COMPANY_FORMS = ["SARL", "SARL AU", "SA"]
SHOP_TYPES = [
    "Épicerie",
    "Droguerie",
    "Superette",
    "Librairie",
    "Bazar",
    "Électro",
    "Mini-market",
    "Quincaillerie",
    "Parfumerie",
]
SHOP_NAMES = [
    "Al Baraka",
    "Nour",
    "Al Amal",
    "Essalam",
    "Al Fath",
    "Annour",
    "Al Wifaq",
    "Atlas",
    "Assafa",
    "Al Khayr",
    "Zitouna",
    "Yasmine",
    "Rif",
    "Al Andalous",
    "Al Massira",
    "Ennasr",
    "Al Hoda",
    "Chifa",
    "Assaada",
    "Al Majd",
]
EMAIL_DOMAINS = ["gmail.com", "gmail.com", "gmail.com", "hotmail.com", "yahoo.fr", "outlook.com", "menara.ma"]

CATEGORIES = [
    "Alimentation",
    "Boissons",
    "Hygiène & Beauté",
    "Entretien ménager",
    "Électroménager",
    "Électronique",
    "Informatique",
    "Textile",
    "Papeterie",
]
# base share of lines and (min, max) cost / price ratio
CATEGORY_PARAMS = {
    "Alimentation": (0.20, (0.74, 0.80)),
    "Boissons": (0.15, (0.70, 0.78)),
    "Hygiène & Beauté": (0.13, (0.60, 0.72)),
    "Entretien ménager": (0.12, (0.64, 0.75)),
    "Électroménager": (0.07, (0.70, 0.79)),
    "Électronique": (0.09, (0.76, 0.81)),
    "Informatique": (0.06, (0.74, 0.80)),
    "Textile": (0.10, (0.45, 0.60)),
    "Papeterie": (0.08, (0.55, 0.65)),
}
TYPE_CATEGORY_AFFINITY = {
    "particulier": {"Électronique": 1.3, "Papeterie": 0.8, "Informatique": 0.8},
    "entreprise": {
        "Informatique": 3.0,
        "Papeterie": 2.5,
        "Entretien ménager": 1.5,
        "Alimentation": 0.6,
        "Textile": 0.5,
        "Boissons": 0.9,
    },
    "revendeur": {
        "Alimentation": 1.5,
        "Boissons": 1.5,
        "Hygiène & Beauté": 1.3,
        "Entretien ménager": 1.3,
        "Électroménager": 0.6,
        "Informatique": 0.4,
        "Textile": 0.8,
        "Papeterie": 1.2,
    },
}

# (nom, marque, prix HT MAD, tags, available_from, available_until). until != None -> actif = 0
P = tuple
PRODUCTS: dict[str, list[P]] = {
    "Alimentation": [
        ("Huile de table 5 L", "Lesieur", 89, {"ramadan"}, None, None),
        ("Huile de table 5 L", "Afia", 86, {"ramadan"}, None, None),
        ("Huile d'olive vierge extra 1 L", "Al Horra", 78, set(), None, None),
        ("Farine de blé 10 kg", "Dalia", 72, {"ramadan"}, None, None),
        ("Semoule fine 5 kg", "Dalia", 45, {"ramadan"}, None, None),
        ("Sucre en lingots 2 kg", "Cosumar", 22, {"ramadan"}, None, None),
        ("Sucre granulé 2 kg", "Cosumar", 19, set(), None, None),
        ("Thé vert 200 g", "Sultan", 18, {"ramadan"}, None, None),
        ("Thé vert gunpowder 500 g", "Al Kafila", 38, set(), None, None),
        ("Confiture d'abricot 430 g", "Aïcha", 16, set(), None, None),
        ("Lait UHT demi-écrémé 6×1 L", "Centrale Danone", 45, set(), None, None),
        ("Lait UHT entier 6×1 L", "Jibal", 43, set(), None, None),
        ("Fromage en portions ×24", "La Vache qui rit", 33, set(), None, None),
        ("Couscous moyen 1 kg", "Dari", 15, set(), None, None),
        ("Sardines à l'huile 125 g", "Titus", 7, set(), None, None),
        ("Thon entier à l'huile 160 g", "Isabel", 18, set(), None, None),
        ("Dattes Mejhoul 1 kg", "Coopérative Tafilalet", 95, {"ramadan"}, None, None),
        ("Café moulu 250 g", "Carrion", 32, set(), None, None),
    ],
    "Boissons": [
        ("Eau minérale 1,5 L ×6", "Sidi Ali", 22, {"summer_hot"}, None, None),
        ("Eau minérale 1,5 L ×6", "Aïn Saïss", 21, {"summer_hot"}, None, None),
        ("Eau minérale 1,5 L ×6", "Sidi Harazem", 20, {"summer_hot"}, None, None),
        ("Eau gazeuse 1 L ×6", "Oulmès", 36, set(), None, None),
        ("Soda cola 1 L ×6", "Coca-Cola", 48, {"summer_hot"}, None, None),
        ("Soda orange 1 L ×6", "Fanta", 45, {"summer_hot"}, None, None),
        ("Soda citron 1,5 L ×6", "Hawaï", 40, {"summer_hot"}, None, None),
        ("Jus d'orange 1 L", "Valencia", 13, {"ramadan"}, None, None),
        ("Jus multivitaminé 1 L", "Valencia", 13, set(), None, None),
        ("Raïbi pack ×8", "Jamila", 20, {"ramadan"}, None, None),
        ("Lben 1 L", "Jaouda", 9, {"ramadan"}, None, None),
        ("Café soluble 200 g", "Nescafé", 65, set(), None, None),
        ("Boisson énergisante 250 ml ×4", "Red Bull", 60, set(), None, None),
        ("Sirop de grenadine 75 cl", "Teisseire", 30, set(), None, date(2024, 8, 31)),
        ("Thé glacé 1 L ×6", "Lipton Ice Tea", 52, {"summer_hot"}, None, None),
    ],
    "Hygiène & Beauté": [
        ("Shampooing antipelliculaire 400 ml", "Head & Shoulders", 42, set(), None, None),
        ("Shampooing 400 ml", "Pantene", 38, set(), None, None),
        ("Savon de toilette ×4", "Lux", 18, set(), None, None),
        ("Savon noir beldi 250 g", "Nectarome", 30, set(), None, None),
        ("Huile d'argan cosmétique 100 ml", "Nectarome", 120, set(), None, None),
        ("Dentifrice 75 ml", "Signal", 14, set(), None, None),
        ("Dentifrice 75 ml", "Colgate", 15, set(), None, None),
        ("Brosses à dents ×3", "Oral-B", 30, set(), None, None),
        ("Gel douche 500 ml", "Dove", 35, set(), None, None),
        ("Déodorant spray 150 ml", "Rexona", 28, {"summer_hot"}, None, None),
        ("Couches bébé taille 4 ×50", "Pampers", 115, set(), None, None),
        ("Couches bébé taille 3 ×60", "Bébém", 95, set(), None, None),
        ("Serviettes hygiéniques ×16", "Always", 22, set(), None, None),
        ("Mouchoirs étuis ×10", "Tempo", 12, set(), None, None),
        ("Crème hydratante 200 ml", "Nivea", 45, set(), None, None),
        ("Rasoirs jetables ×5", "Gillette", 35, set(), None, None),
        ("Lait corporel 400 ml", "Vaseline", 40, set(), None, None),
    ],
    "Entretien ménager": [
        ("Lessive poudre 5 kg", "Tide", 120, set(), None, None),
        ("Lessive poudre 3 kg", "Ariel", 85, set(), None, None),
        ("Lessive liquide 3 L", "Ariel", 99, set(), None, None),
        ("Lessive main 1 kg", "Magix", 18, set(), None, date(2024, 3, 31)),
        ("Eau de Javel 5 L", "Ace", 32, set(), None, None),
        ("Liquide vaisselle 1,25 L", "Fairy", 25, set(), None, None),
        ("Nettoyant multi-surfaces 1 L", "Mr Propre", 22, set(), None, None),
        ("Nettoyant sol parfumé 1 L", "Sanicroix", 15, set(), None, None),
        ("Désodorisant spray 300 ml", "Air Wick", 30, set(), None, None),
        ("Insecticide spray 400 ml", "Raid", 38, {"summer_hot"}, None, None),
        ("Éponges ×10", "Scotch-Brite", 20, set(), None, None),
        ("Sacs poubelle 50 L ×30", "Sopal", 15, set(), None, None),
        ("Papier toilette ×12", "Dalaa", 38, set(), None, None),
        ("Essuie-tout ×4", "Dalaa", 25, set(), None, None),
        ("Adoucissant 2 L", "Downy", 45, set(), None, None),
        ("Pastilles lave-vaisselle ×40", "Finish", 110, set(), None, None),
    ],
    "Électroménager": [
        ("Réfrigérateur No Frost 400 L", "Samsung", 6490, {"adha"}, None, None),
        ("Réfrigérateur 320 L", "LG", 5290, {"adha"}, None, date(2024, 12, 31)),
        ("Réfrigérateur 300 L", "Haier", 3990, {"adha"}, None, None),
        ("Machine à laver 8 kg", "LG", 4990, set(), None, None),
        ("Machine à laver 7 kg", "Beko", 3790, set(), None, None),
        ("Climatiseur inverter 12000 BTU", "Gree", 4890, {"summer_cool"}, None, None),
        ("Climatiseur inverter 18000 BTU", "Midea", 6290, {"summer_cool"}, None, None),
        ("Ventilateur colonne", "Tefal", 590, {"summer_cool"}, None, None),
        ("Four micro-ondes 25 L", "Samsung", 1290, set(), None, None),
        ("Cuisinière 4 feux 60 cm", "Beko", 3290, set(), None, None),
        ("Chauffe-eau à gaz 10 L", "Bosch", 2190, {"winter"}, None, None),
        ("Aspirateur traîneau", "Philips", 1190, set(), None, None),
        ("Mixeur plongeant", "Moulinex", 390, {"ramadan"}, None, None),
        ("Robot pâtissier", "Kenwood", 2490, {"ramadan"}, None, None),
        ("Fer à repasser vapeur", "Philips", 349, set(), None, None),
        ("Bouilloire électrique 1,7 L", "Tefal", 249, set(), None, None),
        ("Friteuse sans huile 4 L", "Moulinex", 990, set(), None, None),
    ],
    "Électronique": [
        ('Téléviseur 55" 4K UHD', "Samsung", 5990, {"adha"}, None, None),
        ('Téléviseur 43" Full HD', "LG", 3290, set(), None, None),
        ('Téléviseur 65" QLED', "TCL", 7490, set(), None, None),
        ("Smartphone Galaxy A55", "Samsung", 3990, set(), date(2024, 3, 15), None),
        ("Smartphone Galaxy A15", "Samsung", 1590, set(), date(2024, 1, 2), None),
        ("Smartphone Redmi Note 13", "Xiaomi", 2190, set(), date(2024, 1, 15), None),
        ("iPhone 15 128 Go", "Apple", 9990, set(), date(2023, 9, 22), None),
        ("Smartphone Spark 20", "Tecno", 1190, set(), date(2023, 10, 1), None),
        ("Écouteurs sans fil", "JBL", 590, set(), None, None),
        ("Enceinte Bluetooth", "JBL", 1290, set(), None, None),
        ("Récepteur satellite HD", "Starsat", 690, set(), None, date(2025, 3, 31)),
        ("Barre de son", "Sony", 2490, set(), None, None),
        ("Console PlayStation 5", "Sony", 6490, set(), None, None),
        ("Montre connectée", "Xiaomi", 690, set(), None, None),
        ("Tablette Galaxy Tab A9", "Samsung", 2290, set(), date(2023, 10, 20), None),
        ("Chargeur rapide 25 W", "Samsung", 190, set(), None, None),
        ("Batterie externe 20000 mAh", "Anker", 290, set(), None, None),
    ],
    "Informatique": [
        ('PC portable 15,6" Core i5', "HP", 6990, {"rentree"}, None, None),
        ('PC portable 14" Ryzen 5', "Lenovo", 6490, {"rentree"}, None, None),
        ('PC portable 15,6" Core i3', "Dell", 5290, {"rentree"}, None, None),
        ('MacBook Air 13" M2', "Apple", 11990, set(), None, None),
        ("PC de bureau Core i5", "HP", 6290, set(), None, None),
        ('Écran 24" Full HD', "Dell", 1490, set(), None, None),
        ("Imprimante jet d'encre multifonction", "Canon", 890, set(), None, date(2024, 6, 30)),
        ("Imprimante laser", "HP", 1590, set(), None, None),
        ("Cartouche d'encre noire", "HP", 220, set(), None, None),
        ("Clé USB 64 Go", "SanDisk", 79, {"rentree"}, None, None),
        ("Disque dur externe 1 To", "Seagate", 590, set(), None, None),
        ("Souris sans fil", "Logitech", 129, set(), None, None),
        ("Clavier sans fil", "Logitech", 249, set(), None, None),
        ("Routeur Wi-Fi 6", "TP-Link", 790, set(), None, None),
        ("Onduleur 1000 VA", "APC", 1290, set(), None, None),
        ("Casque micro gaming", "HyperX", 490, set(), None, None),
    ],
    "Textile": [
        ("Djellaba homme en laine", "Tissage Atlas", 690, {"eid", "winter"}, None, None),
        ("Caftan femme brodé", "Marwa", 1290, {"eid"}, None, None),
        ("Gandoura homme", "Tissage Atlas", 290, {"eid", "summer_hot"}, None, None),
        ("Babouches en cuir", "Artisanat de Fès", 190, {"eid"}, None, None),
        ("Jean homme slim", "Levi's", 690, set(), None, None),
        ("Jean femme", "DeFacto", 299, set(), None, None),
        ("T-shirt coton homme", "LC Waikiki", 99, {"summer_hot"}, None, None),
        ("Chemise homme", "Celio", 349, set(), None, None),
        ("Robe femme", "Marwa", 459, {"eid"}, None, None),
        ("Pyjama enfant", "LC Waikiki", 149, set(), None, None),
        ("Ensemble bébé", "DeFacto", 129, {"eid"}, None, None),
        ("Baskets running", "Adidas", 899, {"rentree"}, None, None),
        ("Baskets", "Nike", 999, set(), None, None),
        ("Survêtement", "Adidas", 790, {"rentree"}, None, None),
        ("Sandales d'été", "Bata", 199, {"summer_hot"}, None, None),
        ("Couverture polaire", "Tissage Atlas", 249, {"winter"}, None, None),
        ("Tapis berbère 160×230", "Coopérative Azilal", 1490, set(), None, None),
    ],
    "Papeterie": [
        ("Cahier 96 pages", "Med Paper", 6, {"rentree"}, None, None),
        ("Cahier 200 pages", "Med Paper", 12, {"rentree"}, None, None),
        ("Ramette papier A4 500 f.", "Double A", 55, set(), None, None),
        ("Ramette papier A4 500 f.", "Navigator", 59, set(), None, None),
        ("Stylos bille ×10", "Bic", 25, {"rentree"}, None, None),
        ("Crayons graphite ×12", "Staedtler", 30, {"rentree"}, None, None),
        ("Feutres de coloriage ×24", "Maped", 45, {"rentree"}, None, None),
        ("Sac à dos scolaire", "Eastpak", 490, {"rentree"}, None, None),
        ("Cartable primaire", "Maped", 220, {"rentree"}, None, None),
        ("Trousse garnie", "Maped", 85, {"rentree"}, None, None),
        ("Calculatrice scientifique", "Casio", 220, {"rentree"}, None, None),
        ("Classeur A4 à levier", "Esselte", 28, set(), None, None),
        ("Colle bâton ×3", "UHU", 20, {"rentree"}, None, None),
        ("Kit gomme et taille-crayon", "Maped", 12, {"rentree"}, None, None),
        ("Dictionnaire de poche", "Larousse", 110, {"rentree"}, None, None),
        ("Notes repositionnables ×6", "Post-it", 45, set(), None, None),
    ],
}

# Morocco calendar
RAMADAN = {  # first day, last day (Eid al-Fitr = last day + 1)
    2023: (date(2023, 3, 23), date(2023, 4, 21)),
    2024: (date(2024, 3, 12), date(2024, 4, 9)),
    2025: (date(2025, 3, 2), date(2025, 3, 30)),
}
EID_ADHA = {2023: date(2023, 6, 29), 2024: date(2024, 6, 17), 2025: date(2025, 6, 7)}
NATIONAL_HOLIDAYS = [(1, 1), (1, 11), (5, 1), (7, 30), (8, 14), (8, 20), (8, 21), (11, 6), (11, 18)]
MONTH_FACTOR = {
    1: 0.88,
    2: 0.86,
    3: 0.95,
    4: 0.97,
    5: 0.95,
    6: 1.0,
    7: 1.12,
    8: 1.18,
    9: 1.05,
    10: 0.98,
    11: 1.12,
    12: 1.30,
}
WEEKDAY_FACTOR = {0: 1.0, 1: 1.0, 2: 1.0, 3: 1.0, 4: 0.9, 5: 1.12, 6: 0.6}
PRICE_YEAR_FACTOR = {2023: 0.94, 2024: 0.97, 2025: 1.0}  # catalogue price = 2025 price
YEARLY_GROWTH = 1.10

# Commerciaux: (city, count, [hire years forced for the 2nd+ ones (None = random old)])
SALES_REPS = [
    ("Casablanca", 6, [None, None, None, None, date(2023, 5, 2), date(2024, 9, 16)]),
    ("Rabat", 3, [None, None, date(2024, 2, 1)]),
    ("Marrakech", 3, [None, None, date(2025, 1, 6)]),
    ("Tanger", 3, [None, None, None]),
    ("Fès", 2, [None, None]),
    ("Agadir", 2, [None, date(2023, 10, 2)]),
    ("Meknès", 1, [None]),
    ("Oujda", 1, [None]),
    ("Kénitra", 1, [None]),
    ("Salé", 1, [None]),
    ("Mohammedia", 1, [None]),
    ("El Jadida", 1, [None]),
    ("Tétouan", 1, [None]),
    ("Béni Mellal", 1, [None]),
    ("Laâyoune", 1, [None]),
    ("Nador", 1, [None]),
    ("Safi", 1, [None]),
]

WAREHOUSES = [
    ("Entrepôt Casablanca (Aïn Sebaâ)", "Casablanca", 2.2),
    ("Entrepôt Salé (Hay Errahma)", "Salé", 1.1),
    ("Entrepôt Marrakech (Sidi Ghanem)", "Marrakech", 1.0),
    ("Entrepôt Tanger (Gzenaya)", "Tanger", 1.0),
    ("Entrepôt Fès (Sidi Brahim)", "Fès", 0.8),
    ("Entrepôt Agadir (Tassila)", "Agadir", 0.8),
    ("Entrepôt Oujda (Zone industrielle)", "Oujda", 0.5),
    ("Entrepôt Béni Mellal (Zone industrielle)", "Béni Mellal", 0.5),
]

SPIKE_CITY, SPIKE_MONTH, SPIKE_EXTRA_PER_DAY = "Agadir", (2024, 7), 4
DROP_CITY, DROP_MONTH, DROP_FACTOR = "Oujda", (2025, 2), 0.2
OUTLIER_DATE, OUTLIER_CITY = date(2025, 5, 14), "Fès"


# --------------------------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------------------------


def _slug(text: str, sep: str = "") -> str:
    norm = unicodedata.normalize("NFKD", text)
    ascii_text = "".join(c for c in norm if not unicodedata.combining(c)).lower()
    out, prev_sep = [], False
    for c in ascii_text:
        if c.isalnum():
            out.append(c)
            prev_sep = False
        elif not prev_sep and out:
            out.append(sep)
            prev_sep = True
    return "".join(out).strip(sep) if sep else "".join(out)


def _haversine(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def _round2(x: float) -> float:
    """Round the exact binary value half-up to 2 decimals, i.e. exactly like SQLite's ``round(x, 2)``.

    Python's ``round`` is half-even, so ``montant_ht`` would differ by 0.01 from
    ``round(quantite * prix_unitaire_ht * (1 - remise_pct / 100.0), 2)`` computed in SQL."""
    return float(Decimal(x).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _rand_date(rng: random.Random, start: date, end: date) -> date:
    return start + timedelta(days=rng.randint(0, (end - start).days))


def _phone(rng: random.Random) -> str:
    return rng.choice(["06", "06", "07"]) + f"{rng.randint(0, 99_999_999):08d}"


def _day_tags(d: date) -> set[str]:
    tags: set[str] = set()
    r_start, r_end = RAMADAN[d.year]
    eid_fitr = r_end + timedelta(days=1)
    if r_start - timedelta(days=7) <= d < r_start:
        tags.add("pre_ramadan")
    if r_start <= d <= r_end:
        tags.add("ramadan")
        if d > r_end - timedelta(days=10):
            tags.add("ramadan_end")
    if eid_fitr <= d <= eid_fitr + timedelta(days=1):
        tags.add("eid_fitr")
    adha = EID_ADHA[d.year]
    if adha - timedelta(days=14) <= d < adha:
        tags.add("pre_adha")
    if adha <= d <= adha + timedelta(days=1):
        tags.add("eid_adha")
    if (d.month, d.day) >= (6, 15) and d.month <= 8:
        tags.add("summer")
    if d.month == 9 and d.day <= 25:
        tags.add("rentree")
    if (d.month == 11 and d.day >= 20) or (d.month == 12 and d.day <= 2):
        tags.add("black_friday")
    if d.month in (12, 1, 2):
        tags.add("winter")
    if (d.month, d.day) in NATIONAL_HOLIDAYS:
        tags.add("holiday")
    return tags


def _day_volume(d: date) -> float:
    t = (d - START_DATE).days / 365.25
    v = YEARLY_GROWTH**t * MONTH_FACTOR[d.month] * WEEKDAY_FACTOR[d.weekday()]
    tags = _day_tags(d)
    if "pre_ramadan" in tags:
        v *= 1.15
    if "ramadan_end" in tags:
        v *= 1.2
    elif "ramadan" in tags:
        v *= 1.05
    if "eid_fitr" in tags or "eid_adha" in tags:
        v *= 0.35
    if "pre_adha" in tags:
        v *= 1.12
    if "rentree" in tags:
        v *= 1.1
    if "black_friday" in tags:
        v *= 1.25
    if "holiday" in tags:
        v *= 0.55
    return v


CATEGORY_TAG_BOOST = {
    "pre_ramadan": {"Alimentation": 1.7, "Boissons": 1.3, "Électroménager": 1.2},
    "ramadan": {"Alimentation": 1.8, "Boissons": 1.5, "Textile": 0.8},
    "ramadan_end": {"Textile": 3.5, "Électronique": 1.3, "Hygiène & Beauté": 1.3},
    "pre_adha": {"Électroménager": 2.0, "Entretien ménager": 1.3},
    "summer": {"Boissons": 1.7, "Électroménager": 1.3, "Hygiène & Beauté": 1.1},
    "rentree": {"Papeterie": 5.0, "Informatique": 1.6, "Textile": 1.3},
    "black_friday": {"Électronique": 1.9, "Informatique": 1.7, "Électroménager": 1.4},
}
PRODUCT_TAG_BOOST = {  # product tag -> (day tag, factor)
    "ramadan": (("pre_ramadan", "ramadan"), 2.0),
    "eid": (("ramadan_end",), 3.0),
    "adha": (("pre_adha",), 2.5),
    "summer_cool": (("summer",), 5.0),
    "summer_hot": (("summer",), 1.8),
    "winter": (("winter",), 2.5),
    "rentree": (("rentree",), 2.5),
}


def _quantity(rng: random.Random, price: float, ctype: str) -> int:
    if price >= 1000:
        if ctype == "particulier":
            return 2 if rng.random() < 0.05 else 1
        return rng.randint(1, 8) if ctype == "entreprise" else rng.randint(2, 12)
    if price >= 200:
        if ctype == "particulier":
            return rng.choice((1, 1, 1, 2))
        return rng.randint(1, 15) if ctype == "entreprise" else rng.randint(3, 25)
    if ctype == "particulier":
        return rng.choice((1, 1, 2, 2, 3, 4, 6))
    lo, hi = (5, 60) if ctype == "entreprise" else (10, 150)
    return max(lo, min(hi, int(rng.lognormvariate(math.log(lo * 3), 0.6))))


def _remise(rng: random.Random, canal: str, black_friday: bool) -> float:
    r = rng.random()
    if canal == "grossiste":
        return rng.choice((5.0, 5.0, 7.5, 8.0, 10.0, 10.0, 12.0))
    if canal == "en_ligne":
        if black_friday:
            return 0.0 if r < 0.25 else (10.0 if r < 0.6 else 15.0)
        return 0.0 if r < 0.6 else (5.0 if r < 0.85 else (10.0 if r < 0.95 else 15.0))
    return 0.0 if r < 0.75 else (5.0 if r < 0.9 else 10.0)


class _Picker:
    """Weighted pick among a prefix of items (items sorted by availability date)."""

    def __init__(self, keys: list[date], items: list, weights: list[float]):
        self.keys, self.items = keys, items
        self.cum = list(accumulate(weights))

    def pick(self, rng: random.Random, upto: date):
        k = bisect_right(self.keys, upto)
        if k == 0:
            return None
        x = rng.random() * self.cum[k - 1]
        return self.items[bisect_right(self.cum, x, 0, k - 1)]


# --------------------------------------------------------------------------------------------
# Generation
# --------------------------------------------------------------------------------------------


def generate_rows(seed: int = SEED) -> dict[str, list[tuple]]:
    """Generate every table's rows in memory (pure function of ``seed``)."""
    rng = random.Random(seed)
    rows: dict[str, list[tuple]] = {t: [] for t in TABLES}

    # regions & villes
    rows["regions"] = [(i, n) for i, n in enumerate(REGIONS, 1)]
    city_id = {c[0]: i for i, c in enumerate(CITIES, 1)}
    city_coord = {c[0]: (c[2], c[3]) for c in CITIES}
    rows["villes"] = [(i, n, r, lat, lon, pop) for i, (n, r, lat, lon, pop, _w) in enumerate(CITIES, 1)]
    city_weight = {n: (pop / 1000) ** 0.85 * w for n, _r, _la, _lo, pop, w in CITIES}

    # categories & produits
    rows["categories"] = [(i, n) for i, n in enumerate(CATEGORIES, 1)]
    products = []  # dicts
    pid = 0
    for ci, cat in enumerate(CATEGORIES, 1):
        lo, hi = CATEGORY_PARAMS[cat][1]
        for name, brand, price, tags, avail_from, avail_until in PRODUCTS[cat]:
            pid += 1
            cost = round(price * rng.uniform(lo, hi), 2)
            products.append(
                {
                    "id": pid,
                    "nom": name,
                    "cat": cat,
                    "marque": brand,
                    "prix": float(price),
                    "cout": cost,
                    "tags": tags,
                    "from": avail_from or START_DATE,
                    "until": avail_until,
                    "pop": rng.lognormvariate(0, 0.6),
                }
            )
            rows["produits"].append((pid, name, ci, brand, float(price), cost, 0 if avail_until else 1))
    prod_by_key = {(p["nom"], p["marque"]): p for p in products}

    # clients
    city_names = [c[0] for c in CITIES]
    total_w = sum(city_weight.values())
    client_counts = {n: max(10, round(N_CLIENTS * city_weight[n] / total_w)) for n in city_names}
    diff = N_CLIENTS - sum(client_counts.values())
    client_counts["Casablanca"] += diff
    used_emails: set[str] = set()

    def unique_email(local: str, domain: str) -> str:
        email, k = f"{local}@{domain}", 1
        while email in used_emails:
            k += 1
            email = f"{local}{k}@{domain}"
        used_emails.add(email)
        return email

    clients = []  # dicts
    cid = 0
    for cname in city_names:
        for k in range(client_counts[cname]):
            cid += 1
            ctype = rng.choices(("particulier", "entreprise", "revendeur"), (0.6, 0.25, 0.15))[0]
            if k < 3 or rng.random() < 0.55:
                inscr = _rand_date(rng, date(2018, 1, 1), date(2022, 12, 31))
            else:
                inscr = _rand_date(rng, date(2023, 1, 1), date(2025, 12, 15))
            last = rng.choice(LAST_NAMES)
            cin = None
            if ctype == "particulier":
                first = rng.choice(FIRST_NAMES_M if rng.random() < 0.55 else FIRST_NAMES_F)
                nom = f"{first} {last}"
                email = unique_email(
                    f"{_slug(first)}.{_slug(last)}{rng.choice(['', '', str(rng.randint(1, 99))])}",
                    rng.choice(EMAIL_DOMAINS),
                )
            elif ctype == "entreprise":
                style = rng.random()
                if style < 0.4:
                    nom = f"{rng.choice(COMPANY_WORDS)} {rng.choice(COMPANY_ACTIVITIES)} {rng.choice(COMPANY_FORMS)}"
                elif style < 0.75:
                    nom = f"Sté {last} {rng.choice(COMPANY_ACTIVITIES)} {rng.choice(COMPANY_FORMS)}"
                else:
                    nom = f"Groupe {last} {rng.choice(COMPANY_FORMS)}"
                email = unique_email("contact", f"{_slug(nom.replace('Sté ', ''), '-')}.ma")
            else:
                if rng.random() < 0.5:
                    nom = f"{rng.choice(SHOP_TYPES)} {rng.choice(SHOP_NAMES)}"
                else:
                    nom = f"{rng.choice(SHOP_TYPES)} {last}"
                email = unique_email(_slug(f"{nom} {cname}"), "gmail.com")
            if ctype != "entreprise":
                cin = rng.choice(CIN_PREFIXES[cname]) + f"{rng.randint(10_000, 999_999):06d}"
            weight = (
                rng.lognormvariate(0, 0.9) * {"particulier": 1.0, "entreprise": 1.8, "revendeur": 2.5}[ctype]
            )
            clients.append({"id": cid, "type": ctype, "city": cname, "inscr": inscr, "w": weight})
            rows["clients"].append(
                (cid, nom, ctype, city_id[cname], _phone(rng), email, cin, inscr.isoformat())
            )

    client_pickers = {}
    for cname in city_names:
        cl = sorted((c for c in clients if c["city"] == cname), key=lambda c: (c["inscr"], c["id"]))
        client_pickers[cname] = _Picker([c["inscr"] for c in cl], cl, [c["w"] for c in cl])

    # commerciaux (objectif computed after sales)
    reps = []
    rid = 0
    for cname, count, hires in SALES_REPS:
        for k in range(count):
            rid += 1
            male = rng.random() < 0.6
            prenom = rng.choice(FIRST_NAMES_M if male else FIRST_NAMES_F)
            nom = rng.choice(LAST_NAMES)
            hire = hires[k] or _rand_date(rng, date(2012, 1, 1), date(2022, 6, 30))
            seniority = (END_DATE - hire).days / 365.25
            salaire = round(rng.uniform(6000, 9000) + seniority * rng.uniform(350, 650), -2)
            email = unique_email(f"{_slug(prenom)}.{_slug(nom)}", "distrimaroc.ma")
            reps.append(
                {
                    "id": rid,
                    "city": cname,
                    "hire": hire,
                    "perf": rng.lognormvariate(0, 0.35),
                    "row": [
                        rid,
                        nom,
                        prenom,
                        city_id[cname],
                        _phone(rng),
                        email,
                        hire.isoformat(),
                        None,
                        salaire,
                    ],
                }
            )
    rep_cities = sorted({r["city"] for r in reps})
    service_city = {
        c: (
            c
            if c in rep_cities
            else min(rep_cities, key=lambda rc: _haversine(city_coord[c], city_coord[rc]))
        )
        for c in city_names
    }
    rep_pickers = {}
    for rc in rep_cities:
        rl = sorted((r for r in reps if r["city"] == rc), key=lambda r: (r["hire"], r["id"]))
        rep_pickers[rc] = _Picker([r["hire"] for r in rl], rl, [r["perf"] for r in rl])

    # entrepots & stocks
    for i, (wname, wcity, _f) in enumerate(WAREHOUSES, 1):
        rows["entrepots"].append((i, wname, city_id[wcity]))
    sid = 0
    for p in products:
        for wi, (_wname, wcity, wfactor) in enumerate(WAREHOUSES, 1):
            sid += 1
            price = p["prix"]
            if price < 200:
                seuil, qty = rng.randint(80, 300), rng.randint(300, 2500)
            elif price < 1000:
                seuil, qty = rng.randint(15, 40), rng.randint(40, 300)
            else:
                seuil, qty = rng.randint(3, 10), rng.randint(10, 80)
            seuil = max(2, round(seuil * wfactor))
            qty = round(qty * wfactor)
            if p["until"] is not None:
                seuil, qty = 0, rng.randint(0, 4)
            elif rng.random() < 0.06:
                qty = rng.randint(0, seuil - 1)
            maj = _rand_date(rng, date(2025, 12, 20), END_DATE)
            if (p["nom"], wcity) == ("Climatiseur inverter 12000 BTU", "Marrakech"):
                qty, seuil = 0, 10
            if (p["nom"], p["marque"], wcity) == ("Huile de table 5 L", "Lesieur", "Casablanca"):
                qty, seuil = 40, 400
            rows["stocks"].append((sid, p["id"], wi, qty, seuil, maj.isoformat()))

    # ventes & lignes_vente
    days = [START_DATE + timedelta(days=i) for i in range((END_DATE - START_DATE).days + 1)]
    vols = [_day_volume(d) for d in days]
    scale = TARGET_BASE_SALES / sum(vols)
    city_cum = list(accumulate(city_weight[n] for n in city_names))
    drop_cum = list(accumulate(city_weight[n] * (DROP_FACTOR if n == DROP_CITY else 1) for n in city_names))
    lines_weights = (0.2, 0.3, 0.25, 0.15, 0.1)

    ventes = rows["ventes"]
    lignes = rows["lignes_vente"]
    rep_month_ca: dict[int, dict[str, float]] = {r["id"]: {} for r in reps}

    def make_sale(
        d: date,
        tags: set[str],
        cname: str,
        cat_pickers,
        forced_client=None,
        forced_lines=None,
        forced_canal=None,
    ):
        client = forced_client or client_pickers[cname].pick(rng, d)
        if client is None:  # no client registered yet in that city: fall back to Casablanca
            cname = "Casablanca"
            client = client_pickers[cname].pick(rng, d)
        ctype = client["type"]
        t = (d - START_DATE).days / 365.25
        if forced_canal:
            canal = forced_canal
        elif ctype == "particulier":
            online = 0.22 + 0.06 * t + (0.15 if "black_friday" in tags else 0)
            canal = "en_ligne" if rng.random() < online else "magasin"
        elif ctype == "entreprise":
            canal = rng.choices(("magasin", "en_ligne", "grossiste"), (0.3, 0.2 + 0.03 * t, 0.45))[0]
        else:
            canal = "grossiste" if rng.random() < 0.85 else "magasin"
        rep = rep_pickers[service_city[cname]].pick(rng, d)
        vid = len(ventes) + 1
        total = 0.0
        if forced_lines is None:
            n = rng.choices((1, 2, 3, 4, 5), lines_weights)[0]
            chosen, guard = [], 0
            cat_names, cat_cum = cat_pickers[ctype]
            while len(chosen) < n and guard < 30:
                guard += 1
                cat = rng.choices(cat_names, cum_weights=cat_cum)[0]
                p = day_product_pickers[cat].pick(rng)
                if p is not None and p not in chosen:
                    chosen.append(p)
            forced_lines = [(p, _quantity(rng, p["prix"], ctype), None) for p in chosen]
        bf = "black_friday" in tags
        for p, qty, remise in forced_lines:
            pu = round(p["prix"] * PRICE_YEAR_FACTOR[d.year], 2)
            r = _remise(rng, canal, bf) if remise is None else remise
            amount = _round2(qty * pu * (1 - r / 100))
            total += amount
            lignes.append((len(lignes) + 1, vid, p["id"], qty, pu, r, amount))
        age = (END_DATE - d).days
        p_en_cours = 0.85 if age < 7 else 0.5 if age < 14 else 0.2 if age < 21 else 0.0
        if rng.random() < p_en_cours:
            statut = "en_cours"
        elif rng.random() < (0.055 if canal == "en_ligne" else 0.035):
            statut = "annulee"
        else:
            statut = "livree"
        total = round(total, 2)
        ventes.append((vid, d.isoformat(), client["id"], rep["id"], city_id[cname], canal, statut, total))
        if statut != "annulee":
            key = d.strftime("%Y-%m")
            rep_month_ca[rep["id"]][key] = rep_month_ca[rep["id"]].get(key, 0.0) + total

    class _DayProductPicker:
        def __init__(self, items, weights):
            self.items, self.cum = items, list(accumulate(weights))

        def pick(self, r: random.Random):
            if not self.items or self.cum[-1] <= 0:
                return None
            return self.items[bisect_right(self.cum, r.random() * self.cum[-1], 0, len(self.items) - 1)]

    day_product_pickers: dict[str, _DayProductPicker] = {}
    for d, vol in zip(days, vols, strict=True):
        tags = _day_tags(d)
        # per-day product pickers (seasonal products, launches, discontinuations)
        day_product_pickers = {}
        for cat in CATEGORIES:
            items, weights = [], []
            for p in products:
                if p["cat"] != cat or d < p["from"] or (p["until"] is not None and d > p["until"]):
                    continue
                w = p["pop"]
                for ptag in p["tags"]:
                    day_keys, factor = PRODUCT_TAG_BOOST[ptag]
                    if any(k in tags for k in day_keys):
                        w *= factor
                items.append(p)
                weights.append(w)
            day_product_pickers[cat] = _DayProductPicker(items, weights)
        cat_w = {}
        for cat in CATEGORIES:
            w = CATEGORY_PARAMS[cat][0]
            for tag, boosts in CATEGORY_TAG_BOOST.items():
                if tag in tags:
                    w *= boosts.get(cat, 1.0)
            if d.month == 12:
                w *= 1.3 if cat == "Électronique" else 1.0
            cat_w[cat] = w
        cat_pickers = {
            ctype: (CATEGORIES, list(accumulate(cat_w[c] * aff.get(c, 1.0) for c in CATEGORIES)))
            for ctype, aff in TYPE_CATEGORY_AFFINITY.items()
        }

        expected = vol * scale * rng.gauss(1.0, 0.12)
        n_sales = int(expected) + (1 if rng.random() < expected - int(expected) else 0)
        cum = drop_cum if (d.year, d.month) == DROP_MONTH else city_cum
        for _ in range(max(0, n_sales)):
            cname = rng.choices(city_names, cum_weights=cum)[0]
            make_sale(d, tags, cname, cat_pickers)
        if (d.year, d.month) == SPIKE_MONTH:
            for _ in range(SPIKE_EXTRA_PER_DAY):
                make_sale(d, tags | {"summer"}, SPIKE_CITY, cat_pickers)
        if d == OUTLIER_DATE:
            buyer = next(
                c
                for c in clients
                if c["city"] == OUTLIER_CITY and c["type"] == "revendeur" and c["inscr"] <= d
            )
            big = [
                (prod_by_key[('Téléviseur 55" 4K UHD', "Samsung")], 40, 8.0),
                (prod_by_key[("Réfrigérateur No Frost 400 L", "Samsung")], 30, 8.0),
                (prod_by_key[("Machine à laver 8 kg", "LG")], 25, 8.0),
            ]
            make_sale(
                d,
                tags,
                OUTLIER_CITY,
                cat_pickers,
                forced_client=buyer,
                forced_lines=big,
                forced_canal="grossiste",
            )

    # commerciaux objectives: ~ their 2025 average monthly CA x U(0.85, 1.25)
    for r in reps:
        months_2025 = [v for k, v in rep_month_ca[r["id"]].items() if k.startswith("2025")]
        avg = sum(months_2025) / 12 if months_2025 else 0.0
        objectif = max(20_000.0, round(avg * rng.uniform(0.85, 1.25) / 5000) * 5000.0)
        r["row"][7] = objectif
        rows["commerciaux"].append(tuple(r["row"]))
    return rows


def _write_db(path: Path, rows: dict[str, list[tuple]]) -> None:
    con = sqlite3.connect(path)
    try:
        con.execute("PRAGMA journal_mode = OFF")
        con.execute("PRAGMA synchronous = OFF")
        con.executescript(SCHEMA_SQL)
        with con:
            for table in TABLES:
                data = rows[table]
                if data:
                    marks = ",".join("?" * len(data[0]))
                    con.executemany(f"INSERT INTO {table} VALUES ({marks})", data)
        con.executescript(INDEX_SQL)
        con.execute("ANALYZE")
        con.commit()
    finally:
        con.close()


def default_path() -> Path:
    from app.config import get_settings

    return Path(get_settings().demo_database_path)


def build_demo_db(path: str | os.PathLike | None = None, seed: int = SEED) -> dict[str, int]:
    """(Re)build the demo database at ``path`` atomically. Returns row counts per table."""
    target = Path(path) if path is not None else default_path()
    target = target.resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    rows = generate_rows(seed)
    tmp = target.with_name(f"{target.name}.tmp-{os.getpid()}")
    if tmp.exists():
        tmp.unlink()
    try:
        _write_db(tmp, rows)
        os.replace(tmp, target)
    finally:
        if tmp.exists():
            tmp.unlink()
    return {t: len(rows[t]) for t in TABLES}


def _is_valid_demo_db(path: Path) -> bool:
    try:
        con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
        try:
            names = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            return set(TABLES) <= names and con.execute("SELECT COUNT(*) FROM ventes").fetchone()[0] > 0
        finally:
            con.close()
    except sqlite3.Error:
        return False


def ensure_demo_db(path: str | None = None) -> str:
    """Build the demo DB if it is missing (or not a valid demo DB). Returns its absolute path."""
    target = (Path(path) if path is not None else default_path()).resolve()
    if not (target.exists() and _is_valid_demo_db(target)):
        build_demo_db(target)
    return str(target)


def row_counts(path: str | os.PathLike) -> dict[str, int]:
    con = sqlite3.connect(f"file:{Path(path).resolve().as_posix()}?mode=ro", uri=True)
    try:
        return {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES}
    finally:
        con.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate the 'Distribution Maroc' demo SQLite database.")
    parser.add_argument("--force", action="store_true", help="rebuild even if the file already exists")
    parser.add_argument("--path", default=None, help="output file (default: settings.demo_database_path)")
    args = parser.parse_args(argv)

    target = (Path(args.path) if args.path else default_path()).resolve()
    t0 = time.perf_counter()
    if args.force or not (target.exists() and _is_valid_demo_db(target)):
        build_demo_db(target)
        action = "built"
    else:
        action = "already present (use --force to rebuild)"
    counts = row_counts(target)
    print(f"Demo DB {action}: {target}")
    for table, n in counts.items():
        print(f"  {table:<13} {n:>8,}".replace(",", " "))
    print(f"  {'TOTAL':<13} {sum(counts.values()):>8,}".replace(",", " "))
    print(f"Done in {time.perf_counter() - t0:.1f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
