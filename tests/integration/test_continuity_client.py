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
from contextlib import nullcontext
from pathlib import Path

import pytest

import app.modules.proxy.service as proxy
from app.core.errors import openai_error
from app.db.models import Account, AccountStatus
from app.db.session import SessionLocal
from app.dependencies import get_proxy_service_for_app
from app.modules.proxy.account_cache import get_account_selection_cache
from app.modules.usage.repository import UsageRepository
from scripts.paired_continuity import Outcome, compare, simulate
from scripts.virtual_lifecycle import client_paths, journeys, paired_plans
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
    pytest.mark.skipif(
        not os.getenv("LAB_CODEX") and os.getenv("LAB_DRIVER") not in ("native", "v1"),
        reason="explicit isolated Codex binary required",
    ),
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


PLANS = journeys()
PLANS.update(paired_plans(map(int, os.getenv("LAB_TRACE_SEEDS", "").split())))


def history(items, *, delta=False):
    """Read only the synthetic portion. Retain exact text for the local wire check."""
    result = []
    for item in items:
        kind = item.get("type", "message")
        if kind in ("function_call", "function_call_output"):
            result.append((kind, item["call_id"], item.get("name"), item.get("arguments"), item.get("output")))
        elif kind == "message":
            parts = tuple(part.get("text") for part in item["content"])
            if delta or result or (item["role"] == "user" and "Say OK." in str(parts)):
                result.append((item["role"], *parts))
    return result


def labels(messages):
    """Unknown data is a mismatch. Do not put client text in comparison reports."""
    events = []
    for role, *parts in messages:
        if role == "function_call" and parts[:2] == ["call_plan", "update_plan"]:
            events.append("call")
        elif role == "function_call_output" and parts[0] == "call_plan" and parts[-1] == "Plan updated":
            events.append("result")
        elif role == "assistant" and parts == ["OK"]:
            events.append("answer")
        elif role == "developer" and parts == ["Retain context."]:
            events.append("update")
        elif role == "user" and len(parts) == 1:
            text = parts[0].splitlines()[-1]
            keys = {"Say OK.": "start", "Say OK again.": "request", "Continue where you left off.": "continue"}
            if text.startswith("Warmup ") and text[7:-1].isdigit():
                keys[text] = "warm-" + text[7:-1]
            events.append(keys.get(text, "unexpected"))
        else:
            events.append("unexpected")
    return tuple(events)


PLAN_ARGS = json.dumps({"plan": [{"step": "Verify synthetic input", "status": "completed"}]})


async def emit_plan(ws):
    """Ask real Codex to perform just a local plan update. No shell or external tools."""
    item = {
        "type": "function_call",
        "name": "update_plan",
        "call_id": "call_plan",
        "id": "fc_demo",
        "arguments": PLAN_ARGS,
        "status": "completed",
    }
    for event in [
        {"type": "response.created", "response": {"id": "resp_plan", "status": "in_progress"}},
        {
            "type": "response.output_item.added",
            "output_index": 0,
            "item": dict(item, status="in_progress", arguments=""),
        },
        {
            "type": "response.function_call_arguments.delta",
            "output_index": 0,
            "item_id": "fc_demo",
            "delta": item["arguments"],
        },
        {"type": "response.output_item.done", "output_index": 0, "item": item},
        {
            "type": "response.completed",
            "response": {
                "id": "resp_plan",
                "object": "response",
                "status": "completed",
                "output": [item],
                "usage": {"input_tokens": 10, "output_tokens": 1, "total_tokens": 11},
            },
        },
    ]:
        await ws._messages.put(_FakeUpstreamMessage("text", text=json.dumps(event)))


@pytest.fixture(scope="session")
def client_batch(tmp_path_factory):
    if not os.getenv("LAB_REUSE"):
        yield None
        return
    from tests.integration.client_acceleration import ClientBatch

    batch = ClientBatch(tmp_path_factory.mktemp("batch"))
    # Hold the listening socket throughout the batch. No other process can
    # claim a live client's endpoint between isolated proxy fixtures.
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), http.server.BaseHTTPRequestHandler) as listener:
        batch.listener = listener
        try:
            yield batch
        finally:
            batch.close()


@pytest.fixture(scope="session")
def client_snapshot(tmp_path_factory):
    if os.getenv("LAB_ACCELERATE") == "1" and not os.getenv("LAB_REUSE"):
        from tests.integration.client_acceleration import ProjectSnapshot

        return ProjectSnapshot(tmp_path_factory.mktemp("template"))
    return None


