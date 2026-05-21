from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING
from typing import Any

from sqlalchemy import DateTime, Enum, ForeignKey, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database.postgresql.models.base import Base
from database.postgresql.models.enums import MessageRole

if TYPE_CHECKING:
    from database.postgresql.models.conversation import Conversation


class Message(Base):
    __tablename__ = "messages"
    #id univoco per il messaggio
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    #id della conversazione a cui il messaggio appartiene
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    #ruolo del messaggio (USER, ASSISTANT, SYSTEM)
    role: Mapped[MessageRole] = mapped_column(
        Enum(MessageRole, name="message_role", native_enum=False),
        nullable=False,
    )
    #contenuto del messaggio
    content: Mapped[str] = mapped_column(Text, nullable=False)

    #citazioni del messaggio (es. [1], [2])
    citations: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB, nullable=True)
    
    #data di creazione del messaggio
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    #relazione con la conversazione a cui il messaggio appartiene
    conversation: Mapped["Conversation"] = relationship(
        back_populates="messages",
    )
