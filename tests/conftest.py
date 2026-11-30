"""Fixture comuni. I test usano il database `resolveai_test` (stesso container Postgres):
mai quello di sviluppo. Servono `docker compose up -d postgres`."""

import os
import subprocess
import sys
from pathlib import Path

# --- ambiente di test: DEVE essere impostato prima di importare qualsiasi modulo `backend` ---
TEST_DB = "resolveai_test"
ADMIN_URL = "postgresql://postgres:postgres@localhost:5433/postgres"
os.environ.update(
    DATABASE_URL=f"postgresql+asyncpg://postgres:postgres@localhost:5433/{TEST_DB}",
    JWT_SECRET="test-secret-test-secret-test-secret-123456",
    OPENAI_API_KEY="test-key",
    QDRANT_URL="http://localhost:6333",
    REDIS_URL="redis://localhost:6379/0",
    USE_GUARDRAILS="false",
)
ROOT = Path(__file__).resolve().parents[1]
os.environ["UPLOAD_DIR"] = str(ROOT / "data" / "test_uploads")

import asyncpg  # noqa: E402
import httpx  # noqa: E402
import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from sqlalchemy import text  # noqa: E402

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
    """Conta i punti per (company_id, doc_id), come farebbe Qdrant."""

    def __init__(self):
        self.points: dict[tuple[str, str], int] = {}

    def count_by_doc_id(self, collection_name, doc_id, company_id):
        return self.points.get((company_id, doc_id), 0)

    def delete_by_doc_id(self, collection_name, doc_id, company_id):
        self.points.pop((company_id, doc_id), None)

    def delete_by_company(self, collection_name, company_id):
        for key in [k for k in self.points if k[0] == company_id]:
            del self.points[key]


class FakeRedis:
    """Registra quali aziende hanno avuto la cache cancellata."""

    def __init__(self):
        self.cleared: list[str] = []

    def delete_company_cache(self, company_id):
        self.cleared.append(company_id)
        return 0


class FakeState:
    """Sostituisce AppState: nei test non si chiamano OpenAI, Qdrant o Redis veri."""

    def __init__(self, upload_dir):
        self.qdrant = FakeQdrant()
        self.redis = FakeRedis()
        self.upload_dir = upload_dir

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
    """Sostituisce inject_document/inject_faq: niente OpenAI/Qdrant veri. Un file che contiene
    BOOM fa fallire l'indicizzazione. Registra le chiamate."""
    from pathlib import Path

    from backend.app.core import document_service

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


@pytest.fixture
def rag(monkeypatch):
    """Sostituisce answer_question: registra le chiamate e risponde con un risultato finto."""
    from backend.app.api.routes import chat as chat_module
    from backend.app.core.generation import GenerationResult

    source = {"index": 1, "doc_name": "ZX-200 User Manual", "source_type": "document", "doc_type": "manual",
              "category": None, "page": 1, "chunk_index": 0, "score": 0.0651}
    calls = []
    behavior = {"error": None}

    def fake(query, history, deps):
        calls.append({"query": query, "history": list(history), "deps": deps})
        if behavior["error"]:
            raise behavior["error"]
        return GenerationResult(
            answer=f"Answer to: {query} [1]", sources=[source], context="ctx",
            retrieved=[source, {**source, "index": 2}],
        )

    monkeypatch.setattr(chat_module, "answer_question", fake)
    fake.calls, fake.behavior = calls, behavior
    return fake
