// Realistic fake data for NEXT_PUBLIC_MOCK=1 (offline UI development, no backend needed).
// Values are illustrative, shaped like the "Distribution Maroc" demo DB (CONTRACT §3).
import type {
  AskResult,
  AuditEntry,
  DataSource,
  DevAccount,
  Dictionary,
  GlossaryTerm,
  Stats,
  TableInfo,
  User,
} from "./types";

export const MOCK_USERS: (User & { password: string })[] = [
  { id: 1, email: "admin@querymind.ma", name: "Admin QueryMind", role: "admin", password: "password" },
  { id: 2, email: "analyste@querymind.ma", name: "Salma Analyste", role: "analyst", password: "password" },
  { id: 3, email: "metier@querymind.ma", name: "Youssef Manager", role: "metier", password: "password" },
];

export const MOCK_DEV_ACCOUNTS: DevAccount[] = MOCK_USERS.map(({ email, role, name }) => ({ email, role, name }));

export const MOCK_DATASOURCES: DataSource[] = [
  { id: 1, name: "Distribution Maroc (démo)", dialect: "sqlite", url: "sqlite:///data/demo_distribution.sqlite", created_at: "2026-12-01T09:00:00Z" },
  { id: 2, name: "ERP Ventes (Postgres)", dialect: "postgresql", url: "postgresql://bi_reader:****@db.local:5432/erp", created_at: "2026-12-03T14:20:00Z" },
];

const base: Omit<AskResult, "status" | "question"> = {
  language: "fr",
  intent: "data",
  sql: null,
  sql_explanation: null,
  columns: [],
  rows: [],
  row_count: 0,
  truncated: false,
  chart: null,
  summary: null,
  follow_ups: [],
  insights: [],
  confidence: 0,
  attempts: 1,
  tables_used: [],
  masked_columns: [],
  clarification_question: null,
  error: null,
  latency_ms: 0,
  tokens: { input: 0, output: 0 },
  provider: "demo",
  model: "demo",
  demo_mode: true,
};

const villesT3_2025: [string, number][] = [
  ["Casablanca", 18452310.42],
  ["Rabat", 9127845.1],
  ["Marrakech", 7734120.55],
  ["Tanger", 7210988.3],
  ["Fès", 6011245.0],
  ["Agadir", 4987602.75],
  ["Meknès", 3876410.2],
  ["Oujda", 3104552.9],
  ["Kénitra", 2988310.4],
  ["Tétouan", 2511870.65],
  ["El Jadida", 2106540.0],
  ["Safi", 1784320.8],
];
const t3_2024: Record<string, number> = {
  Casablanca: 16870455.2, Rabat: 8541200.0, Marrakech: 7920110.4, Tanger: 6402315.9, "Fès": 5788120.1,
  Agadir: 4410980.0, "Meknès": 3790045.6, Oujda: 2950120.3, "Kénitra": 2612480.0, "Tétouan": 2398760.2,
  "El Jadida": 2015400.5, Safi: 1820445.0,
};

const months2024 = [3820455, 3610220, 4987310, 4102335, 4255980, 4689120, 5502310, 5876440, 4610550, 4720980, 5398110, 6604215];

type Showcase = { match: RegExp; build: (q: string) => AskResult };


