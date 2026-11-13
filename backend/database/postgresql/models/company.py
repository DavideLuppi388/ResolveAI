from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import Boolean, DateTime, String, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database.postgresql.models.base import Base

if TYPE_CHECKING:
    from backend.database.postgresql.models.company_member import CompanyMember
    from backend.database.postgresql.models.conversation import Conversation
    from backend.database.postgresql.models.document import Document


class Company(Base):
    """Un'azienda (tenant). Il suo `id` e' il `company_id` usato in Qdrant (payload) e Redis (chiavi)."""

    __tablename__ = "companies"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # Identificatore leggibile (URL, selezione azienda nel frontend). Non e' la chiave di Qdrant.
    slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    # Lingua dei documenti: sceglie anche il modello BM25 (stemming/stopword) in ingestion e retrieval.
    language: Mapped[str] = mapped_column(String(8), nullable=False, default="en", server_default="en")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    # Impostazioni per-azienda (top_k, soglie, prompt, ...) senza una migration per ognuna.
    settings: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    documents: Mapped[list["Document"]] = relationship(
        back_populates="company", cascade="all, delete-orphan"
    )
    members: Mapped[list["CompanyMember"]] = relationship(
        back_populates="company", cascade="all, delete-orphan"
    )
    conversations: Mapped[list["Conversation"]] = relationship(
        back_populates="company", cascade="all, delete-orphan"
    )
