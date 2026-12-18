"""Real Codex with isolated HOME, in-process proxy, fake accounts and no live upstream."""

import asyncio
import http.server
import json
import os
import queue
import socket
import subprocess
import threading
import time
from pathlib import Path

import pytest

import app.modules.proxy.service as proxy
from app.core.errors import openai_error
from app.dependencies import get_proxy_service_for_app
from tests.integration.test_downstream_continuity import (  # noqa: F401
    NATIVE,
    _cleanup_http_bridge_sessions,
    _client_reporting_committed_stream_failures,
    _FakeBridgeUpstreamWebSocket,
    _FakeUpstreamMessage,
    _import_account,
    _install_bridge_settings,
    _key,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("LAB_CODEX"), reason="explicit isolated Codex binary required"),
]


def run(srv, tmp, case):
    snapshots = []
    (tmp / "config.toml").write_text(f"""model_provider="lab"
model="gpt-6-luna"
[model_providers.lab]
name="lab"
base_url="http://127.0.0.1:{srv.server_port}/backend-api/codex"
wire_api="responses"
supports_websockets=false
env_key="LAB_KEY"
""")
    proc = subprocess.Popen(
        [os.environ["LAB_CODEX"], "app-server", "--listen", "stdio://"],
        cwd=tmp,
        env={
            "HOME": str(tmp),
            "CODEX_HOME": str(tmp),
            "LAB_KEY": "fake",
            "PATH": "/usr/bin:/bin",
            "TZ": "UTC",
            "LANG": "C.UTF-8",
            "CODEX_INTERNAL_ORIGINATOR_OVERRIDE": "T3 Code",
        },
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    q = queue.Queue()

    def reader():
        assert proc.stdout is not None
        for line in proc.stdout:
            q.put(json.loads(line))

    th = threading.Thread(target=reader, daemon=True)
    th.start()

    def rpc(method, params, i=None):
        assert proc.stdin is not None
        proc.stdin.write(json.dumps({"method": method, "params": params, **({"id": i} if i else {})}) + "\n")
        proc.stdin.flush()
        if i:
            while True:
                msg = q.get(timeout=45)
                if msg.get("method") == "account/rateLimits/updated":
                    snapshots.append(msg["params"]["rateLimits"])
                if msg.get("id") == i:
                    return msg["result"]

    try:
        rpc(
            "initialize",
            {
                "clientInfo": {"name": "T3 Code", "title": "T3 Code", "version": "0.1.17"},
                "capabilities": {"experimentalApi": True},
            },
            1,
        )
        rpc("initialized", {})
        tid = rpc(
            "thread/start", {"cwd": str(tmp), "ephemeral": True, "approvalPolicy": "never", "sandbox": "read-only"}, 2
        )["thread"]["id"]
        for i in range(3 if case == "handoff" else 2):
            rpc("turn/start", {"threadId": tid, "input": [{"type": "text", "text": "Say OK."}]}, 3 + i)
            while True:
                msg = q.get(timeout=45)
                if msg.get("method") == "account/rateLimits/updated":
                    snapshots.append(msg["params"]["rateLimits"])
                if msg.get("method") == "turn/completed":
                    turn = msg["params"]["turn"]
                    err = turn.get("error") or {}
                    print(
                        "turn",
                        i,
                        turn["status"],
                        err.get("codexErrorInfo"),
                        "reset hint",
                        "try again at" in err.get("message", "").lower(),
                        flush=True,
                    )
                    if i == 0 or (i == 1 and case == "handoff"):
                        assert turn["status"] == "completed"
                    else:
                        return err, snapshots
                    break
    finally:
        proc.terminate()
        try:
            proc.wait(4)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        th.join(3)


@pytest.mark.parametrize("case", ["single", "spare", "accepted", "delayed", "visible", "handoff", "disconnect"])
async def test_current_client(async_client, app_instance, monkeypatch, tmp_path, case):
    def blocked(*a, **kw):
        raise AssertionError("No live connections")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    _install_bridge_settings(monkeypatch, enabled=True)
    for i in range(1 if case == "single" else 2):
        await _import_account(async_client, f"lab{i}", f"lab{i}@example.com")
    key = await _key(async_client, "test")
    seen = []
    posts = []

    class WS(_FakeBridgeUpstreamWebSocket):
        account: str

        async def send_text(self, text):
            seen.append(self.account)
            if case == "handoff" and len(seen) == 4:
                prev = json.loads(text)["previous_response_id"]
                err = openai_error(
                    "previous_response_not_found",
                    f"Previous response with id '{prev}' not found.",
                    error_type="invalid_request_error",
                )
                err["error"]["param"] = "previous_response_id"
                await self._messages.put(
                    _FakeUpstreamMessage("text", text=json.dumps({"type": "error", "status": 400, **err}))
                )
                return
            if case == "disconnect" or len(seen) == 1 or (case in ("handoff", "spare") and seen[-1] != seen[0]):
                await super().send_text(text)
                created = await self._messages.get()
                frame_text = (await self._messages.get()).text
                assert frame_text is not None
                done = json.loads(frame_text)
                item = done["response"]["output"][0]
                item.update(id="msg_lab", phase="final_answer", status="completed")
                item.update(metadata={}, internal_chat_message_metadata_passthrough={"turn_id": "test"})
                item["content"][0].update(annotations=[], logprobs=[])
                await self._messages.put(created)
                for frame in [
                    {
                        "type": "response.output_item.added",
                        "output_index": 0,
                        "item": {**item, "content": [], "status": "in_progress"},
                    },
                    {
                        "type": "response.content_part.added",
                        "item_id": "msg_lab",
                        "output_index": 0,
                        "content_index": 0,
                        "part": {"type": "output_text", "text": ""},
                    },
                    {
                        "type": "response.output_text.delta",
                        "item_id": "msg_lab",
                        "output_index": 0,
                        "content_index": 0,
                        "delta": item["content"][0]["text"],
                    },
                    {"type": "response.output_item.done", "output_index": 0, "item": item},
                    done,
                ]:
                    await self._messages.put(_FakeUpstreamMessage("text", text=json.dumps(frame)))
                return
            self.sent_text.append(text)
            if case in ("accepted", "delayed", "visible"):
                await self._messages.put(
                    _FakeUpstreamMessage(
                        "text",
                        text=json.dumps(
                            {"type": "response.created", "response": {"id": "resp_accepted", "status": "in_progress"}}
                        ),
                    )
                )
            if case == "visible":
                frame = {
                    "type": "response.output_text.delta",
                    "item_id": "msg_early",
                    "output_index": 0,
                    "content_index": 0,
                    "delta": "partial",
                }
                await self._messages.put(_FakeUpstreamMessage("text", text=json.dumps(frame)))
            err = openai_error(
                "usage_limit_reached",
                "Window exhausted",
                error_type="usage_limit_reached",
                resets_at=int(time.time()) + 3600,
            )
            await self._messages.put(
                _FakeUpstreamMessage("text", text=json.dumps({"type": "error", "status": 429, **err}))
            )

        async def receive(self):
            frame = await super().receive()
            if case == "delayed" and frame.text and json.loads(frame.text)["type"] == "error":
                await asyncio.sleep(0.15)
            return frame

    async def connect(headers, token, account_id, **kwargs):
        ws = WS("resp_" + account_id + "_" + str(len(seen)))
        ws.account = account_id
        return ws

    async def fresh(self, target, **kwargs):
        return target

    monkeypatch.setattr(proxy.ProxyService, "_ensure_fresh_with_budget", fresh)
    monkeypatch.setattr(proxy, "connect_responses_websocket", connect)
    loop = asyncio.get_running_loop()

    class Relay(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:
            pass

        def do_GET(self):
            self.send_error(404)

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("content-length", 0)))
            if not self.path.split("?")[0].endswith("/responses"):
                return self.send_error(404)
            if case == "disconnect" and posts == [200]:
                # Close before submitting the turn. The client owns the retry.
                posts.append(None)
                self.close_connection = True
                return
            headers = {
                k: v
                for k, v in self.headers.items()
                if k.lower() not in ("authorization", "host", "content-length", "connection", "accept-encoding")
            }
            headers["Authorization"] = "Bearer " + key["key"]
            r = asyncio.run_coroutine_threadsafe(client.post(NATIVE, content=body, headers=headers), loop).result(34)
            posts.append(r.status_code)
            self.send_response(r.status_code)
            for k, v in r.headers.items():
                if k.lower().startswith("x-codex-") or k.lower() in ("content-type", "retry-after"):
                    self.send_header(k, v)
            self.send_header("Content-Length", str(len(r.content)))
            self.end_headers()
            self.wfile.write(r.content)

    async with _client_reporting_committed_stream_failures(app_instance) as client:
        with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Relay) as srv:
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                err, snapshots = await asyncio.to_thread(run, srv, tmp_path, case)
            finally:
                await asyncio.to_thread(srv.shutdown)
                th.join()
                print(case, posts, seen, flush=True)
    assert await get_proxy_service_for_app(app_instance).drain_persistence_tasks(timeout_seconds=10)
    if case == "handoff":
        assert posts == [200] * 3 and not err
        assert len(seen) == 5 and seen[0] == seen[1] != seen[2] == seen[3] == seen[4]
        return
    if case == "disconnect":
        assert posts == [200, None, 200] and not err
        assert len(seen) == 2 and seen[0] == seen[1]
        return
    assert posts == [200, 429 if case == "single" else 200]
    if case == "spare":
        assert not err and len(seen) == 3 and seen[0] != seen[-1]
    else:
        assert len(seen) == 2 and err["codexErrorInfo"] == "usageLimitExceeded"
        if case == "single":
            assert "try again at" in err["message"].lower()

    if case in ("accepted", "delayed", "visible"):
        assert any((w.get("primary") or {}).get("usedPercent") == 100 for w in snapshots)
    if os.getenv("LAB_T3"):
        subprocess.run(
            [
                os.environ["LAB_BUN"],
                str(Path(__file__).parents[2] / "scripts/check_t3_recovery.ts"),
                os.environ["LAB_T3"],
            ],
            input=json.dumps({"case": case, "snapshots": snapshots, "error": err}),
            text=True,
            check=True,
            timeout=15,
        )
