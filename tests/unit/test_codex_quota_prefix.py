"""Only a short, attributable prefix can affect the native HTTP headers."""

import json
import time

import pytest

from app.modules.proxy.api import _probe_stream_startup_error

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("middle", "terminal_id", "expected"),
    [
        (["in_progress", "output_item.added", "content_part.added", "output_text.delta"], "r", True),
        (["output_text.delta"] * 2, "r", False),
        (["in_progress"] * 7, "r", False),
        (["function_call_arguments.delta"], "r", False),
        (["in_progress"], "other", False),
        (["large"], "r", False),
    ],
)
async def test_quota_prefix_is_bounded_and_keeps_every_event(middle, terminal_id, expected):
    reset = int(time.time()) + 3600
    error = {"type": "usage_limit_reached", "code": "usage_limit_reached", "resets_at": reset}
    events = [{"type": "response.created", "response": {"id": "r"}}]
    for kind in middle:
        if kind == "large":
            events.append({"type": "response.in_progress", "padding": "x" * 16384})
        else:
            events.append({"type": "response." + kind})
    events.append({"type": "response.failed", "response": {"id": terminal_id, "error": error}})
    blocks = ["data: " + json.dumps(event) + "\n\n" for event in events]
    reads = []

    async def source():
        for block in blocks:
            reads.append(block)
            yield block

    headers = {}
    stream, refusal = await _probe_stream_startup_error(
        source(), codex_reset_headers=headers, handoff_task_sink=[], timeout_seconds=2
    )
    assert refusal is None
    assert headers.get("x-codex-primary-reset-at") == (str(reset) if expected else None)
    if not expected and terminal_id == "r":
        assert reads == blocks[:-1]
    assert [block async for block in stream] == blocks


@pytest.mark.parametrize(
    ("native", "heartbeat", "budget", "expected"),
    [(True, 10, 6, [2, 4]), (True, 5, 10, [2, 3]), (True, 0, 10, [2]), (False, 10, 10, [2])],
)
async def test_silent_probe_uses_one_read_until_budget_or_heartbeat(monkeypatch, native, heartbeat, budget, expected):
    from types import SimpleNamespace

    from app.core.clock import RealClock, RealScheduler
    from app.modules.proxy import api

    waits = []
    reads = set()

    async def wait(tasks, *, timeout):
        waits.append(timeout)
        reads.update(tasks)
        return set(), tasks

    async def source():
        yield "first"
        yield "second"

    scheduler = RealScheduler()
    monkeypatch.setattr(scheduler, "wait", wait)
    monkeypatch.setattr(
        api,
        "with_dashboard_overrides",
        lambda settings: SimpleNamespace(sse_keepalive_interval_seconds=heartbeat, proxy_request_budget_seconds=budget),
    )
    clock = RealClock()
    monkeypatch.setattr(clock, "monotonic", lambda: sum(waits))
    stream, error = await _probe_stream_startup_error(
        source(), timeout_seconds=2, codex_reset_headers={} if native else None, scheduler=scheduler, clock=clock
    )
    assert [block async for block in stream] == ["first", "second"]
    assert not error and waits == expected and len(reads) == 1


async def test_cancel_during_silent_probe_releases_original_read(monkeypatch):
    import asyncio

    from app.core.clock import RealScheduler

    entered, closed = asyncio.Event(), asyncio.Event()
    waits = []

    async def source():
        try:
            await asyncio.Event().wait()
            yield "unreachable"
        finally:
            closed.set()

    async def wait(tasks, *, timeout):
        waits.append(timeout)
        if len(waits) == 1:
            return set(), tasks
        entered.set()
        return await asyncio.wait(tasks)

    scheduler = RealScheduler()
    monkeypatch.setattr(scheduler, "wait", wait)
    probe = asyncio.create_task(
        _probe_stream_startup_error(source(), codex_reset_headers={}, timeout_seconds=0.01, scheduler=scheduler)
    )
    await asyncio.wait_for(entered.wait(), 3)
    probe.cancel()
    with pytest.raises(asyncio.CancelledError):
        await probe
    assert closed.is_set()
