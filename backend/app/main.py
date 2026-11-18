"""App FastAPI di ResolveAI.

Avvio (dalla root del repo):
    uvicorn backend.app.main:app --reload --port 8000
Documentazione interattiva: http://localhost:8000/docs
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app.api.routes import auth, chat, companies, documents, health
from backend.app.core.config import settings
from backend.app.core.state import build_state
from backend.database.postgresql.session import engine

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.resolve = build_state()   # client Qdrant/Redis/OpenAI/guardrails condivisi
    yield
    await engine.dispose()


def create_app() -> FastAPI:
    app = FastAPI(title="ResolveAI API", version="0.1.0", lifespan=lifespan)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(companies.router)
    app.include_router(companies.admin_router)
    app.include_router(chat.router)
    app.include_router(documents.router)
    return app


app = create_app()
