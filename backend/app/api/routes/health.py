import asyncio

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.deps import get_db_session, get_state
from backend.app.core.state import AppState

router = APIRouter(tags=["health"])


@router.get("/health")
async def health(
    response: Response,
    session: AsyncSession = Depends(get_db_session),
    state: AppState = Depends(get_state),
) -> dict:
    """Stato dei tre servizi. 503 se uno non risponde."""
    checks: dict[str, str] = {}

    async def run(name: str, coro) -> None:
        try:
            await coro
            checks[name] = "ok"
        except Exception as e:  # noqa: BLE001 - qui interessa solo lo stato
            checks[name] = f"error: {type(e).__name__}"

    await asyncio.gather(
        run("postgres", session.execute(text("SELECT 1"))),
        run("qdrant", asyncio.to_thread(state.qdrant.client.get_collections)),
        run("redis", asyncio.to_thread(state.redis.client.ping)),
    )
    healthy = all(v == "ok" for v in checks.values())
    if not healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"status": "ok" if healthy else "degraded", **checks}
