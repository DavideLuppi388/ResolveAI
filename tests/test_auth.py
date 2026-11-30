import asyncio
import uuid
from datetime import UTC, datetime, timedelta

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
    now = datetime.now(UTC)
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


async def test_blank_name_and_blank_password_are_refused(client):
    blank_name = await client.post("/auth/register", json={"email": "a@example.com", "password": "password123", "name": "   "})
    blank_pw = await client.post("/auth/register", json={"email": "a@example.com", "password": "        ", "name": "A"})
    assert blank_name.status_code == 422 and blank_pw.status_code == 422


async def test_name_is_trimmed_but_password_is_not(client):
    body = {"email": "a@example.com", "password": " pass word 1 ", "name": "  Anna  "}
    assert (await client.post("/auth/register", json=body)).json()["name"] == "Anna"
    ok = await client.post("/auth/login", data={"username": "a@example.com", "password": " pass word 1 "})
    trimmed = await client.post("/auth/login", data={"username": "a@example.com", "password": "pass word 1"})
    assert ok.status_code == 200 and trimmed.status_code == 401


async def test_parallel_registrations_with_the_same_email(client):
    body = {"email": "race@example.com", "password": "password123", "name": "Race"}
    codes = [r.status_code for r in await asyncio.gather(*[client.post("/auth/register", json=body) for _ in range(6)])]
    assert sorted(codes) == [201, 409, 409, 409, 409, 409], codes


# --------------------------------------------------------------------------- limiti anti-abuso
async def test_login_is_throttled_after_too_many_failures(client, monkeypatch):
    await register_and_login(client, "victim@example.com")
    monkeypatch.setattr(settings, "login_max_failures", 3)

    async def attempt(password, email="victim@example.com"):
        return (await client.post("/auth/login", data={"username": email, "password": password})).status_code

    assert [await attempt("wrong-pass-1") for _ in range(3)] == [401, 401, 401]
    assert await attempt("wrong-pass-1") == 429
    assert await attempt("password123") == 429                      # anche con la password giusta
    assert await attempt("password123", "VICTIM@example.com") == 429
    assert await attempt("whatever-123", "other@example.com") == 401  # le altre email non sono bloccate


async def test_successful_login_resets_the_failure_count(client, monkeypatch):
    await register_and_login(client, "user@example.com")
    monkeypatch.setattr(settings, "login_max_failures", 3)
    for _ in range(2):
        for _ in range(2):
            r = await client.post("/auth/login", data={"username": "user@example.com", "password": "wrong-pass-1"})
            assert r.status_code == 401
        r = await client.post("/auth/login", data={"username": "user@example.com", "password": "password123"})
        assert r.status_code == 200


async def test_many_emails_from_one_address_are_throttled(client, monkeypatch):
    monkeypatch.setattr(settings, "login_max_failures", 1)   # tetto per indirizzo: 5
    codes = []
    for n in range(7):
        r = await client.post("/auth/login", data={"username": f"u{n}@example.com", "password": "wrong-pass-1"})
        codes.append(r.status_code)
    assert codes == [401] * 5 + [429] * 2


async def test_registrations_are_throttled_per_address(client, monkeypatch):
    monkeypatch.setattr(settings, "register_per_hour", 2)
    codes = []
    for n in range(3):
        body = {"email": f"r{n}@example.com", "password": "password123", "name": "R"}
        codes.append((await client.post("/auth/register", json=body)).status_code)
    assert codes == [201, 201, 429]


async def test_limits_do_not_apply_when_redis_is_down(client, state, monkeypatch):
    state.redis.down = True
    monkeypatch.setattr(settings, "register_per_hour", 1)
    monkeypatch.setattr(settings, "login_max_failures", 1)
    for n in range(3):
        await register_and_login(client, f"r{n}@example.com")
