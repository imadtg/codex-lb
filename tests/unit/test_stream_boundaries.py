"""Move transport failures across the same provider trace, including inside the startup read."""

import asyncio

import pytest

from app.core.utils.sse import format_sse_event
from app.modules.proxy import api
from scripts.stress_streams import NOW, Clock

pytestmark = pytest.mark.unit
CREATED = {"type": "response.created", "response": {"id": "r", "status": "in_progress"}}
TRACE = [
    CREATED,
    {"type": "response.in_progress", "response": {"id": "r", "status": "in_progress"}},
    {"type": "response.output_item.added", "output_index": 0},
    {"type": "response.content_part.added", "output_index": 0, "content_index": 0},
    {"type": "response.output_text.delta", "delta": "one", "output_index": 0},
    {"type": "response.output_text.delta", "delta": "two", "output_index": 0},
    {"type": "response.completed", "response": {"id": "r", "status": "completed"}},
]


async def consume(source, headers, pending, received):
    stream, error = await api._probe_stream_startup_error(
        source, codex_reset_headers=headers, handoff_task_sink=pending, clock=Clock()
    )
    if not error:
        async for block in stream:
            received.append(block)
    return error


@pytest.mark.parametrize("failure", ["eof", "reset", "cancel"])
async def test_provider_cuts(failure):
    blocks = list(map(format_sse_event, TRACE))
    for cut in range(len(blocks) + 1):
        entered, closed = asyncio.Event(), asyncio.Event()
        pending, received, readers = [], [], []

        async def frames():
            try:
                for block in blocks[:cut]:
                    yield block
                readers.append(asyncio.current_task())
                entered.set()
                if failure == "cancel":
                    await asyncio.Event().wait()
                if failure == "reset":
                    raise ConnectionResetError
            finally:
                closed.set()

        owner = asyncio.create_task(consume(frames(), {}, pending, received))
        try:
            async with asyncio.timeout(3):
                if failure == "cancel":
                    await entered.wait()
                    owner.cancel()
                    with pytest.raises(asyncio.CancelledError):
                        await owner
                elif failure == "reset":
                    with pytest.raises(ConnectionResetError):
                        await owner
                else:
                    assert await owner is None
                assert closed.is_set(), (failure, cut, "orphaned provider read")
                assert all(t.done() for t in pending)
                # Cancellation while headers are buffered can discard the buffer.
                expected = [] if failure == "cancel" and cut < 6 else blocks[:cut]
                assert received == expected, (failure, cut, "changed prefix")
        finally:
            for task in {owner, *readers, *pending}:
                if not task.done():
                    task.cancel()
            await asyncio.gather(owner, *readers, *pending, return_exceptions=True)


@pytest.mark.parametrize("kind", ["usage_limit_reached", "rate_limit_exceeded"])
@pytest.mark.parametrize("identity", ["r", "other"])
@pytest.mark.parametrize("measured", [True, False])
@pytest.mark.parametrize("cut", range(len(TRACE)))
async def test_refusal_position(kind, cut, identity, measured):
    detail = {"code": kind, "type": kind, "message": "unavailable"}
    if measured:
        detail["resets_at"] = NOW + 300
    end = {"type": "response.failed", "response": {"id": identity, "error": detail}}
    blocks = list(map(format_sse_event, [*TRACE[:cut], end]))
    headers = {"x-codex-secondary-reset-at": "old", "x-request-id": "unchanged"}
    before = headers.copy()
    received, pending = [], []

    async def frames():
        for block in blocks:
            yield block

    error = await consume(frames(), headers, pending, received)
    quota = kind == "usage_limit_reached"
    assert bool(error) == (cut == 0 and quota), (cut, kind)
    assert received == ([] if error else blocks)
    if 0 < cut <= 5 and identity == "r" and measured and quota:
        assert headers == {
            "x-request-id": "unchanged",
            "x-codex-primary-used-percent": "100",
            "x-codex-primary-reset-at": str(NOW + 300),
        }, cut
    else:
        assert headers == before, (cut, identity, kind)


@pytest.mark.parametrize("phase", ["silent", "created", "visible"])
@pytest.mark.parametrize("delay", [0.05, 0.2, 0.6, 1.2])
async def test_delayed_refusal(monkeypatch, phase, delay):
    from types import SimpleNamespace

    from tests.simulation.virtual_time import VirtualClock, VirtualScheduler

    settings = SimpleNamespace(sse_keepalive_interval_seconds=1, proxy_request_budget_seconds=60)
    monkeypatch.setattr(api, "with_dashboard_overrides", lambda _: settings)
    scheduler = VirtualScheduler(VirtualClock(epoch_value=NOW))
    prefix = TRACE[: {"silent": 0, "created": 1, "visible": 5}[phase]]
    detail = {"code": "usage_limit_reached", "message": "spent", "resets_at": NOW + 300}
    end = {"type": "response.failed", "response": {"id": "r", "error": detail}}
    headers, pending = {}, []

    async def provider():
        for event in prefix:
            yield format_sse_event(event)
        await scheduler.sleep(delay)
        yield format_sse_event(end)

    probe = asyncio.create_task(
        api._probe_stream_startup_error(
            provider(),
            codex_reset_headers=headers,
            handoff_task_sink=pending,
            clock=scheduler.clock,
            scheduler=scheduler,
            timeout_seconds=0.5,
        )
    )
    try:
        # The heartbeat, creation and first visible output have different budgets.
        limit = {"silent": 1.0, "created": 0.4, "visible": 0.1}[phase]
        await scheduler.advance(min(limit, delay) + 0.001)
        assert probe.done(), "blocked past the delivery budget"
        stream, error = await probe
        assert bool(pending) == (delay > limit)
        assert bool(error) == (not prefix and delay < limit)
        assert headers.get("x-codex-primary-reset-at") == (str(NOW + 300) if prefix and delay < limit else None)
        await scheduler.advance(2)
        received = [block async for block in stream]
        assert received == ([] if error else list(map(format_sse_event, [*prefix, end])))
        assert not scheduler.pending_timers and not scheduler.owned_tasks
    finally:
        tasks = {probe, *scheduler.owned_tasks, *pending}
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
