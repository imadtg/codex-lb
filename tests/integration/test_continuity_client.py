"""Real Codex with isolated HOME, in-process proxy, fake accounts and no live upstream."""

import asyncio
import base64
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
from app.db.models import Account, AccountStatus
from app.db.session import SessionLocal
from app.dependencies import get_proxy_service_for_app
from app.modules.proxy.account_cache import get_account_selection_cache
from app.modules.usage.repository import UsageRepository
from scripts.virtual_lifecycle import client_paths, pool_paths, transfer_paths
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
    command = [os.environ["LAB_CODEX"], "app-server", "--listen", "stdio://"]
    extra = {}
    if case.startswith("turn-reset"):
        import sys

        command = [sys.executable, str(Path(__file__).parents[2] / "scripts/codex_turn_reset.py"), *command[1:]]
        (tmp / "test-key").write_text("fake")
        config = tmp / "config.toml"
        config.write_text(
            config.read_text().replace(
                'env_key="LAB_KEY"',
                'requires_openai_auth=false\n[model_providers.lab.auth]\ncommand="/usr/bin/echo"\nargs=["fake"]',
            )
        )
        extra = {
            "LB_CODEX_BINARY": os.environ["LAB_CODEX"],
            "LB_RESET_BASE_URL": f"http://127.0.0.1:{srv.server_port}/backend-api/codex",
            "LB_RESET_KEY_FILE": str(tmp / "test-key"),
            "LB_RESET_PROVIDER": "lab",
        }
    proc = subprocess.Popen(
        command,
        cwd=tmp,
        env={
            **extra,
            "GIT_ALLOW_PROTOCOL": "file",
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
                "clientInfo": {"name": "T3 Code", "title": "T3 Code", "version": "0.1.18"},
                "capabilities": {"experimentalApi": True},
            },
            1,
        )
        rpc("initialized", {})
        tid = rpc(
            "thread/start", {"cwd": str(tmp), "ephemeral": True, "approvalPolicy": "never", "sandbox": "read-only"}, 2
        )["thread"]["id"]
        for i in range(3 if case in ("handoff", "turn-reset-retry") else 2):
            inputs = [{"type": "text", "text": "Say OK."}]
            if case == "turn-reset-retry" and i == 2:
                image = tmp / "retry.png"
                image.write_bytes(
                    base64.b64decode(
                        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
                    )
                )
                inputs.append({"type": "localImage", "path": str(image)})
            rpc("turn/start", {"threadId": tid, "input": inputs}, 3 + i)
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
                    elif case == "turn-reset-retry" and i == 1:
                        assert err["codexErrorInfo"] == "usageLimitExceeded" and "Try again at" in err["message"]
                        snapshots.clear()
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


