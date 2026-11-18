import uuid
from collections.abc import AsyncGenerator

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.security import decode_access_token
from backend.app.core.state import AppState
from backend.database.postgresql.models import Company, CompanyRole, User
from backend.database.postgresql.session import get_session
from backend.database.postgresql.unit_of_work import PostgreSQLUnitOfWork


def get_state(request: Request) -> AppState:
    """Client condivisi (Qdrant, Redis, OpenAI...) creati nel lifespan."""
    return request.app.state.resolve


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


# --------------------------------------------------------------------------- #
# Autenticazione
# --------------------------------------------------------------------------- #
# tokenUrl abilita il pulsante "Authorize" di Swagger (/docs): username = email.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")

_UNAUTHORIZED = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Invalid or expired token.",
    headers={"WWW-Authenticate": "Bearer"},
)


async def get_current_user(
    token: str = Depends(oauth2_scheme),
    uow: PostgreSQLUnitOfWork = Depends(get_unit_of_work),
) -> User:
    user_id = decode_access_token(token)
    if user_id is None:
        raise _UNAUTHORIZED
    user = await uow.users.get_by_id(user_id)
    if user is None or not user.is_active:
        raise _UNAUTHORIZED
    return user


async def require_superadmin(user: User = Depends(get_current_user)) -> User:
    if not user.is_superadmin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Superadmin only.")
    return user


# --------------------------------------------------------------------------- #
# Aziende e permessi
# --------------------------------------------------------------------------- #
# L'azienda arriva SEMPRE dal path e viene sempre verificata: mai un company_id dal body.
async def get_company(
    company_id: uuid.UUID, uow: PostgreSQLUnitOfWork = Depends(get_unit_of_work)
) -> Company:
    company = await uow.companies.get_by_id(company_id)
    if company is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found.")
    return company


async def get_active_company(company: Company = Depends(get_company)) -> Company:
    if not company.is_active:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found.")
    return company


def require_company_role(*allowed: CompanyRole):
    """Dependency: l'utente deve avere uno dei ruoli indicati nell'azienda del path.
    I superadmin passano sempre. Ritorna l'azienda."""

    async def dependency(
        company: Company = Depends(get_company),
        user: User = Depends(get_current_user),
        uow: PostgreSQLUnitOfWork = Depends(get_unit_of_work),
    ) -> Company:
        if user.is_superadmin:
            return company
        role = await uow.users.get_company_role(user_id=user.id, company_id=company.id)
        if role not in allowed:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have access to this company.")
        return company

    return dependency


require_company_admin = require_company_role(CompanyRole.ADMIN)
require_company_staff = require_company_role(CompanyRole.ADMIN, CompanyRole.EDITOR)