@pytest.mark.parametrize(
    "case",
    [
        "single",
        *client_paths(),
        *PLANS,
        "stock-owner",
        "stock-silent",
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
async def test_current_client(
    async_client, app_instance, monkeypatch, tmp_path, case, request, client_snapshot, client_batch
):
    driver = os.getenv("LAB_DRIVER", "packaged")
    synthetic = driver in ("native", "v1")
    if case.startswith("stock-") and not synthetic and not os.getenv("LAB_SERVER"):
        pytest.skip("packaged lab server required")

    def blocked(*a, **kw):
        raise AssertionError("No live connections")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    _install_bridge_settings(monkeypatch, enabled=True)
    path = client_paths().get(case)
    plan = PLANS.get(case)
    pool = plan.delays if plan else ()
    followup = plan.followup if plan else ()
    scheduled = bool(plan and plan.scheduled)
    observations = {}
    prediction = simulate(plan) if plan else None
    if fault := os.getenv("LAB_BRANCH"):
        assert plan
        # Compute the prediction before altering the proxy. Only actual route
        # or client outcomes may earn detection credit in this process.
        import sys

        from scripts.challenge_equivalence import inventory, mutant

        module, name, index, _ = next(site for site in inventory(branches=True) if site[-1] == fault)

        def hit():
            request.node.user_properties.append(("branch_reached", "1"))
            return True

        original = getattr(module, name)
        replacement = mutant(module, name, index, hit)
        for path_name, target in tuple(sys.modules.items()):
            if target is not None and path_name.startswith("app."):
                for alias, value in tuple(vars(target).items()):
                    if value is original:
                        monkeypatch.setattr(target, alias, replacement)
    started = 0
    openings = ()
    public_resets = []
    completes = bool(plan and not scheduled)
    attempts = []
    tool_results = []
    accepted = {}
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
    single = case == "single" or (case.startswith("stock-") and case != "stock-owner")
    for i in range(len(pool) or (1 if single else 2)):
        accounts.append(await _import_account(async_client, f"lab{i}", f"lab{i}@example.com"))

    refresh = None
    polls = []
    if plan and plan.refresh_during_quota:
        from tests.integration.continuity_environment import catalog_poll

        await _import_account(async_client, "unrelated", "unrelated@example.com", plan_type="free")
        refresh = catalog_poll(monkeypatch, "gpt-6-luna")
        assert await refresh() == {"plus", "free"}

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
    submissions = []

    class WS(_FakeBridgeUpstreamWebSocket):
        account: str
        latency = 0.0

        async def send_text(self, text):
            nonlocal openings, started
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
                wire = json.loads(text)
                last = wire["input"][-1]
                if synthetic:
                    # Structural evidence only. Never store the synthetic text or turn tokens.
                    anchor = wire.get("previous_response_id")
                    prior = accepted.get(anchor, (None, []))[1]
                    request.node.user_properties.append(
                        (
                            "wire_shape",
                            json.dumps(
                                {
                                    "account": list(dict.fromkeys(seen)).index(self.account),
                                    "anchor": bool(anchor),
                                    "prefix": labels(prior),
                                    "input": labels(history(wire["input"], delta=True)),
                                }
                            ),
                        )
                    )
                succeed = "Say OK again." not in json.dumps(last)
                if plan and plan.tool and "Say OK." in json.dumps(last):
                    accepted["resp_plan"] = (self.account, history(wire["input"]))
                    await emit_plan(self)
                    return
                if last.get("type") == "function_call_output":
                    tool_results.append(last)
                if plan and not succeed:
                    if pool and not attempts:
                        started = int(time.time())
                        openings = tuple(started + delay if delay else 0 for delay in pool)
                        observations["opening"] = min(openings)
                    attempts.append((self.account, wire))
                    self.latency = plan.provider_delay(len(attempts))
                    succeed = openings[len(attempts) - 1] == 0
                if not succeed:
                    refusals.append(self.account)
                if "Continue where you left off." in json.dumps(last):
                    due.append((time.time(), self.account, wire))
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
                if plan:
                    prefix = []
                    anchor = wire.get("previous_response_id")
                    if anchor:
                        owner, prefix = accepted[anchor]
                        assert owner == self.account, "replacement inherited the old owner's response"
                    if last.get("type") == "function_call_output":
                        prefix = [*prefix, ("function_call", "call_plan", "update_plan", PLAN_ARGS, None)]
                    retained = [*prefix, *history(wire["input"], delta=bool(anchor)), ("assistant", "OK")]
                    accepted[done["response"]["id"]] = (self.account, retained)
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
            reset = int(time.time()) + 3600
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
            # Delay delivery of the first provider frame, never the submission
            # itself or every subsequent chunk of a successful response.
            if self.latency:
                delay, self.latency = self.latency, 0.0
                await asyncio.sleep(delay)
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

    def replay_prefix(requests):
        turn_states = {}
        for index, (body, prior_headers, prior, original_token) in enumerate(requests):
            headers = {**prior_headers, "Authorization": "Bearer " + key["key"]}
            for name in prior_headers:
                if name.lower() == "x-codex-turn-state":
                    headers[name] = turn_states[prior_headers[name]]
            response = asyncio.run_coroutine_threadsafe(
                client.post(NATIVE, content=body, headers=headers),
                loop,
            ).result(34)
            if response.status_code != 200:
                raise AssertionError(
                    ("prefix replay failed", index, response.status_code, response.json()["error"]["code"])
                )
            if original_token:
                turn_states[original_token] = response.headers["x-codex-turn-state"]
            assert accepted == prior, "prefix replay diverged"
            assert asyncio.run_coroutine_threadsafe(
                get_proxy_service_for_app(app_instance).drain_persistence_tasks(timeout_seconds=5), loop
            ).result(8)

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
            if client_batch and client_batch.marker.encode() not in body:
                client_batch.failed = True
                return self.send_error(409)
            if "update" in followup and b"Say OK again." in body:
                # Only the environment update is synthetic. Codex builds the
                # history and T3 decides when and how to resume the request.
                data = json.loads(body)
                before = "Say OK again." if followup[0] == "update" else "Continue where you left off."
                for i, item in enumerate(data["input"]):
                    if before in json.dumps(item):
                        data["input"].insert(
                            i,
                            {
                                "type": "message",
                                "role": "developer",
                                "content": [{"type": "input_text", "text": "Retain context."}],
                            },
                        )
                        body = json.dumps(data).encode()
                        break
            if followup and b"Say OK again." in body:
                submissions.append(json.loads(body)["input"])
                if plan and plan.drop and len(submissions) == 1:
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
            if client_batch and plan and plan.restart == "before" and b"Say OK again." not in body:
                saved = {k: v for k, v in headers.items() if k.lower() != "authorization"}
                client_batch.requests.append((body, saved, accepted.copy(), r.headers.get("x-codex-turn-state")))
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
        arrival = time.monotonic()
        wire_status = {}

        async def incoming():
            nonlocal target
            message = await receive()
            target |= b"Say OK again." in message.get("body", b"")
            return message

        async def outgoing(message):
            if target and plan and message["type"] == "http.response.start":
                wire_status.update(
                    status=message["status"],
                    commit_ms=round((time.monotonic() - arrival) * 1000),
                    attempts_at_commit=len(attempts),
                )
                if refresh and message["status"] == 429:
                    polls.append(await refresh())
                    wire_status["polled"] = True
            if target and plan and message["type"] == "http.response.body":
                data = message.get("body", b"")
                if b"usage_limit_reached" in data:
                    from scripts.continuity_lab import decode

                    _, frames = decode(wire_status["status"], data.decode())
                    for event in frames:
                        err = event.get("response", event).get("error", {})
                        if "usage_limit_reached" in (err.get("code"), err.get("type")):
                            wire_status.update(
                                quota_ms=round((time.monotonic() - arrival) * 1000),
                                reset_matches=err.get("resets_at") == min(openings),
                            )
            await send(message)
            if path and target and message["type"] == "http.response.start":
                committed.set()
                if path.progress == "silent":
                    delivered.set()
            if path and target and path.progress != "silent" and message["type"] == "http.response.body":
                marker = {"created": b"response.created", "visible": b"response.output_text.delta"}[path.progress]
                if marker in message["body"]:
                    delivered.set()

        try:
            await app_instance(scope, incoming, outgoing)
        finally:
            if wire_status:
                request.node.user_properties.append(("quota_delivery", json.dumps(wire_status)))

    async with _client_reporting_committed_stream_failures(observe) as client:
        if synthetic:
            from tests.integration.synthetic_client import exercise

            assert plan
            route = NATIVE if driver == "native" else "/v1/responses"
            await exercise(client, route, key["key"], plan, submissions, public_resets, observations, monkeypatch)
        else:
            listener = (
                nullcontext(client_batch.listener)
                if client_batch
                else http.server.ThreadingHTTPServer(("127.0.0.1", 0), Relay)
            )
            with listener as srv:
                srv.RequestHandlerClass = Relay
                th = threading.Thread(target=srv.serve_forever, daemon=True)
                th.start()
                try:
                    if case.startswith("stock-"):
                        from tests.integration.stock_t3 import stock_t3

                        failure, observed_ms = await asyncio.to_thread(
                            stock_t3,
                            srv,
                            tmp_path,
                            plan=plan,
                            observations=observations,
                            restart=bool(path and path.restart),
                            turn_reset=turn_reset,
                            snapshot=client_snapshot,
                            batch=client_batch,
                            replay=replay_prefix,
                        )
                    else:
                        err, snapshots = await asyncio.to_thread(run, srv, tmp_path, case)
                except BaseException:
                    if client_batch:
                        client_batch.failed = True
                        client_batch.close()
                    raise
                finally:
                    await asyncio.to_thread(srv.shutdown)
                    th.join()
                    srv.RequestHandlerClass = http.server.BaseHTTPRequestHandler
                    print(case, posts, seen, "reset headers", [bool(h) for h in reset_headers], flush=True)
    if plan:
        assert prediction is not None
        if refresh:
            assert polls == [{"free"}], "expected one refresh while every supported member was exhausted"
        turns = [history(items) for items in submissions]
        if plan.drop:
            assert turns.pop(0) == turns[0], "retry changed client history"
        assert len(turns) == 1 + int(scheduled)
        assert turns[-1][: len(turns[0])] == turns[0], "client lost the refused request"
        if scheduled:
            assert len(due) == 1, "incorrect T3 resume dispatch"
            _, recipient, wire = due[0]
        else:
            recipient, wire = attempts[-1]
        owners = list(dict.fromkeys(account for account, _ in attempts))
        if wire.get("previous_response_id"):
            owner, prior = accepted[wire["previous_response_id"]]
            assert recipient == owner, "replacement inherited the old owner's response"
            delivered_history = [*prior, *history(wire["input"], delta=True)]
        else:
            delivered_history = history(wire["input"])
        observed = Outcome(
            observations["runs"],
            labels(delivered_history),
            observations["actions"],
            tuple(owners.index(account) for account, _ in attempts),
            public_resets[0] - started if len(public_resets) == 1 and public_resets[0] else None,
            owners.index(recipient) if recipient in owners else None,
            len(submissions),
        )
        evidence = compare(plan, prediction, observed)
        evidence["driver"] = driver
        if "unexpected" in observed.history:
            # Describe only the structure of an unmatched item, never its contents.
            evidence["unexpected_items"] = [
                {
                    "position": i,
                    "role": entry[0]
                    if entry[0] in {"user", "developer", "assistant", "system", "function_call", "function_call_output"}
                    else "other",
                    "parts": len(entry) - 1,
                }
                for i, entry in enumerate(delivered_history)
                if observed.history[i] == "unexpected"
            ]
        if synthetic:
            evidence["route"] = evidence.pop("packaged")
            if scheduled:
                assert due[0][0] >= public_resets[0], "premature synthetic continuation"
        elif scheduled:
            from datetime import datetime

            client_reset = failure.get("resetAt")
            evidence["clock"] = {
                "display_delay": datetime.fromisoformat(client_reset).timestamp() - started if client_reset else None,
                "dispatch_delay": round(due[0][0] - started, 3),
                "base_second": started % 60,
            }
            evidence["clock"]["requested_delay"] = round(observations["requested"] - started, 3)
        if client_batch:
            assert not client_batch.failed, "cross-thread client input"
            evidence["reuse"] = observations["reuse"]
        if client_snapshot or "acceleration" in observations:
            evidence["acceleration"] = observations["acceleration"]
        request.node.user_properties.append(("paired", json.dumps(evidence)))
        assert not evidence["violations"], evidence
        assert delivered_history == turns[-1], "proxy changed client history"
        assert len(tool_results) == int(plan.tool) and all(t["output"] == "Plan updated" for t in tool_results)
    if case.startswith("stock-"):
        if not completes and not synthetic:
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
            if scheduled:
                assert len(due) == 1 and due[0][0] >= actual, "incorrect T3 resume dispatch"
        request.node.user_properties.append(("client_outcome", "passed"))

    assert await get_proxy_service_for_app(app_instance).drain_persistence_tasks(timeout_seconds=10)
    if pool:
        assert len(attempts) == len({account for account, _ in attempts}) == len(pool)
        assert deadlines == [opening for opening in openings if opening]
    if completes:
        assert refusals == [account for account, _ in attempts[:-1]]
        assert not reads and (synthetic or not failure)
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
            assert public_resets == [min(openings)], "proxy selected the wrong pool reset"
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
