"""Cross credential visibility, status shapes and durable refresh outcomes."""

import asyncio
import json
import math
import time
from itertools import product
from typing import cast
from uuid import uuid4

import pytest

from app.core.clients.proxy import CODEX_LB_REQUIRED_CAPABILITY_HEADER, ProxyResponseError
from app.core.errors import OpenAIErrorEnvelope, openai_error
from app.dependencies import get_proxy_service_for_app
from app.modules.proxy import api, service, turn_reset
from app.modules.read_snapshots import scheduler
from tests.integration import test_http_bridge_invalid_encrypted_content as encrypted
from tests.integration.test_downstream_continuity import _completed, _post
from tests.integration.test_http_bridge_invalid_encrypted_content import _install
from tests.integration.test_http_promotion_accounting import _key
from tests.integration.test_http_responses_bridge import (  # noqa: F401
    _cleanup_http_bridge_sessions,
    _client_reporting_committed_stream_failures,
    _DeniesAnchoredTurnUpstreamWebSocket,
    _FakeBridgeUpstreamWebSocket,
    _FakeUpstreamMessage,
    _import_account,
    _install_bridge_settings,
)
from tests.integration.test_read_snapshots import _read, _register

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("suffix,capability", product(("", "/"), (False, True)))
async def test_receipt_access(async_client, suffix, capability):
    key = await _key(async_client, "test")
    client, thread, turn = [str(uuid4()) for _ in range(3)]
    target = "/backend-api/codex/turn-reset" + suffix
    headers = {turn_reset.CLIENT_HEADER: client, turn_reset.THREAD_HEADER: thread, turn_reset.TURN_HEADER: turn}
    if capability:
        headers[CODEX_LB_REQUIRED_CAPABILITY_HEADER] = "trusted_cyber"
    receipt = turn_reset.subscribe(key["id"], client, dict(thread_id=thread, turn_id=turn))
    assert receipt
    reset = int(time.time()) + 1000
    receipt.record(reset)
    for auth, valid_scope in product(("missing", "invalid", "valid"), (True, False)):
        query = dict(headers)
        if auth != "missing":
            query["Authorization"] = "Bearer " + (key["key"] if auth == "valid" else "invalid")
        if not valid_scope:
            query[turn_reset.THREAD_HEADER] = str(uuid4())
        response = await async_client.get(target, headers=query)
        if auth != "valid":
            assert response.status_code == 401 and response.json()["error"]["code"] == "invalid_api_key"
        elif valid_scope:
            assert response.status_code == 200 and response.json() == {"resets_at": reset}
        else:
            assert response.status_code == 204 and not response.content


@pytest.mark.parametrize(
    "route,shape", product(("/backend-api/codex/responses", "/v1/responses"), ("message", "type", "code"))
)
async def test_status_evidence(async_client, monkeypatch, route, shape):
    _install_bridge_settings(monkeypatch, enabled=False)
    monkeypatch.setattr(api, "_STREAM_STARTUP_ERROR_PROBE_SECONDS", 15.0)
    await _import_account(async_client, "only", "only@example.com")
    reset = int(time.time()) + 1800
    error = {"message": "The usage limit has been reached", "resets_at": reset}
    if shape != "message":
        error[shape] = "usage_limit_reached"

    async def provider(*args, **kwargs):
        raise ProxyResponseError(429, cast(OpenAIErrorEnvelope, {"error": error}), failure_phase="status")
        yield

    monkeypatch.setattr(service, "core_stream_responses", provider)
    response = await async_client.post(
        route,
        headers={"user-agent": "codex_exec/0.179.0"},
        json={"model": "gpt-5.4", "instructions": "Answer.", "input": [], "stream": True},
    )
    assert response.status_code == 429
    detail = response.json()["error"]
    assert detail.get("code") == detail.get("type") == "usage_limit_reached"
    assert detail["resets_at"] == reset


