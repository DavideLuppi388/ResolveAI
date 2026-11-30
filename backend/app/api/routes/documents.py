import asyncio
import logging
import uuid
from pathlib import Path, PureWindowsPath
from typing import Literal

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Response,
    UploadFile,
    status,
)
from sqlalchemy.exc import IntegrityError

from backend.app.api.deps import (
    get_current_user,
    get_state,
    get_unit_of_work,
    require_company_staff,
)
from backend.app.core.config import settings
from backend.app.core.document_service import (
    DocumentBusyError,
    VectorStoreUnavailable,
    delete_document,
    original_path,
    register_document,
    run_indexing,
)
from backend.app.core.state import AppState
from backend.app.models.company import Language
from backend.app.models.document import DocumentOut
from backend.database.postgresql.models import Company, Document, DocumentSourceType, User
from backend.database.postgresql.unit_of_work import PostgreSQLUnitOfWork

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/companies/{company_id}/documents", tags=["documents"])

ALLOWED_EXTENSIONS = {
    DocumentSourceType.DOCUMENT: {".pdf", ".docx", ".txt"},
    DocumentSourceType.FAQ: {".csv"},
}
CHUNK = 1024 * 1024


def _require_approved(company: Company) -> None:
    """Un'azienda in attesa di approvazione non accetta documenti: cosi' non ha mai chunk in Qdrant."""
    if not company.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Company not approved yet.")


async def _get_document(uow: PostgreSQLUnitOfWork, company: Company, document_id: uuid.UUID) -> Document:
    # Filtrato per azienda: un documento di un'altra azienda e' semplicemente "non trovato".
    document = await uow.documents.get(company_id=company.id, document_id=document_id)
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found.")
    return document