const showcases: Showcase[] = [
  {
    match: /compare.*t3 2024|t3 2024/i,
    build: (q) => ({
      ...base,
      status: "ok",
      question: q,
      sql: `SELECT v.nom AS ville,\n       SUM(CASE WHEN ve.date_vente BETWEEN '2025-07-01' AND '2025-09-30' THEN ve.montant_ht ELSE 0 END) AS ca_t3_2025,\n       SUM(CASE WHEN ve.date_vente BETWEEN '2024-07-01' AND '2024-09-30' THEN ve.montant_ht ELSE 0 END) AS ca_t3_2024\nFROM ventes ve\nJOIN villes v ON v.id = ve.ville_id\nWHERE ve.statut <> 'annulee'\n  AND (ve.date_vente BETWEEN '2025-07-01' AND '2025-09-30'\n    OR ve.date_vente BETWEEN '2024-07-01' AND '2024-09-30')\nGROUP BY v.nom\nORDER BY ca_t3_2025 DESC\nLIMIT 1000;`,
      sql_explanation:
        "J'ai repris la requête précédente et calculé, pour chaque ville, le chiffre d'affaires hors ventes annulées sur deux périodes : juillet–septembre 2025 et juillet–septembre 2024, côte à côte.",
      columns: [
        { name: "ville", type: "text" },
        { name: "ca_t3_2025", type: "number" },
        { name: "ca_t3_2024", type: "number" },
      ],
      rows: villesT3_2025.map(([v, ca]) => [v, ca, t3_2024[v]]),
      row_count: 12,
      chart: { type: "bar", x: "ville", y: ["ca_t3_2025", "ca_t3_2024"], series: null, title: "CA T3 2025 vs T3 2024 par ville" },
      summary:
        "Le CA du T3 2025 progresse de 7,9 % sur un an (77,9 M MAD contre 72,2 M MAD). Tanger (+12,6 %) et Kénitra (+14,4 %) tirent la croissance ; Marrakech recule de 2,3 %.",
      follow_ups: [
        "Pourquoi Marrakech a-t-elle reculé au T3 2025 ?",
        "Quelle catégorie explique la hausse à Tanger ?",
        "Affiche l'évolution mensuelle de Casablanca sur 2024–2025",
      ],
      insights: [
        { kind: "peak", text: "Kénitra : +14,4 %, plus forte hausse" },
        { kind: "drop", text: "Marrakech : −2,3 % sur un an" },
        { kind: "trend", text: "10 villes sur 12 en croissance" },
      ],
      confidence: 0.88,
      tables_used: ["ventes", "villes"],
      latency_ms: 2380,
      tokens: { input: 1840, output: 312 },
    }),
  },
  {
    match: /chiffre d'affaires par ville|ca par ville/i,
    build: (q) => ({
      ...base,
      status: "ok",
      question: q,
      sql: `SELECT v.nom AS ville,\n       SUM(ve.montant_ht) AS chiffre_affaires\nFROM ventes ve\nJOIN villes v ON v.id = ve.ville_id\nWHERE ve.statut <> 'annulee'\n  AND ve.date_vente BETWEEN '2025-07-01' AND '2025-09-30'\nGROUP BY v.nom\nORDER BY chiffre_affaires DESC\nLIMIT 1000;`,
      sql_explanation:
        "J'ai additionné le montant hors taxes de toutes les ventes non annulées passées entre le 1er juillet et le 30 septembre 2025, regroupées par ville, de la plus forte à la plus faible.",
      columns: [
        { name: "ville", type: "text" },
        { name: "chiffre_affaires", type: "number" },
      ],
      rows: villesT3_2025.map(([v, ca]) => [v, ca]),
      row_count: 12,
      chart: { type: "bar", x: "ville", y: ["chiffre_affaires"], series: null, title: "Chiffre d'affaires par ville — T3 2025" },
      summary:
        "Au T3 2025, Casablanca représente 23,7 % du chiffre d'affaires (18,5 M MAD), soit deux fois Rabat, deuxième avec 9,1 M MAD.",
      follow_ups: ["Et compare avec le T3 2024", "Quels produits se vendent le mieux à Casablanca ?", "Répartition par canal de vente au T3 2025"],
      insights: [
        { kind: "peak", text: "Casablanca : 23,7 % du CA" },
        { kind: "trend", text: "Top 3 villes = 45 % du total" },
      ],
      confidence: 0.91,
      tables_used: ["ventes", "villes"],
      latency_ms: 2140,
      tokens: { input: 1200, output: 300 },
    }),
  },
  {
    match: /top 10.*produits|produits les plus vendus/i,
    build: (q) => ({
      ...base,
      status: "ok",
      question: q,
      sql: `SELECT p.nom AS produit,\n       c.nom AS categorie,\n       SUM(lv.quantite) AS quantite_vendue\nFROM lignes_vente lv\nJOIN ventes ve ON ve.id = lv.vente_id\nJOIN produits p ON p.id = lv.produit_id\nJOIN categories c ON c.id = p.categorie_id\nWHERE ve.statut <> 'annulee'\n  AND strftime('%Y', ve.date_vente) = '2025'\nGROUP BY p.id, p.nom, c.nom\nORDER BY quantite_vendue DESC\nLIMIT 10;`,
      sql_explanation:
        "J'ai compté les quantités vendues de chaque produit sur l'année 2025 (ventes non annulées) et gardé les 10 plus élevées.",
      columns: [
        { name: "produit", type: "text" },
        { name: "categorie", type: "text" },
        { name: "quantite_vendue", type: "number" },
      ],
      rows: [
        ["Huile d'olive Atlas 1L", "Épicerie", 18420],
        ["Thé vert Sultan 500g", "Épicerie", 16985],
        ["Eau minérale Sidi Ali 1,5L ×6", "Boissons", 15210],
        ["Lait Centrale 1L", "Produits laitiers", 14876],
        ["Couscous Dari 1kg", "Épicerie", 13540],
        ["Sucre Cosumar 1kg", "Épicerie", 12988],
        ["Savon Taous 4×100g", "Hygiène", 11020],
        ["Café Carrion 250g", "Boissons", 10411],
        ["Lessive Tide 3kg", "Entretien", 9876],
        ["Sardines Titus 125g", "Conserves", 9540],
      ],
      row_count: 10,
      chart: { type: "bar", x: "produit", y: ["quantite_vendue"], series: null, title: "Top 10 produits 2025 (quantités)" },
      summary: "L'huile d'olive Atlas 1L est le produit le plus vendu en 2025 avec 18 420 unités ; 5 des 10 premiers produits sont de l'épicerie.",
      follow_ups: ["Et en chiffre d'affaires plutôt qu'en quantité ?", "Quel est le stock restant de ces 10 produits ?", "Top 10 des produits en 2024 pour comparer"],
      insights: [{ kind: "peak", text: "Épicerie : 5 produits sur 10" }],
      confidence: 0.93,
      tables_used: ["lignes_vente", "ventes", "produits", "categories"],
      latency_ms: 1980,
      tokens: { input: 1350, output: 280 },
    }),
  },
  {
    match: /monthly revenue|revenue trend/i,
    build: (q) => ({
      ...base,
      status: "ok",
      question: q,
      language: "en",
      sql: `SELECT strftime('%Y-%m', date_vente) AS month,\n       SUM(montant_ht) AS revenue\nFROM ventes\nWHERE statut <> 'annulee'\n  AND date_vente BETWEEN '2024-01-01' AND '2024-12-31'\nGROUP BY month\nORDER BY month;`,
      sql_explanation: "I summed the pre-tax amount of every non-cancelled sale in 2024, grouped by calendar month, in chronological order.",
      columns: [
        { name: "month", type: "date" },
        { name: "revenue", type: "number" },
      ],
      rows: months2024.map((v, i) => [`2024-${String(i + 1).padStart(2, "0")}`, v + 0.35]),
      row_count: 12,
      chart: { type: "line", x: "month", y: ["revenue"], series: null, title: "Monthly revenue 2024" },
      summary:
        "Revenue grew through 2024 from 3.8 M MAD in January to a peak of 6.6 M MAD in December, with a summer high in August and a dip in September.",
      follow_ups: ["Compare with the monthly trend of 2025", "Which category drove the December peak?", "Show the same trend by sales channel"],
      insights: [
        { kind: "peak", text: "December: 6.6 M MAD, yearly high" },
        { kind: "drop", text: "September: −21.5 % vs August" },
        { kind: "anomaly", text: "March spike (+38 %): Ramadan effect" },
      ],
      confidence: 0.9,
      tables_used: ["ventes"],
      latency_ms: 1720,
      tokens: { input: 1100, output: 260 },
    }),
  },
  {
    match: /sales rep|highest revenue/i,
    build: (q) => ({
      ...base,
      status: "ok",
      question: q,
      language: "en",
      sql: `SELECT c.prenom || ' ' || c.nom AS sales_rep,\n       SUM(ve.montant_ht) AS revenue\nFROM ventes ve\nJOIN commerciaux c ON c.id = ve.commercial_id\nWHERE ve.statut <> 'annulee'\n  AND strftime('%Y', ve.date_vente) = '2025'\nGROUP BY c.id\nORDER BY revenue DESC\nLIMIT 10;`,
      sql_explanation: "I added up 2025 non-cancelled sales for each sales rep and ranked them from highest to lowest revenue.",
      columns: [
        { name: "sales_rep", type: "text" },
        { name: "revenue", type: "number" },
      ],
      rows: [
        ["Karim Benali", 6842310.5],
        ["Nadia El Amrani", 6210455.2],
        ["Omar Tazi", 5987120.0],
        ["Hind Berrada", 5502340.8],
        ["Mehdi Alaoui", 5120880.3],
        ["Fatima-Zahra Idrissi", 4988120.0],
        ["Youssef Chraibi", 4511230.6],
        ["Sara Bennani", 4310095.1],
      ],
      row_count: 8,
      chart: { type: "bar", x: "sales_rep", y: ["revenue"], series: null, title: "Revenue by sales rep, 2025" },
      summary: "Karim Benali had the highest revenue in 2025 with 6.84 M MAD, 10 % ahead of Nadia El Amrani (6.21 M MAD).",
      follow_ups: ["How does Karim Benali compare with his monthly target?", "Which city does Karim Benali cover?", "Show the bottom 5 sales reps in 2025"],
      insights: [{ kind: "peak", text: "Karim Benali: 6.84 M MAD" }],
      confidence: 0.92,
      tables_used: ["ventes", "commerciaux"],
      masked_columns: [],
      latency_ms: 1890,
      tokens: { input: 1250, output: 240 },
    }),
  },
  {
    match: /chhal|bi3na/i,
    build: (q) => ({
      ...base,
      status: "ok",
      question: q,
      language: "darija",
      sql: `SELECT SUM(ve.montant_ht) AS chiffre_affaires\nFROM ventes ve\nJOIN villes v ON v.id = ve.ville_id\nWHERE ve.statut <> 'annulee'\n  AND v.nom = 'Casablanca'\n  AND strftime('%Y', ve.date_vente) = '2025';`,
      sql_explanation: "J'ai additionné le montant HT de toutes les ventes non annulées réalisées à Casablanca pendant l'année 2025.",
      columns: [{ name: "chiffre_affaires", type: "number" }],
      rows: [[71284530.65]],
      row_count: 1,
      chart: { type: "kpi", x: null, y: ["chiffre_affaires"], series: null, title: "CA Casablanca 2025" },
      summary: "En 2025, les ventes à Casablanca atteignent 71,3 M MAD HT, en hausse de 8,4 % par rapport à 2024.",
      follow_ups: ["Et par trimestre ?", "Quels sont les 5 meilleurs clients à Casablanca ?", "Compare Casablanca avec Rabat en 2025"],
      insights: [{ kind: "trend", text: "+8,4 % vs 2024" }],
      confidence: 0.87,
      tables_used: ["ventes", "villes"],
      latency_ms: 1640,
      tokens: { input: 980, output: 190 },
    }),
  },
  {
    match: /categories|catégories/i,
    build: (q) => ({
      ...base,
      status: "ok",
      question: q,
      language: "darija",
      sql: `SELECT c.nom AS categorie,\n       SUM(lv.montant_ht) AS chiffre_affaires\nFROM lignes_vente lv\nJOIN ventes ve ON ve.id = lv.vente_id\nJOIN produits p ON p.id = lv.produit_id\nJOIN categories c ON c.id = p.categorie_id\nWHERE ve.statut <> 'annulee'\nGROUP BY c.nom\nORDER BY chiffre_affaires DESC;`,
      sql_explanation: "J'ai additionné le montant HT des lignes de vente (hors ventes annulées) pour chaque catégorie de produits, sur toute la période disponible.",
      columns: [
        { name: "categorie", type: "text" },
        { name: "chiffre_affaires", type: "number" },
      ],
      rows: [
        ["Électroménager", 98450210.4],
        ["Épicerie", 76320110.2],
        ["Boissons", 41250980.0],
        ["Hygiène", 28760440.5],
        ["Entretien", 22105320.8],
        ["Produits laitiers", 18904510.1],
        ["Conserves", 12087650.6],
      ],
      row_count: 7,
      chart: { type: "pie", x: "categorie", y: ["chiffre_affaires"], series: null, title: "CA par catégorie" },
      summary: "L'électroménager génère le plus de chiffre d'affaires (98,5 M MAD, 33 % du total), devant l'épicerie (25,6 %).",
      follow_ups: ["Et quelle catégorie a la meilleure marge ?", "Évolution du CA électroménager par trimestre", "Top produits de la catégorie Épicerie"],
      insights: [{ kind: "peak", text: "Électroménager : 33 % du CA" }],
      confidence: 0.85,
      tables_used: ["lignes_vente", "ventes", "produits", "categories"],
      latency_ms: 2010,
      tokens: { input: 1400, output: 270 },
    }),
  },
  {
    match: /m[ée]t[ée]o|weather|quel temps|blague|joke|recette|capitale/i,
    build: (q) => ({
      ...base,
      status: "off_topic",
      intent: "off_topic",
      question: q,
      summary:
        "Je suis spécialisé dans l'analyse de vos données commerciales. Essayez par exemple : « CA par région en 2025 » ou « top 5 des clients ».",
      confidence: 0.98,
      attempts: 0,
      latency_ms: 420,
      tokens: { input: 210, output: 40 },
    }),
  },
  {
    match: /^(les )?ventes\s*\??$|^performance\s*\??$|^r[ée]sultats\s*\??$/i,
    build: (q) => ({
      ...base,
      status: "clarification",
      intent: "clarification",
      question: q,
      clarification_question: "Souhaitez-vous le chiffre d'affaires, le nombre de ventes ou les quantités vendues — et sur quelle période ?",
      follow_ups: ["Chiffre d'affaires total en 2025", "Nombre de ventes par mois en 2025", "Quantités vendues par catégorie en 2025"],
      confidence: 0.4,
      attempts: 0,
      latency_ms: 610,
      tokens: { input: 320, output: 60 },
    }),
  },
  {
    match: /salaire|salary/i,
    build: (q) => ({
      ...base,
      status: "error",
      question: q,
      sql: null,
      error: "Accès refusé : la colonne commerciaux.salaire_mensuel n'est pas autorisée pour votre rôle.",
      confidence: 0,
      attempts: 1,
      latency_ms: 880,
      tokens: { input: 900, output: 120 },
    }),
  },
];

