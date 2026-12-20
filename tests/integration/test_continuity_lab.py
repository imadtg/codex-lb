"""The same scripted provider used by the standalone HTTP driver, at the real bridge boundary."""

import asyncio
import json
import time

import pytest

import app.modules.proxy.service as proxy
from app.core.clients.codex_version_snapshot import CODEX_VERSION
from app.dependencies import get_proxy_service_for_app
from scripts.continuity_lab import CASES, MARKER, Provider, decode, generate, play
from tests.integration.test_http_promotion_accounting import _key
from tests.integration.test_http_responses_bridge import (
    _cleanup_http_bridge_sessions,  # noqa: F401
    _client_reporting_committed_stream_failures,
    _FakeBridgeUpstreamWebSocket,
    _FakeUpstreamMessage,
    _import_account,
    _install_bridge_settings,
)

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("case", [*CASES, *range(5)])
async def test_conversation(async_client, app_instance, monkeypatch, case):
    provider = Provider(int(time.time()) + 3600)
    send = await make_bridge(async_client, app_instance, monkeypatch, provider)
    await play(generate(case, 6) if isinstance(case, int) else CASES[case], provider, send)


async def make_bridge(
    async_client, app_instance, monkeypatch, provider, *, before_reply=None, sockets=None, echo_turn=False
):
    _install_bridge_settings(monkeypatch, enabled=True)
    for account in ["lab-a", "lab-b"]:
        await _import_account(async_client, account, account + "@example.com")
    key = await _key(async_client, "lab")

    class Socket(_FakeBridgeUpstreamWebSocket):
        account: str

        async def send_text(self, text):
            self.sent_text.append(text)
            body = json.loads(text)
            _, events = provider.attempt(self.account, body, body.get("client_metadata", {}).get(MARKER) == "true")
            if before_reply is not None:
                await before_reply()
            for event in events:
                await self._messages.put(_FakeUpstreamMessage("text", text=json.dumps(event)))

        async def receive(self):
            frame = await super().receive()
            if provider.step == "late" and frame.text and json.loads(frame.text)["type"] == "response.failed":
                await asyncio.sleep(0.15)
            return frame

    async def fresh(self, target, **kwargs):
        return target

    async def connect(headers, token, account_id, **kwargs):
        socket = Socket()
        socket.account = account_id
        if sockets is not None:
            sockets.append(socket)
        return socket

    monkeypatch.setattr(proxy.ProxyService, "_ensure_fresh_with_budget", fresh)
    monkeypatch.setattr(proxy, "connect_responses_websocket", connect)

    tokens = {}

    async def send(body, *, thread="lab"):
        if echo_turn:
            tokens.setdefault(thread, f"established-{thread}")
        r = await async_client.post(
            "/backend-api/codex/responses",
            json=body,
            headers={
                "authorization": "Bearer " + key["key"],
                "session-id": thread,
                "thread-id": thread,
                **({"x-codex-turn-state": tokens[thread]} if thread in tokens else {}),
                "user-agent": f"codex_exec/{CODEX_VERSION}",
                "originator": "codex_cli_rs",
                "accept": "text/event-stream",
            },
        )
        assert await get_proxy_service_for_app(app_instance).drain_persistence_tasks(timeout_seconds=10)
        if echo_turn and r.status_code == 200:
            tokens[thread] = r.headers["x-codex-turn-state"]
        provider.reset_header = r.headers.get("x-codex-primary-reset-at")
        return decode(r.status_code, r.text)

    return send


async def test_native_unsafe_web_history_returns_owner_error(app_instance, monkeypatch):
    provider = Provider(int(time.time()) + 3600)
    async with _client_reporting_committed_stream_failures(app_instance) as client:
        send = await make_bridge(client, app_instance, monkeypatch, provider)

        async def check(body):
            status, events = await send(body)
            if provider.step == "bound":
                assert len(provider.attempts) == 1
                assert status == 502
                assert events[0]["error"]["code"] == "previous_response_owner_unavailable"
            return status, events

        await play(("web", "bound"), provider, check)
