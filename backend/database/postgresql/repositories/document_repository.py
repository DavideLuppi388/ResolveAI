import uuid
from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database.postgresql.models import Document, DocumentSourceType, DocumentStatus
from backend.database.postgresql.repositories.base import BaseRepository


# Repository per i documenti e le FAQ (fonte di verita' di cio' che sta in Qdrant).
# Ogni query e' filtrata per company_id: un'azienda non vede mai i documenti di un'altra.
class DocumentRepository(BaseRepository):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session)

    async def create(
        self,
        *,
        company_id: uuid.UUID,
        name: str,
        source_type: DocumentSourceType,
        doc_type: str,
        language: str,
        doc_date: date,
        original_filename: str,
        content_hash: str,
        file_path: str | None = None,
        uploaded_by: uuid.UUID | None = None,
    ) -> Document:
        document = Document(
            company_id=company_id,
            name=name,
            source_type=source_type,
            doc_type=doc_type,
            language=language,
            doc_date=doc_date,
            original_filename=original_filename,
            content_hash=content_hash,
            file_path=file_path,
            uploaded_by=uploaded_by,
            status=DocumentStatus.PENDING,
        )
        self._session.add(document)
        await self._session.flush()
        await self._session.refresh(document)
        return document

    # populate_existing: si rilegge sempre dal database, anche se la sessione ha gia' l'oggetto
    # (dopo aver preso un lock lo stato puo' essere cambiato).
    async def get(self, *, company_id: uuid.UUID, document_id: uuid.UUID) -> Document | None:
        result = await self._session.execute(
            select(Document)
            .where(Document.id == document_id, Document.company_id == company_id)
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    async def get_by_name(self, *, company_id: uuid.UUID, name: str) -> Document | None:
        result = await self._session.execute(
            select(Document)
            .where(Document.company_id == company_id, Document.name == name)
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    async def list_by_company(
        self, company_id: uuid.UUID, *, status: DocumentStatus | None = None
    ) -> list[Document]:
        query = select(Document).where(Document.company_id == company_id)
        if status is not None:
            query = query.where(Document.status == status)
        result = await self._session.execute(query.order_by(Document.created_at.desc()))
        return list(result.scalars().all())

    # Aggiorna i metadati di un documento esistente (nuova versione dello stesso nome).
    async def update_fields(self, document: Document, **fields) -> Document:
        for key, value in fields.items():
            if not hasattr(document, key):
                raise AttributeError(f"Document has no field '{key}'")
            setattr(document, key, value)
        await self._flush_and_refresh(document)
        return document

    # `updated_at` ha onupdate: dopo un UPDATE SQLAlchemy lo marca scaduto e rileggerlo fuori da
    # un await (es. serializzando la risposta) darebbe MissingGreenlet. Si ricarica qui.
    async def _flush_and_refresh(self, document: Document) -> None:
        await self._session.flush()
        await self._session.refresh(document)

    # --- ciclo di vita dell'ingestion ----------------------------------------
    async def mark_processing(self, document: Document) -> Document:
        document.status = DocumentStatus.PROCESSING
        document.error = None
        await self._flush_and_refresh(document)
        return document

    async def mark_ready(self, document: Document, *, chunk_count: int) -> Document:
        document.status = DocumentStatus.READY
        document.chunk_count = chunk_count
        document.error = None
        await self._flush_and_refresh(document)
        return document

    async def mark_failed(self, document: Document, *, error: str) -> Document:
        document.status = DocumentStatus.FAILED
        document.error = error[:2000]
        await self._flush_and_refresh(document)
        return document

    # La nuova versione e' fallita ma la precedente funziona: resta `ready`, con l'avviso.
    async def mark_update_failed(self, document: Document, *, error: str) -> Document:
        document.status = DocumentStatus.READY
        document.error = error[:2000]
        await self._flush_and_refresh(document)
        return document

    # Da chiamare DOPO aver cancellato i punti in Qdrant.
    async def delete(self, document: Document) -> None:
        await self._session.delete(document)
        await self._session.flush()
