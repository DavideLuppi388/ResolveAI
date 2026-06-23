from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_community.document_loaders import PyPDFLoader, TextLoader, Docx2txtLoader
from openai import OpenAI
from backend.app.core.config import settings    
from backend.database.qdrant.qdrant_database import Qdrant

def inject_document(
    document_path: str,
    qdrant: Qdrant,
    collection_name:str,
    openai_client: OpenAI,
    openai_model: str,
    emb_dim: int,
    batch_size: int = 100,
    chunk_size: int = 1000,
    chunk_overlap: int = 200):
    
    qdrant.create_collection(collection_name, emb_dim)
    
    #loading doc
    
    ext = document_path.split(".")[-1].lower()
    
    loaders = {
        "pdf": PyPDFLoader,
        "docx": Docx2txtLoader,
        "txt": TextLoader,
    }
    
    if ext not in loaders:
        raise ValueError(f"Formato non supportato: {ext}")
    
    loader = loaders[ext](document_path)
    document = loader.load()
    
    #chunking
    
    text_splitter = RecursiveCharacterTextSplitter(
        separators=["\n\n", "\n", ". ", " ", ""],
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )
    
    semantic_chunk = text_splitter.split_documents(document)
    
    #embeddings
    
    embeddings = []
    texts = [chunk.page_content for chunk in semantic_chunk]
    
    for i in range(0, len(texts), batch_size):
        
        batch = texts[i:i+batch_size]
    
        response = openai_client.embeddings.create(
            model = openai_model,
            input = batch
        )
        embeddings.extend([item.embedding for item in response.data])
        
    # saving
    
    qdrant.save_emb_doc(collection_name, semantic_chunk, embeddings )
        
def load_document(document_path: str):
    ext = document_path.split(".")[-1].lower()
    
    loaders = {
        "pdf": PyPDFLoader,
        "docx": Docx2txtLoader,
        "txt": TextLoader,
    }
    
    if ext not in loaders:
        raise ValueError(f"Formato non supportato: {ext}")
    
    loader = loaders[ext](document_path)
    return loader.load()

if __name__ == "__main__":
    
    client = OpenAI(api_key=settings.openai_api_key)
    qdrant = Qdrant(url = settings.qdrant_url)
    
    document_path1 = r"c:\Users\Davide\Downloads\Davide-Luppi-AI Engineer(1).docx"
    document_path2 = r"c:\Users\Davide\Downloads\Davide-Luppi-AI Engineer(1).pdf"
    
    inject_document(document_path1, qdrant, "resolveAI", client, "text-embedding-3-small", 1536)
    
    #inject_document(document_path2, qdrant, "resolveAI", client, "text-embedding-3-small", 1536)
    
    