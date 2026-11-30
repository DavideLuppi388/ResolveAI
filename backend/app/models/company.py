import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from backend.app.models.common import Name
from backend.database.postgresql.models import CompanyRole

# Lingue supportate (devono esistere in AppState: BM25_LANGUAGES)
Language = Literal["en", "it"]


class CompanyCreate(BaseModel):
    # Facoltativo: se manca l'API lo genera dal nome (e lo rende unico: "acme", "acme-2", ...).
    slug: str | None = Field(default=None, min_length=2, max_length=64, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    name: Name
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


class AdminCompanyOut(BaseModel):
    """Una riga della pagina admin: dati dell'azienda e numeri di utilizzo."""

    id: uuid.UUID
    slug: str
    name: str
    language: str
    is_active: bool
    created_at: datetime
    admins: list[str] = []          # email di chi la gestisce come admin
    # documenti
    documents: int = 0
    documents_ready: int = 0
    documents_failed: int = 0
    chunks: int = 0                 # chunk indicizzati (dei documenti pronti)
    # persone
    staff: int = 0                  # membri dello staff (admin + editor)
    users: int = 0                  # utenti distinti che hanno fatto almeno una conversazione
    # attivita'
    conversations: int = 0
    messages: int = 0
    thumbs_up: int = 0
    thumbs_down: int = 0
    last_activity: datetime | None = None
