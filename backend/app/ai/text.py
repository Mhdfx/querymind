"""Text utilities shared by the AI engine: normalisation, tokenisation, FR/EN/darija synonyms,
language detection and number formatting. Pure functions, no I/O."""
from __future__ import annotations

import re
import unicodedata

_ZERO_WIDTH = dict.fromkeys(map(ord, "​‌‍⁠﻿­"), None)


def strip_accents(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def normalize(text: str) -> str:
    """Lower-case, accent-free, apostrophes/punctuation turned into spaces (digits kept: darija 3/7/9)."""
    text = unicodedata.normalize("NFKC", text or "").translate(_ZERO_WIDTH)
    text = strip_accents(text).lower()
    text = re.sub(r"[’'`´]", " ", text)
    text = re.sub(r"[^a-z0-9_\-\s]", " ", text)
    text = text.replace("-", " ")
    return re.sub(r"\s+", " ", text).strip()


def tokens(text: str) -> list[str]:
    return [t for t in normalize(text).split(" ") if t]


# ---------------------------------------------------------------- synonyms / concepts
# canonical concept -> surface forms (normalised, single tokens or multi-word phrases)
CONCEPTS: dict[str, list[str]] = {
    "ca": ["ca", "chiffre d affaires", "chiffre d affaire", "chiffres d affaires", "revenue", "revenues",
           "turnover", "rqm", "raqm l3amal", "chiffre", "dirhams", "dirham", "mad", "jabo", "jab", "dakhl"],
    "vente": ["vente", "ventes", "sales", "sale", "sold", "sell", "selling", "vendu", "vendus", "vendue",
              "vendues", "vendre", "vend", "bi3", "bi3na", "mbi3at", "lbi3", "tbi3", "bi3at", "bia3",
              "commande", "commandes", "order", "orders", "transactions", "transaction"],
    "ville": ["ville", "villes", "city", "cities", "mdina", "mdon", "mudun", "mdn"],
    "region": ["region", "regions", "jiha", "jihat"],
    "produit": ["produit", "produits", "product", "products", "sel3a", "sel3at", "sla3", "slaa", "article",
                "articles", "item", "items", "references"],
    "client": ["client", "clients", "customer", "customers", "zbon", "zboun", "zbayen", "zbon", "acheteur",
               "acheteurs", "buyer", "buyers"],
    "commercial": ["commercial", "commerciaux", "commerciale", "rep", "reps", "sales rep", "sales reps",
                   "salesperson", "salespeople", "vendeur", "vendeurs", "seller", "sellers", "representant",
                   "representants", "salesman"],
    "categorie": ["categorie", "categories", "category", "categ", "famille", "familles", "no3", "anwa3"],
    "marque": ["marque", "marques", "brand", "brands"],
    "stock": ["stock", "stocks", "inventaire", "inventory", "entrepot", "entrepots", "warehouse",
              "warehouses", "magazin", "seuil", "rupture"],
    "mois": ["mois", "month", "months", "monthly", "mensuel", "mensuelle", "mensuels", "chhar", "chhor",
             "chher", "chhour", "par mois"],
    "annee": ["annee", "annees", "an", "ans", "year", "years", "yearly", "annuel", "annuelle", "l3am",
              "3am", "lam", "snin", "sna"],
    "trimestre": ["trimestre", "trimestres", "quarter", "quarters", "quarterly", "trimestriel", "t1", "t2",
                  "t3", "t4", "q1", "q2", "q3", "q4"],
    "jour": ["jour", "jours", "day", "days", "daily", "quotidien", "nhar", "iyam", "semaine", "week"],
    "top": ["top", "meilleur", "meilleurs", "meilleure", "meilleures", "best", "highest", "most", "ktar",
            "kter", "aktar", "akthar", "akbar", "largest", "biggest", "plus", "max", "maximum", "premier",
            "premiers", "leader", "classement", "ranking", "rank"],
    "bottom": ["moins", "least", "lowest", "worst", "pire", "pires", "9al", "qal", "a9al", "minimum",
               "faible", "faibles"],
    "evolution": ["evolution", "tendance", "trend", "trends", "evolue", "growth", "croissance", "over time",
                  "historique", "kifach tal3", "tatawor"],
    "compare": ["compare", "comparer", "comparaison", "comparatif", "versus", "vs", "9aren", "qaren",
                "compared", "comparison", "against", "par rapport"],
    "quantite": ["quantite", "quantites", "quantity", "quantities", "unites", "unite", "units", "volume",
                 "pieces", "qte"],
    "nombre": ["nombre", "number", "count", "combien", "how many", "chhal", "ch7al", "chhhal", "ch7al men",
               "how much", "total", "nb"],
    "moyenne": ["moyenne", "moyen", "average", "avg", "mean", "panier moyen", "basket", "panier", "mo3adal"],
    "marge": ["marge", "marges", "margin", "margins", "profit", "profits", "benefice", "benefices", "rb7",
              "ribh", "rentabilite", "profitability"],
    "canal": ["canal", "canaux", "channel", "channels", "en ligne", "online", "magasin", "store",
              "grossiste", "wholesale"],
    "statut": ["statut", "status", "annulee", "annulees", "annule", "cancelled", "canceled", "livree",
               "livrees", "delivered", "en cours", "pending"],
    "type_client": ["type client", "particulier", "particuliers", "entreprise", "entreprises", "revendeur",
                    "revendeurs", "b2b", "b2c"],
    "objectif": ["objectif", "objectifs", "target", "targets", "quota"],
    "prix": ["prix", "price", "prices", "tarif", "tarifs", "taman", "thaman"],
    "cout": ["cout", "couts", "cost", "costs"],
    "remise": ["remise", "remises", "discount", "discounts", "promo", "promotion", "tkhfid"],
    "population": ["population", "habitants", "inhabitants", "nas"],
    "repartition": ["repartition", "part", "parts", "share", "shares", "pourcentage", "percentage", "pct",
                    "proportion", "distribution", "breakdown", "poids", "contribution"],
    "groupby": ["par", "by", "per", "chaque", "each", "selon", "3la 7sab", "for each", "pour chaque", "kol"],
    "actif": ["actif", "actifs", "active", "inactive", "inactif", "inactifs"],
    "salaire": ["salaire", "salaires", "salary", "salaries", "payroll", "khlas"],
}

_PHRASES: list[tuple[str, str]] = []  # (multi-word phrase, concept), longest first
_WORD_TO_CONCEPT: dict[str, str] = {}
for _concept, _forms in CONCEPTS.items():
    for _f in _forms:
        if " " in _f:
            _PHRASES.append((_f, _concept))
        else:
            _WORD_TO_CONCEPT.setdefault(_f, _concept)
_PHRASES.sort(key=lambda p: -len(p[0]))

STOPWORDS = set(
    """le la les l de des du d un une en au aux et a ou par pour sur dans avec sans ce ces cet cette quel quelle
    quels quelles qui que quoi est sont etait ont a il elle on nous vous ils elles mon ma mes ton ta tes son sa
    ses notre nos votre vos leur leurs se ne pas plus moins tres donne donnez montre montrez affiche affichez
    moi stp svp merci peux peut pouvez voudrais veux liste lister quels y ai as avons avez fait faire
    the of in on at to for and or a an is are was were be been what which who whom how show me give list
    please can could would i we you our my your their this that these those with from into do does did
    has have had get display tell find all any
    f fi li lli homa hiya huwa achno ach chno chnou ashno wach wesh dyal dial d had hadi hadak dak w o
    bghit bghina 3tini 3tina 3la men mn lina lia ana 7na ntouma kayn kayna kaynin bach kif kifach fin
    imta 3and 3ndna""".split()
)
# "par"/"by"/"per"/"plus" are both stopwords and concept triggers: concepts are extracted first.

YEAR_RE = re.compile(r"\b(20\d{2}|19\d{2})\b")
QUARTER_RE = re.compile(r"\b(?:t|q)([1-4])\b|\b([1-4])(?:e|er|eme|th|st|nd|rd)? (?:trimestre|quarter)\b")
MONTHS = {
    "janvier": 1, "january": 1, "jan": 1, "fevrier": 2, "february": 2, "feb": 2, "fev": 2, "mars": 3,
    "march": 3, "avril": 4, "april": 4, "apr": 4, "mai": 5, "may": 5, "juin": 6, "june": 6, "juillet": 7,
    "july": 7, "aout": 8, "august": 8, "septembre": 9, "september": 9, "sept": 9, "octobre": 10,
    "october": 10, "oct": 10, "novembre": 11, "november": 11, "nov": 11, "decembre": 12, "december": 12,
    "dec": 12,
}


def concepts_of(text: str) -> set[str]:
    """Return canonical concepts mentioned in the text (FR/EN/darija synonyms collapsed)."""
    norm = " " + normalize(text) + " "
    found: set[str] = set()
    for phrase, concept in _PHRASES:
        if f" {phrase} " in norm:
            found.add(concept)
            norm = norm.replace(f" {phrase} ", " ")
    for tok in norm.split():
        c = _WORD_TO_CONCEPT.get(tok)
        if c is None and len(tok) > 4 and tok.endswith("s"):
            c = _WORD_TO_CONCEPT.get(tok[:-1])
        if c:
            found.add(c)
    return found


def content_tokens(text: str) -> set[str]:
    """Tokens that are neither stopwords nor pure numbers (light stemming of plural 's')."""
    out: set[str] = set()
    for t in tokens(text):
        if t in STOPWORDS or t.isdigit() or len(t) < 2:
            continue
        if len(t) > 4 and t.endswith("s"):
            t = t[:-1]
        out.add(t)
    return out


def years_of(text: str) -> list[int]:
    return sorted({int(y) for y in YEAR_RE.findall(text or "")})


def quarters_of(text: str) -> list[int]:
    out = set()
    for a, b in QUARTER_RE.findall(normalize(text)):
        out.add(int(a or b))
    return sorted(out)


# ---------------------------------------------------------------- language detection
_DARIJA_STRONG = set(
    """chhal ch7al chhhal achno chno chnou ashno wach wesh bghit bghina 3tini 3tina dyal dial bzaf bzzaf
    ktar kter aktar akthar homa hiya huwa l3am chhar chhor mdina zbon zboun zbayen sel3a sel3at bi3 bi3na
    mbi3at tbi3 bi3at kifach fin imta 3la m3a 9aren dakchi hadchi lyoum lbare7 ghadi kayn kayna kaynin
    walakin daba 3ndna 3and lina mzyan mezyan khasni 7na ntouma jabo 9al a9al msa7 mse7 ms7 b7al shi chi
    labas salam wakha safi chkoun chkon shkoun dyalhom dyalna dyali dyalek wslo wsal wslat akbar
    3lach 3lah mnin""".split()
)
_DARIJA_WEAK = {"f", "fi", "li", "lli", "w", "had", "hadi", "mn"}
_FR_WORDS = set(
    """le la les des du de quel quelle quels quelles est sont par pour avec dans chiffre affaires ventes
    produits mois annee combien et au aux une un trimestre compare meilleur meilleurs donne montre ville
    villes plus moins entre depuis cette ce sur ou""".split()
)
_EN_WORDS = set(
    """the of what which who how is are was were by for with in revenue sales products month monthly year
    trend top highest lowest show give list per and compare between average total many much did had best
    most least each quarter city cities rep customers""".split()
)


def detect_language(text: str) -> str:
    """'darija' (latin script), 'fr' or 'en'."""
    toks = tokens(text)
    if not toks:
        return "fr"
    strong = sum(1 for t in toks if t in _DARIJA_STRONG)
    weak = sum(1 for t in toks if t in _DARIJA_WEAK)
    # arabizi digits inside words (bi3, 7na, 9aren) are a strong darija signal
    arabizi = sum(
        1 for t in toks
        if re.search(r"[a-z][379]|[379][a-z]", t)
        and not re.match(r"^([tq][1-4]|\d+(e|er|eme|th|st|nd|rd|k|m))$", t)
    )
    if strong + arabizi >= 2 or (strong + arabizi >= 1 and weak >= 1):
        return "darija"
    words = [t for t in toks if not t.isdigit()]
    if len(words) >= 2 and all(t in _DARIJA_WEAK for t in words):
        return "darija"  # "w f 2023 ?"
    fr = sum(1 for t in toks if t in _FR_WORDS)
    en = sum(1 for t in toks if t in _EN_WORDS)
    if re.search(r"[éèêàçùûôîï]", (text or "").lower()):
        fr += 2
    if strong + arabizi >= 1 and fr <= 1 and en <= 1:
        return "darija"
    if en > fr:
        return "en"
    return "fr"


def wants_darija_answer(text: str) -> bool:
    n = normalize(text)
    return bool(re.search(r"\b(b ?darija|bdarija|en darija|in darija|bl ?darija|b ddarija)\b", n))


def answer_language(question_lang: str, question: str) -> str:
    """Answer language: darija questions are answered in French unless darija is explicitly asked."""
    if question_lang == "darija":
        return "darija" if wants_darija_answer(question) else "fr"
    return question_lang


# ---------------------------------------------------------------- number formatting
def fmt_number(value: float | int | None, lang: str = "fr", decimals: int | None = None) -> str:
    if value is None:
        return "—"
    try:
        v = float(value)
    except (TypeError, ValueError):
        return str(value)
    if decimals is None:
        decimals = 0 if abs(v) >= 1000 or float(v).is_integer() else 2
    s = f"{v:,.{decimals}f}"
    if lang == "en":
        return s
    return s.replace(",", " ").replace(".", ",")


def fmt_pct(value: float, lang: str = "fr") -> str:
    s = f"{value:.1f}"
    return (s.replace(".", ",") + " %") if lang != "en" else s + "%"


MONEY_HINTS = ("ca", "chiffre", "montant", "revenue", "marge", "margin", "prix", "price", "cout", "cost",
               "_ht", "mad", "panier", "salaire", "salary", "objectif", "sales_amount", "total_ventes", "profit")


def is_money_column(name: str) -> bool:
    n = name.lower()
    if n in ("ca",) or n.startswith("ca_") or n.endswith("_ca"):
        return True
    return any(h in n for h in MONEY_HINTS if h != "ca")
