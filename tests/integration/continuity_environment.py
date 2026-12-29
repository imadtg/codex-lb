"""Replay generated schedules through real routes with only provider I/O replaced."""

import asyncio
import json
import os
import time
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import update

from app.core.clients.proxy import ProxyResponseError
from app.core.errors import openai_error
from app.core.openai import model_refresh_scheduler as refresh
from app.core.utils.sse import inject_sse_keepalives
from app.db.models import Account, AccountStatus
from app.db.session import SessionLocal
from app.dependencies import get_proxy_service_for_app
from app.modules.proxy import service
from app.modules.proxy.account_cache import get_account_selection_cache
from app.modules.usage.repository import UsageRepository
from scripts.continuity_environment import Schedule, classify, schedules
from tests.integration.test_http_responses_bridge import (
    _cleanup_http_bridge_sessions,  # noqa: F401
    _client_reporting_committed_stream_failures,
    _FakeBridgeUpstreamWebSocket,
    _import_account,
    _install_proxy_settings,
    _make_app_settings,
    _make_dashboard_settings,
)
from tests.integration.test_proxy_transient_retry import _extract_events, _success_sse_event
from tests.unit.test_model_refresh_scheduler import _model

pytestmark = pytest.mark.integration
MODEL = "gpt-6.3-astra"


def plans():
    if path := os.environ.get("CONTINUITY_PLANS"):
        return [Schedule(**x) for x in json.loads(Path(path).read_text())]
    return list(schedules(0, 10))


def catalog_poll(patch, model):
    """Run the real refresh scheduler, reporting which synthetic plans were probed."""
    fetched = set()

    async def fetch(candidates, encryptor):
        fetched.add(candidates[0].plan_type)
        models = [_model("small" if candidates[0].plan_type == "free" else model)]
        return refresh._FetchResult(models, {a.id: (a.plan_type, models) for a in candidates})

    patch.setattr(refresh, "_fetch_with_failover", fetch)
    patch.setattr(refresh, "_persist_registry_state_and_bump", AsyncMock())
    poll = refresh.ModelRefreshScheduler(300, True)._refresh_as_leader

    async def run():
        fetched.clear()
        await poll()
        assert fetched, "catalog refresh failed to reach the synthetic provider"
        return fetched.copy()

    return run


