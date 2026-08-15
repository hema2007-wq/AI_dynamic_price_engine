from __future__ import annotations

import pytest

from app.context_agent import CONTEXT_FEATURE_COLUMNS
from app.demand_analytics import FEATURE_COLUMNS
from app.fairness import ALLOWED_FEATURE_FIELDS, DisallowedFeatureError, assert_allowed_fields


def test_demand_analytics_features_are_all_allowed():
    assert_allowed_fields(FEATURE_COLUMNS)


def test_context_agent_features_are_all_allowed():
    assert_allowed_fields(CONTEXT_FEATURE_COLUMNS)


def test_disallowed_field_raises():
    with pytest.raises(DisallowedFeatureError):
        assert_allowed_fields(["customer_id"])


def test_allow_list_has_no_customer_or_protected_field():
    banned_substrings = ("customer_id", "name", "email", "gender", "race", "age", "ethnicity")
    for field in ALLOWED_FEATURE_FIELDS:
        for banned in banned_substrings:
            assert banned not in field.lower(), f"{field!r} looks customer/protected-characteristic-derived"
