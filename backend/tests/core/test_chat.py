import json

from app.db.models import DataSource, FewShotExample, GlossaryTerm
from app.db.session import get_sessionmaker
from tests.core.conftest import ask


def _add_examples(ds_id: int) -> None:
    db = get_sessionmaker()()
    try:
        db.add_all(
            [
                FewShotExample(
                    datasource_id=ds_id,
                    question="Chiffre d'affaires par ville",
                    sql="SELECT 1",
                    source="seed",
                ),
                FewShotExample(
                    datasource_id=ds_id, question="Nombre de clients actifs", sql="SELECT 2", source="seed"
                ),
                FewShotExample(
                    datasource_id=ds_id, question="Top 5 produits vendus", sql="SELECT 3", source="validated"
                ),
            ]
        )
        db.add(
            GlossaryTerm(datasource_id=ds_id, term="CA", definition="SUM(ventes.montant_ht)", sql_hint=None)
        )
        db.commit()
    finally:
        db.close()


def test_ask_creates_conversation_message_and_audit(client, analyst_h, admin_h, fake_ai, demo_ds_id):
    _add_examples(demo_ds_id)
    msg = ask(client, analyst_h, demo_ds_id, "Quel est le chiffre d'affaires par ville en 2024 ?")
    assert msg["status"] == "ok"
    assert msg["rows"] == [["Casablanca", 1200.5], ["Rabat", 800.0]]
    assert msg["chart"]["type"] == "bar"
    assert (
        msg["feedback"] is None and msg["id"] and msg["conversation_id"] and msg["created_at"].endswith("Z")
    )

    ctx = fake_ai.contexts[-1]
    assert ctx.history == []
    assert ctx.policy.role == "analyst"
    assert ctx.datasource.id == demo_ds_id and ctx.datasource.dialect == "sqlite"
    assert any(t.term == "CA" for t in ctx.glossary)
    assert ctx.examples and ctx.examples[0].question == "Chiffre d'affaires par ville"
    assert all(e.question != "Nombre de clients actifs" for e in ctx.examples)  # no overlap -> not offered
    assert len(ctx.examples) <= 5

    convs = client.get("/api/conversations", headers=analyst_h).json()
    assert len(convs) == 1
    assert convs[0]["title"].startswith("Quel est le chiffre d'affaires")
    assert convs[0]["datasource_id"] == demo_ds_id

    # follow-up: history passed (last turns)
    msg2 = ask(client, analyst_h, demo_ds_id, "et en 2023 ?", msg["conversation_id"])
    assert msg2["conversation_id"] == msg["conversation_id"]
    hist = fake_ai.contexts[-1].history
    assert len(hist) == 1 and hist[0].question.startswith("Quel est") and hist[0].sql

    conv = client.get(f"/api/conversations/{msg['conversation_id']}", headers=analyst_h).json()
    assert [m["question"] for m in conv["messages"]] == [msg["question"], "et en 2023 ?"]

    audit = client.get("/api/admin/audit?limit=10", headers=admin_h).json()
    assert len(audit) == 2
    assert audit[0]["user_email"] == "analyste@querymind.ma"
    assert audit[0]["status"] == "ok" and audit[0]["tokens"] == 120 and audit[0]["latency_ms"] == 120


def test_history_is_capped_to_five_turns(client, analyst_h, fake_ai, demo_ds_id):
    first = ask(client, analyst_h, demo_ds_id, "q0")
    for i in range(1, 8):
        ask(client, analyst_h, demo_ds_id, f"q{i}", first["conversation_id"])
    hist = fake_ai.contexts[-1].history
    assert [t.question for t in hist] == ["q2", "q3", "q4", "q5", "q6"]


def test_engine_failure_is_persisted_as_error(client, metier_h, admin_h, demo_ds_id):
    msg = ask(client, metier_h, demo_ds_id, "boom please")
    assert msg["status"] == "error" and "engine exploded" in msg["error"]
    audit = client.get("/api/admin/audit", headers=admin_h).json()
    assert audit[0]["status"] == "error" and "engine exploded" in audit[0]["error"]