export function mockAnswer(question: string): AskResult {
  const hit = showcases.find((s) => s.match.test(question));
  if (hit) return hit.build(question);
  // Generic fallback: client list with masked contact columns (shows the masking notice).
  return {
    ...base,
    status: "ok",
    question,
    sql: `SELECT cl.nom, cl.type_client, v.nom AS ville, cl.telephone, cl.email\nFROM clients cl\nJOIN villes v ON v.id = cl.ville_id\nORDER BY cl.date_inscription DESC\nLIMIT 50;`,
    sql_explanation: "J'ai listé les 50 clients inscrits le plus récemment, avec leur type, leur ville et leurs coordonnées.",
    columns: [
      { name: "nom", type: "text" },
      { name: "type_client", type: "text" },
      { name: "ville", type: "text" },
      { name: "telephone", type: "text" },
      { name: "email", type: "text" },
    ],
    rows: [
      ["Société Atlas Distribution", "entreprise", "Casablanca", "06•• •• •• 12", "c•••@•••.ma"],
      ["Rachid Ouazzani", "particulier", "Rabat", "07•• •• •• 48", "r•••@•••.ma"],
      ["Bazar El Fath", "revendeur", "Fès", "06•• •• •• 03", "b•••@•••.ma"],
      ["Imane Kettani", "particulier", "Marrakech", "06•• •• •• 91", "i•••@•••.ma"],
      ["Comptoir du Nord", "revendeur", "Tanger", "05•• •• •• 77", "c•••@•••.ma"],
      ["Hassan Lahlou", "particulier", "Agadir", "07•• •• •• 20", "h•••@•••.ma"],
      ["Souss Équipement SARL", "entreprise", "Agadir", "05•• •• •• 64", "s•••@•••.ma"],
      ["Meryem Sqalli", "particulier", "Meknès", "06•• •• •• 35", "m•••@•••.ma"],
      ["Oriental Négoce", "entreprise", "Oujda", "05•• •• •• 11", "o•••@•••.ma"],
      ["Anas Fassi", "particulier", "Kénitra", "07•• •• •• 59", "a•••@•••.ma"],
      ["Rif Market", "revendeur", "Tétouan", "06•• •• •• 82", "r•••@•••.ma"],
    ],
    row_count: 50,
    truncated: false,
    chart: { type: "table", x: null, y: [], series: null, title: "Clients récents" },
    summary: "Voici les 50 clients inscrits le plus récemment ; 46 % sont des particuliers, 31 % des entreprises.",
    follow_ups: ["Combien de clients actifs avons-nous ?", "Répartition des clients par type", "Panier moyen par type de client"],
    insights: [],
    confidence: 0.72,
    tables_used: ["clients", "villes"],
    masked_columns: ["telephone", "email"],
    latency_ms: 1530,
    tokens: { input: 1050, output: 220 },
  };
}

