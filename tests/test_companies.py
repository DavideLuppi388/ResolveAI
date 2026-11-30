import asyncio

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


async def test_creating_a_company_requires_login(client):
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


# --------------------------------------------------------------------------- approvazione
async def test_user_company_is_pending_until_approved(client, make_user):
    root = await make_superadmin(client)
    owner = await make_user("owner@example.com")
    other = await make_user("other@example.com")

    created = await client.post("/companies", json={"slug": "acme", "name": "Acme", "language": "it"}, headers=owner)
    assert created.status_code == 201
    acme = created.json()
    assert acme["is_active"] is False and acme["my_role"] == "admin"

    # in attesa: non e' nella tendina della chat, ma il proprietario la vede tra le sue
    assert (await client.get("/companies", headers=other)).json() == []
    mine = (await client.get("/companies/mine", headers=owner)).json()
    assert [(c["slug"], c["is_active"], c["my_role"]) for c in mine] == [("acme", False, "admin")]
    assert (await client.get("/companies/mine", headers=other)).json() == []

    # non accetta chat ne' documenti
    assert (await client.post(f"/companies/{acme['id']}/chat", json={"message": "hi"}, headers=other)).status_code == 404
    up = await client.post(
        f"/companies/{acme['id']}/documents", files={"file": ("a.txt", b"hello", "text/plain")},
        data={"name": "A", "date": "2024-01-01"}, headers=owner,
    )
    assert up.status_code == 403 and "not approved" in up.json()["detail"]

    # il superadmin la vede tra le pending e la approva
    pending = (await client.get("/admin/companies/pending", headers=root)).json()
    assert [(c["slug"], c["admins"]) for c in pending] == [("acme", ["owner@example.com"])]
    approved = await client.post(f"/admin/companies/{acme['id']}/approve", headers=root)
    assert approved.status_code == 200 and approved.json()["is_active"] is True

    assert [c["slug"] for c in (await client.get("/companies", headers=other)).json()] == ["acme"]
    assert (await client.get("/admin/companies/pending", headers=root)).json() == []


async def test_superadmin_creates_active_companies(client):
    root = await make_superadmin(client)
    assert (await create_company(client, root))["is_active"] is True


async def test_pending_limit_per_user(client, make_user):
    owner = await make_user("owner@example.com")
    for i in range(3):
        assert (await client.post("/companies", json={"slug": f"co-{i}", "name": f"Co {i}"}, headers=owner)).status_code == 201
    over = await client.post("/companies", json={"slug": "co-3", "name": "Co 3"}, headers=owner)
    assert over.status_code == 409

    # un altro utente non e' toccato dal limite
    other = await make_user("other@example.com")
    assert (await client.post("/companies", json={"slug": "co-x", "name": "X"}, headers=other)).status_code == 201


async def test_duplicate_slug_across_pending_and_active(client, make_user):
    root = await make_superadmin(client)
    await create_company(client, root, slug="taken")
    owner = await make_user("owner@example.com")
    assert (await client.post("/companies", json={"slug": "taken", "name": "Again"}, headers=owner)).status_code == 409


async def test_reject_deletes_a_pending_company(client, make_user):
    root = await make_superadmin(client)
    owner = await make_user("owner@example.com")
    pending = (await client.post("/companies", json={"name": "Acme"}, headers=owner)).json()

    assert (await client.delete(f"/admin/companies/{pending['id']}", headers=root)).status_code == 204
    assert (await client.get("/companies/mine", headers=owner)).json() == []
    assert (await client.delete(f"/admin/companies/{pending['id']}", headers=root)).status_code == 404


async def test_admin_endpoints_are_superadmin_only(client, make_user):
    root = await make_superadmin(client)
    owner = await make_user("owner@example.com")
    pending = (await client.post("/companies", json={"slug": "acme", "name": "Acme"}, headers=owner)).json()
    for method, url in (
        ("GET", "/admin/companies/pending"),
        ("GET", "/admin/companies"),
        ("POST", f"/admin/companies/{pending['id']}/approve"),
        ("DELETE", f"/admin/companies/{pending['id']}"),
    ):
        assert (await client.request(method, url, headers=owner)).status_code == 403   # nemmeno il proprietario
        assert (await client.request(method, url)).status_code == 401
    assert (await client.get("/admin/companies/pending", headers=root)).status_code == 200


async def test_blank_company_name_is_refused_and_name_trimmed(client, make_user):
    owner = await make_user("owner@example.com")
    assert (await client.post("/companies", json={"name": "     "}, headers=owner)).status_code == 422
    assert (await client.post("/companies", json={"name": "  Acme  "}, headers=owner)).json()["name"] == "Acme"


async def test_parallel_creations_get_distinct_ids(client):
    root = await make_superadmin(client)
    responses = await asyncio.gather(
        *[client.post("/companies", json={"name": "Race Co"}, headers=root) for _ in range(6)]
    )
    assert [r.status_code for r in responses] == [201] * 6
    assert len({r.json()["slug"] for r in responses}) == 6


async def test_pending_limit_holds_under_parallel_requests(client, make_user):
    owner = await make_user("owner@example.com")
    responses = await asyncio.gather(
        *[client.post("/companies", json={"name": f"Co {n}"}, headers=owner) for n in range(8)]
    )
    codes = [r.status_code for r in responses]
    assert sorted(codes) == [201] * 3 + [409] * 5, codes
    assert len((await client.get("/companies/mine", headers=owner)).json()) == 3


async def test_parallel_member_additions(client, make_user):
    root = await make_superadmin(client)
    company = await create_company(client, root)
    await make_user("staff@example.com")
    url = f"/companies/{company['id']}/members"
    responses = await asyncio.gather(
        *[client.post(url, json={"email": "staff@example.com"}, headers=root) for _ in range(5)]
    )
    codes = [r.status_code for r in responses]
    assert sorted(codes) == [201, 409, 409, 409, 409], codes
