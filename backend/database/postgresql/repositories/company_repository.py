import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database.postgresql.models import Company
from backend.database.postgresql.repositories.base import BaseRepository


# Repository per le aziende (tenant).
class CompanyRepository(BaseRepository):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session)

    async def create(
        self,
        *,
        slug: str,
        name: str,
        language: str = "en",
        settings: dict[str, Any] | None = None,
    ) -> Company:
        company = Company(slug=slug, name=name, language=language, settings=settings or {})
        self._session.add(company)
        await self._session.flush()
        await self._session.refresh(company)
        return company

    async def get_by_id(self, company_id: uuid.UUID) -> Company | None:
        return await self._session.get(Company, company_id)

    async def get_by_slug(self, slug: str) -> Company | None:
        result = await self._session.execute(select(Company).where(Company.slug == slug))
        return result.scalar_one_or_none()

    # Le aziende selezionabili dall'utente finale.
    async def list_active(self) -> list[Company]:
        result = await self._session.execute(
            select(Company).where(Company.is_active.is_(True)).order_by(Company.name)
        )
        return list(result.scalars().all())
