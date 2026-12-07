from datetime import UTC, datetime, timedelta

import jwt

from app.config import get_settings
from tests.core.conftest import ask, login


def test_health_and_dev_accounts(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert {"llm_provider", "llm_model", "demo_mode"} <= body.keys()
    accounts = client.get("/api/auth/dev-accounts").json()
    assert {a["email"] for a in accounts} == {
        "admin@querymind.ma",
        "analyste@querymind.ma",
        "metier@querymind.ma",
    }
    assert all("password" not in a for a in accounts)


def test_dev_accounts_hidden_outside_dev(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "app_env", "prod")
    assert client.get("/api/auth/dev-accounts").status_code == 404


def test_login_and_me(client):
    r = client.post("/api/auth/login", json={"email": "ADMIN@querymind.ma", "password": "password"})
    assert r.status_code == 200
    data = r.json()
    assert data["token_type"] == "bearer"
    assert data["user"] == {
        "id": data["user"]["id"],
        "email": "admin@querymind.ma",
        "name": "Admin QueryMind",
        "role": "admin",
    }
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {data['access_token']}"})
    assert me.status_code == 200 and me.json()["role"] == "admin"


def test_login_failures_and_401(client):
    assert (
        client.post("/api/auth/login", json={"email": "admin@querymind.ma", "password": "nope"}).status_code
        == 401
    )
    assert (
        client.post("/api/auth/login", json={"email": "ghost@x.ma", "password": "password"}).status_code
        == 401
    )
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer garbage"}).status_code == 401
    expired = jwt.encode(
        {"sub": "1", "role": "admin", "exp": datetime.now(UTC) - timedelta(minutes=1)},
        get_settings().jwt_secret,
        algorithm="HS256",
    )
    r = client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired}"})
    assert r.status_code == 401 and r.json()["detail"] == "Token expired"
    for path in ("/api/datasources", "/api/conversations", "/api/dashboards", "/api/admin/stats"):
        assert client.get(path).status_code == 401, path


def test_metier_and_analyst_cannot_hit_admin_routes(client, metier_h, analyst_h, admin_h, demo_ds_id):
    admin_routes = [
        ("get", "/api/admin/audit"),
        ("get", "/api/admin/stats"),
        ("get", "/api/admin/settings"),
        ("get", "/api/admin/users"),
        ("get", "/api/admin/permissions"),
        ("post", "/api/datasources"),
        ("post", f"/api/datasources/{demo_ds_id}/test"),
        ("delete", f"/api/datasources/{demo_ds_id}"),
        ("post", f"/api/datasources/{demo_ds_id}/glossary"),
        ("put", f"/api/datasources/{demo_ds_id}/dictionary"),
        ("post", f"/api/datasources/{demo_ds_id}/dictionary/generate"),
    ]
    for headers in (metier_h, analyst_h):
        for method, path in admin_routes:
            r = getattr(client, method)(path, headers=headers)
            assert r.status_code == 403, (method, path, r.status_code)
    assert client.get("/api/admin/stats", headers=admin_h).status_code == 200


def test_metier_cannot_read_other_users_conversation(client, metier_h, analyst_h, demo_ds_id):
    msg = ask(client, analyst_h, demo_ds_id, "CA par ville en 2024")
    conv_id, msg_id = msg["conversation_id"], msg["id"]
    assert client.get(f"/api/conversations/{conv_id}", headers=metier_h).status_code == 404
    assert (
        client.patch(f"/api/conversations/{conv_id}", json={"favorite": True}, headers=metier_h).status_code
        == 404
    )
    assert client.delete(f"/api/conversations/{conv_id}", headers=metier_h).status_code == 404
    assert (
        client.post(f"/api/messages/{msg_id}/feedback", json={"rating": 1}, headers=metier_h).status_code
        == 404
    )
    assert client.get(f"/api/messages/{msg_id}/export?format=csv", headers=metier_h).status_code == 404
    r = client.post(
        "/api/chat/ask",
        json={"question": "et 2023 ?", "datasource_id": demo_ds_id, "conversation_id": conv_id},
        headers=metier_h,
    )
    assert r.status_code == 404
    assert client.get("/api/conversations", headers=metier_h).json() == []
    # owner still sees it
    assert client.get(f"/api/conversations/{conv_id}", headers=analyst_h).status_code == 200


def test_policy_for_roles(client):
    from app.db.models import DataSource, User
    from app.db.session import get_sessionmaker
    from app.services.security import policy_for

    db = get_sessionmaker()()
    try:
        ds = db.query(DataSource).filter(DataSource.is_demo.is_(True)).one()
        users = {u.role: u for u in db.query(User).all()}
        metier = policy_for(users["metier"], ds, db)
        assert metier.role == "metier"
        assert metier.hidden_columns == {"commerciaux": ["salaire_mensuel"]}
        assert "telephone" in metier.masked_columns["clients"]
        assert "salaire_mensuel" in metier.masked_columns["commerciaux"]
        analyst = policy_for(users["analyst"], ds, db)
        assert analyst.hidden_columns == {}
        assert "cin" in analyst.masked_columns["clients"]
        assert "salaire_mensuel" not in analyst.masked_columns.get("commerciaux", [])
        admin = policy_for(users["admin"], ds, db)
        assert admin.hidden_columns == {} and admin.masked_columns == {} and admin.allowed_tables is None
    finally:
        db.close()


def test_admin_can_edit_permissions(client, admin_h, metier_h, demo_ds_id):
    r = client.put(
        "/api/admin/permissions",
        json={
            "role": "metier",
            "datasource_id": demo_ds_id,
            "allowed_tables": ["ventes"],
            "hidden_columns": {},
            "masked_columns": {},
        },
        headers=admin_h,
    )
    assert r.status_code == 200
    schema = client.get(f"/api/datasources/{demo_ds_id}/schema", headers=metier_h).json()
    assert [t["name"] for t in schema["tables"]] == ["ventes"]
    perms = client.get("/api/admin/permissions", headers=admin_h).json()
    assert len(perms) == 4  # 3 defaults + 1 override


def test_login_token_still_usable_after_relogin(client):
    h1 = login(client, "metier@querymind.ma")
    h2 = login(client, "metier@querymind.ma")
    assert client.get("/api/auth/me", headers=h1).status_code == 200
    assert client.get("/api/auth/me", headers=h2).status_code == 200
