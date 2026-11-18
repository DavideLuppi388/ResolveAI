import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, status

from backend.app.api.deps import (
    get_current_user,
    get_unit_of_work,
    require_company_admin,
    require_superadmin,
)
from backend.app.models.company import CompanyCreate, CompanyOut, MemberAdd, MemberOut
from backend.database.postgresql.models import Company, CompanyRole, User
from backend.database.postgresql.unit_of_work import PostgreSQLUnitOfWork

router = APIRouter(prefix="/companies", tags=["companies"])


def _out(company: Company, role: CompanyRole | None) -> CompanyOut:
    return CompanyOut(
        id=company.id, slug=company.slug, name=company.name, language=company.language, my_role=role
    )


@router.get("", response_model=list[CompanyOut])
async def list_companies(
    user: User = Depends(get_current_user),
    uow: PostgreSQLUnitOfWork = Depends(get_unit_of_work),
) -> list[CompanyOut]:
    """Le aziende tra cui l'utente puo' scegliere per fare domande."""
    roles = await uow.users.get_company_roles(user.id)
    return [
        _out(c, CompanyRole.ADMIN if user.is_superadmin else roles.get(c.id))
        for c in await uow.companies.list_active()
    ]


@router.post("", response_model=CompanyOut, status_code=status.HTTP_201_CREATED)
async def create_company(
    body: CompanyCreate,
    user: User = Depends(require_superadmin),
    uow: PostgreSQLUnitOfWork = Depends(get_unit_of_work),
) -> CompanyOut:
    if await uow.companies.get_by_slug(body.slug) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Slug already in use.")
    company = await uow.companies.create(slug=body.slug, name=body.name, language=body.language)
    await uow.users.add_to_company(user_id=user.id, company_id=company.id, role=CompanyRole.ADMIN)
    await uow.commit()
    return _out(company, CompanyRole.ADMIN)


# --------------------------------------------------------------------------- #
# Membri (chi gestisce i documenti dell'azienda)
# --------------------------------------------------------------------------- #
@router.get("/{company_id}/members", response_model=list[MemberOut])
async def list_members(
    company: Company = Depends(require_company_admin),
    uow: PostgreSQLUnitOfWork = Depends(get_unit_of_work),
) -> list[MemberOut]:
    return [
        MemberOut(user_id=u.id, email=u.email, name=u.name, role=role)
        for u, role in await uow.users.list_members(company.id)
    ]


@router.post("/{company_id}/members", response_model=MemberOut, status_code=status.HTTP_201_CREATED)
async def add_member(
    body: MemberAdd,
    company: Company = Depends(require_company_admin),
    uow: PostgreSQLUnitOfWork = Depends(get_unit_of_work),
) -> MemberOut:
    """Aggiunge uno staff all'azienda, per email (l'utente deve gia' essersi registrato)."""
    target = await uow.users.get_by_email(body.email)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No user with this email.")
    if await uow.users.get_company_role(user_id=target.id, company_id=company.id) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "User is already a member.")
    await uow.users.add_to_company(user_id=target.id, company_id=company.id, role=body.role)
    await uow.commit()
    return MemberOut(user_id=target.id, email=target.email, name=target.name, role=body.role)


@router.delete("/{company_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_member(
    user_id: uuid.UUID,
    company: Company = Depends(require_company_admin),
    uow: PostgreSQLUnitOfWork = Depends(get_unit_of_work),
) -> Response:
    role = await uow.users.get_company_role(user_id=user_id, company_id=company.id)
    if role is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Member not found.")
    if role == CompanyRole.ADMIN and await uow.users.count_admins(company.id) <= 1:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Cannot remove the last admin of a company.")
    await uow.users.remove_from_company(user_id=user_id, company_id=company.id)
    await uow.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
