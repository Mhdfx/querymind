"""Core API test fixtures: temp SQLite app DB, fake AI engine (no network), fast bcrypt."""

from __future__ import annotations

import importlib
import sys
import types
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.ai.contracts import (
    AskContext,
    AskResult,
    ChartSpec,
    ColumnInfo,
    DataSourceInfo,
    GuardError,
    QueryResult,
    ResultColumn,
    SchemaInfo,
    SecurityPolicy,
    TableDoc,
    TableInfo,
)


class FakeAI:
    """Stand-in for app.ai, coded strictly against contracts.py."""

    def __init__(self) -> None:
        self.contexts: list[AskContext] = []
        self.policies: list[SecurityPolicy] = []
        self.sqls: list[str] = []

    def _result(self, ctx: AskContext) -> AskResult:
        return AskResult(
            status="ok",
            question=ctx.question,
            language="fr",
            intent="data",
            sql="SELECT v.nom AS ville, SUM(montant_ht) AS ca FROM ventes GROUP BY 1",
            sql_explanation="J'ai additionné le montant des ventes par ville.",
            columns=[ResultColumn(name="ville", type="text"), ResultColumn(name="ca", type="number")],
            rows=[["Casablanca", 1200.5], ["Rabat", 800.0]],
            row_count=2,
            chart=ChartSpec(type="bar", x="ville", y=["ca"], title="CA par ville"),
            summary="Casablanca est en tête.",
            follow_ups=["Et par mois ?", "Et par canal ?", "Top produits ?"],
            confidence=0.9,
            attempts=1,
            tables_used=["ventes", "villes"],
            latency_ms=120,
            tokens={"input": 100, "output": 20},
            provider=ctx.llm.provider,
            model=ctx.llm.model,
            demo_mode=ctx.llm.provider == "demo",
        )

    async def answer_question(self, ctx: AskContext) -> AskResult:
        self.contexts.append(ctx)
        if "boom" in ctx.question:
            raise RuntimeError("engine exploded")
        return self._result(ctx)

    async def stream_answer(self, ctx: AskContext):
        self.contexts.append(ctx)
        for stage in ("routing", "schema", "sql", "guard", "execute", "analyze"):
            yield {"type": "stage", "stage": stage, "message": stage}
        if "boom" in ctx.question:
            yield {"type": "error", "error": "engine exploded"}
            return
        yield {"type": "result", "result": self._result(ctx)}

    def run_readonly(self, ds: DataSourceInfo, sql: str, policy: SecurityPolicy) -> QueryResult:
        self.policies.append(policy)
        self.sqls.append(sql)
        if "drop" in sql.lower():
            raise GuardError("only SELECT is allowed")
        masked = ["telephone"] if policy.masked_columns else []
        return QueryResult(
            columns=[ResultColumn(name="ville", type="text"), ResultColumn(name="ca", type="number")],
            rows=[["Casablanca", 1500.0], ["Fès", 640.25], ["Rabat", None]],
            row_count=3,
            masked_columns=masked,
            sql=sql + " LIMIT 1000",
        )

    def extract_schema(self, ds: DataSourceInfo) -> SchemaInfo:
        return SchemaInfo(
            dialect="sqlite",
            tables=[
                TableInfo(
                    name="commerciaux",
                    columns=[
                        ColumnInfo(name="id", type="INTEGER", primary_key=True),
                        ColumnInfo(name="nom", type="TEXT", sample_values=["Alaoui"]),
                        ColumnInfo(name="telephone", type="TEXT", sample_values=["0612345678"]),
                        ColumnInfo(name="salaire_mensuel", type="REAL", sample_values=[9000]),
                    ],
                    row_count=40,
                ),
                TableInfo(name="ventes", columns=[ColumnInfo(name="id", type="INTEGER", primary_key=True)]),
            ],
        )

    async def generate_dictionary(self, ds, schema, llm) -> dict[str, TableDoc]:
        return {
            t.name: TableDoc(description=f"Table {t.name}", columns={"id": "identifiant"})
            for t in schema.tables
        }

    def check_connection(self, ds: DataSourceInfo) -> tuple[bool, str]:
        return True, f"Connexion OK ({ds.dialect})"


def _ai_module() -> types.ModuleType:
    try:
        return importlib.import_module("app.ai")
    except Exception:  # noqa: BLE001 - engine may be mid-build: use a bare module
        mod = types.ModuleType("app.ai")
        sys.modules["app.ai"] = mod
        return mod


@pytest.fixture
def fake_ai(monkeypatch) -> FakeAI:
    fake = FakeAI()
    mod = _ai_module()
    for name in (
        "answer_question",
        "stream_answer",
        "run_readonly",
        "extract_schema",
        "generate_dictionary",
        "check_connection",
    ):
        monkeypatch.setattr(mod, name, getattr(fake, name), raising=False)
    return fake


@pytest.fixture
def client(tmp_path: Path, monkeypatch, fake_ai) -> Iterator[TestClient]:
    from app.api import datasources as ds_api
    from app.auth import security
    from app.config import get_settings
    from app.main import create_app
    from app.services import uploads

    monkeypatch.setattr(security, "BCRYPT_ROUNDS", 4)
    monkeypatch.setattr(get_settings(), "jwt_secret", "test-secret-" + "x" * 32)
    monkeypatch.setattr(uploads, "UPLOADS_DIR", tmp_path / "uploads")
    ds_api.clear_schema_cache()
    app = create_app(database_url=f"sqlite:///{(tmp_path / 'app.sqlite').as_posix()}", build_demo=False)
    with TestClient(app) as c:
        yield c
    ds_api.clear_schema_cache()


def login(client: TestClient, email: str, password: str = "password") -> dict[str, str]:
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def admin_h(client) -> dict[str, str]:
    return login(client, "admin@querymind.ma")


@pytest.fixture
def analyst_h(client) -> dict[str, str]:
    return login(client, "analyste@querymind.ma")


@pytest.fixture
def metier_h(client) -> dict[str, str]:
    return login(client, "metier@querymind.ma")


@pytest.fixture
def demo_ds_id(client, admin_h) -> int:
    r = client.get("/api/datasources", headers=admin_h)
    demo = [d for d in r.json() if d["is_demo"]]
    assert demo, r.json()
    return demo[0]["id"]


def ask(client: TestClient, headers, ds_id: int, question: str, conversation_id: int | None = None) -> dict:
    body = {"question": question, "datasource_id": ds_id}
    if conversation_id is not None:
        body["conversation_id"] = conversation_id
    r = client.post("/api/chat/ask", json=body, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()
