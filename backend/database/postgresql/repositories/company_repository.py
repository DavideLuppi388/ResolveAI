import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database.postgresql.models import Company, CompanyMember, CompanyRole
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
        is_active: bool = True,
    ) -> Company:
        company = Company(
            slug=slug, name=name, language=language, settings=settings or {}, is_active=is_active
        )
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

    # Aziende in attesa di approvazione (is_active=False), le piu' vecchie prima.
    async def list_pending(self) -> list[Company]:
        result = await self._session.execute(
            select(Company).where(Company.is_active.is_(False)).order_by(Company.created_at)
        )
        return list(result.scalars().all())

    # Quante aziende in attesa ha creato (di cui e' admin) un utente: serve al limite anti-spam.
    async def count_pending_administered_by(self, user_id: uuid.UUID) -> int:
        result = await self._session.execute(
            select(func.count())
            .select_from(Company)
            .join(CompanyMember, CompanyMember.company_id == Company.id)
            .where(
                Company.is_active.is_(False),
                CompanyMember.user_id == user_id,
                CompanyMember.role == CompanyRole.ADMIN,
            )
        )
        return result.scalar_one()

    async def list_by_ids(self, company_ids: list[uuid.UUID]) -> list[Company]:
        if not company_ids:
            return []
        result = await self._session.execute(
            select(Company).where(Company.id.in_(company_ids)).order_by(Company.name)
        )
        return list(result.scalars().all())

    async def set_active(self, company: Company, active: bool) -> Company:
        company.is_active = active
        await self._session.flush()
        await self._session.refresh(company)   # updated_at ha onupdate: va riletto
        return company

    async def delete(self, company: Company) -> None:
        await self._session.delete(company)
        await self._session.flush()
