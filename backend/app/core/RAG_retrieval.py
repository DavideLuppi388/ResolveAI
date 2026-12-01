import hashlib
import json
import logging
import re
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from fastembed import SparseTextEmbedding
from openai import OpenAI

from backend.app.core.metrics import Metrics
from backend.database.qdrant.qdrant_database import Qdrant
from backend.database.redis.redis_database import Redis

logger = logging.getLogger(__name__)

# Reranker: riceve (query, [testi]) e restituisce uno score per ogni testo.
Reranker = Callable[[str, list[str]], list[float]]

REWRITE_PROMPT = """
You rewrite the last user message of a customer support chat into a standalone
question, using the conversation history only to resolve references
(e.g. "and if it was already shipped?").
Rules:
- Keep the SAME language as the user message
- Do not answer the question
- If the message is already standalone, return it unchanged
Return ONLY the rewritten question.
"""

QUERY_EXPANSION_PROMPT = """
You are a query expansion assistant for a customer support RAG system.

Generate 3 alternative reformulations of the user's question. Each one must:
- Preserve the original intent exactly
- Use different vocabulary and sentence structure
- Be concise
- Be in the SAME language as the original question

Return ONLY a JSON object: {"queries": ["...", "...", "..."]}
"""

# Le riformulazioni dipendono dal prompt: se cambia, le vecchie non si riusano.
EXPANSION_KIND = f"expansion:{hashlib.sha1(QUERY_EXPANSION_PROMPT.encode()).hexdigest()[:8]}"


# --------------------------------------------------------------------------- #
# Public entry point
# --------------------------------------------------------------------------- #
def retrieve(
    query: str,
    redis: Redis,
    collection_name: str,
    company_id: str,
    openai_client: OpenAI,
    qdrant_client: Qdrant,
    openai_emb_model: str,
    bm25_model: SparseTextEmbedding,
    top_k: int = 5,
    candidate_k: int = 20,
    history: list[dict] | None = None,
    reranker: Reranker | None = None,
    min_rerank_score: float = 0.0,
    min_score_ratio: float = 0.3,
    max_context_chars: int = 6000,
    llm_model: str = "gpt-4.1-mini",
    source_type: str | None = None,
    category: str | None = None,
    language: str | None = None,
    doc_type: str | None = None,
    date_from: str | None = None,
    metrics: Metrics | None = None,
) -> tuple[str, list[dict]]:
    """
    Retrieval pipeline:
        0. Rewrite the query as standalone (uses chat history)
        1. Query expansion (original query first + 3 reformulations)
        2. Embeddings (dense + sparse) with Redis cache
        3. Hybrid search on Qdrant, in parallel, `candidate_k` hits per query
        4. RRF fusion across queries
        5. Optional cross-encoder rerank + absolute relevance threshold
        6. Context building with citation markers and size budget

    Returns:
        context : string to inject in the LLM prompt ("" if nothing relevant)
        sources : citation metadata for the frontend
    """
    metrics = metrics or Metrics()
    standalone = rewrite_query(query, history, openai_client, llm_model, metrics)
    queries = _expand_query(standalone, openai_client, llm_model, metrics, redis, company_id)

    logger.info("Original query: %s", query)
    logger.info("Standalone query: %s", standalone)
    logger.info("Expanded queries: %s", queries)

    dense_embs, sparse_embs = _embed_queries(
        queries, redis, company_id, openai_client, openai_emb_model, bm25_model, metrics
    )

    with metrics.stage("search"):
        results_per_query = _search_all(
            dense_embeddings=dense_embs,
            sparse_embeddings=sparse_embs,
            qdrant_client=qdrant_client,
            collection_name=collection_name,
            company_id=company_id,
            top_k=candidate_k,
            source_type=source_type,
            category=category,
            language=language,
            doc_type=doc_type,
            date_from=date_from,
        )

    with metrics.stage("ranking"):
        fused = _rrf_fusion(results_per_query)

        if reranker is not None:
            final = _rerank(standalone, fused, reranker, min_rerank_score, top_k)
        else:
            # Senza reranker lo score RRF e' solo relativo: filtro per rapporto.
            if fused:
                top = fused[0].score
                fused = [p for p in fused if p.score >= top * min_score_ratio]
            final = fused[:top_k]

        return _build_context(final, max_context_chars)


