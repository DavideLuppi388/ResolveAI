from sqlalchemy import text

from backend.database.postgresql.session import async_session_factory


async def make_superadmin(client, email="root@example.com"):
    from tests.conftest import register_and_login

    await register_and_login(client, email)
    async with async_session_factory() as s:
        await s.execute(text("UPDATE users SET is_superadmin = true WHERE email = :e"), {"e": email})
        await s.commit()
    # il token e' legato all'id utente: dopo l'UPDATE vale gia' come superadmin
    r = await client.post("/auth/login", data={"username": email, "password": "password123"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def create_company(client, admin, slug="novahome", name="NovaHome", language="en"):
    r = await client.post("/companies", json={"slug": slug, "name": name, "language": language}, headers=admin)
    assert r.status_code == 201, r.text
    return r.json()


async def test_only_superadmin_creates_companies(client, make_user):
    normal = await make_user("normal@example.com")
    r = await client.post("/companies", json={"slug": "acme", "name": "Acme"}, headers=normal)
    assert r.status_code == 403
    assert (await client.post("/companies", json={"slug": "acme", "name": "Acme"})).status_code == 401


async def test_create_and_list_companies(client, make_user):
    admin = await make_superadmin(client)
    nova = await create_company(client, admin)
    assert nova["language"] == "en" and nova["my_role"] == "admin"   # il creatore e' admin

    normal = await make_user("normal@example.com")
    listed = (await client.get("/companies", headers=normal)).json()
    assert [c["slug"] for c in listed] == ["novahome"]
    assert listed[0]["my_role"] is None   # utente finale: nessun ruolo


async def test_company_validation_and_duplicate_slug(client):
    admin = await make_superadmin(client)
    await create_company(client, admin)
    dup = await client.post("/companies", json={"slug": "novahome", "name": "Other"}, headers=admin)
    bad_slug = await client.post("/companies", json={"slug": "Bad Slug!", "name": "x"}, headers=admin)
    bad_lang = await client.post("/companies", json={"slug": "xx", "name": "x", "language": "fr"}, headers=admin)
    assert dup.status_code == 409 and bad_slug.status_code == 422 and bad_lang.status_code == 422


async def test_members_management_and_permissions(client, make_user):
    admin = await make_superadmin(client)
    company = await create_company(client, admin)
    cid = company["id"]
    editor = await make_user("editor@example.com")
    outsider = await make_user("outsider@example.com")

    # aggiungere un membro: serve admin dell'azienda
    r = await client.post(f"/companies/{cid}/members", json={"email": "editor@example.com", "role": "editor"}, headers=admin)
    assert r.status_code == 201 and r.json()["role"] == "editor"
    assert (await client.post(f"/companies/{cid}/members", json={"email": "editor@example.com"}, headers=admin)).status_code == 409
    assert (await client.post(f"/companies/{cid}/members", json={"email": "ghost@example.com"}, headers=admin)).status_code == 404

    # un editor NON gestisce i membri; un esterno nemmeno
    for headers in (editor, outsider):
        assert (await client.get(f"/companies/{cid}/members", headers=headers)).status_code == 403
        assert (
            await client.post(f"/companies/{cid}/members", json={"email": "outsider@example.com"}, headers=headers)
        ).status_code == 403

    members = (await client.get(f"/companies/{cid}/members", headers=admin)).json()
    assert {m["email"]: m["role"] for m in members} == {"root@example.com": "admin", "editor@example.com": "editor"}

    # l'editor ora si vede il ruolo nell'elenco aziende
    assert (await client.get("/companies", headers=editor)).json()[0]["my_role"] == "editor"


async def test_cannot_remove_last_admin(client, make_user):
    admin = await make_superadmin(client)
    cid = (await create_company(client, admin))["id"]
    me = (await client.get("/auth/me", headers=admin)).json()
    r = await client.delete(f"/companies/{cid}/members/{me['id']}", headers=admin)
    assert r.status_code == 400

    editor_headers = await make_user("e@example.com")
    await client.post(f"/companies/{cid}/members", json={"email": "e@example.com", "role": "editor"}, headers=admin)
    editor_id = (await client.get("/auth/me", headers=editor_headers)).json()["id"]
    assert (await client.delete(f"/companies/{cid}/members/{editor_id}", headers=admin)).status_code == 204
    assert (await client.delete(f"/companies/{cid}/members/{editor_id}", headers=admin)).status_code == 404


async def test_unknown_company_is_404(client):
    admin = await make_superadmin(client)
    r = await client.get("/companies/00000000-0000-0000-0000-000000000000/members", headers=admin)
    assert r.status_code == 404
