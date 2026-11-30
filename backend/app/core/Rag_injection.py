import argparse
import csv
import hashlib
import io
import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from fastembed import SparseTextEmbedding
from langchain_community.document_loaders import Docx2txtLoader, PyPDFLoader
from langchain_core.document_loaders import BaseLoader
from langchain_core.documents import Document as LoadedDocument
from langchain_text_splitters import RecursiveCharacterTextSplitter
from openai import OpenAI
from tenacity import retry, stop_after_attempt, wait_exponential

from backend.app.core.config import settings
from backend.database.qdrant.qdrant_database import Qdrant

logger = logging.getLogger(__name__)


class IngestionError(ValueError):
    """Problema del file caricato: il messaggio si puo' mostrare all'utente (niente percorsi del server)."""


# Estensioni supportate -> loader (i .txt hanno un loader proprio che riconosce la codifica)
SUPPORTED_DOC_EXTENSIONS: dict[str, type[BaseLoader] | None] = {
    "pdf": PyPDFLoader,
    "docx": Docx2txtLoader,
    "txt": None,
}

FAQ_REQUIRED_COLUMNS = {"question", "answer", "category"}
MIN_CHUNK_CHARS = 30

# Namespace fisso: stesso doc_name -> stesso doc_id, a ogni esecuzione.
DOC_NAMESPACE = uuid.UUID("6f1c2f0e-8a5e-4c63-9a53-5d6c1d0b7a12")


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #
def inject_document(
    document_path: str,
    qdrant: Qdrant,
    collection_name: str,
    openai_client: OpenAI,
    openai_model: str,
    emb_dim: int,
    bm25_model: SparseTextEmbedding,
    doc_name: str,
    doc_type: str,
    language: str,
    date: str,
    company_id: str,
    batch_size: int = 100,
    chunk_size: int = 1000,
    chunk_overlap: int = 200,
    doc_id: str | None = None,
    revision: str | None = None,
    replace_previous: bool = True,
) -> int:
    """Load a PDF / DOCX / TXT, chunk it and store dense + sparse vectors in Qdrant.

    `doc_id`: id del documento in Postgres (`documents.id`). Se omesso, e' derivato da
    company_id + doc_name. Idempotente: rilanciarlo con lo stesso doc_id sostituisce la
    versione precedente, che resta intatta finche' la nuova non e' scritta per intero.
    Con `replace_previous=False` la vecchia versione la cancella il chiamante.
    Ritorna il numero di chunk salvati.
    """
    path = _check_file(document_path)
    doc_metadata = _build_doc_metadata(
        doc_name=doc_name,
        source_type="document",
        doc_type=doc_type,
        language=language,
        date=date,
        content_hash=_file_hash(path),
        company_id=company_id,
        doc_id=doc_id,
        revision=revision,
    )

    chunks = _load_and_chunk_document(path, doc_name, chunk_size, chunk_overlap)
    if not chunks:
        raise IngestionError("No usable text found in the file (is it empty or made only of images?).")

    texts = [c.page_content for c in chunks]
    # Il nome del documento davanti al testo da embeddare aiuta il retrieval;
    # nel payload resta il testo originale.
    dense_inputs = [f"{doc_name}\n{t}" for t in texts]

    def store(start: int, end: int) -> None:
        embeddings = _embed_texts(dense_inputs[start:end], openai_client, openai_model, batch_size)
        sparse = _create_sparse_vector(texts[start:end], bm25_model)
        qdrant.save_emb_doc(collection_name, chunks[start:end], embeddings, sparse, doc_metadata)
        logger.info("Document '%s': %d/%d chunks stored.", doc_name, min(end, len(chunks)), len(chunks))

    qdrant.create_collection(collection_name, emb_dim)
    _write_revision(
        qdrant, collection_name, doc_metadata, len(chunks), batch_size, store, replace_previous
    )
    return len(chunks)


def inject_faq(
    faq_path: str,
    qdrant: Qdrant,
    collection_name: str,
    openai_client: OpenAI,
    openai_model: str,
    emb_dim: int,
    doc_name: str,
    language: str,
    date: str,
    company_id: str,
    bm25_model: SparseTextEmbedding,
    batch_size: int = 100,
    doc_id: str | None = None,
    revision: str | None = None,
    replace_previous: bool = True,
) -> int:
    """Load a FAQ CSV and store embeddings (question + answer + category) in Qdrant.

    `doc_id`, `revision`, `replace_previous`: vedi inject_document. Ritorna il numero di FAQ salvate.
    """
    path = _check_file(faq_path)
    doc_metadata = _build_doc_metadata(
        doc_name=doc_name,
        source_type="faq",
        doc_type="faq",
        language=language,
        date=date,
        content_hash=_file_hash(path),
        company_id=company_id,
        doc_id=doc_id,
        revision=revision,
    )

    faq_rows = _load_faq_csv(path)
    texts = [
        f"Category: {r['category']}\nQuestion: {r['question']}\nAnswer: {r['answer']}"
        for r in faq_rows
    ]

    def store(start: int, end: int) -> None:
        embeddings = _embed_texts(texts[start:end], openai_client, openai_model, batch_size)
        sparse = _create_sparse_vector(texts[start:end], bm25_model)
        qdrant.save_emb_faq(collection_name, faq_rows[start:end], embeddings, sparse, doc_metadata)
        logger.info("FAQ '%s': %d/%d rows stored.", doc_name, min(end, len(faq_rows)), len(faq_rows))

    qdrant.create_collection(collection_name, emb_dim)
    _write_revision(
        qdrant, collection_name, doc_metadata, len(faq_rows), batch_size, store, replace_previous
    )
    return len(faq_rows)


