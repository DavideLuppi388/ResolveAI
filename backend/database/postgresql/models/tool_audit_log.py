from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING
from typing import Any

from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database.postgresql.models.base import Base

if TYPE_CHECKING:
    from database.postgresql.models.conversation import Conversation

"""
Log delle chiamate alle tools.
Questa tabella funge da registro analitico (audit trail) per le operazioni eseguite 
dagli "strumenti" (tools) dell'Intelligenza Artificiale durante una conversazione

Scopo principale:
1. Debugging: Monitorare esattamente quali parametri l'AI ha inviato a una funzione.
2. Tracciabilità: Mantenere uno storico delle risposte ricevute dai sistemi esterni
   (es. API di spedizione, database ordini) nel momento esatto della chiamata.
3. Osservabilità: Analizzare il comportamento dell'agente AI per scopi di miglioramento
   o risoluzione di contestazioni degli utenti.

Relazioni chiave:
- Si collega a 'conversations' tramite 'conversation_id'.
- In caso di eliminazione della conversazione, i log vengono mantenuti (SET NULL) 
  per analisi statistiche aggregate.

Dati memorizzati:
- input (JSONB): I parametri strutturati della chiamata (es. ID ordine cercato).
- output (JSONB): Il risultato restituito dal tool, incluso il successo o eventuali errori.
"""

class ToolAuditLog(Base):
    __tablename__ = "tool_audit_log"

    #id univoco per il log della tool
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    #id della conversazione a cui il log della tool appartiene
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    #nome della tool
    tool_name: Mapped[str] = mapped_column(String(128), nullable=False)

    #input della tool
    input: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    #output della tool
    output: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)

    #data di creazione del log della tool
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    #relazione con la conversazione a cui il log della tool appartiene
    conversation: Mapped["Conversation | None"] = relationship(
        back_populates="tool_audit_logs",
    )
