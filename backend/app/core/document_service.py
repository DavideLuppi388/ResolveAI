"""Gestione dei documenti: Postgres (fonte di verita') + Qdrant (chunk derivati).

Ciclo di vita di un documento:
    processing -> ready     (indicizzazione riuscita)
               -> failed    (primo caricamento non riuscito: errore in documents.error)

Aggiornare un documento che funziona e' sicuro: la nuova versione si scrive ACCANTO alla vecchia
(una "revisione" a parte in Qdrant, un file a parte su disco) e la sostituisce solo se riesce.
Se fallisce, il documento torna `ready` con la versione precedente e `error` spiega cosa e' successo.

`documents.id` e' il `doc_id` nel payload dei punti Qdrant. Il commit dello stato "processing"
avviene PRIMA dell'indicizzazione, cosi' chi guarda il DB lo vede subito.

Concorrenza: lock "advisory" di Postgres (si liberano a commit/rollback), sempre presi in
quest'ordine: azienda (condiviso; esclusivo solo per cancellarla) -> nome -> documento. Cosi'
cancellare un documento o un'azienda mentre e' in indicizzazione non lascia chunk orfani.
"""

import asyncio
import logging
import shutil
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastembed import SparseTextEmbedding
from openai import OpenAI, OpenAIError
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse

from backend.app.core.config import REPO_ROOT
from backend.app.core.Rag_injection import IngestionError, _file_hash, inject_document, inject_faq
from backend.database.postgresql.models import Document, DocumentSourceType, DocumentStatus
from backend.database.postgresql.session import async_session_factory
from backend.database.postgresql.unit_of_work import PostgreSQLUnitOfWork
from backend.database.qdrant.qdrant_database import Qdrant

logger = logging.getLogger(__name__)

# Un documento "processing" da piu' di cosi' e' considerato bloccato (server riavviato a meta'):
# si puo' rilanciare l'indicizzazione.
PROCESSING_TIMEOUT = timedelta(minutes=15)


class DocumentBusyError(Exception):
    """Il documento e' gia' in indicizzazione."""


class VectorStoreUnavailable(Exception):
    """Qdrant non risponde."""


@dataclass
class IngestionDeps:
    """Tutto cio' che serve per scrivere in Qdrant."""

    qdrant: Qdrant
    openai_client: OpenAI
    bm25_for: Callable[[str], SparseTextEmbedding]   # lingua dell'azienda -> modello BM25
    collection_name: str
    emb_model: str
    emb_dim: int
    # originali: <upload_dir>/<company_id>/<document_id>.<revisione>.<ext>
    upload_dir: Path = REPO_ROOT / "data" / "uploads"


@dataclass(frozen=True)
class PendingVersion:
    """Una versione registrata ma non ancora indicizzata."""

    revision: str
    path: Path             # copia dell'originale di QUESTA versione
    fields: dict           # metadati da applicare al documento se l'indicizzazione riesce
    uploaded_by: uuid.UUID | None
    keeps_previous: bool   # c'e' una versione funzionante da conservare se questa fallisce


# --------------------------------------------------------------------------- #
# File originali
# --------------------------------------------------------------------------- #
def original_path(upload_dir: Path, file_path: str) -> Path:
    """Dove si trova l'originale salvato in `documents.file_path`.

    Il percorso e' relativo a `upload_dir`; le righe scritte in passato contengono invece un
    percorso relativo alla root del repository (anche con le barre di Windows).
    """
    path = Path(file_path.replace("\\", "/"))
    if path.is_absolute():
        return path
    candidate = upload_dir / path
    if candidate.is_file():
        return candidate
    legacy = REPO_ROOT / path
    return legacy if legacy.is_file() else candidate


def remove_originals(
    upload_dir: Path, company_id: uuid.UUID, document_id: uuid.UUID, keep: Path | None = None
) -> None:
    """Cancella le copie su disco di un documento (tutte le versioni), tranne `keep`."""
    for file in (upload_dir / str(company_id)).glob(f"{document_id}.*"):
        if keep is None or file.resolve() != keep.resolve():
            file.unlink(missing_ok=True)


