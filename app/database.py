"""
Database engine + session setup.

Uses the validated `settings.DATABASE_URL` (SQLite by default for
zero-dependency local dev; Postgres in production via DATABASE_URL).
Schema changes are applied via Alembic migrations (see alembic/), not
via Base.metadata.create_all() in production — that call is retained
here only as a convenience for local SQLite development.
"""
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

from .config import settings

connect_args = {"check_same_thread": False} if settings.DATABASE_URL.startswith("sqlite") else {}

engine_kwargs = {"connect_args": connect_args}
if not settings.DATABASE_URL.startswith("sqlite"):
    # Sensible pool defaults for Postgres; tune via env if needed later.
    engine_kwargs.update(pool_size=5, max_overflow=10, pool_pre_ping=True, pool_recycle=1800)

engine = create_engine(settings.DATABASE_URL, **engine_kwargs)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    except Exception:
        # Explicit rollback on any exception raised while handling the
        # request -- don't rely on implicit rollback-on-close, which is
        # true for the default connection pool behavior but is exactly
        # the kind of "should be true" assumption that has no business
        # being load-bearing for transaction safety in a payments system.
        db.rollback()
        raise
    finally:
        db.close()


def database_is_reachable() -> bool:
    """Used by the /ready health check."""
    try:
        from sqlalchemy import text
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
