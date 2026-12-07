"""Regression tests for review findings: hidden-column reads through USING/NATURAL/CTE column lists,
masking bypasses (UNION branches, CTE column lists, `*` over expressions) and single-call memory DoS."""
from __future__ import annotations

import time

import pytest

from app.ai import run_readonly
from app.ai.contracts import GuardError
from app.ai.guard import guard_sql
from app.ai.schema import extract_schema

from .conftest import ADMIN, METIER

CLEAR_PII = ("karim.alaoui@gmail.com", "contact@atlas.ma", "BE123456", "AB654321", "0612345678", "0611111111",
             "0622222222")

HIDDEN_COLUMN_LEAKS = [
    # JOIN … USING on the hidden column against a generated value table (full disclosure)
    "SELECT a.nom, a.prenom, v.k AS paie FROM commerciaux a JOIN (WITH RECURSIVE v(salaire_mensuel, k) AS "
    "(SELECT 0, 0 UNION ALL SELECT v.k + 1, v.k + 1 FROM v WHERE v.k < 20000) SELECT * FROM v) v "
    "USING (salaire_mensuel) ORDER BY paie DESC",
    # equality oracle
    "SELECT a.nom FROM commerciaux a JOIN commerciaux b USING (salaire_mensuel)",
    "SELECT a.nom FROM commerciaux a LEFT JOIN commerciaux b USING (id, salaire_mensuel)",
    # NATURAL joins compare the hidden column implicitly
    "SELECT a.nom FROM commerciaux a NATURAL JOIN commerciaux b",
    "SELECT a.nom FROM commerciaux a NATURAL LEFT JOIN (SELECT 12000 AS salaire_mensuel) b",
    # derived/CTE column lists renaming a column to the hidden name
    "WITH v(salaire_mensuel) AS (SELECT 12000) SELECT a.nom FROM commerciaux a, v WHERE v.salaire_mensuel > 0",
    "SELECT t.salaire_mensuel FROM (SELECT 1 AS salaire_mensuel) t JOIN commerciaux c ON c.id = 1",
]


@pytest.mark.parametrize("sql", HIDDEN_COLUMN_LEAKS)
def test_hidden_column_not_reachable_via_using_natural_or_column_lists(sql: str, ds) -> None:
    schema = extract_schema(ds)
    with pytest.raises(GuardError):
        guard_sql(sql, "sqlite", METIER, schema)
    with pytest.raises(GuardError):
        run_readonly(ds, sql, METIER.model_copy(deep=True))


def test_legit_joins_still_allowed_for_metier(ds) -> None:
    schema = extract_schema(ds)
    for sql in (
        "SELECT c.nom, v.nom AS ville FROM commerciaux c JOIN villes v ON v.id = c.ville_id",
        "SELECT v.nom, r.nom AS region FROM villes v JOIN regions r ON r.id = v.region_id",
        "SELECT c.nom FROM commerciaux c JOIN ventes v ON v.commercial_id = c.id GROUP BY c.nom",
        "SELECT nom FROM villes JOIN regions USING (id)",  # USING on a non-hidden column
    ):
        guard_sql(sql, "sqlite", METIER, schema)
    # admin keeps full access, USING on salaire_mensuel included
    r = run_readonly(ds, "SELECT a.nom FROM commerciaux a JOIN commerciaux b USING (salaire_mensuel)", ADMIN)
    assert r.row_count == 2


MASKING_BYPASSES = [
    "SELECT 'x' AS nom, 1 UNION ALL SELECT email, cin FROM clients",
    "SELECT 'x' AS nom, 'y' AS e, 'z' AS c UNION ALL SELECT nom, email, cin FROM clients LIMIT 3",
    "WITH x(a) AS (SELECT email FROM clients) SELECT a FROM x",
    "WITH x(a, b, t) AS (SELECT email, cin, telephone FROM clients) SELECT a, b, t FROM x LIMIT 2",
    "SELECT * FROM (SELECT email || '' FROM clients)",
    "SELECT \"email || ''\" FROM (SELECT email || '' FROM clients)",
    "WITH x(a, b) AS (SELECT nom, telephone FROM commerciaux) SELECT a, b FROM x",
    "SELECT y.* FROM (WITH x(a) AS (SELECT cin FROM clients) SELECT * FROM x) y",
    "SELECT q.k FROM (SELECT 'n' AS k UNION ALL SELECT email FROM clients) q",
    "SELECT * FROM (SELECT 1 AS n UNION SELECT telephone FROM commerciaux)",
]


@pytest.mark.parametrize("sql", MASKING_BYPASSES)
def test_masking_follows_union_branches_cte_column_lists_and_star(sql: str, ds) -> None:
    r = run_readonly(ds, sql, METIER.model_copy(deep=True))
    assert r.masked_columns, sql
    flat = [str(v) for row in r.rows for v in row]
    for pii in CLEAR_PII:
        assert pii not in flat, (sql, pii)


def test_masking_does_not_over_mask_plain_queries(ds) -> None:
    r = run_readonly(ds, "SELECT nom, type_client FROM clients ORDER BY id", METIER.model_copy(deep=True))
    assert r.masked_columns == [] and r.rows[0] == ["Karim Alaoui", "particulier"]
    r = run_readonly(ds, "SELECT COUNT(email) AS n FROM clients", METIER.model_copy(deep=True))
    assert r.masked_columns == [] and r.rows == [[4]]
    r = run_readonly(ds, "SELECT nom, email FROM clients ORDER BY id LIMIT 1", METIER.model_copy(deep=True))
    assert r.masked_columns == ["email"] and r.rows[0][0] == "Karim Alaoui"


@pytest.mark.parametrize("sql", [
    "SELECT length(replace(printf('%.*c', 500000000, 'x'),'x','xx'))",
    "SELECT length(printf('%.*c', 900000000, 'x'))",
])
def test_single_call_huge_string_is_capped(sql: str, ds) -> None:
    policy = ADMIN.model_copy(deep=True)
    policy.timeout_s = 3.0
    started = time.monotonic()
    try:
        r = run_readonly(ds, sql, policy)
    except Exception:  # noqa: BLE001 - "string or blob too big" is an acceptable outcome
        r = None
    assert time.monotonic() - started < 2.5
    if r is not None:
        assert r.rows[0][0] in (None,) or r.rows[0][0] <= 5_000_000
