import hashlib
import json
import logging

import redis

logger = logging.getLogger(__name__)


class Redis:
    """Cache degli embedding delle query. Se Redis non e' raggiungibile il sistema
    continua a funzionare (solo piu' lento): la cache non deve mai rompere il retrieval."""

    def __init__(self, url: str, default_ttl: int = 86400):
        self.client = redis.from_url(url=url, decode_responses=False)
        self.default_ttl = default_ttl

    def set_emb(
        self,
        company_id: str,
        query: str,
        emb_type: str,
        emb: list[float] | tuple | list,
        ttl: int | None = None,
    ) -> None:
        key = self._make_key(company_id, query, emb_type)
        try:
            self.client.set(key, json.dumps(emb), ex=ttl or self.default_ttl)
        except redis.RedisError:
            logger.warning("Redis unavailable: embedding not cached.")

    def get_emb(
        self, company_id: str, query: str, emb_type: str
    ) -> list[float] | list | None:
        """Dense: list[float]. Sparse: [indices, values] (JSON non distingue lista/tupla,
        ma l'unpacking `indices, values = ...` funziona uguale)."""
        key = self._make_key(company_id, query, emb_type)
        try:
            value = self.client.get(key)
        except redis.RedisError:
            logger.warning("Redis unavailable: skipping cache lookup.")
            return None

        return json.loads(value) if value is not None else None

    def delete_company_cache(self, company_id: str) -> int:
        """Cancella tutte le chiavi della cache di un'azienda. Ritorna quante. Mai solleva:
        la cache non deve rompere nulla (Redis giu' = niente da cancellare)."""
        deleted = 0
        try:
            batch: list[bytes] = []
            for key in self.client.scan_iter(match=f"emb:{company_id}:*", count=500):
                batch.append(key)
                if len(batch) >= 500:
                    deleted += self.client.delete(*batch)
                    batch = []
            if batch:
                deleted += self.client.delete(*batch)
        except redis.RedisError:
            logger.warning("Redis unavailable: cache of company %s not cleared.", company_id)
        return deleted

    @staticmethod
    def _normalize(query: str) -> str:
        # "Come resetto la password? " e "come  resetto la password?" -> stessa chiave
        return " ".join(query.lower().split())

    def _make_key(self, company_id: str, query: str, emb_type: str) -> str:
        query_hash = hashlib.sha256(self._normalize(query).encode("utf-8")).hexdigest()
        return f"emb:{company_id}:{emb_type}:{query_hash}"