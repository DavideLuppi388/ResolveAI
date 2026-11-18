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

    # Segreto per firmare i JWT: obbligatorio, nessun default (python -c "import secrets; print(secrets.token_urlsafe(48))")
    jwt_secret: str = Field(alias="JWT_SECRET", min_length=32)
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = Field(default=60 * 12, alias="JWT_EXPIRE_MINUTES")

    database_url: str = Field(
        default="postgresql+asyncpg://postgres:postgres@localhost:5433/resolveai",
        alias="DATABASE_URL",
    )

    # --- RAG
    collection_name: str = Field(default="resolveAI", alias="QDRANT_COLLECTION")
    emb_model: str = "text-embedding-3-small"
    emb_dim: int = 1536
    llm_model: str = "gpt-4.1-mini"
    top_k: int = 3
    use_guardrails: bool = Field(default=True, alias="USE_GUARDRAILS")
    guardrails_config: str = str(ENV_FILE.parent / "guardrails_config.json")

    # --- Upload documenti
    upload_dir: str = Field(default="data/uploads", alias="UPLOAD_DIR")
    max_upload_mb: int = Field(default=20, alias="MAX_UPLOAD_MB")
    cors_origins: str = Field(default="http://localhost:3000", alias="CORS_ORIGINS")
    debug: bool = Field(default=False, alias="DEBUG")  # usato da database/postgresql/session.py (echo SQL)


settings = Settings()