import json
import time
from uuid import uuid4

import pytest

from app.modules.proxy import turn_reset
from app.modules.proxy.api import _committed_usage_failure
from scripts.codex_turn_reset import enrich, lookup
from tests.simulation.virtual_time import VirtualClock

pytestmark = pytest.mark.unit


def test_superseded_turn_and_missing_evidence():
    clock = VirtualClock()
    client, thread, turn = (str(uuid4()) for _ in range(3))
    headers = {turn_reset.CLIENT_HEADER: client, turn_reset.THREAD_HEADER: thread, turn_reset.TURN_HEADER: turn}
    meta = dict(thread_id=thread, turn_id=turn)
    assert turn_reset.subscribe("key", "bad", meta) is None
    assert turn_reset.subscribe("key", client, {}) is None
    a = turn_reset.subscribe("key", client, meta, clock=clock)
    b = turn_reset.subscribe("key", client, meta, clock=clock)
    assert a and b
    reset = int(clock.time()) + 3600
    a.record(reset)
    b.record(reset - 7200)
    assert turn_reset.read("key", headers) is None
    for code, rid in [("rate_limit_exceeded", "a"), ("usage_limit_reached", "other")]:
        _committed_usage_failure(
            {"response": {"id": rid, "error": {"code": code, "resets_at": reset}}},
            codex_stream=True,
            response_id="a",
            clock=clock,
            reset_receipt=b,
        )
        assert turn_reset.read("key", headers) is None
    b.record(reset)
    assert turn_reset.read("key", headers) == reset
    clock.advance(60)
    assert turn_reset.read("key", headers) is None


def test_launcher_passthrough_and_read_failure(tmp_path):
    assert lookup("http://example.org", tmp_path, "bad", "bad", "bad") is None
    error = {"codexErrorInfo": "usageLimitExceeded", "message": "Quota exceeded."}

    def unavailable(*args):
        raise TimeoutError

    for method, params in [
        ("error", dict(error=error, willRetry=False, turnId="t", threadId="a")),
        ("turn/completed", dict(threadId="a", turn=dict(status="failed", id="t", error=error))),
    ]:
        line = json.dumps(dict(method=method, params=params)).encode() + b"\n"
        assert enrich(line, unavailable) == line
        assert enrich(line, lambda *_: None) == line
        changed = enrich(line, lambda *_: int(time.time()) + 3600)
        assert b"Try again at" in changed and changed.count(b"usageLimitExceeded") == 1
        assert enrich(changed, lambda *_: pytest.fail()) == changed
    for line in [
        b"junk",
        b'{"method":"other","params":{"code":"usageLimitExceeded"}}',
        b'{"method":"error","params":{"willRetry":true,"code":"usageLimitExceeded"}}',
    ]:
        assert enrich(line, lambda *_: pytest.fail()) == line


async def test_committed_subscription_classification_is_scoped():
    from scripts.stress_decisions import run

    result = await run("stream", 0, 0, 0)
    assert result["counts"]["streams"] == 1800
    assert not result["violations"], result["violations"]
