import json
from collections import defaultdict

from fastembed import SparseTextEmbedding
from openai import OpenAI

from backend.database.qdrant.qdrant_database import Qdrant
from backend.database.redis.redis_database import Redis



QUERY_EXPANSION_PROMPT = """
You are a query expansion assistant for a customer support RAG system.

Your task is to generate 3 alternative reformulations of the user's question.
Each reformulation must:
- Preserve the original intent exactly
- Use different vocabulary and sentence structure
- Be concise
- Be in the SAME language as the original question

Return ONLY a JSON array of 3 strings, no preamble, no explanation, no markdown.

Example input:
"How do I return a product?"

Example output:
["product return procedure", "how to send back an item I purchased", "refund and return policy for orders"]
"""

def retrieve(
    query: str,
    redis: Redis,
    collection_name: str,
    openai_client: OpenAI,
    qdrant_client: Qdrant,
    openai_emb_model: str,
    bm25_model: SparseTextEmbedding,
    top_k: int = 5,
    source_type: str | None = None,
    category: str | None = None,
    language: str | None = None,
    doc_type: str | None = None,
    date_from: str | None = None,
) -> tuple[str, list[dict]]:
    
    """
    Full retrieval pipeline:
        1. Query expansion (multi-query)
        2. Hybrid search (dense + sparse) for each query
        3. RRF fusion across queries
        4. Context building with citation markers

    Returns:
        context : formatted string to inject into the LLM prompt
        sources : list of dicts with citation metadata for the frontend
    """
    
    queries = _expand_query(query, openai_client)
    
    dense_embeddings, sparse_embeddings = _embed_queries(queries, redis, collection_name, openai_client, openai_emb_model, bm25_model)

    raw_results = _search_all(
        dense_embeddings=dense_embeddings,
        sparse_embeddings=sparse_embeddings,
        qdrant_client=qdrant_client,
        collection_name=collection_name,
        top_k=top_k,
        source_type=source_type,
        category=category,
        language=language,
        doc_type=doc_type,
        date_from=date_from,
    )

    fused = _rrf_fusion(raw_results, top_k=top_k)
    return _build_context(fused)

def _expand_query(query: str, openai_client: OpenAI) -> list[str]:
    
    response = openai_client.chat.completions.create(
        model="gpt-4.1-mini",
        messages=[
            {"role": "system", "content": QUERY_EXPANSION_PROMPT},
            {"role": "user", "content": query},
        ],
    )

    try:
        reformulations = json.loads(response.choices[0].message.content)
    except json.JSONDecodeError:
        print("Query expansion failed, falling back to original query.")
        return [query]

    return reformulations + [query]


def _embed_queries(
    queries: list[str],
    redis: Redis,
    collection_name: str,
    openai_client: OpenAI,
    openai_emb_model: str,
    bm25_model: SparseTextEmbedding,
) -> tuple[list[list[float]], list[tuple[list[int], list[float]]]]:
    
    dense_embeddings = []
    sparse_embeddings = []
    missed_queries = []

    for q in queries:
        dense = redis.get_emb(collection_name, q, "dense")
        sparse = redis.get_emb(collection_name, q, "sparse")

        if dense is not None and sparse is not None:
            dense_embeddings.append(dense)
            sparse_embeddings.append(sparse)
        else:
            missed_queries.append(q)

    if missed_queries:
        dense_response = openai_client.embeddings.create(model=openai_emb_model, input=missed_queries)
        new_dense = [item.embedding for item in dense_response.data]

        sparse_results = list(bm25_model.embed(missed_queries))
        new_sparse = [(r.indices.tolist(), r.values.tolist()) for r in sparse_results]

        for q, d, s in zip(missed_queries, new_dense, new_sparse):
            redis.set_emb(collection_name, q, "dense", d)
            redis.set_emb(collection_name, q, "sparse", s)

        dense_embeddings.extend(new_dense)
        sparse_embeddings.extend(new_sparse)

    return dense_embeddings, sparse_embeddings


def _search_all(
    dense_embeddings: list[list[float]],
    sparse_embeddings: list[tuple[list[int], list[float]]],
    qdrant_client: Qdrant,
    collection_name: str,
    top_k: int,
    source_type: str | None,
    category: str | None,
    language: str | None,
    doc_type: str | None,
    date_from: str | None,
) -> list:

    results = []

    for dense_emb, sparse_emb in zip(dense_embeddings, sparse_embeddings):
        hits = qdrant_client.search(
            collection_name=collection_name,
            query_embedding_dense=dense_emb,
            query_embedding_sparse=sparse_emb,
            top_k=top_k,
            source_type=source_type,
            category=category,
            language=language,
            doc_type=doc_type,
            date_from=date_from,
        )
        results.extend(hits)

    return results


def _rrf_fusion(results: list, top_k: int, k: int = 60) -> list:

    rrf_scores: dict[tuple, float] = defaultdict(float)

    for query_idx in range(0, len(results), top_k):
        query_results = results[query_idx : query_idx + top_k]
        for rank, point in enumerate(query_results):
            key = (point.payload["doc_id"], point.payload["chunk_index"])
            rrf_scores[key] += 1 / (rank + k)

    # deduplicate — first occurrence wins, score is overwritten below
    seen: dict[tuple, object] = {}
    for point in results:
        key = (point.payload["doc_id"], point.payload["chunk_index"])
        if key not in seen:
            seen[key] = point

    for key, point in seen.items():
        point.score = rrf_scores[key]

    return sorted(seen.values(), key=lambda p: p.score, reverse=True)


def _build_context(fused: list) -> tuple[str, list[dict]]:

    context_parts = []
    sources = []

    for i, point in enumerate(fused, start=1):
        payload = point.payload

        if payload["source_type"] == "faq":
            header = f"[{i}] ({payload['doc_name']})"
            text = f"Q: {payload['text']}\nA: {payload['answer']}"
        else:
            header = f"[{i}] ({payload['doc_name']}, p.{payload['page']})"
            text = payload["text"]

        context_parts.append(f"{header}\n{text}")
        sources.append({
            "index":    i,
            "doc_name": payload["doc_name"],
            "doc_type": payload["source_type"],
            "page":     payload.get("page"),
        })

    return "\n\n".join(context_parts), sources