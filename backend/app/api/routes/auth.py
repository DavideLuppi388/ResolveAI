import hashlib

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.exc import IntegrityError

from backend.app.api.deps import get_current_user, get_state, get_unit_of_work
from backend.app.core.config import settings
from backend.app.core.security import create_access_token, hash_password, verify_password
from backend.app.core.state import AppState
from backend.app.models.auth import RegisterRequest, TokenResponse, UserOut
from backend.database.postgresql.models import User
from backend.database.postgresql.unit_of_work import PostgreSQLUnitOfWork

router = APIRouter(prefix="/auth", tags=["auth"])

_EMAIL_TAKEN = HTTPException(status.HTTP_409_CONFLICT, "Email already registered.")


def _client_address(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def register(
    body: RegisterRequest,
    request: Request,
    uow: PostgreSQLUnitOfWork = Depends(get_unit_of_work),
    state: AppState = Depends(get_state),
) -> User:
    """Crea un utente normale. Gli amministratori della piattaforma si creano con lo script CLI."""
    await state.rate_limiter.hit(
        f"register:{_client_address(request)}", settings.register_per_hour, 3600
    )
    if await uow.users.get_by_email(body.email) is not None:
        raise _EMAIL_TAKEN
    try:
        user = await uow.users.create(
            email=body.email, password_hash=hash_password(body.password), name=body.name
        )
        await uow.commit()
    except IntegrityError as e:   # due registrazioni contemporanee con la stessa email
        await uow.rollback()
        raise _EMAIL_TAKEN from e
    return user


@router.post("/login", response_model=TokenResponse)
async def login(
    request: Request,
    form: OAuth2PasswordRequestForm = Depends(),   # form-urlencoded: username = email
    uow: PostgreSQLUnitOfWork = Depends(get_unit_of_work),
    state: AppState = Depends(get_state),
) -> TokenResponse:
    # Si contano solo i tentativi falliti: per email+indirizzo (cosi' nessuno blocca l'account di un
    # altro da fuori) e, con un tetto piu' alto, per indirizzo (chi prova molte email).
    address = _client_address(request)
    email_hash = hashlib.sha256(form.username.strip().lower().encode()).hexdigest()[:16]
    per_account, per_address = f"login:{address}:{email_hash}", f"login-ip:{address}"
    limiter = state.rate_limiter
    await limiter.check(per_account, settings.login_max_failures)
    await limiter.check(per_address, settings.login_max_failures * 5)

    user = await uow.users.get_by_email(form.username)
    # Stesso errore e stesso tempo per email sconosciuta, password errata o utente disattivato.
    password_ok = verify_password(form.password, user.password_hash if user else None)
    if user is None or not password_ok or not user.is_active:
        await limiter.record(per_account, settings.login_window_seconds)
        await limiter.record(per_address, settings.login_window_seconds)
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Incorrect email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    await limiter.reset(per_account)
    token, expires_in = create_access_token(user.id)
    return TokenResponse(access_token=token, expires_in=expires_in)


@router.get("/me", response_model=UserOut)
async def me(user: User = Depends(get_current_user)) -> User:
    return user
