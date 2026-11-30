from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# config.py sta in backend/app/core/  ->  parents[2] è la cartella backend/
ENV_FILE = Path(__file__).resolve().parents[2] / ".env"
REPO_ROOT = ENV_FILE.parents[1]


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

    # Segreto per firmare i JWT: obbligatorio, nessun default. Si genera con:
    #   python -c "import secrets; print(secrets.token_urlsafe(48))"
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
    top_k: int = 5   # chunk dati al modello: con 3 il dato a volte restava fuori
    use_guardrails: bool = Field(default=True, alias="USE_GUARDRAILS")
    guardrails_config: str = str(ENV_FILE.parent / "guardrails_config.json")

    # --- Upload documenti (un percorso relativo parte dalla root del repository, non da dove si avvia)
    upload_dir: str = Field(default="data/uploads", alias="UPLOAD_DIR", validate_default=True)
    max_upload_mb: int = Field(default=20, alias="MAX_UPLOAD_MB")

    # --- Limiti anti-abuso (contati in Redis; se Redis e' spento non si applicano)
    login_max_failures: int = Field(default=10, alias="LOGIN_MAX_FAILURES")       # per email e indirizzo
    login_window_seconds: int = Field(default=15 * 60, alias="LOGIN_WINDOW_SECONDS")
    register_per_hour: int = Field(default=20, alias="REGISTER_PER_HOUR")         # per indirizzo
    chat_per_minute: int = Field(default=20, alias="CHAT_PER_MINUTE")             # per utente
    chat_per_day: int = Field(default=500, alias="CHAT_PER_DAY")                  # per utente

    cors_origins: str = Field(
        default="http://localhost:3000,http://127.0.0.1:3000", alias="CORS_ORIGINS"
    )
    debug: bool = Field(default=False, alias="DEBUG")  # usato da database/postgresql/session.py (echo SQL)

    @field_validator("upload_dir")
    @classmethod
    def _absolute_upload_dir(cls, value: str) -> str:
        path = Path(value)
        return str(path if path.is_absolute() else REPO_ROOT / path)


settings = Settings()  # type: ignore[call-arg]  # i valori arrivano da .env