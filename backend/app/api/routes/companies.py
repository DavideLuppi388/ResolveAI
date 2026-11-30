import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.exc import IntegrityError

from backend.app.api.deps import (
    get_company,
    get_current_user,
    get_state,
    get_unit_of_work,
    require_company_admin,
    require_superadmin,
)
from backend.app.core.company_service import delete_company, unique_slug
from backend.app.core.state import AppState
from backend.app.models.company import (
    AdminCompanyOut,
    CompanyCreate,
    CompanyOut,
    MemberAdd,
    MemberOut,
    PendingCompanyOut,
)
from backend.database.postgresql.models import Company, CompanyRole, User
from backend.database.postgresql.unit_of_work import PostgreSQLUnitOfWork

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/companies", tags=["companies"])
admin_router = APIRouter(prefix="/admin", tags=["admin"])

# Anti-spam: quante aziende in attesa di approvazione puo' avere un utente alla volta.
MAX_PENDING_PER_USER = 3


def _out(company: Company, role: CompanyRole | None) -> CompanyOut:
    return CompanyOut(
        id=company.id,
        slug=company.slug,
        name=company.name,
        language=company.language,
        is_active=company.is_active,
        my_role=role,
    )


@router.get("", response_model=list[CompanyOut])
async def list_companies(
    user: User = Depends(get_current_user),
    uow: PostgreSQLUnitOfWork = Depends(get_unit_of_work),
) -> list[CompanyOut]:
    """Le aziende (approvate) tra cui l'utente puo' scegliere per fare domande."""
    roles = await uow.users.get_company_roles(user.id)
    return [
        _out(c, CompanyRole.ADMIN if user.is_superadmin else roles.get(c.id))
        for c in await uow.companies.list_active()
    ]


@router.get("/mine", response_model=list[CompanyOut])
async def my_companies(
    user: User = Depends(get_current_user),
    uow: PostgreSQLUnitOfWork = Depends(get_unit_of_work),
) -> list[CompanyOut]:
    """Le aziende che l'utente gestisce, ANCHE quelle in attesa di approvazione."""
    roles = await uow.users.get_company_roles(user.id)
    return [_out(c, roles[c.id]) for c in await uow.companies.list_by_ids(list(roles))]


@router.post("", response_model=CompanyOut, status_code=status.HTTP_201_CREATED)
async def create_company(
    body: CompanyCreate,
    user: User = Depends(get_current_user),
    uow: PostgreSQLUnitOfWork = Depends(get_unit_of_work),
) -> CompanyOut:
    """Registra un'azienda. Chi la crea ne diventa admin.

    Il superadmin la crea gia' attiva; per un utente normale resta **in attesa** finche' un
    superadmin non la approva: fino ad allora non compare nella chat e non accetta documenti.
    """
    # Una creazione alla volta: ID unico e limite delle aziende in attesa valgono anche con
    # richieste contemporanee (il lock si libera al commit).
    await uow.lock("company-create")
    if body.slug is not None:
        if await uow.companies.get_by_slug(body.slug) is not None:
            raise HTTPException(status.HTTP_409_CONFLICT, "Slug already in use.")
        slug = body.slug
    else:
        slug = await unique_slug(uow, body.name)   # generato dal nome, mai in conflitto
    if not user.is_superadmin:
        if await uow.companies.count_pending_administered_by(user.id) >= MAX_PENDING_PER_USER:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"You already have {MAX_PENDING_PER_USER} companies waiting for approval.",
            )
    try:
        company = await uow.companies.create(
            slug=slug, name=body.name, language=body.language, is_active=user.is_superadmin
        )
        await uow.users.add_to_company(user_id=user.id, company_id=company.id, role=CompanyRole.ADMIN)
        await uow.commit()
    except IntegrityError as e:
        await uow.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Slug already in use.") from e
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
    try:
        await uow.users.add_to_company(user_id=target.id, company_id=company.id, role=body.role)
        await uow.commit()
    except IntegrityError as e:
        await uow.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "User is already a member.") from e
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


# --------------------------------------------------------------------------- #
# Approvazione delle aziende (solo superadmin)
# --------------------------------------------------------------------------- #
@admin_router.get("/companies/pending", response_model=list[PendingCompanyOut])
async def list_pending_companies(
    _: User = Depends(require_superadmin),
    uow: PostgreSQLUnitOfWork = Depends(get_unit_of_work),
) -> list[PendingCompanyOut]:
    result = []
    for company in await uow.companies.list_pending():
        members = await uow.users.list_members(company.id)
        result.append(
            PendingCompanyOut(
                id=company.id,
                slug=company.slug,
                name=company.name,
                language=company.language,
                is_active=company.is_active,
                created_at=company.created_at,
                admins=[u.email for u, role in members if role == CompanyRole.ADMIN],
            )
        )
    return result


@admin_router.post("/companies/{company_id}/approve", response_model=CompanyOut)
async def approve_company(
    company: Company = Depends(get_company),
    _: User = Depends(require_superadmin),
    uow: PostgreSQLUnitOfWork = Depends(get_unit_of_work),
) -> CompanyOut:
    await uow.companies.set_active(company, True)
    await uow.commit()
    return _out(company, None)


@admin_router.get("/companies", response_model=list[AdminCompanyOut])
async def list_all_companies(
    _: User = Depends(require_superadmin),
    uow: PostgreSQLUnitOfWork = Depends(get_unit_of_work),
) -> list[AdminCompanyOut]:
    """Tutte le aziende (anche in attesa) con i numeri di utilizzo."""
    stats = await uow.companies.stats()
    result = []
    for company in await uow.companies.list_all():
        members = await uow.users.list_members(company.id)
        result.append(
            AdminCompanyOut(
                id=company.id,
                slug=company.slug,
                name=company.name,
                language=company.language,
                is_active=company.is_active,
                created_at=company.created_at,
                admins=[u.email for u, role in members if role == CompanyRole.ADMIN],
                **stats.get(company.id, {}),
            )
        )
    return result


@admin_router.delete("/companies/{company_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_company(
    company: Company = Depends(get_company),
    _: User = Depends(require_superadmin),
    uow: PostgreSQLUnitOfWork = Depends(get_unit_of_work),
    state: AppState = Depends(get_state),
) -> Response:
    """Cancella un'azienda con tutti i suoi dati (documenti e chunk, conversazioni, membri, cache).
    NON si puo' annullare. Serve anche a rifiutare una registrazione in attesa."""
    try:
        await delete_company(uow, state.ingestion_deps(), state.redis, company)
    except Exception as e:  # noqa: BLE001 - Qdrant non raggiungibile: non e' stato cancellato nulla
        logger.exception("Deleting company %s failed", company.id)
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, "Could not delete the company: nothing was deleted, try again."
        ) from e
    return Response(status_code=status.HTTP_204_NO_CONTENT)
