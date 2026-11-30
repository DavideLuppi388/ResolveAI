"""Guardrails sulla SOLA domanda dell'utente, prima del RAG.

Perche' non avvolgere il client che genera la risposta (GuardrailsOpenAI): quello controlla l'intero
prompt, documenti recuperati compresi. Il mascheramento dei dati personali alterava il testo dei
documenti (risposte false) e un documento con testo sospetto faceva bloccare domande normali.

Si usano le fasi `pre_flight` e `input` di guardrails_config.json. La fase `output` non e' usata.
"""

import asyncio
import logging
from dataclasses import dataclass, field
from pathlib import Path

from openai import OpenAI

logger = logging.getLogger(__name__)

PII_GUARDRAIL = "Contains PII"
MAX_DOCUMENT_NAMES = 30


class GuardrailBlocked(Exception):
    """La domanda e' stata bloccata da un guardrail."""

    def __init__(self, guardrail_name: str, info: dict, question: str):
        super().__init__(f"Question blocked by guardrail '{guardrail_name}'.")
        self.guardrail_name = guardrail_name
        self.info = info
        self.question = question  # con gli eventuali dati sensibili gia' mascherati


@dataclass
class _Context:
    """Contesto richiesto dalla libreria: il client per i controlli basati su LLM e la cronologia."""

    guardrail_llm: OpenAI
    conversation_history: list = field(default_factory=list)

    def get_conversation_history(self) -> list:
        return self.conversation_history


def _about(company_name: str, documents: list[str]) -> str:
    about = (
        f'This is the customer support chat of the company "{company_name[:100]}". '
        "Questions about this company are on topic."
    )
    if documents:
        names = "; ".join(name[:80] for name in documents[:MAX_DOCUMENT_NAMES])
        about += f" The company's documents are: {names}."
    return about


class InputGuard:
    def __init__(self, config_path: str | Path, openai_client: OpenAI):
        # import pesante (~8 s): solo quando i guardrails sono davvero attivi
        from guardrails import instantiate_guardrails, load_pipeline_bundles

        bundles = load_pipeline_bundles(Path(config_path))
        self._stages = [
            (name, instantiate_guardrails(bundle))
            for name, bundle in (("pre_flight", bundles.pre_flight), ("input", bundles.input))
            if bundle is not None
        ]
        self._client = openai_client

    def check(
        self,
        question: str,
        history: list[dict] | None = None,
        company_name: str = "",
        documents: list[str] | None = None,
    ) -> str:
        """Ritorna la domanda da usare (dati sensibili mascherati) o solleva GuardrailBlocked.

        `company_name` e i nomi dei suoi `documents` dicono ai controlli di cosa si puo' parlare:
        senza, una domanda su un argomento dei documenti puo' sembrare "fuori tema".
        Sincrono: va chiamato fuori da un event loop (l'API lo usa dentro `asyncio.to_thread`).
        """
        turns = list(history or [])
        if company_name:
            turns.insert(0, {"role": "system", "content": _about(company_name, documents or [])})
        return asyncio.run(self._check(question, turns))

    async def _check(self, question: str, history: list[dict]) -> str:
        from guardrails import run_guardrails

        context = _Context(self._client, history)
        text = question
        for stage, guardrails in self._stages:
            results = await run_guardrails(
                context, text, "text/plain", guardrails, suppress_tripwire=True, stage_name=stage
            )
            # prima il mascheramento: anche un eventuale blocco riporta la domanda gia' ripulita
            for result in results:
                if result.info.get("guardrail_name") == PII_GUARDRAIL:
                    text = result.info.get("checked_text") or text
            for result in results:
                if result.execution_failed:
                    logger.warning(
                        "Guardrail '%s' could not run: %s",
                        result.info.get("guardrail_name"),
                        result.original_exception,
                    )
                if result.tripwire_triggered:
                    name = str(result.info.get("guardrail_name", "unknown"))[:64]
                    raise GuardrailBlocked(name, result.info, text)
        return text
