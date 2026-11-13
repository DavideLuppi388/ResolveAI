# Database Layer

Persistence code is organized by database engine under `database/`.

## PostgreSQL layout

```
database/postgresql/
├── models/           # SQLAlchemy ORM entities
├── repositories/     # Data access layer (CRUD/query methods)
├── migrations/       # SQL migration scripts
├── seed/             # Seed data for local development
├── session.py        # Async engine + session factory
├── unit_of_work.py   # Repository grouping per request/transaction
└── bootstrap.py      # Dev helper to create tables from ORM metadata
```

## Design principles

- **ORM models** map tables and relationships only.
- **Repositories** encapsulate SQL/query logic.
- **Unit of Work** groups repositories and transaction boundaries.
- **API schemas** stay in `app/models/` (Pydantic), separate from ORM models.

## Local setup

1. Start the database (creates the empty `resolveai` database):

```bash
docker compose up -d postgres
```

2. Connection string in `backend/.env` (see `backend/.env.example`; one `DATABASE_URL=` only):

```env
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/resolveai
```

3. Apply the migrations (from the repo root):

```bash
alembic upgrade head
```

After changing a model:

```bash
alembic revision --autogenerate -m "what changed"   # review the generated file!
alembic upgrade head
```

`python -m backend.database.postgresql.bootstrap` (create_all) is only for throwaway databases:
it does not record a migration version, so Alembic would then try to create the tables again.

## Tables

| Table             | Purpose                                                                                   |
| ----------------- | ----------------------------------------------------------------------------------------- |
| `companies`       | Tenants. `id` is the `company_id` stored in Qdrant payloads and Redis keys                |
| `users`           | End users and company staff (password stored only as a hash)                             |
| `company_members` | Which user manages which company, with role `admin` / `editor`                           |
| `documents`       | Documents and FAQ files per company; `id` is the Qdrant `doc_id`; ingestion `status`     |
| `conversations`   | Chat sessions, always tied to one company (and optionally a user)                        |
| `messages`        | User/assistant messages, citations, retrieved chunks, latency, guardrail block, feedback |

Postgres is the source of truth for documents: Qdrant chunks are derived from it.