const col = (name: string, type: string, extra: Partial<TableInfo["columns"][number]> = {}) => ({ name, type, nullable: true, ...extra });

export const MOCK_TABLES: TableInfo[] = [
  { name: "regions", row_count: 12, columns: [col("id", "INTEGER", { primary_key: true, nullable: false }), col("nom", "TEXT")] },
  {
    name: "villes",
    row_count: 25,
    columns: [
      col("id", "INTEGER", { primary_key: true, nullable: false }),
      col("nom", "TEXT"),
      col("region_id", "INTEGER", { foreign_key: "regions.id" }),
      col("latitude", "REAL"),
      col("longitude", "REAL"),
      col("population", "INTEGER"),
    ],
  },
  { name: "categories", row_count: 7, columns: [col("id", "INTEGER", { primary_key: true }), col("nom", "TEXT")] },
  {
    name: "produits",
    row_count: 240,
    columns: [
      col("id", "INTEGER", { primary_key: true }),
      col("nom", "TEXT"),
      col("categorie_id", "INTEGER", { foreign_key: "categories.id" }),
      col("marque", "TEXT"),
      col("prix_unitaire_ht", "REAL"),
      col("cout_unitaire_ht", "REAL"),
      col("actif", "INTEGER"),
    ],
  },
  {
    name: "clients",
    row_count: 4800,
    columns: [
      col("id", "INTEGER", { primary_key: true }),
      col("nom", "TEXT"),
      col("type_client", "TEXT"),
      col("ville_id", "INTEGER", { foreign_key: "villes.id" }),
      col("telephone", "TEXT"),
      col("email", "TEXT"),
      col("cin", "TEXT"),
      col("date_inscription", "DATE"),
    ],
  },
  {
    name: "commerciaux",
    row_count: 40,
    columns: [
      col("id", "INTEGER", { primary_key: true }),
      col("nom", "TEXT"),
      col("prenom", "TEXT"),
      col("ville_id", "INTEGER", { foreign_key: "villes.id" }),
      col("telephone", "TEXT"),
      col("email", "TEXT"),
      col("date_embauche", "DATE"),
      col("objectif_mensuel_ht", "REAL"),
      col("salaire_mensuel", "REAL"),
    ],
  },
  { name: "entrepots", row_count: 6, columns: [col("id", "INTEGER", { primary_key: true }), col("nom", "TEXT"), col("ville_id", "INTEGER", { foreign_key: "villes.id" })] },
  {
    name: "stocks",
    row_count: 1440,
    columns: [
      col("id", "INTEGER", { primary_key: true }),
      col("produit_id", "INTEGER", { foreign_key: "produits.id" }),
      col("entrepot_id", "INTEGER", { foreign_key: "entrepots.id" }),
      col("quantite", "INTEGER"),
      col("seuil_alerte", "INTEGER"),
      col("date_maj", "DATE"),
    ],
  },
  {
    name: "ventes",
    row_count: 35120,
    columns: [
      col("id", "INTEGER", { primary_key: true }),
      col("date_vente", "DATE"),
      col("client_id", "INTEGER", { foreign_key: "clients.id" }),
      col("commercial_id", "INTEGER", { foreign_key: "commerciaux.id" }),
      col("ville_id", "INTEGER", { foreign_key: "villes.id" }),
      col("canal", "TEXT"),
      col("statut", "TEXT"),
      col("montant_ht", "REAL"),
    ],
  },
  {
    name: "lignes_vente",
    row_count: 90410,
    columns: [
      col("id", "INTEGER", { primary_key: true }),
      col("vente_id", "INTEGER", { foreign_key: "ventes.id" }),
      col("produit_id", "INTEGER", { foreign_key: "produits.id" }),
      col("quantite", "INTEGER"),
      col("prix_unitaire_ht", "REAL"),
      col("remise_pct", "REAL"),
      col("montant_ht", "REAL"),
    ],
  },
];

