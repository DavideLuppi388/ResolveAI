from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# config.py sta in backend/app/core/  ->  parents[2] è la cartella backend/
ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8-sig",   # gestisce il BOM che Notepad aggiunge
        extra="ignore",
    )

    # Senza default: se manca, l'errore compare subito all'avvio
    openai_api_key: str = Field(alias="OPENAI_API_KEY")
    qdrant_url: str = Field(alias="QDRANT_URL")
    redis_url: str = Field(alias="REDIS_URL")

    database_url: str = Field(
        default="postgresql+asyncpg://postgres:postgres@localhost:5432/resolveai",
        alias="DATABASE_URL",
    )
    cors_origins: str = Field(default="http://localhost:3000", alias="CORS_ORIGINS")
    debug: bool = Field(default=False, alias="DEBUG")  # usato da database/postgresql/session.py (echo SQL)


settings = Settings()