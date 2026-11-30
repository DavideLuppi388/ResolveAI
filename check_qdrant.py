"""Strumento di sviluppo: mostra le collection di Qdrant e, su conferma, AZZERA i dati del RAG.

    python check_qdrant.py             # solo lettura
    python check_qdrant.py --reset     # cancella la collection (TUTTE le aziende) e la cache Redis

Dopo un reset i documenti risultano ancora in Postgres: vanno reindicizzati (pulsante "Reindex"
nella pagina azienda, oppure ricaricando i file).
"""

import argparse
import sys

from backend.app.core.config import settings
from backend.database.qdrant.qdrant_database import Qdrant
from backend.database.redis.redis_database import Redis

CONFIRMATION = "CANCELLA"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--reset", action="store_true", help="cancella collection e cache (chiede conferma)")
    args = parser.parse_args()

    qdrant = Qdrant(url=settings.qdrant_url)
    for collection in qdrant.client.get_collections().collections:
        points = qdrant.client.count(collection.name, exact=True).count
        print(f"{collection.name}: {points} punti")

    if not args.reset:
        return
    print(
        f"\nStai per cancellare la collection '{settings.collection_name}' (i documenti di TUTTE le aziende) "
        "e l'intero database Redis. Non si puo' annullare."
    )
    if input(f"Scrivi {CONFIRMATION} per confermare: ").strip() != CONFIRMATION:
        sys.exit("Annullato: non ho cancellato nulla.")
    qdrant.delete_collection(settings.collection_name)
    Redis(url=settings.redis_url).client.flushdb()
    print("Fatto. Reindicizza i documenti per poterli interrogare di nuovo.")


if __name__ == "__main__":
    main()
