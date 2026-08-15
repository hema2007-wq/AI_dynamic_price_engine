from __future__ import annotations

import datetime as dt
import tempfile
from pathlib import Path

import numpy as np
import pytest
from sqlalchemy.orm import sessionmaker

from app.db import Base, make_engine
from app.models import DailyRecord, Location, SKU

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


@pytest.fixture()
def long_history_factory(db_session):
    """Factory fixture for the Demand Analytics tests (FR-4/FR-5): builds a
    Location with `n_days` of real-shaped `DailyRecord` history directly
    (bypassing ingest.py's CSV parsing -- the mini CSV fixtures are only 4
    days, far too short to train/backtest a forecaster or identify an
    elasticity), then synthesizes its SKU/price/quantity layer on top via
    the real `synthesize_location` (same generation path production data
    goes through, not a parallel test-only mechanism).

    Returns a `(location, skus)` pair; call again with a different
    `location_id` for a second, independent Location in the same session
    (e.g. to test the cross-Location elasticity fallback).
    """

    def _make(n_days: int = 200, location_id: int = 9001, seed: int = 42) -> tuple[Location, list[SKU]]:
        from app.synthesize import synthesize_location

        location = Location(id=location_id, store_type="a", assortment="a", source="real")
        db_session.add(location)
        db_session.flush()

        base_date = dt.date(2014, 1, 1)
        rng = np.random.default_rng(seed)
        for i in range(n_days):
            date = base_date + dt.timedelta(days=i)
            dow = date.isoweekday()
            weekly_pattern = 1.0 + 0.15 * np.sin(2 * np.pi * i / 7)
            trend = 1.0 + 0.0005 * i
            promo = 1 if (i % 9 == 0) else 0
            school_holiday = 1 if (i % 23 == 0) else 0
            state_holiday = "a" if (i % 97 == 0) else "0"
            noise = float(rng.normal(1.0, 0.05))
            promo_lift = 1.15 if promo else 1.0
            sales = max(500.0 * weekly_pattern * trend * promo_lift * noise, 50.0)
            customers = max(int(sales / 8), 10)
            db_session.add(
                DailyRecord(
                    location_id=location_id,
                    date=date,
                    day_of_week=dow,
                    sales=round(sales, 2),
                    customers=customers,
                    open=1,
                    promo=promo,
                    state_holiday=state_holiday,
                    school_holiday=school_holiday,
                    source="real",
                )
            )
        db_session.flush()

        synthesize_location(db_session, location, rng=np.random.default_rng(seed + 1), regenerate=True)
        db_session.commit()

        skus = db_session.query(SKU).filter_by(location_id=location_id).order_by(SKU.id).all()
        return location, skus

    return _make


@pytest.fixture()
def long_history_session(long_history_factory) -> tuple[Location, list[SKU]]:
    """A ready-made ~200-day history for one Location -- for tests that just
    need 'ample history' without customizing days/location id/seed."""
    return long_history_factory(n_days=200)
