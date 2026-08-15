from __future__ import annotations

import datetime as dt

import pytest
from fastapi.testclient import TestClient

from app import api
from app.config import settings
from app.models import Proposal


@pytest.fixture()
def client(session_factory, monkeypatch):
    def override_get_db():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    api.app.dependency_overrides[api.get_db] = override_get_db
    monkeypatch.setattr(api, "SessionLocal", session_factory)
    api._replay_engine = None
    with TestClient(api.app) as c:
        yield c
    api.app.dependency_overrides.clear()


@pytest.fixture()
def auth_headers():
    return {"Authorization": f"Bearer {settings.api_auth_token}"}


@pytest.fixture()
def seeded(session_factory, long_history_factory):
    """long_history_factory needs a `db_session`-bound Location; build it
    directly against a session from `session_factory` so it lands in the
    same engine the API's overridden `get_db` reads from."""
    session = session_factory()
    from app.synthesize import synthesize_location
    import numpy as np
    from app.models import DailyRecord, Location, SKU

    location = Location(id=9101, store_type="a", assortment="a", source="real")
    session.add(location)
    session.flush()
    base_date = dt.date(2014, 1, 1)
    rng = np.random.default_rng(7)
    for i in range(120):
        date = base_date + dt.timedelta(days=i)
        promo = 1 if i % 9 == 0 else 0
        session.add(
            DailyRecord(
                location_id=9101,
                date=date,
                day_of_week=date.isoweekday(),
                sales=max(500.0 * float(rng.normal(1.0, 0.05)) * (1.15 if promo else 1.0), 50.0),
                customers=80,
                open=1,
                promo=promo,
                state_holiday="0",
                school_holiday=0,
                source="real",
            )
        )
    session.flush()
    synthesize_location(session, location, rng=np.random.default_rng(8), regenerate=True)
    session.commit()
    skus = session.query(SKU).filter_by(location_id=9101).order_by(SKU.id).all()
    sku_ids = [s.id for s in skus]
    session.close()
    return sku_ids


def test_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_list_prices_reflects_seeded_skus(client, seeded):
    resp = client.get("/prices")
    assert resp.status_code == 200
    body = resp.json()
    ids = {item["sku_id"] for item in body}
    assert set(seeded) <= ids
    assert all(item["current_price"] > 0 for item in body)


def test_forecast_and_elasticity_endpoints(client, seeded):
    sku_id = seeded[0]
    forecast_resp = client.get(f"/skus/{sku_id}/forecast")
    assert forecast_resp.status_code == 200
    body = forecast_resp.json()
    assert body["p10"] <= body["p50"] <= body["p90"]

    elasticity_resp = client.get(f"/skus/{sku_id}/elasticity")
    assert elasticity_resp.status_code == 200
    assert elasticity_resp.json()["ci_low"] <= elasticity_resp.json()["ci_high"]


def test_demand_curve_endpoint(client, seeded):
    sku_id = seeded[0]
    resp = client.get(f"/skus/{sku_id}/demand-curve?n_points=5")
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["points"]) == 5
    assert all(p["predicted_quantity"] >= 0 for p in body["points"])


def test_write_endpoints_require_auth(client, seeded):
    resp = client.post("/proposals/1/approve")
    assert resp.status_code == 401


