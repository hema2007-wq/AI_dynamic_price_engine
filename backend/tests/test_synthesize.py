from __future__ import annotations

import datetime as dt

import numpy as np
import pytest

from app.models import SKU, DailyRecord, Location, SKUDailyRecord
from app.synthesize import (
    RECONCILIATION_TOLERANCE,
    _check_reconciliation,
    _elasticity_response,
    generate_catalog,
    synthesize_all,
    synthesize_daily_records,
    synthesize_location,
)


def test_sku_catalog_size_in_range_and_tagged_synthetic(ingested_session):
    session = ingested_session
    synthesize_all(session, seed=1)

    for location in session.query(Location).all():
        skus = session.query(SKU).filter_by(location_id=location.id).all()
        assert 8 <= len(skus) <= 12
        for sku in skus:
            assert sku.source == "synthetic"


def test_quantity_split_sums_to_real_sales_within_tolerance(ingested_session):
    session = ingested_session
    synthesize_all(session, seed=2)

    for daily in session.query(DailyRecord).all():
        sku_days = (
            session.query(SKUDailyRecord)
            .join(SKU)
            .filter(SKU.location_id == daily.location_id, SKUDailyRecord.date == daily.date)
            .all()
        )
        assert sku_days, "every ingested daily record should have a synthesized SKU split"

        reconstructed_revenue = sum(r.quantity * r.price for r in sku_days)
        if daily.sales > 0:
            pct_diff = abs(reconstructed_revenue - daily.sales) / daily.sales
            assert pct_diff <= RECONCILIATION_TOLERANCE
        for r in sku_days:
            assert r.source == "synthetic"


def test_every_field_carries_source_flag(ingested_session):
    session = ingested_session
    synthesize_all(session, seed=3)

    assert all(loc.source == "real" for loc in session.query(Location).all())
    assert all(rec.source == "real" for rec in session.query(DailyRecord).all())
    assert all(sku.source == "synthetic" for sku in session.query(SKU).all())
    assert all(r.source == "synthetic" for r in session.query(SKUDailyRecord).all())


def test_price_variation_independent_of_demand_noise_by_construction(ingested_session):
    """Not a statistical proof (fixture is tiny), but confirms the two noise
    terms are separately drawn and stored -- not collapsed into one factor,
    and not degenerate (constant) across SKU-days."""
    session = ingested_session
    synthesize_all(session, seed=4)

    records = session.query(SKUDailyRecord).all()
    price_vars = np.array([r.price_variation_pct for r in records])
    demand_noises = np.array([r.demand_noise for r in records])

    assert price_vars.std() > 0
    assert demand_noises.std() > 0
    # The two series should not be (anywhere near) perfectly correlated,
    # which would indicate they were derived from a shared draw.
    corr = np.corrcoef(price_vars, demand_noises)[0, 1]
    assert abs(corr) < 0.5


def test_regenerate_true_replaces_prior_catalog(ingested_session):
    session = ingested_session
    location = session.query(Location).first()

    stats_1 = synthesize_location(session, location, rng=np.random.default_rng(5))
    first_sku_codes = {
        s.sku_code for s in session.query(SKU).filter_by(location_id=location.id).all()
    }

    stats_2 = synthesize_location(session, location, rng=np.random.default_rng(6))
    second_skus = session.query(SKU).filter_by(location_id=location.id).all()

    assert 8 <= stats_1.sku_count <= 12
    assert 8 <= stats_2.sku_count <= 12
    # regenerate=True (the default) replaces the catalog rather than accumulating:
    # the row count reflects only the second generation, not first+second stacked,
    # and orphaned SKUDailyRecord children from the first catalog are gone too
    # (cascade delete), not just superseded.
    assert len(second_skus) == stats_2.sku_count
    assert session.query(SKU).filter_by(location_id=location.id).count() == stats_2.sku_count
    total_sku_days = (
        session.query(SKUDailyRecord)
        .join(SKU)
        .filter(SKU.location_id == location.id)
        .count()
    )
    assert total_sku_days == stats_2.sku_count * stats_2.daily_records_synthesized
    # Sanity that a regeneration actually happened (codes are freshly numbered
    # 1..N each time, so this doesn't prove much on its own -- the count
    # assertions above are the real regression guard against accumulation).
    assert first_sku_codes  # first generation did produce a catalog