async def send(plan, client, app, patch):
    dashboard = _make_dashboard_settings()
    dashboard.http_downstream_transport_policy = "always_http" if plan.lane == "handoff" else "always_websocket"
    dashboard.routing_strategy = "weekly_first" if plan.weekly else "usage_weighted"
    _install_proxy_settings(patch, app_settings=_make_app_settings(enabled=True), dashboard_settings=dashboard)
    ids = []
    for n in range(plan.width):
        group = "free" if plan.lane == "resume" and n != plan.first else "plus"
        ids.append(await _import_account(client, f"member{n}", f"m{n}@example.com", plan_type=group))
    now = int(time.time())
    if plan.weekly and (plan.lane != "closed" or plan.timing == "spare"):
        async with SessionLocal() as db:
            for key in ids:
                await UsageRepository(db).add_entry(
                    key,
                    10.0,
                    window="secondary",
                    window_minutes=10080,
                    reset_at=now + 86400,
                    credits_has=False,
                    credits_balance=0.0,
                )
            await db.commit()
        get_account_selection_cache().invalidate()
    deadlines = [now + 3600 + 60 * ((n - plan.first) % plan.width) for n in range(plan.width)]
    attempts = []

    poll = catalog_poll(patch, MODEL)
    if plan.lane == "resume" or plan.timing == "poll":
        await poll()
    if plan.lane in ("resume", "closed"):
        async with SessionLocal() as db:
            for i, key in enumerate(ids):
                if (plan.lane == "resume" and i != plan.first) or (plan.timing == "spare" and i == 0):
                    continue
                status = AccountStatus.QUOTA_EXCEEDED if plan.weekly else AccountStatus.RATE_LIMITED
                await db.execute(update(Account).where(Account.id == key).values(status=status, reset_at=deadlines[i]))
                if plan.lane == "closed":
                    await UsageRepository(db).add_entry(
                        key,
                        100.0,
                        window="secondary" if plan.weekly else "primary",
                        window_minutes=10080 if plan.weekly else 300,
                        reset_at=deadlines[i],
                        credits_has=False,
                        credits_balance=0.0,
                    )
            await db.commit()
        get_account_selection_cache().invalidate()
        if plan.lane == "resume":
            if plan.timing == "poll":
                await poll()
            async with SessionLocal() as db:
                await db.execute(
                    update(Account)
                    .where(Account.id == ids[plan.first])
                    .values(status=AccountStatus.ACTIVE, reset_at=None)
                )
                await db.commit()
            get_account_selection_cache().invalidate()

    sockets = []

    async def connect(headers, token, account_id, *args, **kw):
        attempts.append(account_id)
        sockets.append(_FakeBridgeUpstreamWebSocket())
        return sockets[-1]

    async def fresh(self, target, **kwargs):
        return target

    bodies = []

    async def raw(payload, headers, access_token, account_id, **kw):
        attempts.append(account_id)
        bodies.append(payload.input)
        if plan.timing == "poll" and len(attempts) == 2:
            # The previous refusal has already reached account health.
            await poll()
        if len(attempts) < plan.width:
            raise ProxyResponseError(
                429, openai_error("usage_limit_reached", "Quota", resets_at=now + 5000), failure_phase="status"
            )
        yield _success_sse_event("resp_ok")

    patch.setattr(service, "connect_responses_websocket", connect)
    patch.setattr(service.ProxyService, "_ensure_fresh_with_budget", fresh)
    patch.setattr(service, "core_stream_responses", raw)
    history: list[dict[str, object]] = []
    for i in range(plan.turns):
        history.append({"role": "user", "content": f"turn-{i}"})
        if plan.history == "compact":
            history.append({"type": "compaction", "encrypted_content": f"memory-{i}"})
        elif plan.history in ("tool", "collaboration", "results"):
            if plan.history == "results":
                history.append({"type": "compaction", "id": f"cmp_{i}", "encrypted_content": f"memory-{i}"})
            history.extend(
                [
                    {"type": "function_call", "name": "lookup", "call_id": f"id{i}", "arguments": "{}"},
                    {"type": "function_call_output", "call_id": f"id{i}", "output": f"saved-{i}"},
                ]
            )
            if plan.history == "collaboration":
                history.append(
                    {
                        "type": "agent_message",
                        "author": "/root/worker",
                        "recipient": "/root",
                        "content": [{"type": "input_text", "text": "done"}],
                    }
                )
        elif plan.history == "metadata":
            history[-1]["internal_chat_message_metadata_passthrough"] = {
                "turn_id": f"turn-{i}",
                "content_item_metadata": [{"provenance": {"type": "user"}}],
            }
        if plan.history != "results" or i + 1 < plan.turns:
            history.append({"role": "assistant", "content": "OK", "phase": "final_answer"})
    if plan.history != "results":
        history.append({"role": "user", "content": "continue"})
    body = dict(model=MODEL, instructions="Continue.", input=history, stream=True)
    if plan.pinned:
        proxy = get_proxy_service_for_app(app)
        row = await proxy._durable_bridge.claim_live_session(
            session_key_kind="session_header",
            session_key_value="session",
            api_key_id=None,
            instance_id="instance-a",
            owner_process_epoch="test",
            lease_ttl_seconds=90,
            account_id=ids[-1],
            model=MODEL,
            service_tier=None,
            latest_turn_state=None,
            latest_response_id="resp_owner",
            allow_takeover=True,
        )
        await proxy._durable_bridge.register_previous_response_id(
            session_id=row.session_id,
            api_key_id=None,
            instance_id="instance-a",
            owner_epoch=row.owner_epoch,
            response_id="resp_owner",
            lease_ttl_seconds=90,
        )
        proxy._remember_websocket_previous_response_owner(
            previous_response_id="resp_owner", api_key_id=None, account_id=ids[-1], session_id="session"
        )
        body.update(previous_response_id="resp_owner", input=history[-1:])
    async with _client_reporting_committed_stream_failures(app) as c, asyncio.timeout(12):
        response = await c.post(
            plan.route, headers={"session_id": "session", "user-agent": "codex_exec/0.180.0"}, json=body
        )
    if response.status_code != 200:
        error = response.json()["error"]
        outcome = (
            "quota"
            if response.status_code == 429 and error["code"] == "usage_limit_reached"
            else f"http_{response.status_code}_{error['code']}"
        )
        return classify(
            plan,
            outcome,
            reset=error.get("resets_at"),
            expected_reset=min(deadlines),
            actions=len(attempts),
            expected_actions=0,
        )
    terminal = [
        e["type"]
        for e in _extract_events(response.text.splitlines())
        if e["type"] in ("response.completed", "response.failed", "response.incomplete", "error")
    ]
    if terminal != ["response.completed"]:
        return "terminal_" + str(terminal[:1])
    if plan.lane == "resume" and attempts != [f"member{plan.first}"]:
        return "ineligible"
    bodies.extend(json.loads(frame)["input"] for socket in sockets for frame in socket.sent_text)
    if len(attempts) != len(set(attempts)) or len(bodies) != len(attempts):
        return "duplicate_or_missing_dispatch"
    if any(facts(b) != facts(history) for b in bodies):
        return "history"
    return classify(
        plan,
        "completed",
        retained=all(b == bodies[0] for b in bodies),
        actions=len(attempts),
        expected_actions=plan.width if plan.lane == "handoff" else 1,
    )


