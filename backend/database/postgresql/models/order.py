from datetime import datetime

from sqlalchemy import DateTime, Enum, String, func
from sqlalchemy.orm import Mapped, mapped_column

from database.postgresql.models.base import Base
from database.postgresql.models.enums import OrderStatus


class Order(Base):
    __tablename__ = "orders"
    #id univoco per l'ordine
    order_id: Mapped[str] = mapped_column(String(64), primary_key=True)

    #stato dell'ordine (PENDING, PROCESSING, SHIPPED, DELIVERED, CANCELLED)
    status: Mapped[OrderStatus] = mapped_column(
        Enum(OrderStatus, name="order_status", native_enum=False),
        nullable=False,
    )
    #id del cliente che ha effettuato l'ordine
    customer_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)

    #data di ultima modifica dell'ordine
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
