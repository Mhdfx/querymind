import inspect
import logging
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.ai.contracts import SchemaInfo, TableDoc
from app.auth.deps import AdminUser, CurrentUser
from app.db.models import (
    Conversation,
    DataSource,
    DictionaryEntry,
    FewShotExample,
    GlossaryTerm,
    RolePermission,
    User,
    Widget,
)
from app.db.session import DbSession
from app.services import uploads
from app.services.ai_bridge import ai_function_or_503
from app.services.chat import get_datasource_or_404
from app.services.context import dictionary_for
from app.services.llm import effective_llm
from app.services.security import policy_for
from app.services.seed import sqlite_url
from app.services.serializers import datasource_info, datasource_out

log = logging.getLogger("querymind.datasources")
router = APIRouter(prefix="/datasources", tags=["datasources"])

_schema_cache: dict[tuple[int, str], SchemaInfo] = {}


def clear_schema_cache(datasource_id: int | None = None) -> None:
    for key in list(_schema_cache):
        if datasource_id is None or key[0] == datasource_id:
            _schema_cache.pop(key, None)


def get_schema(ds: DataSource) -> SchemaInfo:
    key = (ds.id, ds.url)
    if key not in _schema_cache:
        extract_schema = ai_function_or_503("extract_schema")
        try:
            schema = extract_schema(datasource_info(ds))
        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=502, detail=f"Impossible de lire le schéma : {exc}") from exc
        if isinstance(schema, dict):
            schema = SchemaInfo.model_validate(schema)
        _schema_cache[key] = schema
    return _schema_cache[key]


class DataSourceIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    dialect: Literal["sqlite", "postgresql", "mysql"]
    url: str = Field(min_length=1)


class GlossaryIn(BaseModel):
    term: str = Field(min_length=1, max_length=255)
    definition: str = Field(min_length=1)
    sql_hint: str | None = None


def _glossary_out(t: GlossaryTerm) -> dict:
    return {"id": t.id, "term": t.term, "definition": t.definition, "sql_hint": t.sql_hint}


def _dictionary_out(db: Session, ds_id: int, user: User | None = None, ds: DataSource | None = None) -> dict:
    policy = policy_for(user, ds, db) if user is not None and ds is not None else None
    return {k: v.model_dump() for k, v in dictionary_for(db, ds_id, policy).items()}


@router.get("")
def list_datasources(db: DbSession, _user: CurrentUser) -> list[dict]:
    return [datasource_out(ds) for ds in db.scalars(select(DataSource).order_by(DataSource.id))]


@router.post("", status_code=201)
def create_datasource(body: DataSourceIn, db: DbSession, _admin: AdminUser) -> dict:
    try:
        backend = make_url(body.url).get_backend_name()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=422, detail="Invalid SQLAlchemy URL") from exc
    if backend != body.dialect:
        raise HTTPException(
            status_code=422, detail=f"URL dialect '{backend}' does not match '{body.dialect}'"
        )
    ds = DataSource(name=body.name.strip(), dialect=body.dialect, url=body.url.strip())
    db.add(ds)
    db.commit()
    return datasource_out(ds)


@router.post("/upload", status_code=201)
async def upload_datasource(
    file: Annotated[UploadFile, File()],
    db: DbSession,
    _admin: AdminUser,
    name: Annotated[str | None, Form()] = None,
) -> dict:
    content = await file.read(uploads.MAX_UPLOAD_BYTES + 1)
    try:
        frames = uploads.read_tables(file.filename or "data.csv", content)
    except uploads.UploadError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    path = uploads.write_sqlite(frames)
    ds = DataSource(
        name=(name or file.filename or "Import").strip()[:255], dialect="sqlite", url=sqlite_url(path)
    )
    db.add(ds)
    db.commit()
    out = datasource_out(ds)
    out["tables"] = [{"name": t, "rows": len(df), "columns": list(df.columns)} for t, df in frames.items()]
    return out


@router.post("/{datasource_id}/test")
def test_datasource(datasource_id: int, db: DbSession, _admin: AdminUser) -> dict:
    ds = get_datasource_or_404(db, datasource_id)
    check_connection = ai_function_or_503("check_connection")
    try:
        ok, message = check_connection(datasource_info(ds))
    except Exception as exc:  # noqa: BLE001
        ok, message = False, str(exc)
    return {"ok": bool(ok), "message": str(message)}


@router.delete("/{datasource_id}", status_code=204)
def delete_datasource(datasource_id: int, db: DbSession, _admin: AdminUser) -> Response:
    ds = get_datasource_or_404(db, datasource_id)
    if ds.is_demo:
        raise HTTPException(status_code=400, detail="The demo datasource cannot be deleted")
    for model in (DictionaryEntry, GlossaryTerm, FewShotExample, RolePermission):
        db.query(model).filter(model.datasource_id == ds.id).delete(synchronize_session=False)
    for model in (Conversation, Widget):
        db.query(model).filter(model.datasource_id == ds.id).update(
            {"datasource_id": None}, synchronize_session=False
        )
    db.delete(ds)
    db.commit()
    clear_schema_cache(datasource_id)
    return Response(status_code=204)


