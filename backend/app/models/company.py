import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from backend.database.postgresql.models import CompanyRole

# Lingue supportate (devono esistere in AppState: BM25_LANGUAGES)
Language = Literal["en", "it"]


class CompanyCreate(BaseModel):
    slug: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    name: str = Field(min_length=1, max_length=255)
    language: Language = "en"


class CompanyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    slug: str
    name: str
    language: str
    is_active: bool = True   # False = in attesa di approvazione del superadmin
    # Ruolo dell'utente che chiede (None = utente finale, non staff): la UI decide se mostrare "Gestisci"
    my_role: CompanyRole | None = None


class MemberAdd(BaseModel):
    email: EmailStr
    role: CompanyRole = CompanyRole.EDITOR


class MemberOut(BaseModel):
    user_id: uuid.UUID
    email: str
    name: str
    role: CompanyRole


class PendingCompanyOut(CompanyOut):
    """Per il superadmin: chi ha chiesto di registrare l'azienda e quando."""

    admins: list[str] = []   # email degli admin (chi l'ha registrata)
    created_at: datetime
