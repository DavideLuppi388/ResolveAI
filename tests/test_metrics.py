"""Tempi e token raccolti per fase, senza chiamare OpenAI."""

import json
import time
from types import SimpleNamespace

from backend.app.core import generation
from backend.app.core.generation import RagDeps, answer_question
from backend.app.core.metrics import Metrics
from backend.app.core.RAG_retrieval import _embed_queries


def test_stages_with_the_same_name_add_up():
    metrics = Metrics()
    for _ in range(2):
        with metrics.stage("search"):
            time.sleep(0.01)
    assert 18 <= metrics.stages_ms["search"] < 500


def test_a_failing_stage_is_still_timed():
    metrics = Metrics()
    try:
        with metrics.stage("expansion"):
            raise RuntimeError("boom")
    except RuntimeError:
        pass
    assert "expansion" in metrics.stages_ms


def test_tokens_come_from_the_response_usage():
    metrics = Metrics()
    metrics.add_response("generation", SimpleNamespace(usage=SimpleNamespace(prompt_tokens=100, completion_tokens=20)))
    metrics.add_response("generation", SimpleNamespace(usage=SimpleNamespace(prompt_tokens=5, completion_tokens=1)))
    metrics.add_response("expansion", SimpleNamespace(usage=None))   # nessun dato: nessun errore
    metrics.add_tokens("guardrails", None, None)
    assert metrics.tokens["generation"] == {"input": 105, "output": 21}
    assert metrics.total_tokens() == {"input": 105, "output": 21}


class _Cache:
    def __init__(self, stored):
        self.stored = stored

    def get_emb(self, company_id, query, kind):
        return self.stored.get((query, kind))

    def set_emb(self, company_id, query, kind, value):
        self.stored[(query, kind)] = value


class _Embeddings:
    def create(self, model, input):
        usage = SimpleNamespace(prompt_tokens=7 * len(input), completion_tokens=0)
        return SimpleNamespace(data=[SimpleNamespace(embedding=[0.1]) for _ in input], usage=usage)


class _Bm25:
    def query_embed(self, texts):
        return [SimpleNamespace(indices=SimpleNamespace(tolist=lambda: [1]), values=SimpleNamespace(tolist=lambda: [1.0]))
                for _ in texts]


def test_cache_hits_misses_and_embedding_tokens_are_counted():
    client = SimpleNamespace(embeddings=_Embeddings())
    cache = _Cache({("known", "dense:m"): [0.5], ("known", "sparse:bm25"): [[1], [1.0]]})
    metrics = Metrics()

    _embed_queries(["known", "new one", "new two"], cache, "c", client, "m", _Bm25(), metrics)
    assert (metrics.cache_hits, metrics.cache_misses) == (1, 2)
    assert metrics.tokens["embedding"]["input"] == 14   # solo le due query nuove

    again = Metrics()
    _embed_queries(["known", "new one", "new two"], cache, "c", client, "m", _Bm25(), again)
    assert (again.cache_hits, again.cache_misses) == (3, 0)
    assert "embedding" not in again.tokens and "embedding" not in again.stages_ms   # niente chiamata a OpenAI


def test_answer_question_fills_the_metrics(monkeypatch):
    reply = json.dumps({"language": "English", "answer_found": True, "answer": "Yes [1].", "used_sources": [1]})
    response = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=reply))],
        usage=SimpleNamespace(prompt_tokens=300, completion_tokens=12),
    )
    monkeypatch.setattr(generation, "retrieve", lambda **kw: ("ctx", [{"index": 1, "doc_name": "Manual"}]))
    monkeypatch.setattr(generation, "_create", lambda client, **kw: response)

    class Guard:
        def begin(self, question, history, company_name, documents, metrics=None):
            metrics.add_tokens("guardrails", 50, 5)
            return SimpleNamespace(text=question, wait=lambda: question)

    deps = RagDeps(redis=None, qdrant=None, openai_client=None, llm_client=None, collection_name="c",
                   company_id="x", emb_model="m", bm25_model=None, input_guard=Guard())
    metrics = Metrics()
    result = answer_question("How long?", [], deps, metrics=metrics)

    assert result.answer == "Yes [1]."
    assert set(metrics.stages_ms) == {"guardrails", "generation"}
    assert metrics.tokens == {"guardrails": {"input": 50, "output": 5}, "generation": {"input": 300, "output": 12}}


# ---------------------------------------------------------------------------
# Riformulazioni in cache
# ---------------------------------------------------------------------------
class _Chat:
    """Un client OpenAI finto che conta le chiamate di chat."""

    def __init__(self, content):
        self.calls = 0
        self.content = content
        self.completions = self
        self.chat = self

    def create(self, **kwargs):
        self.calls += 1
        message = SimpleNamespace(content=self.content)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)],
                               usage=SimpleNamespace(prompt_tokens=90, completion_tokens=40))


def _expand(client, cache, metrics):
    from backend.app.core.RAG_retrieval import _expand_query

    return _expand_query("How long is the warranty?", client, "gpt", metrics, cache, "company-1")


def test_the_expansion_of_a_repeated_question_comes_from_the_cache():
    client = _Chat(json.dumps({"queries": ["warranty duration", "how many months of warranty", "warranty length"]}))
    cache = _Cache({})

    first, again = Metrics(), Metrics()
    queries = _expand(client, cache, first)
    assert client.calls == 1 and not first.expansion_cached and first.tokens["expansion"]["input"] == 90

    assert _expand(client, cache, again) == queries
    assert client.calls == 1                       # nessuna seconda chiamata al modello
    assert again.expansion_cached and "expansion" not in again.tokens
    assert queries[0] == "How long is the warranty?" and len(queries) == 4


def test_a_failed_expansion_is_not_cached():
    client = _Chat("this is not json")
    cache = _Cache({})
    assert _expand(client, cache, Metrics()) == ["How long is the warranty?"]
    assert cache.stored == {}                       # alla prossima domanda si riprova


def test_a_corrupt_cached_expansion_is_ignored():
    from backend.app.core.RAG_retrieval import EXPANSION_KIND

    client = _Chat(json.dumps({"queries": ["a", "b", "c"]}))
    cache = _Cache({("How long is the warranty?", f"{EXPANSION_KIND}:gpt"): [1, None]})
    metrics = Metrics()
    assert len(_expand(client, cache, metrics)) == 4 and client.calls == 1 and not metrics.expansion_cached


def test_without_redis_the_expansion_is_always_generated():
    from backend.app.core.RAG_retrieval import _expand_query

    client = _Chat(json.dumps({"queries": ["a", "b", "c"]}))
    _expand_query("q", client, "gpt")
    _expand_query("q", client, "gpt")
    assert client.calls == 2
