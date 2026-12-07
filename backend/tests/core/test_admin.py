import sqlite3
from pathlib import Path

from app.services.stats import percentile
from tests.core.conftest import ask, login


def test_percentile():
    assert percentile([], 90) == 0
    assert percentile([5], 90) == 5
    assert percentile(list(range(1, 11)), 90) == 9
    assert percentile(list(range(1, 11)), 50) == 5


def test_stats(client, admin_h, analyst_h, demo_ds_id):
    empty = client.get("/api/admin/stats", headers=admin_h).json()
    assert empty["questions_total"] == 0 and empty["success_rate"] == 0.0 and len(empty["by_day"]) == 30
    m1 = ask(client, analyst_h, demo_ds_id, "CA par ville")
    ask(client, analyst_h, demo_ds_id, "boom")
    ask(client, analyst_h, demo_ds_id, "CA par mois")
    client.post(f"/api/messages/{m1['id']}/feedback", json={"rating": 1}, headers=analyst_h)
    s = client.get("/api/admin/stats", headers=admin_h).json()
    assert s["questions_total"] == 3
    assert abs(s["success_rate"] - 2 / 3) < 0.001
    assert s["tokens_total"] == 240
    assert s["p90_latency_ms"] >= s["avg_latency_ms"] >= 0
    assert s["feedback_up"] == 1 and s["feedback_down"] == 0
    assert s["by_day"][-1]["count"] == 3
    keys = {
        "questions_total",
        "success_rate",
        "avg_latency_ms",
        "p90_latency_ms",
        "tokens_total",
        "by_day",
        "feedback_up",
        "feedback_down",
    }
    assert keys <= s.keys()


def test_audit_pagination(client, admin_h, analyst_h, demo_ds_id):
    for i in range(5):
        ask(client, analyst_h, demo_ds_id, f"question {i}")
    page = client.get("/api/admin/audit?limit=2&offset=1", headers=admin_h).json()
    assert [a["question"] for a in page] == ["question 3", "question 2"]
    assert {"id", "at", "user_email", "question", "sql", "status", "latency_ms", "tokens", "error"} <= page[
        0
    ].keys()
    assert client.get("/api/admin/audit?limit=0", headers=admin_h).status_code == 422


def test_users_crud(client, admin_h):
    r = client.post(
        "/api/admin/users",
        json={"email": "New@Querymind.ma", "name": "Nouveau", "role": "metier", "password": "secret123"},
        headers=admin_h,
    )
    assert r.status_code == 201
    uid = r.json()["id"]
    assert r.json()["email"] == "new@querymind.ma"
    dup = client.post(
        "/api/admin/users",
        json={"email": "new@querymind.ma", "name": "x", "role": "metier", "password": "secret123"},
        headers=admin_h,
    )
    assert dup.status_code == 409
    assert (
        client.post(
            "/api/admin/users",
            json={"email": "a@b.ma", "name": "x", "role": "boss", "password": "secret123"},
            headers=admin_h,
        ).status_code
        == 422
    )
    h = login(client, "new@querymind.ma", "secret123")
    assert client.get("/api/auth/me", headers=h).json()["role"] == "metier"

    r = client.patch(
        f"/api/admin/users/{uid}", json={"role": "analyst", "password": "another123"}, headers=admin_h
    )
    assert r.status_code == 200 and r.json()["role"] == "analyst"
    login(client, "new@querymind.ma", "another123")
    assert client.patch("/api/admin/users/9999", json={"name": "x"}, headers=admin_h).status_code == 404

    users = client.get("/api/admin/users", headers=admin_h).json()
    assert len(users) == 4 and all("password_hash" not in u for u in users)
    admin_id = next(u["id"] for u in users if u["email"] == "admin@querymind.ma")
    assert client.delete(f"/api/admin/users/{admin_id}", headers=admin_h).status_code == 400
    assert (
        client.patch(f"/api/admin/users/{admin_id}", json={"role": "metier"}, headers=admin_h).status_code
        == 400
    )

    assert client.delete(f"/api/admin/users/{uid}", headers=admin_h).status_code == 204
    assert client.get("/api/auth/me", headers=h).status_code == 401  # deleted user's token is dead
    assert client.delete(f"/api/admin/users/{uid}", headers=admin_h).status_code == 404


