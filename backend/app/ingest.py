"""FR-1: Rossmann dataset ingestion and normalization.

Parses train.csv + store.csv into the canonical Location x time schema.
Closed-store days (Open=0) and rows missing Sales/Customers are excluded
-- never silently: every exclusion is counted and returned in IngestStats,
and a summary is logged.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from sqlalchemy import insert, update
from sqlalchemy.orm import Session

from .models import DailyRecord, Location

logger = logging.getLogger(__name__)


@dataclass
class IngestStats:
    total_rows: int
    ingested_rows: int
    excluded_closed: int
    excluded_missing_critical: int
    locations_ingested: int

    @property
    def excluded_total(self) -> int:
        return self.excluded_closed + self.excluded_missing_critical


def _to_float(value) -> float | None:
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except TypeError:
        pass
    return float(value)


def _to_int(value) -> int | None:
    f = _to_float(value)
    return int(f) if f is not None else None


def _to_str_or_none(value) -> str | None:
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except TypeError:
        pass
    s = str(value).strip()
    return s or None


def _ingest_store_csv(store_csv: Path, session: Session) -> int:
    """Upsert store.csv rows into Location. Returns count of newly-created locations."""
    store_df = pd.read_csv(store_csv)
    created = 0
    for _, row in store_df.iterrows():
        store_id = int(row["Store"])
        loc = session.get(Location, store_id)
        if loc is None:
            loc = Location(id=store_id)
            session.add(loc)
            created += 1
        loc.store_type = str(row.get("StoreType", "unknown"))
        loc.assortment = str(row.get("Assortment", "unknown"))
        loc.competition_distance = _to_float(row.get("CompetitionDistance"))
        loc.competition_open_since_month = _to_int(row.get("CompetitionOpenSinceMonth"))
        loc.competition_open_since_year = _to_int(row.get("CompetitionOpenSinceYear"))
        loc.promo2 = _to_int(row.get("Promo2")) or 0
        loc.promo2_since_week = _to_int(row.get("Promo2SinceWeek"))
        loc.promo2_since_year = _to_int(row.get("Promo2SinceYear"))
        loc.promo_interval = _to_str_or_none(row.get("PromoInterval"))
        loc.source = "real"
    session.flush()
    return created


def ingest(train_csv: Path | str, store_csv: Path | str, session: Session) -> IngestStats:
    """Ingest Rossmann train.csv + store.csv into the canonical schema.

    Returns IngestStats with counts of ingested and excluded rows. Commits
    the session on success.

    Vectorized over pandas + bulk INSERT/UPDATE rather than a per-row ORM
    query+write loop: at Rossmann's real scale (~1M train.csv rows) a
    per-row `SELECT ... WHERE location_id=? AND date=?` existence check
    means ~1M individual round-trips, which is minutes-to-hours slower than
    one bulk existing-keys query plus batched inserts/updates for the same
    upsert semantics.
    """
    train_csv = Path(train_csv)
    store_csv = Path(store_csv)

    locations_created = _ingest_store_csv(store_csv, session)

    train_df = pd.read_csv(train_csv, parse_dates=["Date"])
    total_rows = len(train_df)

    open_num = pd.to_numeric(train_df.get("Open"), errors="coerce")
    closed_mask = open_num == 0
    excluded_closed = int(closed_mask.sum())

    remaining = train_df.loc[~closed_mask]
    sales_num = pd.to_numeric(remaining.get("Sales"), errors="coerce")
    customers_num = pd.to_numeric(remaining.get("Customers"), errors="coerce")
    missing_mask = sales_num.isna() | customers_num.isna()
    excluded_missing = int(missing_mask.sum())

    valid = remaining.loc[~missing_mask].copy()
    ingested = len(valid)

    if ingested > 0:
        # NB: column names avoid a leading underscore -- pandas'
        # `itertuples()` (used below) renames those to positional `_0`,
        # `_1`, ... via `namedtuple(rename=True)`, which would silently
        # break attribute access on the loop variable.
        valid["ing_store"] = valid["Store"].astype(int)
        valid["ing_date"] = valid["Date"].dt.date
        valid["ing_sales"] = sales_num.loc[~missing_mask].astype(float)
        valid["ing_customers"] = customers_num.loc[~missing_mask].astype(int)

        dow_num = pd.to_numeric(valid.get("DayOfWeek"), errors="coerce")
        dow_fallback = valid["ing_date"].map(lambda d: d.isoweekday())
        needs_fallback = dow_num.isna() | (dow_num == 0)
        valid["ing_day_of_week"] = np.where(needs_fallback, dow_fallback, dow_num).astype(int)

        valid["ing_promo"] = pd.to_numeric(valid.get("Promo"), errors="coerce").fillna(0).astype(int)
        valid["ing_school_holiday"] = pd.to_numeric(valid.get("SchoolHoliday"), errors="coerce").fillna(0).astype(int)
        valid["ing_state_holiday"] = valid.get("StateHoliday", "0").astype(str)

        # Defensive: train rows referencing a store absent from store.csv.
        # Not one of the spec's documented exclusion reasons, so still
        # ingested under a stub Location rather than silently dropped.
        known_ids = {row[0] for row in session.query(Location.id).all()}
        unknown_stores = sorted(set(valid["ing_store"].tolist()) - known_ids)
        for store_id in unknown_stores:
            logger.warning(
                "Store %s present in train.csv but missing from store.csv; "
                "creating stub Location.",
                store_id,
            )
            session.add(Location(id=store_id, store_type="unknown", assortment="unknown", source="real"))
        if unknown_stores:
            session.flush()

        # Existing (location_id, date) -> id, for an upsert without a
        # per-row query. `keep="last"` matches the prior per-row loop's
        # semantics, where a later row for the same key overwrote an
        # earlier one within the same ingest call.
        existing_ids = {
            (loc_id, date_): pk
            for pk, loc_id, date_ in session.query(DailyRecord.id, DailyRecord.location_id, DailyRecord.date).all()
        }

        dedup = valid.drop_duplicates(subset=["ing_store", "ing_date"], keep="last")

        to_insert: list[dict] = []
        to_update: list[dict] = []
        for row in dedup.itertuples(index=False):
            store_id = int(row.ing_store)
            key = (store_id, row.ing_date)
            payload = {
                "location_id": store_id,
                "date": row.ing_date,
                "day_of_week": int(row.ing_day_of_week),
                "sales": float(row.ing_sales),
                "customers": int(row.ing_customers),
                "open": 1,
                "promo": int(row.ing_promo),
                "state_holiday": row.ing_state_holiday,
                "school_holiday": int(row.ing_school_holiday),
                "source": "real",
            }
            existing_id = existing_ids.get(key)
            if existing_id is not None:
                payload["id"] = existing_id
                to_update.append(payload)
            else:
                to_insert.append(payload)

        if to_insert:
            session.execute(insert(DailyRecord), to_insert)
        if to_update:
            session.execute(update(DailyRecord), to_update)

    session.commit()

    stats = IngestStats(
        total_rows=total_rows,
        ingested_rows=ingested,
        excluded_closed=excluded_closed,
        excluded_missing_critical=excluded_missing,
        locations_ingested=locations_created,
    )
    logger.info(
        "Ingest complete: total=%d ingested=%d excluded_closed=%d excluded_missing=%d locations=%d",
        stats.total_rows,
        stats.ingested_rows,
        stats.excluded_closed,
        stats.excluded_missing_critical,
        stats.locations_ingested,
    )
    return stats
