"""Limiti anti-abuso a finestra fissa, contati in Redis.

Se Redis non risponde i limiti non si applicano (il servizio resta utilizzabile).
"""

import asyncio

from fastapi import HTTPException, status

from backend.database.redis.redis_database import Redis


def _too_many(retry_after: int) -> HTTPException:
    retry_after = max(retry_after, 1)
    wait = f"{retry_after} seconds" if retry_after < 120 else f"{(retry_after + 59) // 60} minutes"
    return HTTPException(
        status.HTTP_429_TOO_MANY_REQUESTS,
        f"Too many requests. Try again in {wait}.",
        headers={"Retry-After": str(retry_after)},
    )


class RateLimiter:
    def __init__(self, redis: Redis):
        self._redis = redis

    async def hit(self, key: str, limit: int, window_seconds: int) -> None:
        """Conta la richiesta e rifiuta (429) se supera `limit` nella finestra."""
        result = await asyncio.to_thread(self._redis.increment, f"rl:{key}", window_seconds)
        if result is not None and result[0] > limit:
            raise _too_many(result[1])

    async def check(self, key: str, limit: int) -> None:
        """Rifiuta (429) se il contatore ha gia' raggiunto `limit`, senza incrementarlo."""
        result = await asyncio.to_thread(self._redis.counter, f"rl:{key}")
        if result is not None and result[0] >= limit:
            raise _too_many(result[1])

    async def record(self, key: str, window_seconds: int) -> None:
        await asyncio.to_thread(self._redis.increment, f"rl:{key}", window_seconds)

    async def reset(self, key: str) -> None:
        await asyncio.to_thread(self._redis.delete, f"rl:{key}")
