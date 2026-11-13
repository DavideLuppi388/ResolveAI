from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession

from backend.database.postgresql.session import get_session
from backend.database.postgresql.unit_of_work import PostgreSQLUnitOfWork


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    async for session in get_session():
        yield session


async def get_unit_of_work() -> AsyncGenerator[PostgreSQLUnitOfWork, None]:
    async for session in get_session():
        uow = PostgreSQLUnitOfWork(session)
        try:
            yield uow
            await uow.commit()
        except Exception:
            await uow.rollback()
            raise