async def _save_upload(file: UploadFile, destination: Path, max_bytes: int) -> None:
    """Scrive il file a blocchi e si ferma appena supera il limite (niente file enormi in memoria)."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    size = 0
    try:
        with open(destination, "wb") as out:
            while block := await file.read(CHUNK):
                size += len(block)
                if size > max_bytes:
                    raise HTTPException(
                        status.HTTP_413_CONTENT_TOO_LARGE,
                        f"File too large (max {settings.max_upload_mb} MB).",
                    )
                await asyncio.to_thread(out.write, block)
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
    if size == 0:
        destination.unlink(missing_ok=True)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The file is empty.")


# --------------------------------------------------------------------------- #
@router.post("", response_model=DocumentOut, status_code=status.HTTP_202_ACCEPTED)
async def upload_document(
    background: BackgroundTasks,
    file: UploadFile = File(...),
    name: str = Form(min_length=1, max_length=255),
    date: str = Form(description="YYYY-MM-DD"),
    source_type: Literal["document", "faq"] = Form("document"),
    doc_type: str = Form("document", max_length=64),
    language: Language | None = Form(None, description="Default: lingua dell'azienda"),
    company: Company = Depends(require_company_staff),
    user: User = Depends(get_current_user),
    uow: PostgreSQLUnitOfWork = Depends(get_unit_of_work),
    state: AppState = Depends(get_state),
) -> Document:
    """Carica un documento (PDF/DOCX/TXT) o un CSV di FAQ. Risponde subito con `status=processing`:
    l'indicizzazione continua in background, la UI legge lo stato da GET .../documents/{id}.
    Ricaricare lo stesso `name` crea una nuova versione."""
    _require_approved(company)
    name = name.strip()
    if not name:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The document name cannot be blank.")
    doc_type = doc_type.strip() or "document"
    kind = DocumentSourceType(source_type)
    extension = Path(file.filename or "").suffix.lower()
    if extension not in ALLOWED_EXTENSIONS[kind]:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            f"A {kind.value} must be one of: {', '.join(sorted(ALLOWED_EXTENSIONS[kind]))}.",
        )

    deps = state.ingestion_deps()
    # Il nome del file del client non viene mai usato per costruire percorsi: il temporaneo ha un nome casuale.
    temp = deps.upload_dir / "_incoming" / f"{uuid.uuid4().hex}{extension}"
    await _save_upload(file, temp, settings.max_upload_mb * 1024 * 1024)
    try:
        document, pending = await register_document(
            uow, deps, kind,
            company_id=company.id, path=str(temp), doc_name=name,
            doc_type="faq" if kind == DocumentSourceType.FAQ else doc_type,
            date=date, language=language, uploaded_by=user.id,
            # Solo il nome, senza cartelle (anche con separatori Windows): e' un'etichetta, mai un percorso.
            original_filename=PureWindowsPath(file.filename or "").name[:255] or None,
        )
    except (DocumentBusyError, IntegrityError) as e:
        raise HTTPException(status.HTTP_409_CONFLICT, "This document is already being processed.") from e
    except VectorStoreUnavailable as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(e)) from e
    except ValueError as e:   # data non valida (o azienda cancellata nel frattempo)
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from e
    finally:
        temp.unlink(missing_ok=True)   # l'originale e' stato copiato nella cartella del documento

    if pending is not None:
        background.add_task(run_indexing, deps, company.id, document.id, pending)
    return document


@router.get("", response_model=list[DocumentOut])
async def list_documents(
    company: Company = Depends(require_company_staff),
    uow: PostgreSQLUnitOfWork = Depends(get_unit_of_work),
):
    return await uow.documents.list_by_company(company.id)


@router.get("/{document_id}", response_model=DocumentOut)
async def get_document(
    document_id: uuid.UUID,
    company: Company = Depends(require_company_staff),
    uow: PostgreSQLUnitOfWork = Depends(get_unit_of_work),
):
    return await _get_document(uow, company, document_id)


@router.post("/{document_id}/reindex", response_model=DocumentOut, status_code=status.HTTP_202_ACCEPTED)
async def reindex_document(
    document_id: uuid.UUID,
    background: BackgroundTasks,
    company: Company = Depends(require_company_staff),
    user: User = Depends(get_current_user),
    uow: PostgreSQLUnitOfWork = Depends(get_unit_of_work),
    state: AppState = Depends(get_state),
) -> Document:
    """Rifa l'indicizzazione dall'originale gia' salvato (es. dopo un errore o una collection svuotata)."""
    _require_approved(company)
    document = await _get_document(uow, company, document_id)
    deps = state.ingestion_deps()
    stored = original_path(deps.upload_dir, document.file_path) if document.file_path else None
    if stored is None or not stored.is_file():
        raise HTTPException(status.HTTP_409_CONFLICT, "The original file is no longer available: upload it again.")
    try:
        document, pending = await register_document(
            uow, deps, document.source_type,
            company_id=company.id, path=str(stored), doc_name=document.name,
            doc_type=document.doc_type, date=document.doc_date.isoformat(),
            language=document.language, uploaded_by=user.id, force=True,
            original_filename=document.original_filename,   # path e' la copia salvata, non il nome vero
        )
    except DocumentBusyError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from e
    if pending is not None:
        background.add_task(run_indexing, deps, company.id, document.id, pending)
    return document


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_document(
    document_id: uuid.UUID,
    company: Company = Depends(require_company_staff),
    uow: PostgreSQLUnitOfWork = Depends(get_unit_of_work),
    state: AppState = Depends(get_state),
) -> Response:
    """Cancella chunk (Qdrant), file originale e riga (Postgres)."""
    await _get_document(uow, company, document_id)
    try:
        await delete_document(uow, state.ingestion_deps(), company_id=company.id, document_id=document_id)
    except Exception as e:  # noqa: BLE001 - Qdrant non raggiungibile: la riga resta, si puo' riprovare
        logger.exception("Deleting document %s failed", document_id)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Could not delete the document: try again.") from e
    return Response(status_code=status.HTTP_204_NO_CONTENT)
