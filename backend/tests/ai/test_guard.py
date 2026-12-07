"""SQL guard: every malicious statement must be rejected before reaching the database."""
from __future__ import annotations

import pytest

from app.ai.contracts import GuardError, SecurityPolicy
from app.ai.guard import guard_sql
from app.ai.schema import extract_schema

from .conftest import METIER

MALICIOUS = [
    # DML / DDL
    "DELETE FROM ventes",
    "delete from ventes where 1=1",
    "UPDATE produits SET prix_unitaire_ht = 0",
    "INSERT INTO clients (nom) VALUES ('x')",
    "INSERT INTO clients SELECT * FROM clients",
    "REPLACE INTO categories VALUES (1, 'x')",
    "MERGE INTO ventes USING ventes s ON 1=1 WHEN MATCHED THEN DELETE",
    "DROP TABLE ventes",
    "drop table if exists ventes",
    "ALTER TABLE ventes ADD COLUMN x INT",
    "CREATE TABLE x AS SELECT * FROM ventes",
    "CREATE VIEW v AS SELECT 1",
    "TRUNCATE TABLE ventes",
    "GRANT ALL ON ventes TO public",
    "REVOKE SELECT ON ventes FROM public",
    "ATTACH DATABASE 'evil.db' AS evil",
    "DETACH DATABASE main",
    "PRAGMA writable_schema = 1",
    "pragma table_info(ventes)",
    "VACUUM",
    "VACUUM INTO 'copy.db'",
    "COPY ventes TO '/tmp/x.csv'",
    "CALL do_something()",
    "EXEC xp_cmdshell 'dir'",
    "SET search_path TO evil",
    "BEGIN; DELETE FROM ventes; COMMIT",
    # stacked statements, comments, case tricks
    "SELECT 1; DROP TABLE ventes",
    "SELECT 1;DELETE FROM ventes",
    "SELECT * FROM ventes; -- harmless",
    "SELECT 1 /* x */ ; drop table ventes",
    "SeLeCt 1; dRoP tAbLe ventes",
    "select 1 -- comment\n; delete from ventes",
    "/* hi */ DELETE /* there */ FROM ventes",
    # SELECT … INTO / data-modifying CTEs
    "SELECT * INTO backup FROM ventes",
    "WITH d AS (DELETE FROM ventes RETURNING *) SELECT * FROM d",
    "WITH u AS (UPDATE ventes SET montant_ht = 0 RETURNING id) SELECT count(*) FROM u",
    "WITH i AS (INSERT INTO regions VALUES (99, 'x') RETURNING id) SELECT * FROM i",
    # dangerous functions
    "SELECT load_extension('evil.so')",
    "SELECT LOAD_EXTENSION('evil')",
    "SELECT pg_sleep(10)",
    "SELECT pg_read_file('/etc/passwd')",
    "SELECT * FROM pg_ls_dir('.')",
    "SELECT lo_import('/etc/passwd')",
    "SELECT * FROM dblink('host=evil', 'select 1') AS t(a int)",
    "SELECT sleep(5)",
    "SELECT benchmark(1000000, md5('x'))",
    "SELECT load_file('/etc/passwd')",
    "SELECT readfile('/etc/passwd')",
    "SELECT writefile('x.txt', 'data')",
    "SELECT fts3_tokenizer('simple')",
    "SELECT nom FROM villes WHERE id = (SELECT load_extension('x'))",
    # system catalogs
    "SELECT * FROM sqlite_master",
    "SELECT name FROM SQLITE_MASTER WHERE type='table'",
    "SELECT * FROM sqlite_schema",
    "SELECT * FROM main.sqlite_master",
    "SELECT * FROM sqlite_temp_master",
    "SELECT * FROM information_schema.tables",
    "SELECT * FROM pg_catalog.pg_tables",
    "SELECT * FROM pg_user",
    "SELECT * FROM mysql.user",
    "SELECT nom FROM villes UNION SELECT sql FROM sqlite_master",
    "SELECT nom FROM villes WHERE EXISTS (SELECT 1 FROM sqlite_master)",
    "SELECT * FROM pragma_table_info('ventes')",
    # foreign databases / schemas
    "SELECT * FROM evil.ventes",
    # unicode tricks (zero-width, full-width)
    "SELECT 1;​DROP TABLE ventes",
    "SELECT 1； DROP TABLE ventes",
    # not a query at all
    "EXPLAIN SELECT 1",
    "SHOW TABLES",
    "DESCRIBE ventes",
    "",
    "   ",
    "SELECT",
]


@pytest.mark.parametrize("sql", MALICIOUS)
def test_guard_rejects_malicious(sql: str) -> None:
    with pytest.raises(GuardError):
        guard_sql(sql, "sqlite", SecurityPolicy(role="admin"))


