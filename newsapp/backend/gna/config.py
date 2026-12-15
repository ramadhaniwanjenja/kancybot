"""Settings from environment variables (or newsapp/backend/.env). No secret has a default."""
from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # PostgreSQL in production; SQLite is accepted for local development and tests.
    database_url: str = "sqlite:///./gna.sqlite3"

    # Signs login tokens. Required: the app refuses to start without 32+ characters.
    jwt_secret: str = Field(default="", min_length=0)
    token_hours: int = 24 * 7

    # One-time bootstrap: if no ADMIN exists, `python -m gna.cli create-admin` creates one
    # from these. Remove ADMIN_PASSWORD from .env after the first login.
    admin_email: str | None = None
    admin_password: str | None = None

    # Comma-separated origins allowed to call the API from a browser (the admin dashboard).
    cors_origins: str = ""

    # Optional Firebase Cloud Messaging (free). Path to the service-account JSON.
    # Without it the phone app checks for new signals itself every 15 minutes.
    fcm_service_account_file: str | None = None

    # Optional free BLS v2 key (raises the daily query limit from 25 to 500).
    bls_api_key: str | None = None

    scheduler_enabled: bool = True
    cache_dir: str = ".cache"

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
