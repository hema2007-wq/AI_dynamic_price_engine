from __future__ import annotations

import pytest

from app import explanation
from app.explanation import RationaleContext, generate_rationale


def _ctx(**overrides) -> RationaleContext:
    defaults = dict(
        sku_code="SKU-1",
        location_id=1,
        current_price=10.0,
        proposed_price=10.99,
        key_driver="demand forecast lift",
        elasticity_point=-1.5,
        confidence_width=0.3,
        guardrail_status="within bounds",
        route="approval_queue",
    )
    defaults.update(overrides)
    return RationaleContext(**defaults)


def test_no_api_key_uses_template_and_never_raises(monkeypatch):
    monkeypatch.setattr(explanation.settings, "openai_api_key", "")
    rationale = generate_rationale(_ctx())

    assert rationale.source == "template"
    assert rationale.degraded is True
    assert rationale.text.strip() != ""
    assert "SKU-1" in rationale.text


def test_llm_failure_degrades_to_template(monkeypatch):
    monkeypatch.setattr(explanation.settings, "openai_api_key", "sk-fake")

    def _boom(ctx):
        raise RuntimeError("network unreachable")

    monkeypatch.setattr(explanation, "_call_llm", _boom)
    rationale = generate_rationale(_ctx())

    assert rationale.source == "template"
    assert rationale.degraded is True
    assert "network unreachable" in (rationale.degraded_reason or "")
    assert rationale.text.strip() != ""


def test_llm_success_returns_llm_source(monkeypatch):
    monkeypatch.setattr(explanation.settings, "openai_api_key", "sk-fake")
    monkeypatch.setattr(explanation, "_call_llm", lambda ctx: "Price rises 9.9% on strong demand.")

    rationale = generate_rationale(_ctx())

    assert rationale.source == "llm"
    assert rationale.degraded is False
    assert rationale.text == "Price rises 9.9% on strong demand."


def test_rationale_never_blank_for_zero_price_change(monkeypatch):
    monkeypatch.setattr(explanation.settings, "openai_api_key", "")
    rationale = generate_rationale(_ctx(current_price=10.0, proposed_price=10.0))
    assert rationale.text.strip() != ""
