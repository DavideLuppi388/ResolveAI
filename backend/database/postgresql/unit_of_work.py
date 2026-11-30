import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database.postgresql.repositories import (
    CompanyRepository,
    ConversationRepository,
    DocumentRepository,
    MessageRepository,
    UserRepository,
)

"""
Pattern Unit of Work (UoW) - Coordinatore delle Transazioni
-----------------------------------------------------------
Questo modulo implementa il pattern Unit of Work, che funge da unico punto di accesso 
per la gestione dei dati e delle transazioni atomiche.

Obiettivi principali:
1. Atomicità (All-or-Nothing): Garantisce che una serie di operazioni (es. salvataggio 
   di un messaggio e aggiornamento di una conversazione) vengano completate con successo 
   insieme, oppure che nessuna di esse venga applicata in caso di errore.

2. Centralizzazione delle Repository: Raggruppa tutte le repository specifiche 
   (Companies, Users, Documents, Conversations, Messages) sotto un'unica interfaccia, 
   iniettando in ognuna la stessa sessione di database.

Metodi chiave:
- commit(): Conferma tutte le modifiche effettuate durante la transazione corrente 
  rendendole persistenti nel database.
- rollback(): Annulla tutte le modifiche pendenti se si verifica un errore, 
  riportando il database allo stato precedente l'inizio della transazione.

Utilizzo tipico:
Viene istanziato all'inizio di una richiesta o di un processo logico per gestire 
il ciclo di vita della sessione in modo coerente e sicuro.
"""

#Unit of Work. Raggruppa le repository e le transazioni per una singola richiesta.
class PostgreSQLUnitOfWork:
    """Groups repositories and transaction boundaries for a single request."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.companies = CompanyRepository(session)
        self.users = UserRepository(session)
        self.documents = DocumentRepository(session)
        self.conversations = ConversationRepository(session)
        self.messages = MessageRepository(session)

    # Lock "advisory" di Postgres: mette in fila le operazioni che toccano la stessa cosa.
    # Si libera da solo al commit o al rollback della transazione.
    async def lock(self, key: str, *, shared: bool = False) -> None:
        function = "pg_advisory_xact_lock_shared" if shared else "pg_advisory_xact_lock"
        await self.session.execute(text(f"SELECT {function}(hashtextextended(:key, 0))"), {"key": key})

    # Lock di un'azienda: condiviso per lavorare sui suoi documenti, esclusivo per cancellarla.
    async def lock_company(self, company_id: uuid.UUID, *, shared: bool = False) -> None:
        await self.lock(f"company:{company_id}", shared=shared)

    #Commit delle transazioni.
    async def commit(self) -> None:
        await self.session.commit()

    #Rollback delle transazioni.
    async def rollback(self) -> None:
        await self.session.rollback()

