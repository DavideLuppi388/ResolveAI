import asyncio
import uuid
from pathlib import Path

from sqlalchemy import text

from backend.app.core.config import REPO_ROOT, settings
from backend.app.core.document_service import original_path
from backend.database.postgresql.session import async_session_factory
from tests.test_companies import create_company, make_superadmin


async def setup(client, make_user):
    admin = await make_superadmin(client)
    company = await create_company(client, admin)
    editor = await make_user("editor@example.com")
    await client.post(
        f"/companies/{company['id']}/members", json={"email": "editor@example.com", "role": "editor"}, headers=admin
    )
    return admin, company, editor


async def upload(client, headers, company_id, *, name="Manual", content=b"hello world", filename="manual.pdf",
                 date="2024-01-15", source_type="document", **extra):
    return await client.post(
        f"/companies/{company_id}/documents",
        files={"file": (filename, content, "application/octet-stream")},
        data={"name": name, "date": date, "source_type": source_type, **extra},
        headers=headers,
    )


async def get_doc(client, headers, company_id, document_id) -> dict:
    return (await client.get(f"/companies/{company_id}/documents/{document_id}", headers=headers)).json()


def originals(state, company_id) -> list[Path]:
    return sorted((state.upload_dir / company_id).glob("*"))


# --------------------------------------------------------------------------- caricamento
async def test_upload_returns_202_then_becomes_ready(client, make_user, ingest, state, tmp_path):
    _, company, editor = await setup(client, make_user)
    r = await upload(client, editor, company["id"], doc_type="manual")
    assert r.status_code == 202, r.text
    doc = r.json()
    assert doc["status"] == "processing" and doc["name"] == "Manual" and doc["doc_type"] == "manual"

    done = await get_doc(client, editor, company["id"], doc["id"])
    assert done["status"] == "ready" and done["chunk_count"] == 3 and done["error"] is None

    # i chunk sono stati scritti con l'UUID dell'azienda e documents.id come doc_id
    assert ingest["calls"] == [("document", "Manual", doc["id"], company["id"])]
    # originale salvato per id e revisione (mai col nome scelto dal client); temporaneo rimosso
    [stored] = originals(state, company["id"])
    assert stored.name.startswith(f"{doc['id']}.") and stored.suffix == ".pdf"
    assert stored.read_bytes() == b"hello world"
    assert list((tmp_path / "_incoming").glob("*")) == []


async def test_faq_upload(client, make_user, ingest):
    _, company, editor = await setup(client, make_user)
    r = await upload(client, editor, company["id"], name="FAQ", content=b"question,answer,category\n",
                     filename="faqs.csv", source_type="faq")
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
    assert (await upload(client, editor, cid, name="    ")).status_code == 422               # nome vuoto
    assert ingest["calls"] == []


async def test_blank_doc_type_gets_a_default_and_name_is_trimmed(client, make_user, ingest):
    _, company, editor = await setup(client, make_user)
    doc = (await upload(client, editor, company["id"], name="  Manual  ", doc_type="   ")).json()
    assert doc["name"] == "Manual" and doc["doc_type"] == "document"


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


async def test_original_filename_is_the_users_not_the_temporary_one(client, make_user, ingest):
    _, company, editor = await setup(client, make_user)
    cid = company["id"]
    doc = (await upload(client, editor, cid, name="Manual", filename="My Manual v2.pdf")).json()
    assert doc["original_filename"] == "My Manual v2.pdf"

    # un nome con cartelle non diventa mai un percorso
    evil = (await upload(client, editor, cid, name="Evil", filename="..\\..\\secret/evil.pdf")).json()
    assert evil["original_filename"] == "evil.pdf"

    # il reindex non lo sostituisce col nome della copia salvata
    again = (await client.post(f"/companies/{cid}/documents/{doc['id']}/reindex", headers=editor)).json()
    assert again["original_filename"] == "My Manual v2.pdf"


# --------------------------------------------------------------------------- nuove versioni
async def test_reupload_unchanged_is_skipped_changed_is_new_version(client, make_user, ingest, state):
    _, company, editor = await setup(client, make_user)
    cid = company["id"]
    first = (await upload(client, editor, cid, content=b"version one")).json()
    again = (await upload(client, editor, cid, content=b"version one")).json()
    assert again["id"] == first["id"] and again["status"] == "ready"
    assert len(ingest["calls"]) == 1                      # nessuna nuova indicizzazione
    [old_revision] = state.qdrant.revisions(cid, first["id"])

    v2 = (await upload(client, editor, cid, content=b"version two", filename="manual.txt")).json()
    assert v2["id"] == first["id"] and len(ingest["calls"]) == 2   # stesso documento, nuova versione
    assert len((await client.get(f"/companies/{cid}/documents", headers=editor)).json()) == 1
    # resta una sola revisione in Qdrant e un solo originale, anche se l'estensione e' cambiata
    [new_revision] = state.qdrant.revisions(cid, first["id"])
    assert new_revision != old_revision and state.qdrant.total(cid) == 3
    [stored] = originals(state, cid)
    assert stored.suffix == ".txt" and stored.read_bytes() == b"version two"


