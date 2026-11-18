import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict

from backend.database.postgresql.models import DocumentSourceType, DocumentStatus


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    source_type: DocumentSourceType
    doc_type: str
    language: str
    doc_date: date
    original_filename: str
    status: DocumentStatus      # la UI fa polling finche' non e' `ready` o `failed`
    error: str | None
    chunk_count: int
    uploaded_by: uuid.UUID | None
    created_at: datetime
    updated_at: datetime