export const MOCK_DICTIONARY: Dictionary = {
  ventes: {
    description: "Une ligne par commande client (en-tête de vente). Le montant HT est la somme des lignes.",
    columns: {
      date_vente: "Date de la commande (ISO)",
      canal: "Canal de vente : magasin, en ligne ou grossiste",
      statut: "livree, annulee ou en_cours — exclure 'annulee' pour le CA",
      montant_ht: "Montant total hors taxes en dirhams (MAD)",
    },
    validated: true,
  },
  villes: {
    description: "Villes marocaines où l'entreprise réalise des ventes, avec coordonnées GPS.",
    columns: { nom: "Nom de la ville", population: "Population (habitants)" },
    validated: true,
  },
  clients: {
    description: "Clients particuliers, entreprises et revendeurs.",
    columns: { type_client: "particulier, entreprise ou revendeur", cin: "Carte d'identité nationale (donnée sensible)" },
    validated: false,
  },
};

export const MOCK_GLOSSARY: GlossaryTerm[] = [
  { id: 1, term: "CA", definition: "Chiffre d'affaires : somme des montants HT des ventes non annulées.", sql_hint: "SUM(ventes.montant_ht) WHERE statut <> 'annulee'" },
  { id: 2, term: "Marge", definition: "Prix net après remise moins coût unitaire, multiplié par la quantité.", sql_hint: "SUM((lv.prix_unitaire_ht*(1-remise_pct/100) - p.cout_unitaire_ht) * lv.quantite)" },
  { id: 3, term: "Client actif", definition: "Client ayant une vente non annulée dans les 90 jours précédant la date max des données.", sql_hint: null },
  { id: 4, term: "Panier moyen", definition: "Moyenne du montant HT des ventes non annulées.", sql_hint: "AVG(ventes.montant_ht) WHERE statut <> 'annulee'" },
  { id: 5, term: "T1..T4", definition: "Trimestres calendaires (T1 = janvier–mars).", sql_hint: null },
];

