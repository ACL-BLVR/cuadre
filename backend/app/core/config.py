from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def normalize_postgres_url(raw_url: str, *, driver: str) -> str:
    """Normalize standard postgres:// / postgresql:// URLs (e.g., Neon, Render) for SQLAlchemy.

    - For `asyncpg`, maps `sslmode=require` -> `ssl=require` and strips unsupported `channel_binding`.
    - For `psycopg`, ensures `postgresql+psycopg://` scheme.
    """
    parts = urlsplit(raw_url.strip())
    scheme = parts.scheme.lower()
    if scheme in {"postgres", "postgresql", "postgresql+asyncpg", "postgresql+psycopg"}:
        target_scheme = f"postgresql+{driver}"
    else:
        return raw_url

    query_pairs = parse_qsl(parts.query, keep_blank_values=True)
    if driver == "asyncpg":
        new_pairs: list[tuple[str, str]] = []
        for k, v in query_pairs:
            if k == "channel_binding":
                continue
            if k == "sslmode":
                new_pairs.append(("ssl", v))
            else:
                new_pairs.append((k, v))
        query = urlencode(new_pairs)
    else:
        query = parts.query

    return urlunsplit((target_scheme, parts.netloc, parts.path, query, parts.fragment))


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
    database_url_sync: str = ""

    # Redis & ARQ (set INLINE_WORKER_FALLBACK=true only on single-container $0 hosts without a worker)
    redis_url: str = "redis://localhost:6379/0"
    inline_worker_fallback: bool = False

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

    @model_validator(mode="after")
    def _normalize_db_urls(self) -> "Settings":
        raw_sync = self.database_url_sync.strip() or self.database_url
        self.database_url = normalize_postgres_url(self.database_url, driver="asyncpg")
        self.database_url_sync = normalize_postgres_url(raw_sync, driver="psycopg")
        return self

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
