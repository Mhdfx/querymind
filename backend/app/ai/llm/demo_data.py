"""Built-in question → SQL pairs for the offline demo provider (fallback when benchmark files are
absent). SQLite dialect, CONTRACT §3 schema. CA = SUM(ventes.montant_ht) on non-cancelled sales."""
from __future__ import annotations

_NC = "v.statut <> 'annulee'"

# (question, sql, context-question-for-follow-ups or None)
BUILTIN: list[tuple[str, str, str | None]] = [
    # ---- the 7 showcase questions -------------------------------------------------------------
    ("Quel est le chiffre d'affaires par ville au 3e trimestre 2025 ?",
     "SELECT vi.nom AS ville, ROUND(SUM(v.montant_ht), 2) AS ca FROM ventes v "
     "JOIN villes vi ON vi.id = v.ville_id WHERE " + _NC + " "
     "AND v.date_vente BETWEEN '2025-07-01' AND '2025-09-30' GROUP BY vi.nom ORDER BY ca DESC", None),
    ("Top 10 des produits les plus vendus en 2025",
     "SELECT p.nom AS produit, SUM(lv.quantite) AS quantite_vendue FROM lignes_vente lv "
     "JOIN ventes v ON v.id = lv.vente_id JOIN produits p ON p.id = lv.produit_id "
     "WHERE " + _NC + " AND strftime('%Y', v.date_vente) = '2025' "
     "GROUP BY p.id, p.nom ORDER BY quantite_vendue DESC LIMIT 10", None),
    ("Monthly revenue trend in 2024",
     "SELECT strftime('%Y-%m', v.date_vente) AS mois, ROUND(SUM(v.montant_ht), 2) AS ca FROM ventes v "
     "WHERE " + _NC + " AND strftime('%Y', v.date_vente) = '2024' GROUP BY mois ORDER BY mois", None),
    ("Which sales rep had the highest revenue in 2025?",
     "SELECT c.prenom || ' ' || c.nom AS commercial, ROUND(SUM(v.montant_ht), 2) AS ca FROM ventes v "
     "JOIN commerciaux c ON c.id = v.commercial_id WHERE " + _NC + " "
     "AND strftime('%Y', v.date_vente) = '2025' GROUP BY c.id, c.prenom, c.nom ORDER BY ca DESC LIMIT 1", None),
    ("chhal bi3na f Casablanca f 2025?",
     "SELECT ROUND(SUM(v.montant_ht), 2) AS ca FROM ventes v JOIN villes vi ON vi.id = v.ville_id "
     "WHERE " + _NC + " AND vi.nom = 'Casablanca' AND strftime('%Y', v.date_vente) = '2025'", None),
    ("achno homa les categories li jabo ktar CA?",
     "SELECT c.nom AS categorie, ROUND(SUM(lv.montant_ht), 2) AS ca FROM lignes_vente lv "
     "JOIN ventes v ON v.id = lv.vente_id JOIN produits p ON p.id = lv.produit_id "
     "JOIN categories c ON c.id = p.categorie_id WHERE " + _NC + " GROUP BY c.nom ORDER BY ca DESC", None),
    ("Et compare avec le T3 2024",
     "SELECT vi.nom AS ville, "
     "ROUND(SUM(CASE WHEN v.date_vente BETWEEN '2025-07-01' AND '2025-09-30' THEN v.montant_ht ELSE 0 END), 2) AS ca_t3_2025, "
     "ROUND(SUM(CASE WHEN v.date_vente BETWEEN '2024-07-01' AND '2024-09-30' THEN v.montant_ht ELSE 0 END), 2) AS ca_t3_2024 "
     "FROM ventes v JOIN villes vi ON vi.id = v.ville_id WHERE " + _NC + " "
     "AND (v.date_vente BETWEEN '2024-07-01' AND '2024-09-30' OR v.date_vente BETWEEN '2025-07-01' AND '2025-09-30') "
     "GROUP BY vi.nom ORDER BY ca_t3_2025 DESC",
     "Quel est le chiffre d'affaires par ville au 3e trimestre 2025 ?"),
    # ---- other common questions ---------------------------------------------------------------
    ("Quel est le chiffre d'affaires total en 2025 ?",
     "SELECT ROUND(SUM(v.montant_ht), 2) AS ca FROM ventes v WHERE " + _NC + " "
     "AND strftime('%Y', v.date_vente) = '2025'", None),
    ("Chiffre d'affaires par année",
     "SELECT strftime('%Y', v.date_vente) AS annee, ROUND(SUM(v.montant_ht), 2) AS ca FROM ventes v "
     "WHERE " + _NC + " GROUP BY annee ORDER BY annee", None),
    ("Chiffre d'affaires par trimestre en 2025",
     "SELECT 'T' || ((CAST(strftime('%m', v.date_vente) AS INTEGER) + 2) / 3) AS trimestre, "
     "ROUND(SUM(v.montant_ht), 2) AS ca FROM ventes v WHERE " + _NC + " "
     "AND strftime('%Y', v.date_vente) = '2025' GROUP BY trimestre ORDER BY trimestre", None),
    ("Chiffre d'affaires par région en 2025",
     "SELECT r.nom AS region, ROUND(SUM(v.montant_ht), 2) AS ca FROM ventes v "
     "JOIN villes vi ON vi.id = v.ville_id JOIN regions r ON r.id = vi.region_id WHERE " + _NC + " "
     "AND strftime('%Y', v.date_vente) = '2025' GROUP BY r.nom ORDER BY ca DESC", None),
    ("Chiffre d'affaires par ville en 2025",
     "SELECT vi.nom AS ville, ROUND(SUM(v.montant_ht), 2) AS ca FROM ventes v "
     "JOIN villes vi ON vi.id = v.ville_id WHERE " + _NC + " "
     "AND strftime('%Y', v.date_vente) = '2025' GROUP BY vi.nom ORDER BY ca DESC", None),
    ("Carte du chiffre d'affaires par ville",
     "SELECT vi.nom AS ville, vi.latitude, vi.longitude, ROUND(SUM(v.montant_ht), 2) AS ca FROM ventes v "
     "JOIN villes vi ON vi.id = v.ville_id WHERE " + _NC + " "
     "GROUP BY vi.nom, vi.latitude, vi.longitude ORDER BY ca DESC", None),
    ("Évolution mensuelle du chiffre d'affaires de Casablanca en 2025",
     "SELECT strftime('%Y-%m', v.date_vente) AS mois, ROUND(SUM(v.montant_ht), 2) AS ca FROM ventes v "
     "JOIN villes vi ON vi.id = v.ville_id WHERE " + _NC + " AND vi.nom = 'Casablanca' "
     "AND strftime('%Y', v.date_vente) = '2025' GROUP BY mois ORDER BY mois", None),
    ("Évolution mensuelle du nombre de ventes en 2025",
     "SELECT strftime('%Y-%m', v.date_vente) AS mois, COUNT(*) AS nb_ventes FROM ventes v "
     "WHERE " + _NC + " AND strftime('%Y', v.date_vente) = '2025' GROUP BY mois ORDER BY mois", None),
    ("Répartition du chiffre d'affaires par canal de vente en 2025",
     "SELECT v.canal, ROUND(SUM(v.montant_ht), 2) AS ca FROM ventes v WHERE " + _NC + " "
     "AND strftime('%Y', v.date_vente) = '2025' GROUP BY v.canal ORDER BY ca DESC", None),
    ("Répartition du chiffre d'affaires par type de client en 2025",
     "SELECT cl.type_client, ROUND(SUM(v.montant_ht), 2) AS ca FROM ventes v "
     "JOIN clients cl ON cl.id = v.client_id WHERE " + _NC + " "
     "AND strftime('%Y', v.date_vente) = '2025' GROUP BY cl.type_client ORDER BY ca DESC", None),
    ("Quel est le panier moyen par canal en 2025 ?",
     "SELECT v.canal, ROUND(AVG(v.montant_ht), 2) AS panier_moyen FROM ventes v WHERE " + _NC + " "
     "AND strftime('%Y', v.date_vente) = '2025' GROUP BY v.canal ORDER BY panier_moyen DESC", None),
    ("Marge brute par catégorie en 2025",
     "SELECT c.nom AS categorie, ROUND(SUM((lv.prix_unitaire_ht * (1 - lv.remise_pct / 100.0) "
     "- p.cout_unitaire_ht) * lv.quantite), 2) AS marge FROM lignes_vente lv "
     "JOIN ventes v ON v.id = lv.vente_id JOIN produits p ON p.id = lv.produit_id "
     "JOIN categories c ON c.id = p.categorie_id WHERE " + _NC + " "
     "AND strftime('%Y', v.date_vente) = '2025' GROUP BY c.nom ORDER BY marge DESC", None),
    ("Top 5 des clients par chiffre d'affaires",
     "SELECT cl.nom AS client, ROUND(SUM(v.montant_ht), 2) AS ca FROM ventes v "
     "JOIN clients cl ON cl.id = v.client_id WHERE " + _NC + " "
     "GROUP BY cl.id, cl.nom ORDER BY ca DESC LIMIT 5", None),
    ("Top 10 brands by revenue in 2025",
     "SELECT p.marque, ROUND(SUM(lv.montant_ht), 2) AS ca FROM lignes_vente lv "
     "JOIN ventes v ON v.id = lv.vente_id JOIN produits p ON p.id = lv.produit_id "
     "WHERE " + _NC + " AND strftime('%Y', v.date_vente) = '2025' "
     "GROUP BY p.marque ORDER BY ca DESC LIMIT 10", None),
    ("Revenue by sales channel in 2025",
     "SELECT v.canal, ROUND(SUM(v.montant_ht), 2) AS ca FROM ventes v WHERE " + _NC + " "
     "AND strftime('%Y', v.date_vente) = '2025' GROUP BY v.canal ORDER BY ca DESC", None),
    ("How many orders were cancelled in 2025?",
     "SELECT COUNT(*) AS ventes_annulees FROM ventes v WHERE v.statut = 'annulee' "
     "AND strftime('%Y', v.date_vente) = '2025'", None),
    ("Number of customers by city",
     "SELECT vi.nom AS ville, COUNT(*) AS nb_clients FROM clients cl "
     "JOIN villes vi ON vi.id = cl.ville_id GROUP BY vi.nom ORDER BY nb_clients DESC", None),
    ("Combien de clients par type ?",
     "SELECT cl.type_client, COUNT(*) AS nb_clients FROM clients cl GROUP BY cl.type_client "
     "ORDER BY nb_clients DESC", None),
    ("Average discount by product category",
     "SELECT c.nom AS categorie, ROUND(AVG(lv.remise_pct), 2) AS remise_moyenne_pct FROM lignes_vente lv "
     "JOIN produits p ON p.id = lv.produit_id JOIN categories c ON c.id = p.categorie_id "
     "GROUP BY c.nom ORDER BY remise_moyenne_pct DESC", None),
    ("Quels produits sont sous le seuil d'alerte de stock ?",
     "SELECT p.nom AS produit, e.nom AS entrepot, s.quantite, s.seuil_alerte FROM stocks s "
     "JOIN produits p ON p.id = s.produit_id JOIN entrepots e ON e.id = s.entrepot_id "
     "WHERE s.quantite < s.seuil_alerte ORDER BY s.quantite ASC", None),
    ("Stock total par entrepôt",
     "SELECT e.nom AS entrepot, SUM(s.quantite) AS stock_total FROM stocks s "
     "JOIN entrepots e ON e.id = s.entrepot_id GROUP BY e.nom ORDER BY stock_total DESC", None),
    ("Combien de produits actifs par catégorie ?",
     "SELECT c.nom AS categorie, COUNT(*) AS nb_produits FROM produits p "
     "JOIN categories c ON c.id = p.categorie_id WHERE p.actif = 1 GROUP BY c.nom ORDER BY nb_produits DESC",
     None),
    ("Chiffre d'affaires par commercial en 2025",
     "SELECT c.prenom || ' ' || c.nom AS commercial, ROUND(SUM(v.montant_ht), 2) AS ca FROM ventes v "
     "JOIN commerciaux c ON c.id = v.commercial_id WHERE " + _NC + " "
     "AND strftime('%Y', v.date_vente) = '2025' GROUP BY c.id, c.prenom, c.nom ORDER BY ca DESC", None),
    # ---- darija -------------------------------------------------------------------------------
    ("chhal mn zbon 3ndna f kol mdina?",
     "SELECT vi.nom AS ville, COUNT(*) AS nb_clients FROM clients cl "
     "JOIN villes vi ON vi.id = cl.ville_id GROUP BY vi.nom ORDER BY nb_clients DESC", None),
    ("chno homa sel3at li tba3o ktar f 2024?",
     "SELECT p.nom AS produit, SUM(lv.quantite) AS quantite_vendue FROM lignes_vente lv "
     "JOIN ventes v ON v.id = lv.vente_id JOIN produits p ON p.id = lv.produit_id "
     "WHERE " + _NC + " AND strftime('%Y', v.date_vente) = '2024' "
     "GROUP BY p.id, p.nom ORDER BY quantite_vendue DESC LIMIT 10", None),
    ("chhal dkhlna f kol chhar f 2025?",
     "SELECT strftime('%Y-%m', v.date_vente) AS mois, ROUND(SUM(v.montant_ht), 2) AS ca FROM ventes v "
     "WHERE " + _NC + " AND strftime('%Y', v.date_vente) = '2025' GROUP BY mois ORDER BY mois", None),
    ("chkoun l commercial li bi3 ktar f 2025?",
     "SELECT c.prenom || ' ' || c.nom AS commercial, ROUND(SUM(v.montant_ht), 2) AS ca FROM ventes v "
     "JOIN commerciaux c ON c.id = v.commercial_id WHERE " + _NC + " "
     "AND strftime('%Y', v.date_vente) = '2025' GROUP BY c.id, c.prenom, c.nom ORDER BY ca DESC LIMIT 1", None),
    ("chhal mn commande t annulat f 2025?",
     "SELECT COUNT(*) AS ventes_annulees FROM ventes v WHERE v.statut = 'annulee' "
     "AND strftime('%Y', v.date_vente) = '2025'", None),
]

SHOWCASE_QUESTIONS: list[str] = [q for q, _, _ in BUILTIN[:7]]
EXAMPLE_QUESTIONS_FR = [
    "Quel est le chiffre d'affaires par ville au 3e trimestre 2025 ?",
    "Top 10 des produits les plus vendus en 2025",
    "Évolution mensuelle du chiffre d'affaires de Casablanca en 2025",
    "Marge brute par catégorie en 2025",
]
EXAMPLE_QUESTIONS_EN = [
    "Monthly revenue trend in 2024",
    "Which sales rep had the highest revenue in 2025?",
    "Revenue by sales channel in 2025",
    "Number of customers by city",
]
