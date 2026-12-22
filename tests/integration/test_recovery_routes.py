"""Exercise the same provider trace through the HTTP and WebSocket entry points."""

import json
import time
from itertools import product
from typing import Any
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.core.clients.proxy import ProxyResponseError
from app.core.errors import openai_error
from app.modules.proxy import api, service
from scripts.replay_quota import MARKER, inspect_lines
from tests.integration.test_downstream_continuity import HEADERS, NATIVE, _completed, exercise_quota_followup
from tests.integration.test_http_responses_bridge import (
    _cleanup_http_bridge_sessions,  # noqa: F401
    _import_account,
    _install_bridge_settings,
    _promotion_history,
)
from tests.integration.test_proxy_transient_retry import _sse_event, _success_sse_event
from tests.integration.test_proxy_websocket_responses import (
    _completed_first_turn_upstream_batch,
    _receive_until_terminal,
    _seed_subagent_ws_accounts,
    _SequencedUpstreamWebSocket,
    _ws_event,
)

pytestmark = pytest.mark.integration
ROUTES = (NATIVE, "/v1/responses")


# Vary where the first usable member appears and which exhausted member
# recovers first. Include longer walks than the ordinary retry budget.
def capacity_walks():
    for size in range(1, 5):
        for index in range(size):
            yield tuple(1 if i == index else i + 2 for i in range(size))
        for index in range(1, size):
            yield tuple(0 if i == index else size - i for i in range(size))


WALKS = tuple(capacity_walks())
MODEL = "gpt-5.4"


def refusal(now, delay):
    return openai_error("usage_limit_reached", "Usage limit reached", resets_at=now + delay * 3600)


@pytest.fixture
def evidence(caplog):
    caplog.set_level("INFO", logger="app.modules.proxy.continuity")

    def check(surface, trace):
        records = [r.getMessage() for r in caplog.records if r.getMessage().startswith(MARKER)]
        assert len(records) == 1
        payload = json.loads(records[0].removeprefix(MARKER))
        assert payload["surface"] == surface
        result = inspect_lines(records)
        assert result["counts"] == {"handoff_completed" if 0 in trace else "matched": 1}, payload
        if 0 not in trace:
            payload["terminal"][1] += 1
            assert inspect_lines([MARKER + json.dumps(payload)])["counts"] == {"wrong_deadline": 1}

    return check


def check_walk(trace, seen, now, error):
    count = trace.index(0) + 1 if 0 in trace else len(trace)
    assert len(seen) == len(set(seen)) == count, (trace, seen)
    if 0 in trace:
        assert error is None
    else:
        assert error and error["code"] == "usage_limit_reached"
        assert error["resets_at"] == now + min(trace) * 3600


@pytest.mark.parametrize("route,trace", tuple(product(ROUTES, WALKS)))
async def test_http_capacity(async_client, monkeypatch, route, trace, evidence):
    _install_bridge_settings(monkeypatch, enabled=False)
    # Keep these cases before header commitment even on a busy test host.
    # The lifecycle suite separately schedules committed failures.
    monkeypatch.setattr(api, "_HTTP_BRIDGE_STARTUP_ERROR_PROBE_SECONDS", 15.0)
    monkeypatch.setattr(api, "_STREAM_STARTUP_ERROR_PROBE_SECONDS", 15.0)
    for i in range(len(trace)):
        await _import_account(async_client, f"member{i}", f"member{i}@example.com")
    now = int(time.time())
    seen, sent = [], []
    history = _promotion_history()
    if len(trace) <= 2:
        history.insert(1, {"type": "compaction", "encrypted_content": "summary"})
    else:
        history.insert(
            1, {"type": "web_search_call", "status": "completed", "action": {"type": "search", "query": "q"}}
        )

    async def respond(payload, headers, access_token, account_id, **kwargs):
        delay = trace[len(seen)]
        seen.append(account_id)
        sent.append(payload.input)
        if not delay:
            yield _success_sse_event("resp_served")
        elif len(seen) % 2:
            raise ProxyResponseError(429, refusal(now, delay), failure_phase="status")
        else:
            yield _sse_event({"type": "response.failed", "response": refusal(now, delay)})

    monkeypatch.setattr(service, "core_stream_responses", respond)
    reply = await async_client.post(route, json=dict(model=MODEL, input=history, stream=True, instructions="Continue."))
    if 0 in trace:
        assert _completed(reply)["id"] == "resp_served"
    else:
        assert reply.status_code == 429
    check_walk(trace, seen, now, None if reply.status_code == 200 else reply.json()["error"])
    evidence("http", trace)
    expected = sent[0] if len(trace) <= 2 else [sent[0][0], *sent[0][2:]]
    assert all(items == expected for items in sent[1:])