def _write_revision(
    qdrant: Qdrant,
    collection_name: str,
    doc_metadata: dict,
    total: int,
    batch_size: int,
    store: Callable[[int, int], None],
    replace_previous: bool,
) -> None:
    """Scrive la nuova versione a blocchi. Se qualcosa fallisce toglie cio' che ha scritto, lasciando
    la versione precedente com'era; solo a scrittura completata cancella quella vecchia."""
    ids = (doc_metadata["doc_id"], doc_metadata["company_id"])
    try:
        for start in range(0, total, batch_size):
            store(start, start + batch_size)
    except Exception:
        try:
            qdrant.delete_revision(collection_name, *ids, doc_metadata["revision"])
        except Exception:  # noqa: BLE001 - non nascondere l'errore originale
            logger.exception("Could not remove the partial revision of doc_id=%s.", ids[0])
        raise
    if replace_previous:
        qdrant.delete_other_revisions(collection_name, *ids, doc_metadata["revision"])


# --------------------------------------------------------------------------- #
# Metadata
# --------------------------------------------------------------------------- #
def _build_doc_metadata(
    doc_name: str,
    source_type: str,
    doc_type: str,
    language: str,
    date: str,
    content_hash: str,
    company_id: str,
    doc_id: str | None = None,
    revision: str | None = None,
) -> dict:
    if not company_id or not company_id.strip():
        raise ValueError("company_id is required.")
    try:
        parsed = datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=UTC)
    except ValueError as e:
        raise IngestionError(f"'date' must be in YYYY-MM-DD format, got '{date}'.") from e

    return {
        "company_id": company_id,
        # Con Postgres: documents.id. Senza: stabile e deterministico, include l'azienda
        # (stesso doc_name in aziende diverse -> doc_id diversi).
        "doc_id": (
            str(uuid.UUID(str(doc_id)))
            if doc_id
            else str(uuid.uuid5(DOC_NAMESPACE, f"{company_id}:{doc_name}"))
        ),
        "doc_name": doc_name,
        "source_type": source_type,  # "document" | "faq"
        "doc_type": doc_type,        # "manual", "faq", ...
        "language": language,
        "date": date,                        # leggibile
        "date_ts": int(parsed.timestamp()),  # per i range filter (date_from)
        "content_hash": content_hash,
        "revision": revision or uuid.uuid4().hex[:12],  # identifica questa scrittura
    }


def _check_file(path: str) -> Path:
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"File not found: {path}")
    return p


