from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, DateTime, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database.postgresql.models.base import Base

if TYPE_CHECKING:
    from database.postgresql.models.message import Message
    from database.postgresql.models.tool_audit_log import ToolAuditLog

#Il contenitore principale. Raggruppa messaggi e log. 
class Conversation(Base):
    __tablename__ = "conversations"
    #id univoco per la conversazione
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    #data di creazione
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    #data di ultima modifica
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
    #se la conversazione è stata escalata, significa che è stata passata al team di supporto.
    escalated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    #relazione con i messaggi. Ogni conversazione può avere molti messaggi.
    messages: Mapped[list["Message"]] = relationship(
        #back_populates: permette di accedere ai messaggi dalla conversazione e viceversa.
        back_populates="conversation",
        #cascade: significa che quando la conversazione viene eliminata, vengono eliminati anche tutti i messaggi.
        cascade="all, delete-orphan",
    )

    #relazione con i log delle tools. Ogni conversazione può avere molti log delle tools.
    tool_audit_logs: Mapped[list["ToolAuditLog"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
    )
