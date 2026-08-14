from __future__ import annotations

import datetime as dt

from app.ingest import ingest
from app.models import DailyRecord, Location


def test_normal_ingestion_queryable_by_location_and_date(db_session, train_csv, store_csv):
    ingest(train_csv, store_csv, db_session)

    rec = (
        db_session.query(DailyRecord)
        .filter_by(location_id=1, date=dt.date(2015, 7, 31))
        .one()
    )
    assert rec.sales == 5263
    assert rec.customers == 555
    assert rec.source == "real"

    loc = db_session.get(Location, 1)
    assert loc is not None
    assert loc.store_type == "c"
    assert loc.assortment == "a"
    assert loc.source == "real"


def test_closed_store_days_excluded_with_reported_count(db_session, train_csv, store_csv):
    stats = ingest(train_csv, store_csv, db_session)

    # Fixture has 3 Open=0 rows: store2@2015-08-01, store1@2015-08-02, store2@2015-08-02.
    assert stats.excluded_closed == 3

    assert (
        db_session.query(DailyRecord)
        .filter_by(location_id=2, date=dt.date(2015, 8, 1))
        .one_or_none()
        is None
    )
    assert (
        db_session.query(DailyRecord)
        .filter_by(location_id=1, date=dt.date(2015, 8, 2))
        .one_or_none()
        is None
    )


def test_missing_critical_fields_excluded_with_reported_count(db_session, train_csv, store_csv):
    stats = ingest(train_csv, store_csv, db_session)

    # Fixture has 1 row with Open=1 but blank Sales/Customers: store3@2015-08-01.
    assert stats.excluded_missing_critical == 1
    assert (
        db_session.query(DailyRecord)
        .filter_by(location_id=3, date=dt.date(2015, 8, 1))
        .one_or_none()
        is None
    )


def test_ingest_stats_totals_and_locations(db_session, train_csv, store_csv):
    stats = ingest(train_csv, store_csv, db_session)

    assert stats.total_rows == 12
    assert stats.excluded_closed == 3
    assert stats.excluded_missing_critical == 1
    assert stats.ingested_rows == 8
    assert stats.locations_ingested == 3
    assert stats.excluded_total == 4

    # Every remaining row is queryable.
    assert db_session.query(DailyRecord).count() == 8


def test_ingest_is_idempotent_on_rerun(db_session, train_csv, store_csv):
    ingest(train_csv, store_csv, db_session)
    stats_2 = ingest(train_csv, store_csv, db_session)

    # Re-running should upsert, not duplicate rows.
    assert db_session.query(DailyRecord).count() == 8
    assert stats_2.ingested_rows == 8
    assert stats_2.locations_ingested == 0  # locations already existed
