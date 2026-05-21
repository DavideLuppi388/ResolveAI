import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database.postgresql.models import Conversation
from database.postgresql.repositories.base import BaseRepository

#Repository per le conversazioni.
class ConversationRepository(BaseRepository):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session)

    #Crea una nuova conversazione.
    async def create(self, *, escalated: bool = False) -> Conversation:
        conversation = Conversation(escalated=escalated)
        self._session.add(conversation)
        await self._session.flush()
        await self._session.refresh(conversation)
        return conversation

    #Ottiene una conversazione per ID.
    async def get_by_id(self, conversation_id: uuid.UUID) -> Conversation | None:
        result = await self._session.execute(
            select(Conversation).where(Conversation.id == conversation_id),
        )
        return result.scalar_one_or_none()

    #Marca una conversazione come escalata.
    async def mark_escalated(self, conversation_id: uuid.UUID) -> Conversation | None:
        conversation = await self.get_by_id(conversation_id)
        if conversation is None:
            return None
        conversation.escalated = True
        await self._session.flush()
        await self._session.refresh(conversation)
        return conversation
