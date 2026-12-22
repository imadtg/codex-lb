"""Identity, progress and failure at each side of a proxy boundary."""

import asyncio
import json
from itertools import product
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from app.core.clients.proxy import ProxyResponseError
from app.core.errors import openai_error
from app.modules.proxy import api, load_balancer
from app.modules.proxy import replay_safety as safety
from app.modules.proxy._service.http_bridge.streaming import _portable_history_operation_fingerprint
from app.modules.proxy.http_bridge_event_batcher import HttpBridgeOperationEventBatcher
from app.modules.proxy.usage_refusal import UsageRefusal
from scripts.codex_turn_reset import enrich
from scripts.stress_streams import observe
from tests.simulation.virtual_time import VirtualClock, VirtualScheduler
from tests.unit import test_proxy_load_balancer_refresh as pools

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("explicit,field", product((True, False), ("prompt_cache_key", "input", "instructions")))
def test_identity_partition(explicit, field):
    def key(value):
        return _portable_history_operation_fingerprint(
            request_text=json.dumps({"input": "a", "instructions": "a", "prompt_cache_key": "a", field: value}),
            api_key_scope="scope",
            client_scope="thread",
            preserve_prompt_cache_key=explicit,
        )

    first = key("a")
    assert key("a") == first
    assert (key("b") != first) == (explicit or field != "prompt_cache_key")


@pytest.mark.parametrize("field", ("previous_response_id", "conversation", "prompt"))
def test_anchor_control(field):
    for value in ("owner", "", None):
        body = {field: value, "input": "question"}
        assert safety.responses_payload_is_account_neutral_fresh_replay(body) == (not value)


@pytest.mark.parametrize("width,opaque", product((1, 2, 5), (True, False)))
def test_agent_receipt(width, opaque):
    user = {"role": "user", "content": "task"}
    call = {"type": "function_call", "call_id": "call", "name": "read", "arguments": "{}"}
    result = {"type": "function_call_output", "call_id": "call", "output": "receipt"}
    parts = [{"type": "input_text", "text": str(i)} for i in range(width)]
    if opaque:
        parts.append({"type": "encrypted_content", "encrypted_content": "opaque"})
    agent = {"type": "agent_message", "author": "worker", "recipient": "parent", "content": parts}
    items: list[Any] = [user, call, result, agent, user]
    identity = safety.durable_tool_call_identity(call)
    assert identity
    assert safety.project_codex_replay_input(
        {"input": items}, stored_count=1, pending_tool_calls={"call": identity}
    ) == (items if not opaque or width == 1 else None)


@pytest.mark.parametrize(
    "status,code", product((400, 429, 503), ("usage_limit_reached", "rate_limit_exceeded", "invalid_request_error"))
)
def test_refusal_precedence(status, code):
    error = ProxyResponseError(status, openai_error(code, "failed", resets_at=200))
    actual = UsageRefusal(150).after_bridge_failure(error, now=100)
    if status == 429 and code == "usage_limit_reached":
        assert actual.payload["error"]["resets_at"] == 150
    else:
        assert actual is error


@pytest.mark.parametrize("method,found", product(("error", "turn/completed"), (False, True)))
def test_receipt_delivery(method, found):
    error = {"codexErrorInfo": "usageLimitExceeded", "message": "spent"}
    params = (
        {"turnId": "turn", "willRetry": False, "error": error}
        if method == "error"
        else {"turn": {"id": "turn", "status": "failed", "error": error}}
    )
    raw = json.dumps({"method": method, "params": {**params, "threadId": "thread"}}).encode()
    result = enrich(raw, lambda thread, turn: 1900000000 if found else None)
    assert (b"Try again at" in result) == found
    assert (result == raw) != found


@pytest.mark.parametrize("phase,identity", product(("created", "visible"), ("same", "other", "missing")))
async def test_stream_identity(phase, identity):
    assert not await observe("codex", phase, "raised", identity, "coded", "absolute")


@pytest.mark.parametrize("native,heartbeat,budget", product((True, False), (0, 1, 4), (1, 3)))
async def test_idle_window(monkeypatch, native, heartbeat, budget):
    clock = VirtualClock()
    scheduler = VirtualScheduler(clock)
    settings = SimpleNamespace(sse_keepalive_interval_seconds=heartbeat, proxy_request_budget_seconds=budget)
    monkeypatch.setattr(api, "with_dashboard_overrides", lambda _: settings)
    delays = []

    async def held(tasks, *, timeout):
        delays.append(timeout)
        clock.advance(max(0, timeout))
        return set(), tasks

    async def frames():
        yield "frame"

    monkeypatch.setattr(scheduler, "wait", held)
    stream, error = await api._probe_stream_startup_error(
        frames(), timeout_seconds=2, scheduler=scheduler, clock=clock, codex_reset_headers={} if native else None
    )
    assert not error and [item async for item in stream] == ["frame"]
    extension = min(heartbeat, budget) - 2
    assert delays == ([2, extension] if native and extension > 0 else [2])


@pytest.mark.parametrize("tail,fail", product((False, True), (False, True)))
async def test_superseded_write(monkeypatch, tail, fail):
    backend = AsyncMock()
    batch = HttpBridgeOperationEventBatcher(backend, max_bytes=4096, batch_size=1, flush_interval_seconds=60)
    monkeypatch.setattr(batch, "_ensure_task", lambda: None)
    entered, release = asyncio.Event(), asyncio.Event()

    async def slow(**kwargs):
        entered.set()
        await release.wait()
        return not fail

    async def enqueue(epoch):
        await batch.enqueue(
            operation_id="op", session_id="s", owner_epoch=epoch, instance_id="i", event_text=str(epoch)
        )

    backend.append_operation_events.side_effect = slow
    await enqueue(1)
    writer = asyncio.create_task(batch._flush_one("op"))
    try:
        await asyncio.wait_for(entered.wait(), 3)
        batch._operation_attempts["op"] = 1
        await batch._clear_operation("op", attempt=1)
        if tail:
            await enqueue(2)
        release.set()
        await writer
        assert "op" not in batch._dropped_operations
        assert ("op" in batch._pending) == tail
    finally:
        release.set()
        await asyncio.gather(writer, return_exceptions=True)
        await batch.close()


@pytest.mark.parametrize(
    "ambiguous,reason",
    product(
        (True, False),
        ("additional_quota_exhausted", "additional_quota_data_unavailable", "continuity_owner_unavailable"),
    ),
)
async def test_admission_precedence(monkeypatch, ambiguous, reason):
    """A transient empty pool cannot settle a conversation ownership conflict."""
    selector = load_balancer.LoadBalancer(
        lambda: pools._repo_factory(
            pools.StubAccountsRepository([]),
            pools.StubUsageRepository(primary={}, secondary={}),
            pools.StubStickySessionsRepository(),
        )
    )
    empty = load_balancer._SelectionInputs(
        accounts=[],
        latest_primary={},
        latest_secondary={},
        latest_monthly={},
        error_code=reason,
        error_message="declined",
    )
    monkeypatch.setattr(selector, "_load_selection_inputs", AsyncMock(return_value=empty))
    result = await selector.select_account(require_unambiguous_account=ambiguous)
    assert result.account is None
    assert result.error_code == (
        "conversation_owner_unavailable" if ambiguous and reason.startswith("additional_") else reason
    )