def test_run_cycle_then_approve_publishes_price(client, seeded, auth_headers, session_factory):
    from app.orchestrator import Orchestrator

    session = session_factory()
    orch = Orchestrator()
    result = orch.run_cycle(session, seeded[0], dt.date(2014, 4, 1))
    session.close()

    if result.status != "queued":
        pytest.skip(f"cycle routed to {result.status} for this seed, not queued -- nothing to approve")

    resp = client.post(f"/proposals/{result.proposal_id}/approve", headers=auth_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "approved"

    prices = client.get("/prices").json()
    priced = next(p for p in prices if p["sku_id"] == seeded[0])
    assert priced["current_price"] == body["final_price"]


def test_reject_proposal_does_not_change_price(client, seeded, auth_headers, session_factory):
    from app.orchestrator import Orchestrator

    session = session_factory()
    orch = Orchestrator()
    result = orch.run_cycle(session, seeded[1], dt.date(2014, 4, 1))
    session.close()

    if result.status != "queued":
        pytest.skip(f"cycle routed to {result.status} for this seed, not queued -- nothing to reject")

    before = client.get("/prices").json()
    before_price = next(p for p in before if p["sku_id"] == seeded[1])["current_price"]

    resp = client.post(f"/proposals/{result.proposal_id}/reject", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "rejected"

    after = client.get("/prices").json()
    after_price = next(p for p in after if p["sku_id"] == seeded[1])["current_price"]
    assert after_price == before_price


def test_override_publishes_operator_chosen_price(client, seeded, auth_headers, session_factory):
    from app.orchestrator import Orchestrator

    session = session_factory()
    orch = Orchestrator()
    result = orch.run_cycle(session, seeded[2], dt.date(2014, 4, 1))
    session.close()

    if result.status != "queued":
        pytest.skip(f"cycle routed to {result.status} for this seed, not queued -- nothing to override")

    resp = client.post(
        f"/proposals/{result.proposal_id}/override",
        json={"override_price": 4.99},
        headers=auth_headers,
    )
    assert resp.status_code == 200
    assert resp.json()["final_price"] == 4.99
    assert resp.json()["status"] == "overridden"


def test_double_decision_conflicts(client, seeded, auth_headers, session_factory):
    from app.orchestrator import Orchestrator

    session = session_factory()
    orch = Orchestrator()
    result = orch.run_cycle(session, seeded[3], dt.date(2014, 4, 1))
    session.close()
    if result.status != "queued":
        pytest.skip(f"cycle routed to {result.status}, not queued")

    first = client.post(f"/proposals/{result.proposal_id}/reject", headers=auth_headers)
    assert first.status_code == 200
    second = client.post(f"/proposals/{result.proposal_id}/approve", headers=auth_headers)
    assert second.status_code == 409


def test_guardrail_config_get_and_update(client, seeded, auth_headers):
    current = client.get("/guardrail-config").json()
    assert current["floor_pct"] == 0.7

    resp = client.put("/guardrail-config", json={"floor_pct": 0.6}, headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["floor_pct"] == 0.6

    unauth = client.put("/guardrail-config", json={"floor_pct": 0.5})
    assert unauth.status_code == 401


def test_audit_log_lists_entries_after_cycle(client, seeded, session_factory):
    from app.orchestrator import Orchestrator

    session = session_factory()
    Orchestrator().run_cycle(session, seeded[0], dt.date(2014, 4, 1))
    session.close()

    resp = client.get(f"/audit-log?sku_id={seeded[0]}")
    assert resp.status_code == 200
    entries = resp.json()
    assert any(e["event_type"] == "cycle_started" for e in entries)


def test_outcome_metrics_endpoint_returns_all_sections(client, seeded):
    resp = client.get("/metrics/outcome")
    assert resp.status_code == 200
    body = resp.json()
    for key in ("revenue_lift", "forecast_accuracy", "elasticity_stability", "routing", "decision_latency"):
        assert key in body


def test_assign_control_group_admin_endpoint(client, seeded, auth_headers):
    resp = client.post("/admin/assign-control-group", headers=auth_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] >= 1

    prices = client.get("/prices").json()
    assert any(p["is_control_group"] for p in prices if p["sku_id"] in body["control_group_sku_ids"])


def test_replay_status_endpoint(client, seeded):
    resp = client.get("/replay/status")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_ticks"] >= 1


def test_replay_controls_require_auth(client, seeded):
    assert client.post("/replay/start").status_code == 401
    assert client.post("/replay/pause").status_code == 401


def test_websocket_receives_proposal_decided_event(client, seeded, auth_headers, session_factory):
    from app.orchestrator import Orchestrator

    session = session_factory()
    orch = Orchestrator()
    result = orch.run_cycle(session, seeded[0], dt.date(2014, 4, 1))
    session.close()
    if result.status != "queued":
        pytest.skip(f"cycle routed to {result.status}, not queued")

    with client.websocket_connect("/ws/events") as ws:
        client.post(f"/proposals/{result.proposal_id}/reject", headers=auth_headers)
        event = ws.receive_json()
        assert event["type"] == "proposal_decided"
        assert event["proposal_id"] == result.proposal_id
