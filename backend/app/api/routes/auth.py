from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm

from backend.app.api.deps import get_current_user, get_unit_of_work
from backend.app.core.security import create_access_token, hash_password, verify_password
from backend.app.models.auth import RegisterRequest, TokenResponse, UserOut
from backend.database.postgresql.models import User
from backend.database.postgresql.unit_of_work import PostgreSQLUnitOfWork

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def register(
    body: RegisterRequest, uow: PostgreSQLUnitOfWork = Depends(get_unit_of_work)
) -> User:
    """Crea un utente normale. Gli amministratori della piattaforma si creano con lo script CLI."""
    if await uow.users.get_by_email(body.email) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered.")
    user = await uow.users.create(
        email=body.email, password_hash=hash_password(body.password), name=body.name
    )
    await uow.commit()
    return user


@router.post("/login", response_model=TokenResponse)
async def login(
    form: OAuth2PasswordRequestForm = Depends(),   # form-urlencoded: username = email
    uow: PostgreSQLUnitOfWork = Depends(get_unit_of_work),
) -> TokenResponse:
    user = await uow.users.get_by_email(form.username)
    # Stesso errore e stesso tempo per email sconosciuta, password errata o utente disattivato.
    password_ok = verify_password(form.password, user.password_hash if user else None)
    if user is None or not password_ok or not user.is_active:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Incorrect email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token, expires_in = create_access_token(user.id)
    return TokenResponse(access_token=token, expires_in=expires_in)


@router.get("/me", response_model=UserOut)
async def me(user: User = Depends(get_current_user)) -> User:
    return user
