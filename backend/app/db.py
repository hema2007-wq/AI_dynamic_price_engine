"""SQLAlchemy engine/session setup and table creation.

Kept deliberately thin: one engine bound to settings.db_url, a session
factory callers use directly (ingest/synthesize/replay all take an
explicit Session rather than reaching for a global), and `init_db()` to
create tables. Swapping SQLite for Postgres is just changing DB_URL.
"""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import settings


class Base(DeclarativeBase):
    pass


def make_engine(db_url: str | None = None):
    url = db_url or settings.db_url
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    return create_engine(url, connect_args=connect_args, future=True)


# Module-level default engine/session factory for convenience callers
# (scripts, __main__). Tests build their own isolated engine instead of
# relying on this singleton.
engine = make_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def init_db(bind_engine=None) -> None:
    """Create all tables (idempotent) against the given engine, or the default one."""
    # Import here to avoid a circular import (models.py imports Base from this module).
    from . import models  # noqa: F401

    Base.metadata.create_all(bind=bind_engine or engine)


def get_session(session_factory=None) -> Session:
    factory = session_factory or SessionLocal
    return factory()
