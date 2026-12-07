"""SQL Guard (CONTRACT §4): sqlglot-AST validation of LLM/user SQL before it can reach a database.

Rules: exactly one SELECT (or WITH…SELECT / UNION of SELECTs); no DML/DDL/PRAGMA/ATTACH/SET/…
anywhere in the tree (data-modifying CTEs included); no SELECT … INTO / FOR UPDATE; no dangerous
functions; no system catalogs; only tables/columns allowed by the SecurityPolicy (aliases resolved,
`*` expanded to allowed columns when the table has hidden or masked columns); the outermost LIMIT is
clamped to min(user limit, max_rows + 1) so truncation can be detected. The SQL that is returned is
re-rendered from the AST in the datasource dialect (comments stripped)."""
from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError, TokenError
from sqlglot.tokens import TokenType

from .contracts import GuardError, SchemaInfo, SecurityPolicy

logging.getLogger("sqlglot").setLevel(logging.ERROR)

SQLGLOT_DIALECT = {"sqlite": "sqlite", "postgresql": "postgres", "mysql": "mysql"}

FORBIDDEN_NODES = {
    "Insert", "Update", "Delete", "Merge", "Drop", "Alter", "AlterTable", "AlterColumn", "Create",
    "Command", "TruncateTable", "Pragma", "Attach", "Detach", "Use", "Set", "SetItem", "Transaction",
    "Commit", "Rollback", "Grant", "Revoke", "Copy", "Into", "LoadData", "Kill", "Analyze", "Cache",
    "Uncache", "Refresh", "Describe", "Show", "Execute", "Call", "Lock", "Export", "Install", "Comment",
    "Declare", "DeclareItem",
}
FORBIDDEN_KEYWORDS = {
    "INSERT", "UPDATE", "DELETE", "MERGE", "DROP", "ALTER", "CREATE", "TRUNCATE", "GRANT", "REVOKE",
    "ATTACH", "DETACH", "PRAGMA", "VACUUM", "COPY", "CALL", "EXEC", "EXECUTE", "REINDEX", "SET",
    "UPSERT", "HANDLER", "OUTFILE", "DUMPFILE", "SHUTDOWN", "LOCK", "UNLOCK", "PREPARE", "DEALLOCATE",
    "LISTEN", "NOTIFY", "DO", "LOAD", "IMPORT", "INSTALL",
}
DANGEROUS_FUNCTIONS = {
    # sqlite
    "load_extension", "readfile", "writefile", "edit", "fts3_tokenizer", "zipfile", "sqlar_compress",
    "sqlar_uncompress", "randomblob", "zeroblob", "sqlite_compileoption_get", "sqlite_offset",
    # postgres
    "pg_sleep", "pg_sleep_for", "pg_sleep_until", "pg_read_file", "pg_read_binary_file", "pg_ls_dir",
    "pg_stat_file", "lo_import", "lo_export", "lo_get", "lo_put", "lo_create", "lo_unlink", "dblink",
    "dblink_exec", "dblink_connect", "dblink_send_query", "pg_terminate_backend", "pg_cancel_backend",
    "pg_reload_conf", "pg_rotate_logfile", "set_config", "current_setting", "query_to_xml",
    "pg_file_write", "pg_logdir_ls", "copy_from", "pg_execute_server_program", "txid_current",
    "pg_advisory_lock", "pg_try_advisory_lock",
    # mysql / generic
    "sleep", "benchmark", "load_file", "sys_exec", "sys_eval", "get_lock", "release_lock",
    "xp_cmdshell", "openrowset", "opendatasource", "master_pos_wait", "extractvalue", "updatexml",
}
DANGEROUS_PREFIXES = ("pg_", "pragma_", "sqlite_", "lo_", "dblink", "xp_", "sys_")
SYSTEM_SCHEMAS = {"information_schema", "pg_catalog", "mysql", "sys", "performance_schema", "temp",
                  "sqlite_temp_master", "pg_toast"}
ALLOWED_QUALIFIERS = {"main", "public", ""}
SYSTEM_TABLE_PREFIXES = ("sqlite_", "pg_", "information_schema")


@dataclass
class GuardResult:
    sql: str
    tables: list[str]
    limit: int
    limit_injected: bool
    warnings: list[str] = field(default_factory=list)
    expression: exp.Expression | None = None


def _clean(sql: str) -> str:
    if sql is None:
        raise GuardError("Requête SQL vide.")
    if "\x00" in sql:
        raise GuardError("Caractère nul interdit dans la requête.")
    text = unicodedata.normalize("NFKC", sql)
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Cf")  # zero-width & bidi controls
    text = text.strip()
    # tolerate a single trailing semicolon, nothing else
    text = re.sub(r";\s*$", "", text).strip()
    if not text:
        raise GuardError("Requête SQL vide.")
    return text