def _store_original(
    source: Path, upload_dir: Path, company_id: uuid.UUID, document_id: uuid.UUID, revision: str
) -> Path:
    destination = upload_dir / str(company_id) / f"{document_id}.{revision}{source.suffix.lower()}"
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)
    return destination


def _relative(upload_dir: Path, path: Path) -> str:
    return path.relative_to(upload_dir).as_posix()


def error_message(error: Exception) -> str:
    """Messaggio per l'utente: spiega il problema senza dettagli interni o percorsi del server.
    I dettagli completi restano nel log."""
    if isinstance(error, IngestionError):
        return str(error)
    if isinstance(error, OpenAIError):
        return "The AI service was unavailable while indexing. Try again in a few minutes."
    if isinstance(error, (ResponseHandlingException, UnexpectedResponse, ConnectionError)):
        return "The search database was unavailable while indexing. Try again in a few minutes."
    return "The file could not be read: it may be damaged, password protected or in an unsupported format."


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
    """Cancella chunk (Qdrant), riga (Postgres) e file originali, in quest'ordine.

    Se Qdrant fallisce la riga resta: nessun documento "fantasma" senza traccia nel DB.
    Se il documento e' in indicizzazione, quella si accorge della cancellazione e ripulisce.
    """
    document = await _locked_document(uow, company_id, document_id)
    if document is None:
        await uow.commit()
        return False

    await asyncio.to_thread(
        deps.qdrant.delete_by_doc_id, deps.collection_name, str(document_id), str(company_id)
    )
    await uow.documents.delete(document)
    await uow.commit()
    remove_originals(deps.upload_dir, company_id, document_id)
    return True


# --------------------------------------------------------------------------- #
# Fase 1: registrazione
# --------------------------------------------------------------------------- #
async def register_document(
    uow: PostgreSQLUnitOfWork,
    deps: IngestionDeps,
    source_type: DocumentSourceType,
    *,
    company_id: uuid.UUID,
    path: str,
    doc_name: str,
    doc_type: str,
    date: str,
    language: str | None = None,
    uploaded_by: uuid.UUID | None = None,
    force: bool = False,
    original_filename: str | None = None,
) -> tuple[Document, PendingVersion | None]:
    """Fase 1 (veloce): valida, crea/aggiorna la riga, salva l'originale, stato `processing`, commit.

    `original_filename`: nome del file come lo ha caricato l'utente (default: nome di `path`, che per
    un upload e' un temporaneo casuale).
    Ritorna (documento, versione da indicizzare). `None` = file e metadati invariati e chunk gia'
    in Qdrant: niente da fare. La fase 2 (lenta: embedding OpenAI) e' `index_document`.
    """
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(f"File not found: {path}")
    try:
        doc_date = datetime.strptime(date, "%Y-%m-%d").date()
    except ValueError as e:
        raise IngestionError(f"'date' must be in YYYY-MM-DD format, got '{date}'.") from e

    await uow.lock_company(company_id, shared=True)
    company = await uow.companies.get_by_id(company_id)
    if company is None:
        raise ValueError(f"Company {company_id} does not exist.")
    # Due caricamenti con lo stesso nome vanno uno alla volta (il secondo vedra' "processing").
    await uow.lock(f"document-name:{company_id}:{doc_name}")

    fields: dict[str, Any] = dict(
        source_type=source_type, doc_type=doc_type, language=language or company.language,
        doc_date=doc_date, original_filename=original_filename or source.name,
        content_hash=_file_hash(source),
    )

    document = await uow.documents.get_by_name(company_id=company_id, name=doc_name)
    if document is not None:
        await uow.lock(f"document:{document.id}")
        document = await uow.documents.get(company_id=company_id, document_id=document.id)

    keeps_previous = False
    if document is None:
        document = await uow.documents.create(
            company_id=company_id, name=doc_name, uploaded_by=uploaded_by, **fields
        )
    else:
        if document.status == DocumentStatus.PROCESSING and (
            datetime.now(UTC) - document.updated_at < PROCESSING_TIMEOUT
        ):
            raise DocumentBusyError(f"Document '{doc_name}' is already being processed.")
        unchanged = document.status == DocumentStatus.READY and all(
            getattr(document, k) == v for k, v in fields.items() if k != "original_filename"
        )
        if unchanged and not force:
            # Postgres dice "ready", ma Qdrant puo' essere stato svuotato o cancellato:
            # si salta solo se i chunk sono davvero presenti.
            try:
                in_qdrant = await asyncio.to_thread(
                    deps.qdrant.count_by_doc_id, deps.collection_name, str(document.id), str(company_id)
                )
            except Exception as e:
                raise VectorStoreUnavailable("The search database is unavailable. Try again later.") from e
            if in_qdrant == document.chunk_count:
                logger.info("Document '%s' unchanged (same hash and metadata): skipped.", doc_name)
                await uow.documents.update_fields(document, error=None)
                await uow.commit()
                return document, None
            logger.warning(
                "Document '%s' is 'ready' in Postgres but Qdrant has %d/%d chunks: re-ingesting.",
                doc_name, in_qdrant, document.chunk_count,
            )
        keeps_previous = bool(
            document.chunk_count
            and document.file_path
            and original_path(deps.upload_dir, document.file_path).is_file()
        )

    revision = uuid.uuid4().hex[:12]
    stored = await asyncio.to_thread(
        _store_original, source, deps.upload_dir, company_id, document.id, revision
    )
    if not keeps_previous:   # niente da conservare: il documento descrive subito il nuovo file
        await uow.documents.update_fields(
            document, uploaded_by=uploaded_by, file_path=_relative(deps.upload_dir, stored), **fields
        )
    await uow.documents.mark_processing(document)
    await uow.commit()  # lo stato "processing" e' visibile subito
    return document, PendingVersion(revision, stored, fields, uploaded_by, keeps_previous)


