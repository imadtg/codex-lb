"""Public-route probes shared with the upstream comparison runner."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import pytest
from sqlalchemy import select, update

import app.core.clients.proxy as core_proxy
import app.modules.proxy.service as proxy
from app.core.clients.proxy import ProxyResponseError
from app.core.clients.proxy_websocket import UPSTREAM_WEBSOCKET_TRANSPORT_FAILURE_DETAIL
from app.core.errors import openai_error
from app.db.models import Account, AccountStatus, ApiKeyUsageReservation, HttpBridgeSessionRecord
from app.db.session import SessionLocal
from app.dependencies import get_proxy_service_for_app
from app.modules.proxy._service import support as proxy_support
from app.modules.proxy._service.http_bridge import quarantine
from app.modules.proxy.durable_bridge_repository import durable_bridge_api_key_scope, durable_bridge_hash
from app.modules.proxy.load_balancer import CONTINUITY_OWNER_UNAVAILABLE, AccountSelection
from tests.integration.test_http_bridge_invalid_encrypted_content import _install
from tests.integration.test_http_promotion_accounting import _key
from tests.integration.test_http_responses_bridge import (
    _cleanup_http_bridge_sessions,  # noqa: F401 -- autouse fixture
    _client_reporting_committed_stream_failures,
    _ClosingBridgeUpstreamWebSocket,
    _ClosingInterruptedCustomToolUpstreamWebSocket,
    _DeniesAnchoredTurnUpstreamWebSocket,
    _FakeBridgeUpstreamWebSocket,
    _FakeUpstreamMessage,
    _import_account,
    _install_bridge_settings,
    _install_proxy_settings,
    _InterruptedCustomToolUpstreamWebSocket,
    _make_app_settings,
    _make_dashboard_settings,
    _promotion_history,
)
from tests.integration.test_proxy_transient_retry import _extract_events, _sse_event, _success_sse_event

pytestmark = pytest.mark.integration
NATIVE = "/backend-api/codex/responses"
HEADERS = {"session_id": "downstream-check", "user-agent": "codex_exec/0.153.4"}


async def _post(client, items, **extra):
    body = {"model": "gpt-5.4", "instructions": "Answer briefly.", "stream": True, "input": items, **extra}
    return await client.post(NATIVE, headers=HEADERS, json=body)


def _completed(response):
    assert response.status_code == 200
    events = _extract_events(response.text.splitlines())
    assert events and events[-1]["type"] == "response.completed"
    return events[-1]["response"]


async def test_stale_after_handoff(async_client, app_instance, monkeypatch):
    """Only one account remains eligible. A missing injected ID is not a quota refusal."""
    _install_bridge_settings(monkeypatch, enabled=True)
    limited = await _import_account(async_client, "limited", "limited@example.com")
    await _import_account(async_client, "remaining", "remaining@example.com")
    async with SessionLocal() as session:
        await session.execute(
            update(Account)
            .where(Account.id == limited)
            .values(status=AccountStatus.RATE_LIMITED, reset_at=int(time.time()) + 3600)
        )
        await session.commit()
    key = await _key(async_client, "reattach")
    prior = _InterruptedCustomToolUpstreamWebSocket(emit_added=True)
    rejected = _DeniesAnchoredTurnUpstreamWebSocket("resp_rejected")
    replay = _FakeBridgeUpstreamWebSocket("resp_fresh")
    sockets = iter([prior, rejected, replay])

    async def fresh(self, target, **kwargs):
        return target

    async def connect(headers, token, account_id, **kwargs):
        assert account_id == "remaining"
        return next(sockets)

    monkeypatch.setattr(proxy.ProxyService, "_ensure_fresh_with_budget", fresh)
    monkeypatch.setattr(proxy, "connect_responses_websocket", connect)
    headers = {**HEADERS, "thread-id": "reattach", "authorization": "Bearer " + key["key"]}
    body = {"model": "gpt-5.4", "instructions": "Continue.", "stream": True}
    prefix = [{"role": "user", "content": "Start."}]
    initial = await async_client.post(NATIVE, headers=headers, json={**body, "input": prefix})
    first = _completed(initial)
    service = get_proxy_service_for_app(app_instance)
    assert await service.drain_persistence_tasks(timeout_seconds=10)
    async with service._http_bridge_lock:
        original = next(iter(service._http_bridge_sessions.values()))
    await service._close_http_bridge_session(original)
    headers["x-codex-turn-state"] = initial.headers["x-codex-turn-state"]
    history = [
        *prefix,
        {"type": "web_search_call", "status": "completed", "action": {"type": "search", "query": "docs"}},
        {
            "type": "custom_tool_call",
            "id": "ctc_shell",
            "status": "completed",
            "call_id": "call_custom_shell",
            "name": "shell",
            "input": "pwd",
        },
        {"type": "custom_tool_call_output", "call_id": "call_custom_shell", "output": "/workspace"},
    ]
    resumed = await async_client.post(NATIVE, headers=headers, json={**body, "input": history})
    assert await service.drain_persistence_tasks(timeout_seconds=10)
    assert len(rejected.sent_text) == 1, resumed.text[-480:]
    assert json.loads(rejected.sent_text[0])["previous_response_id"] == first["id"]
    assert len(replay.sent_text) == 1, resumed.text[-480:]
    assert _completed(resumed)["id"] == "resp_fresh_1"
    wire = json.loads(replay.sent_text[0])
    assert "previous_response_id" not in wire
    assert wire["input"] == [{k: v for k, v in item.items() if k != "id"} for item in history]
    async with SessionLocal() as session:
        reservations = (await session.execute(select(ApiKeyUsageReservation))).scalars().all()
        assert sum(r.status == "finalized" for r in reservations) == 2
        assert all(r.status in ("released", "finalized") for r in reservations)


@pytest.mark.parametrize("explicit", [False, True], ids=["injected", "client"])
async def test_dead_anchor(async_client, app_instance, monkeypatch, explicit):
    first = _DeniesAnchoredTurnUpstreamWebSocket("resp_old")
    fresh = _DeniesAnchoredTurnUpstreamWebSocket("resp_new")
    owner, _, accounts = await _install(async_client, monkeypatch, [first, fresh], "anchor")

    async def same_owner(self, deadline, **kwargs):
        return AccountSelection(account=owner, error_message=None, error_code=None)

    monkeypatch.setattr(proxy.ProxyService, "_select_account_with_budget", same_owner)
    service = get_proxy_service_for_app(app_instance)
    prefix = [
        {"role": "user", "content": "Start."},
        {"type": "custom_tool_call", "call_id": "one", "name": "lookup", "input": "item"},
        {"type": "custom_tool_call_output", "call_id": "one", "output": "result"},
    ]
    async with _client_reporting_committed_stream_failures(app_instance) as client:
        prior = _completed(await _post(client, prefix))
        assert await service.drain_persistence_tasks(timeout_seconds=5)
        history = [
            *prefix,
            {"type": "custom_tool_call", "call_id": "two", "name": "lookup", "input": "other"},
            {"type": "custom_tool_call_output", "call_id": "two", "output": "second result"},
            {"role": "user", "content": "Continue."},
        ]
        if explicit:
            async with service._http_bridge_lock:
                session = next(iter(service._http_bridge_sessions.values()))
            quarantine._quarantine_http_bridge_session(
                service, session, reason=quarantine._HTTP_BRIDGE_QUARANTINE_POISONED_ANCHOR_REASON
            )
            response = await _post(client, "delta", previous_response_id=prior["id"])
            assert all(
                json.loads(text).get("previous_response_id") == prior["id"]
                for text in first.sent_text[1:] + fresh.sent_text
            )
            assert response.status_code == 404
            assert response.json()["error"]["code"] == "bridge_previous_response_not_found"
            return
        response = await _post(client, history)
    assert len(first.sent_text) == 2
    assert json.loads(first.sent_text[1])["previous_response_id"] == prior["id"]
    assert _completed(response)["id"] == "resp_new_1"
    assert accounts == [owner.chatgpt_account_id] * 2
    assert len(fresh.sent_text) == 1
    replay = json.loads(fresh.sent_text[0])
    assert "previous_response_id" not in replay
    assert replay["input"] == history


async def test_retiring_bridge_reports_failure(async_client, app_instance, monkeypatch):
    sockets = [_FakeBridgeUpstreamWebSocket(), _FakeBridgeUpstreamWebSocket()]
    await _install(async_client, monkeypatch, sockets, "retiring")
    service = get_proxy_service_for_app(app_instance)
    submit = service._submit_http_bridge_request

    async def retire(session, **kwargs):
        session.upstream_control.reconnect_requested = True
        session.upstream_control.retire_after_drain = True
        session.closed = True
        async with service._http_bridge_lock:
            service._http_bridge_sessions.pop(session.key, None)
        return await submit(session, **kwargs)

    prefix = [{"role": "user", "content": "Start."}]
    async with _client_reporting_committed_stream_failures(app_instance) as client:
        _completed(await _post(client, prefix))
        monkeypatch.setattr(service, "_submit_http_bridge_request", retire)
        response = await _post(client, [*prefix, "steer"])
    assert sum(len(socket.sent_text) for socket in sockets) == 1
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "upstream_unavailable"


@pytest.mark.parametrize("path", [NATIVE, "/v1/responses"], ids=["native", "v1"])
@pytest.mark.parametrize(
    ("exhausted", "compacted", "sticky"),
    [(0, True, True), (1, True, True), (1, True, False), (1, False, False), (3, False, False)],
    ids=["no-quota-error", "sticky-summary", "summary", "plain", "fourth-account"],
)
async def test_oversized_history_on_quota(async_client, monkeypatch, path, exhausted, compacted, sticky):
    """Scale down the real size gate. Keep real account selection and HTTP routing."""
    _install_bridge_settings(monkeypatch, enabled=True)
    monkeypatch.setattr(core_proxy, "MAX_SSE_EVENT_BYTES", 3 * 1024**2)
    for index in range(exhausted + 1):
        await _import_account(async_client, f"large_{index}", f"large-{index}@example.com")
    history = _promotion_history("x" * (1024**2 + 1))
    if compacted:
        history.insert(1, {"type": "compaction", "encrypted_content": "oversize-summary"})
    attempts = []
    inputs = []

    async def raw(payload, headers, access_token, account_id, **kwargs):
        attempts.append(account_id)
        inputs.append(payload.input)
        if len(attempts) <= exhausted:
            raise ProxyResponseError(
                429, openai_error("usage_limit_reached", "Window exhausted"), failure_phase="status"
            )
        yield _success_sse_event("resp_large")

    async def unexpected_bridge(*args, **kwargs):
        pytest.fail("oversized request reached the bridge")

    monkeypatch.setattr(proxy, "core_stream_responses", raw)
    monkeypatch.setattr(proxy, "connect_responses_websocket", unexpected_bridge)
    body = {"model": "gpt-5.4", "instructions": "Continue.", "stream": True, "input": history}
    response = await async_client.post(path, headers=HEADERS if sticky else {}, json=body)
    assert attempts and len(set(attempts)) == len(attempts)
    if compacted:
        assert inputs[0][1] == history[1]
    assert all(items == inputs[0] for items in inputs)
    assert len(attempts) == exhausted + 1
    assert _completed(response)["id"] == "resp_large"


@pytest.mark.parametrize("path", [NATIVE, "/v1/responses"], ids=["native", "v1"])
@pytest.mark.parametrize("delivery", ["status", "sse"])
async def test_forced_http_compaction_quota_walk(async_client, monkeypatch, path, delivery):
    _install_bridge_settings(monkeypatch, enabled=False)
    for i in range(6):
        await _import_account(async_client, f"walk_{i}", f"walk-{i}@example.com")
    history = _promotion_history()
    history[1:1] = [
        {"type": "compaction", "encrypted_content": "retained-summary"},
        {"type": "reasoning", "encrypted_content": "retained-thought", "summary": []},
        {"type": "function_call", "call_id": "call", "name": "lookup", "arguments": "{}"},
        {"type": "function_call_output", "call_id": "call", "output": "saved"},
    ]
    seen = []

    async def raw(payload, headers, access_token, account_id, **kwargs):
        seen.append((account_id, payload.input))
        if len(seen) < 6:
            error = openai_error("quota_exceeded", "Quota exhausted")
            if delivery == "status":
                raise ProxyResponseError(429, error, failure_phase="status")
            yield _sse_event({"type": "response.failed", "response": error})
            return
        yield _success_sse_event("resp_walk")

    monkeypatch.setattr(proxy, "core_stream_responses", raw)
    body = {"model": "gpt-5.4", "instructions": "Continue.", "stream": True, "input": history}
    response = await async_client.post(path, headers=HEADERS, json=body)
    assert len(seen) == len({account for account, _ in seen}) == 6
    assert all(items == seen[0][1] for _, items in seen)
    assert seen[0][1][1:5] == history[1:5]
    assert _completed(response)["id"] == "resp_walk"


async def test_forced_http_completed_tool_quota_handoff(async_client, monkeypatch):
    _install_bridge_settings(monkeypatch, enabled=False)
    for i in range(2):
        await _import_account(async_client, f"handoff_{i}", f"handoff-{i}@example.com")
    history = [
        {"role": "user", "content": "read", "internal_chat_message_metadata_passthrough": {"turn_id": "t"}},
        {"type": "compaction", "id": "cmp_a", "encrypted_content": "preserve"},
        {"type": "reasoning", "encrypted_content": "opaque", "content": [], "summary": []},
        {"type": "function_call", "namespace": "local", "call_id": "c1", "name": "lookup", "arguments": "{}"},
        {"type": "function_call_output", "call_id": "c1", "output": "saved"},
    ]
    attempts = []

    async def raw(payload, headers, access_token, account_id, **kwargs):
        attempts.append((account_id, payload.input))
        if len(attempts) == 1:
            raise ProxyResponseError(429, openai_error("usage_limit_reached", "Quota"), failure_phase="status")
        yield _success_sse_event("resp_tool")

    monkeypatch.setattr(proxy, "core_stream_responses", raw)
    response = await _post(async_client, history)
    assert _completed(response)["id"] == "resp_tool"
    assert len(attempts) == 2 and attempts[0][0] != attempts[1][0]
    assert attempts[0][1] == attempts[1][1]
    assert attempts[1][1][-1]["output"] == "saved"


@pytest.mark.parametrize(
    "case",
    [
        "delta",
        "orphan",
        "accepted",
        "disabled",
        "unknown",
        "ambiguous",
        "burst",
        "top-id",
        "nested-id",
        "unfinished",
        "late-compaction",
    ],
)
async def test_compacted_history_replay_guards(async_client, monkeypatch, case):
    _install_bridge_settings(monkeypatch, enabled=False)
    for i in range(2):
        await _import_account(async_client, f"guard_{i}", f"guard-{i}@example.com")
    history = _promotion_history()
    history.insert(1, {"type": "compaction", "encrypted_content": "opaque"})
    if case == "delta":
        history = [history[1], history[-1]]
    elif case == "orphan":
        history.insert(-1, {"type": "function_call_output", "call_id": "orphan", "output": "saved"})
    elif case == "unknown":
        history.insert(-1, {"type": "unrecognized_resource", "resource": "bound"})
    elif case == "unfinished":
        history.insert(-1, {"role": "assistant", "phase": "commentary", "content": "Working."})
    elif case == "late-compaction":
        history.insert(-1, history.pop(1))
    elif case == "disabled":
        monkeypatch.setattr(proxy.get_settings(), "deterministic_failover_enabled", False)
    attempts = []

    async def raw(payload, headers, access_token, account_id, **kwargs):
        attempts.append(account_id)
        if case in ("top-id", "nested-id"):
            frame = {"type": "response.failed", "response": {**openai_error("usage_limit_reached", "Spent")}}
            if case == "top-id":
                frame["response_id"] = "resp_accepted"
            else:
                frame["response"]["id"] = "resp_accepted"
            yield _sse_event(frame)
            return
        if case == "accepted":
            yield _sse_event({"type": "response.created", "response": {"id": "resp_accepted"}})
            yield _sse_event({"type": "response.failed", "response": openai_error("usage_limit_reached", "Spent")})
            return
        code = "rate_limit_exceeded" if case == "burst" else "usage_limit_reached"
        raise ProxyResponseError(
            429, openai_error(code, "Rejected"), failure_phase="read" if case == "ambiguous" else "status"
        )

    monkeypatch.setattr(proxy, "core_stream_responses", raw)
    response = await _post(async_client, history)
    assert attempts and len(set(attempts)) == 1
    assert "response.completed" not in response.text


@pytest.mark.parametrize(
    "case",
    [
        "historical",
        "current",
        "runtime",
        "wire",
        "long-originator",
        "long-unknown",
        "changed-call",
        "blank-only",
        "bound-part",
        "changed-prefix",
    ],
)
async def test_native_split_tool_result_on_owner_loss(async_client, app_instance, monkeypatch, case):
    first = _ClosingInterruptedCustomToolUpstreamWebSocket()
    fresh = _FakeBridgeUpstreamWebSocket("resp_spare")
    owner, spare, connected = await _install(async_client, monkeypatch, [first, fresh], "split")
    headers = {**HEADERS, "thread-id": "split-thread"}
    parts = [{"type": "input_text", "text": text} for text in ("start", "\n", "finish")]
    history = [
        {"type": "additional_tools", "role": "developer", "tools": [{"type": "function", "name": "lookup"}]},
        {"role": "developer", "content": [{"type": "input_text", "text": "Instructions"}]},
        {"role": "user", "content": "Start"},
    ]
    if case == "historical":
        history.extend(
            [
                {"type": "custom_tool_call", "call_id": "old", "name": "lookup", "input": "test"},
                {"type": "custom_tool_call_output", "call_id": "old", "output": parts},
            ]
        )

    controls = {}
    if case.startswith("long-"):
        # A compacted conversation with 420 stored items, then reasoning, call and result.
        history.insert(1, {"type": "compaction", "encrypted_content": "summary"})
        for i in range(104):
            history.extend(
                [
                    {"type": "reasoning", "encrypted_content": "opaque"},
                    {"type": "function_call", "name": "read", "arguments": "{}", "call_id": f"old_{i}"},
                    {"type": "function_call_output", "call_id": f"old_{i}", "output": "receipt"},
                    {"role": "user", "content": "Continue"},
                ]
            )
        controls = {"client_metadata": {"originator": "T3 Code", "thread_id": "split-thread"}}
        if case == "long-unknown":
            controls["client_metadata"]["opaque_owner"] = "private"

    async def send(items):
        return await async_client.post(
            NATIVE,
            headers=headers,
            json={"model": "gpt-6.3-astra", "instructions": "Continue.", "input": items, "stream": True, **controls},
        )

    prior = await send(history)
    call = next(e["item"] for e in _extract_events(prior.text.splitlines()) if e["type"] == "response.output_item.done")
    service = get_proxy_service_for_app(app_instance)
    assert await service.drain_persistence_tasks(timeout_seconds=5)

    async def select(self, deadline, **kwargs):
        if kwargs.get("preferred_account_id") == owner.id:
            return AccountSelection(
                account=None, error_message="Owner blocked", error_code=CONTINUITY_OWNER_UNAVAILABLE
            )
        return AccountSelection(account=spare, error_message=None, error_code=None)

    monkeypatch.setattr(proxy.ProxyService, "_select_account_with_budget", select)
    if case == "changed-call":
        call["input"] = "different"
    if case == "changed-prefix":
        history[-1]["content"] = "different"
    if case == "blank-only":
        parts = parts[1:2]
    if case == "bound-part":
        parts[1]["file_id"] = "file_hidden"
    result = {
        "type": "custom_tool_call_output",
        "call_id": call["call_id"],
        "output": "done" if case == "historical" else parts,
    }
    items = [*history, call, result]
    if case.startswith("long-"):
        items.insert(-2, {"type": "reasoning", "encrypted_content": "private"})
        assert len(items) == 423
    if case == "wire":
        result["id"] = "out_1"
        items.append(
            {
                "id": "msg_1",
                "role": "developer",
                "type": "message",
                "content": [{"type": "input_text", "text": "Finished."}],
            }
        )
    if case == "runtime":
        result["id"] = "result_1"
        items.extend(
            [
                {
                    "type": "message",
                    "role": "developer",
                    "content": [{"type": "input_text", "text": "Process finished."}],
                    "internal_chat_message_metadata_passthrough": {
                        "turn_id": "t",
                        "content_item_kinds": ["exec.command_sessions"],
                    },
                },
                {"role": "user", "content": "Continue."},
            ]
        )
    response = await send(items)
    if case in ("changed-call", "blank-only", "bound-part", "changed-prefix", "long-unknown"):
        assert response.status_code in (502, 503)
        assert not fresh.sent_text
        return
    assert _completed(response)["id"] == "resp_spare_1"
    assert connected == [owner.chatgpt_account_id, spare.chatgpt_account_id]
    wire = json.loads(fresh.sent_text[0])
    assert "previous_response_id" not in wire
    assert wire["input"] == [{k: v for k, v in x.items() if k != "id"} for x in items]


@pytest.mark.parametrize("delivery", ["status", "sse"])
@pytest.mark.parametrize("success", [True, False], ids=["success", "exhausted"])
async def test_quota_walk_respects_key_scope_and_settles_once(
    async_client, app_instance, monkeypatch, delivery, success
):
    _install_bridge_settings(monkeypatch, enabled=True)
    accounts = [await _import_account(async_client, f"key_{i}", f"key-{i}@example.com") for i in range(5)]
    key = await _key(async_client, "quota", policy="always_http")
    scoped = await async_client.patch(f"/api/api-keys/{key['id']}", json={"assignedAccountIds": accounts[:4]})
    assert scoped.status_code == 200
    history = _promotion_history()
    history.insert(1, {"type": "compaction", "encrypted_content": "summary"})
    seen = []
    earliest = int(time.time()) + 3600

    async def raw(payload, headers, access_token, account_id, **kwargs):
        assert kwargs["upstream_stream_transport_override"] == "http"
        seen.append(account_id)
        if success and len(seen) == 4:
            yield _success_sse_event("resp_scope")
            return
        error = openai_error("usage_limit_reached", "Window exhausted", resets_at=earliest + len(seen) - 1)
        if delivery == "status":
            raise ProxyResponseError(429, error, failure_phase="status")
        yield _sse_event({"type": "response.failed", "response": error})

    monkeypatch.setattr(proxy, "core_stream_responses", raw)
    response = await async_client.post(
        "/v1/responses",
        headers={**HEADERS, "Authorization": f"Bearer {key['key']}"},
        json={"model": "gpt-5.4", "input": history, "stream": True},
    )
    assert len(seen) == 4
    assert set(seen) == {f"key_{i}" for i in range(4)}
    if success:
        assert _completed(response)["id"] == "resp_scope"
    else:
        assert response.status_code == 429, response.text
        error = response.json()["error"]
        assert error["code"] == error["type"] == "usage_limit_reached"
        assert error["resets_at"] == earliest
        assert "response.completed" not in response.text
    assert await get_proxy_service_for_app(app_instance).drain_persistence_tasks(timeout_seconds=5)
    async with SessionLocal() as session:
        reservation = (await session.execute(select(ApiKeyUsageReservation))).scalar_one()
        assert reservation.api_key_id == key["id"]
        if success:
            assert (reservation.input_tokens, reservation.output_tokens) == (1, 1)
        else:
            assert reservation.status == "released"


@pytest.mark.parametrize(
    "case",
    [
        "portable",
        "root",
        "search",
        "transport",
        "changed",
        "other-key",
        "ambiguous",
        "pending",
        "file",
        "anchor",
        "token",
        "no-ledger",
        "lookup-error",
    ],
)
async def test_internal_branch_after_owner_loss(async_client, app_instance, monkeypatch, case):
    prior = _ClosingBridgeUpstreamWebSocket("resp_prior")
    fresh = _FakeBridgeUpstreamWebSocket("resp_fresh")
    owner, spare, _ = await _install(async_client, monkeypatch, [prior, fresh], "branch")
    service = get_proxy_service_for_app(app_instance)
    headers = {**HEADERS, "thread-id": "branch"}
    body = {"model": "gpt-5.4", "instructions": "Continue.", "stream": True}

    async def send(items):
        response = await async_client.post(NATIVE, headers=headers, json={**body, "input": items})
        assert await service.drain_persistence_tasks(timeout_seconds=10)
        return response

    initial = await send([{"role": "user", "content": "Original task"}])
    answer = _completed(initial)
    prefix = [{"role": "user", "content": "Summarized task"}]
    # Model-isolated branch written by a previous process, with no local alias.
    async with SessionLocal() as session:
        for i in range(2 if case == "ambiguous" else 1):
            key = f"branch-{i}"
            calls = {"unsettled": "function_call"} if case == "pending" else {}
            session.add(
                HttpBridgeSessionRecord(
                    session_key_kind="internal_model_parallel",
                    session_key_value=key,
                    session_key_hash=durable_bridge_hash(key),
                    api_key_scope=durable_bridge_api_key_scope("other" if case == "other-key" else None),
                    account_id=owner.id,
                    latest_response_id="resp_branch",
                    latest_input_item_count=len(prefix),
                    latest_input_full_fingerprint=proxy._fingerprint_input_items(prefix),
                    latest_pending_tool_calls_json=json.dumps({"response_id": "resp_branch", "calls": calls}),
                )
            )
        await session.commit()

    async def select_account(self, deadline, **kwargs):
        if kwargs.get("preferred_account_id") == owner.id:
            return AccountSelection(
                account=None, error_message="Owner blocked", error_code=CONTINUITY_OWNER_UNAVAILABLE
            )
        return AccountSelection(account=spare, error_message=None, error_code=None)

    monkeypatch.setattr(proxy.ProxyService, "_select_account_with_budget", select_account)
    raw_calls = []

    async def fail_connect(*args, **kwargs):
        raise ProxyResponseError(
            502,
            openai_error("upstream_unavailable", "Connect failed"),
            failure_phase="connect",
            failure_detail=UPSTREAM_WEBSOCKET_TRANSPORT_FAILURE_DETAIL,
        )

    async def raw(*args, **kwargs):
        raw_calls.append(1)
        yield _success_sse_event("resp_raw")

    monkeypatch.setattr(proxy, "core_stream_responses", raw)
    if case in ("root", "changed"):
        body["client_metadata"] = {"root_turn_id": "root", "turn_id": "turn", "thread_id": "branch"}
    followup = {"role": "user", "content": "Continue."}
    if case == "transport":
        monkeypatch.setattr(proxy, "connect_responses_websocket", fail_connect)
    elif case == "changed":
        prefix[0]["content"] += "!"
    elif case == "token":
        headers["x-codex-turn-state"] = initial.headers["x-codex-turn-state"]
    elif case == "anchor":
        body["previous_response_id"] = answer["id"]
    elif case == "file":
        followup["content"] = [{"type": "input_file", "file_id": "file_bound"}]
    elif case == "lookup-error":

        async def unavailable(**kwargs):
            raise TimeoutError()

        monkeypatch.setattr(service._durable_bridge, "lookup_completed_history", unavailable, raising=False)
    elif case == "no-ledger":
        monkeypatch.setattr(service._durable_bridge, "record_operation", None)
    history = [*prefix, {"type": "reasoning", "encrypted_content": "opaque"}, *answer["output"], followup]
    if case == "search":
        history[2:2] = [
            {
                "type": "tool_search_call",
                "call_id": "s",
                "status": "completed",
                "execution": "client",
                "arguments": {"query": "docs"},
            },
            {"type": "tool_search_output", "call_id": "s", "status": "completed", "execution": "client", "tools": []},
            {"type": "web_search_call", "status": "completed", "action": {"type": "search", "query": "docs"}},
        ]
    try:
        response = await send(history)
    finally:
        if case == "transport":
            proxy_support.clear_upstream_websocket_transport_failure()
    assert not raw_calls
    if case in ("portable", "search", "root"):
        assert _completed(response)["id"] == "resp_fresh_1"
        wire = json.loads(fresh.sent_text[0])
        assert wire["input"] == history and "previous_response_id" not in wire
        if case == "root":
            assert wire["client_metadata"]["root_turn_id"] == "root"
    else:
        assert not fresh.sent_text and len(prior.sent_text) == 1
        assert response.status_code in (400, 404, 502, 503), response.text
        if case == "lookup-error":
            assert response.status_code == 502 and response.json()["error"]["code"] == "upstream_unavailable"
        if case == "no-ledger":
            assert "bridge_continuity_persistence_failed" in response.text


@pytest.mark.parametrize(
    "phase", ["final_answer", "commentary", "no-user", "changed-prefix", "file", "resume", "retry"]
)
async def test_native_model_switch_instructions(async_client, app_instance, monkeypatch, phase):
    first = _ClosingBridgeUpstreamWebSocket("resp_first")
    fresh = _FakeBridgeUpstreamWebSocket("resp_new")
    owner, spare, _ = await _install(async_client, monkeypatch, [first, fresh], "switch")
    headers = {**HEADERS, "thread-id": "switch"}

    async def send(model, items):
        response = await async_client.post(
            NATIVE,
            headers=headers,
            json={"model": model, "input": items, "instructions": "Continue.", "stream": True},
        )
        assert await get_proxy_service_for_app(app_instance).drain_persistence_tasks(timeout_seconds=10)
        return response

    prefix = [{"role": "user", "content": "Start"}] * (279 if phase in ("resume", "retry") else 1)
    initial = _completed(await send("gpt-5.1", prefix))

    async def select_account(self, deadline, **kwargs):
        if kwargs.get("preferred_account_id") == owner.id:
            return AccountSelection(
                account=None, error_message="Owner blocked", error_code=CONTINUITY_OWNER_UNAVAILABLE
            )
        return AccountSelection(account=spare, error_message=None, error_code=None)

    monkeypatch.setattr(proxy.ProxyService, "_select_account_with_budget", select_account)
    changes = ("Model changed", "Collaboration mode", "Orchestration", "Runtime")
    updates = [
        {"type": "message", "role": "developer", "content": [{"type": "input_text", "text": text}]} for text in changes
    ]
    result = {
        **initial["output"][0],
        "phase": "commentary" if phase == "commentary" else "final_answer",
        "status": "completed",
    }
    history = [*prefix, result, *updates, {"role": "user", "content": "Continue."}]
    if phase in ("resume", "retry"):
        history = [*prefix, result, *updates[:2], history[-1]]
        if phase == "retry":
            history.append(updates[2])
        history.append({"role": "user", "content": "Resume."})
    elif phase == "no-user":
        history.pop()
    elif phase == "changed-prefix":
        history[0] = {"role": "user", "content": "Rewritten"}
    elif phase == "file":
        updates[0]["content"] = [{"type": "input_file", "file_id": "file_private"}]
    response = await send("gpt-5.4", history)
    if phase not in ("final_answer", "resume", "retry"):
        assert response.status_code in ((400, 404, 502, 503) if phase == "file" else (502, 503)) and not fresh.sent_text
        return
    assert _completed(response)["id"] == "resp_new_1"
    wire = json.loads(fresh.sent_text[0])
    assert wire["instructions"] == "Continue."
    assert wire["input"] == history and "previous_response_id" not in wire


@pytest.mark.parametrize("route", [NATIVE, "/v1/responses"])
@pytest.mark.parametrize(
    "case",
    [
        "single",
        "updates",
        "catalog",
        "web_history",
        "web_gap",
        "web_bound",
        "earlier_owner",
        "earlier_spare",
        "type_only",
        "message_only",
        "healthy",
        "no_reset",
        "local",
        "malformed",
        "unknown",
        "accepted",
    ],
)
async def test_codex_quota_followup(async_client, app_instance, monkeypatch, route, case):
    await exercise_quota_followup(async_client, app_instance, monkeypatch, route, case, committed=False)


async def exercise_quota_followup(async_client, app_instance, monkeypatch, route, case, *, committed, walk=None):
    from app.modules.proxy import api

    # Pin the ordering instead of testing how quickly the host can persist two attempts.
    monkeypatch.setattr(api, "_HTTP_BRIDGE_STARTUP_ERROR_PROBE_SECONDS", 0.05 if committed else 15.0)
    started = asyncio.Event()
    if committed:
        settings = _make_app_settings(enabled=True)
        settings.sse_keepalive_interval_seconds = 1
        monkeypatch.setattr(api, "get_settings", lambda: settings)
        dashboard = _make_dashboard_settings()
        dashboard.sse_keepalive_interval_seconds = 1
        _install_proxy_settings(monkeypatch, app_settings=settings, dashboard_settings=dashboard)
    else:
        _install_bridge_settings(monkeypatch, enabled=True)

    succeeds = case in ("healthy", "catalog", "web_history", "web_gap", "updates")
    pool_size = len(walk) if walk else (1 if case == "single" else 2)
    count = walk.index(0) + 1 if walk and 0 in walk else pool_size
    if walk and case in ("local", "accepted"):
        count = pool_size - 1
    operations = []
    for i in range(pool_size):
        await _import_account(async_client, f"quota{i}", f"quota{i}@example.com")
    key = await _key(async_client, "bridge")
    seen = []
    early = int(time.time()) + 3600
    resets = [early, early + 3600] if case != "earlier_spare" else [early + 3600, early]

    if walk:
        resets = [early + (delay - 1) * 3600 for delay in walk]
        early = min(resets)

    class Socket(_FakeBridgeUpstreamWebSocket):
        account: str

        async def send_text(self, text):
            if not seen:
                seen.append((self.account, json.loads(text)))
                return await super().send_text(text)
            if walk:
                from app.db.models import HttpBridgeOperationRecord as Operation

                async with SessionLocal() as db:
                    pending = await db.execute(
                        select(Operation.operation_id, Account.chatgpt_account_id)
                        .join(Account, Account.id == Operation.account_id)
                        .where(Operation.state == "submitted")
                    )
                    operations.append(pending.all())
            seen.append((self.account, json.loads(text)))
            if len(seen) == count + 1 and succeeds:
                return await super().send_text(text)
            self.sent_text.append(text)
            if committed and len(seen) == count + 1:
                await asyncio.wait_for(started.wait(), timeout=12)
            detail = {"type": "usage_limit_reached", "code": "usage_limit_reached", "message": "Window exhausted"}
            if case != "no_reset":
                detail["resets_at"] = resets[len(seen) - 2]
            if len(seen) == 3 and case in ("type_only", "message_only"):
                detail.pop("code")
                if case == "message_only":
                    detail.pop("type")
                    detail["message"] = "The usage limit has been reached"
            if case == "local" and len(seen) == count + 1:
                detail = {"type": "invalid_request_error", "code": "invalid_request_error", "message": "Invalid input"}
            frame = {
                "type": "error",
                "status": 400 if detail.get("code") == "invalid_request_error" else 429,
                "error": detail,
            }
            if case == "accepted" and (not walk or len(seen) == count + 1):
                created = {"type": "response.created", "response": {"id": "resp_accepted", "status": "in_progress"}}
                await self._messages.put(_FakeUpstreamMessage("text", text=json.dumps(created)))
                frame = {
                    "type": "response.failed",
                    "response": {"id": "resp_accepted", "status": "failed", "error": detail},
                }
            await self._messages.put(_FakeUpstreamMessage("text", text=json.dumps(frame)))

    async def fresh(self, target, **kwargs):
        return target

    async def connect(headers, token, account_id, **kwargs):
        socket = Socket("resp_" + account_id)
        socket.account = account_id
        return socket

    monkeypatch.setattr(proxy.ProxyService, "_ensure_fresh_with_budget", fresh)
    monkeypatch.setattr(proxy, "connect_responses_websocket", connect)

    base = {
        "type": "message",
        "role": "developer",
        "id": "msg_base",
        "content": [{"type": "input_text", "text": "instructions"}],
    }
    search = {"type": "web_search", "external_web_access": False}

    async def send(client, items, metadata):
        fallback = case == "catalog" and metadata["turn_id"] == "two"
        if fallback:
            items = [{**base, "id": "msg_copy"}, *items]
        return await client.post(
            route,
            headers={
                "session-id": "s",
                "thread-id": "t",
                "user-agent": "T3 Code/0.177.3",
                "originator": "T3 Code",
                "accept": "text/event-stream",
                "authorization": "Bearer " + key["key"],
            },
            json={
                "model": "gpt-6.1-sol",
                "instructions": "Continue.",
                "stream": True,
                "input": items,
                **({"tools": [search]} if fallback else {}),
                **({"tools": [{"type": "web_search"}]} if case in ("web_gap", "web_bound") else {}),
                "client_metadata": metadata,
            },
        )

    metadata = {
        "session_id": "s",
        "thread_id": "t",
        "turn_id": "one",
        "root_turn_id": "root",
        "x-codex-turn-metadata": "{}",
    }
    history: list[dict[str, Any]] = [{"role": "user", "content": "Start."}]
    if case == "catalog":
        history = [
            {"role": "developer", "type": "additional_tools", "tools": [{"type": "custom", "name": "shell"}]},
            base,
            *history,
        ]
    first = _completed(await send(async_client, history, metadata))
    assert await get_proxy_service_for_app(app_instance).drain_persistence_tasks(timeout_seconds=10)
    metadata["turn_id"] = "two"
    if case == "malformed":
        metadata["root_turn_id"] = " "
    if case == "unknown":
        metadata["unknown"] = "x"
    history.extend([*first["output"], {"role": "user", "content": "Next."}])
    if case == "updates":
        history[-2]["phase"] = "final_answer"
        history.insert(-1, {"role": "developer", "content": "First update."})
        history.extend([{"role": "developer", "content": "Second update."}, {"role": "user", "content": "Resume."}])
    if case == "catalog":
        history[-1:-1] = [
            {**base, "id": f"msg_update{i}", "content": [{"type": "input_text", "text": f"update {i}"}]}
            for i in range(3)
        ]
    url = "https://example.org/docs"
    records = [
        {"type": "web_search_call", "status": "completed", "action": action}
        for action in (
            {"type": "search", "query": "docs", "queries": ["docs", "release"]},
            {"type": "open_page", "url": url},
            {"type": "find_in_page", "url": url, "pattern": "SHA256"},
        )
    ]
    if case == "web_history":
        history[1:1] = [{**record, "id": f"ws_{i}"} for i, record in enumerate(records)]
    if case in ("web_gap", "web_bound"):
        gap = {"type": "web_search_call", "status": "completed", "id": "ws_prior"}
        if case == "web_bound":
            gap["file_id"] = "file_private"
        history[1:1] = [records[0], gap, {**gap, "id": "ws_more"}]
    if committed:

        async def observe(scope, receive, send_event):
            async def outgoing(message):
                await send_event(message)
                if message["type"] == "http.response.start":
                    started.set()

            await app_instance(scope, receive, outgoing)

        async with _client_reporting_committed_stream_failures(observe) as observed_client:
            result = await send(observed_client, history, metadata)
    else:
        result = await send(async_client, history, metadata)
    assert await get_proxy_service_for_app(app_instance).drain_persistence_tasks(timeout_seconds=10)
    assert seen[0][0] == seen[1][0]
    # A bound record blocks both paths. /v1 also lacks native Codex session affinity.
    if case == "web_bound" or (case in ("catalog", "web_history", "web_gap") and route != NATIVE):
        assert len(seen) == 2 and result.status_code == 502
        return
    if case in ("malformed", "unknown", "accepted"):
        assert len(seen) == (count + 1 if walk else 2)
        if case == "accepted":
            assert result.status_code == 200
            terminal = _extract_events(result.text.splitlines())[-1]
            assert terminal["type"] == "response.failed"
            assert terminal["response"]["id"] == "resp_accepted"
            detail = terminal["response"]["error"]
            assert detail["resets_at"] == resets[len(seen) - 2]
            if walk:
                return
            if route == NATIVE:
                assert result.headers["x-codex-primary-reset-at"] == str(early)
                assert result.headers["x-codex-primary-used-percent"] == "100"
                assert detail["code"] == "insufficient_quota"
                assert detail["type"] == "usage_limit_reached"
            else:
                assert result.headers.get("x-codex-primary-reset-at") != str(early)
                assert detail["code"] == "usage_limit_reached"
        return
    assert len(seen) == count + 1, result.text
    if walk:
        assert len({account for account, _ in seen[1:]}) == count
        assert len(operations[0]) == 1, operations
        operation_id = operations[0][0][0]
        assert operations == [[(operation_id, account)] for account, _ in seen[1:]]
        for _, body in seen[2:]:
            assert body["input"] == history
            assert "previous_response_id" not in body
    if count >= 2:
        assert seen[2][0] != seen[1][0]
        assert seen[2][1]["client_metadata"]["root_turn_id"] == "root"
        assert "previous_response_id" not in seen[2][1]
    if case == "updates":
        assert seen[-1][1]["input"] == history
    if case == "web_gap":
        replay = seen[-1][1]["input"]
        assert replay[1] == records[0]
        assert len(replay) == 4 and replay[-2]["content"] == history[-2]["content"]
        assert replay[-1] == history[-1]
    if case == "web_history":
        replay = seen[-1][1]["input"]
        assert [x for x in replay if x.get("type") == "web_search_call"] == records
        assert replay[-2]["content"] == history[-2]["content"]
    if case == "catalog":
        assert seen[-1][1]["tools"] == [search]
        assert [x["content"] for x in seen[-1][1]["input"][-4:]] == [x["content"] for x in history[-4:]]
    if succeeds:
        _completed(result)
    elif case == "local":
        # Native streams can commit a keepalive before the spare rejects the payload.
        if result.status_code == 200:
            assert route == NATIVE
            error = _extract_events(result.text.splitlines())[-1]["error"]
        else:
            assert result.status_code == 400
            error = result.json()["error"]
        assert error["code"] == "invalid_request_error"
        assert "resets_at" not in error
    else:
        if committed:
            assert started.is_set() and result.status_code == 200
            events = [e for e in _extract_events(result.text.splitlines()) if e["type"] != "codex.keepalive"]
            expected = ["response.failed"] if route == NATIVE else ["response.created", "response.failed"]
            assert [e["type"] for e in events] == expected
            error = events[-1]["response"]["error"]
        else:
            assert result.status_code == 429, result.text
            error = result.json()["error"]
        assert error["type"] == "usage_limit_reached"
        assert error["code"] == ("insufficient_quota" if committed and route == NATIVE else "usage_limit_reached")
        assert error.get("resets_at") == (None if case == "no_reset" else early)
    # A bridge reader can publish its terminal before registering the detached
    # settlement task. Observe committed rows through fresh snapshots in that gap.
    async with asyncio.timeout(10):
        while True:
            async with SessionLocal() as session:
                statuses = list(await session.scalars(select(ApiKeyUsageReservation.status)))
            if not (committed or walk) or "reserved" not in statuses:
                break
            await asyncio.sleep(0.05)
    if committed or walk:
        assert len(statuses) == count + 1
    assert statuses.count("finalized") == 1 + int(succeeds), statuses
    assert set(statuses) <= {"released", "finalized"}, statuses


@pytest.mark.parametrize("route", [NATIVE, "/v1/responses"])
@pytest.mark.parametrize("case", ["single", "earlier_owner", "earlier_spare", "healthy", "invalid", "accepted"])
def test_direct_socket_quota(app_instance, monkeypatch, route, case):
    from unittest.mock import AsyncMock

    from fastapi.testclient import TestClient

    import app.modules.proxy.api as api
    from tests.integration.test_proxy_websocket_responses import (
        _completed_first_turn_upstream_batch,
        _receive_until_terminal,
        _seed_subagent_ws_accounts,
        _SequencedUpstreamWebSocket,
        _ws_event,
    )

    seen = []
    early = int(time.time()) + 3600
    resets = [early, early + 3600] if case != "earlier_spare" else [early + 3600, early]

    async def connect(self, account, headers, **kwargs):
        seen.append(account.id)
        if len(seen) == 2 and case == "healthy":
            batch = _completed_first_turn_upstream_batch("resp_ok")
        else:
            error = {"code": "usage_limit_reached", "message": "Quota exhausted", "resets_at": resets[len(seen) - 1]}
            if len(seen) == 2 and case == "invalid":
                error = {"code": "invalid_request_error", "message": "Invalid input"}
            batch = [
                _ws_event(
                    {
                        "type": "error",
                        "status": 400 if error["code"] == "invalid_request_error" else 429,
                        "error": error,
                    }
                )
            ]
            if case == "accepted":
                batch.insert(
                    0,
                    _ws_event({"type": "response.created", "response": {"id": "resp_taken", "status": "in_progress"}}),
                )
        return account, _SequencedUpstreamWebSocket([], deferred_message_batches=[batch])

    monkeypatch.setattr(api, "_websocket_firewall_denial_response", AsyncMock(return_value=None))
    monkeypatch.setattr(api, "validate_proxy_api_key_authorization", AsyncMock(return_value=None))
    monkeypatch.setattr(proxy.ProxyService, "_try_open_websocket_connect_attempt", connect)
    monkeypatch.setattr(proxy.ProxyService, "_handle_stream_error", AsyncMock())
    with TestClient(app_instance) as client:
        assert client.portal is not None
        accounts = ["ws_first"] if case == "single" else ["ws_first", "ws_next"]
        client.portal.call(_seed_subagent_ws_accounts, *accounts)
        with client.websocket_connect(route) as sock:
            sock.send_json(
                {
                    "type": "response.create",
                    "model": "gpt-5.4",
                    "input": [{"role": "user", "content": "hello"}],
                    "stream": True,
                    "client_metadata": {"turn_id": "test", "root_turn_id": "root"},
                }
            )
            events, _ = _receive_until_terminal(sock)
    assert len(set(seen)) == len(seen) == (1 if case in {"single", "accepted"} else 2), (events, seen)
    if case == "healthy":
        assert events[-1]["type"] == "response.completed"
        return
    error = events[-1].get("response", events[-1])["error"]
    if case == "invalid":
        assert error["code"] == "invalid_request_error"
        return
    assert error["code"] == "usage_limit_reached", events
    assert error["resets_at"] == early, events


@pytest.mark.parametrize("case", ["same", "other-thread", "failed", "raw"])
async def test_native_image_then_bridged_tool_result(async_client, monkeypatch, case):
    bridge = _FakeBridgeUpstreamWebSocket("resp_tool")
    owner, spare, connected = await _install(async_client, monkeypatch, [bridge], "imagefollow")
    # Exercise the supported bypass rollback. Bounded PNGs now stay
    # on the bridge by default, covered by test_http_bridge_inline_images.
    _install_proxy_settings(
        monkeypatch,
        app_settings=_make_app_settings(enabled=True, inline_images_enabled=False),
        dashboard_settings=_make_dashboard_settings(),
    )
    calls = []
    selected = []
    call = {"type": "custom_tool_call", "call_id": "one", "name": "lookup", "input": "item"}
    comment = {"role": "assistant", "phase": "commentary", "content": [{"type": "output_text", "text": "Looking."}]}

    async def select(self, deadline, **kwargs):
        preferred = kwargs.get("preferred_account_id")
        selected.append(preferred)
        account = spare if len(selected) == 1 or preferred == spare.id else owner
        return AccountSelection(account=account, error_message=None, error_code=None)

    async def raw(payload, headers, access_token, account_id, **kwargs):
        calls.append(account_id)
        yield _sse_event({"type": "response.created", "response": {"id": "resp_image"}})
        if case == "failed":
            yield _sse_event(
                {
                    "type": "response.failed",
                    "response": {
                        "id": "resp_image",
                        "error": {"code": "invalid_request_error", "message": "Image rejected."},
                    },
                }
            )
            return
        yield _sse_event({"type": "response.completed", "response": {"id": "resp_image", "output": [comment, call]}})

    monkeypatch.setattr(proxy.ProxyService, "_select_account_with_budget", select)
    monkeypatch.setattr(proxy, "core_stream_responses", raw)
    headers = {**HEADERS, "thread-id": "shot"}
    history = [{"role": "user", "content": [{"type": "input_image", "image_url": "data:image/png;base64,YQ=="}]}]
    body = {"model": "gpt-6.3-astra", "instructions": "Continue.", "input": history, "stream": True}
    prior = await async_client.post(NATIVE, headers=headers, json=body)
    if case == "failed":
        assert _extract_events(prior.text.splitlines())[-1]["type"] == "response.failed"
    else:
        assert _completed(prior)["id"] == "resp_image"
    assert calls == [spare.chatgpt_account_id]
    headers["x-codex-turn-state"] = prior.headers["x-codex-turn-state"]
    if case == "other-thread":
        headers["thread-id"] = "other"
    history.extend(
        [comment, call, {"type": "custom_tool_call_output", "id": "out_1", "call_id": "one", "output": "ok"}]
    )
    if case == "raw":
        history.append(history[0])
    response = await async_client.post(NATIVE, headers=headers, json=body)
    if case == "raw":
        assert _completed(response)["id"] == "resp_image"
        assert calls == [spare.chatgpt_account_id] * 2
        assert not connected
        return
    if case in ("other-thread", "failed"):
        assert response.status_code == 502
        assert not connected
        return
    assert _completed(response)["id"] == "resp_tool_1"
    assert selected[-1] == spare.id
    assert connected == [spare.chatgpt_account_id]
    assert len(bridge.sent_text) == 1
    assert json.loads(bridge.sent_text[0])["input"] == history


@pytest.mark.parametrize("path", [NATIVE, "/v1/responses"])
@pytest.mark.parametrize("bound", [False, True])
async def test_forced_http_web_replay(async_client, monkeypatch, path, bound):
    _install_bridge_settings(monkeypatch, enabled=False)
    for i in range(2):
        await _import_account(async_client, f"web_{i}", f"web-{i}@example.com")
    history = _promotion_history()
    action = {"type": "search", "query": "untrusted query"}
    if bound:
        action["file_id"] = "file_bound"
    history.insert(1, {"type": "web_search_call", "id": "ws_old", "status": "completed", "action": action})
    seen = []

    async def raw(payload, headers, access_token, account_id, **kwargs):
        seen.append((account_id, payload.input))
        if len(seen) == 1:
            raise ProxyResponseError(
                429, openai_error("usage_limit_reached", "Window exhausted"), failure_phase="status"
            )
        yield _success_sse_event("resp_web")

    monkeypatch.setattr(proxy, "core_stream_responses", raw)
    response = await async_client.post(
        path,
        json={
            "model": "gpt-5.4",
            "instructions": "Continue.",
            "stream": True,
            "input": history,
            "tools": [{"type": "web_search"}],
        },
    )
    assert seen[0][1][1]["action"] == action
    if bound:
        assert len(seen) == 1 and "response.completed" not in response.text
        return
    assert len(seen) == 2 and seen[1][0] != seen[0][0]
    assert seen[1][1] == [seen[0][1][0], *seen[0][1][2:]]
    assert _completed(response)["id"] == "resp_web"
