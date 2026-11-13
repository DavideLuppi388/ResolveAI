"""Create PostgreSQL tables from SQLAlchemy metadata (development helper)."""

import asyncio

from backend.database.postgresql.models import Base
from backend.database.postgresql.session import engine


"""
Modulo di Bootstrap del Database (Helper di Sviluppo)
-----------------------------------------------------
Questo script ha il compito di tradurre le definizioni dei modelli Python (ORM) 
in tabelle fisiche all'interno del database PostgreSQL.

Funzionamento:
1. init_database: 
   - Apre una connessione transazionale tramite l'engine asincrono.
   - Utilizza 'Base.metadata.create_all', che analizza tutte le classi che 
     ereditano da 'Base' (Conversation, Message, Order, ecc.) e genera 
     automaticamente i comandi SQL 'CREATE TABLE'.
   - Poiché la creazione dei metadati è un'operazione sincrona in SQLAlchemy, 
     viene eseguita tramite 'conn.run_sync' per integrarsi nel ciclo asincrono.

2. main:
   - Punto di ingresso dello script che avvia il ciclo di eventi asyncio per 
     eseguire l'inizializzazione.

Utilizzo:
- Viene eseguito tipicamente una sola volta durante la prima installazione 
  o in ambienti di sviluppo/test per allineare lo schema del database al codice.
"""
#Crea le tabelle dal modello ORM.
async def init_database() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    print("PostgreSQL schema initialized from ORM metadata.")


#Main function per eseguire il bootstrap.
def main() -> None:
    asyncio.run(init_database())


if __name__ == "__main__":
    main()