@pytest.mark.parametrize("fail_at", (0, 1, 2, None))
async def test_refresh_publication(db_setup, monkeypatch, fail_at):
    worker = scheduler.ReadSnapshotScheduler()
    assert await worker.leader.try_acquire()
    key = await _register()
    collected = []

    async def collect(session):
        collected.append(index)
        if fail_at == index:
            raise RuntimeError("offline collection failed")
        return {"value": index}

    monkeypatch.setattr(scheduler, "dashboard_snapshot", collect)
    last = None
    try:
        for index in range(3):
            await worker.refresh_one(key, "dashboard", {})
            assert collected == list(range(index + 1))
            if index != fail_at:
                last = {"value": index}
            assert (await _read(key)).payload == last
    finally:
        await worker.leader.release()


@pytest.mark.parametrize("width,kind", product((1, 3), ("custom_tool", "function")))
async def test_rejected_prefix(async_client, app_instance, monkeypatch, width, kind):
    """When an inferred anchor dies, recover every tool receipt exactly once and in order."""
    original = _DeniesAnchoredTurnUpstreamWebSocket("original")
    recovery = _FakeBridgeUpstreamWebSocket("recovery")
    await _install(async_client, monkeypatch, [original, recovery], "batches")
    prefix = [{"role": "user", "content": "Read."}]
    previous = _completed(await _post(async_client, prefix))
    assert await get_proxy_service_for_app(app_instance).drain_persistence_tasks(timeout_seconds=10)
    field = "input" if kind == "custom_tool" else "arguments"
    calls = [{"type": kind + "_call", "call_id": str(i), "name": "read", field: "{}"} for i in range(width)]
    receipts = [{"type": kind + "_call_output", "call_id": str(i), "output": str(i)} for i in reversed(range(width))]
    full = [*prefix, *calls, *receipts, {"role": "user", "content": "Finish."}]
    async with _client_reporting_committed_stream_failures(app_instance) as client:
        response = await _post(client, full)
    assert len(original.sent_text) == 2
    assert json.loads(original.sent_text[-1])["previous_response_id"] == previous["id"]
    assert _completed(response)["id"] == "recovery_1"
    assert len(recovery.sent_text) == 1
    wire = json.loads(recovery.sent_text[0])
    assert "previous_response_id" not in wire and wire["input"] == full


@pytest.mark.parametrize("route,created", product(("/backend-api/codex/responses", "/v1/responses"), (False, True)))
async def test_reconnect_teardown(async_client, monkeypatch, route, created):
    """A failure while replacing the socket must release the first reader and preserve the first error."""
    monkeypatch.setattr(api, "_HTTP_BRIDGE_STARTUP_ERROR_PROBE_SECONDS", 15.0)
    upstream = encrypted._RejectsForeignCipherUpstream(failed_style=created)
    await _install(async_client, monkeypatch, [upstream], "reconnect")
    readers = []
    spawn = service.ProxyService._spawn_http_bridge_upstream_reader

    def track(self, session):
        reader = spawn(self, session)
        readers.append(reader)
        return reader

    connects = []

    async def connect(*args, **kwargs):
        connects.append(True)
        if len(connects) > 1:
            raise ProxyResponseError(502, openai_error("upstream_unavailable", "connection failed"))
        return upstream

    monkeypatch.setattr(service.ProxyService, "_spawn_http_bridge_upstream_reader", track)
    monkeypatch.setattr(service, "connect_responses_websocket", connect)
    encrypted.iec.reset()
    try:
        status, frames, text = await encrypted._stream(async_client, encrypted._body("reconnect"), path=route)
        error = (frames[-1].get("response", frames[-1]) if frames else json.loads(text))["error"]
        assert error["code"] == "invalid_encrypted_content"
        assert status == (200 if created or route.startswith("/backend-api") else 400)
        assert len(connects) == 2 and len(readers) == 1
        _, pending = await asyncio.wait(readers, timeout=3)
        assert not pending and upstream.closed
    finally:
        encrypted.iec.reset()
        for reader in readers:
            reader.cancel()
        await asyncio.gather(*readers, return_exceptions=True)


