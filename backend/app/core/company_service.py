"""Operazioni sulle aziende che toccano piu' archivi (Postgres, Qdrant, Redis, disco)."""

import asyncio
import logging
import shutil

from backend.app.core.document_service import IngestionDeps
from backend.app.core.slug import MAX_SLUG_LENGTH, slugify
from backend.database.postgresql.models import Company
from backend.database.postgresql.unit_of_work import PostgreSQLUnitOfWork
from backend.database.redis.redis_database import Redis

logger = logging.getLogger(__name__)


async def unique_slug(uow: PostgreSQLUnitOfWork, name: str) -> str:
    """Slug generato dal nome e libero: se "acme" esiste gia' prova "acme-2", "acme-3", ..."""
    base = slugify(name)
    candidate = base
    for n in range(2, 1000):
        if await uow.companies.get_by_slug(candidate) is None:
            return candidate
        suffix = f"-{n}"
        candidate = f"{base[: MAX_SLUG_LENGTH - len(suffix)].rstrip('-')}{suffix}"
    raise ValueError("Could not generate a free company ID.")


async def delete_company(
    uow: PostgreSQLUnitOfWork, deps: IngestionDeps, redis: Redis, company: Company
) -> None:
    """Cancella un'azienda con TUTTO: chunk in Qdrant, righe in Postgres (documenti, conversazioni,
    messaggi, membri), cache in Redis e file originali.

    Qdrant per primo: se fallisce non si cancella niente (l'azienda resta e si puo' riprovare).
    Cache e file vengono dopo, su base best-effort: se falliscono restano solo briciole inutili,
    mai dati raggiungibili.
    """
    company_id = str(company.id)
    # Lock esclusivo: aspetta le scritture in corso sui suoi documenti. Le indicizzazioni che
    # finiscono dopo trovano il documento cancellato e tolgono i propri chunk.
    await uow.lock_company(company.id)
    await asyncio.to_thread(deps.qdrant.delete_by_company, deps.collection_name, company_id)

    await uow.companies.delete(company)
    await uow.commit()

    try:
        await asyncio.to_thread(redis.delete_company_cache, company_id)
        await asyncio.to_thread(shutil.rmtree, deps.upload_dir / company_id, True)
    except Exception:  # noqa: BLE001 - l'azienda e' gia' cancellata: si segnala e basta
        logger.exception("Company %s deleted, but cache/files cleanup failed.", company_id)
