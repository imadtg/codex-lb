"""Explicitly collected by the offline runner in its disposable app snapshot."""

import json
from pathlib import Path

import pytest

from scripts.continuity_benchmark import TRANSITIONS, Meter, measure
from tests.integration.continuity_sessions import run_session
from tests.integration.test_continuity_lab import make_bridge
from tests.integration.test_http_responses_bridge import (
    _cleanup_http_bridge_sessions,  # noqa: F401
    _client_reporting_committed_stream_failures,
)

PLANS = json.loads(Path("plans.json").read_text())


@pytest.mark.integration
@pytest.mark.parametrize("case", PLANS.keys())
async def test_benchmark(app_instance, monkeypatch, case):
    provider = Meter()
    async with _client_reporting_committed_stream_failures(app_instance) as client:
        plan = tuple(PLANS[case])
        if plan[0] in TRANSITIONS:
            row = await run_session(client, app_instance, monkeypatch, plan)
        else:
            send = await make_bridge(client, app_instance, monkeypatch, provider)
            row = await measure(plan, provider, send)
    Path("results", case + ".json").write_text(json.dumps(row))
