"""Fixture comuni. I test usano il database `resolveai_test` (stesso container Postgres):
mai quello di sviluppo. Servono `docker compose up -d`."""

import os
import subprocess
import sys
from pathlib import Path

# --- ambiente di test: DEVE essere impostato prima di importare qualsiasi modulo `backend` ---
TEST_DB = "resolveai_test"
ADMIN_URL = "postgresql://postgres:postgres@127.0.0.1:5433/postgres"
os.environ.update(
    DATABASE_URL=f"postgresql+asyncpg://postgres:postgres@127.0.0.1:5433/{TEST_DB}",
    JWT_SECRET="test-secret-test-secret-test-secret-123456",
    OPENAI_API_KEY="test-key",
    QDRANT_URL="http://127.0.0.1:6333",
    REDIS_URL="redis://127.0.0.1:6379/0",
    USE_GUARDRAILS="false",
    # limiti predefiniti, qualunque cosa ci sia nel .env di sviluppo
    LOGIN_MAX_FAILURES="10",
    REGISTER_PER_HOUR="20",
    CHAT_PER_MINUTE="20",
    CHAT_PER_DAY="500",
)
ROOT = Path(__file__).resolve().parents[1]
os.environ["UPLOAD_DIR"] = str(ROOT / "data" / "test_uploads")

import asyncpg  # noqa: E402
import httpx  # noqa: E402
import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from sqlalchemy import text  # noqa: E402

from backend.app.core.rate_limit import RateLimiter  # noqa: E402
from backend.app.main import app  # noqa: E402
from backend.database.postgresql.session import async_session_factory, engine  # noqa: E402


@pytest_asyncio.fixture(scope="session", autouse=True)
async def _database():
    """Crea il database di test (se manca) e applica le migration Alembic: testa anche loro."""
    conn = await asyncpg.connect(ADMIN_URL)
    try:
        exists = await conn.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", TEST_DB)
        if not exists:
            await conn.execute(f'CREATE DATABASE "{TEST_DB}"')
    finally:
        await conn.close()
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, check=True, env=os.environ.copy()
    )
    yield
    await engine.dispose()


@pytest_asyncio.fixture(autouse=True)
async def _clean_tables(_database):
    """Tabelle vuote a ogni test."""
    async with async_session_factory() as session:
        await session.execute(
            text("TRUNCATE users, companies, company_members, documents, conversations, messages CASCADE")
        )
        await session.commit()


class FakeQdrant:
    """Conta i punti per (company_id, doc_id, revisione), come farebbe Qdrant."""

    def __init__(self):
        self.points: dict[tuple[str, str, str], int] = {}

    def _remove(self, match):
        for key in [k for k in self.points if match(*k)]:
            del self.points[key]

    def total(self, company_id, doc_id=None) -> int:
        return sum(n for (c, d, _), n in self.points.items() if c == company_id and doc_id in (None, d))

    def revisions(self, company_id, doc_id) -> list[str]:
        return [r for (c, d, r) in self.points if (c, d) == (company_id, doc_id)]

    def count_by_doc_id(self, collection_name, doc_id, company_id):
        return self.total(company_id, doc_id)

    def delete_by_doc_id(self, collection_name, doc_id, company_id):
        self._remove(lambda c, d, r: (c, d) == (company_id, doc_id))

    def delete_revision(self, collection_name, doc_id, company_id, revision):
        self._remove(lambda c, d, r: (c, d, r) == (company_id, doc_id, revision))

    def delete_other_revisions(self, collection_name, doc_id, company_id, keep_revision):
        self._remove(lambda c, d, r: (c, d) == (company_id, doc_id) and r != keep_revision)

    def delete_by_company(self, collection_name, company_id):
        self._remove(lambda c, d, r: c == company_id)


class FakeRedis:
    """Contatori in memoria (per i limiti) e traccia delle cache cancellate. `down=True` simula
    Redis spento: il wrapper vero in quel caso risponde None."""

    def __init__(self):
        self.cleared: list[str] = []
        self.counters: dict[str, int] = {}
        self.down = False

    def delete_company_cache(self, company_id):
        self.cleared.append(company_id)
        return 0

    def increment(self, key, ttl):
        if self.down:
            return None
        self.counters[key] = self.counters.get(key, 0) + 1
        return self.counters[key], ttl

    def counter(self, key):
        return None if self.down else (self.counters.get(key, 0), 900)

    def delete(self, key):
        self.counters.pop(key, None)