def test_reconciliation_check_raises_when_split_diverges_beyond_tolerance():
    """Directly exercise the tolerance guard with a deliberately bad split
    (quantities computed against the wrong price) to prove the 'raise if
    split diverges beyond tolerance' error-handling path actually fires."""
    quantities = np.array([10.0, 10.0])
    prices = np.array([1.0, 1.0])  # reconstructed revenue = 20
    sales = 100.0  # real Sales far off from reconstructed revenue -> should raise

    with pytest.raises(ValueError, match="exceeding the"):
        _check_reconciliation(quantities, prices, sales, location_id=999, date="2015-07-31")


def test_reconciliation_check_passes_within_tolerance():
    quantities = np.array([10.0, 10.0])
    prices = np.array([1.0, 1.0])  # reconstructed revenue = 20
    sales = 20.3  # ~1.5% diff, within +/-2%

    pct_diff = _check_reconciliation(quantities, prices, sales, location_id=999, date="2015-07-31")
    assert pct_diff <= RECONCILIATION_TOLERANCE


def test_zero_sales_day_does_not_raise_and_yields_zero_quantities(ingested_session):
    # Sanity: sales<=0 short-circuits the tolerance check rather than dividing by zero.
    pct_diff = _check_reconciliation(
        np.array([0.0, 0.0]), np.array([1.5, 2.0]), sales=0.0, location_id=1, date="2015-08-01"
    )
    assert pct_diff == 0.0


def test_every_sku_gets_a_hidden_true_elasticity(ingested_session):
    session = ingested_session
    synthesize_all(session, seed=8)

    skus = session.query(SKU).all()
    assert skus
    for sku in skus:
        # Every category range in CATEGORY_PROFILES is negative (higher
        # price -> lower quantity); no SKU should ever get a non-negative
        # "elasticity".
        assert sku.true_elasticity < 0


def test_elasticity_response_formula_direction_and_magnitude():
    """Deterministic unit test of the core generation mechanism, isolated
    from demand_noise / day-level reconciliation / everything stochastic.

    This is the test that would have caught the original bug: the old
    quantity = revenue_share / price identity is mathematically equivalent
    to `_elasticity_response(ratio, elasticity=-1.0)` for *every* SKU,
    regardless of its assigned category elasticity. A response function
    that actually uses `elasticity` must (a) move in the correct direction
    for a negative elasticity, and (b) NOT collapse to the price_ratio**-1
    identity when elasticity != -1.
    """
    ratio = np.array([0.75, 1.0, 1.5])

    # Direction: for any negative elasticity, price below base -> response
    # above 1 (more quantity); price above base -> response below 1 (less).
    for elasticity_value in (-0.3, -0.9, -1.5, -2.0):
        elasticity = np.full_like(ratio, elasticity_value)
        response = _elasticity_response(ratio, elasticity)
        assert response[0] > response[1] > response[2]
        assert response[1] == pytest.approx(1.0)  # no price change -> no response

    # Magnitude: elasticity=-1.5 must NOT match the old identity's implicit
    # elasticity of exactly -1 (price_ratio ** -1 == 1/price_ratio).
    elasticity = np.full_like(ratio, -1.5)
    response = _elasticity_response(ratio, elasticity)
    identity_response = 1.0 / ratio  # what the old buggy formula effectively produced
    assert not np.allclose(response, identity_response)

    # And elasticity=-1 (a category that happens to land near unit
    # elasticity) SHOULD match the identity -- confirming -1 isn't
    # special-cased away, it's just one point on a real spectrum.
    elasticity_unit = np.full_like(ratio, -1.0)
    assert np.allclose(_elasticity_response(ratio, elasticity_unit), identity_response)


