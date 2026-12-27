from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: str = "development"
    app_name: str = "Cuadre"
    log_level: str = "INFO"
    allowed_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Database
    database_url: str = "postgresql+asyncpg://cuadre:cuadre_dev_password@localhost:5432/cuadre"
    database_url_sync: str = "postgresql+psycopg://cuadre:cuadre_dev_password@localhost:5432/cuadre"

    # Redis & ARQ
    redis_url: str = "redis://localhost:6379/0"

    # Security
    jwt_secret_key: str = "dev-only-change-me-use-openssl-rand-hex-32"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    cookie_secure: bool = False
    cookie_name: str = "cuadre_session"

    # Files
    storage_dir: Path = Path("./storage")
    max_upload_mb: int = 25

    # External FX rates (Frankfurter public API — no key required)
    fx_api_base_url: str = "https://api.frankfurter.dev/v1"
    fx_api_timeout_seconds: float = 10.0

    # Demo workspace
    demo_workspace_enabled: bool = True
    demo_user_email: str = "demo@cuadre.app"
    demo_user_password: str = "DemoAnalyst2026!"

    # Optional Gemini PDF invoice extractor (M6)
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    @property
    def ai_extraction_enabled(self) -> bool:
        return bool(self.gemini_api_key.strip())

    @field_validator("storage_dir", mode="before")
    @classmethod
    def _coerce_path(cls, value: str | Path) -> Path:
        return Path(value)


@lru_cache
def get_settings() -> Settings:
    return Settings()
