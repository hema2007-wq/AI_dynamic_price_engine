from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from sqlalchemy.orm import sessionmaker

from app.db import Base, make_engine

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture()
def train_csv() -> Path:
    return FIXTURES_DIR / "mini_train.csv"


@pytest.fixture()
def store_csv() -> Path:
    return FIXTURES_DIR / "mini_store.csv"


@pytest.fixture()
def engine(tmp_path):
    # File-based SQLite (not :memory:) so a background thread (ReplayEngine)
    # can open its own connection to the same database.
    db_path = tmp_path / "test.db"
    eng = make_engine(f"sqlite:///{db_path.as_posix()}")
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture()
def session_factory(engine):
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


@pytest.fixture()
def db_session(session_factory):
    session = session_factory()
    yield session
    session.close()


@pytest.fixture()
def ingested_session(db_session, train_csv, store_csv):
    """A session with the mini fixture already ingested."""
    from app.ingest import ingest

    ingest(train_csv, store_csv, db_session)
    return db_session
