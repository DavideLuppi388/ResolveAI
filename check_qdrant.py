from qdrant_client import QdrantClient
from backend.app.core.config import settings
from backend.database.redis.redis_database import Redis

client = QdrantClient(url="http://localhost:6333")

redis = Redis(url=settings.redis_url)
redis.client.flushdb()  # cancella tutto il db Redis (solo per test, non in produzione!)

exit()

DELETE_COLLECTION = True  # True = cancella la collezione prima di fare l'iniezione dei documenti

if DELETE_COLLECTION:
    client.delete_collection(collection_name="resolveAI")

collections = client.get_collections()

if collections:
    for collection in collections.collections:
        print(collection.name)
    
#info = client.get_collection(collection_name="resolveAI")

#print(info)