@pytest.mark.parametrize(
    "case",
    [
        "single",
        *client_paths(),
        *transfer_paths(),
        *pool_paths(),
        "stock-owner",
        "stock-silent",
        "stock-schedule",
        "stock-schedule-restart",
        "spare",
        "accepted",
        "delayed",
        "visible",
        "turn-reset",
        "turn-reset-immediate",
        "turn-reset-retry",
        "handoff",
        "disconnect",
    ],
)
async def test_current_client(async_client, app_instance, monkeypatch, tmp_path, case, request):
    if case.startswith("stock-") and not os.getenv("LAB_SERVER"):
        pytest.skip("packaged lab server required")

    def blocked(*a, **kw):
        raise AssertionError("No live connections")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    _install_bridge_settings(monkeypatch, enabled=True)
    path = client_paths().get(case)
    transfer = transfer_paths().get(case)
    pool = pool_paths().get(case, ())
    # Exercise resets at the start, middle and end of a displayed minute.
    minute = int(time.time()) // 60 * 60
    openings = tuple(minute + delay * 60 + seconds if delay else 0 for delay, seconds in zip(pool, (0, 17, 59)))
    public_resets = []
    completes = bool(transfer) or 0 in pool
    attempts = []
    deliveries = []
    turn_reset = case.startswith("stock-") and os.getenv("LAB_TURN_RESET") == "1"
    delivered = asyncio.Event()
    committed = asyncio.Event()
    release_order = []
    if path and path.progress == "silent" and path.committed:
        from app.modules.proxy import api
        from tests.integration.test_http_responses_bridge import (
            _install_proxy_settings,
            _make_app_settings,
            _make_dashboard_settings,
        )

        settings = _make_app_settings(enabled=True)
        settings.sse_keepalive_interval_seconds = 1
        monkeypatch.setattr(api, "get_settings", lambda: settings)
        dashboard = _make_dashboard_settings()
        dashboard.sse_keepalive_interval_seconds = 1
        _install_proxy_settings(monkeypatch, app_settings=settings, dashboard_settings=dashboard)

    accounts = []
    single = case == "single" or (case.startswith("stock-") and case != "stock-owner" and not transfer)
    for i in range(len(pool) or (1 if single else 2)):
        accounts.append(await _import_account(async_client, f"lab{i}", f"lab{i}@example.com"))

    async def exhaust_pool():
        reset = int(time.time()) + 3600
        # Simulate the usage refresh between the late refusal and the image retry.
        revoked = await _import_account(async_client, "revoked", "revoked@example.com", plan_type="free")
        async with SessionLocal() as session:
            blocked_account = await session.get(Account, revoked)
            assert blocked_account is not None
            blocked_account.status = AccountStatus.REAUTH_REQUIRED
            blocked_account.deactivation_reason = "Authentication token revoked - re-login required"
            for account_id in accounts:
                row = await session.get(Account, account_id)
                assert row is not None
                row.status = AccountStatus.RATE_LIMITED
                row.reset_at = reset
                await UsageRepository(session).add_entry(
                    account_id=account_id,
                    used_percent=100.0,
                    window="primary",
                    reset_at=row.reset_at,
                    window_minutes=300,
                )
        get_account_selection_cache().invalidate()
        return reset

    key = await _key(async_client, "test")
    if turn_reset or case.startswith("turn-reset"):

        async def unexpected_wait(*args, **kwargs):
            pytest.fail("subscribed native turns must not wait for quota after creation")

        monkeypatch.setattr("app.modules.proxy.api._probe_codex_quota_prefix", unexpected_wait)
    seen = []
    posts = []
    reads = []
    reset_headers = []

    refusals = []
    deadlines = []
    terminal_resets = []
    due = []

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
            if case.startswith("stock-"):
                # T3 can also issue background title or summary requests.
                last = json.loads(text)["input"][-1]
                succeed = "Say OK again." not in json.dumps(last)
                if (transfer or pool) and not succeed:
                    attempts.append((self.account, json.loads(text)))
                    succeed = openings[len(attempts) - 1] == 0 if pool else len(attempts) > 1
                if not succeed:
                    refusals.append(self.account)
                if "Continue where you left off." in json.dumps(last):
                    due.append(time.time())
            else:
                succeed = (
                    case == "disconnect" or len(seen) == 1 or (case in ("handoff", "spare") and seen[-1] != seen[0])
                )
            if succeed:
                await super().send_text(text)
                created = await self._messages.get()
                frame_text = (await self._messages.get()).text
                assert frame_text is not None
                done = json.loads(frame_text)
                item = done["response"]["output"][0]
                item.update(id="msg_" + done["response"]["id"], phase="final_answer", status="completed")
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
                        "item_id": item["id"],
                        "output_index": 0,
                        "content_index": 0,
                        "part": {"type": "output_text", "text": ""},
                    },
                    {
                        "type": "response.output_text.delta",
                        "item_id": item["id"],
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
            if (path and path.progress != "silent") or case in (
                "accepted",
                "delayed",
                "visible",
                "turn-reset",
                "turn-reset-immediate",
                "turn-reset-retry",
            ):
                await self._messages.put(
                    _FakeUpstreamMessage(
                        "text",
                        text=json.dumps(
                            {"type": "response.created", "response": {"id": "resp_accepted", "status": "in_progress"}}
                        ),
                    )
                )
            if (path and path.progress == "visible") or case in ("visible", "turn-reset", "turn-reset-retry"):
                frame = {
                    "type": "response.output_text.delta",
                    "item_id": "msg_early",
                    "output_index": 0,
                    "content_index": 0,
                    "delta": "partial",
                }
                await self._messages.put(_FakeUpstreamMessage("text", text=json.dumps(frame)))
            reset = int(time.time()) + (20 if case.startswith("stock-schedule") else 3600)
            if pool:
                reset = openings[len(attempts) - 1]
            if case.startswith("stock-"):
                deadlines.append(reset)
            err = openai_error(
                "usage_limit_reached",
                "Window exhausted",
                error_type="usage_limit_reached",
                resets_at=reset,
            )
            await self._messages.put(
                _FakeUpstreamMessage("text", text=json.dumps({"type": "error", "status": 429, **err}))
            )

        async def receive(self):
            frame = await super().receive()
            if path and path.committed and frame.text and json.loads(frame.text)["type"] == "error":
                await asyncio.wait_for(delivered.wait(), timeout=25)
            if path and frame.text and json.loads(frame.text)["type"] == "error":
                release_order.append(committed.is_set())
            if case == "stock-silent" and frame.text and json.loads(frame.text)["type"] == "error":
                await asyncio.sleep(5)
            if case == "delayed" and frame.text and json.loads(frame.text)["type"] == "error":
                await asyncio.sleep(0.15)
            if case in ("turn-reset", "turn-reset-retry") and frame.text and json.loads(frame.text)["type"] == "error":
                await asyncio.sleep(0.65)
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
            if self.path != "/backend-api/codex/turn-reset" or self.headers.get("Authorization") != "Bearer fake":
                return self.send_error(404)
            headers = {k: v for k, v in self.headers.items() if k.lower().startswith("x-codex-lb-")}
            headers["Authorization"] = "Bearer " + key["key"]
            response = asyncio.run_coroutine_threadsafe(client.get(self.path, headers=headers), loop).result(5)
            reads.append(response.status_code)
            self.send_response(response.status_code)
            self.send_header("Content-Length", str(len(response.content)))
            self.end_headers()
            self.wfile.write(response.content)

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("content-length", 0)))
            if not self.path.split("?")[0].endswith("/responses"):
                return self.send_error(404)
            if transfer and b"Say OK again." in body:
                deliveries.append(json.loads(body)["input"][-1])
                if transfer[0] and len(deliveries) == 1:
                    self.close_connection = True
                    return
            if case == "disconnect" and posts == [200]:
                # Close before submitting the turn. The client owns the retry.
                posts.append(None)
                self.close_connection = True
                return
            if case == "turn-reset-retry" and len(posts) == 2:
                assert b"input_image" in body
                asyncio.run_coroutine_threadsafe(exhaust_pool(), loop).result(12)
            if case == "stock-owner" and b"Say OK again." in body:
                # Alter only the earlier user prompt at the relay. The official
                # client still owns the turn token, error parsing and retry.
                assert b"Say OK." in body and not deadlines
                body = body.replace(b"Say OK.", b"Rewritten.", 1)
                deadlines.append(asyncio.run_coroutine_threadsafe(exhaust_pool(), loop).result(15))
            headers = {
                k: v
                for k, v in self.headers.items()
                if k.lower() not in ("authorization", "host", "content-length", "connection", "accept-encoding")
            }
            headers["Authorization"] = "Bearer " + key["key"]
            r = asyncio.run_coroutine_threadsafe(client.post(NATIVE, content=body, headers=headers), loop).result(34)
            if pool and b"Say OK again." in body and r.status_code == 429:
                public_resets.append(r.json()["error"].get("resets_at"))
            if path and b"Say OK again." in body:
                from scripts.continuity_lab import decode

                for frame in decode(r.status_code, r.text)[1]:
                    if frame["type"] == "response.failed":
                        detail = frame["response"]["error"]
                        terminal_resets.append((detail["type"], detail["code"], detail.get("resets_at")))
            posts.append(r.status_code)
            reset_headers.append(r.headers.get("x-codex-primary-reset-at"))
            self.send_response(r.status_code)
            for k, v in r.headers.items():
                if k.lower().startswith("x-codex-") or k.lower() in ("content-type", "retry-after"):
                    self.send_header(k, v)
            self.send_header("Content-Length", str(len(r.content)))
            self.end_headers()
            self.wfile.write(r.content)

    async def observe(scope, receive, send):
        # Only the target request may unlock its provider. Title generation
        # and the first successful turn can also commit headers.
        target = False

        async def incoming():
            nonlocal target
            message = await receive()
            target |= b"Say OK again." in message.get("body", b"")
            return message

        async def outgoing(message):
            await send(message)
            if path and target and message["type"] == "http.response.start":
                committed.set()
                if path.progress == "silent":
                    delivered.set()
            if path and target and path.progress != "silent" and message["type"] == "http.response.body":
                marker = {"created": b"response.created", "visible": b"response.output_text.delta"}[path.progress]
                if marker in message["body"]:
                    delivered.set()

        await app_instance(scope, incoming, outgoing)

    async with _client_reporting_committed_stream_failures(observe) as client:
        with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Relay) as srv:
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                if case.startswith("stock-"):
                    from tests.integration.stock_t3 import stock_t3

                    failure, observed_ms = await asyncio.to_thread(
                        stock_t3,
                        srv,
                        tmp_path,
                        case,
                        restart=transfer[1] if transfer else bool(path and path.restart),
                        turn_reset=turn_reset,
                        completes=completes,
                    )
                else:
                    err, snapshots = await asyncio.to_thread(run, srv, tmp_path, case)
            finally:
                await asyncio.to_thread(srv.shutdown)
                th.join()
                print(case, posts, seen, "reset headers", [bool(h) for h in reset_headers], flush=True)
    if case.startswith("stock-"):
        if not completes:
            from datetime import datetime

            assert deadlines, "missing provider deadline"
            expected = min(openings) if pool else deadlines[0]
            if terminal_resets:
                request.node.user_properties.append(("stream_reset_matches", str(terminal_resets[0][2] == expected)))
            reset_at = failure.get("resetAt")
            print(case, "T3 reset present", bool(reset_at), "scheduled dispatches", len(due))
            if os.getenv("LAB_T3"):
                subprocess.run(
                    [
                        os.environ["LAB_BUN"],
                        str(Path(__file__).parents[2] / "scripts/check_t3_recovery.ts"),
                        os.environ["LAB_T3"],
                    ],
                    input=json.dumps({"case": case, "projection": failure, "observedMs": observed_ms}),
                    text=True,
                    check=True,
                    timeout=15,
                )
            assert reset_at, "stock T3 failed to expose the resume deadline"
            actual = datetime.fromisoformat(reset_at).timestamp()
            # Codex can send only text. T3 schedules the first minute past the printed one.
            assert actual in (expected, (expected // 60 + 1) * 60), "T3 selected the wrong reset"
            if case.startswith("stock-schedule"):
                assert len(due) == 1 and due[0] >= actual, "incorrect T3 resume dispatch"
        request.node.user_properties.append(("client_outcome", "passed"))

    assert await get_proxy_service_for_app(app_instance).drain_persistence_tasks(timeout_seconds=10)
    if pool:
        assert len(attempts) == len({account for account, _ in attempts}) == len(pool)
        assert deadlines == [opening for opening in openings if opening]
    if completes:
        if transfer:
            assert len(deliveries) == 1 + int(transfer[0]) and deliveries[0] == deliveries[-1]
            assert len(attempts) == 2 and attempts[0][0] != attempts[1][0]
        assert refusals == [account for account, _ in attempts[:-1]]
        replacement = attempts[-1][1]
        assert not replacement.get("previous_response_id")
        messages = [m for m in replacement["input"] if m.get("role") in ("user", "assistant")]
        assert [m["role"] for m in messages[-3:]] == ["user", "assistant", "user"]
        assert [part["text"] for part in messages[-2]["content"]] == ["OK"]
        assert "Say OK." in json.dumps(messages[-3]) and "Say OK again." in json.dumps(messages[-1])
        assert not reads and not failure
        return
    if case.startswith("stock-"):
        if case == "stock-owner":
            assert not refusals and posts.count(429) == 1 and 502 not in posts
        else:
            assert len(refusals) == (len(pool) or 1)
        assert len(deadlines) == (len(pool) or 1)
        assert reads == ([200] if turn_reset and terminal_resets else [])
        if case == "stock-silent":
            assert posts.count(429) == 1, "committed before the first heartbeat"
        if path:
            assert release_order == [path.committed], "missed HTTP commitment boundary"
        if path and path.progress == "silent" and not path.committed:
            assert posts.count(429) == 1
        elif path:
            assert delivered.is_set()
            assert [(kind, code) for kind, code, _ in terminal_resets] == [
                ("usage_limit_reached", "insufficient_quota")
            ]
        if terminal_resets:
            assert terminal_resets[0][2] == expected, "terminal stream lost the measured reset"
        if pool:
            assert public_resets == [expected], "proxy selected the wrong pool reset"
        return
    if case == "handoff":
        assert posts == [200] * 3 and not err
        assert len(seen) == 5 and seen[0] == seen[1] != seen[2] == seen[3] == seen[4]
        return
    if case == "disconnect":
        assert posts == [200, None, 200] and not err
        assert len(seen) == 2 and seen[0] == seen[1]
        return
    if case == "turn-reset-retry":
        assert posts == [200, 200, 429]
    else:
        assert posts == [200, 429 if case == "single" else 200]
    if case == "spare":
        assert not err and len(seen) == 3 and seen[0] != seen[-1]
    else:
        assert len(seen) == 2 and err["codexErrorInfo"] == "usageLimitExceeded"
        if case == "single":
            assert "try again at" in err["message"].lower()

    if case in ("accepted", "delayed", "visible"):
        assert any((w.get("primary") or {}).get("usedPercent") == 100 for w in snapshots)
    if case.startswith("turn-reset"):
        assert reads[:1] == [200] and reset_headers[:2] == [None, None]
        assert "Try again at" in err["message"]
        if case != "turn-reset-retry":
            assert reads == [200]
            assert not any((w.get("primary") or {}).get("usedPercent") == 100 for w in snapshots)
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
