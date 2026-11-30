"""Lettura dei file, Qdrant vero (su una collection temporanea) e Redis irraggiungibile."""

import time
import uuid

import pytest

from backend.app.core.Rag_injection import IngestionError, _load_and_chunk_document, _load_faq_csv, _write_revision
from backend.database.qdrant.qdrant_database import Qdrant
from backend.database.redis.redis_database import Redis

TEXT = "La città è più bella quando c'è il sole: perché sì, davvero, tutti i giorni."


# --------------------------------------------------------------------------- file di testo
@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "cp1252", "utf-16"])
def test_text_files_in_common_encodings(tmp_path, encoding):
    path = tmp_path / "t.txt"
    path.write_bytes(TEXT.encode(encoding))
    [chunk] = _load_and_chunk_document(path, "t", 1000, 100)
    assert chunk.page_content == TEXT


def test_binary_file_renamed_txt_is_refused(tmp_path):
    path = tmp_path / "t.txt"
    path.write_bytes(bytes(range(256)) * 4)
    with pytest.raises(IngestionError, match="not look like a text file"):
        _load_and_chunk_document(path, "t", 1000, 100)


def test_faq_csv_saved_in_cp1252(tmp_path):
    path = tmp_path / "f.csv"
    path.write_bytes('question,answer,category\nPerché?,"Perché sì, è così.",città\n'.encode("cp1252"))
    [row] = _load_faq_csv(path)
    assert row["question"] == "Perché?" and row["answer"] == "Perché sì, è così."


def test_a_failed_write_removes_only_the_new_revision():
    events = []

    class Recorder:
        def delete_revision(self, collection, doc_id, company_id, revision):
            events.append(("delete_revision", revision))

        def delete_other_revisions(self, collection, doc_id, company_id, keep):
            events.append(("delete_other_revisions", keep))

    def store(start, end):
        if start:
            raise RuntimeError("second batch fails")
        events.append(("stored", start))

    meta = {"doc_id": "d", "company_id": "c", "revision": "new"}
    with pytest.raises(RuntimeError):
        _write_revision(Recorder(), "col", meta, total=4, batch_size=2, store=store, replace_previous=True)
    assert events == [("stored", 0), ("delete_revision", "new")]


# --------------------------------------------------------------------------- Qdrant vero
@pytest.fixture
def qdrant():
    q = Qdrant(url="http://127.0.0.1:6333")
    name = f"test_{uuid.uuid4().hex}"
    yield q, name
    q.delete_collection(name)


def save(q: Qdrant, collection: str, doc_id: str, company: str, revision: str, rows: int):
    meta = {"company_id": company, "doc_id": doc_id, "doc_name": "F", "source_type": "faq", "doc_type": "faq",
            "language": "en", "date": "2024-01-01", "date_ts": 1704067200, "revision": revision}
    faq = [{"question": f"q{i}", "answer": "a", "category": "c", "chunk_index": i} for i in range(rows)]
    q.save_emb_faq(collection, faq, [[1.0, 0.0, 0.0, float(i)] for i in range(rows)], [([i], [1.0]) for i in range(rows)], meta)


def test_search_on_a_collection_that_does_not_exist_yet(qdrant):
    q, name = qdrant
    assert q.search(name, "company", [1.0, 0.0, 0.0, 0.0], ([1], [1.0])) == []


def test_revisions_replace_each_other_and_companies_stay_isolated(qdrant):
    q, name = qdrant
    q.create_collection(name, 4)
    doc, other_doc = str(uuid.uuid4()), str(uuid.uuid4())
    save(q, name, doc, "acme", "v1", 3)
    save(q, name, other_doc, "other", "v1", 2)

    save(q, name, doc, "acme", "v2", 2)      # la nuova versione si scrive accanto alla vecchia
    assert q.count_by_doc_id(name, doc, "acme") == 5
    q.delete_other_revisions(name, doc, "acme", "v2")
    assert q.count_by_doc_id(name, doc, "acme") == 2

    save(q, name, doc, "acme", "v3", 4)      # versione fallita: si toglie solo lei
    q.delete_revision(name, doc, "acme", "v3")
    assert q.count_by_doc_id(name, doc, "acme") == 2

    hits = q.search(name, "acme", [1.0, 0.0, 0.0, 0.0], ([0], [1.0]), top_k=10)
    assert {h.payload["revision"] for h in hits} == {"v2"} and {h.payload["company_id"] for h in hits} == {"acme"}
    assert q.count_by_doc_id(name, other_doc, "other") == 2

    q.delete_by_company(name, "acme")
    assert q.count_by_doc_id(name, doc, "acme") == 0 and q.count_by_doc_id(name, other_doc, "other") == 2


def test_points_written_before_revisions_existed_are_replaced(qdrant):
    q, name = qdrant
    q.create_collection(name, 4)
    doc = str(uuid.uuid4())
    save(q, name, doc, "acme", "", 3)
    save(q, name, doc, "acme", "v1", 2)
    q.delete_other_revisions(name, doc, "acme", "v1")
    assert q.count_by_doc_id(name, doc, "acme") == 2


# --------------------------------------------------------------------------- Redis spento
def test_unreachable_redis_never_breaks_and_is_skipped_for_a_while():
    redis = Redis("redis://127.0.0.1:1/0", timeout=0.3)
    assert redis.get_emb("c", "q", "dense") is None          # primo tentativo: paga il timeout
    started = time.perf_counter()
    for _ in range(50):
        redis.set_emb("c", "q", "dense", [1.0])
        assert redis.get_emb("c", "q", "dense") is None
        assert redis.increment("k", 10) is None
    assert time.perf_counter() - started < 0.2                # poi non ci prova piu'
    assert redis.delete_company_cache("c") == 0
