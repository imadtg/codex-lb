"""Run the lifecycle regressions in ordinary pytest as well as the offline benchmark."""

import pytest

from scripts.continuity_benchmark import sessions
from tests.integration.continuity_sessions import run_session
from tests.integration.test_http_responses_bridge import (
    _cleanup_http_bridge_sessions,  # noqa: F401
    _client_reporting_committed_stream_failures,
)

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("case,plan", sessions().items())
async def test_session_transition(app_instance, monkeypatch, case, plan):
    async with _client_reporting_committed_stream_failures(app_instance) as client:
        row = await run_session(client, app_instance, monkeypatch, plan)
    assert row["result"] == "passed", (case, row)