@pytest.mark.parametrize("route,trace", tuple(product(ROUTES, WALKS)))
def test_socket_capacity(app_instance, monkeypatch, route, trace, evidence):
    now = int(time.time())
    seen = []

    async def connect(self, account, headers, **kwargs):
        delay = trace[len(seen)]
        seen.append(account.id)
        if delay:
            failure = refusal(now, delay)
            frame: dict[str, object] = {"type": "error", "status": 429, **failure}
            if len(seen) % 2 == 0:
                frame = {"type": "response.failed", "response": {"status": "failed", **failure}}
            batch = [_ws_event(frame)]
        else:
            batch = _completed_first_turn_upstream_batch("resp_served")
        return account, _SequencedUpstreamWebSocket([], deferred_message_batches=[batch])

    monkeypatch.setattr(api, "_websocket_firewall_denial_response", AsyncMock(return_value=None))
    monkeypatch.setattr(api, "validate_proxy_api_key_authorization", AsyncMock(return_value=None))
    monkeypatch.setattr(service.ProxyService, "_try_open_websocket_connect_attempt", connect)
    monkeypatch.setattr(service.ProxyService, "_handle_stream_error", AsyncMock())
    with TestClient(app_instance) as client:
        assert client.portal
        client.portal.call(_seed_subagent_ws_accounts, *(f"ws{i}" for i in range(len(trace))))
        with client.websocket_connect(route) as sock:
            sock.send_json(
                dict(
                    type="response.create",
                    model=MODEL,
                    input=_promotion_history(),
                    stream=True,
                    client_metadata={"turn_id": "turn", "root_turn_id": "root"},
                )
            )
            events, _ = _receive_until_terminal(sock)
    last = events[-1]
    assert (last["type"] == "response.completed") == (0 in trace)
    evidence("websocket", trace)
    check_walk(trace, seen, now, last.get("response", last).get("error"))


@pytest.mark.parametrize("width,proof", tuple(product((1, 401), ("unique", "other", "ambiguous", "pending"))))
async def test_branch_recovery(async_client, app_instance, monkeypatch, width, proof):
    """Replace a cold owner only when a single completed branch proves the resend."""
    from app.db.models import HttpBridgeSessionRecord
    from app.db.session import SessionLocal
    from app.dependencies import get_proxy_service_for_app
    from app.modules.proxy.durable_bridge_repository import durable_bridge_api_key_scope, durable_bridge_hash
    from app.modules.proxy.load_balancer import CONTINUITY_OWNER_UNAVAILABLE, AccountSelection
    from tests.integration.test_http_bridge_invalid_encrypted_content import _install
    from tests.integration.test_http_responses_bridge import (
        _ClosingBridgeUpstreamWebSocket,
        _FakeBridgeUpstreamWebSocket,
    )

    original = _ClosingBridgeUpstreamWebSocket("original")
    replacement = _FakeBridgeUpstreamWebSocket("replacement")
    owner, peer, _ = await _install(async_client, monkeypatch, [original, replacement], "recover")

    async def send(items):
        response = await async_client.post(
            NATIVE,
            headers={**HEADERS, "thread-id": "recover"},
            json=dict(model=MODEL, input=items, instructions="Continue.", stream=True),
        )
        assert await get_proxy_service_for_app(app_instance).drain_persistence_tasks(timeout_seconds=10)
        return response

    answer = _completed(await send([{"role": "user", "content": "initial"}]))
    prefix: list[Any] = [
        {
            "type": "message",
            "role": "user" if i % 2 == 0 else "assistant",
            "content": [{"type": "input_text" if i % 2 == 0 else "output_text", "text": str(i)}],
        }
        for i in range(width)
    ]
    async with SessionLocal() as db:
        for index in range(2 if proof == "ambiguous" else 1):
            key = f"fork-{index}"
            calls = {"id": "custom_tool_call"} if proof == "pending" else {}
            db.add(
                HttpBridgeSessionRecord(
                    session_key_kind="internal_model_parallel",
                    session_key_value=key,
                    session_key_hash=durable_bridge_hash(key),
                    account_id=owner.id,
                    api_key_scope=durable_bridge_api_key_scope("foreign" if proof == "other" else None),
                    latest_response_id="prior",
                    latest_input_item_count=width,
                    latest_input_full_fingerprint=service._fingerprint_input_items(prefix),
                    latest_pending_tool_calls_json=json.dumps(dict(response_id="prior", calls=calls)),
                )
            )
        await db.commit()

    async def choose(self, deadline, **kwargs):
        if kwargs.get("preferred_account_id") == owner.id:
            return AccountSelection(None, "owner unavailable", CONTINUITY_OWNER_UNAVAILABLE)
        return AccountSelection(peer, None)

    monkeypatch.setattr(service.ProxyService, "_select_account_with_budget", choose)
    items = [
        *prefix,
        {"type": "reasoning", "encrypted_content": "opaque"},
        *answer["output"],
        {"role": "user", "content": "next"},
    ]
    result = await send(items)
    assert len(original.sent_text) == 1
    if proof == "unique":
        assert result.status_code == 200, result.text[:300]
        assert _completed(result)["id"] == "replacement_1"
        assert len(replacement.sent_text) == 1
        wire = json.loads(replacement.sent_text[0])
        assert "previous_response_id" not in wire and wire["input"] == items
    else:
        assert result.status_code in (502, 503) and not replacement.sent_text