# --------------------------------------------------------------------------- #
# Fase 2: indicizzazione
# --------------------------------------------------------------------------- #
async def index_document(
    uow: PostgreSQLUnitOfWork, deps: IngestionDeps, document: Document, pending: PendingVersion
) -> Document | None:
    """Fase 2 (lenta): scrive i chunk della nuova versione in Qdrant, poi la rende quella attiva.

    Ritorna il documento, o None se nel frattempo e' stato cancellato (e non resta nulla).
    Se fallisce rilancia l'errore, dopo aver ripristinato lo stato.
    """
    company_id, document_id, name = document.company_id, document.id, document.name
    await uow.commit()  # nessuna transazione aperta durante il lavoro lungo
    meta = pending.fields
    try:
        common = _common(deps, company_id, meta["language"])
        common.update(
            doc_name=name, language=meta["language"], date=meta["doc_date"].isoformat(),
            doc_id=str(document_id), revision=pending.revision, replace_previous=False,
        )
        if meta["source_type"] == DocumentSourceType.FAQ:
            chunk_count = await asyncio.to_thread(inject_faq, faq_path=str(pending.path), **common)
        else:
            chunk_count = await asyncio.to_thread(
                inject_document, document_path=str(pending.path), doc_type=meta["doc_type"], **common
            )
        return await _activate(uow, deps, company_id, document_id, pending, chunk_count)
    except Exception as e:
        logger.exception("Ingestion of '%s' failed.", name)
        await _discard(uow, deps, company_id, document_id, pending, e)
        raise


async def run_indexing(
    deps: IngestionDeps, company_id: uuid.UUID, document_id: uuid.UUID, pending: PendingVersion
) -> None:
    """Per BackgroundTasks: la sessione della richiesta e' gia' chiusa, ne apre una propria.
    Non solleva mai: l'esito sta in `documents.status` / `documents.error`."""
    try:
        async with async_session_factory() as session:
            uow = PostgreSQLUnitOfWork(session)
            document = await uow.documents.get(company_id=company_id, document_id=document_id)
            if document is None:   # cancellato prima di cominciare
                remove_originals(deps.upload_dir, company_id, document_id)
                return
            await index_document(uow, deps, document, pending)
    except Exception:  # noqa: BLE001 - gia' registrato nel log e nello stato del documento
        logger.debug("Background indexing of %s ended with an error.", document_id)