class FakeState:
    """Sostituisce AppState: nei test non si chiamano OpenAI, Qdrant o Redis veri."""

    def __init__(self, upload_dir):
        self.qdrant = FakeQdrant()
        self.redis = FakeRedis()
        self.upload_dir = upload_dir

    @property
    def rate_limiter(self):
        return RateLimiter(self.redis)

    def rag_deps(self, **kwargs):
        return kwargs   # i test guardano con quali argomenti il RAG viene chiamato

    def ingestion_deps(self):
        from backend.app.core.document_service import IngestionDeps

        return IngestionDeps(
            qdrant=self.qdrant, openai_client=None, bm25_for=lambda _language: None,
            collection_name="test", emb_model="test", emb_dim=3, upload_dir=self.upload_dir,
        )


@pytest_asyncio.fixture
async def client(tmp_path):
    app.state.resolve = FakeState(upload_dir=tmp_path)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.fixture
def state(client) -> FakeState:
    return app.state.resolve


# --------------------------------------------------------------------------- helper
async def register_and_login(client: httpx.AsyncClient, email: str, name: str = "Test", password: str = "password123"):
    r = await client.post("/auth/register", json={"email": email, "password": password, "name": name})
    assert r.status_code == 201, r.text
    r = await client.post("/auth/login", data={"username": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}, r


@pytest.fixture
def make_user(client):
    async def _make(email: str = "user@example.com", **kw):
        headers, _ = await register_and_login(client, email, **kw)
        return headers

    return _make


# --------------------------------------------------------------------------- fixture condivise
@pytest.fixture
def ingest(monkeypatch):
    """Sostituisce inject_document/inject_faq: niente OpenAI/Qdrant veri.

    Un file che contiene BOOM scrive qualcosa e poi fallisce. `state["during"]`, se impostata, viene
    chiamata a meta' indicizzazione (in un thread). `state["calls"]` registra le chiamate.
    """
    from backend.app.core import document_service

    state = {"calls": [], "during": None}

    def make(kind, path_arg):
        def fake(**kw):
            content = Path(kw[path_arg]).read_bytes()
            state["calls"].append((kind, kw["doc_name"], kw["doc_id"], kw["company_id"]))
            assert kw["replace_previous"] is False   # la vecchia versione la toglie il servizio, a lavoro finito
            kw["qdrant"].points[(kw["company_id"], kw["doc_id"], kw["revision"])] = 3
            if state["during"]:
                state["during"]()
            if b"BOOM" in content:
                raise RuntimeError("embedding failed: secret internal detail at C:/server/path")
            return 3

        return fake

    monkeypatch.setattr(document_service, "inject_document", make("document", "document_path"))
    monkeypatch.setattr(document_service, "inject_faq", make("faq", "faq_path"))
    return state


@pytest.fixture
def rag(monkeypatch):
    """Sostituisce answer_question: registra le chiamate e risponde con un risultato finto."""
    from backend.app.api.routes import chat as chat_module
    from backend.app.core.generation import GenerationResult

    source = {"index": 1, "doc_name": "ZX-200 User Manual", "source_type": "document", "doc_type": "manual",
              "category": None, "page": 1, "chunk_index": 0, "score": 0.0651}
    calls = []
    behavior = {"error": None, "question": None}

    def fake(query, history, deps):
        calls.append({"query": query, "history": list(history), "deps": deps})
        if behavior["error"]:
            raise behavior["error"]
        question = behavior["question"] or query   # il guardrail puo' mascherare la domanda
        return GenerationResult(
            answer=f"Answer to: {question} [1]", sources=[source], context="ctx",
            retrieved=[source, {**source, "index": 2}], question=question,
        )

    monkeypatch.setattr(chat_module, "answer_question", fake)
    fake.calls, fake.behavior = calls, behavior
    return fake
