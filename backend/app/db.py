"""SQLAlchemy engine/session setup and table creation.

Kept deliberately thin: one engine bound to settings.db_url, a session
factory callers use directly (ingest/synthesize/replay all take an
explicit Session rather than reaching for a global), and `init_db()` to
create tables. Swapping SQLite for Postgres is just changing DB_URL.
"""

from __future__ import annotations

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import settings


class Base(DeclarativeBase):
    pass


def make_engine(db_url: str | None = None):
    url = db_url or settings.db_url
    is_sqlite = url.startswith("sqlite")
    connect_args = {"check_same_thread": False} if is_sqlite else {}
    eng = create_engine(url, connect_args=connect_args, future=True)

    if is_sqlite:
        # WAL lets readers (dashboard polling) proceed while the replay
        # engine writes, instead of raising "database is locked"; the
        # busy_timeout is a belt-and-suspenders fallback for the rare
        # writer-vs-writer collision WAL doesn't eliminate.
        @event.listens_for(eng, "connect")
        def _set_sqlite_pragma(dbapi_connection, _record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=30000")
            cursor.close()

    return eng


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
