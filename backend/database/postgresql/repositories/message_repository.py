import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database.postgresql.models import Conversation, Message, MessageRole
from backend.database.postgresql.repositories.base import BaseRepository


# Repository per i messaggi.
class MessageRepository(BaseRepository):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session)

    # Crea un nuovo messaggio.
    async def create(
        self,
        *,
        conversation_id: uuid.UUID,
        role: MessageRole,
        content: str,
        citations: list[dict[str, Any]] | None = None,
        retrieved: list[dict[str, Any]] | None = None,
        model: str | None = None,
        latency_ms: int | None = None,
        blocked_by: str | None = None,
    ) -> Message:
        message = Message(
            conversation_id=conversation_id,
            role=role,
            content=content,
            citations=citations,
            retrieved=retrieved,
            model=model,
            latency_ms=latency_ms,
            blocked_by=blocked_by,
        )
        self._session.add(message)
        await self._session.flush()
        await self._session.refresh(message)
        return message

    # Ottiene tutti i messaggi di una conversazione, in ordine.
    async def list_by_conversation(self, conversation_id: uuid.UUID) -> list[Message]:
        result = await self._session.execute(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.asc()),
        )
        return list(result.scalars().all())

    # Cronologia nel formato atteso dal RAG: [{"role", "content"}], ultimi N messaggi.
    # I messaggi bloccati dai guardrails non ne fanno parte.
    async def get_history(self, conversation_id: uuid.UUID, *, limit: int = 6) -> list[dict[str, str]]:
        result = await self._session.execute(
            select(Message)
            .where(Message.conversation_id == conversation_id, Message.blocked_by.is_(None))
            .order_by(Message.created_at.desc())
            .limit(limit)
        )
        messages = list(result.scalars().all())[::-1]
        return [{"role": m.role.value, "content": m.content} for m in messages]

    # Voto dell'utente (1 / -1) a una risposta.
    async def set_feedback(self, message_id: uuid.UUID, feedback: int | None) -> Message | None:
        message = await self._session.get(Message, message_id)
        if message is None:
            return None
        message.feedback = feedback
        await self._session.flush()
        return message

    # Un messaggio, solo se appartiene a una conversazione di quell'utente.
    async def get_owned(self, message_id: uuid.UUID, user_id: uuid.UUID) -> Message | None:
        result = await self._session.execute(
            select(Message)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(Message.id == message_id, Conversation.user_id == user_id)
        )
        return result.scalar_one_or_none()