@router.get("/{datasource_id}/schema")
def datasource_schema(datasource_id: int, db: DbSession, user: CurrentUser) -> dict:
    ds = get_datasource_or_404(db, datasource_id)
    schema = get_schema(ds)
    policy = policy_for(user, ds, db)
    tables = []
    for table in schema.tables:
        if policy.allowed_tables is not None and table.name not in policy.allowed_tables:
            continue
        hidden = set(policy.hidden_columns.get(table.name, []))
        masked = set(policy.masked_columns.get(table.name, []))
        cols = []
        for col in table.columns:
            if col.name in hidden:
                continue
            data = col.model_dump()
            if col.name in masked:
                data["sample_values"] = []
                data["masked"] = True
            cols.append(data)
        tables.append(table.model_dump() | {"columns": cols})
    return {"dialect": schema.dialect, "tables": tables, "dictionary": _dictionary_out(db, ds.id, user, ds)}


@router.post("/{datasource_id}/dictionary/generate")
async def generate_dictionary(datasource_id: int, db: DbSession, _admin: AdminUser) -> dict:
    ds = get_datasource_or_404(db, datasource_id)
    schema = get_schema(ds)
    generate = ai_function_or_503("generate_dictionary")
    try:
        docs = generate(datasource_info(ds), schema, effective_llm(db))
        if inspect.isawaitable(docs):
            docs = await docs
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Génération du dictionnaire impossible : {exc}") from exc
    # Drafts are returned, NOT persisted: the AI only ever uses the dictionary an admin validated
    # (PUT /dictionary). The admin UI merges these drafts into its editor and saves them on "Validate".
    drafts: dict[str, dict] = {}
    for table, doc in (docs or {}).items():
        doc = doc if isinstance(doc, TableDoc) else TableDoc.model_validate(doc)
        drafts[table] = TableDoc(description=doc.description, columns=dict(doc.columns), validated=False).model_dump()
    return drafts


@router.put("/{datasource_id}/dictionary")
def put_dictionary(
    datasource_id: int,
    body: dict[str, TableDoc],
    db: DbSession,
    _admin: AdminUser,
) -> dict:
    ds = get_datasource_or_404(db, datasource_id)
    db.query(DictionaryEntry).filter(DictionaryEntry.datasource_id == ds.id).delete(synchronize_session=False)
    _store_dictionary(db, ds.id, body, validated=True)
    return _dictionary_out(db, ds.id)


def _store_dictionary(db: Session, ds_id: int, docs: dict, validated: bool) -> None:
    existing = {
        e.table_name: e
        for e in db.scalars(select(DictionaryEntry).where(DictionaryEntry.datasource_id == ds_id))
    }
    for table, doc in (docs or {}).items():
        doc = doc if isinstance(doc, TableDoc) else TableDoc.model_validate(doc)
        entry = existing.get(table) or DictionaryEntry(datasource_id=ds_id, table_name=table)
        entry.description = doc.description
        entry.columns = dict(doc.columns)
        entry.validated = validated
        db.add(entry)
    db.commit()


@router.get("/{datasource_id}/glossary")
def list_glossary(datasource_id: int, db: DbSession, _user: CurrentUser) -> list[dict]:
    ds = get_datasource_or_404(db, datasource_id)
    rows = db.scalars(
        select(GlossaryTerm).where(GlossaryTerm.datasource_id == ds.id).order_by(GlossaryTerm.term)
    )
    return [_glossary_out(t) for t in rows]


@router.post("/{datasource_id}/glossary", status_code=201)
def create_glossary(datasource_id: int, body: GlossaryIn, db: DbSession, _admin: AdminUser) -> dict:
    ds = get_datasource_or_404(db, datasource_id)
    term = GlossaryTerm(
        datasource_id=ds.id,
        term=body.term.strip(),
        definition=body.definition.strip(),
        sql_hint=body.sql_hint,
    )
    db.add(term)
    db.commit()
    return _glossary_out(term)


@router.put("/{datasource_id}/glossary/{term_id}")
def update_glossary(
    datasource_id: int, term_id: int, body: GlossaryIn, db: DbSession, _admin: AdminUser
) -> dict:
    term = db.get(GlossaryTerm, term_id)
    if term is None or term.datasource_id != datasource_id:
        raise HTTPException(status_code=404, detail="Glossary term not found")
    term.term, term.definition, term.sql_hint = body.term.strip(), body.definition.strip(), body.sql_hint
    db.commit()
    return _glossary_out(term)


@router.delete("/{datasource_id}/glossary/{term_id}", status_code=204)
def delete_glossary(datasource_id: int, term_id: int, db: DbSession, _admin: AdminUser) -> Response:
    term = db.get(GlossaryTerm, term_id)
    if term is None or term.datasource_id != datasource_id:
        raise HTTPException(status_code=404, detail="Glossary term not found")
    db.delete(term)
    db.commit()
    return Response(status_code=204)