async def test_failed_update_keeps_the_previous_version(client, make_user, ingest, state):
    _, company, editor = await setup(client, make_user)
    cid = company["id"]
    good = (await upload(client, editor, cid, content=b"good version", filename="good.pdf", doc_type="manual")).json()
    [good_revision] = state.qdrant.revisions(cid, good["id"])

    await upload(client, editor, cid, content=b"BOOM", filename="bad.pdf", date="2025-05-05", doc_type="policy")
    after = await get_doc(client, editor, cid, good["id"])

    # il documento funziona ancora con la versione di prima, e dice cosa e' successo
    assert after["status"] == "ready" and after["chunk_count"] == 3
    assert "previous version is still in use" in after["error"]
    assert "secret internal detail" not in after["error"] and "server" not in after["error"]
    assert (after["original_filename"], after["doc_type"], after["doc_date"]) == ("good.pdf", "manual", "2024-01-15")
    assert state.qdrant.revisions(cid, good["id"]) == [good_revision]
    [stored] = originals(state, cid)
    assert stored.read_bytes() == b"good version"

    # reindex riparte dalla versione buona e pulisce l'avviso
    assert (await client.post(f"/companies/{cid}/documents/{good['id']}/reindex", headers=editor)).status_code == 202
    healed = await get_doc(client, editor, cid, good["id"])
    assert healed["status"] == "ready" and healed["error"] is None


async def test_uploading_the_good_file_again_clears_the_warning(client, make_user, ingest):
    _, company, editor = await setup(client, make_user)
    cid = company["id"]
    good = (await upload(client, editor, cid, content=b"good version")).json()
    await upload(client, editor, cid, content=b"BOOM")
    again = (await upload(client, editor, cid, content=b"good version")).json()
    assert again["id"] == good["id"] and again["status"] == "ready" and again["error"] is None


async def test_failed_first_upload_and_reindex(client, make_user, ingest, state):
    _, company, editor = await setup(client, make_user)
    cid = company["id"]
    doc = (await upload(client, editor, cid, content=b"BOOM")).json()
    failed = await get_doc(client, editor, cid, doc["id"])
    assert failed["status"] == "failed" and failed["chunk_count"] == 0
    assert failed["error"].startswith("The file could not be read") and "secret" not in failed["error"]
    assert state.qdrant.points == {}                       # nessun chunk a meta'

    # l'originale e' salvato: si puo' rilanciare senza ricaricare (qui il file viene "riparato")
    [stored] = originals(state, cid)
    stored.write_bytes(b"fixed content")
    r = await client.post(f"/companies/{cid}/documents/{doc['id']}/reindex", headers=editor)
    assert r.status_code == 202
    ok = await get_doc(client, editor, cid, doc["id"])
    assert ok["status"] == "ready" and ok["error"] is None
    assert len(originals(state, cid)) == 1


async def test_reupload_heals_when_qdrant_lost_the_chunks(client, make_user, ingest, state):
    _, company, editor = await setup(client, make_user)
    doc = (await upload(client, editor, company["id"])).json()
    state.qdrant.points.clear()      # Qdrant svuotato
    await upload(client, editor, company["id"])
    assert len(ingest["calls"]) == 2
    assert state.qdrant.total(company["id"], doc["id"]) == 3


async def test_unchanged_reupload_with_qdrant_down_is_a_clean_error(client, make_user, ingest, state):
    _, company, editor = await setup(client, make_user)
    await upload(client, editor, company["id"])

    def broken(*args, **kwargs):
        raise ConnectionError("qdrant down")

    state.qdrant.count_by_doc_id = broken
    r = await upload(client, editor, company["id"])
    assert r.status_code == 502 and "unavailable" in r.json()["detail"]


