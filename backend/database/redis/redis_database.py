import hashlib
import json
import logging
import time
from collections.abc import Callable
from typing import TypeVar

import redis
from redis.backoff import NoBackoff
from redis.retry import Retry

logger = logging.getLogger(__name__)


# Dopo un errore si smette di provare per un po': con Redis spento ogni operazione costerebbe un
# timeout e una domanda in chat ne fa decine.
FAILURE_COOLDOWN_SECONDS = 30

T = TypeVar("T")


class Redis:
    """Cache degli embedding delle query e contatori anti-abuso. Se Redis non e' raggiungibile il
    sistema continua a funzionare (senza cache e senza limiti): Redis non deve mai rompere nulla."""

    def __init__(self, url: str, default_ttl: int = 86400, timeout: float = 0.5):
        self.client = redis.from_url(
            url=url,
            decode_responses=False,
            socket_connect_timeout=timeout,
            socket_timeout=timeout * 4,
            retry=Retry(NoBackoff(), 0),
        )
        self.default_ttl = default_ttl
        self._down_until = 0.0

    def _call(self, operation: Callable[[], T], action: str, default: T) -> T:
        if time.monotonic() < self._down_until:
            return default
        try:
            return operation()
        except redis.RedisError:
            self._down_until = time.monotonic() + FAILURE_COOLDOWN_SECONDS
            logger.warning(
                "Redis unavailable (%s): not using it for %ss.", action, FAILURE_COOLDOWN_SECONDS
            )
            return default

    # --- cache degli embedding ------------------------------------------------
    def set_emb(
        self,
        company_id: str,
        query: str,
        emb_type: str,
        emb: list[float] | tuple | list,
        ttl: int | None = None,
    ) -> None:
        key = self._make_key(company_id, query, emb_type)
        self._call(
            lambda: self.client.set(key, json.dumps(emb), ex=ttl or self.default_ttl), "cache write", None
        )

    def get_emb(
        self, company_id: str, query: str, emb_type: str
    ) -> list[float] | list | None:
        """Dense: list[float]. Sparse: [indices, values] (JSON non distingue lista/tupla,
        ma l'unpacking `indices, values = ...` funziona uguale)."""
        key = self._make_key(company_id, query, emb_type)
        value = self._call(lambda: self.client.get(key), "cache read", None)
        return json.loads(value) if value is not None else None

    def delete_company_cache(self, company_id: str) -> int:
        """Cancella tutte le chiavi della cache di un'azienda. Ritorna quante. Mai solleva:
        la cache non deve rompere nulla (Redis giu' = niente da cancellare)."""

        def delete_all() -> int:
            deleted = 0
            batch: list[bytes] = []
            for key in self.client.scan_iter(match=f"emb:{company_id}:*", count=500):
                batch.append(key)
                if len(batch) >= 500:
                    deleted += self.client.delete(*batch)
                    batch = []
            if batch:
                deleted += self.client.delete(*batch)
            return deleted

        return self._call(delete_all, "cache cleanup", 0)

    # --- contatori (limiti anti-abuso) ----------------------------------------
    def increment(self, key: str, ttl: int) -> tuple[int, int] | None:
        """+1 su un contatore che scade dopo `ttl` secondi dal primo incremento.
        Ritorna (valore, secondi alla scadenza), o None se Redis non c'e'."""

        def run() -> tuple[int, int]:
            pipe = self.client.pipeline()
            pipe.incr(key)
            pipe.expire(key, ttl, nx=True)
            pipe.ttl(key)
            count, _, remaining = pipe.execute()
            return count, remaining

        return self._call(run, "rate limit", None)

    def counter(self, key: str) -> tuple[int, int] | None:
        def run() -> tuple[int, int]:
            pipe = self.client.pipeline()
            pipe.get(key)
            pipe.ttl(key)
            value, remaining = pipe.execute()
            return int(value or 0), remaining

        return self._call(run, "rate limit", None)

    def delete(self, key: str) -> None:
        self._call(lambda: self.client.delete(key), "rate limit", None)

    @staticmethod
    def _normalize(query: str) -> str:
        # "Come resetto la password? " e "come  resetto la password?" -> stessa chiave
        return " ".join(query.lower().split())

    def _make_key(self, company_id: str, query: str, emb_type: str) -> str:
        query_hash = hashlib.sha256(self._normalize(query).encode("utf-8")).hexdigest()
        return f"emb:{company_id}:{emb_type}:{query_hash}"