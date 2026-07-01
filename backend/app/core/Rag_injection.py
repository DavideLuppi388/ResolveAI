import csv

from langchain_community.document_loaders import Docx2txtLoader, PyPDFLoader, TextLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter
from openai import OpenAI
import uuid

from backend.app.core.config import settings
from backend.database.qdrant.qdrant_database import Qdrant

from fastembed import SparseTextEmbedding

SUPPORTED_DOC_EXTENSIONS = {
    "pdf": PyPDFLoader,
    "docx": Docx2txtLoader,
    "txt": TextLoader,
}

FAQ_REQUIRED_COLUMNS = {"question", "answer", "category"}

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
    batch_size: int = 100,
    chunk_size: int = 1000,
    chunk_overlap: int = 200,
    
) -> None:
    """Load a PDF / DOCX / TXT, chunk it and store embeddings in Qdrant."""
    qdrant.create_collection(collection_name, emb_dim)

    chunks = _load_and_chunk_document(document_path, chunk_size, chunk_overlap)
    texts = [chunk.page_content for chunk in chunks]
    embeddings = _embed_texts(texts, openai_client, openai_model, batch_size)
    sparse_vectors = _create_sparse_vector(texts, bm25_model)
    
    doc_metadata = {
        "doc_id":   str(uuid.uuid4()),  # shared across all chunks of this file
        "doc_name": doc_name,
        "doc_type": doc_type,
        "language": language,
        "date":     date,
    }   

    qdrant.save_emb_doc(collection_name, chunks, embeddings, sparse_vectors, doc_metadata)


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
    bm25_model: SparseTextEmbedding,
    batch_size: int = 100,
) -> None:
    """Load a FAQ CSV and store question embeddings in Qdrant."""
    qdrant.create_collection(collection_name, emb_dim)

    faq_rows = _load_faq_csv(faq_path)
    texts = [f" Question: {row['question']} Answer: {row['answer']} Category: {row['category']}" for row in faq_rows]
    embeddings = _embed_texts(texts, openai_client, openai_model, batch_size)
    sparse_vectors = _create_sparse_vector(texts, bm25_model)
    
    doc_metadata = {
        "doc_id":   str(uuid.uuid4()),
        "doc_name": doc_name,
        "language": language,
        "date":     date,
    }


    qdrant.save_emb_faq(collection_name, faq_rows, embeddings, sparse_vectors, doc_metadata)



def _load_and_chunk_document(
    document_path: str,
    chunk_size: int,
    chunk_overlap: int,
):
    ext = document_path.split(".")[-1].lower()

    if ext not in SUPPORTED_DOC_EXTENSIONS:
        raise ValueError(
            f"Unsupported extension: '.{ext}'. "
            f"Supported: {list(SUPPORTED_DOC_EXTENSIONS)}"
        )

    document = SUPPORTED_DOC_EXTENSIONS[ext](document_path).load()

    splitter = RecursiveCharacterTextSplitter(
        separators=["\n\n", "\n", ". ", " ", ""],
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )
    return splitter.split_documents(document)


def _load_faq_csv(faq_path: str) -> list[dict]:
    """
    Parse and validate a FAQ CSV file.

    Required columns: question, answer, category, company_name.
    Rows with any empty field are silently skipped.
    """
    if not faq_path.lower().endswith(".csv"):
        raise ValueError("FAQ file must be a .csv file.")

    rows = []

    with open(faq_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)

        missing = FAQ_REQUIRED_COLUMNS - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"CSV is missing required columns: {missing}")

        for i, row in enumerate(reader, start=2):
            entry = {col: row[col].strip() for col in FAQ_REQUIRED_COLUMNS}
            if not all(entry.values()):
                print(f"Row {i} skipped: one or more required fields are empty.")
                continue
            rows.append(entry)

    if not rows:
        raise ValueError("No valid FAQ entries found in the CSV file.")

    print(f"{len(rows)} FAQ entries loaded from '{faq_path}'.")
    return rows


def _embed_texts(
    texts: list[str],
    openai_client: OpenAI,
    openai_model: str,
    batch_size: int,
) -> list[list[float]]:
    """Embed a list of strings in batches using the OpenAI API."""
    embeddings = []

    for i in range(0, len(texts), batch_size):
        batch = texts[i : i + batch_size]
        response = openai_client.embeddings.create(model=openai_model, input=batch)
        embeddings.extend(item.embedding for item in response.data)

    return embeddings

def _create_sparse_vector(texts: list[str], bm25_model: SparseTextEmbedding) -> list[tuple[list[int], list[float]]]:
    results = list(bm25_model.embed(texts))
    return [(r.indices.tolist(), r.values.tolist()) for r in results]

if __name__ == "__main__":
    COLLECTION = "resolveAI"
    MODEL = "text-embedding-3-small"
    DIM = 1536
    BM25_MODEL = SparseTextEmbedding(model_name="Qdrant/bm25")

    client = OpenAI(api_key=settings.openai_api_key)
    qdrant = Qdrant(url=settings.qdrant_url)

    inject_document(
        document_path=r"c:\Users\Davide\Downloads\Davide-Luppi-AI Engineer(1).docx",
        qdrant=qdrant,
        collection_name=COLLECTION,
        openai_client=client,
        openai_model=MODEL,
        emb_dim=DIM,
        bm25_model=BM25_MODEL,
        doc_name="Manuale utente v1",
        doc_type="manual",
        language="it",
        date="2024-01-15",
    )
 
    inject_faq(
        faq_path=r"C:\Users\Davide\ResolveAI\data\faqs\faqs.csv",
        qdrant=qdrant,
        collection_name=COLLECTION,
        openai_client=client,
        openai_model=MODEL,
        emb_dim=DIM,
        bm25_model=BM25_MODEL,
        doc_name="FAQ generali",
        language="it",
        date="2024-01-15",
    )