async def test_document_already_processing_gives_409(client, make_user, ingest):
    _, company, editor = await setup(client, make_user)
    doc = (await upload(client, editor, company["id"])).json()
    async with async_session_factory() as s:
        await s.execute(text("UPDATE documents SET status = 'processing'"))
        await s.commit()
    assert (await upload(client, editor, company["id"], content=b"other")).status_code == 409
    reindex = await client.post(f"/companies/{company['id']}/documents/{doc['id']}/reindex", headers=editor)
    assert reindex.status_code == 409


async def test_parallel_uploads_of_the_same_name(client, make_user, ingest, state):
    _, company, editor = await setup(client, make_user)
    cid = company["id"]
    responses = await asyncio.gather(*[upload(client, editor, cid, content=b"same content") for _ in range(6)])
    codes = [r.status_code for r in responses]
    assert set(codes) <= {202, 409} and 202 in codes, codes
    [doc] = (await client.get(f"/companies/{cid}/documents", headers=editor)).json()
    assert doc["status"] == "ready" and state.qdrant.total(cid) == 3 and len(originals(state, cid)) == 1


# --------------------------------------------------------------------------- cancellazione
async def test_delete_removes_chunks_file_and_row(client, make_user, ingest, state):
    _, company, editor = await setup(client, make_user)
    cid = company["id"]
    doc = (await upload(client, editor, cid)).json()
    assert state.qdrant.points and originals(state, cid)

    assert (await client.delete(f"/companies/{cid}/documents/{doc['id']}", headers=editor)).status_code == 204
    assert state.qdrant.points == {} and originals(state, cid) == []
    assert (await client.get(f"/companies/{cid}/documents/{doc['id']}", headers=editor)).status_code == 404
    assert (await client.delete(f"/companies/{cid}/documents/{doc['id']}", headers=editor)).status_code == 404


async def test_delete_keeps_row_if_qdrant_fails(client, make_user, ingest, state):
    _, company, editor = await setup(client, make_user)
    cid = company["id"]
    doc = (await upload(client, editor, cid)).json()

    def broken(*args, **kwargs):
        raise ConnectionError("qdrant down")

    state.qdrant.delete_by_doc_id = broken
    assert (await client.delete(f"/companies/{cid}/documents/{doc['id']}", headers=editor)).status_code == 502
    assert (await client.get(f"/companies/{cid}/documents/{doc['id']}", headers=editor)).status_code == 200


def call_during_indexing(ingest, request):
    """Esegue `request()` (una coroutine HTTP) mentre l'indicizzazione e' a meta'; ritorna le risposte."""
    loop = asyncio.get_running_loop()
    responses = []

    def during():   # gira nel thread dell'indicizzazione
        responses.append(asyncio.run_coroutine_threadsafe(request(), loop).result(timeout=30))

    ingest["during"] = during
    return responses


async def test_delete_document_while_indexing_leaves_nothing(client, make_user, ingest, state):
    _, company, editor = await setup(client, make_user)
    cid = company["id"]

    async def delete_it():
        [doc] = (await client.get(f"/companies/{cid}/documents", headers=editor)).json()
        return await client.delete(f"/companies/{cid}/documents/{doc['id']}", headers=editor)

    responses = call_during_indexing(ingest, delete_it)
    await upload(client, editor, cid)

    assert [r.status_code for r in responses] == [204]
    assert state.qdrant.points == {} and originals(state, cid) == []
    assert (await client.get(f"/companies/{cid}/documents", headers=editor)).json() == []


async def test_delete_company_while_indexing_leaves_nothing(client, make_user, ingest, state):
    admin, company, editor = await setup(client, make_user)
    cid = company["id"]
    responses = call_during_indexing(ingest, lambda: client.delete(f"/admin/companies/{cid}", headers=admin))
    await upload(client, editor, cid)

    assert [r.status_code for r in responses] == [204]
    assert state.qdrant.points == {} and originals(state, cid) == []


# --------------------------------------------------------------------------- percorsi
def test_original_path_understands_new_and_old_formats(tmp_path):
    company, document = uuid.uuid4(), uuid.uuid4()
    new = tmp_path / str(company) / f"{document}.abc.pdf"
    new.parent.mkdir(parents=True)
    new.write_bytes(b"x")
    assert original_path(tmp_path, f"{company}/{document}.abc.pdf") == new
    assert original_path(tmp_path, str(new)) == new
    # riga scritta in passato: relativa alla root del repository, con le barre di Windows
    assert original_path(tmp_path, "backend\\test_data\\faqs.csv") == REPO_ROOT / "backend/test_data/faqs.csv"


def test_upload_dir_does_not_depend_on_the_working_directory():
    assert Path(settings.upload_dir).is_absolute()
