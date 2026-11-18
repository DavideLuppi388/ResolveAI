from pathlib import Path

import pytest
from sqlalchemy import text

from backend.app.core import document_service
from backend.app.core.config import settings
from backend.database.postgresql.session import async_session_factory
from tests.test_companies import create_company, make_superadmin


# --------------------------------------------------------------------------- finti
@pytest.fixture
def ingest(monkeypatch):
    """Sostituisce inject_document/inject_faq: niente OpenAI/Qdrant veri. Un file che contiene
    BOOM fa fallire l'indicizzazione. Registra le chiamate."""
    state = {"calls": [], "fail": False}

    def make(kind, path_arg):
        def fake(**kw):
            path = Path(kw[path_arg])
            state["calls"].append((kind, kw["doc_name"], kw["doc_id"], kw["company_id"]))
            if state["fail"] or b"BOOM" in path.read_bytes():
                raise RuntimeError("embedding failed")
            kw["qdrant"].points[(kw["company_id"], kw["doc_id"])] = 3
            return 3

        return fake

    monkeypatch.setattr(document_service, "inject_document", make("document", "document_path"))
    monkeypatch.setattr(document_service, "inject_faq", make("faq", "faq_path"))
    return state


async def staff(client, make_user, email="editor@example.com", slug="novahome"):
    """(headers admin, azienda, headers editor)"""
    admin = await make_superadmin(client, "root@example.com") if slug == "novahome" else None
    return admin


async def setup(client, make_user):
    admin = await make_superadmin(client)
    company = await create_company(client, admin)
    editor = await make_user("editor@example.com")
    await client.post(f"/companies/{company['id']}/members", json={"email": "editor@example.com", "role": "editor"}, headers=admin)
    return admin, company, editor


async def upload(client, headers, company_id, *, name="Manual", content=b"hello world", filename="manual.pdf",
                 date="2024-01-15", source_type="document", **extra):
    return await client.post(
        f"/companies/{company_id}/documents",
        files={"file": (filename, content, "application/octet-stream")},
        data={"name": name, "date": date, "source_type": source_type, **extra},
        headers=headers,
    )


# --------------------------------------------------------------------------- test
async def test_upload_returns_202_then_becomes_ready(client, make_user, ingest, tmp_path):
    _, company, editor = await setup(client, make_user)
    r = await upload(client, editor, company["id"], doc_type="manual")
    assert r.status_code == 202, r.text
    doc = r.json()
    assert doc["status"] == "processing" and doc["name"] == "Manual" and doc["doc_type"] == "manual"

    done = (await client.get(f"/companies/{company['id']}/documents/{doc['id']}", headers=editor)).json()
    assert done["status"] == "ready" and done["chunk_count"] == 3 and done["error"] is None

    # i chunk sono stati scritti con l'UUID dell'azienda e documents.id come doc_id
    assert ingest["calls"] == [("document", "Manual", doc["id"], company["id"])]
    # originale salvato per id (mai col nome scelto dal client); temporaneo rimosso
    stored = tmp_path / company["id"] / f"{doc['id']}.pdf"
    assert stored.read_bytes() == b"hello world"
    assert list((tmp_path / "_incoming").glob("*")) == []


async def test_faq_upload(client, make_user, ingest):
    _, company, editor = await setup(client, make_user)
    r = await upload(client, editor, company["id"], name="FAQ", content=b"question,answer,category\n", filename="faqs.csv", source_type="faq")
    assert r.status_code == 202 and r.json()["doc_type"] == "faq" and r.json()["source_type"] == "faq"
    assert ingest["calls"][0][0] == "faq"


async def test_file_type_validation(client, make_user, ingest):
    _, company, editor = await setup(client, make_user)
    cid = company["id"]
    assert (await upload(client, editor, cid, filename="malware.exe")).status_code == 415
    assert (await upload(client, editor, cid, filename="faqs.csv")).status_code == 415       # csv solo per le FAQ
    assert (await upload(client, editor, cid, filename="manual.pdf", source_type="faq")).status_code == 415
    assert (await upload(client, editor, cid, content=b"")).status_code == 400
    assert (await upload(client, editor, cid, date="15/01/2024")).status_code == 422
    assert ingest["calls"] == []


async def test_upload_size_limit(client, make_user, ingest, monkeypatch):
    _, company, editor = await setup(client, make_user)
    monkeypatch.setattr(settings, "max_upload_mb", 0)
    assert (await upload(client, editor, company["id"])).status_code == 413


async def test_permissions_and_company_isolation(client, make_user, ingest):
    admin, company_a, editor_a = await setup(client, make_user)
    company_b = await create_company(client, admin, slug="cdl", name="CDL")
    outsider = await make_user("outsider@example.com")
    cid_a, cid_b = company_a["id"], company_b["id"]

    doc = (await upload(client, editor_a, cid_a)).json()

    # senza token / utente finale / staff di un'altra azienda
    assert (await client.get(f"/companies/{cid_a}/documents")).status_code == 401
    for headers in (outsider, editor_a):
        target = cid_a if headers is outsider else cid_b
        assert (await client.get(f"/companies/{target}/documents", headers=headers)).status_code == 403
        assert (await upload(client, headers, target)).status_code == 403
    assert (await client.delete(f"/companies/{cid_a}/documents/{doc['id']}", headers=outsider)).status_code == 403

    # il superadmin (admin di B) non vede il documento di A passando dall'azienda B
    assert (await client.get(f"/companies/{cid_b}/documents/{doc['id']}", headers=admin)).status_code == 404
    assert (await client.delete(f"/companies/{cid_b}/documents/{doc['id']}", headers=admin)).status_code == 404
    assert (await client.get(f"/companies/{cid_b}/documents", headers=admin)).json() == []