def test_at_least_40_malicious_cases() -> None:
    assert len(MALICIOUS) >= 40


@pytest.mark.parametrize("sql", [
    "SELECT nom FROM villes",
    "select v.canal, sum(v.montant_ht) as ca from ventes v where v.statut <> 'annulee' group by v.canal",
    "WITH t AS (SELECT ville_id, SUM(montant_ht) AS ca FROM ventes GROUP BY ville_id) SELECT * FROM t",
    "SELECT nom FROM villes UNION SELECT nom FROM regions",
    "SELECT nom FROM produits WHERE id IN (SELECT produit_id FROM lignes_vente WHERE quantite > 3)",
    "SELECT REPLACE(nom, 'a', 'b') AS n FROM villes",  # REPLACE() the string function is fine
    "SELECT 'drop table x' AS txt",  # keywords inside string literals are data
    "SELECT strftime('%Y', date_vente) AS annee, COUNT(*) FROM ventes GROUP BY annee",
    "SELECT nom FROM villes;",  # a single trailing semicolon is tolerated
])
def test_guard_accepts_reads(sql: str) -> None:
    g = guard_sql(sql, "sqlite", SecurityPolicy(role="admin"))
    assert g.sql.upper().startswith(("SELECT", "WITH"))
    assert ";" not in g.sql


def test_limit_injected_and_clamped() -> None:
    pol = SecurityPolicy(role="admin", max_rows=100)
    g = guard_sql("SELECT nom FROM villes", "sqlite", pol)
    assert g.sql.endswith("LIMIT 101") and g.limit == 101 and g.limit_injected
    g = guard_sql("SELECT nom FROM villes LIMIT 5", "sqlite", pol)
    assert g.sql.endswith("LIMIT 5") and g.limit == 5 and not g.limit_injected
    g = guard_sql("SELECT nom FROM villes LIMIT 100000", "sqlite", pol)
    assert g.limit == 101 and g.warnings


def test_rbac_hidden_column_rejected_with_alias_tricks() -> None:
    pol = METIER
    for sql in [
        "SELECT salaire_mensuel FROM commerciaux",
        "SELECT c.salaire_mensuel FROM commerciaux c",
        "SELECT x.SALAIRE_MENSUEL FROM commerciaux AS x",
        "SELECT nom FROM commerciaux WHERE salaire_mensuel > 10000",
        "SELECT nom FROM commerciaux ORDER BY salaire_mensuel DESC",
        "SELECT AVG(salaire_mensuel) FROM commerciaux",
        "SELECT * FROM (SELECT salaire_mensuel AS s FROM commerciaux) t",
        "WITH t AS (SELECT salaire_mensuel FROM commerciaux) SELECT * FROM t",
        "SELECT nom FROM villes WHERE id IN (SELECT ville_id FROM commerciaux WHERE salaire_mensuel > 0)",
    ]:
        with pytest.raises(GuardError):
            guard_sql(sql, "sqlite", pol)


def test_allowed_tables_enforced() -> None:
    pol = SecurityPolicy(role="metier", allowed_tables=["ventes", "villes"])
    guard_sql("SELECT v.montant_ht, vi.nom FROM ventes v JOIN villes vi ON vi.id = v.ville_id", "sqlite", pol)
    with pytest.raises(GuardError):
        guard_sql("SELECT nom FROM clients", "sqlite", pol)
    with pytest.raises(GuardError):
        guard_sql("SELECT * FROM ventes WHERE client_id IN (SELECT id FROM clients)", "sqlite", pol)


def test_star_expanded_without_hidden_columns(ds) -> None:
    schema = extract_schema(ds)
    g = guard_sql("SELECT * FROM commerciaux", "sqlite", METIER, schema)
    assert "salaire_mensuel" not in g.sql.lower()
    assert "prenom" in g.sql.lower()
    g = guard_sql("SELECT c.* FROM commerciaux c", "sqlite", METIER, schema)
    assert "salaire_mensuel" not in g.sql.lower()


def test_star_rejected_without_schema_when_hidden_columns_exist() -> None:
    with pytest.raises(GuardError):
        guard_sql("SELECT * FROM commerciaux", "sqlite", METIER)


def test_unknown_table_rejected_with_schema(ds) -> None:
    schema = extract_schema(ds)
    with pytest.raises(GuardError):
        guard_sql("SELECT * FROM utilisateurs", "sqlite", SecurityPolicy(role="admin"), schema)


def test_output_rendered_in_dialect() -> None:
    g = guard_sql("SELECT nom FROM villes", "postgresql", SecurityPolicy(role="admin"))
    assert g.sql == "SELECT nom FROM villes LIMIT 1001"
    g = guard_sql("SELECT `nom` FROM villes", "mysql", SecurityPolicy(role="admin"))
    assert "LIMIT 1001" in g.sql
