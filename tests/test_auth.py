import uuid
from datetime import datetime, timedelta, timezone

import jwt

from backend.app.core.config import settings
from backend.app.core.security import decode_access_token, hash_password, verify_password
from tests.conftest import register_and_login


async def test_password_hash_roundtrip():
    h = hash_password("password123")
    assert h != "password123" and h.startswith("$argon2")
    assert verify_password("password123", h)
    assert not verify_password("wrong-password", h)
    assert not verify_password("anything", None)   # utente inesistente


async def test_register_and_login_flow(client):
    headers, login = await register_and_login(client, "Mario@Example.com", name="Mario")
    assert login.json()["token_type"] == "bearer" and login.json()["expires_in"] > 0

    me = await client.get("/auth/me", headers=headers)
    assert me.status_code == 200
    body = me.json()
    assert body["email"] == "mario@example.com" and body["is_superadmin"] is False
    assert "password" not in body and "password_hash" not in body


async def test_register_rejects_duplicate_email_case_insensitive(client):
    await register_and_login(client, "a@example.com")
    r = await client.post("/auth/register", json={"email": "A@EXAMPLE.COM", "password": "password123", "name": "x"})
    assert r.status_code == 409


async def test_register_validation(client):
    bad_pw = await client.post("/auth/register", json={"email": "a@example.com", "password": "short", "name": "x"})
    bad_email = await client.post("/auth/register", json={"email": "not-an-email", "password": "password123", "name": "x"})
    assert bad_pw.status_code == 422 and bad_email.status_code == 422


async def test_login_errors_are_identical(client):
    await register_and_login(client, "a@example.com")
    wrong_pw = await client.post("/auth/login", data={"username": "a@example.com", "password": "nope-nope"})
    unknown = await client.post("/auth/login", data={"username": "ghost@example.com", "password": "nope-nope"})
    assert wrong_pw.status_code == unknown.status_code == 401
    assert wrong_pw.json() == unknown.json()   # non rivela se l'email esiste


async def test_protected_endpoint_needs_valid_token(client):
    assert (await client.get("/auth/me")).status_code == 401
    assert (await client.get("/auth/me", headers={"Authorization": "Bearer garbage"})).status_code == 401


async def test_token_signed_with_other_secret_or_expired_is_rejected(client):
    uid = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    forged = jwt.encode({"sub": uid, "exp": now + timedelta(hours=1)}, "x" * 40, algorithm="HS256")
    expired = jwt.encode(
        {"sub": uid, "exp": now - timedelta(minutes=1)}, settings.jwt_secret, algorithm=settings.jwt_algorithm
    )
    assert decode_access_token(forged) is None and decode_access_token(expired) is None
    for token in (forged, expired):
        assert (await client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})).status_code == 401


async def test_token_of_deleted_user_is_rejected(client):
    from sqlalchemy import text

    from backend.database.postgresql.session import async_session_factory

    headers, _ = await register_and_login(client, "gone@example.com")
    async with async_session_factory() as s:
        await s.execute(text("DELETE FROM users"))
        await s.commit()
    assert (await client.get("/auth/me", headers=headers)).status_code == 401
