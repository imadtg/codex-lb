"""Explicit lab checks for classification on either side of the first heartbeat."""

import asyncio
import json
import time

import pytest
from sqlalchemy import select

import app.modules.proxy.service as proxy
from app.db.session import SessionLocal
from app.dependencies import get_proxy_service_for_app
from scripts.continuity_lab import decode
from scripts.virtual_lifecycle import committed_bridge_paths, refusal_paths
from tests.integration.model_source_helpers import _AsgiStream
from tests.integration.test_downstream_continuity import (
    NATIVE,
    _cleanup_http_bridge_sessions,  # noqa: F401
    _import_account,
    exercise_quota_followup,
)

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("name", refusal_paths())
async def test_refusal_schedule(app_instance, async_client, monkeypatch, name):
    """The last account must be benched even if an HTTP heartbeat won the race."""
    from app.db.models import Account, AccountStatus
    from app.modules.proxy import api
    from tests.integration.test_downstream_continuity import (
        _install_proxy_settings,
        _make_app_settings,
        _make_dashboard_settings,
    )

    client, size, shape, phase, measured = refusal_paths()[name]
    settings = _make_app_settings(enabled=False)
    settings.sse_keepalive_interval_seconds = 1
    monkeypatch.setattr(api, "get_settings", lambda: settings)
    dashboard = _make_dashboard_settings()
    dashboard.http_downstream_transport_policy = "always_http"
    dashboard.sse_keepalive_interval_seconds = 1
    _install_proxy_settings(monkeypatch, app_settings=settings, dashboard_settings=dashboard)
    # Make the ordering deliberate even when SQLite or the scheduler is slow.
    budget = 15.0 if phase == "before" else 0.05
    monkeypatch.setattr(api, "_HTTP_BRIDGE_STARTUP_ERROR_PROBE_SECONDS", budget)
    monkeypatch.setattr(api, "_STREAM_STARTUP_ERROR_PROBE_SECONDS", budget)
    accounts = {await _import_account(async_client, f"refusal{i}", f"user{i}@example.com") for i in range(size)}
    error = {"message": "The usage limit has been reached"}
    reset = int(time.time()) + 3600 if measured else None
    if measured:
        error["resets_at"] = reset
    if shape == "coded":
        error["code"] = "usage_limit_reached"
    sent = []
    held = asyncio.Event()
    release = asyncio.Event()

    async def provider(payload, headers, access_token, account_id, **kwargs):
        sent.append(account_id)
        if len(sent) == size:
            held.set()
            await release.wait()
        yield "data: " + json.dumps({"type": "response.failed", "response": {"error": error}}) + "\n\n"

    monkeypatch.setattr(proxy, "core_stream_responses", provider)
    body = json.dumps(dict(model="gpt-5.4", instructions="Answer.", input=[], stream=True)).encode()
    headers = {"user-agent": "codex_exec/0.179.0"} if client == "codex" else {}
    stream = _AsgiStream(app_instance, "/v1/responses" if client == "v1" else NATIVE, headers, body)
    task = asyncio.create_task(stream.run())
    try:
        async with asyncio.timeout(20):
            await held.wait()
            if phase == "committed":
                await stream.wait_for_response_start()
                if client != "codex":
                    await stream.wait_for_text("keepalive")
                assert stream.status == 200
            else:
                assert stream.status is None
            release.set()
            await task
        assert len(sent) == size and set(sent) == {f"refusal{i}" for i in range(size)}, sent
        assert stream.status == (429 if phase == "before" else 200)
        _, frames = decode(stream.status, stream.received().decode())
        if phase == "before":
            detail = frames[0]["error"]
        else:
            events = [frame for frame in frames if frame["type"] != "codex.keepalive"]
            # The SDK contract synthesizes creation before a first-frame failure.
            expected = ["response.created", "response.failed"] if client == "v1" else ["response.failed"]
            assert [event["type"] for event in events] == expected
            detail = events[-1]["response"]["error"]
        assert await get_proxy_service_for_app(app_instance).drain_persistence_tasks(timeout_seconds=10)
        async with SessionLocal() as db:
            exhausted = await db.scalars(select(Account.id).where(Account.status == AccountStatus.RATE_LIMITED))
            assert set(exhausted) == accounts, "last refusal lost"
        expected_code = "insufficient_quota" if phase == "committed" and client == "codex" else "usage_limit_reached"
        assert detail.get("resets_at") == reset, "wrong subscription deadline"
        assert measured or "resets_at" not in detail, "fabricated reset"
        assert detail.get("code") == expected_code, "lost subscription classification"
        assert detail.get("type") == "usage_limit_reached"
    finally:
        release.set()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.parametrize("name", committed_bridge_paths())
async def test_committed_bridge_schedule(app_instance, async_client, monkeypatch, name):
    route, case = committed_bridge_paths()[name]
    url = NATIVE if route == "native" else "/v1/responses"
    await exercise_quota_followup(async_client, app_instance, monkeypatch, url, case, committed=True)
