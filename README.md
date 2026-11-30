# ResolveAI

**Ask questions to a company's documents.** Each company uploads its policies, FAQs and documents; users pick a
company and get answers grounded in that company's files, with citations.

> **Status:** under active development. It runs locally with Docker; there is no hosted demo.

---

## What it does

| Area | Details |
| --- | --- |
| **Multi-company RAG** | One Qdrant collection; every search is filtered by `company_id`, so companies never see each other's data |
| **Retrieval** | Hybrid search (OpenAI embeddings + BM25 in the company's language), query rewriting and expansion, rank fusion, embedding cache in Redis |
| **Answers** | Structured output: reply in the language of the question, `[n]` citations that always match the listed sources, explicit "not enough information" |
| **Guardrails** | Moderation, jailbreak and off-topic checks plus masking of sensitive numbers, applied to the **question only** (never to the documents) |
| **Documents** | PDF, DOCX, TXT and FAQ CSV; background indexing with status; updating a document is safe (the old version keeps answering until the new one is ready) |
| **Accounts** | JWT authentication, argon2 passwords, company staff roles, approval of new companies, rate limits |
| **Web UI** | Chat with history and feedback, company page for documents, admin page with usage numbers |

---

## Architecture

```mermaid
flowchart LR
  UI[Next.js UI] -->|REST + JWT| API[FastAPI]
  API --> PG[(PostgreSQL<br/>users, companies, documents,<br/>conversations)]
  API --> QD[(Qdrant<br/>chunks of every company)]
  API --> RD[(Redis<br/>cache, rate limits)]
  API --> OA[OpenAI<br/>embeddings, answers, guardrails]
  API --> FS[Disk<br/>original files]
```

**A question:** guardrails check the question → it is rewritten and expanded → hybrid search in Qdrant, only on
the selected company → the model answers from those chunks with citations → question and answer are saved.

**A document:** the upload is stored and registered in Postgres (`processing`) → chunked and embedded in the
background → written to Qdrant as a new revision → activated, and the previous revision is removed.

---

## Tech stack

| Layer | Technology |
| --- | --- |
| LLM and embeddings | OpenAI `gpt-4.1-mini`, `text-embedding-3-small` |
| Backend | Python 3.12, FastAPI, SQLAlchemy (async), Alembic |
| Frontend | Next.js 15, TypeScript, Tailwind CSS |
| Data | PostgreSQL 17, Qdrant 1.18, Redis 7 (Docker Compose) |
| Safety | openai-guardrails |

---

## Getting started

Prerequisites: Python 3.12+, [uv](https://docs.astral.sh/uv/), Node.js 22+, Docker Desktop, an OpenAI API key.

```bash
git clone https://github.com/DavideLuppi388/ResolveAI.git
cd ResolveAI
```

### 1. Local services (PostgreSQL, Qdrant, Redis)

```bash
docker compose up -d      # data is kept in Docker volumes
docker compose ps         # wait until the three services are "healthy"
```

Ports: PostgreSQL `5433`, Qdrant `6333` (REST) / `6334` (gRPC), Redis `6379`.
`docker compose down` stops everything and keeps the data; `docker compose down -v` deletes it.

### 2. Backend

```bash
uv sync                                    # installs everything, including the spaCy model used by guardrails
copy backend\.env.example backend\.env     # then fill in OPENAI_API_KEY and JWT_SECRET
alembic upgrade head                       # creates the tables
python -m backend.scripts.create_superadmin --email you@example.com --name "Your Name"
python run_api.py                          # or: uvicorn backend.app.main:app --reload --port 8000
```

- Interactive API documentation: http://localhost:8000/docs ("Authorize" with your email and password)
- Health check: http://localhost:8000/health
- Always run commands from the repository root (running `backend/app/main.py` directly fails with
  `No module named 'backend'`).

### 3. Frontend

```bash
cd frontend
npm install
copy .env.local.example .env.local
npm run dev
```

Open http://localhost:3000. Pages are described in [frontend/README.md](frontend/README.md).

### First use

1. Register a company from the UI (or create one as superadmin).
2. As superadmin, approve it in the **Admin** page.
3. In **My company**, upload a document or a FAQ CSV (columns `question,answer,category`) and wait for `ready`.
4. Open **Chat**, choose the company and ask.

---

## Configuration (`backend/.env`)

| Variable | Purpose |
| --- | --- |
| `OPENAI_API_KEY` | Answers, embeddings and guardrails |
| `JWT_SECRET` | Signs the access tokens (required, at least 32 characters; never commit it) |
| `DATABASE_URL`, `REDIS_URL`, `QDRANT_URL` | Services. Use `127.0.0.1`: on Windows `localhost` adds about 2 s per connection |
| `CORS_ORIGINS` | Addresses of the web UI, comma separated |
| `USE_GUARDRAILS` | `false` disables the question checks |
| `LOGIN_MAX_FAILURES`, `REGISTER_PER_HOUR`, `CHAT_PER_MINUTE`, `CHAT_PER_DAY` | Rate limits (not applied if Redis is down) |
| `UPLOAD_DIR`, `MAX_UPLOAD_MB` | Where originals are stored and the upload size limit |

The frontend needs only `NEXT_PUBLIC_API_URL` (`frontend/.env.local`).

---

## API overview

| Endpoint | Who |
| --- | --- |
| `POST /auth/register`, `POST /auth/login`, `GET /auth/me` | everyone |
| `GET /companies`, `GET /companies/mine`, `POST /companies` | signed-in users (new companies wait for approval) |
| `/companies/{id}/documents...` | company staff |
| `/companies/{id}/members...` | company admins |
| `POST /companies/{id}/chat`, `/conversations...`, `/messages/{id}/feedback` | signed-in users (their own history) |
| `/admin/companies...` | superadmins: usage numbers, approval, deletion |

---

## Development

```bash
uv run pytest            # needs `docker compose up -d`; uses the separate database resolveai_test
uv run ruff check .
uv run mypy
cd frontend && npm run typecheck && npm run lint && npm run build
```

Tools in the repository root:

- `main_test.py`: try the RAG from the terminal (chat) or evaluate it on a CSV of questions
  (`MODE = "eval"`, see `backend/test_data/eval_questions.csv`).
- `check_qdrant.py`: shows the collections; with `--reset` (and a typed confirmation) it wipes them.

### Project structure

```
ResolveAI/
├── backend/
│   ├── app/
│   │   ├── api/          # FastAPI routes and dependencies
│   │   ├── core/         # RAG, ingestion, documents, guardrails, security, config
│   │   └── models/       # request/response schemas
│   ├── database/         # PostgreSQL (models, repositories, migrations), Qdrant, Redis
│   ├── scripts/          # create_superadmin
│   └── test_data/        # sample documents and evaluation questions
├── frontend/             # Next.js UI (app/, components/, lib/)
├── tests/                # pytest
├── docker-compose.yml
└── pyproject.toml
```

---

## Limitations and possible next steps

- No answer streaming; background indexing runs inside the API process (a crash leaves a document
  `processing`, which can be retried after 15 minutes).
- The access token is kept in `localStorage`; for production move it to an httpOnly cookie, add refresh
  tokens and serve everything over HTTPS.
- No password recovery, no page to manage company staff (the API has it).
- Evaluation uses simple string checks; tools such as Ragas are not wired in yet.

---

## Author

**Davide Luppi** — GitHub: [@DavideLuppi388](https://github.com/DavideLuppi388)

Built as a portfolio project about RAG, multi-tenancy and production-oriented APIs.
