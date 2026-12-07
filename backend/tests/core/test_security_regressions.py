"""Regression tests for review findings: JWT secret / seeded passwords outside dev, unvalidated
dictionary drafts reaching the AI, stale narrative after an analyst SQL correction."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.config import DEFAULT_JWT_SECRET, InsecureConfigError, Settings, secure_settings
from app.db.models import DictionaryEntry, User
from app.db.session import get_sessionmaker

from .conftest import ask


# ---------------------------------------------------------------- JWT secret
@pytest.mark.parametrize("secret", [DEFAULT_JWT_SECRET, "", "short-secret"])
def test_non_dev_refuses_default_or_short_jwt_secret(secret: str) -> None:
    with pytest.raises(InsecureConfigError):
        secure_settings(Settings(app_env="prod", jwt_secret=secret))


def test_non_dev_accepts_strong_secret() -> None:
    s = secure_settings(Settings(app_env="prod", jwt_secret="k" * 40))
    assert s.jwt_secret == "k" * 40


def test_dev_never_uses_the_hardcoded_secret(tmp_path, monkeypatch) -> None:
    from app import config

    monkeypatch.setattr(config, "DEV_SECRET_FILE", tmp_path / ".jwt_secret")
    a = secure_settings(Settings(app_env="dev", jwt_secret=DEFAULT_JWT_SECRET))
    assert a.jwt_secret != DEFAULT_JWT_SECRET and len(a.jwt_secret.encode()) >= 32
    b = secure_settings(Settings(app_env="dev", jwt_secret=DEFAULT_JWT_SECRET))
    assert b.jwt_secret == a.jwt_secret  # persisted per install, stable across restarts


def test_forged_token_with_default_secret_is_rejected(client) -> None:
    from datetime import UTC, datetime, timedelta

    import jwt

    forged = jwt.encode(
        {"sub": "1", "role": "admin", "exp": datetime.now(UTC) + timedelta(hours=1)},
        DEFAULT_JWT_SECRET,
        algorithm="HS256",
    )
    r = client.get("/api/admin/users", headers={"Authorization": f"Bearer {forged}"})
    assert r.status_code == 401


# ---------------------------------------------------------------- seeded accounts
def test_well_known_password_accounts_only_seeded_in_dev(tmp_path, monkeypatch) -> None:
    from app.auth import security
    from app.config import get_settings
    from app.db.session import init_db
    from app.services.seed import seed_users

    monkeypatch.setattr(security, "BCRYPT_ROUNDS", 4)
    monkeypatch.setattr(get_settings(), "app_env", "prod")
    monkeypatch.setattr(get_settings(), "admin_password", "")
    init_db(f"sqlite:///{(tmp_path / 'prod.sqlite').as_posix()}")
    db = get_sessionmaker()()
    try:
        seed_users(db)
        assert db.scalars(select(User)).all() == []
        monkeypatch.setattr(get_settings(), "admin_password", "a-strong-admin-password")
        seed_users(db)
        users = db.scalars(select(User)).all()
        assert [(u.email, u.role) for u in users] == [("admin@querymind.ma", "admin")]
        assert not security.verify_password("password", users[0].password_hash)
        assert security.verify_password("a-strong-admin-password", users[0].password_hash)
    finally:
        db.close()


# ---------------------------------------------------------------- dictionary drafts
def test_generated_dictionary_is_a_draft_not_used_by_the_ai(client, admin_h, analyst_h, fake_ai, demo_ds_id):
    db = get_sessionmaker()()
    try:
        before = {
            e.table_name: (e.description, e.validated)
            for e in db.scalars(select(DictionaryEntry).where(DictionaryEntry.datasource_id == demo_ds_id))
        }
    finally:
        db.close()
    gen = client.post(f"/api/datasources/{demo_ds_id}/dictionary/generate", headers=admin_h)
    assert gen.status_code == 200
    assert gen.json()["ventes"] == {"description": "Table ventes", "columns": {"id": "identifiant"},
                                    "validated": False}
    db = get_sessionmaker()()
    try:
        after = {
            e.table_name: (e.description, e.validated)
            for e in db.scalars(select(DictionaryEntry).where(DictionaryEntry.datasource_id == demo_ds_id))
        }
        assert after == before  # nothing persisted, validated entries untouched
        # even a stale unvalidated row is never fed to the AI
        db.add(DictionaryEntry(datasource_id=demo_ds_id, table_name="zz_draft", description="draft",
                               columns={}, validated=False))
        db.commit()
    finally:
        db.close()
    ask(client, analyst_h, demo_ds_id, "CA par ville")
    ctx_dict = fake_ai.contexts[-1].dictionary
    assert "zz_draft" not in ctx_dict
    assert all(doc.validated for doc in ctx_dict.values())
    assert "Table ventes" not in {doc.description for doc in ctx_dict.values()}


# ---------------------------------------------------------------- correction narrative
def test_correction_recomputes_explanation_summary_and_followups(client, analyst_h, fake_ai, demo_ds_id):
    msg = ask(client, analyst_h, demo_ds_id, "CA par ville")
    assert msg["summary"] == "Casablanca est en tête."
    r = client.post(
        f"/api/messages/{msg['id']}/correct",
        json={"sql": "SELECT nom AS ville, SUM(montant_ht) AS ca FROM ventes GROUP BY 1"},
        headers=analyst_h,
    )
    assert r.status_code == 200, r.text
    c = r.json()
    assert c["summary"] and c["summary"] != "Casablanca est en tête."
    assert c["sql_explanation"] != "J'ai additionné le montant des ventes par ville."
    assert c["follow_ups"] != ["Et par mois ?", "Et par canal ?", "Top produits ?"]
    assert c["chart"]["type"] in ("bar", "pie", "table")
