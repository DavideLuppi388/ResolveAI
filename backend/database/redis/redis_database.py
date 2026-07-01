import redis
import hashlib
import json


class Redis:
    def __init__(self, url: str):
        self.client = redis.from_url(url=url, decode_responses=False)

    def set_emb(self, collection: str, query: str, emb_type: str,  emb: list[float], ttl: int = 86400) -> None:
        key = self._make_key(collection, query, emb_type)
        self.client.set(key, json.dumps(emb), ex=ttl)

    def get_emb(self, collection: str, query: str, emb_type: str) -> list[float] | tuple | None:
        key = self._make_key(collection, query, emb_type)
        value = self.client.get(key)
        return json.loads(value) if value else None

    def _make_key(self, collection: str, query: str, emb_type: str) -> str:
        query_hash = hashlib.md5(query.encode()).hexdigest()
        return f"emb:{collection}:{emb_type}:{query_hash}"