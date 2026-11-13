from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database.postgresql.models.base import Base
from backend.database.postgresql.models.enums import DocumentSourceType, DocumentStatus, enum_values

if TYPE_CHECKING:
    from backend.database.postgresql.models.company import Company


class Document(Base):
    """Un documento o un file di FAQ di un'azienda.

    Postgres e' la fonte di verita'; i chunk in Qdrant ne sono derivati.
    `id` e' il `doc_id` nel payload dei punti Qdrant (company_id + doc_id li identificano).
    """

    __tablename__ = "documents"
    __table_args__ = (UniqueConstraint("company_id", "name", name="uq_documents_company_name"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Nome mostrato nelle citazioni (payload `doc_name` in Qdrant)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    source_type: Mapped[DocumentSourceType] = mapped_column(
        Enum(DocumentSourceType, name="document_source_type", native_enum=False, values_callable=enum_values),
        nullable=False,
    )
    doc_type: Mapped[str] = mapped_column(String(64), nullable=False)  # "manual", "agreement", "faq", ...
    language: Mapped[str] = mapped_column(String(8), nullable=False)
    doc_date: Mapped[date] = mapped_column(Date, nullable=False)       # payload `date` / `date_ts`

    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    # Percorso del file originale sul disco (es. data/uploads/<company_id>/<document_id>.pdf)
    file_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    # SHA-256 del file: se non cambia, si puo' saltare la nuova ingestion
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    status: Mapped[DocumentStatus] = mapped_column(
        Enum(DocumentStatus, name="document_status", native_enum=False, values_callable=enum_values),
        nullable=False,
        default=DocumentStatus.PENDING,
        index=True,
    )
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")

    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    company: Mapped["Company"] = relationship(back_populates="documents")
