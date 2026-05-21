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

1. Create database:

```sql
CREATE DATABASE resolveai;
```
then
```bash
cd backend
```

2. Apply SQL migration (recommended):

```bash
psql -h localhost -U postgres -d resolveai -f database/postgresql/migrations/001_initial_schema.sql
psql -h localhost -U postgres -d resolveai -f database/postgresql/seed/001_orders.sql
```

3. Or bootstrap from ORM (development):

```bash
cd backend
python -m database.postgresql.bootstrap
```

4. Configure connection in `backend/.env`:

```env
DATABASE_URL=postgresql+asyncpg://postgres:<password>@localhost:5432/resolveai
```

## Tables

| Table            | Purpose                                      |
| ---------------- | -------------------------------------------- |
| `conversations`  | Chat sessions and escalation state           |
| `messages`       | User/assistant/system messages + citations   |
| `tool_audit_log` | Tool invocation audit trail                  |
| `orders`         | Mock order records for `lookup_order` tool   |
