import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database.postgresql.models import CompanyMember, CompanyRole, User
from backend.database.postgresql.repositories.base import BaseRepository


# Repository per gli utenti e per la loro appartenenza alle aziende.
class UserRepository(BaseRepository):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session)

    async def create(
        self,
        *,
        email: str,
        password_hash: str,
        name: str,
        is_superadmin: bool = False,
    ) -> User:
        # Email normalizzata: "Mario@X.it" e "mario@x.it" sono lo stesso utente.
        user = User(
            email=email.strip().lower(),
            password_hash=password_hash,
            name=name,
            is_superadmin=is_superadmin,
        )
        self._session.add(user)
        await self._session.flush()
        await self._session.refresh(user)
        return user

    async def get_by_id(self, user_id: uuid.UUID) -> User | None:
        return await self._session.get(User, user_id)

    async def get_by_email(self, email: str) -> User | None:
        result = await self._session.execute(
            select(User).where(User.email == email.strip().lower())
        )
        return result.scalar_one_or_none()

    # --- appartenenza alle aziende -------------------------------------------
    async def add_to_company(
        self, *, user_id: uuid.UUID, company_id: uuid.UUID, role: CompanyRole = CompanyRole.EDITOR
    ) -> CompanyMember:
        member = CompanyMember(user_id=user_id, company_id=company_id, role=role)
        self._session.add(member)
        await self._session.flush()
        return member

    # Ruolo dell'utente in quell'azienda, o None se non ne fa parte.
    async def get_company_role(
        self, *, user_id: uuid.UUID, company_id: uuid.UUID
    ) -> CompanyRole | None:
        member = await self._session.get(CompanyMember, (user_id, company_id))
        return member.role if member else None

    async def list_company_ids(self, user_id: uuid.UUID) -> list[uuid.UUID]:
        result = await self._session.execute(
            select(CompanyMember.company_id).where(CompanyMember.user_id == user_id)
        )
        return list(result.scalars().all())
