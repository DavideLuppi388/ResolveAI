"""La risposta strutturata del modello diventa testo + fonti coerenti; la domanda passa dal guardrail."""

import json

import pytest

from backend.app.core import generation
from backend.app.core.generation import RagDeps, answer_question, finalize_answer
from backend.app.core.input_guard import GuardrailBlocked

SOURCES = [{"index": 1, "doc_name": "Manual"}, {"index": 2, "doc_name": "FAQ"}, {"index": 3, "doc_name": "Policy"}]


def model_reply(answer: str, found: bool = True, used: list[int] | None = None) -> str:
    return json.dumps({"language": "English", "answer_found": found, "answer": answer, "used_sources": used or []})


def cited(sources) -> list[int]:
    return [s["index"] for s in sources]


def test_markers_in_the_text_are_the_sources():
    answer, sources = finalize_answer(model_reply("Yes [2]. Within 30 days [1].", used=[1, 2, 3]), SOURCES)
    assert answer == "Yes [2]. Within 30 days [1]." and cited(sources) == [1, 2]


def test_missing_markers_are_added_from_the_declared_sources():
    answer, sources = finalize_answer(model_reply("We accept Mastercard.", used=[2, 2, 9]), SOURCES)
    assert answer == "We accept Mastercard. [2]" and cited(sources) == [2]


def test_invented_markers_are_removed():
    answer, sources = finalize_answer(model_reply("Two years [1] [7].", used=[1]), SOURCES)
    assert answer == "Two years [1]." and cited(sources) == [1]


@pytest.mark.parametrize("text", ["Non ho abbastanza informazioni [1].", "Hello! How can I help you?"])
def test_no_sources_when_nothing_was_found(text):
    answer, sources = finalize_answer(model_reply(text, found=False, used=[1]), SOURCES)
    assert "[" not in answer and sources == []


def test_no_context_no_sources():
    answer, sources = finalize_answer(model_reply("Two years [1].", used=[1]), [])
    assert answer == "Two years." and sources == []


def test_unstructured_reply_is_kept_as_text():
    answer, sources = finalize_answer("Plain text [3].", SOURCES)
    assert answer == "Plain text [3]." and cited(sources) == [3]


class _Guard:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result, error, []

    def check(self, question, history, company_name, documents):
        self.calls.append((question, history, company_name, documents))
        if self.error:
            raise self.error
        return self.result or question


def _deps(guard) -> RagDeps:
    return RagDeps(redis=None, qdrant=None, openai_client=None, llm_client=None, collection_name="c",
                   company_id="x", emb_model="m", bm25_model=None, input_guard=guard, company_name="Acme",
                   company_documents=["Manual"])


def test_the_question_used_by_the_rag_is_the_one_returned_by_the_guard(monkeypatch):
    seen = {}

    def fake_retrieve(**kwargs):
        seen["query"] = kwargs["query"]
        return "ctx", SOURCES

    monkeypatch.setattr(generation, "retrieve", fake_retrieve)
    monkeypatch.setattr(generation, "_generate_structured", lambda *a: model_reply("Done [1]."))
    guard = _Guard(result="card <CREDIT_CARD>")
    history = [{"role": "user", "content": str(n)} for n in range(10)]

    result = answer_question("card 4111 1111 1111 1111", history, _deps(guard))

    assert seen["query"] == result.question == "card <CREDIT_CARD>"
    assert result.answer == "Done [1]." and cited(result.sources) == [1]
    question, turns, company, documents = guard.calls[0]
    assert question == "card 4111 1111 1111 1111" and company == "Acme" and documents == ["Manual"]
    assert len(turns) == 6


def test_a_blocked_question_never_reaches_the_documents(monkeypatch):
    def must_not_run(**kwargs):
        raise AssertionError("retrieval ran for a blocked question")

    monkeypatch.setattr(generation, "retrieve", must_not_run)
    with pytest.raises(GuardrailBlocked):
        answer_question("jailbreak", [], _deps(_Guard(error=GuardrailBlocked("Jailbreak", {}, "jailbreak"))))
