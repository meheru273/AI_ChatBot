"""Settings for the stream service, read from the environment or the repo's .env."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    kafka_bootstrap: str = "localhost:9092"
    schema_registry_url: str = "http://localhost:8081"
    # The application role: row-level security applies to it (DR-14).
    postgres_app_dsn: str = "postgresql://app_user:app_dev@localhost:5432/banchan"
    mongo_uri: str = "mongodb://localhost:27017/?directConnection=true"
    mongo_db: str = "menu"


@lru_cache
def get_settings() -> Settings:
    return Settings()
