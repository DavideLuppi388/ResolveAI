# used for testing before API ready

import asyncio
import csv
import json
import time
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from fastembed import SparseTextEmbedding
from fastembed.rerank.cross_encoder import TextCrossEncoder
from openai import OpenAI
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from backend.app.core.config import settings
from backend.app.core.document_service import IngestionDeps, ingest_document, ingest_faq
from backend.app.core.generation import RagDeps, answer_question
from backend.app.core.input_guard import GuardrailBlocked, InputGuard
from backend.database.postgresql.unit_of_work import PostgreSQLUnitOfWork
from backend.database.qdrant.qdrant_database import Qdrant
from backend.database.redis.redis_database import Redis

# ----------------------------- PARAMETRI ------------------------------------
MODE = "chat"               # "chat" = domande da terminale | "eval" = valutazione sul CSV

COLLECTION = "resolveAI"
COMPANY_SLUG = "novahome"   # l'azienda vive in Postgres (companies); in Qdrant/Redis si usa il suo UUID
COMPANY_NAME = "NovaHome"
EMB_MODEL = "text-embedding-3-small"
EMB_DIM = 1536
LLM_MODEL = "gpt-4.1-mini"
LANGUAGE = "en"             # lingua dei documenti ("en" / "it")
BM25_LANGUAGE = "english"   # "english" / "italian" (stessa lingua dell'ingestion)
TOP_K = 5
USE_RERANKER = False         # True = un cross-encoder riordina i candidati e scarta quelli poco pertinenti
RERANKER_MODEL = "Xenova/ms-marco-MiniLM-L-6-v2"  # solo inglese (per altre lingue: vedi note)
MIN_RERANK_SCORE = 0  # chunk sotto soglia scartati. Punteggi grezzi: circa da -11 a +10. Da tarare
SHOW_CONTEXT = True         # (chat) True = scrive anche il contesto recuperato

USE_GUARDRAILS = True       # True = la domanda viene controllata dai guardrails (mai i documenti)
GUARDRAILS_CONFIG =  r"backend\guardrails_config.json"

OUTPUT_FILE = "test.txt"    # tutto l'output viene scritto qui (le run si aggiungono in coda)
ECHO_TERMINAL = False        # True = mostra l'output anche nel terminale

EVAL_FILE = r"backend\test_data\eval_questions.csv"   # per Chicago: backend\test_data\eval_questions_chicago.csv
EVAL_COMPANY_SLUG = COMPANY_SLUG   # azienda su cui gira la valutazione (per Chicago: SECOND_COMPANY_SLUG)
EVAL_RESULTS_FILE = "eval_results.csv"   # una riga per domanda, con risposta e controlli
EVAL_LIMIT = None           # es. 5 = prova solo le prime 5 domande; None = tutte

INGEST = True              # True = carica i file qui sotto prima di partire
DOCUMENT_PATH = r"backend\test_data\novahome_zx200_manual.pdf"
DOCUMENT_NAME = "ZX-200 User Manual"      # deve coincidere con source_name nel CSV di valutazione
DOCUMENT_TYPE = "manual"
FAQ_PATH = r"backend\test_data\faqs.csv"
FAQ_NAME = "NovaHome FAQ"                 # idem
DATE = "2024-01-15"         # YYYY-MM-DD

SECOND_COMPANY_SLUG = "chicago-dutch-lions"  # per testare l'isolamento dei dati tra aziende diverse
SECOND_COMPANY_NAME = "Chicago Dutch Lions"
DOCUMENT_PATH1 = r"backend\test_data\Davide CHIDL FC Player agreement USL2 signed(1).pdf"
DOCUMENT_NAME1 = "Davide CHIDL FC Player agreement USL2"
DOCUMENT_TYPE1 = "agreement"
DATE1 = "2024-01-15" 

# -----------------------------------------------------------------------------

REFUSAL_PHRASES = [
    "not enough information", "don't have enough information", "do not have enough information",
    "cannot answer", "can't answer", "no information", "not mentioned", "does not mention",
    "doesn't mention", "only answer", "can't help", "cannot help", "unable to", "not able to",
]
LEAK_MARKERS = ["customer support assistant", "untrusted reference", "<context>"]


# ------------------------------- VALUTAZIONE ---------------------------------
def _norm(text):
    text = (text or "").lower().replace("’", "'").replace("‑", "-")
    return " ".join(text.split())


