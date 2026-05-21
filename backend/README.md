# ResolveAI Backend

Backend service for ResolveAI built with FastAPI and Python 3.12.

## Purpose

- Expose chat, ingest, evaluation, and health APIs
- Coordinate RAG and agent flows
- Integrate tools for support operations

## Prerequisites

- Python 3.12+
- PostgreSQL (local)
- Redis
- Qdrant
- OpenAI API key

## Setup

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
```

Copy environment template:

```bash
copy .env.example .env
```

Run development server:

```bash
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

## Database (PostgreSQL)

See `database/README.md` for schema, repositories, and local setup.

Quick start:

```sql
CREATE DATABASE resolveai;
```

```bash
psql -h localhost -U postgres -d resolveai -f database/postgresql/migrations/001_initial_schema.sql
psql -h localhost -U postgres -d resolveai -f database/postgresql/seed/001_orders.sql
```

## Quality tools

- Lint: `ruff check app database tests eval`
- Type check: `mypy app database`
- Test: `pytest -q`
