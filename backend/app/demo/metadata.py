"""Static metadata about the demo database "Distribution Maroc" (CONTRACT.md §3).

Imported by core to seed the app DB (glossary, semantic dictionary) and to build the
``SecurityPolicy`` of each role. Shapes match ``app.ai.contracts``:

- ``SENSITIVE_COLUMNS`` / ``HIDDEN_FOR_METIER``: ``dict[table, list[column]]`` — same shape as
  ``SecurityPolicy.masked_columns`` / ``SecurityPolicy.hidden_columns``.
- ``DEFAULT_GLOSSARY``: ``list[{"term", "definition", "sql_hint"}]`` — ``GlossaryTerm(**item)``.
- ``TABLE_DESCRIPTIONS``: ``dict[table, {"description", "columns"}]`` — ``TableDoc(**doc)``.
"""

from __future__ import annotations

DEMO_DATASOURCE_NAME = "Distribution Maroc (démo)"

# Columns masked in results for role "metier" (CONTRACT §3).
SENSITIVE_COLUMNS: dict[str, list[str]] = {
    "clients": ["telephone", "email", "cin"],
    "commerciaux": ["telephone", "email", "salaire_mensuel"],
}

# Columns that role "metier" may not even reference in SQL (CONTRACT §3).
HIDDEN_FOR_METIER: dict[str, list[str]] = {
    "commerciaux": ["salaire_mensuel"],
}

# Ramadan / Aïd dates actually used by the generator (Morocco calendar).
RAMADAN_PERIODS: dict[int, tuple[str, str]] = {
    2023: ("2023-03-23", "2023-04-21"),
    2024: ("2024-03-12", "2024-04-09"),
    2025: ("2025-03-02", "2025-03-30"),
}

_NOT_CANCELLED = "ventes.statut <> 'annulee'"

DEFAULT_GLOSSARY: list[dict[str, str]] = [
    {
        "term": "CA",
        "definition": "Chiffre d'affaires hors taxes (MAD) : somme des montants HT des ventes non annulées.",
        "sql_hint": f"SUM(ventes.montant_ht) WHERE {_NOT_CANCELLED}",
    },
    {
        "term": "chiffre d'affaires",
        "definition": "Synonyme de CA : somme des montants HT des ventes non annulées (en dirhams, MAD).",
        "sql_hint": f"SUM(ventes.montant_ht) WHERE {_NOT_CANCELLED}",
    },
    {
        "term": "marge",
        "definition": "Marge brute : (prix de vente HT après remise - coût unitaire HT) × quantité, "
        "sur les lignes de vente.",
        "sql_hint": "SUM((lv.prix_unitaire_ht * (1 - lv.remise_pct / 100.0) - p.cout_unitaire_ht) * lv.quantite) "
        "FROM lignes_vente lv JOIN produits p ON p.id = lv.produit_id "
        "JOIN ventes v ON v.id = lv.vente_id WHERE v.statut <> 'annulee'",
    },
    {
        "term": "taux de marge",
        "definition": "Marge brute divisée par le chiffre d'affaires des lignes concernées, en %.",
        "sql_hint": "100.0 * SUM((lv.prix_unitaire_ht * (1 - lv.remise_pct / 100.0) - p.cout_unitaire_ht) * lv.quantite) "
        "/ SUM(lv.montant_ht)",
    },
    {
        "term": "client actif",
        "definition": "Client ayant au moins une vente non annulée dans les 90 jours précédant la date "
        "maximale présente dans les données.",
        "sql_hint": "client_id IN (SELECT client_id FROM ventes WHERE statut <> 'annulee' AND date_vente >= "
        "date((SELECT MAX(date_vente) FROM ventes), '-90 days'))",
    },
    {
        "term": "panier moyen",
        "definition": "Montant HT moyen d'une vente non annulée.",
        "sql_hint": f"AVG(ventes.montant_ht) WHERE {_NOT_CANCELLED}",
    },
    {
        "term": "trimestre",
        "definition": "Trimestre civil : T1 = janvier-mars, T2 = avril-juin, T3 = juillet-septembre, "
        "T4 = octobre-décembre.",
        "sql_hint": "(CAST(strftime('%m', ventes.date_vente) AS INTEGER) + 2) / 3",
    },
    {
        "term": "T1",
        "definition": "Premier trimestre civil (janvier à mars).",
        "sql_hint": "strftime('%m', ventes.date_vente) BETWEEN '01' AND '03'",
    },
    {
        "term": "T2",
        "definition": "Deuxième trimestre civil (avril à juin).",
        "sql_hint": "strftime('%m', ventes.date_vente) BETWEEN '04' AND '06'",
    },
    {
        "term": "T3",
        "definition": "Troisième trimestre civil (juillet à septembre).",
        "sql_hint": "strftime('%m', ventes.date_vente) BETWEEN '07' AND '09'",
    },
    {
        "term": "T4",
        "definition": "Quatrième trimestre civil (octobre à décembre).",
        "sql_hint": "strftime('%m', ventes.date_vente) BETWEEN '10' AND '12'",
    },
    {
        "term": "nombre de commandes",
        "definition": "Nombre de ventes (commandes) non annulées.",
        "sql_hint": f"COUNT(*) FROM ventes WHERE {_NOT_CANCELLED}",
    },
    {
        "term": "quantité vendue",
        "definition": "Somme des quantités des lignes de vente des ventes non annulées.",
        "sql_hint": "SUM(lv.quantite) FROM lignes_vente lv JOIN ventes v ON v.id = lv.vente_id "
        "WHERE v.statut <> 'annulee'",
    },
    {
        "term": "taux d'annulation",
        "definition": "Part des ventes au statut 'annulee' parmi toutes les ventes, en %.",
        "sql_hint": "100.0 * SUM(CASE WHEN statut = 'annulee' THEN 1 ELSE 0 END) / COUNT(*) FROM ventes",
    },
    {
        "term": "rupture de stock",
        "definition": "Stock en alerte : quantité disponible inférieure au seuil d'alerte "
        "(rupture totale si quantité = 0).",
        "sql_hint": "stocks.quantite < stocks.seuil_alerte",
    },
    {
        "term": "objectif atteint",
        "definition": "Un commercial atteint son objectif quand son CA mensuel (ventes non annulées) "
        "est supérieur ou égal à commerciaux.objectif_mensuel_ht.",
        "sql_hint": "SUM(ventes.montant_ht) >= commerciaux.objectif_mensuel_ht, groupé par commercial et "
        "strftime('%Y-%m', ventes.date_vente)",
    },
    {
        "term": "Ramadan",
        "definition": "Mois de Ramadan au Maroc : 2023-03-23→2023-04-21, 2024-03-12→2024-04-09, "
        "2025-03-02→2025-03-30.",
        "sql_hint": "(date_vente BETWEEN '2023-03-23' AND '2023-04-21' OR date_vente BETWEEN '2024-03-12' "
        "AND '2024-04-09' OR date_vente BETWEEN '2025-03-02' AND '2025-03-30')",
    },
]