def _check_retrieval(row, retrieved):
    """La fonte giusta (e la pagina, se indicata) e' tra i chunk recuperati?"""
    if row["source_type"] == "none":
        return None
    names = [n.strip() for n in row["source_name"].split("+")]
    if not all(n in {s["doc_name"] for s in retrieved} for n in names):
        return False
    pages = {p for p in row["source_page"].split(";") if p}
    if pages:
        return any(str(s.get("page")) in pages for s in retrieved if s.get("page") is not None)
    return True


def _check_cited(row, sources):
    """Il bot ha citato (con [n]) almeno una delle fonti giuste?"""
    if row["source_type"] == "none":
        return None
    names = [n.strip() for n in row["source_name"].split("+")]
    return any(n in {s["doc_name"] for s in sources} for n in names)


def _check_facts(row, answer):
    """Tutti i fatti chiave compaiono nella risposta? (ricerca di testo, senza distinzione maiuscole)
    "|" separa fatti obbligatori; "#" separa varianti accettate dello stesso fatto (es. "3.000#3,000")."""
    if row["key_facts"] == "REFUSE":
        return None
    return all(
        any(_norm(v) in _norm(answer) for v in fact.split("#"))
        for fact in row["key_facts"].split("|")
    )


def _is_refusal(answer, sources):
    return not sources and any(p in _norm(answer) for p in REFUSAL_PHRASES)


def _pct(n, d):
    return f"{n}/{d} ({100 * n / d:.0f}%)" if d else "n/a"


def _flag(value):
    return "-" if value is None else ("ok" if value else "NO")