# --------------------------------------------------------------------------- #
# Step 0-1: query rewriting & expansion
# --------------------------------------------------------------------------- #
def rewrite_query(
    query: str,
    history: list[dict] | None,
    openai_client: OpenAI,
    model: str,
    metrics: Metrics | None = None,
) -> str:
    """La domanda resa autonoma con l'aiuto della cronologia ("the cause?" -> "the cause of error E05?").
    Senza cronologia, o se la chiamata fallisce, e' la domanda stessa."""
    if not history:
        return query

    metrics = metrics or Metrics()
    recent = history[-6:]
    transcript = "\n".join(f"{m['role']}: {m['content']}" for m in recent)
    try:
        with metrics.stage("rewrite"):
            response = openai_client.chat.completions.create(
                model=model,
                temperature=0,
                messages=[
                    {"role": "system", "content": REWRITE_PROMPT},
                    {"role": "user", "content": f"History:\n{transcript}\n\nLast message: {query}"},
                ],
            )
        metrics.add_response("rewrite", response)
        rewritten = (response.choices[0].message.content or "").strip()
        return rewritten or query
    except Exception:
        logger.exception("Query rewriting failed, using original query.")
        return query


def _expand_query(
    query: str,
    openai_client: OpenAI,
    model: str,
    metrics: Metrics | None = None,
    redis: Redis | None = None,
    company_id: str = "",
) -> list[str]:
    """La domanda piu' tre riformulazioni. Le riformulazioni di una domanda gia' fatta si leggono da Redis:
    si risparmia la chiamata al modello e, essendo le stesse, anche tutti gli embedding sono in cache."""
    metrics = metrics or Metrics()
    kind = f"{EXPANSION_KIND}:{model}"
    if redis is not None:
        with metrics.stage("expansion"):
            cached = redis.get_emb(company_id, query, kind)
        if isinstance(cached, list) and cached and all(isinstance(q, str) and q.strip() for q in cached):
            metrics.expansion_cached = True
            return list(dict.fromkeys([query, *cached]))
    try:
        with metrics.stage("expansion"):
            response = openai_client.chat.completions.create(
                model=model,
                temperature=0,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": QUERY_EXPANSION_PROMPT},
                    {"role": "user", "content": query},
                ],
            )
        metrics.add_response("expansion", response)
        raw = (response.choices[0].message.content or "").strip()
        raw = re.sub(r"^```(?:json)?|```$", "", raw).strip()
        data = json.loads(raw)
        reformulations = data["queries"] if isinstance(data, dict) else data
        if not isinstance(reformulations, list):
            raise ValueError("expansion is not a list")
        reformulations = [q.strip() for q in reformulations if isinstance(q, str) and q.strip()][:3]
    except Exception:
        logger.exception("Query expansion failed, falling back to original query.")
        return [query]   # il ripiego non si salva: la prossima volta si riprova

    if redis is not None and reformulations:
        redis.set_emb(company_id, query, kind, reformulations)

    # Query originale per prima, senza duplicati (preserva l'ordine)
    return list(dict.fromkeys([query, *reformulations]))


# --------------------------------------------------------------------------- #
# Step 2: embeddings with cache
# --------------------------------------------------------------------------- #
def _embed_queries(
    queries: list[str],
    redis: Redis,
    company_id: str,
    openai_client: OpenAI,
    openai_emb_model: str,
    bm25_model: SparseTextEmbedding,
    metrics: Metrics | None = None,
) -> tuple[list[list[float]], list[tuple[list[int], list[float]]]]:
    metrics = metrics or Metrics()
    # Il nome del modello e' nella chiave: cambiando modello non si leggono vettori vecchi.
    dense_kind = f"dense:{openai_emb_model}"
    sparse_kind = "sparse:bm25"

    dense_by_q: dict[str, list[float]] = {}
    sparse_by_q: dict[str, Any] = {}  # (indices, values): tupla da fastembed, lista dalla cache
    missed: list[str] = []

    with metrics.stage("cache_lookup"):
        for q in queries:
            dense = redis.get_emb(company_id, q, dense_kind)
            sparse = redis.get_emb(company_id, q, sparse_kind)
            if dense is not None and sparse is not None:
                dense_by_q[q] = dense
                sparse_by_q[q] = sparse
                metrics.cache_hits += 1
                logger.debug("Cache hit for query: %s", q)
            else:
                missed.append(q)
                metrics.cache_misses += 1

    if missed:
        with metrics.stage("embedding"):
            response = openai_client.embeddings.create(model=openai_emb_model, input=missed)
            new_dense = [item.embedding for item in response.data]
            # query_embed (non embed): pesi corretti per le query BM25
            new_sparse = [
                (r.indices.tolist(), r.values.tolist()) for r in bm25_model.query_embed(missed)
            ]
        metrics.add_response("embedding", response)
        with metrics.stage("cache_write"):
            for q, d, s in zip(missed, new_dense, new_sparse, strict=True):
                redis.set_emb(company_id, q, dense_kind, d)
                redis.set_emb(company_id, q, sparse_kind, s)
                dense_by_q[q] = d
                sparse_by_q[q] = s

    # Stesso ordine di `queries`
    return [dense_by_q[q] for q in queries], [sparse_by_q[q] for q in queries]


