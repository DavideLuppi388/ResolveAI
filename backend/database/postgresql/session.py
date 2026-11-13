from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from backend.app.core.config import settings


"""
Modulo di Gestione Sessioni Database (SQLAlchemy Async)
------------------------------------------------------
Questo file costituisce l'infrastruttura di comunicazione tra l'applicazione 
e il database PostgreSQL, utilizzando il paradigma asincrono.

Componenti principali:
1. Engine (Motore): 
   - Gestisce il pool di connessioni verso il database.
   - Utilizza l'URL fornito nelle impostazioni (settings.database_url).
   - 'echo=settings.debug' permette di stampare i log SQL durante lo sviluppo.
   - 'pool_pre_ping=True' verifica la validità della connessione prima di ogni uso.

2. AsyncSessionMaker (Fabbrica di sessioni):
   - Genera oggetti AsyncSession, che rappresentano transazioni individuali.
   - 'expire_on_commit=False' evita il ricaricamento automatico degli oggetti dopo un commit, 
     migliorando le prestazioni in contesti asincroni.

3. get_session (Dependency Injection):
   - Funzione generatrice asincrona per fornire sessioni pulite ai vari componenti (es. FastAPI).
   - Garantisce la chiusura automatica della sessione al termine del ciclo di vita della richiesta.

"""

#Engine per la connessione al database.
engine = create_async_engine(
    settings.database_url,
    #Stampa i log SQL durante lo sviluppo.
    echo=settings.debug,
    #Verifica la validità della connessione prima di ogni uso.
    #Evita errori di connessione al database.
    pool_pre_ping=True,
)

#Factory per la creazione delle sessioni.
async_session_factory = async_sessionmaker(
    engine,
    #Classe per la creazione delle sessioni.
    class_=AsyncSession,
    #Evita il ricaricamento automatico degli oggetti dopo un commit, 
    #migliorando le prestazioni in contesti asincroni.
    expire_on_commit=False,
)

#Generatore per le sessioni.
async def get_session() -> AsyncGenerator[AsyncSession, None]:
    async with async_session_factory() as session:
        yield session
