from backend.database.qdrant.qdrant_database import Qdrant
from backend.app.core.RAG_injection import inject_document, inject_faq
from backend.app.core.RAG_retrieval import retrieve
from openai import OpenAI
from backend.app.core.config import settings
from fastembed import SparseTextEmbedding
from guardrails import GuardrailsOpenAI, GuardrailTripwireTriggered
from pathlib import Path


AGENT_PROMPT = """
You are a customer support assistant. Your job is to answer the user's question 
using ONLY the information provided in the CONTEXT.

Rules you must always follow:
- Answer in the SAME language as the user's question
- Cite your sources inline using the citation markers provided (e.g. [1], [2])
- Be concise and direct — do not add unnecessary information
- If the answer is not present in the context, respond exactly with:
  "I don't have enough information to answer this question."
  Do NOT make up or infer information that is not explicitly in the context

Response format:
Your answer here, with inline citations [1][2].

Sources used:
- [1] doc_name, p.X
- [2] doc_name
"""


def main():
    COLLECTION = "resolveAI"
    MODEL = "text-embedding-3-small"
    DIM = 1536
    BM25_MODEL = SparseTextEmbedding(model_name="Qdrant/bm25")
    
    client = OpenAI(api_key=settings.openai_api_key)
    client_guardrail = GuardrailsOpenAI(config=Path("guardrails_config.json"))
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
    
    messages = [{"role": "system", "content": AGENT_PROMPT}]
    
    while True:
        query = input("User (type quit to exit): ")
        if query.lower() == "quit":
            break
        
        try:
            response = client_guardrail.chat.completions.create(
                model = "gpt-4.1-mini",
                messages = [{"role": "user", "content": query}]
            )
            
        except GuardrailTripwireTriggered as e:
            print(f"Bloccato: {e}")
            continue

        context, sources = retrieve(
            query=query,
            qdrant_client=qdrant,
            collection_name=COLLECTION,
            openai_client=client,
            openai_emb_model=MODEL,
            bm25_model=BM25_MODEL,
            top_k=3,
        )
            
        user_q = f"""
        answer this question: {query} \n\n
        context: {context} \n\n
        answer concisely using the provided context
        """
        
        messages.append({"role": "user", "content": user_q})
         
        response = client.chat.completions.create(
            model = "gpt-4.1-mini",
            messages=messages
        )
        
        answer = response.choices[0].message.content
        messages.append({"role": "assistant", "content": answer})
        print("chatbot: ", answer)
    
    
        print("Retrieved Context:")
        print(context)
        print("\nSources:")
        for src in sources:
            print(f"- {src['doc_name']} (Page: {src['page']})")


if __name__ == "__main__":
    main()
