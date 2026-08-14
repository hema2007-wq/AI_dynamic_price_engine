"""Manual pipeline runner: ingest the real Rossmann CSVs then synthesize.

Usage (from `backend/`):
    python -m app

Expects backend/data/raw/train.csv and backend/data/raw/store.csv to exist
(user-downloaded from Kaggle; not committed -- see .gitignore). Prints
ingest + synthesis stats so row counts can be sanity-checked against the
expected range (store-days x SKU-catalog size), per the spec's manual
verification step.
"""

from __future__ import annotations

import logging
import sys

from .config import settings
from .db import get_session, init_db
from .ingest import ingest
from .synthesize import synthesize_all

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def main() -> None:
    train_csv = settings.raw_data_dir / "train.csv"
    store_csv = settings.raw_data_dir / "store.csv"

    if not train_csv.exists() or not store_csv.exists():
        print(
            f"Missing raw CSVs. Expected:\n  {train_csv}\n  {store_csv}\n"
            "Download the Rossmann Store Sales dataset from Kaggle and place "
            "train.csv/store.csv there.",
            file=sys.stderr,
        )
        raise SystemExit(1)

    init_db()
    session = get_session()
    try:
        ingest_stats = ingest(train_csv, store_csv, session)
        print(f"Ingest: {ingest_stats}")

        synth_stats = synthesize_all(session, seed=42)
        total_skus = sum(s.sku_count for s in synth_stats)
        total_sku_days = sum(s.daily_records_synthesized * s.sku_count for s in synth_stats)
        print(f"Synthesis: {len(synth_stats)} locations, {total_skus} total SKUs, "
              f"{total_sku_days} SKU-day records")
    finally:
        session.close()


if __name__ == "__main__":
    main()