def _file_hash(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


# --------------------------------------------------------------------------- #
# Loading & chunking
# --------------------------------------------------------------------------- #
def _load_and_chunk_document(
    path: Path,
    doc_name: str,
    chunk_size: int,
    chunk_overlap: int,
):
    ext = path.suffix.lstrip(".").lower()
    if ext not in SUPPORTED_DOC_EXTENSIONS:
        raise IngestionError(
            f"Unsupported extension: '.{ext}'. Supported: {list(SUPPORTED_DOC_EXTENSIONS)}"
        )

    if ext == "txt":
        document = [LoadedDocument(page_content=_read_text(path), metadata={"source": str(path)})]
    else:
        loader = SUPPORTED_DOC_EXTENSIONS[ext]
        assert loader is not None  # solo i .txt non hanno un loader di LangChain
        document = loader(str(path)).load()  # type: ignore[call-arg]  # PDF e DOCX accettano il percorso

    splitter = RecursiveCharacterTextSplitter(
        separators=["\n\n", "\n", ". ", " ", ""],
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )
    raw_chunks = splitter.split_documents(document)

    # Scarta chunk vuoti/troppo corti e duplicati esatti
    chunks: list[LoadedDocument] = []
    seen: set[str] = set()
    for chunk in raw_chunks:
        text = chunk.page_content.strip()
        if len(text) < MIN_CHUNK_CHARS:
            continue
        digest = hashlib.md5(text.encode("utf-8")).hexdigest()
        if digest in seen:
            continue
        seen.add(digest)
        chunk.page_content = text
        chunk.metadata["chunk_index"] = len(chunks)
        chunk.metadata["source"] = path.name
        # `page` e' presente solo per i PDF (0-based): lo lascio com'e', il retrieval fa +1
        chunks.append(chunk)

    logger.info("'%s': %d chunks (from %d raw).", doc_name, len(chunks), len(raw_chunks))
    return chunks


def _read_text(path: Path) -> str:
    """Legge un file di testo riconoscendo le codifiche piu' comuni: UTF-8 (con o senza BOM),
    UTF-16 (con BOM) e quella "ANSI" di Windows (cp1252), usata dal Blocco note in passato."""
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    if b"\x00" in raw:
        raise IngestionError("This does not look like a text file.")
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise IngestionError("Unsupported text encoding: save the file as UTF-8 and upload it again.")


def _load_faq_csv(path: Path) -> list[dict]:
    """
    Parse and validate a FAQ CSV file.

    Required columns: question, answer, category.
    Rows with any empty field are skipped (and logged).
    """
    if path.suffix.lower() != ".csv":
        raise IngestionError("FAQ file must be a .csv file.")

    rows: list[dict] = []

    # _read_text gestisce il BOM di Excel e i CSV salvati in cp1252
    with io.StringIO(_read_text(path), newline="") as f:
        reader = csv.DictReader(f)

        missing = FAQ_REQUIRED_COLUMNS - set(reader.fieldnames or [])
        if missing:
            raise IngestionError(f"CSV is missing required columns: {', '.join(sorted(missing))}.")

        for line_no, row in enumerate(reader, start=2):
            entry = {col: (row[col] or "").strip() for col in FAQ_REQUIRED_COLUMNS}
            if not all(entry.values()):
                logger.warning("Row %d skipped: one or more required fields are empty.", line_no)
                continue
            entry["chunk_index"] = len(rows)  # indice di riga, usato per dedup e ID dei punti
            rows.append(entry)

    if not rows:
        raise IngestionError("No valid FAQ entries found in the CSV file.")

    logger.info("%d FAQ entries loaded from '%s'.", len(rows), path)
    return rows


# --------------------------------------------------------------------------- #
# Embeddings
# --------------------------------------------------------------------------- #
@retry(stop=stop_after_attempt(5), wait=wait_exponential(multiplier=1, min=1, max=30), reraise=True)
def _embed_batch(batch: list[str], openai_client: OpenAI, openai_model: str) -> list[list[float]]:
    response = openai_client.embeddings.create(model=openai_model, input=batch)
    return [item.embedding for item in response.data]


def _embed_texts(
    texts: list[str],
    openai_client: OpenAI,
    openai_model: str,
    batch_size: int,
) -> list[list[float]]:
    """Embed a list of strings in batches (with retry/backoff) using the OpenAI API."""
    embeddings: list[list[float]] = []
    for i in range(0, len(texts), batch_size):
        embeddings.extend(_embed_batch(texts[i : i + batch_size], openai_client, openai_model))
    return embeddings


def _create_sparse_vector(
    texts: list[str], bm25_model: SparseTextEmbedding
) -> list[tuple[list[int], list[float]]]:
    # embed() per i documenti, query_embed() (nel retrieval) per le query
    return [(r.indices.tolist(), r.values.tolist()) for r in bm25_model.embed(texts)]


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Ingest documents / FAQs into Qdrant.")
    p.add_argument("--collection", default="resolveAI")
    p.add_argument("--company-id", required=True, help="Same id used in Postgres / Redis")
    p.add_argument("--model", default="text-embedding-3-small")
    p.add_argument("--dim", type=int, default=1536)
    p.add_argument("--bm25-language", default="english")

    sub = p.add_subparsers(dest="command", required=True)

    d = sub.add_parser("doc", help="Ingest a PDF / DOCX / TXT")
    d.add_argument("path")
    d.add_argument("--name", required=True)
    d.add_argument("--type", dest="doc_type", required=True)
    d.add_argument("--language", default="en")
    d.add_argument("--date", required=True, help="YYYY-MM-DD")
    d.add_argument("--chunk-size", type=int, default=1000)
    d.add_argument("--chunk-overlap", type=int, default=200)

    f = sub.add_parser("faq", help="Ingest a FAQ CSV")
    f.add_argument("path")
    f.add_argument("--name", required=True)
    f.add_argument("--language", default="en")
    f.add_argument("--date", required=True, help="YYYY-MM-DD")

    return p


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    args = _build_parser().parse_args()

    client = OpenAI(api_key=settings.openai_api_key)
    qdrant = Qdrant(url=settings.qdrant_url)
    # Stessa lingua usata dal retrieval (stemming + stopword)
    bm25 = SparseTextEmbedding(model_name="Qdrant/bm25", language=args.bm25_language)

    common = dict(
        qdrant=qdrant,
        collection_name=args.collection,
        company_id=args.company_id,
        openai_client=client,
        openai_model=args.model,
        emb_dim=args.dim,
        bm25_model=bm25,
        doc_name=args.name,
        language=args.language,
        date=args.date,
    )

    if args.command == "doc":
        inject_document(
            document_path=args.path,
            doc_type=args.doc_type,
            chunk_size=args.chunk_size,
            chunk_overlap=args.chunk_overlap,
            **common,
        )
    else:
        inject_faq(faq_path=args.path, **common)


if __name__ == "__main__":
    main()

# Esempi:
#   python -m backend.ingestion doc "data/manuale.pdf" --name "Manuale utente v1" --type manual --date 2024-01-15
#   python -m backend.ingestion faq "data/faqs/faqs.csv" --name "FAQ generali" --date 2024-01-15