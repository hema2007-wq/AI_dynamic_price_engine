"""Centralized settings for the CDC backend.

DB_URL defaults to a local SQLite file for zero-setup local dev/testing;
it's env-configurable so swapping to Postgres for deployment (per
addendum.md's recommended stack) is a config change, not a rewrite.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

# backend/
BASE_DIR = Path(__file__).resolve().parent.parent


def _default_db_url() -> str:
    db_path = BASE_DIR / "data" / "app.db"
    return f"sqlite:///{db_path.as_posix()}"


@dataclass
class Settings:
    """Runtime settings, read from environment variables (with sane local defaults)."""

    db_url: str = field(default_factory=lambda: os.getenv("DB_URL", _default_db_url()))
    raw_data_dir: Path = field(
        default_factory=lambda: Path(os.getenv("RAW_DATA_DIR", str(BASE_DIR / "data" / "raw")))
    )
    # Seconds of wall-clock time per simulated day emitted by the Replay Engine (FR-3).
    replay_speed: float = field(default_factory=lambda: float(os.getenv("REPLAY_SPEED", "1.0")))

    @property
    def is_sqlite(self) -> bool:
        return self.db_url.startswith("sqlite")


settings = Settings()