def test_metier_context_has_restrictive_policy(client, metier_h, fake_ai, demo_ds_id):
    ask(client, metier_h, demo_ds_id, "salaire des commerciaux")
    policy = fake_ai.contexts[-1].policy
    assert policy.hidden_columns == {"commerciaux": ["salaire_mensuel"]}
    assert policy.masked_columns


def test_ask_validation_errors(client, analyst_h, demo_ds_id):
    assert (
        client.post(
            "/api/chat/ask", json={"question": "x", "datasource_id": 9999}, headers=analyst_h
        ).status_code
        == 404
    )
    r = client.post(
        "/api/chat/ask",
        json={"question": "x", "datasource_id": demo_ds_id, "conversation_id": 9999},
        headers=analyst_h,
    )
    assert r.status_code == 404
    assert (
        client.post(
            "/api/chat/ask", json={"question": "", "datasource_id": demo_ds_id}, headers=analyst_h
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/chat/ask", json={"question": "   ", "datasource_id": demo_ds_id}, headers=analyst_h
        ).status_code
        == 422
    )


def _sse_events(text: str) -> list[dict]:
    return [json.loads(line[5:].strip()) for line in text.splitlines() if line.startswith("data:")]


def test_stream_emits_stages_then_result(client, analyst_h, demo_ds_id):
    with client.stream(
        "POST",
        "/api/chat/ask/stream",
        json={"question": "CA par ville", "datasource_id": demo_ds_id},
        headers=analyst_h,
    ) as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        body = "".join(r.iter_text())
    events = _sse_events(body)
    stages = [e["stage"] for e in events if e["type"] == "stage"]
    assert stages == ["routing", "schema", "sql", "guard", "execute", "analyze"]
    assert events[-1]["type"] == "result"
    message = events[-1]["message"]
    assert message["status"] == "ok" and message["id"] and message["conversation_id"]
    conv = client.get(f"/api/conversations/{message['conversation_id']}", headers=analyst_h).json()
    assert len(conv["messages"]) == 1


def test_stream_error_event(client, analyst_h, demo_ds_id):
    with client.stream(
        "POST",
        "/api/chat/ask/stream",
        json={"question": "boom", "datasource_id": demo_ds_id},
        headers=analyst_h,
    ) as r:
        body = "".join(r.iter_text())
    events = _sse_events(body)
    assert events[-1]["type"] == "error" and events[-1]["error"] == "engine exploded"


def test_stream_requires_auth_and_valid_datasource(client, analyst_h):
    assert client.post("/api/chat/ask/stream", json={"question": "x", "datasource_id": 1}).status_code == 401
    r = client.post("/api/chat/ask/stream", json={"question": "x", "datasource_id": 999}, headers=analyst_h)
    assert r.status_code == 404


def test_conversation_search_patch_delete(client, analyst_h, demo_ds_id):
    a = ask(client, analyst_h, demo_ds_id, "Ventes par canal")
    b = ask(client, analyst_h, demo_ds_id, "Stock par entrepôt")
    ask(client, analyst_h, demo_ds_id, "détail magasin", a["conversation_id"])
    found = client.get("/api/conversations", params={"q": "magasin"}, headers=analyst_h).json()
    assert [c["id"] for c in found] == [a["conversation_id"]]
    found = client.get("/api/conversations", params={"q": "stock"}, headers=analyst_h).json()
    assert [c["id"] for c in found] == [b["conversation_id"]]
    r = client.patch(
        f"/api/conversations/{b['conversation_id']}",
        json={"title": "Stocks", "favorite": True},
        headers=analyst_h,
    )
    assert r.status_code == 200 and r.json()["favorite"] is True and r.json()["title"] == "Stocks"
    assert client.delete(f"/api/conversations/{b['conversation_id']}", headers=analyst_h).status_code == 204
    assert client.get(f"/api/conversations/{b['conversation_id']}", headers=analyst_h).status_code == 404
    assert client.get(f"/api/messages/{b['id']}", headers=analyst_h).status_code == 404


