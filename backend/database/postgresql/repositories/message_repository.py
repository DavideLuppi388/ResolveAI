import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database.postgresql.models import Message, MessageRole
from database.postgresql.repositories.base import BaseRepository

#Repository per i messaggi.
class MessageRepository(BaseRepository):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session)

    #Crea un nuovo messaggio.
    async def create(
        self,
        *,
        conversation_id: uuid.UUID,
        role: MessageRole,
        content: str,
        citations: list[dict[str, Any]] | None = None,
    ) -> Message:
        message = Message(
            conversation_id=conversation_id,
            role=role,
            content=content,
            citations=citations,
        )
        self._session.add(message)
        await self._session.flush()
        await self._session.refresh(message)
        return message

    #Ottiene tutti i messaggi di una conversazione.
    async def list_by_conversation(self, conversation_id: uuid.UUID) -> list[Message]:
        result = await self._session.execute(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.asc()),
        )
        return list(result.scalars().all())
