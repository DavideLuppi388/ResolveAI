from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance, 
    VectorParams, 
    PointStruct, 
    FieldCondition, 
    MatchValue, 
    Filter,
    SparseVectorParams,
    SparseIndexParams,
    SparseVector,
    Prefetch,
    FusionQuery,
    Fusion,
    DatetimeRange
)
import uuid

class Qdrant:
    def __init__(self, url:str):
        self.client = QdrantClient(url=url)
        
    def create_collection(self, collection_name:str, embedding_dim: int):
        existing = [c.name for c in self.client.get_collections().collections]
        if collection_name not in existing:
            self.client.create_collection(
                collection_name=collection_name,
                vectors_config={"dense":VectorParams(size=embedding_dim, distance=Distance.COSINE)},
                sparse_vectors_config= {"sparse": SparseVectorParams(index=SparseIndexParams(on_disk=False))},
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
    
    def save_emb_doc(self, collection_name: str, chunks, embeddings: list[list[float]], sparse_vectors: list[tuple[list[int], list[float]]], doc_metadata: dict):

        points = [
            PointStruct(
                id=str(uuid.uuid4()),
                vector={"dense":embedding},
                sparse_vector={"sparse": SparseVector(indices=indices, values=values)},
                payload={
                    "text": chunk.page_content,
                    "source": chunk.metadata.get("source", "unknown"),
                    "page": chunk.metadata.get("page", 0),
                    "chunk_index":  i,
                    "source_type": "document",
                    "doc_id":       doc_metadata["doc_id"],
                    "doc_name":     doc_metadata["doc_name"],
                    "doc_type":     doc_metadata["doc_type"],
                    "language":     doc_metadata["language"],
                    "date":         doc_metadata["date"],

                },
            )
            for i, (chunk, embedding, (indices, values)) in enumerate(zip(chunks, embeddings, sparse_vectors))
        ]

        self.client.upsert(collection_name=collection_name, points=points)
            
    def save_emb_faq(self, collection_name: str, faq_rows: list[dict], embeddings: list[list[float]], sparse_vectors: list[tuple[list[int], list[float]]], doc_metadata: dict) -> None:
        """
        Save FAQ entries. Each faq_row must contain:
            question, answer, category
        """
        points = [
            PointStruct(
                id=str(uuid.uuid4()),
                vector={"dense":embedding},
                sparse_vector={"sparse": SparseVector(indices=indices, values=values)},
                payload={
                    "text": row["question"],
                    "answer": row["answer"],
                    "category": row["category"],
                    "source": "faq",
                    "source_type": "faq",
                    "doc_id":       doc_metadata["doc_id"],
                    "doc_name":     doc_metadata["doc_name"],
                    "language":     doc_metadata["language"],
                    "date":         doc_metadata["date"],

                },
            )
            for row, embedding, (indices, values) in zip(faq_rows, embeddings, sparse_vectors)
        ]
        self.client.upsert(collection_name, points)

            
    def search(self, 
               collection_name: str,
               query_embedding_dense: list[float],
               query_embedding_sparse: tuple[list[int], list[float]] | None,
               top_k: int = 5,
               source_type: str | None = None,
               category: str | None = None,
               language: str | None = None,
               doc_type: str | None = None,
               date_from: str | None = None,

):

        sparse_indices, sparse_values = query_embedding_sparse
        response = self.client.query_points(
        collection_name=collection_name,
        prefetch=[
            Prefetch(
                query=query_embedding_dense,
                using="dense",
                limit=top_k*2
            ),
            Prefetch(
                query=SparseVector(
                        indices=sparse_indices, values=sparse_values
                    ),
                using="sparse",
                limit=top_k*2
            )
        ],
        query=FusionQuery(fusion=Fusion.RRF),
        query_filter=self._build_filter(
                source_type=source_type,
                category=category,
                language=language,
                doc_type=doc_type,
                date_from=date_from,
        ),
        limit=top_k
        )
    
        return response.points
    
    def _build_filter(
        self,
        source_type: str | None = None,
        category: str | None = None,
        language: str | None = None,
        doc_type: str | None = None,
        date_from: str | None = None,
    ) -> Filter | None:
        conditions = []
 
        if source_type is not None:
            conditions.append(
                FieldCondition(key="source_type", match=MatchValue(value=source_type))
            )
        if category is not None:
            conditions.append(
                FieldCondition(key="category", match=MatchValue(value=category))
            )
        if language is not None:
            conditions.append(
                FieldCondition(key="language", match=MatchValue(value=language))
            )
        if doc_type is not None:
            conditions.append(
                FieldCondition(key="doc_type", match=MatchValue(value=doc_type))
            )
        if date_from is not None:
            conditions.append(
                FieldCondition(
                    key="date",
                    range=DatetimeRange(gte=date_from),
                )
            )
 
        return Filter(must=conditions) if conditions else None

        