def test_settings_get_put(client, admin_h):
    s = client.get("/api/admin/settings", headers=admin_h).json()
    assert {"llm_provider", "llm_model", "llm_fast_model"} <= s.keys()
    r = client.put(
        "/api/admin/settings",
        json={"llm_provider": "anthropic", "llm_fast_model": "claude-haiku-4-5"},
        headers=admin_h,
    )
    body = r.json()
    assert body["llm_provider"] == "anthropic" and body["llm_model"] == "claude-opus-5-5"
    assert body["llm_fast_model"] == "claude-haiku-4-5"
    assert client.get("/api/health").json()["demo_mode"] is False
    client.put("/api/admin/settings", json={"llm_provider": "demo"}, headers=admin_h)
    assert client.get("/api/health").json()["demo_mode"] is True


def test_datasources_crud_and_masking(client, admin_h, metier_h, demo_ds_id):
    listed = client.get("/api/datasources", headers=metier_h).json()
    assert [d["id"] for d in listed] == [demo_ds_id]
    r = client.post(
        "/api/datasources",
        json={"name": "ERP", "dialect": "postgresql", "url": "postgresql+psycopg://bi:S3cret!@db:5432/erp"},
        headers=admin_h,
    )
    assert r.status_code == 201
    ds = r.json()
    assert "S3cret" not in ds["url"] and "***" in ds["url"]
    assert all("S3cret" not in d["url"] for d in client.get("/api/datasources", headers=admin_h).json())
    bad = client.post(
        "/api/datasources",
        json={"name": "x", "dialect": "mysql", "url": "postgresql://a@b/c"},
        headers=admin_h,
    )
    assert bad.status_code == 422
    assert (
        client.post(
            "/api/datasources", json={"name": "x", "dialect": "oracle", "url": "oracle://a"}, headers=admin_h
        ).status_code
        == 422
    )

    t = client.post(f"/api/datasources/{ds['id']}/test", headers=admin_h).json()
    assert t == {"ok": True, "message": "Connexion OK (postgresql)"}
    assert client.post("/api/datasources/999/test", headers=admin_h).status_code == 404
    assert client.delete(f"/api/datasources/{ds['id']}", headers=admin_h).status_code == 204
    assert client.delete(f"/api/datasources/{ds['id']}", headers=admin_h).status_code == 404
    assert client.delete(f"/api/datasources/{demo_ds_id}", headers=admin_h).status_code == 400


def test_schema_filtered_by_role(client, admin_h, metier_h, analyst_h, demo_ds_id):
    def cols(h):
        schema = client.get(f"/api/datasources/{demo_ds_id}/schema", headers=h).json()
        table = next(t for t in schema["tables"] if t["name"] == "commerciaux")
        return {c["name"]: c for c in table["columns"]}, schema

    metier_cols, schema = cols(metier_h)
    assert "salaire_mensuel" not in metier_cols
    assert metier_cols["telephone"]["masked"] is True and metier_cols["telephone"]["sample_values"] == []
    assert "dictionary" in schema and schema["dialect"] == "sqlite"
    analyst_cols, _ = cols(analyst_h)
    assert "salaire_mensuel" in analyst_cols and analyst_cols["telephone"].get("masked") is True
    admin_cols, _ = cols(admin_h)
    assert admin_cols["telephone"]["sample_values"] == ["0612345678"]
    assert client.get("/api/datasources/999/schema", headers=admin_h).status_code == 404