@pytest.mark.parametrize("route,relative", product(("/backend-api/codex/responses", "/v1/responses"), (True, False)))
async def test_fresh_refusal(async_client, monkeypatch, route, relative):
    """When the first create is refused, preserve its deadline even when the reconnect finds no candidate."""
    _install_bridge_settings(monkeypatch, enabled=True)
    monkeypatch.setattr(api, "_HTTP_BRIDGE_STARTUP_ERROR_PROBE_SECONDS", 15.0)
    await _import_account(async_client, "first", "first@example.com")
    start = time.time()
    expiry = {"resets_in_seconds": 3600} if relative else {"resets_at": int(start) + 3600}
    detail = {"type": "usage_limit_reached", "message": "The usage limit has been reached", **expiry}

    class Refuses(_FakeBridgeUpstreamWebSocket):
        async def send_text(self, text):
            self.sent_text.append(text)
            frame = json.dumps({"type": "error", "status": 429, "error": detail})
            await self._messages.put(_FakeUpstreamMessage("text", text=frame))

    socket = Refuses()

    async def connect(*args, **kwargs):
        return socket

    async def fresh(self, target, **kwargs):
        return target

    monkeypatch.setattr(service.ProxyService, "_ensure_fresh_with_budget", fresh)
    monkeypatch.setattr(service, "connect_responses_websocket", connect)
    response = await async_client.post(
        route, json={"model": "gpt-5.4", "instructions": "Answer.", "input": "new", "stream": True}
    )
    assert len(socket.sent_text) == 1
    assert response.status_code == 429
    error = response.json()["error"]
    assert error["code"] == "usage_limit_reached"
    if relative:
        assert math.ceil(start + 3600) <= error["resets_at"] <= math.ceil(time.time() + 3600)
    else:
        assert error["resets_at"] == int(start) + 3600


@pytest.mark.parametrize("origin,width", product(("local", "bridge", "image"), (1, 4)))
async def test_transition_origin(async_client, app_instance, monkeypatch, origin, width):
    """The same next turn requires different evidence after a summary, exact repetition or raw media."""
    from app.modules.proxy.load_balancer import CONTINUITY_OWNER_UNAVAILABLE, AccountSelection
    from tests.integration import test_http_responses_bridge as bridge
    from tests.integration.test_downstream_continuity import HEADERS, NATIVE
    from tests.integration.test_proxy_transient_retry import _sse_event

    old = bridge._ClosingBridgeUpstreamWebSocket("old") if origin == "local" else _FakeBridgeUpstreamWebSocket("old")
    new = _FakeBridgeUpstreamWebSocket("new")
    owner, spare, connected = await _install(
        async_client, monkeypatch, [new] if origin == "image" else [old, new], "origin"
    )
    bridge._install_proxy_settings(
        monkeypatch,
        app_settings=bridge._make_app_settings(enabled=True, inline_images_enabled=False),
        dashboard_settings=bridge._make_dashboard_settings(),
    )
    proxy = get_proxy_service_for_app(app_instance)
    headers = {**HEADERS, "thread-id": "evidence"}
    body = dict(model="gpt-5.4", instructions="Continue.", stream=True)
    prefix: list[dict[str, object]] = [{"role": "user", "content": str(i)} for i in range(width + 4)]
    if origin == "image":
        prefix.append({"role": "user", "content": [{"type": "input_image", "image_url": "data:image/png;base64,YQ=="}]})

    async def raw(payload, headers, access_token, account_id, **kwargs):
        assert origin == "image" and account_id == owner.chatgpt_account_id
        yield _sse_event({"type": "response.created", "response": {"id": "raw"}})
        yield _sse_event(
            {
                "type": "response.completed",
                "response": {
                    "id": "raw",
                    "output": [
                        {"type": "function_call", "call_id": str(i), "name": "read", "arguments": "{}"}
                        for i in range(width)
                    ],
                },
            }
        )

    monkeypatch.setattr(service, "core_stream_responses", raw)

    async def send(items):
        return await async_client.post(NATIVE, headers=headers, json={**body, "input": items})

    response = await send(prefix)
    prior = _completed(response)
    assert await proxy.drain_persistence_tasks(timeout_seconds=10)
    selected = []

    async def choose(self, deadline, **kwargs):
        preferred = kwargs.get("preferred_account_id")
        selected.append(preferred)
        if origin == "local" and preferred == owner.id:
            return AccountSelection(None, "owner unavailable", CONTINUITY_OWNER_UNAVAILABLE)
        return AccountSelection(owner if preferred == owner.id else spare, None)

    monkeypatch.setattr(service.ProxyService, "_select_account_with_budget", choose)
    if origin == "local":
        summary = (
            "Another language model started to solve this problem and produced a summary of its thinking process. "
            "You also have access to the state of the tools that were used by that language model. Done."
        )
        follow = [
            {"type": "message", "role": "developer", "content": [{"type": "input_text", "text": "Preserve context."}]},
            *prefix[:width],
            {"role": "user", "content": summary},
        ]
    else:
        follow = [*prefix, *prior["output"]]
        if origin == "image":
            headers["x-codex-turn-state"] = response.headers["x-codex-turn-state"]
            follow.extend({"type": "function_call_output", "call_id": str(i), "output": "ok"} for i in range(width))
        else:
            follow.append({"role": "user", "content": "Now continue."})

    proofs = []
    stream = proxy._stream_http_bridge_session_events

    def observe(session, **kwargs):
        state = kwargs["request_state"]
        proofs.append((state.fresh_upstream_request_preserves_client_history, state.input_item_count))
        return stream(session, **kwargs)

    monkeypatch.setattr(proxy, "_stream_http_bridge_session_events", observe)
    result = await send(follow)
    assert _completed(result)
    if origin == "bridge":
        assert proofs == [(True, len(follow))]
        assert json.loads(old.sent_text[-1])["previous_response_id"] == prior["id"]
        assert len(connected) == 1
    elif origin == "image":
        assert selected[-1] == owner.id and connected == [owner.chatgpt_account_id]
    else:
        assert connected == [owner.chatgpt_account_id, spare.chatgpt_account_id]
        wire = json.loads(new.sent_text[0])
        assert "previous_response_id" not in wire and wire["input"] == follow


