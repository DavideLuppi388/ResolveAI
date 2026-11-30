from sqlalchemy.ext.asyncio import AsyncSession


#Repository base. Contiene la sessione per le operazioni di database.
class BaseRepository:
    """Base repository with shared session handling."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