# --------------------------------------------------------------------------- #
# Internals
# --------------------------------------------------------------------------- #
async def _ingest(uow, deps, source_type, **kwargs) -> Document:
    """Registra e poi indicizza nella stessa chiamata (script, test, import da riga di comando)."""
    document, pending = await register_document(uow, deps, source_type, **kwargs)
    if pending is not None:
        await index_document(uow, deps, document, pending)
    return document


async def _locked_document(
    uow: PostgreSQLUnitOfWork, company_id: uuid.UUID, document_id: uuid.UUID
) -> Document | None:
    """Prende i lock e rilegge il documento: None se non esiste (piu')."""
    await uow.lock_company(company_id, shared=True)
    await uow.lock(f"document:{document_id}")
    return await uow.documents.get(company_id=company_id, document_id=document_id)


async def _activate(
    uow: PostgreSQLUnitOfWork,
    deps: IngestionDeps,
    company_id: uuid.UUID,
    document_id: uuid.UUID,
    pending: PendingVersion,
    chunk_count: int,
) -> Document | None:
    """La nuova versione e' scritta per intero: diventa quella attiva e le precedenti spariscono."""
    document = await _locked_document(uow, company_id, document_id)
    if document is None:
        # Cancellato mentre si indicizzava: via anche i chunk appena scritti.
        await asyncio.to_thread(
            deps.qdrant.delete_by_doc_id, deps.collection_name, str(document_id), str(company_id)
        )
        remove_originals(deps.upload_dir, company_id, document_id)
        await uow.commit()
        logger.info("Document %s was deleted while being indexed: removed its chunks.", document_id)
        return None
    await asyncio.to_thread(
        deps.qdrant.delete_other_revisions,
        deps.collection_name, str(document_id), str(company_id), pending.revision,
    )
    await uow.documents.update_fields(
        document,
        uploaded_by=pending.uploaded_by,
        file_path=_relative(deps.upload_dir, pending.path),
        **pending.fields,
    )
    await uow.documents.mark_ready(document, chunk_count=chunk_count)
    await uow.commit()
    remove_originals(deps.upload_dir, company_id, document_id, keep=pending.path)
    return document


async def _discard(
    uow: PostgreSQLUnitOfWork,
    deps: IngestionDeps,
    company_id: uuid.UUID,
    document_id: uuid.UUID,
    pending: PendingVersion,
    error: Exception,
) -> None:
    """La nuova versione e' fallita: la si toglie e si ripristina lo stato del documento."""
    await uow.rollback()
    try:
        await asyncio.to_thread(
            deps.qdrant.delete_revision,
            deps.collection_name, str(document_id), str(company_id), pending.revision,
        )
    except Exception:  # noqa: BLE001 - Qdrant giu': i resti spariscono alla prossima indicizzazione riuscita
        logger.warning("Could not remove the failed revision of document %s from Qdrant.", document_id)

    document = await _locked_document(uow, company_id, document_id)
    if document is None:
        remove_originals(deps.upload_dir, company_id, document_id)
    elif pending.keeps_previous:
        pending.path.unlink(missing_ok=True)
        await uow.documents.mark_update_failed(
            document, error=f"Update failed. {error_message(error)} The previous version is still in use."
        )
    else:
        await uow.documents.mark_failed(document, error=error_message(error))
    await uow.commit()


def _common(deps: IngestionDeps, company_id: uuid.UUID, language: str) -> dict:
    return dict(
        qdrant=deps.qdrant,
        collection_name=deps.collection_name,
        company_id=str(company_id),  # in Qdrant il company_id e' l'UUID di Postgres, come stringa
        openai_client=deps.openai_client,
        openai_model=deps.emb_model,
        emb_dim=deps.emb_dim,
        bm25_model=deps.bm25_for(language),
    )