def test_feedback_and_correction(client, analyst_h, metier_h, admin_h, fake_ai, demo_ds_id):
    msg = ask(client, analyst_h, demo_ds_id, "CA par ville")
    r = client.post(
        f"/api/messages/{msg['id']}/feedback", json={"rating": -1, "comment": "faux"}, headers=analyst_h
    )
    assert r.status_code == 200 and r.json()["feedback"] == -1
    assert (
        client.post(f"/api/messages/{msg['id']}/feedback", json={"rating": 3}, headers=analyst_h).status_code
        == 422
    )

    # metier cannot correct (role), even its own message
    own = ask(client, metier_h, demo_ds_id, "CA par ville")
    assert (
        client.post(
            f"/api/messages/{own['id']}/correct", json={"sql": "SELECT 1"}, headers=metier_h
        ).status_code
        == 403
    )

    bad = client.post(
        f"/api/messages/{msg['id']}/correct", json={"sql": "DROP TABLE ventes"}, headers=analyst_h
    )
    assert bad.status_code == 400

    sql = "SELECT nom AS ville, SUM(montant_ht) AS ca FROM ventes JOIN villes ON 1 GROUP BY 1"
    r = client.post(f"/api/messages/{msg['id']}/correct", json={"sql": sql}, headers=analyst_h)
    assert r.status_code == 200, r.text
    corrected = r.json()
    assert corrected["status"] == "ok" and corrected["id"] == msg["id"]
    assert corrected["row_count"] == 3 and corrected["corrected"] is True
    assert corrected["chart"]["type"] == "bar"  # columns still match the chart
    assert fake_ai.policies[-1].role == "analyst"

    db = get_sessionmaker()()
    try:
        ex = db.query(FewShotExample).filter(FewShotExample.question == "CA par ville").one()
        assert ex.source == "validated" and ex.sql == sql
    finally:
        db.close()
    # the validated pair is now offered as a few-shot example
    ask(client, analyst_h, demo_ds_id, "CA par ville et par mois")
    assert any(e.sql == sql for e in fake_ai.contexts[-1].examples)


def test_runtime_llm_settings_flow_into_context(client, admin_h, analyst_h, fake_ai, demo_ds_id):
    r = client.put(
        "/api/admin/settings",
        json={"llm_provider": "ollama", "llm_model": "qwen2.5-coder:7b"},
        headers=admin_h,
    )
    assert r.status_code == 200 and r.json()["llm_provider"] == "ollama"
    health = client.get("/api/health").json()
    assert health == health | {"llm_provider": "ollama", "llm_model": "qwen2.5-coder:7b", "demo_mode": False}
    ask(client, analyst_h, demo_ds_id, "CA")
    assert fake_ai.contexts[-1].llm.provider == "ollama"
    assert fake_ai.contexts[-1].llm.model == "qwen2.5-coder:7b"
    assert client.put("/api/admin/settings", json={"llm_provider": "gpt"}, headers=admin_h).status_code == 422
    r = client.put("/api/admin/settings", json={"llm_provider": "", "llm_model": ""}, headers=admin_h)
    assert r.status_code == 200 and r.json()["overrides"] == {}
    assert client.get("/api/health").json()["llm_provider"] == "demo"


def test_demo_datasource_registered(client):
    db = get_sessionmaker()()
    try:
        ds = db.query(DataSource).filter(DataSource.is_demo.is_(True)).one()
        assert ds.name == "Distribution Maroc (démo)" and ds.dialect == "sqlite"
        assert ds.url.startswith("sqlite:///") and ds.url.endswith("demo_distribution.sqlite")
    finally:
        db.close()