def test_quantity_responds_to_price_in_direction_and_scale_of_true_elasticity():
    """Integration-level version of the same check: run the real stochastic
    day loop over many days for one Location, holding real daily Sales
    roughly constant so the day-level reconciliation scalar `k` stays close
    to 1 across days -- isolating the elasticity response mechanism from
    its surrounding noise.

    A raw log(qty)~log(price) correlation is too noisy to assert on
    directly for an inelastic SKU (weak price response is *swamped* by
    demand_noise's own variance -- that's what "inelastic" means), so this
    controls for demand_noise via a small multiple regression
    (log(qty) ~ log(price) + log(demand_noise), both stored per record),
    which isolates the price effect. For the most- and least-elastic SKU
    in the generated catalog, confirms:
      1. both controlled price coefficients are negative (direction), and
      2. they differ meaningfully in magnitude (this is what the old bug
         broke -- quantity = revenue_share/price would have forced every
         SKU's coefficient to ~-1 regardless of true_elasticity).
    """
    from sqlalchemy.orm import sessionmaker

    from app.db import Base, make_engine

    engine = make_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, future=True)
    session = Session()

    location = Location(id=101, store_type="a", assortment="a", source="real")
    session.add(location)
    session.flush()

    base_date = dt.date(2015, 1, 1)
    n_days = 60
    for i in range(n_days):
        session.add(
            DailyRecord(
                location_id=location.id,
                date=base_date + dt.timedelta(days=i),
                day_of_week=(i % 7) + 1,
                sales=5000.0,  # held roughly constant -> k stays close to 1
                customers=500,
                open=1,
                promo=0,
                state_holiday="0",
                school_holiday=0,
                source="real",
            )
        )
    session.flush()

    rng = np.random.default_rng(123)
    skus = generate_catalog(location, rng)
    session.add_all(skus)
    session.flush()

    synthesize_daily_records(session, location, skus, rng)
    session.commit()

    def controlled_price_coefficient(sku) -> float:
        records = (
            session.query(SKUDailyRecord)
            .filter_by(sku_id=sku.id)
            .order_by(SKUDailyRecord.date)
            .all()
        )
        prices = np.array([r.price for r in records])
        quantities = np.maximum(np.array([r.quantity for r in records]), 1e-9)
        demand_noises = np.array([r.demand_noise for r in records])

        log_price = np.log(prices)
        log_qty = np.log(quantities)
        log_demand_noise = np.log(demand_noises)

        design = np.column_stack([np.ones_like(log_price), log_price, log_demand_noise])
        coefficients, *_ = np.linalg.lstsq(design, log_qty, rcond=None)
        return float(coefficients[1])  # price coefficient

    most_elastic = min(skus, key=lambda s: s.true_elasticity)
    most_inelastic = max(skus, key=lambda s: s.true_elasticity)
    assert most_elastic.true_elasticity < most_inelastic.true_elasticity - 0.3, (
        "fixture/seed should produce a clear elasticity spread to make this test meaningful"
    )

    coef_elastic = controlled_price_coefficient(most_elastic)
    coef_inelastic = controlled_price_coefficient(most_inelastic)

    # Direction: quantity moves opposite to price for both, once demand
    # noise is controlled for.
    assert coef_elastic < 0
    assert coef_inelastic < 0

    # Magnitude actually varies by SKU and tracks the assigned
    # true_elasticity ordering -- this is precisely what the old
    # quantity=revenue_share/price identity could never produce, since it
    # forced every SKU's implied elasticity to exactly -1.
    assert coef_elastic < coef_inelastic
    assert abs(coef_elastic - coef_inelastic) > 0.2

    session.close()
    engine.dispose()
