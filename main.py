from datetime import datetime
from pathlib import Path

from fastembed import SparseTextEmbedding
from guardrails import GuardrailsOpenAI, GuardrailTripwireTriggered
from openai import OpenAI

from backend.app.core.config import settings
from backend.app.core.Rag_injection import inject_document, inject_faq
from backend.database.qdrant.qdrant_database import Qdrant
from backend.database.redis.redis_database import Redis
from backend.app.core.generation import RagDeps, answer_question

# ----------------------------- PARAMETRI ------------------------------------
COLLECTION = "resolveAI"
COMPANY_ID = "novahome"     # stesso id che useremo in Postgres; isola i dati in Qdrant e Redis
EMB_MODEL = "text-embedding-3-small"
EMB_DIM = 1536
LLM_MODEL = "gpt-4.1-mini"
LANGUAGE = "en"             # lingua dei documenti ("en" / "it")
BM25_LANGUAGE = "english"   # "english" / "italian" (stessa lingua dell'ingestion)
TOP_K = 3
SHOW_CONTEXT = True         # True = scrive anche il contesto recuperato

USE_GUARDRAILS = True       # True = input/output controllati da guardrails (streaming disattivato)
GUARDRAILS_CONFIG = r"backend\guardrails_config.json"  # percorso del file di configurazione guardrails

OUTPUT_FILE = "test.txt"    # tutto l'output viene scritto qui (le run si aggiungono in coda)
ECHO_TERMINAL = True        # True = mostra l'output anche nel terminale

INGEST = False              # True = carica i file qui sotto prima di far partire la chat
DOCUMENT_PATH = r"backend/test_data/novahome_zx200_manual.pdf"
DOCUMENT_NAME = "ZX-200 User Manual"
DOCUMENT_TYPE = "manual"
FAQ_PATH = r"backend/test_data/faqs.csv"
FAQ_NAME = "NovaHome FAQ"
DATE = "2024-01-15"         # YYYY-MM-DD
# -----------------------------------------------------------------------------


def main():
    with open(OUTPUT_FILE, "a", encoding="utf-8") as out:

        def say(text="", end="\n"):
            """Scrive nel file (e nel terminale se ECHO_TERMINAL)."""
            out.write(text + end)
            out.flush()
            if ECHO_TERMINAL:
                print(text, end=end, flush=True)

        say(f"\n===== Run {datetime.now():%Y-%m-%d %H:%M:%S} =====")

        openai_client = OpenAI(api_key=settings.openai_api_key)
        qdrant = Qdrant(url=settings.qdrant_url)
        redis = Redis(url=settings.redis_url)
        bm25 = SparseTextEmbedding(model_name="Qdrant/bm25", language=BM25_LANGUAGE)

        # 1. Ingestion (solo se INGEST = True)
        if INGEST:
            common = dict(
                qdrant=qdrant,
                collection_name=COLLECTION,
                company_id=COMPANY_ID,
                openai_client=openai_client,
                openai_model=EMB_MODEL,
                emb_dim=EMB_DIM,
                bm25_model=bm25,
                language=LANGUAGE,
                date=DATE,
            )
            say("Ingestion started...")
            inject_document(
                document_path=DOCUMENT_PATH, doc_name=DOCUMENT_NAME, doc_type=DOCUMENT_TYPE, **common
            )
            inject_faq(faq_path=FAQ_PATH, doc_name=FAQ_NAME, **common)
            say("Ingestion finished.")

        # 2. Chat da terminale
        # Con i guardrails, il client che genera la risposta e' quello "protetto":
        # nessuna chiamata in piu' e nessun controllo separato.
        llm_client = (
            GuardrailsOpenAI(config=Path(GUARDRAILS_CONFIG), api_key=settings.openai_api_key) if USE_GUARDRAILS else openai_client
        )
        deps = RagDeps(
            redis=redis,
            qdrant=qdrant,
            openai_client=openai_client,
            llm_client=llm_client,
            collection_name=COLLECTION,
            company_id=COMPANY_ID,
            emb_model=EMB_MODEL,
            bm25_model=bm25,
            llm_model=LLM_MODEL,
            top_k=TOP_K,
        )
        history = []

        while True:
            query = input("\nYou (quit to exit): ").strip()  # la domanda si scrive nel terminale
            if not query:
                continue
            if query.lower() in {"quit", "exit"}:
                break

            say(f"\nYou: {query}")  # ...e viene registrata nel file
            say("Bot: ", end="")
            try:
                if USE_GUARDRAILS:  # niente streaming: la risposta arriva intera
                    result = answer_question(query, history, deps)
                    say(result.answer)
                else:
                    result = answer_question(query, history, deps, on_token=lambda t: say(t, end=""))
                    say()
            except GuardrailTripwireTriggered as e:
                info = getattr(getattr(e, "guardrail_result", None), "info", {}) or {}
                say(f"[Blocked by guardrails] {info.get('guardrail_name', 'unknown check')}")
                continue

            if result.sources:
                say("\nSources:")
                for s in result.sources:
                    page = f", p.{s['page']}" if s.get("page") else ""
                    say(f"  [{s['index']}] {s['doc_name']}{page}")

            if SHOW_CONTEXT:
                say("\n--- Context ---")
                say(result.context or "(empty)")

            history += [
                {"role": "user", "content": query},
                {"role": "assistant", "content": result.answer},
            ]

        say("\n===== End of run =====")


if __name__ == "__main__":
    main()