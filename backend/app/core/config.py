from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=r"backend\.env",
        env_file_encoding="utf-8",
        extra="ignore",
    )
    
    openai_api_key: str = Field(
        default="",
        alias="OPENAI_API_KEY",
    )
    
    qdrant_url: str = Field(
        default="",
        alias="QDRANT_URL"
    )
    
    redis_url: str = Field(
        default="",
        alias="REDIS_URL"
    )

    database_url: str = Field(
        default="postgresql+asyncpg://postgres:postgres@localhost:5432/resolveai",
        alias="DATABASE_URL",
    )

    cors_origins: str = Field(
        default="http://localhost:3000",
        alias="CORS_ORIGINS",
    )


settings = Settings()