@pytest.mark.parametrize("route,size", tuple(product(ROUTES, (3, 4))))
async def test_committed_exhaustion(app_instance, async_client, monkeypatch, route, size, evidence):
    """Force the same exhaustion after commitment. Only the stream can signal it."""
    from scripts.continuity_lab import decode
    from tests.integration.model_source_helpers import _AsgiStream

    _install_bridge_settings(monkeypatch, enabled=False)
    monkeypatch.setattr(api, "_HTTP_BRIDGE_STARTUP_ERROR_PROBE_SECONDS", 0.02)
    monkeypatch.setattr(api, "_STREAM_STARTUP_ERROR_PROBE_SECONDS", 0.02)
    for i in range(size):
        await _import_account(async_client, f"member{i}", f"member{i}@example.com")
    trace = tuple(1 if i == 1 else i + 2 for i in range(size))
    now = int(time.time())
    seen = []
    history = _promotion_history()
    history.insert(1, {"type": "web_search_call", "status": "completed", "action": {"type": "search", "query": "q"}})
    body = json.dumps(dict(model=MODEL, input=history, stream=True, instructions="Continue.")).encode()
    stream = _AsgiStream(app_instance, route, {}, body)

    async def respond(payload, headers, access_token, account_id, **kwargs):
        delay = trace[len(seen)]
        seen.append(account_id)
        if len(seen) == size:
            await stream.wait_for_response_start()
        if len(seen) % 2:
            raise ProxyResponseError(429, refusal(now, delay), failure_phase="status")
        yield _sse_event({"type": "response.failed", "response": refusal(now, delay)})

    monkeypatch.setattr(service, "core_stream_responses", respond)
    await stream.run()
    assert stream.status == 200
    _, frames = decode(stream.status, stream.received().decode())
    evidence("http", trace)
    assert frames[-1]["type"] == "response.failed"
    check_walk(trace, seen, now, frames[-1]["response"]["error"])


@pytest.mark.parametrize("route,trace", tuple(product(ROUTES, WALKS)))
async def test_bridge_capacity(async_client, app_instance, monkeypatch, route, trace, evidence):
    case = "healthy" if 0 in trace else "earlier_spare"
    await exercise_quota_followup(async_client, app_instance, monkeypatch, route, case, committed=False, walk=trace)
    evidence("bridge", trace)


@pytest.mark.parametrize("route,case", tuple(product(ROUTES, ("accepted", "local", "earlier_spare"))))
async def test_bridge_stop(async_client, app_instance, monkeypatch, route, case):
    await exercise_quota_followup(
        async_client, app_instance, monkeypatch, route, case, committed=case == "earlier_spare", walk=(3, 1, 2, 4)
    )
