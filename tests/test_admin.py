from pathlib import Path

from backend.app.core.slug import slugify
from tests.test_companies import create_company, make_superadmin
from tests.test_documents import upload


async def add_staff(client, admin, company_id, email="editor@example.com", role="editor"):
    from tests.conftest import register_and_login

    headers, _ = await register_and_login(client, email)
    r = await client.post(f"/companies/{company_id}/members", json={"email": email, "role": role}, headers=admin)
    assert r.status_code == 201
    return headers


# --------------------------------------------------------------------------- slug automatico
def test_slugify():
    assert slugify("Chicago Dutch Lions!") == "chicago-dutch-lions"
    assert slugify("Caffè  Società") == "caffe-societa"
    assert slugify("  --Acme--  ") == "acme"
    assert slugify("!!!") == "company" and slugify("日本") == "company"
    assert len(slugify("a" * 200)) <= 64


async def test_company_id_is_generated_and_unique(client, make_user):
    one = await make_user("one@example.com")
    two = await make_user("two@example.com")
    a = (await client.post("/companies", json={"name": "Acme Corp"}, headers=one)).json()
    b = (await client.post("/companies", json={"name": "Acme Corp"}, headers=two)).json()
    c = (await client.post("/companies", json={"name": "Acme  corp!"}, headers=two)).json()
    assert (a["slug"], b["slug"], c["slug"]) == ("acme-corp", "acme-corp-2", "acme-corp-3")


async def test_explicit_slug_is_still_accepted_and_checked(client, make_user):
    owner = await make_user("owner@example.com")
    ok = await client.post("/companies", json={"name": "X", "slug": "custom-id"}, headers=owner)
    dup = await client.post("/companies", json={"name": "Y", "slug": "custom-id"}, headers=owner)
    assert ok.json()["slug"] == "custom-id" and dup.status_code == 409


# --------------------------------------------------------------------------- statistiche
async def test_stats_per_company(client, make_user, ingest, rag):
    root = await make_superadmin(client)
    nova = await create_company(client, root, slug="nova", name="Nova")
    empty = await create_company(client, root, slug="empty", name="Empty")
    editor = await add_staff(client, root, nova["id"])

    await upload(client, editor, nova["id"], name="Manual", content=b"fine")
    await upload(client, editor, nova["id"], name="Broken", content=b"BOOM")   # indicizzazione fallita

    alice = await make_user("alice@example.com")
    bob = await make_user("bob@example.com")
    chat_url = f"/companies/{nova['id']}/chat"
    first = (await client.post(chat_url, json={"message": "q1"}, headers=alice)).json()
    await client.post(chat_url, json={"message": "q2", "conversation_id": first["conversation_id"]}, headers=alice)
    second = (await client.post(chat_url, json={"message": "q3"}, headers=bob)).json()
    await client.post(f"/messages/{first['message_id']}/feedback", json={"feedback": 1}, headers=alice)
    await client.post(f"/messages/{second['message_id']}/feedback", json={"feedback": -1}, headers=bob)

    rows = {c["slug"]: c for c in (await client.get("/admin/companies", headers=root)).json()}
    n = rows["nova"]
    assert (n["documents"], n["documents_ready"], n["documents_failed"], n["chunks"]) == (2, 1, 1, 3)
    assert n["staff"] == 2                                   # il superadmin che l'ha creata + l'editor
    assert n["users"] == 2 and n["conversations"] == 2       # alice e bob
    assert n["messages"] == 6 and (n["thumbs_up"], n["thumbs_down"]) == (1, 1)
    assert n["last_activity"] is not None
    assert n["admins"] == ["root@example.com"] and n["is_active"] is True

    # un'azienda senza attivita' compare comunque, a zero
    e = rows["empty"]
    assert (e["documents"], e["users"], e["conversations"], e["messages"], e["last_activity"]) == (0, 0, 0, 0, None)
    assert e["staff"] == 1


async def test_admin_list_includes_pending_companies(client, make_user):
    root = await make_superadmin(client)
    owner = await make_user("owner@example.com")
    await create_company(client, root, slug="active-one", name="Active One")
    await client.post("/companies", json={"name": "Waiting Co"}, headers=owner)
    rows = {c["slug"]: c["is_active"] for c in (await client.get("/admin/companies", headers=root)).json()}
    assert rows == {"active-one": True, "waiting-co": False}


# --------------------------------------------------------------------------- cancellazione completa
async def test_delete_company_removes_everything(client, make_user, ingest, rag, tmp_path):
    root = await make_superadmin(client)
    doomed = await create_company(client, root, slug="doomed", name="Doomed")
    safe = await create_company(client, root, slug="safe", name="Safe")
    editor = await add_staff(client, root, doomed["id"])
    user = await make_user("user@example.com")

    doomed_doc = (await upload(client, editor, doomed["id"], name="Manual")).json()
    safe_doc = (await upload(client, root, safe["id"], name="Manual")).json()
    chat = (await client.post(f"/companies/{doomed['id']}/chat", json={"message": "hi"}, headers=user)).json()

    state = client._transport.app.state.resolve
    stored = tmp_path / doomed["id"]
    assert state.qdrant.points and stored.exists()

    r = await client.delete(f"/admin/companies/{doomed['id']}", headers=root)
    assert r.status_code == 204

    # Qdrant: via i chunk di "doomed", restano quelli di "safe"
    assert (doomed["id"], doomed_doc["id"]) not in state.qdrant.points
    assert (safe["id"], safe_doc["id"]) in state.qdrant.points
    # cache Redis pulita e file originali rimossi
    assert state.redis.cleared == [doomed["id"]] and not stored.exists()
    assert (tmp_path / safe["id"]).exists()
    # Postgres: azienda, documenti, conversazioni e messaggi spariti; l'utente resta
    assert [c["slug"] for c in (await client.get("/admin/companies", headers=root)).json()] == ["safe"]
    assert (await client.get(f"/companies/{doomed['id']}/documents", headers=root)).status_code == 404
    assert (await client.get(f"/conversations/{chat['conversation_id']}/messages", headers=user)).status_code == 404
    assert (await client.get("/auth/me", headers=user)).status_code == 200
    # l'editor non e' piu' staff di nulla
    assert (await client.get("/companies/mine", headers=editor)).json() == []


async def test_delete_company_failure_deletes_nothing(client, make_user, ingest):
    root = await make_superadmin(client)
    company = await create_company(client, root, slug="stays", name="Stays")
    doc = (await upload(client, root, company["id"], name="Manual")).json()

    def broken(*args, **kwargs):
        raise ConnectionError("qdrant down")

    state = client._transport.app.state.resolve
    state.qdrant.delete_by_company = broken
    r = await client.delete(f"/admin/companies/{company['id']}", headers=root)
    assert r.status_code == 502 and "qdrant" not in r.text.lower()
    # nulla e' stato cancellato: l'azienda e il documento ci sono ancora
    assert [c["slug"] for c in (await client.get("/admin/companies", headers=root)).json()] == ["stays"]
    assert (await client.get(f"/companies/{company['id']}/documents/{doc['id']}", headers=root)).status_code == 200
    assert state.redis.cleared == [] and Path(state.upload_dir / company["id"]).exists()
