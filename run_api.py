"""Avvia l'API: python run_api.py   (da qui, dalla root del repo; oppure il pulsante "Run" dell'editor).

Equivale a:  uvicorn backend.app.main:app --reload --port 8000
Non lanciare backend/app/main.py direttamente: Python metterebbe backend/app nel percorso di
import invece della root, e `import backend...` fallirebbe.
"""

import uvicorn

if __name__ == "__main__":
    uvicorn.run("backend.app.main:app", host="127.0.0.1", port=8000, reload=True)
