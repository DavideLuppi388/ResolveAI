"""Client condivisi dell'applicazione, creati una volta allo startup (non a ogni richiesta)."""

import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path

from fastembed import SparseTextEmbedding
from openai import OpenAI

from backend.app.core.config import settings
from backend.app.core.document_service import IngestionDeps
from backend.app.core.generation import RagDeps
from backend.app.core.input_guard import InputGuard
from backend.app.core.rate_limit import RateLimiter
from backend.database.qdrant.qdrant_database import Qdrant
from backend.database.redis.redis_database import Redis

logger = logging.getLogger(__name__)

# companies.language -> lingua BM25 (stemming/stopword). Ingestion e retrieval DEVONO usare la stessa.
BM25_LANGUAGES = {"en": "english", "it": "italian"}


@dataclass
class AppState:
    qdrant: Qdrant
    redis: Redis
    openai_client: OpenAI
    input_guard: InputGuard | None = None    # guardrails sulla domanda (None = disattivati)
    _bm25: dict[str, SparseTextEmbedding] = field(default_factory=dict)
    _bm25_lock: threading.Lock = field(default_factory=threading.Lock)

    @property
    def rate_limiter(self) -> RateLimiter:
        return RateLimiter(self.redis)

    def bm25(self, language: str) -> SparseTextEmbedding:
        """Modello BM25 per la lingua dell'azienda, caricato al primo uso."""
        bm25_language = BM25_LANGUAGES.get(language)
        if bm25_language is None:
            raise ValueError(f"Unsupported company language '{language}'. Supported: {list(BM25_LANGUAGES)}")
        with self._bm25_lock:
            if bm25_language not in self._bm25:
                logger.info("Loading BM25 model (%s)...", bm25_language)
                self._bm25[bm25_language] = SparseTextEmbedding(
                    model_name="Qdrant/bm25", language=bm25_language
                )
            return self._bm25[bm25_language]

    def ingestion_deps(self) -> IngestionDeps:
        return IngestionDeps(
            qdrant=self.qdrant,
            openai_client=self.openai_client,
            bm25_for=self.bm25,
            collection_name=settings.collection_name,
            emb_model=settings.emb_model,
            emb_dim=settings.emb_dim,
            upload_dir=Path(settings.upload_dir),
        )

    def rag_deps(
        self,
        *,
        company_id: str,
        language: str,
        company_name: str = "",
        company_documents: list[str] | None = None,
    ) -> RagDeps:
        return RagDeps(
            redis=self.redis,
            qdrant=self.qdrant,
            openai_client=self.openai_client,
            llm_client=self.openai_client,
            input_guard=self.input_guard,
            company_name=company_name,
            company_documents=company_documents or [],
            collection_name=settings.collection_name,
            company_id=company_id,
            emb_model=settings.emb_model,
            bm25_model=self.bm25(language),
            llm_model=settings.llm_model,
            top_k=settings.top_k,
        )


def build_state() -> AppState:
    openai_client = OpenAI(api_key=settings.openai_api_key)
    return AppState(
        qdrant=Qdrant(url=settings.qdrant_url),
        redis=Redis(url=settings.redis_url),
        openai_client=openai_client,
        input_guard=InputGuard(settings.guardrails_config, openai_client) if settings.use_guardrails else None,
    )