# --------------------------------------------------------------------------- #
# Step 3: parallel hybrid search
# --------------------------------------------------------------------------- #
def _search_all(
    dense_embeddings: list[list[float]],
    sparse_embeddings: list[tuple[list[int], list[float]]],
    qdrant_client: Qdrant,
    collection_name: str,
    company_id: str,
    top_k: int,
    source_type: str | None,
    category: str | None,
    language: str | None,
    doc_type: str | None,
    date_from: str | None,
) -> list[list]:
    """Una lista di hit per ogni query (cosi' i ranghi restano corretti)."""

    def _one(dense_emb, sparse_emb):
        return qdrant_client.search(
            collection_name=collection_name,
            company_id=company_id,
            query_embedding_dense=dense_emb,
            query_embedding_sparse=sparse_emb,
            top_k=top_k,
            source_type=source_type,
            category=category,
            language=language,
            doc_type=doc_type,
            date_from=date_from,
        )

    with ThreadPoolExecutor(max_workers=max(1, len(dense_embeddings))) as pool:
        return list(pool.map(_one, dense_embeddings, sparse_embeddings))


# --------------------------------------------------------------------------- #
# Step 4: RRF
# --------------------------------------------------------------------------- #
def _point_key(point) -> tuple:
    return (point.payload["doc_id"], point.payload["chunk_index"])


def _rrf_fusion(results_per_query: list[list], k: int = 60) -> list:
    rrf_scores: dict[tuple, float] = defaultdict(float)
    seen: dict[tuple, Any] = {}

    for hits in results_per_query:
        for rank, point in enumerate(hits, start=1):
            key = _point_key(point)
            rrf_scores[key] += 1 / (k + rank)
            seen.setdefault(key, point)

    for key, point in seen.items():
        point.score = rrf_scores[key]

    return sorted(seen.values(), key=lambda p: p.score, reverse=True)


# --------------------------------------------------------------------------- #
# Step 5: rerank
# --------------------------------------------------------------------------- #
def _rerank(
    query: str, points: list, reranker: Reranker, min_score: float, top_k: int
) -> list:
    if not points:
        return []

    # Il reranker valuta i primi N candidati (limita costo e latenza)
    candidates = points[:top_k * 3]
    texts = [_point_text(p) for p in candidates]

    try:
        scores = reranker(query, texts)
        
    except Exception:
        logger.exception("Reranker failed, falling back to RRF order.")
        return candidates[:top_k]

    for point, score in zip(candidates, scores, strict=True):
        point.score = score

    ranked = sorted(candidates, key=lambda p: p.score, reverse=True)
    # Soglia assoluta: se nulla e' pertinente, nessun contesto -> "non lo so"
    return [p for p in ranked if p.score >= min_score][:top_k]


def _point_text(point) -> str:
    payload = point.payload
    if payload.get("source_type") == "faq":
        return f"{payload['text']}\n{payload.get('answer', '')}"
    return payload["text"]


# --------------------------------------------------------------------------- #
# Step 6: context
# --------------------------------------------------------------------------- #
def _build_context(points: list, max_chars: int) -> tuple[str, list[dict]]:
    context_parts: list[str] = []
    sources: list[dict] = []
    used = 0

    for point in points:
        payload = point.payload
        is_faq = payload.get("source_type") == "faq"
        page = payload.get("page")
        page_label = page + 1 if isinstance(page, int) else None  # PyPDF parte da 0

        i = len(sources) + 1
        if is_faq:
            header = f"[{i}] ({payload['doc_name']})"
            text = f"Q: {payload['text']}\nA: {payload.get('answer', '')}"
        else:
            header = f"[{i}] ({payload['doc_name']}" + (f", p.{page_label})" if page_label else ")")
            text = payload["text"]

        block = f"{header}\n{text}"
        if used + len(block) > max_chars and sources:
            break
        used += len(block)

        context_parts.append(block)
        sources.append(
            {
                "index": i,
                "doc_name": payload["doc_name"],
                "source_type": payload.get("source_type"),
                "doc_type": payload.get("doc_type"),
                "category": payload.get("category"),
                "page": page_label,
                "chunk_index": payload.get("chunk_index"),
                "score": round(float(point.score), 4),
            }
        )

    return "\n\n".join(context_parts), sources
