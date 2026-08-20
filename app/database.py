"""
Database engine + session setup.

Defaults to a local SQLite file (kenya_eats.db) so the whole backend
runs with zero external services. In production, just set:

    DATABASE_URL=postgresql://user:pass@host:5432/kenya_eats

and everything else (models, queries) works unchanged because we
use SQLAlchemy's ORM rather than raw SQLite-only features.
"""
import os
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./kenya_eats.db")

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
