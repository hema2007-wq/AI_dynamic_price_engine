"""FR-22: held-out Control Group.

Designates a configurable fraction of each Location's SKU catalog as
Control Group -- permanently excluded from Proposals, Auto-apply, and
`publish_price` (enforced structurally in `orchestrator.py` and
`mcp_tools.py`, not just here). Assignment is per-Location and seeded so
every Location keeps at least one control SKU (never zero, even for an
8-SKU catalog at a low fraction) and re-running with the same seed is
reproducible for demo purposes.
"""

from __future__ import annotations

import numpy as np
from sqlalchemy.orm import Session

from .config import settings
from .models import SKU


def assign_control_group(session: Session, fraction: float | None = None, seed: int = 42) -> list[int]:
    """Reset and reassign Control Group membership across every SKU
    currently in the DB. Returns the list of SKU ids assigned to the
    Control Group."""
    fraction = settings.control_group_fraction if fraction is None else fraction
    if not 0.0 <= fraction < 1.0:
        raise ValueError(f"control group fraction must be in [0, 1), got {fraction}")

    skus = session.query(SKU).order_by(SKU.id).all()
    for sku in skus:
        sku.is_control_group = False

    by_location: dict[int, list[SKU]] = {}
    for sku in skus:
        by_location.setdefault(sku.location_id, []).append(sku)

    rng = np.random.default_rng(seed)
    assigned_ids: list[int] = []
    for loc_skus in by_location.values():
        if not loc_skus:
            continue
        n = max(1, round(len(loc_skus) * fraction))
        n = min(n, len(loc_skus))
        chosen = rng.choice(len(loc_skus), size=n, replace=False)
        for i in chosen:
            loc_skus[int(i)].is_control_group = True
            assigned_ids.append(loc_skus[int(i)].id)

    session.commit()
    return assigned_ids
