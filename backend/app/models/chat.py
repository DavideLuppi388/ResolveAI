import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

from backend.database.postgresql.models import MessageRole


class ChatRequest(BaseModel):
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    # Vuoto = nuova conversazione
    conversation_id: uuid.UUID | None = None


class SourceOut(BaseModel):
    """Una fonte citata nella risposta: [index] nel testo."""

    index: int
    doc_name: str
    source_type: str | None = None
    doc_type: str | None = None
    category: str | None = None
    page: int | None = None
    chunk_index: int | None = None
    score: float | None = None


class ChatResponse(BaseModel):
    conversation_id: uuid.UUID
    message_id: uuid.UUID          # id della risposta (serve per il feedback)
    answer: str
    sources: list[SourceOut]
    blocked_by: str | None = None  # nome del guardrail, se la domanda e' stata bloccata


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    company_id: uuid.UUID
    title: str | None
    escalated: bool
    created_at: datetime
    updated_at: datetime


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    role: MessageRole
    content: str
    citations: list[dict[str, Any]] | None
    blocked_by: str | None
    feedback: int | None
    created_at: datetime


class FeedbackRequest(BaseModel):
    feedback: Literal[-1, 1] | None   # 1 = pollice su, -1 = giu', null = toglie il voto
