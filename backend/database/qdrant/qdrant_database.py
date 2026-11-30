import logging
import uuid
from datetime import UTC, datetime

from qdrant_client import QdrantClient
from qdrant_client.http.exceptions import UnexpectedResponse
from qdrant_client.models import (
    Condition,
    Distance,
    FieldCondition,
    Filter,
    FilterSelector,
    Fusion,
    FusionQuery,
    KeywordIndexParams,
    KeywordIndexType,
    MatchValue,
    Modifier,
    PayloadSchemaType,
    PointStruct,
    Prefetch,
    Range,
    SparseIndexParams,
    SparseVector,
    SparseVectorParams,
    VectorParams,
)

logger = logging.getLogger(__name__)

# Campi su cui si filtra: li indicizzo per avere filtri veloci.
KEYWORD_INDEXES = ["doc_id", "source_type", "doc_type", "language", "category", "revision"]
INTEGER_INDEXES = ["date_ts"]


class Qdrant:
    def __init__(self, url: str):
        self.client = QdrantClient(url=url)

    # ------------------------------------------------------------------ #
    # Collection management
    # ------------------------------------------------------------------ #
    def create_collection(self, collection_name: str, embedding_dim: int) -> None:
        """Idempotente: crea la collection (se manca) e si assicura che gli indici esistano."""
        if not self.collection_exists(collection_name):
            self.client.create_collection(
                collection_name=collection_name,
                vectors_config={
                    "dense": VectorParams(size=embedding_dim, distance=Distance.COSINE)
                },
                sparse_vectors_config={
                    "sparse": SparseVectorParams(
                        index=SparseIndexParams(on_disk=False),
                        modifier=Modifier.IDF,  # necessario per BM25: Qdrant calcola l'IDF
                    )
                },
            )
            logger.info("Collection '%s' created.", collection_name)
        else:
            logger.debug("Collection '%s' already exists.", collection_name)

        self._ensure_payload_indexes(collection_name)

    def _ensure_payload_indexes(self, collection_name: str) -> None:
        # Ogni create_payload_index costa ~2 secondi anche se l'indice esiste gia': si creano
        # solo quelli che mancano (cosi' un'ingestion su una collection pronta non li ripete).
        existing = set((self.client.get_collection(collection_name).payload_schema or {}).keys())
        for field in KEYWORD_INDEXES:
            if field not in existing:
                self.client.create_payload_index(
                    collection_name=collection_name,
                    field_name=field,
                    field_schema=PayloadSchemaType.KEYWORD,
                )
        # company_id e' la chiave di multitenancy: indice "tenant" (storage ottimizzato per azienda)
        if "company_id" not in existing:
            self.client.create_payload_index(
                collection_name=collection_name,
                field_name="company_id",
                field_schema=KeywordIndexParams(type=KeywordIndexType.KEYWORD, is_tenant=True),
            )
        for field in INTEGER_INDEXES:
            if field not in existing:
                self.client.create_payload_index(
                    collection_name=collection_name,
                    field_name=field,
                    field_schema=PayloadSchemaType.INTEGER,
                )

    def collection_exists(self, collection_name: str) -> bool:
        return self.client.collection_exists(collection_name)

    def delete_collection(self, collection_name: str) -> None:
        if self.collection_exists(collection_name):
            self.client.delete_collection(collection_name=collection_name)
            logger.info("Collection '%s' deleted.", collection_name)

    # ------------------------------------------------------------------ #
    # Write
    # ------------------------------------------------------------------ #
    @staticmethod
    def _point_id(doc_id: str, chunk_index: int, revision: str = "") -> str:
        """ID deterministico per documento + revisione + chunk: una nuova versione ha punti propri,
        quindi si scrive accanto alla precedente senza toccarla."""
        return str(uuid.uuid5(uuid.UUID(doc_id), f"{revision}:{chunk_index}"))

    @staticmethod
    def _vectors(embedding: list[float], indices: list[int], values: list[float]) -> dict:
        # Dense e sparse vanno INSIEME nel campo `vector` (PointStruct non ha `sparse_vector`).
        return {
            "dense": embedding,
            "sparse": SparseVector(indices=indices, values=values),
        }

    @staticmethod
    def _base_payload(doc_metadata: dict) -> dict:
        return {
            "company_id": doc_metadata["company_id"],
            "doc_id": doc_metadata["doc_id"],
            "doc_name": doc_metadata["doc_name"],
            "source_type": doc_metadata["source_type"],
            "doc_type": doc_metadata["doc_type"],
            "language": doc_metadata["language"],
            "date": doc_metadata["date"],
            "date_ts": doc_metadata["date_ts"],
            "content_hash": doc_metadata.get("content_hash"),
            "revision": doc_metadata.get("revision", ""),
        }

    def save_emb_doc(
        self,
        collection_name: str,
        chunks,
        embeddings: list[list[float]],
        sparse_vectors: list[tuple[list[int], list[float]]],
        doc_metadata: dict,
    ) -> None:
        points = []
        for chunk, embedding, (indices, values) in zip(chunks, embeddings, sparse_vectors, strict=True):
            chunk_index = chunk.metadata["chunk_index"]  # assegnato in ingestion (globale, non per batch)

            payload = {
                **self._base_payload(doc_metadata),
                "text": chunk.page_content,
                "source": chunk.metadata.get("source", "unknown"),
                "chunk_index": chunk_index,
            }
            # `page` esiste solo per i PDF: per DOCX/TXT non lo scrivo
            if chunk.metadata.get("page") is not None:
                payload["page"] = chunk.metadata["page"]

            points.append(
                PointStruct(
                    id=self._point_id(doc_metadata["doc_id"], chunk_index, doc_metadata.get("revision", "")),
                    vector=self._vectors(embedding, indices, values),
                    payload=payload,
                )
            )

        self.client.upsert(collection_name=collection_name, points=points)

    def save_emb_faq(
        self,
        collection_name: str,
        faq_rows: list[dict],
        embeddings: list[list[float]],
        sparse_vectors: list[tuple[list[int], list[float]]],
        doc_metadata: dict,
    ) -> None:
        """Each faq_row must contain: question, answer, category, chunk_index."""
        points = []
        for row, embedding, (indices, values) in zip(faq_rows, embeddings, sparse_vectors, strict=True):
            points.append(
                PointStruct(
                    id=self._point_id(
                        doc_metadata["doc_id"], row["chunk_index"], doc_metadata.get("revision", "")
                    ),
                    vector=self._vectors(embedding, indices, values),
                    payload={
                        **self._base_payload(doc_metadata),
                        "text": row["question"],
                        "answer": row["answer"],
                        "category": row["category"],
                        "source": "faq",
                        "chunk_index": row["chunk_index"],
                    },
                )
            )

        self.client.upsert(collection_name=collection_name, points=points)

    def count_by_doc_id(self, collection_name: str, doc_id: str, company_id: str) -> int:
        """Quanti punti ha un documento di un'azienda (0 se la collection non esiste)."""
        if not self.collection_exists(collection_name):
            return 0
        return self.client.count(
            collection_name=collection_name,
            count_filter=Filter(
                must=[
                    FieldCondition(key="company_id", match=MatchValue(value=company_id)),
                    FieldCondition(key="doc_id", match=MatchValue(value=doc_id)),
                ]
            ),
            exact=True,
        ).count

    def delete_by_doc_id(self, collection_name: str, doc_id: str, company_id: str) -> None:
        """Rimuove tutti i punti di un documento di UN'azienda (prima di reinserire una nuova versione)."""
        if not self.collection_exists(collection_name):
            return
        self.client.delete(
            collection_name=collection_name,
            points_selector=FilterSelector(
                filter=Filter(
                    must=[
                        FieldCondition(key="company_id", match=MatchValue(value=company_id)),
                        FieldCondition(key="doc_id", match=MatchValue(value=doc_id)),
                    ]
                )
            ),
        )
        logger.info("Deleted existing points for company=%s doc_id=%s.", company_id, doc_id)

    def delete_revision(self, collection_name: str, doc_id: str, company_id: str, revision: str) -> None:
        """Rimuove i punti di UNA revisione (una nuova versione che non e' andata a buon fine)."""
        self._delete_where(
            collection_name,
            Filter(must=[*self._document_conditions(doc_id, company_id), self._match("revision", revision)]),
        )

    def delete_other_revisions(
        self, collection_name: str, doc_id: str, company_id: str, keep_revision: str
    ) -> None:
        """Rimuove tutto cio' che del documento NON appartiene a `keep_revision` (le versioni superate,
        compresi i punti scritti prima che esistessero le revisioni)."""
        self._delete_where(
            collection_name,
            Filter(
                must=self._document_conditions(doc_id, company_id),
                must_not=[self._match("revision", keep_revision)],
            ),
        )

    @staticmethod
    def _match(key: str, value: str) -> FieldCondition:
        return FieldCondition(key=key, match=MatchValue(value=value))

    def _document_conditions(self, doc_id: str, company_id: str) -> list[Condition]:
        return [self._match("company_id", company_id), self._match("doc_id", doc_id)]

    def _delete_where(self, collection_name: str, query_filter: Filter) -> None:
        if not self.collection_exists(collection_name):
            return
        self.client.delete(
            collection_name=collection_name, points_selector=FilterSelector(filter=query_filter)
        )

    def delete_by_company(self, collection_name: str, company_id: str) -> None:
        """Rimuove TUTTI i punti di un'azienda (cancellazione dell'azienda)."""
        if not self.collection_exists(collection_name):
            return
        self.client.delete(
            collection_name=collection_name,
            points_selector=FilterSelector(
                filter=Filter(
                    must=[FieldCondition(key="company_id", match=MatchValue(value=company_id))]
                )
            ),
        )
        logger.info("Deleted all points of company=%s.", company_id)

    # ------------------------------------------------------------------ #
    # Search
    # ------------------------------------------------------------------ #
    def search(
        self,
        collection_name: str,
        company_id: str,
        query_embedding_dense: list[float],
        query_embedding_sparse: tuple[list[int], list[float]] | None,
        top_k: int = 5,
        source_type: str | None = None,
        category: str | None = None,
        language: str | None = None,
        doc_type: str | None = None,
        date_from: str | None = None,
    ):
        query_filter = self._build_filter(
            company_id=company_id,
            source_type=source_type,
            category=category,
            language=language,
            doc_type=doc_type,
            date_from=date_from,
        )
        prefetch_limit = top_k * 2

        # Il filtro va messo in OGNI prefetch: quello di primo livello non si propaga
        # ai prefetch, che altrimenti pescano candidati fuori filtro.
        prefetch = [
            Prefetch(
                query=query_embedding_dense,
                using="dense",
                filter=query_filter,
                limit=prefetch_limit,
            )
        ]
        if query_embedding_sparse is not None:
            sparse_indices, sparse_values = query_embedding_sparse
            prefetch.append(
                Prefetch(
                    query=SparseVector(indices=sparse_indices, values=sparse_values),
                    using="sparse",
                    filter=query_filter,
                    limit=prefetch_limit,
                )
            )

        try:
            response = self.client.query_points(
                collection_name=collection_name,
                prefetch=prefetch,
                query=FusionQuery(fusion=Fusion.RRF),
                query_filter=query_filter,
                limit=top_k,
                with_payload=True,
            )
        except UnexpectedResponse as e:
            # Installazione nuova: la collection nasce col primo documento. Non e' un errore.
            if e.status_code == 404 and not self.collection_exists(collection_name):
                return []
            raise
        return response.points

    def _build_filter(
        self,
        company_id: str,
        source_type: str | None = None,
        category: str | None = None,
        language: str | None = None,
        doc_type: str | None = None,
        date_from: str | None = None,
    ) -> Filter:
        if not company_id:
            raise ValueError("company_id is required for every search.")
        # Filtro tenant: sempre presente, e' cio' che isola le aziende.
        conditions: list[Condition] = [FieldCondition(key="company_id", match=MatchValue(value=company_id))]

        for key, value in (
            ("source_type", source_type),
            ("category", category),
            ("language", language),
            ("doc_type", doc_type),
        ):
            if value is not None:
                conditions.append(FieldCondition(key=key, match=MatchValue(value=value)))

        if date_from is not None:
            # `date` e' salvata come stringa YYYY-MM-DD: filtro sul timestamp numerico `date_ts`
            ts = int(
                datetime.strptime(date_from, "%Y-%m-%d").replace(tzinfo=UTC).timestamp()
            )
            conditions.append(FieldCondition(key="date_ts", range=Range(gte=ts)))

        return Filter(must=conditions)