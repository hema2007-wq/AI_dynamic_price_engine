from __future__ import annotations

from app.control_group import assign_control_group


def test_every_location_gets_at_least_one_control_sku(db_session, long_history_session):
    location, skus = long_history_session
    assigned = assign_control_group(db_session, fraction=0.2, seed=1)

    assert len(assigned) >= 1
    control_skus = [s for s in skus if s.is_control_group]
    db_session.refresh(skus[0])
    assert any(s.id in assigned for s in skus)


def test_fraction_roughly_respected(db_session, long_history_session):
    location, skus = long_history_session
    assign_control_group(db_session, fraction=0.5, seed=1)
    db_session.expire_all()
    control_count = sum(1 for s in skus if s.is_control_group)
    assert control_count >= len(skus) // 3  # loose bound given rounding per-location


def test_reassignment_resets_prior_membership(db_session, long_history_session):
    location, skus = long_history_session
    assign_control_group(db_session, fraction=0.9, seed=1)
    assign_control_group(db_session, fraction=0.0, seed=1)
    db_session.expire_all()
    # fraction=0.0 still guarantees >=1 per location via max(1, round(...)),
    # but it must not leave every SKU from the 0.9 pass still flagged.
    control_count = sum(1 for s in skus if s.is_control_group)
    assert control_count < len(skus)


def test_invalid_fraction_raises(db_session, long_history_session):
    import pytest

    with pytest.raises(ValueError):
        assign_control_group(db_session, fraction=1.5)