@pytest.mark.parametrize("earlier", ("owner", "peer"))
async def test_scoped_deadline(app_instance, monkeypatch, caplog, earlier):
    """The HTTP owner failure must be justified by both windows of the authorized pool."""
    from sqlalchemy import select

    from app.db.models import Account
    from app.db.session import SessionLocal
    from app.modules.usage.repository import UsageRepository
    from scripts.continuity_lab import Provider
    from scripts.replay_quota import MARKER, replay
    from scripts.virtual_account import Member
    from tests.integration.test_continuity_lab import make_bridge
    from tests.integration.test_virtual_account import install

    caplog.set_level("INFO", logger="app.modules.proxy.continuity")
    now = int(time.time())
    provider = Provider(now + 3600, step="ok")
    async with _client_reporting_committed_stream_failures(app_instance) as client:
        send = await make_bridge(client, app_instance, monkeypatch, provider)
        body = {
            "model": "gpt-5.4",
            "instructions": "",
            "stream": True,
            "input": [{"role": "user", "content": "original"}],
        }
        status, frames = await send(body)
        assert status == 200
        original = provider.attempts[0][0]
        pool = tuple(
            Member(primary=1 if (name == original) == (earlier == "owner") else 2) for name in ("lab-a", "lab-b")
        )
        await install(pool, now)
        async with SessionLocal() as db:
            for account_id in (await db.scalars(select(Account.id))).all():
                await UsageRepository(db).add_entry(
                    account_id=account_id,
                    used_percent=10,
                    window="secondary",
                    window_minutes=10080,
                    reset_at=now + 72000,
                )
        body["input"][0]["content"] = "changed"
        body["input"].extend([*frames[-1]["response"]["output"], {"role": "user", "content": "next"}])
        status, frames = await send(body)
        assert status == 429 and frames[0]["error"]["resets_at"] == now + 3600
        assert len(provider.attempts) == 1
        (record,) = [
            json.loads(r.getMessage().removeprefix(MARKER)) for r in caplog.records if r.getMessage().startswith(MARKER)
        ]
        assert replay(record).result == "matched", record
        record["terminal"][1] += 1
        assert replay(record).result == "wrong_deadline"
