"""Schema extraction (F1.3): tables, columns, PK/FK, sample values and row counts via SQLAlchemy
inspect on a read-only connection. Cached per datasource for a few minutes."""
from __future__ import annotations

import threading
import time

from sqlalchemy import inspect, text

from .contracts import ColumnInfo, DataSourceInfo, SchemaInfo, TableInfo
from .executor import QueryExecutionError, readonly_engine

_CACHE: dict[str, tuple[float, SchemaInfo]] = {}
_LOCK = threading.Lock()
CACHE_TTL_S = 600.0

# never sample values of sensitive-looking columns (they would be sent to the LLM)
SENSITIVE_HINTS = ("tel", "phone", "mobile", "email", "mail", "cin", "password", "passwd", "pwd", "hash",
                   "salaire", "salary", "iban", "rib", "card", "carte", "token", "secret", "adresse", "address",
                   "ssn", "passport")
MAX_DISTINCT_LISTED = 30


def _is_sensitive(col: str) -> bool:
    c = col.lower()
    return any(h in c for h in SENSITIVE_HINTS)


def _q(name: str, dialect: str) -> str:
    if dialect == "mysql":
        return "`" + name.replace("`", "``") + "`"
    return '"' + name.replace('"', '""') + '"'


def _cache_key(ds: DataSourceInfo) -> str:
    return f"{ds.id}|{ds.dialect}|{ds.url}"


def clear_schema_cache(ds: DataSourceInfo | None = None) -> None:
    with _LOCK:
        if ds is None:
            _CACHE.clear()
        else:
            _CACHE.pop(_cache_key(ds), None)


def extract_schema(ds: DataSourceInfo, use_cache: bool = True) -> SchemaInfo:
    key = _cache_key(ds)
    now = time.monotonic()
    if use_cache:
        with _LOCK:
            hit = _CACHE.get(key)
            if hit and now - hit[0] < CACHE_TTL_S:
                return hit[1]
    try:
        schema = _extract(ds)
    except QueryExecutionError:
        raise
    except Exception as e:  # noqa: BLE001
        raise QueryExecutionError(f"Impossible de lire le schéma : {str(e).splitlines()[0] if str(e) else e}") from e
    with _LOCK:
        _CACHE[key] = (now, schema)
    return schema


def _extract(ds: DataSourceInfo) -> SchemaInfo:
    eng = readonly_engine(ds)
    insp = inspect(eng)
    schema_name = None
    tables: list[TableInfo] = []
    names = sorted(n for n in insp.get_table_names(schema=schema_name) if not n.lower().startswith("sqlite_"))
    with eng.connect() as conn:
        for tname in names:
            pk = set((insp.get_pk_constraint(tname) or {}).get("constrained_columns") or [])
            fks: dict[str, str] = {}
            for fk in insp.get_foreign_keys(tname) or []:
                for c, rc in zip(fk.get("constrained_columns") or [], fk.get("referred_columns") or [], strict=False):
                    fks[c] = f"{fk.get('referred_table')}.{rc}"
            try:
                row_count = int(conn.execute(text(f"SELECT COUNT(*) FROM {_q(tname, ds.dialect)}")).scalar() or 0)
            except Exception:  # noqa: BLE001
                row_count = None
            cols: list[ColumnInfo] = []
            for c in insp.get_columns(tname):
                cname = c["name"]
                ctype = str(c.get("type") or "")
                samples: list = []
                if not _is_sensitive(cname) and cname not in pk and not cname.endswith("_id"):
                    samples = _samples(conn, ds.dialect, tname, cname, ctype)
                cols.append(ColumnInfo(
                    name=cname, type=ctype or "TEXT", nullable=bool(c.get("nullable", True)),
                    primary_key=cname in pk, foreign_key=fks.get(cname), sample_values=samples,
                ))
            tables.append(TableInfo(name=tname, columns=cols, row_count=row_count))
    return SchemaInfo(dialect=ds.dialect, tables=tables)


def _samples(conn, dialect: str, table: str, col: str, ctype: str) -> list:
    qt, qc = _q(table, dialect), _q(col, dialect)
    t = ctype.upper()
    try:
        if any(k in t for k in ("DATE", "TIME")) or col.lower().startswith("date"):
            row = conn.execute(text(f"SELECT MIN({qc}), MAX({qc}) FROM {qt}")).first()
            return [str(v) for v in row if v is not None] if row else []
        if any(k in t for k in ("INT", "REAL", "NUM", "DEC", "FLOAT", "DOUBLE")):
            row = conn.execute(text(f"SELECT MIN({qc}), MAX({qc}) FROM {qt}")).first()
            return [v for v in row if v is not None] if row else []
        rows = conn.execute(
            text(f"SELECT DISTINCT {qc} FROM {qt} WHERE {qc} IS NOT NULL LIMIT {MAX_DISTINCT_LISTED + 1}")
        ).fetchall()
        vals = [r[0] for r in rows]
        if len(vals) > MAX_DISTINCT_LISTED:
            return [str(v)[:60] for v in vals[:5]]
        return [str(v)[:60] for v in vals]
    except Exception:  # noqa: BLE001
        return []


def check_connection(ds: DataSourceInfo) -> tuple[bool, str]:
    try:
        eng = readonly_engine(ds)
        with eng.connect() as conn:
            conn.execute(text("SELECT 1")).scalar()
        n = len(inspect(eng).get_table_names())
        return True, f"Connexion réussie ({ds.dialect}, {n} table(s), lecture seule)."
    except QueryExecutionError as e:
        return False, str(e)
    except Exception as e:  # noqa: BLE001
        msg = str(getattr(e, "orig", e) or e).strip().splitlines()
        return False, f"Connexion impossible : {msg[0] if msg else type(e).__name__}"