def _keyword_scan(sql: str, dialect: str) -> None:
    try:
        toks = sqlglot.Dialect.get_or_raise(dialect).tokenize(sql)
    except (TokenError, Exception) as e:  # noqa: BLE001 - any tokenizer failure is a rejection
        raise GuardError(f"Requête SQL illisible : {e}") from e
    for t in toks:
        if t.token_type in (TokenType.STRING, TokenType.NATIONAL_STRING, TokenType.IDENTIFIER):
            continue  # string literals and "quoted identifiers" are data, not keywords
        if t.token_type == TokenType.SEMICOLON:
            raise GuardError("Une seule instruction SQL est autorisée (point-virgule interdit).")
        if t.text.upper() in FORBIDDEN_KEYWORDS:
            raise GuardError(f"Mot-clé interdit dans une requête de lecture : {t.text.upper()}.")


def _func_name(node: exp.Expression) -> str:
    if isinstance(node, exp.Anonymous):
        return str(node.name or "").lower()
    try:
        return (node.sql_name() or "").lower()
    except Exception:  # noqa: BLE001
        return type(node).__name__.lower()


def _real_table_key(t: exp.Table) -> str:
    return (t.name or "").lower()


def guard_sql(
    sql: str,
    dialect: str,
    policy: SecurityPolicy,
    schema: SchemaInfo | None = None,
) -> GuardResult:
    """Validate and normalise one read-only query. Raises GuardError (never executes anything)."""
    read = SQLGLOT_DIALECT.get(dialect, dialect)
    text = _clean(sql)
    _keyword_scan(text, read)
    try:
        statements = [s for s in sqlglot.parse(text, read=read) if s is not None]
    except (ParseError, TokenError) as e:
        raise GuardError(f"SQL invalide : {str(e).splitlines()[0]}") from e
    if len(statements) != 1:
        raise GuardError("Une seule instruction SQL est autorisée.")
    root = statements[0]
    while isinstance(root, (exp.Subquery, exp.Paren)) and isinstance(root.this, (exp.Query, exp.Subquery)):
        root = root.this
    if not isinstance(root, (exp.Select, exp.SetOperation)):
        raise GuardError("Seules les requêtes SELECT sont autorisées.")
    for sel in root.find_all(exp.Select):
        if not sel.expressions:
            raise GuardError("SQL invalide : SELECT sans colonnes.")

    warnings: list[str] = []
    for node in root.walk():
        name = type(node).__name__
        if name in FORBIDDEN_NODES:
            raise GuardError(f"Opération interdite dans une requête de lecture : {name.upper()}.")
        if isinstance(node, exp.Func):
            fname = _func_name(node)
            if fname in DANGEROUS_FUNCTIONS or fname.startswith(DANGEROUS_PREFIXES):
                raise GuardError(f"Fonction interdite : {fname}().")

    # ------------------------------------------------------------------ tables
    known: dict[str, set[str]] = {}
    if schema is not None:
        known = {t.name.lower(): {c.name.lower() for c in t.columns} for t in schema.tables}
    allowed = {t.lower() for t in policy.allowed_tables} if policy.allowed_tables is not None else None
    hidden = {t.lower(): {c.lower() for c in cols} for t, cols in policy.hidden_columns.items()}
    masked = {t.lower(): {c.lower() for c in cols} for t, cols in policy.masked_columns.items()}
    cte_names = {(c.alias_or_name or "").lower() for c in root.find_all(exp.CTE)}

    used_tables: list[str] = []
    for t in root.find_all(exp.Table):
        name = _real_table_key(t)
        if not name and isinstance(t.this, exp.Func):
            continue  # table-valued function, already screened above
        qualifier = (t.db or "").lower()
        catalog = (t.catalog or "").lower()
        if qualifier in SYSTEM_SCHEMAS or catalog in SYSTEM_SCHEMAS or name.startswith(SYSTEM_TABLE_PREFIXES):
            raise GuardError("Accès aux catalogues système interdit.")
        if qualifier not in ALLOWED_QUALIFIERS or catalog:
            raise GuardError(f"Schéma/base non autorisé : {qualifier or catalog}.")
        if name in cte_names and not qualifier:
            continue
        if known and name not in known:
            raise GuardError(f"Table inconnue : {t.name}.")
        if allowed is not None and name not in allowed:
            raise GuardError(f"Accès refusé à la table {t.name} pour votre rôle.")
        if name not in used_tables:
            used_tables.append(name)

    # ------------------------------------------------------------------ hidden columns (RBAC)
    alias_to_real: dict[str, set[str]] = {}
    derived_aliases: set[str] = set(cte_names)
    for t in root.find_all(exp.Table):
        real = _real_table_key(t)
        if not real or real in cte_names:
            if t.alias_or_name:
                derived_aliases.add(t.alias_or_name.lower())
            continue
        alias_to_real.setdefault((t.alias_or_name or real).lower(), set()).add(real)
        alias_to_real.setdefault(real, set()).add(real)
    for sq in root.find_all(exp.Subquery):
        if sq.alias:
            derived_aliases.add(sq.alias.lower())
    hidden_in_query = {c for real in used_tables for c in hidden.get(real, set())}
    if hidden_in_query:
        # NATURAL joins compare every same-named column implicitly (hidden ones included).
        for j in root.find_all(exp.Join):
            if (j.args.get("method") or "").upper() == "NATURAL" or (j.text("kind") or "").upper() == "NATURAL":
                raise GuardError("NATURAL JOIN interdit sur des tables aux colonnes protégées : utilisez ON.")
    column_name_ids: set[int] = set()
    for col in root.find_all(exp.Column):
        if isinstance(col.this, exp.Star):
            continue
        if isinstance(col.this, exp.Identifier):
            column_name_ids.add(id(col.this))
        cname = (col.name or "").lower()
        if cname not in hidden_in_query:
            continue
        tq = (col.table or "").lower()
        if tq and tq in alias_to_real and tq not in derived_aliases:
            if any(cname in hidden.get(real, set()) for real in alias_to_real[tq]):
                raise GuardError(f"Colonne non autorisée pour votre rôle : {cname}.")
        else:
            # unqualified, or qualified by a derived table / CTE whose column list may rename a hidden
            # column: refuse conservatively.
            raise GuardError(f"Colonne non autorisée pour votre rôle : {cname}.")
    if hidden_in_query:
        # Any other identifier carrying a hidden column name (JOIN … USING (…), CTE / derived-table
        # column lists, output aliases) can be used to read or compare the hidden column: refuse it.
        for ident in root.find_all(exp.Identifier):
            if id(ident) in column_name_ids:
                continue
            if isinstance(ident.parent, exp.Table) and ident.parent.args.get("this") is ident:
                continue  # a table name, already checked above
            if (ident.name or "").lower() in hidden_in_query:
                raise GuardError(f"Colonne non autorisée pour votre rôle : {ident.name.lower()}.")

    # ------------------------------------------------------------------ stars
    for select in list(root.find_all(exp.Select)):
        sources: list[tuple[str, str | None]] = []  # (alias used in SQL, real table or None for derived)
        from_ = select.args.get("from") or select.args.get("from_")
        joins = select.args.get("joins") or []
        src_nodes = ([from_.this] if from_ is not None else []) + [j.this for j in joins]
        for src in src_nodes:
            if isinstance(src, exp.Table) and _real_table_key(src) and _real_table_key(src) not in cte_names:
                sources.append(((src.alias_or_name or src.name).lower(), _real_table_key(src)))
            else:
                sources.append(((getattr(src, "alias_or_name", "") or "").lower(), None))
        # expand * / t.* when a real source table has hidden or masked columns
        new_exprs: list[exp.Expression] = []
        changed = False
        for proj in select.expressions:
            is_star = isinstance(proj, exp.Star)
            is_tstar = isinstance(proj, exp.Column) and isinstance(proj.this, exp.Star)
            if not (is_star or is_tstar):
                new_exprs.append(proj)
                continue
            targets = sources if is_star else [(a, r) for a, r in sources if a == (proj.table or "").lower()]
            if is_tstar and not targets:
                new_exprs.append(proj)
                continue
            needs = any(r and (hidden.get(r) or masked.get(r)) for _, r in targets)
            if not needs:
                new_exprs.append(proj)
                continue
            for alias, real in targets:
                if real and (hidden.get(real) or masked.get(real)):
                    table_info = next((t for t in (schema.tables if schema else []) if t.name.lower() == real), None)
                    if table_info is None:
                        raise GuardError(f"« * » interdit sur la table {real} (colonnes protégées) : listez les colonnes.")
                    for c in table_info.columns:
                        if c.name.lower() in hidden.get(real, set()):
                            continue
                        new_exprs.append(exp.column(c.name, table=alias, quoted=False))
                elif real:
                    new_exprs.append(exp.Column(this=exp.Star(), table=exp.to_identifier(alias)))
                elif alias:
                    new_exprs.append(exp.Column(this=exp.Star(), table=exp.to_identifier(alias)))
                else:
                    raise GuardError("« * » ambigu sur une sous-requête sans alias : listez les colonnes.")
            changed = True
        if changed:
            select.set("expressions", new_exprs)
            warnings.append("« * » remplacé par la liste des colonnes autorisées.")

    # ------------------------------------------------------------------ LIMIT clamp
    hard = max(1, int(policy.max_rows)) + 1
    limit_node = root.args.get("limit")
    user_limit: int | None = None
    if isinstance(limit_node, exp.Limit):
        lit = limit_node.args.get("expression")
        if isinstance(lit, exp.Literal) and lit.is_int:
            user_limit = int(lit.this)
    elif isinstance(limit_node, exp.Fetch):
        cnt = limit_node.args.get("count")
        if isinstance(cnt, exp.Literal) and cnt.is_int:
            user_limit = int(cnt.this)
    if root.args.get("fetch") is not None:
        root.set("fetch", None)
    final_limit = hard if user_limit is None else min(user_limit, hard)
    if user_limit is not None and user_limit > policy.max_rows:
        warnings.append(f"LIMIT réduit à {policy.max_rows} lignes maximum.")
    root.set("limit", exp.Limit(expression=exp.Literal.number(final_limit)))

    rendered = root.sql(dialect=read, comments=False)
    return GuardResult(
        sql=rendered,
        tables=used_tables,
        limit=final_limit,
        limit_injected=user_limit is None or user_limit > policy.max_rows,
        warnings=warnings,
        expression=root,
    )