TABLE_DESCRIPTIONS: dict[str, dict] = {
    "regions": {
        "description": "Les 12 régions administratives du Maroc (découpage de 2015).",
        "columns": {
            "id": "Identifiant de la région.",
            "nom": "Nom officiel de la région (ex. 'Casablanca-Settat').",
        },
    },
    "villes": {
        "description": "Villes où l'entreprise a des clients, commerciaux ou entrepôts, avec coordonnées "
        "GPS réelles et population approximative.",
        "columns": {
            "id": "Identifiant de la ville.",
            "nom": "Nom de la ville (ex. 'Casablanca', 'Fès', 'Tanger').",
            "region_id": "Région de la ville (clé étrangère vers regions.id).",
            "latitude": "Latitude en degrés décimaux (WGS84).",
            "longitude": "Longitude en degrés décimaux (WGS84).",
            "population": "Population approximative (nombre d'habitants, recensement 2014).",
        },
    },
    "categories": {
        "description": "Familles de produits vendus (alimentation, boissons, électroménager, etc.).",
        "columns": {
            "id": "Identifiant de la catégorie.",
            "nom": "Nom de la catégorie (ex. 'Électroménager', 'Papeterie').",
        },
    },
    "produits": {
        "description": "Catalogue des produits distribués, avec prix de vente et coût d'achat actuels en "
        "dirhams HT.",
        "columns": {
            "id": "Identifiant du produit.",
            "nom": "Désignation commerciale du produit (ex. 'Huile de table 5 L').",
            "categorie_id": "Catégorie du produit (clé étrangère vers categories.id).",
            "marque": "Marque du produit (ex. 'Lesieur', 'Samsung').",
            "prix_unitaire_ht": "Prix de vente catalogue actuel, en MAD HT (les ventes passées peuvent avoir "
            "un prix légèrement inférieur, voir lignes_vente.prix_unitaire_ht).",
            "cout_unitaire_ht": "Coût d'achat unitaire en MAD HT (sert au calcul de la marge).",
            "actif": "1 si le produit est encore au catalogue, 0 s'il est arrêté.",
        },
    },
    "clients": {
        "description": "Clients de l'entreprise : particuliers, entreprises et revendeurs (épiceries, "
        "drogueries, superettes…).",
        "columns": {
            "id": "Identifiant du client.",
            "nom": "Nom complet du client (personne ou raison sociale).",
            "type_client": "Type de client : 'particulier', 'entreprise' ou 'revendeur'.",
            "ville_id": "Ville du client (clé étrangère vers villes.id).",
            "telephone": "Téléphone mobile (06/07…) — donnée personnelle sensible.",
            "email": "Adresse e-mail — donnée personnelle sensible.",
            "cin": "Numéro de carte d'identité nationale (CIN), vide pour les entreprises — donnée sensible.",
            "date_inscription": "Date de création du compte client (AAAA-MM-JJ).",
        },
    },
    "commerciaux": {
        "description": "Force de vente : commerciaux rattachés à une ville, avec leur objectif mensuel.",
        "columns": {
            "id": "Identifiant du commercial.",
            "nom": "Nom de famille du commercial.",
            "prenom": "Prénom du commercial.",
            "ville_id": "Ville de rattachement (clé étrangère vers villes.id).",
            "telephone": "Téléphone professionnel — donnée sensible.",
            "email": "E-mail professionnel — donnée sensible.",
            "date_embauche": "Date d'embauche (AAAA-MM-JJ).",
            "objectif_mensuel_ht": "Objectif de chiffre d'affaires mensuel en MAD HT.",
            "salaire_mensuel": "Salaire mensuel brut en MAD — donnée confidentielle (RH).",
        },
    },
    "entrepots": {
        "description": "Entrepôts / plateformes logistiques de l'entreprise.",
        "columns": {
            "id": "Identifiant de l'entrepôt.",
            "nom": "Nom de l'entrepôt (ville et zone industrielle).",
            "ville_id": "Ville de l'entrepôt (clé étrangère vers villes.id).",
        },
    },
    "stocks": {
        "description": "État actuel du stock de chaque produit dans chaque entrepôt.",
        "columns": {
            "id": "Identifiant de la ligne de stock.",
            "produit_id": "Produit (clé étrangère vers produits.id).",
            "entrepot_id": "Entrepôt (clé étrangère vers entrepots.id).",
            "quantite": "Quantité disponible en unités.",
            "seuil_alerte": "Seuil de réapprovisionnement : en dessous, le stock est en alerte.",
            "date_maj": "Date de dernière mise à jour du stock (AAAA-MM-JJ).",
        },
    },
    "ventes": {
        "description": "En-têtes des ventes (commandes) du 2023-01-01 au 2025-12-31. Le chiffre d'affaires "
        "se calcule sur les ventes dont le statut n'est pas 'annulee'.",
        "columns": {
            "id": "Identifiant de la vente.",
            "date_vente": "Date de la vente (texte ISO AAAA-MM-JJ ; utiliser strftime pour mois/année).",
            "client_id": "Client acheteur (clé étrangère vers clients.id).",
            "commercial_id": "Commercial responsable de la vente (clé étrangère vers commerciaux.id).",
            "ville_id": "Ville de la vente / livraison (clé étrangère vers villes.id).",
            "canal": "Canal de vente : 'magasin', 'en_ligne' ou 'grossiste'.",
            "statut": "Statut : 'livree', 'annulee' ou 'en_cours'.",
            "montant_ht": "Montant total HT de la vente en MAD (= somme des montants HT de ses lignes).",
        },
    },
    "lignes_vente": {
        "description": "Détail des ventes : une ligne par produit vendu dans une vente.",
        "columns": {
            "id": "Identifiant de la ligne.",
            "vente_id": "Vente parente (clé étrangère vers ventes.id).",
            "produit_id": "Produit vendu (clé étrangère vers produits.id).",
            "quantite": "Quantité vendue (unités).",
            "prix_unitaire_ht": "Prix unitaire HT appliqué au moment de la vente, avant remise (MAD).",
            "remise_pct": "Remise accordée en pourcentage (0 à 15).",
            "montant_ht": "Montant HT de la ligne = quantite × prix_unitaire_ht × (1 - remise_pct/100), "
            "arrondi à 2 décimales.",
        },
    },
}

__all__ = [
    "DEFAULT_GLOSSARY",
    "DEMO_DATASOURCE_NAME",
    "HIDDEN_FOR_METIER",
    "RAMADAN_PERIODS",
    "SENSITIVE_COLUMNS",
    "TABLE_DESCRIPTIONS",
]