def facts(history):
    """Ignore only the string-to-message encoding difference on the public route."""
    rows = []
    for item in history:
        view = dict(item)
        if view.get("type") == "message":
            view.pop("type")
        content = view.get("content")
        if isinstance(content, list) and len(content) == 1 and content[0].get("type") in ("input_text", "output_text"):
            view["content"] = content[0]["text"]
        rows.append(view)
    return rows


async def burst(plan):
    queue = asyncio.Queue(maxsize=plan.width * 4)
    frames = [f"data: {i}\n\n" for i in range(plan.width * plan.turns * 32)]

    async def source():
        for _ in frames:
            yield await queue.get()

    async def produce():
        for frame in frames:
            queue.put_nowait(frame)
            if plan.timing == "serial":
                while not queue.empty():
                    await asyncio.sleep(0)
            await asyncio.sleep(0)

    overflow = False
    try:
        async with asyncio.TaskGroup() as group:
            group.create_task(produce())
            observed = [f async for f in inject_sse_keepalives(source(), 30)]
    except* asyncio.QueueFull:
        overflow = True
    return "overflow" if overflow else classify(plan, "completed", retained=observed == frames)


@pytest.mark.parametrize(
    "plan",
    [p for p in plans() if p.lane != "queue"],
    ids=lambda p: f"{p.seed}-{p.lane}-{p.timing}-{p.pinned}-{p.history}",
)
async def test_environment(plan, async_client, app_instance, monkeypatch, request):
    try:
        async with asyncio.timeout(45):
            verdict = (
                await burst(plan) if plan.lane == "burst" else await send(plan, async_client, app_instance, monkeypatch)
            )
    except TimeoutError:
        verdict = "stall"
    request.node.user_properties.append(("observation", json.dumps([plan.key(), verdict])))
    assert verdict == "passed", verdict


@pytest.mark.timeout(30)
@pytest.mark.parametrize("plan", [p for p in plans() if p.lane == "queue"], ids=lambda p: f"{p.seed}-{p.timing}")
def test_interleaving(plan, app_instance, monkeypatch, request):
    import threading

    from fastapi.testclient import TestClient

    from tests.integration.test_websocket_idle_loss import (
        _completed_first_turn_upstream_batch,
        _create,
        _FakeUpstreamMessage,
        _IdleSocketFixture,
        _receive_until_terminal,
        _SequencedUpstreamWebSocket,
    )

    inputs = [
        [{"role": "user", "content": [{"type": "input_text", "text": f"turn-{i}"}]}] for i in range(1 + plan.turns)
    ]
    responses = [f"resp_{i}" for i in range(len(inputs))]
    first = _SequencedUpstreamWebSocket([])
    recovery = _SequencedUpstreamWebSocket(
        [], deferred_message_batches=[_completed_first_turn_upstream_batch(x) for x in responses]
    )
    fixture = _IdleSocketFixture(monkeypatch, [first, recovery])
    started = threading.Event()
    queued = threading.Event()
    send_first = first.send_text
    original = service.ProxyService._acquire_request_state_response_create_admission

    async def submit(text):
        await send_first(text)
        started.set()

    async def admit(self, state, **kwargs):
        if kwargs["response_create_gate"].locked():
            queued.set()
        return await original(self, state, **kwargs)

    monkeypatch.setattr(first, "send_text", submit)
    monkeypatch.setattr(service.ProxyService, "_acquire_request_state_response_create_admission", admit)
    answers = []
    with TestClient(app_instance) as client:
        assert client.portal
        client.portal.call(fixture.prepare)
        with client.websocket_connect(plan.route, headers=fixture.headers()) as ws:
            ws.send_json(_create(inputs[0]))
            assert started.wait(8)
            if plan.timing == "overlap":
                ws.send_json(_create(inputs[1]))
                assert queued.wait(5)
            client.portal.call(first._messages.put_nowait, _FakeUpstreamMessage(kind="close", close_code=1000))
            for idx, items in enumerate(inputs):
                if idx > 1 or idx == 1 and plan.timing != "overlap":
                    ws.send_json(_create(items))
                events, disconnect = _receive_until_terminal(ws)
                if disconnect or not events or events[-1]["type"] != "response.completed":
                    break
                answers.append(events[-1]["response"]["id"])
    delivered = [json.loads(s)["input"] for s in recovery.sent_text]
    verdict = classify(
        plan,
        "completed" if answers == responses else "queue_lost",
        retained=delivered == inputs,
        actions=len(delivered),
        expected_actions=len(inputs),
    )
    request.node.user_properties.append(("observation", json.dumps([plan.key(), verdict])))
    assert verdict == "passed", verdict
