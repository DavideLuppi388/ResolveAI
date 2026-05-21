from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database.postgresql.models import Order, OrderStatus
from database.postgresql.repositories.base import BaseRepository

#Repository per gli ordini.
class OrderRepository(BaseRepository):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session)

    #Ottiene un ordine per ID.
    async def get_by_order_id(self, order_id: str) -> Order | None:
        result = await self._session.execute(
            select(Order).where(Order.order_id == order_id),
        )
        return result.scalar_one_or_none()

    #Crea un nuovo ordine.
    async def create(
        self,
        *,
        order_id: str,
        status: OrderStatus,
        customer_id: str,
    ) -> Order:
        order = Order(
            order_id=order_id,
            status=status,
            customer_id=customer_id,
        )
        self._session.add(order)
        await self._session.flush()
        await self._session.refresh(order)
        return order