def test_dictionary_and_glossary(client, admin_h, metier_h, demo_ds_id):
    gen = client.post(f"/api/datasources/{demo_ds_id}/dictionary/generate", headers=admin_h)
    assert gen.status_code == 200
    assert gen.json()["ventes"]["validated"] is False
    put = client.put(
        f"/api/datasources/{demo_ds_id}/dictionary",
        json={
            "ventes": {"description": "Ventes (entêtes)", "columns": {"canal": "Canal"}},
            "commerciaux": {
                "description": "Force de vente",
                "columns": {"salaire_mensuel": "Salaire", "nom": "Nom"},
            },
        },
        headers=admin_h,
    )
    assert put.status_code == 200
    assert put.json()["ventes"] == {
        "description": "Ventes (entêtes)",
        "columns": {"canal": "Canal"},
        "validated": True,
    }
    # metier does not see hidden column docs
    schema = client.get(f"/api/datasources/{demo_ds_id}/schema", headers=metier_h).json()
    assert "salaire_mensuel" not in schema["dictionary"]["commerciaux"]["columns"]

    r = client.post(
        f"/api/datasources/{demo_ds_id}/glossary",
        json={"term": "panier moyen", "definition": "AVG(montant_ht)", "sql_hint": "statut <> 'annulee'"},
        headers=admin_h,
    )
    assert r.status_code == 201
    term_id = r.json()["id"]
    terms = client.get(f"/api/datasources/{demo_ds_id}/glossary", headers=metier_h).json()
    assert any(t["term"] == "panier moyen" for t in terms)
    assert (
        client.delete(f"/api/datasources/{demo_ds_id}/glossary/{term_id}", headers=metier_h).status_code
        == 403
    )
    assert (
        client.delete(f"/api/datasources/{demo_ds_id}/glossary/{term_id}", headers=admin_h).status_code == 204
    )
    assert (
        client.delete(f"/api/datasources/{demo_ds_id}/glossary/{term_id}", headers=admin_h).status_code == 404
    )


def test_upload_csv_and_xlsx(client, admin_h, metier_h, tmp_path):
    csv_bytes = "Ville;Chiffre d'affaires;Année\nCasablanca;1200,5;2024\nRabat;800;2024\n".encode()
    r = client.post(
        "/api/datasources/upload",
        files={"file": ("ventes été.csv", csv_bytes, "text/csv")},
        data={"name": "Import ventes"},
        headers=admin_h,
    )
    assert r.status_code == 201, r.text
    ds = r.json()
    assert ds["dialect"] == "sqlite" and ds["name"] == "Import ventes"
    assert ds["tables"][0]["name"] == "ventes_ete"
    assert ds["tables"][0]["columns"] == ["ville", "chiffre_d_affaires", "annee"]
    path = Path(ds["url"].removeprefix("sqlite:///"))
    assert path.parent == tmp_path / "uploads"
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM ventes_ete").fetchone()[0] == 2

    import pandas as pd

    buf = tmp_path / "f.xlsx"
    with pd.ExcelWriter(buf) as xw:
        pd.DataFrame({"Produit": ["A", "B"], "Prix": [1, 2]}).to_excel(xw, sheet_name="Produits", index=False)
        pd.DataFrame({"Client": ["X"]}).to_excel(xw, sheet_name="Clients", index=False)
    r = client.post(
        "/api/datasources/upload",
        files={"file": ("cat.xlsx", buf.read_bytes(), "application/octet-stream")},
        headers=admin_h,
    )
    assert r.status_code == 201
    assert sorted(t["name"] for t in r.json()["tables"]) == ["clients", "produits"]

    bad = client.post(
        "/api/datasources/upload", files={"file": ("x.txt", b"hello", "text/plain")}, headers=admin_h
    )
    assert bad.status_code == 422
    assert (
        client.post(
            "/api/datasources/upload", files={"file": ("x.csv", b"a,b\n", "text/csv")}, headers=metier_h
        ).status_code
        == 403
    )
