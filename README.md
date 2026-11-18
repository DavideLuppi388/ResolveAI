# ResolveAI

**Intelligent support copilot for B2B SaaS** — grounded answers with citations, agent actions, and measurable quality.

[Python](https://www.python.org/)
[FastAPI](https://fastapi.tiangolo.com/)
[Next.js](https://nextjs.org/)
[OpenAI](https://platform.openai.com/)
[LangGraph](https://langchain-ai.github.io/langgraph/)
[Qdrant](https://qdrant.tech/)

> **Status:** Under active development. The architecture and roadmap below reflect the target system; application code is being built in phases.

| Live demo   | Evaluation            |
| ----------- | --------------------- |
| Coming soon | Metrics TBD (Phase 3) |

---

## The problem

**AcmeCloud** is a fictional B2B SaaS company with hundreds of help articles and thousands of resolved support tickets. Tier-1 agents spend a large share of their time searching internal docs and ticket history instead of helping customers.

Customers wait longer. Answers vary in quality. Escalations are missed when sentiment or urgency is unclear.

## The solution

**ResolveAI** is an AI support copilot that:

- **Retrieves** relevant knowledge from private documentation and past tickets (RAG)
- **Answers** with inline citations so agents can verify every claim
- **Acts** via tools - order lookup, ticket creation, human escalation
- **Measures** answer quality with automated evaluation (Ragas) and production tracing (LangSmith)

The repository uses **synthetic AcmeCloud data** (FAQs, markdown docs, fake ticket exports) so the project can stay public without NDA concerns.

---

## What it does

| Capability             | Description                                                                                        |
| ---------------------- | -------------------------------------------------------------------------------------------------- |
| **RAG**                | Chunk, embed, and retrieve from a vector store; hybrid dense + sparse search with query expansion |
| **Citations**          | Responses reference source chunks (`[1]`, `[2]`) shown in the chat UI                             |
| **Prompt engineering** | Versioned system prompts, few-shot examples, guardrails when retrieval confidence is low           |
| **Agent + tools**      | LangGraph orchestration with OpenAI function calling for support workflows                         |
| **Streaming chat**     | Server-sent events from FastAPI to a Next.js chat interface                                        |
| **Evaluation**         | Golden Q&A set scored with Ragas (faithfulness, relevancy, context precision)                      |
| **Observability**      | LangSmith traces for prompts, retrieval, and tool calls                                            |

---

## Architecture

```mermaid
flowchart TB
  subgraph client [Next.js Frontend]
    ChatUI[Chat UI with citations]
    AdminUI[Admin ingest and eval]
  end
  subgraph api [FastAPI Backend]
    ChatAPI["/chat stream"]
    IngestAPI["/ingest"]
    EvalAPI["/evaluate"]
    Agent[Agent Orchestrator]
    RAG[RAG Pipeline]
    Tools[Tool Layer]
  end
  subgraph data [Data Layer]
    PG[(PostgreSQL)]
    Qdrant[(Qdrant Vector DB)]
    Redis[(Redis cache)]
  end
  subgraph external [External Services]
    OpenAI[OpenAI API]
    LangSmith[LangSmith tracing]
  end
  ChatUI --> ChatAPI
  AdminUI --> IngestAPI
  ChatAPI --> Agent
  Agent --> RAG
  Agent --> Tools
  RAG --> Qdrant
  RAG --> OpenAI
  Agent --> OpenAI
  Tools --> PG
  ChatAPI --> PG
  IngestAPI --> Qdrant
  Agent --> LangSmith
```

**Request flow (FAQ question):**

1. User sends a message in the chat UI.
2. The agent classifies intent and optionally rewrites the query for retrieval.
3. RAG fetches top chunks from Qdrant (hybrid search, optional reranking).
4. The LLM generates a grounded answer with citations.
5. If needed, tools run (`lookup_order`, `create_support_ticket`, `escalate_to_human`).
6. The response streams to the client; the turn is logged and traced.

---

## Tech stack

| Layer             | Technology                       | Role                                              |
| ----------------- | -------------------------------- | ------------------------------------------------- |
| **LLM**           | OpenAI `gpt-4.1-mini`            | Chat completions, classification, query rewriting |
| **Embeddings**    | OpenAI `text-embedding-3-small`  | Document and query vectors                        |
| **Backend**       | Python 3.12, FastAPI             | REST + SSE APIs, agent orchestration              |
| **Frontend**      | Next.js 15, TypeScript, Tailwind | Chat UI, admin ingest UI                          |
| **Vector DB**     | Qdrant                           | Semantic + hybrid retrieval                       |
| **Database**      | PostgreSQL                       | Conversations, messages, tool audit log           |
| **Cache**         | Redis                            | Embedding and retrieval cache                     |
| **Orchestration** | LangGraph                        | Multi-step agent with tool calling                |
| **Evaluation**    | Ragas                            | RAG quality metrics on a golden dataset           |
| **Observability** | LangSmith                        | Traces, prompt debugging                          |
| **Infra**         | Docker Compose, GitHub Actions   | Local dev and CI                                  |

---

## Features

### Implemented

- Monorepo scaffold (backend, frontend, data, Docker Compose, CI)
- FastAPI health check and streaming chat shell (SSE)
- Next.js chat and admin UI shells
- Versioned prompt templates and golden eval dataset stub

### Planned

- Document ingestion (PDF, docx, CSV) with chunking and metadata
- Vector indexing in Qdrant with OpenAI embeddings
- Hybrid retrieval with query expansion and citation enforcement
- Versioned prompts and low-confidence refusal guardrails
- Streaming chat API with conversation persistence
- LangGraph agent with tools:
  - `lookup_order(order_id)` - mock order status from PostgreSQL
  - `create_support_ticket(summary, priority)` - create ticket record
  - `escalate_to_human(reason)` - flag conversation for a human agent
- Ragas evaluation harness and golden dataset
- LangSmith tracing and user feedback (thumbs up/down)
- Docker Compose stack and CI workflow
- Live demo deployment

---

## Example interactions

**Billing FAQ (RAG + citations)**

> User: I was charged twice for my Pro plan last month. How do I get a refund?
>
> ResolveAI: Retrieves the billing FAQ and refund policy, then answers with citations to the relevant doc sections.

**Account action (tool calling)**

> User: What is the status of order AC-1042?
>
> ResolveAI: Calls `lookup_order("AC-1042")` and returns order status from the mock database.

**Escalation (agent routing)**

> User: I need to speak to someone now - our production API has been down for an hour.
>
> ResolveAI: Classifies high urgency, calls `escalate_to_human`, and confirms a human agent will follow up.

---

## Project structure

```
ResolveAI/
├── backend/
│   ├── app/
│   │   ├── api/          # FastAPI routes (chat, ingest, evaluate, health)
│   │   ├── agents/       # LangGraph orchestrator (Phase 4)
│   │   ├── rag/          # chunk, embed, retrieve, rerank
│   │   ├── tools/        # order lookup, tickets, escalation
│   │   ├── prompts/      # versioned templates
│   │   ├── models/       # Pydantic schemas
│   │   └── core/         # config, logging
│   ├── database/
│   │   └── postgresql/   # ORM models, repositories, migrations
│   ├── eval/             # Ragas runner + golden data
│   └── tests/
├── frontend/
│   ├── app/              # pages (home, chat, admin)
│   ├── components/       # chat UI, layout
│   ├── lib/              # API client (SSE, ingest)
│   └── types/
├── data/                 # synthetic AcmeCloud docs, FAQs, tickets
├── .github/workflows/    # lint, test, eval smoke
└── README.md
```

---

## Roadmap

| Phase | Focus      | Deliverables                                                                             |
| ----- | ---------- | ---------------------------------------------------------------------------------------- |
| **1** | Foundation | Monorepo, FastAPI health check, streaming chat shell, PostgreSQL schema                 |
| **2** | RAG        | Ingest pipeline, Qdrant indexing, retrieval in chat, citation UI                        |
| **3** | Quality    | Versioned prompts, hybrid search, query rewriting, Ragas eval v1                        |
| **4** | Agent      | LangGraph + three tools, escalation flow, LangSmith                                     |
| **5** | Polish     | Live demo, CI, README metrics, demo recording                                            |

---

## Getting started

### Clone the repository

```bash
git clone https://github.com/DavideLuppi388/ResolveAI.git
cd ResolveAI
```

### Prerequisites

- Python 3.12+
- Node.js 22+
- [uv](https://docs.astral.sh/uv/)
- Docker Desktop (for PostgreSQL, Qdrant and Redis)

### Local services (PostgreSQL, Qdrant, Redis)

```bash
docker compose up -d      # avvia i tre servizi (dati nei volumi Docker)
docker compose ps         # attendi "healthy"
```

Porte: PostgreSQL `5433`, Qdrant `6333` (REST) / `6334` (gRPC), Redis `6379`.
`docker compose down` ferma tutto mantenendo i dati; `docker compose down -v` li cancella.

### Backend

Un solo progetto Python (`pyproject.toml` nella root, gestito con [uv](https://docs.astral.sh/uv/)):

```bash
uv sync                                  # runtime + gruppo dev (uv sync --group eval aggiunge Ragas)
copy backend\.env.example backend\.env   # poi compila OPENAI_API_KEY e JWT_SECRET
alembic upgrade head                     # crea le tabelle (serve `docker compose up -d`)
python -m backend.scripts.create_superadmin --email tu@example.com --name "Il Tuo Nome"
uvicorn backend.app.main:app --reload --port 8000   # oppure: python run_api.py
```

Lancia sempre dalla root del repo: eseguire `backend/app/main.py` direttamente dà `No module named 'backend'`.

- Documentazione interattiva (Swagger): http://localhost:8000/docs - "Authorize" con email e password.
- Health check: http://localhost:8000/health
- Il superadmin crea le aziende (`POST /companies`) e vi aggiunge lo staff (`POST /companies/{id}/members`);
  lo staff carica documenti e FAQ (`POST /companies/{id}/documents`); gli utenti fanno domande
  (`POST /companies/{id}/chat`).
- Test: `uv run pytest` (usa il database `resolveai_test` nello stesso Postgres del compose).
- `python main_test.py` resta lo strumento per provare il RAG da terminale (richiede anche `JWT_SECRET`).

### Frontend

```bash
cd frontend
npm install
copy .env.local.example .env.local
npm run dev
```

Open http://localhost:3000 (the API must be running). Pages: login/register (users and companies), chat with a
company dropdown, company page for uploading documents, admin page to approve new companies. Details in
[frontend/README.md](frontend/README.md).

### Environment variables

| Variable            | Purpose                         |
| ------------------- | ------------------------------- |
| `OPENAI_API_KEY`    | Chat completions and embeddings |
| `LANGCHAIN_API_KEY` | LangSmith tracing (optional)    |
| `DATABASE_URL`      | PostgreSQL connection string    |
| `JWT_SECRET`        | Firma dei token di accesso (min. 32 caratteri, obbligatorio) |
| `REDIS_URL`         | Cache connection string         |
| `QDRANT_URL`        | Qdrant HTTP endpoint            |
| `QDRANT_API_KEY`    | Qdrant API key (if using cloud) |
| `NEXT_PUBLIC_API_URL` | Frontend URL for backend API  |

---

## Evaluation

ResolveAI uses **[Ragas](https://docs.ragas.io/)** on a curated golden dataset (question, expected sources, reference answers) to track:

- **Faithfulness** - Is the answer supported by retrieved context?
- **Answer relevancy** - Does the answer address the question?
- **Context precision** - Are the retrieved chunks on-topic?

**Target command (after Phase 3):**

```bash
python -m eval.run
```

---

## Cost estimate

Approximate cost for local development and demos:

| Service                             | Estimate                                      |
| ----------------------------------- | --------------------------------------------- |
| OpenAI (`gpt-4o-mini` + embeddings) | Under **$10** for a full build-and-demo cycle |
| Qdrant (Docker locally)             | Free                                          |
| LangSmith (free tier)               | Free                                          |

---

## Author

**Davide Luppi**

- GitHub: [@DavideLuppi388](https://github.com/DavideLuppi388)
- Repository: [github.com/DavideLuppi388/ResolveAI](https://github.com/DavideLuppi388/ResolveAI)

---

## Acknowledgments

Built as a portfolio project demonstrating modern AI engineering: RAG, prompt engineering, agents, evaluation, and production-oriented APIs.
