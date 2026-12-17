"""Keep evidence from a spent account separate from routing and capacity."""

from __future__ import annotations

import pytest

from app.core.clients.proxy import ProxyResponseError
from app.core.errors import openai_error
from app.modules.proxy.load_balancer import AccountSelection
from app.modules.proxy.usage_refusal import UsageRefusal


@pytest.mark.parametrize("reset", [None, 0, 99, True, float("inf"), float("nan"), 10**50])
def test_unknown_or_implausible_reset_is_not_a_deadline(reset):
    assert UsageRefusal.from_upstream("usage_limit_reached", {"resets_at": reset}, now=100) == UsageRefusal(None)


def test_invalid_absolute_reset_uses_valid_relative_time_only_once():
    refusal = UsageRefusal.from_upstream("usage_limit_reached", {"resets_at": 99, "resets_in_seconds": 30}, now=100.5)
    assert refusal == UsageRefusal(131)
    assert refusal.earliest(UsageRefusal(None)) == refusal
    assert UsageRefusal(None).earliest(refusal) == refusal


@pytest.mark.parametrize("code", ["rate_limit_exceeded", "model_capacity", "invalid_request_error"])
def test_non_subscription_error_takes_precedence_over_prior_refusal(code):
    assert UsageRefusal.from_upstream(code, {"message": "The usage limit has been reached"}, now=100) is None
    selection = AccountSelection(None, "unrelated", code)
    exc = ProxyResponseError(429, openai_error(code, "unrelated"))
    assert UsageRefusal(130).after_selection(selection) is selection
    assert UsageRefusal(130).after_bridge_failure(exc, now=100) is exc
