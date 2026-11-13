"""Gestione dei documenti: Postgres (fonte di verita') + Qdrant (chunk derivati).

Ciclo di vita di un documento:
    pending -> processing -> ready          (ingestion riuscita)
                          -> failed         (errore salvato in documents.error)

`documents.id` e' il `doc_id` nel payload dei punti Qdrant. Il commit dello stato
"processing" avviene PRIMA dell'ingestion, cosi' chi guarda il DB lo vede subito.
"""

import asyncio
import logging
import shutil
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from fastembed import SparseTextEmbedding
from openai import OpenAI

from backend.app.core.Rag_injection import _file_hash, inject_document, inject_faq
from backend.database.postgresql.models import Document, DocumentSourceType, DocumentStatus
from backend.database.postgresql.unit_of_work import PostgreSQLUnitOfWork
from backend.database.qdrant.qdrant_database import Qdrant

logger = logging.getLogger(__name__)


@dataclass
class IngestionDeps:
    """Tutto cio' che serve per scrivere in Qdrant."""

    qdrant: Qdrant
    openai_client: OpenAI
    bm25_model: SparseTextEmbedding
    collection_name: str
    emb_model: str
    emb_dim: int
    upload_dir: Path = Path("data/uploads")  # originali: <upload_dir>/<company_id>/<document_id>.<ext>


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #
async def ingest_document(
    uow: PostgreSQLUnitOfWork,
    deps: IngestionDeps,
    *,
    company_id: uuid.UUID,
    path: str,
    doc_name: str,
    doc_type: str,
    date: str,
    language: str | None = None,
    uploaded_by: uuid.UUID | None = None,
    force: bool = False,
) -> Document:
    """Registra e indicizza un PDF / DOCX / TXT. Stesso nome nella stessa azienda = nuova versione."""
    return await _ingest(
        uow, deps, DocumentSourceType.DOCUMENT,
        company_id=company_id, path=path, doc_name=doc_name, doc_type=doc_type,
        date=date, language=language, uploaded_by=uploaded_by, force=force,
    )


async def ingest_faq(
    uow: PostgreSQLUnitOfWork,
    deps: IngestionDeps,
    *,
    company_id: uuid.UUID,
    path: str,
    doc_name: str,
    date: str,
    language: str | None = None,
    uploaded_by: uuid.UUID | None = None,
    force: bool = False,
) -> Document:
    """Registra e indicizza un CSV di FAQ (question, answer, category)."""
    return await _ingest(
        uow, deps, DocumentSourceType.FAQ,
        company_id=company_id, path=path, doc_name=doc_name, doc_type="faq",
        date=date, language=language, uploaded_by=uploaded_by, force=force,
    )


async def delete_document(
    uow: PostgreSQLUnitOfWork,
    deps: IngestionDeps,
    *,
    company_id: uuid.UUID,
    document_id: uuid.UUID,
) -> bool:
    """Cancella chunk (Qdrant), file originale e riga (Postgres), in quest'ordine.

    Se Qdrant fallisce la riga resta: nessun documento "fantasma" senza traccia nel DB.
    """
    document = await uow.documents.get(company_id=company_id, document_id=document_id)
    if document is None:
        return False

    await asyncio.to_thread(
        deps.qdrant.delete_by_doc_id, deps.collection_name, str(document.id), str(company_id)
    )
    if document.file_path:
        Path(document.file_path).unlink(missing_ok=True)
    await uow.documents.delete(document)
    await uow.commit()
    return True


# --------------------------------------------------------------------------- #
# Internals
# --------------------------------------------------------------------------- #
async def _ingest(
    uow: PostgreSQLUnitOfWork,
    deps: IngestionDeps,
    source_type: DocumentSourceType,
    *,
    company_id: uuid.UUID,
    path: str,
    doc_name: str,
    doc_type: str,
    date: str,
    language: str | None,
    uploaded_by: uuid.UUID | None,
    force: bool,
) -> Document:
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(f"File not found: {path}")

    company = await uow.companies.get_by_id(company_id)
    if company is None:
        raise ValueError(f"Company {company_id} does not exist.")

    try:
        doc_date = datetime.strptime(date, "%Y-%m-%d").date()
    except ValueError as e:
        raise ValueError(f"'date' must be in YYYY-MM-DD format, got '{date}'.") from e

    language = language or company.language
    content_hash = _file_hash(source)
    fields = dict(
        source_type=source_type, doc_type=doc_type, language=language, doc_date=doc_date,
        original_filename=source.name, content_hash=content_hash,
    )

    document = await uow.documents.get_by_name(company_id=company_id, name=doc_name)
    if document is None:
        document = await uow.documents.create(
            company_id=company_id, name=doc_name, uploaded_by=uploaded_by, **fields
        )
    else:
        unchanged = document.status == DocumentStatus.READY and all(
            getattr(document, k) == v for k, v in fields.items() if k != "original_filename"
        )
        if unchanged and not force:
            # Postgres dice "ready", ma Qdrant puo' essere stato svuotato o cancellato:
            # si salta solo se i chunk sono davvero presenti.
            in_qdrant = await asyncio.to_thread(
                deps.qdrant.count_by_doc_id, deps.collection_name, str(document.id), str(company_id)
            )
            if in_qdrant == document.chunk_count:
                logger.info("Document '%s' unchanged (same hash and metadata): skipped.", doc_name)
                return document
            logger.warning(
                "Document '%s' is 'ready' in Postgres but Qdrant has %d/%d chunks: re-ingesting.",
                doc_name, in_qdrant, document.chunk_count,
            )
        await uow.documents.update_fields(document, uploaded_by=uploaded_by, **fields)

    document.file_path = await asyncio.to_thread(_store_original, source, deps.upload_dir, document)
    await uow.documents.mark_processing(document)
    await uow.commit()  # lo stato "processing" e' visibile subito

    try:
        if source_type == DocumentSourceType.FAQ:
            chunk_count = await asyncio.to_thread(
                inject_faq,
                faq_path=str(source), doc_name=doc_name, language=language, date=date,
                doc_id=str(document.id), **_common(deps, company_id),
            )
        else:
            chunk_count = await asyncio.to_thread(
                inject_document,
                document_path=str(source), doc_name=doc_name, doc_type=doc_type,
                language=language, date=date, doc_id=str(document.id), **_common(deps, company_id),
            )
    except Exception as e:
        logger.exception("Ingestion of '%s' failed.", doc_name)
        await uow.documents.mark_failed(document, error=f"{type(e).__name__}: {e}")
        await uow.commit()
        raise

    await uow.documents.mark_ready(document, chunk_count=chunk_count)
    await uow.commit()
    return document


def _common(deps: IngestionDeps, company_id: uuid.UUID) -> dict:
    return dict(
        qdrant=deps.qdrant,
        collection_name=deps.collection_name,
        company_id=str(company_id),  # in Qdrant il company_id e' l'UUID di Postgres, come stringa
        openai_client=deps.openai_client,
        openai_model=deps.emb_model,
        emb_dim=deps.emb_dim,
        bm25_model=deps.bm25_model,
    )


def _store_original(source: Path, upload_dir: Path, document: Document) -> str:
    """Copia il file caricato in <upload_dir>/<company_id>/<document_id>.<ext>."""
    destination = upload_dir / str(document.company_id) / f"{document.id}{source.suffix.lower()}"
    destination.parent.mkdir(parents=True, exist_ok=True)
    if source.resolve() != destination.resolve():
        shutil.copy2(source, destination)
    return str(destination)
