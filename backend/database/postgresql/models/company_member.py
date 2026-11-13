from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, Enum, ForeignKey, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database.postgresql.models.base import Base
from backend.database.postgresql.models.enums import CompanyRole, enum_values

if TYPE_CHECKING:
    from backend.database.postgresql.models.company import Company
    from backend.database.postgresql.models.user import User


class CompanyMember(Base):
    """Chi puo' gestire i documenti di quale azienda (e con che ruolo). Chiave primaria composta."""

    __tablename__ = "company_members"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )
    role: Mapped[CompanyRole] = mapped_column(
        Enum(CompanyRole, name="company_role", native_enum=False, values_callable=enum_values),
        nullable=False,
        default=CompanyRole.EDITOR,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    user: Mapped["User"] = relationship(back_populates="memberships")
    company: Mapped["Company"] = relationship(back_populates="members")
