"""Application settings loaded from the environment (PRAIRIEOPS_ prefix).

No credentials are stored in the repository; secrets come from the environment.
See env.example for the documented variables.
"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="PRAIRIEOPS_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Craft PrairieOps AI"
    app_version: str = "0.1.0"
    env: str = "dev"

    # Demo mode gates the demo persona data and the demo-only reset endpoint.
    # It must be false outside the isolated demo environment (P00-T06).
    demo_mode: bool = True

    # Session lifetime for cookie authentication (P01). 8 hours default.
    session_ttl_minutes: int = 480

    # Secure cookie attribute. None = automatic: secure outside the local
    # dev environment (env=dev stays plain HTTP for browser/e2e testing).
    # Set PRAIRIEOPS_COOKIE_SECURE=true|false to force either behavior.
    cookie_secure: bool | None = None

    database_url: str = "sqlite:///./data/prairieops.db"

    # P03 weather source mode: SYNTHETIC (default, offline demo), PUBLIC
    # (documented connector; manual ingest with provenance until verified
    # live access exists) or UNAVAILABLE. No silent fallback between modes.
    signals_mode: str = "SYNTHETIC"
    public_adapter_enabled: bool = False

    host: str = "127.0.0.1"
    port: int = 8000

    # Comma-separated browser origins allowed by CORS (used by the Vite dev server).
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def cookies_secure(self) -> bool:
        if self.cookie_secure is not None:
            return self.cookie_secure
        return self.env != "dev"


@lru_cache
def get_settings() -> Settings:
    return Settings()
