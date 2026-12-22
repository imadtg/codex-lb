"""Drive real ASGI disconnects. HTTPX's buffered transport cannot expose this boundary."""

import asyncio
import json

import pytest
from sqlalchemy import select

import app.modules.proxy.service as proxy
from app.db.models import ApiKeyUsageReservation
from app.db.session import SessionLocal
from app.dependencies import get_proxy_service_for_app
from scripts.continuity_lab import decode
from scripts.virtual_lifecycle import stream_paths
from tests.integration.model_source_helpers import _AsgiStream
from tests.integration.test_downstream_continuity import (
    NATIVE,
    _cleanup_http_bridge_sessions,  # noqa: F401
    _FakeBridgeUpstreamWebSocket,
    _FakeUpstreamMessage,
    _import_account,
    _install_bridge_settings,
    _key,
)

pytestmark = pytest.mark.integration


class Client(_AsgiStream):
    def __init__(self, app, path, key, label, progress):
        self.label = label
        self.marker = "response.output_text.delta" if progress == "visible" else "response.created"
        self.disconnected = False
        thread = "peer" if label == "peer" else "main"
        payload = json.dumps(
            {
                "model": "gpt-5.4",
                "instructions": "Reply briefly.",
                "stream": True,
                "input": [{"role": "user", "content": label}],
                "prompt_cache_key": thread,
            }
        ).encode()
        headers = {
            "session_id": thread,
            "thread-id": thread,
            "authorization": "Bearer " + key,
            "user-agent": "codex_exec/0.179.0",
        }
        super().__init__(app, path, headers, payload, stall_response_start=progress == "headers" and label == "old")

    async def _receive(self):
        message = await super()._receive()
        if message["type"] == "http.disconnect":
            self.disconnected = True
        return message

    def check(self, completed):
        assert self.status == 200
        if self.stall_response_start:
            assert not completed and not self.received()
            return
        _, frames = decode(self.status, self.received().decode())
        events = [event for event in frames if event["type"] != "codex.keepalive"]
        expected = ["response.created"]
        if self.marker != "response.created":
            expected.append("response.output_text.delta")
            assert events[1]["delta"] == self.label, "cross-stream delta"
        if completed:
            expected.append("response.completed")
        assert [e["type"] for e in events] == expected, "lost or duplicated stream events"
        for event in events:
            if "response" in event:
                assert event["response"]["id"] == "resp_" + self.label, "wrong response owner"


@pytest.mark.parametrize("name", stream_paths())
async def test_stream_schedule(app_instance, async_client, monkeypatch, name):
    await exercise(app_instance, async_client, monkeypatch, name)


async def exercise(app_instance, async_client, monkeypatch, name):
    case = stream_paths()[name]
    _install_bridge_settings(monkeypatch, enabled=True)
    await _import_account(async_client, "stream", "stream@example.com")
    key = (await _key(async_client, "concurrency"))["key"]
    route = NATIVE if case.route == "native" else "/v1/responses"
    sent = []
    pending = {}

    class Socket(_FakeBridgeUpstreamWebSocket):
        async def send_text(self, text):
            label = json.loads(text)["input"][-1]["content"]
            if isinstance(label, list):
                label = label[0]["text"]
            sent.append(label)
            self.sent_text.append(text)
            rid = "resp_" + label
            response = dict(id=rid, object="response")

            def frame(kind, **data):
                return _FakeUpstreamMessage("text", text=json.dumps(dict(type="response." + kind, **data)))

            pending[label] = (
                self,
                frame(
                    "completed",
                    response={
                        **response,
                        "status": "completed",
                        "output": [],
                        "usage": {"input_tokens": 12, "output_tokens": 1, "total_tokens": 13},
                    },
                ),
            )
            self._messages.put_nowait(frame("created", response={**response, "status": "in_progress"}))
            if case.progress == "visible":
                self._messages.put_nowait(
                    frame("output_text.delta", delta=label, item_id="msg_" + label, output_index=0, content_index=0)
                )

    async def connect(*args, **kwargs):
        return Socket()

    async def fresh(self, target, **kwargs):
        return target

    monkeypatch.setattr(proxy.ProxyService, "_ensure_fresh_with_budget", fresh)
    monkeypatch.setattr(proxy, "connect_responses_websocket", connect)
    clients = {label: Client(app_instance, route, key, label, case.progress) for label in ("old", "peer", "new")}
    tasks = {}

    async def start(label):
        client = clients[label]
        task = tasks[label] = asyncio.create_task(client.run())
        if client.stall_response_start:
            await client.wait_for_response_start()
        else:
            await client.wait_for_text(client.marker)
        if task.done():
            await task
            pytest.fail(f"{label} ended before overlap, status {client.status}, dispatches {sent}")

    def deliver(label):
        socket, event = pending.pop(label)
        socket._messages.put_nowait(event)

    try:
        async with asyncio.timeout(20):
            await start("old")
            await start("peer")
            assert not tasks["old"].done()
            for step in case.steps:
                if step == "disconnect":
                    clients["old"].disconnect()
                    await tasks["old"]
                    assert clients["old"].disconnected
                    clients["old"].check(False)
                elif step == "return":
                    await start("new")
                    # Old frames must never become the new turn's terminal.
                    deliver("old")
                else:
                    label = "new" if step == "complete" else "peer"
                    deliver(label)
                    await tasks[label]
                    clients[label].check(True)
            assert sent == ["old", "peer", "new"], "duplicate dispatch"
            assert not pending
            service = get_proxy_service_for_app(app_instance)
            assert await service.drain_persistence_tasks(timeout_seconds=10)
            async with SessionLocal() as db:
                statuses = (await db.scalars(select(ApiKeyUsageReservation.status))).all()
                assert len(statuses) == 3 and "reserved" not in statuses, statuses
    finally:
        for task in tasks.values():
            task.cancel()
        await asyncio.gather(*tasks.values(), return_exceptions=True)
