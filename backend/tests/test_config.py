from app.core.config import normalize_postgres_url


def test_normalize_neon_url_for_asyncpg():
    raw = "postgresql://user:pass@ep-cool.neon.tech/cuadre?sslmode=require&channel_binding=require"
    assert (
        normalize_postgres_url(raw, driver="asyncpg")
        == "postgresql+asyncpg://user:pass@ep-cool.neon.tech/cuadre?ssl=require"
    )


def test_normalize_postgres_scheme_for_psycopg():
    raw = "postgres://user:pass@host:5432/cuadre?sslmode=require"
    assert (
        normalize_postgres_url(raw, driver="psycopg")
        == "postgresql+psycopg://user:pass@host:5432/cuadre?sslmode=require"
    )


def test_normalize_leaves_non_postgres_url_unchanged():
    raw = "sqlite:///./local.db"
    assert normalize_postgres_url(raw, driver="asyncpg") == raw
