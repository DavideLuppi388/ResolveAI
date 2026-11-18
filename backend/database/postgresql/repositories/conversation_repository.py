import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database.postgresql.models import Conversation
from backend.database.postgresql.repositories.base import BaseRepository


# Repository per le conversazioni.
class ConversationRepository(BaseRepository):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session)

    # Crea una nuova conversazione per UN'azienda (user_id vuoto = conversazione anonima).
    async def create(
        self,
        *,
        company_id: uuid.UUID,
        user_id: uuid.UUID | None = None,
        title: str | None = None,
        escalated: bool = False,
    ) -> Conversation:
        conversation = Conversation(
            company_id=company_id, user_id=user_id, title=title, escalated=escalated
        )
        self._session.add(conversation)
        await self._session.flush()
        await self._session.refresh(conversation)
        return conversation

    # Ottiene una conversazione per ID.
    async def get_by_id(self, conversation_id: uuid.UUID) -> Conversation | None:
        return await self._session.get(Conversation, conversation_id)

    # Lo storico di un utente con una certa azienda, dalla piu' recente.
    async def list_by_user(
        self, *, user_id: uuid.UUID, company_id: uuid.UUID | None = None
    ) -> list[Conversation]:
        query = select(Conversation).where(Conversation.user_id == user_id)
        if company_id is not None:
            query = query.where(Conversation.company_id == company_id)
        result = await self._session.execute(query.order_by(Conversation.updated_at.desc()))
        return list(result.scalars().all())

    # Marca una conversazione come escalata.
    async def mark_escalated(self, conversation_id: uuid.UUID) -> Conversation | None:
        conversation = await self.get_by_id(conversation_id)
        if conversation is None:
            return None
        conversation.escalated = True
        await self._session.flush()
        await self._session.refresh(conversation)
        return conversation

    # Porta la conversazione in cima allo storico (dopo un nuovo scambio).
    async def touch(self, conversation: Conversation) -> None:
        conversation.updated_at = func.now()
        await self._session.flush()
