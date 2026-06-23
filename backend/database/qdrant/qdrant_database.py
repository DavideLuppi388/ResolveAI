from qdrant_client import QdrantClient
from qdrant_client.models import Distance, VectorParams, PointStruct
import uuid

class Qdrant:
    def __init__(self, url:str):
        self.client = QdrantClient(url=url)
        
    def create_collection(self, collection_name:str, embedding_dim: int):
        existing = [c.name for c in self.client.get_collections().collections]
        if collection_name not in existing:
            self.client.create_collection(
                collection_name=collection_name,
                vectors_config=VectorParams(size=embedding_dim, distance=Distance.COSINE),
            )
            print(f"Collection '{collection_name}' created.")
        else:
            print(f"Collection '{collection_name}' already exists.")
            
    def collection_exists(self, collection_name: str) -> bool:
        existing = [c.name for c in self.client.get_collections().collections]
        return collection_name in existing
    
    def delete_collection(self, collection_name: str):
        
        if self.collection_exists(collection_name):
            
            self.client.delete_collection(collection_name=collection_name)
            
            print(f"Collection '{collection_name}' deleted.")
    
    def save_emb_doc(self, collection_name: str, chunks, embeddings: list[list[float]]):

        points = [
            PointStruct(
                id=str(uuid.uuid4()),
                vector=embedding,
                payload={
                    "text": chunk.page_content,
                    "source": chunk.metadata.get("source", "unknown"),
                    "page": chunk.metadata.get("page", 0),
                },
            )
            for chunk, embedding in zip(chunks, embeddings)
        ]

        self.client.upsert(collection_name=collection_name, points=points)
        print(f"{len(points)} chunks saved in '{collection_name}'.")
            
            
    def search(self, collection_name: str, query_embedding: list[float], top_k: int = 5):

        results = self.client.search(
            collection_name=collection_name,
            query_vector=query_embedding,
            limit=top_k,
        )
        return results
        