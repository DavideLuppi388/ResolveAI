import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database.postgresql.models import ToolAuditLog
from database.postgresql.repositories.base import BaseRepository

#Repository per i log delle tools.
class ToolAuditRepository(BaseRepository):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session)

    #Crea un nuovo log della tool.
    async def create(
        self,
        *,
        tool_name: str,
        input_payload: dict[str, Any],
        output_payload: dict[str, Any] | None = None,
        conversation_id: uuid.UUID | None = None,
    ) -> ToolAuditLog:
        audit_log = ToolAuditLog(
            conversation_id=conversation_id,
            tool_name=tool_name,
            input=input_payload,
            output=output_payload,
        )
        self._session.add(audit_log)
        await self._session.flush()
        await self._session.refresh(audit_log)
        return audit_log

    #Ottiene tutti i log delle tools di una conversazione.
    async def list_by_conversation(self, conversation_id: uuid.UUID) -> list[ToolAuditLog]:
        result = await self._session.execute(
            select(ToolAuditLog)
            .where(ToolAuditLog.conversation_id == conversation_id)
            .order_by(ToolAuditLog.created_at.asc()),
        )
        return list(result.scalars().all())
