"""Crea (o promuove) un amministratore della piattaforma.

    python -m backend.scripts.create_superadmin --email tu@example.com --name "Il Tuo Nome"

La password viene chiesta da tastiera (non resta nella cronologia della shell).
Se l'email esiste gia', l'utente viene promosso a superadmin e la password NON cambia.
"""

import argparse
import asyncio
import getpass
import sys
from collections.abc import Callable

from backend.app.core.security import hash_password
from backend.database.postgresql.session import async_session_factory, engine
from backend.database.postgresql.unit_of_work import PostgreSQLUnitOfWork

MIN_PASSWORD_LENGTH = 8


def ask_password() -> str:
    password = getpass.getpass(f"Password (min {MIN_PASSWORD_LENGTH} caratteri): ")
    if len(password) < MIN_PASSWORD_LENGTH or password != getpass.getpass("Ripeti la password: "):
        sys.exit("Password troppo corta o non coincidente.")
    return password


async def create_or_promote(email: str, name: str, get_password: Callable[[], str]) -> str:
    """Una sola sessione e un solo event loop. La password si chiede solo per un utente nuovo."""
    async with async_session_factory() as session:
        uow = PostgreSQLUnitOfWork(session)
        user = await uow.users.get_by_email(email)
        if user is not None:
            user.is_superadmin = True
            await uow.commit()
            return f"Existing user {user.email} promoted to superadmin."
        user = await uow.users.create(
            email=email, password_hash=hash_password(get_password()), name=name, is_superadmin=True
        )
        await uow.commit()
        return f"Superadmin {user.email} created (id={user.id})."


async def _main(email: str, name: str) -> None:
    try:
        print(await create_or_promote(email, name, ask_password))
    finally:
        await engine.dispose()   # chiude il pool prima che l'event loop venga chiuso


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--email", required=True)
    parser.add_argument("--name", required=True)
    args = parser.parse_args()
    asyncio.run(_main(args.email, args.name))


if __name__ == "__main__":
    main()
