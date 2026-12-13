from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "DocIntel AI"
    api_v1_prefix: str = "/api/v1"

    database_url: str = "postgresql+psycopg://docintel:docintel_secret@localhost:5432/docintel"
    redis_url: str = "redis://localhost:6379/0"

    api_key: str = "dev-api-key-change-me"
    jwt_secret: str = "dev-jwt-secret-change-me"
    cors_origins: str = "http://localhost:3000"

    storage_dir: str = "./storage"
    max_upload_size_mb: int = 50
    max_pdf_pages: int = 1200

    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    gemini_embedding_model: str = "text-embedding-004"
    llm_enabled: bool = True

    rate_limit_upload_per_min: int = 60
    rate_limit_search_per_min: int = 120
    ocr_timeout_seconds: int = 30
    llm_max_retries: int = 3


@lru_cache
def get_settings() -> Settings:
    return Settings()