async def test_same_name_in_two_companies_gets_two_documents(client, make_user, ingest):
    admin, company_a, editor_a = await setup(client, make_user)
    company_b = await create_company(client, admin, slug="cdl", name="CDL")
    a = (await upload(client, editor_a, company_a["id"])).json()
    b = (await upload(client, admin, company_b["id"])).json()
    assert a["id"] != b["id"] and a["name"] == b["name"] == "Manual"


async def test_reupload_unchanged_is_skipped_changed_is_new_version(client, make_user, ingest):
    _, company, editor = await setup(client, make_user)
    cid = company["id"]
    first = (await upload(client, editor, cid, content=b"version one")).json()
    again = (await upload(client, editor, cid, content=b"version one")).json()
    assert again["id"] == first["id"] and again["status"] == "ready"
    assert len(ingest["calls"]) == 1                      # nessuna nuova indicizzazione

    v2 = (await upload(client, editor, cid, content=b"version two")).json()
    assert v2["id"] == first["id"] and len(ingest["calls"]) == 2   # stesso documento, nuova versione
    assert len((await client.get(f"/companies/{cid}/documents", headers=editor)).json()) == 1


async def test_reupload_heals_when_qdrant_lost_the_chunks(client, make_user, ingest):
    _, company, editor = await setup(client, make_user)
    doc = (await upload(client, editor, company["id"])).json()
    client._transport.app.state.resolve.qdrant.points.clear()      # Qdrant svuotato
    await upload(client, editor, company["id"])
    assert len(ingest["calls"]) == 2
    assert client._transport.app.state.resolve.qdrant.points[(company["id"], doc["id"])] == 3


async def test_failed_indexing_and_reindex(client, make_user, ingest):
    _, company, editor = await setup(client, make_user)
    cid = company["id"]
    doc = (await upload(client, editor, cid, content=b"BOOM")).json()
    failed = (await client.get(f"/companies/{cid}/documents/{doc['id']}", headers=editor)).json()
    assert failed["status"] == "failed" and "embedding failed" in failed["error"] and failed["chunk_count"] == 0

    # l'originale e' salvato: si puo' rilanciare senza ricaricare (qui il fake non fallisce piu')
    stored = Path(next(iter(Path(client._transport.app.state.resolve.upload_dir).glob(f"{cid}/*"))))
    stored.write_bytes(b"fixed content")
    r = await client.post(f"/companies/{cid}/documents/{doc['id']}/reindex", headers=editor)
    assert r.status_code == 202
    ok = (await client.get(f"/companies/{cid}/documents/{doc['id']}", headers=editor)).json()
    assert ok["status"] == "ready" and ok["error"] is None


async def test_document_already_processing_gives_409(client, make_user, ingest):
    _, company, editor = await setup(client, make_user)
    doc = (await upload(client, editor, company["id"])).json()
    async with async_session_factory() as s:
        await s.execute(text("UPDATE documents SET status = 'processing'"))
        await s.commit()
    assert (await upload(client, editor, company["id"], content=b"other")).status_code == 409
    assert (await client.post(f"/companies/{company['id']}/documents/{doc['id']}/reindex", headers=editor)).status_code == 409


async def test_delete_removes_chunks_file_and_row(client, make_user, ingest, tmp_path):
    _, company, editor = await setup(client, make_user)
    cid = company["id"]
    doc = (await upload(client, editor, cid)).json()
    qdrant = client._transport.app.state.resolve.qdrant
    stored = tmp_path / cid / f"{doc['id']}.pdf"
    assert qdrant.points and stored.exists()

    assert (await client.delete(f"/companies/{cid}/documents/{doc['id']}", headers=editor)).status_code == 204
    assert qdrant.points == {} and not stored.exists()
    assert (await client.get(f"/companies/{cid}/documents/{doc['id']}", headers=editor)).status_code == 404
    assert (await client.delete(f"/companies/{cid}/documents/{doc['id']}", headers=editor)).status_code == 404


async def test_delete_keeps_row_if_qdrant_fails(client, make_user, ingest):
    _, company, editor = await setup(client, make_user)
    cid = company["id"]
    doc = (await upload(client, editor, cid)).json()

    def broken(*args, **kwargs):
        raise ConnectionError("qdrant down")

    client._transport.app.state.resolve.qdrant.delete_by_doc_id = broken
    assert (await client.delete(f"/companies/{cid}/documents/{doc['id']}", headers=editor)).status_code == 502
    assert (await client.get(f"/companies/{cid}/documents/{doc['id']}", headers=editor)).status_code == 200


async def test_original_filename_is_the_users_not_the_temporary_one(client, make_user, ingest):
    _, company, editor = await setup(client, make_user)
    cid = company["id"]
    doc = (await upload(client, editor, cid, name="Manual", filename="My Manual v2.pdf")).json()
    assert doc["original_filename"] == "My Manual v2.pdf"

    # un nome con cartelle non diventa mai un percorso
    evil = (await upload(client, editor, cid, name="Evil", filename="..\..\secret/evil.pdf")).json()
    assert evil["original_filename"] == "evil.pdf"

    # il reindex non lo sostituisce col nome della copia salvata (<id>.pdf)
    again = (await client.post(f"/companies/{cid}/documents/{doc['id']}/reindex", headers=editor)).json()
    assert again["original_filename"] == "My Manual v2.pdf"