const auditQuestions: [string, string, string, number][] = [
  ["Quel est le chiffre d'affaires par ville au 3e trimestre 2025 ?", "analyste@querymind.ma", "ok", 2140],
  ["Et compare avec le T3 2024", "analyste@querymind.ma", "ok", 2380],
  ["chhal bi3na f Casablanca f 2025?", "metier@querymind.ma", "ok", 1640],
  ["Quel temps fait-il à Rabat ?", "metier@querymind.ma", "off_topic", 420],
  ["salaire des commerciaux", "metier@querymind.ma", "error", 880],
  ["Monthly revenue trend in 2024", "admin@querymind.ma", "ok", 1720],
  ["ventes ?", "metier@querymind.ma", "clarification", 610],
  ["Top 10 des produits les plus vendus en 2025", "analyste@querymind.ma", "ok", 1980],
  ["achno homa les categories li jabo ktar CA?", "metier@querymind.ma", "ok", 2010],
  ["Which sales rep had the highest revenue in 2025?", "admin@querymind.ma", "ok", 1890],
];

export const MOCK_AUDIT: AuditEntry[] = Array.from({ length: 34 }, (_, i) => {
  const [question, user_email, status, latency] = auditQuestions[i % auditQuestions.length];
  const d = new Date(Date.UTC(2026, 11, 7, 15, 40) - i * 47 * 60_000);
  return {
    id: 340 - i,
    at: d.toISOString(),
    user_email,
    question,
    sql: status === "ok" ? mockAnswer(question).sql : null,
    status,
    latency_ms: latency + ((i * 137) % 400),
    tokens: status === "ok" ? 1400 + ((i * 91) % 600) : 300,
    error: status === "error" ? "Colonne non autorisée : commerciaux.salaire_mensuel" : null,
  };
});

export const MOCK_STATS: Stats = {
  questions_total: 1284,
  success_rate: 0.914,
  avg_latency_ms: 1870,
  p90_latency_ms: 3420,
  tokens_total: 1_742_310,
  by_day: Array.from({ length: 14 }, (_, i) => {
    const d = new Date(Date.UTC(2026, 10, 24 + i));
    const weekday = d.getUTCDay();
    const base = weekday === 0 || weekday === 6 ? 28 : 96;
    return { day: d.toISOString().slice(0, 10), count: base + ((i * 37) % 41) + i * 3 };
  }),
  feedback_up: 212,
  feedback_down: 19,
};