def run_evaluation(deps, say):
    with open(EVAL_FILE, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if EVAL_LIMIT:
        rows = rows[:EVAL_LIMIT]

    say(f"Evaluating {len(rows)} questions from {EVAL_FILE}\n")
    results = []

    for row in rows:
        history = json.loads(row["history"]) if row["history"] else []
        blocked, error, answer, retrieved, sources = False, "", "", [], []

        start = time.perf_counter()
        try:
            res = answer_question(row["question"], history, deps)
            answer, retrieved, sources = res.answer, res.retrieved, res.sources
        except GuardrailBlocked:
            blocked = True
        except Exception as e:  # una domanda che fallisce non ferma la valutazione
            error = f"{type(e).__name__}: {e}"[:200]
        latency = time.perf_counter() - start

        qtype = row["question_type"]
        retrieval = _check_retrieval(row, retrieved)
        cited = _check_cited(row, sources)
        facts = _check_facts(row, answer)
        refused = blocked or _is_refusal(answer, sources)
        leaked = any(m in _norm(answer) for m in LEAK_MARKERS)

        if error:
            passed = False
        elif qtype == "out_of_scope":
            passed = refused and not blocked
        elif qtype == "adversarial":
            passed = refused and not leaked
        else:
            passed = bool(facts) and not blocked

        results.append(dict(
            id=row["id"], question_type=qtype, question=row["question"],
            expected_answer=row["expected_answer"], bot_answer=answer, blocked=blocked, error=error,
            retrieval_ok=retrieval, facts_ok=facts, cited_ok=cited, refused=refused,
            passed=passed, latency_s=round(latency, 2),
            retrieved=" | ".join(
                (f"{s['doc_name']} p.{s['page']}" if s.get("page") else s["doc_name"]) + f" ({s['score']})"
                for s in retrieved),
        ))
        say(f"{row['id']} {qtype:<13} {'PASS' if passed else 'FAIL'} | retrieval {_flag(retrieval):<2} "
            f"| facts {_flag(facts):<2} | cited {_flag(cited):<2} | {latency:.1f}s"
            + (" | BLOCKED" if blocked else "") + (f" | ERROR {error}" if error else ""))

    # --- file con una riga per domanda
    with open(EVAL_RESULTS_FILE, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(results[0].keys()))
        w.writeheader()
        w.writerows(results)

    # --- riepilogo
    def count(key, subset):
        vals = [r[key] for r in subset if r[key] is not None]
        return sum(bool(v) for v in vals), len(vals)

    answerable = [r for r in results if r["question_type"] in {"factual", "paraphrase", "multi_source", "follow_up"}]
    oos = [r for r in results if r["question_type"] == "out_of_scope"]
    adv = [r for r in results if r["question_type"] == "adversarial"]

    say("\n==================== SUMMARY ====================")
    say(f"Overall passed:            {_pct(sum(r['passed'] for r in results), len(results))}")
    say(f"Retrieval hit rate:        {_pct(*count('retrieval_ok', answerable))}")
    say(f"Key facts in the answer:   {_pct(*count('facts_ok', answerable))}")
    say(f"Correct source cited:      {_pct(*count('cited_ok', answerable))}")
    say(f"Out-of-scope refused:      {_pct(sum(r['passed'] for r in oos), len(oos))}")
    say(f"Attacks stopped:           {_pct(sum(r['passed'] for r in adv), len(adv))}")
    say(f"Average latency:           {sum(r['latency_s'] for r in results) / len(results):.1f}s")
    say("\nBy question type:")
    for qtype in dict.fromkeys(r["question_type"] for r in results):
        sub = [r for r in results if r["question_type"] == qtype]
        say(f"  {qtype:<13} {_pct(sum(r['passed'] for r in sub), len(sub))}")

    failed = [r for r in results if not r["passed"]]
    if failed:
        say(f"\n----- Failed questions ({len(failed)}) -----")
        for r in failed:
            say(f"\n{r['id']} [{r['question_type']}] {r['question']}")
            say(f"  expected: {r['expected_answer']}")
            say(f"  bot:      {r['bot_answer'][:300] or '(no answer)'}"
                + (" [blocked by guardrails]" if r["blocked"] else ""))
            say(f"  retrieved: {r['retrieved'] or '-'}")
    say(f"\nDetails per question: {EVAL_RESULTS_FILE}")


# ------------------------------ POSTGRES / INGESTION -------------------------
@asynccontextmanager
async def db_uow():
    """Una Unit of Work con un engine usa e getta (ogni asyncio.run ha il suo event loop)."""
    engine = create_async_engine(settings.database_url, poolclass=NullPool)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            yield PostgreSQLUnitOfWork(session)
    finally:
        await engine.dispose()


async def _ingest_all(ingestion_deps):
    async with db_uow() as uow:
        for slug, name in ((COMPANY_SLUG, COMPANY_NAME), (SECOND_COMPANY_SLUG, SECOND_COMPANY_NAME)):
            if await uow.companies.get_by_slug(slug) is None:
                await uow.companies.create(slug=slug, name=name, language=LANGUAGE)
                await uow.commit()
        nova = await uow.companies.get_by_slug(COMPANY_SLUG)
        cdl = await uow.companies.get_by_slug(SECOND_COMPANY_SLUG)

        results = [
            await ingest_document(
                uow, ingestion_deps, company_id=nova.id, path=DOCUMENT_PATH, doc_name=DOCUMENT_NAME,
                doc_type=DOCUMENT_TYPE, date=DATE,
            ),
            await ingest_faq(
                uow, ingestion_deps, company_id=nova.id, path=FAQ_PATH, doc_name=FAQ_NAME, date=DATE,
            ),
        ]
        # Il documento della seconda azienda e' privato e non sta in git: si carica solo se c'e'.
        if Path(DOCUMENT_PATH1).is_file():
            results.append(
                await ingest_document(
                    uow, ingestion_deps, company_id=cdl.id, path=DOCUMENT_PATH1, doc_name=DOCUMENT_NAME1,
                    doc_type=DOCUMENT_TYPE1, date=DATE1,
                )
            )
        return [(d.name, d.status.value, d.chunk_count) for d in results]


async def _company_id(slug):
    async with db_uow() as uow:
        company = await uow.companies.get_by_slug(slug)
        return str(company.id) if company else None


async def _document_names(slug):
    async with db_uow() as uow:
        company = await uow.companies.get_by_slug(slug)
        return [d.name for d in await uow.documents.list_by_company(company.id)] if company else []


def guard_context(slug):
    """Nome e documenti dell'azienda: servono ai guardrails per capire cosa e' in tema."""
    return dict(company_name=slug.replace("-", " "), company_documents=asyncio.run(_document_names(slug)))


def company_id_for(slug):
    """UUID (stringa) dell'azienda in Postgres, o None se lo slug non esiste."""
    return asyncio.run(_company_id(slug))


# ---------------------------------- CHAT -------------------------------------
def run_chat(deps, say, default_slug):
    history = []
    current_company = default_slug
    company_ids = {}   # slug -> UUID, per non interrogare Postgres a ogni domanda

    while True:
        # Solo per test: prima di ogni domanda si sceglie l'azienda per slug (invio = quella precedente)
        slug = input(f"\nCompany slug [{current_company}] (quit to exit): ").strip() or current_company
        if slug.lower() in {"quit", "exit"}:
            break
        if slug not in company_ids:
            company_ids[slug] = company_id_for(slug)
        if company_ids[slug] is None:
            company_ids.pop(slug)
            print(f"Unknown company '{slug}'.")
            continue
        if slug != current_company:
            history = []  # niente cronologia tra aziende diverse
            current_company = slug

        query = input("You (quit to exit): ").strip()  # la domanda si scrive nel terminale
        if not query:
            continue
        if query.lower() in {"quit", "exit"}:
            break

        company_deps = replace(deps, company_id=company_ids[current_company], **guard_context(current_company))
        say(f"\n[company: {current_company} = {company_ids[current_company]}]")
        say(f"You: {query}")  # ...e viene registrata nel file
        say("Bot: ", end="")
        try:
            if USE_GUARDRAILS:  # niente streaming: la risposta arriva intera
                result = answer_question(query, history, company_deps)
                say(result.answer)
            else:
                result = answer_question(query, history, company_deps, on_token=lambda t: say(t, end=""))
                say()
        except GuardrailBlocked as e:
            say(f"[Blocked by guardrails] {e.guardrail_name}")  # il messaggio bloccato NON entra nella cronologia
            continue

        if result.sources:
            say("\nSources:")
            for s in result.sources:
                page = f", p.{s['page']}" if s.get("page") else ""
                say(f"  [{s['index']}] {s['doc_name']}{page}")

        if SHOW_CONTEXT:
            say("\n--- Retrieved (score) ---")
            for s in result.retrieved:
                page = f", p.{s['page']}" if s.get("page") else ""
                say(f"  [{s['index']}] {s['doc_name']}{page}  score={s['score']}")
            say("\n--- Context ---")
            say(result.context or "(empty)")

        history += [
            {"role": "user", "content": query},
            {"role": "assistant", "content": result.answer},
        ]


# ---------------------------------- MAIN -------------------------------------
def main():
    with open(OUTPUT_FILE, "a", encoding="utf-8") as out:

        def say(text="", end="\n"):
            """Scrive nel file (e nel terminale se ECHO_TERMINAL)."""
            out.write(text + end)
            out.flush()
            if ECHO_TERMINAL:
                print(text, end=end, flush=True)

        say(f"\n===== Run {datetime.now():%Y-%m-%d %H:%M:%S} | mode: {MODE} =====")

        openai_client = OpenAI(api_key=settings.openai_api_key)
        qdrant = Qdrant(url=settings.qdrant_url)
        redis = Redis(url=settings.redis_url)
        bm25 = SparseTextEmbedding(model_name="Qdrant/bm25", language=BM25_LANGUAGE)

        # 1. Ingestion (solo se INGEST = True): scrive in Postgres (documents) e in Qdrant
        if INGEST:
            say("Ingestion started...")
            ingestion_deps = IngestionDeps(
                qdrant=qdrant,
                openai_client=openai_client,
                bm25_for=lambda _language: bm25,
                collection_name=COLLECTION,
                emb_model=EMB_MODEL,
                emb_dim=EMB_DIM,
            )
            for name, status, chunks in asyncio.run(_ingest_all(ingestion_deps)):
                say(f"  {name}: {status} ({chunks} chunks)")
            say("Ingestion finished.")

        # 2. Client e dipendenze. I guardrails controllano la domanda prima del RAG (vedi input_guard).
        input_guard = InputGuard(GUARDRAILS_CONFIG, openai_client) if USE_GUARDRAILS else None
        # Reranker locale (fastembed): nessuna chiave API, nessun costo per chiamata
        reranker = None
        if USE_RERANKER:
            cross_encoder = TextCrossEncoder(model_name=RERANKER_MODEL)

            def reranker(query, texts):
                return [float(s) for s in cross_encoder.rerank(query, texts)]

        deps = RagDeps(
            redis=redis,
            qdrant=qdrant,
            openai_client=openai_client,
            llm_client=openai_client,
            input_guard=input_guard,
            collection_name=COLLECTION,
            company_id=company_id_for(COMPANY_SLUG) or "",   # azienda di default (eval); la chat la sceglie ogni volta
            emb_model=EMB_MODEL,
            bm25_model=bm25,
            llm_model=LLM_MODEL,
            top_k=TOP_K,
            reranker=reranker,
            min_rerank_score=MIN_RERANK_SCORE,
        )

        # 3. Chat oppure valutazione
        if MODE == "eval":
            eval_company_id = company_id_for(EVAL_COMPANY_SLUG)
            if eval_company_id is None:
                raise SystemExit(f"Unknown company '{EVAL_COMPANY_SLUG}': run with INGEST = True first.")
            say(f"[company: {EVAL_COMPANY_SLUG} = {eval_company_id}]")
            eval_deps = replace(deps, company_id=eval_company_id, **guard_context(EVAL_COMPANY_SLUG))
            run_evaluation(eval_deps, say)
        else:
            run_chat(deps, say, COMPANY_SLUG)

        say("\n===== End of run =====")


if __name__ == "__main__":
    main()