from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import CheckConstraint, DateTime, Enum, ForeignKey, Integer, SmallInteger, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database.postgresql.models.base import Base
from backend.database.postgresql.models.enums import MessageRole, enum_values

if TYPE_CHECKING:
    from backend.database.postgresql.models.conversation import Conversation


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        CheckConstraint("feedback IN (-1, 1)", name="ck_messages_feedback"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role: Mapped[MessageRole] = mapped_column(
        Enum(MessageRole, name="message_role", native_enum=False, values_callable=enum_values),
        nullable=False,
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)

    # Fonti citate nella risposta ([1], [2]): GenerationResult.sources
    citations: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB, nullable=True)
    # Tutti i chunk recuperati (citati o no), per debug e valutazione: GenerationResult.retrieved
    retrieved: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB, nullable=True)
    model: Mapped[str | None] = mapped_column(String(64), nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Nome del guardrail che ha bloccato la domanda (se bloccata), es. "Off Topic Prompts"
    blocked_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Voto dell'utente alla risposta: 1 = pollice su, -1 = pollice giu'
    feedback: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)

    # clock_timestamp() e non now(): now() e' l'inizio della transazione, quindi domanda e risposta
    # salvate insieme avrebbero lo stesso istante e l'ordine della cronologia sarebbe casuale.
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp(), nullable=False
    )

    conversation: Mapped["Conversation"] = relationship(back_populates="messages")
