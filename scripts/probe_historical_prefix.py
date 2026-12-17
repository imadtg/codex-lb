"""Black-box continuity regression: separate codex-lb process, public APIs only.

Run with the harness environment's Python and --checkout pointing at either build.
No application/test imports, monkeypatches, or production credentials.
The optional writer-contention mode writes a disposable sentinel row.
The cancelled-driver mode installs test-only control routes in the disposable child.
Synthetic text replaces private content; developer item structure comes from a
compacted Codex rollout. This is a wire replay, not yet a real-client compaction E2E.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import os
import socket
import sqlite3
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from aiohttp import ClientSession, ClientTimeout, FormData, web


def jwt(payload):
    encoded = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    return f"header.{encoded}.synthetic"


def response_events_from_wire(text):
    """Parse native WS recordings, JSON errors, or SSE without application imports."""
    if text.lstrip().startswith(("[", "{")):
        value = json.loads(text)
        return value if isinstance(value, list) else [value]
    events = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        data = "\n".join(line[5:].lstrip() for line in block.splitlines() if line.startswith("data:"))
        if data and data != "[DONE]":
            events.append(json.loads(data))
    return events


def completed_response(text):
    events = response_events_from_wire(text)
    terminals = [e for e in events if e.get("type") in {"response.completed", "response.failed", "error"}]
    if not terminals or terminals[-1].get("type") != "response.completed":
        return None
    assert len(terminals) == 1, "Multiple terminal responses delivered for one request"
    response = terminals[0]["response"]
    assert response.get("status") == "completed", response
    return response


def recovered_response(text):
    response = completed_response(text)
    return response is not None and any(
        part.get("type") == "output_text" and part.get("text") == "RECOVERED"
        for item in response.get("output", [])
        for part in item.get("content", [])
    )


def terminal_error_code(text):
    events = response_events_from_wire(text)
    errors = [
        event.get("error") or event.get("response", {}).get("error")
        for event in events
        if event.get("error") or event.get("response", {}).get("error")
    ]
    assert len(errors) == 1, events
    assert not any(event.get("type") == "response.completed" for event in events), events
    return errors[0]["code"]


def expected_replay_input(items):
    # The subscription wire contract strips replay item IDs and tool-call
    # namespaces (requests.py). Tool names, arguments and call/result IDs
    # must remain identical; declarations keep their namespace schema.
    return [
        {
            key: value
            for key, value in item.items()
            if key != "id" and not (key == "namespace" and item.get("type") in {"function_call", "custom_tool_call"})
        }
        for item in items
    ]


async def run(
    checkout,
    variant,
    artifact,
    initial_checkout=None,
    return_checkout=None,
    writer_contention=False,
    cancelled_driver_pressure=False,
):
    calls = []
    writer_tasks = []
    probe_database = None

    def hold_writer(path, entered):
        connection = sqlite3.connect(path, timeout=5)
        try:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "INSERT OR REPLACE INTO runtime_sentinels (name, value) VALUES ('probe_write_pressure', '1')"
            )
            entered.set()
            time.sleep(1.4)
            connection.commit()
            # Independent repeated writes exercise contention with real local
            # schedulers, lease/heartbeat and request persistence in the child.
            for _ in range(8):
                connection.execute(
                    "UPDATE runtime_sentinels SET value = CAST(value AS INTEGER) + 1 "
                    "WHERE name = 'probe_write_pressure'"
                )
                connection.commit()
                time.sleep(0.05)
        finally:
            entered.set()
            connection.close()

    def check_writer(path):
        connection = sqlite3.connect(path, timeout=1, isolation_level=None)
        try:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("ROLLBACK")
            return int(
                connection.execute(
                    "SELECT value FROM runtime_sentinels WHERE name = 'probe_write_pressure'"
                ).fetchone()[0]
            )
        finally:
            connection.close()

    developer_block = variant == "model_switch_developer_block"
    compact_model = (
        variant
        in {
            "model_compaction_retry",
            "quota_bridge_model_compaction_turn_state",
            "model_compaction_build_swap",
        }
        or variant == "model_compaction_build_swap_ambiguous"
    )
    ambiguous_history_recovery = variant == "model_compaction_build_swap_ambiguous"
    quota_armed = not compact_model
    response_turn_states: list[str | None] = []
    fresh_prewarm = variant == "fresh_prewarm_capacity_refusal"
    replacement_exhausted = variant.startswith("quota_bridge_replacement_")
    replacement_accepted = variant == "quota_bridge_replacement_accepted"
    replacement_ambiguous = variant == "quota_bridge_replacement_ambiguous"
    healthy = variant == "quota_bridge_healthy"
    namespaced_tool = variant == "quota_bridge_namespace_plain_prefix"
    commentary_tool = variant.startswith("quota_bridge_commentary_tool")
    commentary = {
        "type": "message",
        "id": "msg_commentary",
        "role": "assistant",
        "phase": "commentary",
        "content": [{"type": "output_text", "text": "I will inspect the result."}],
    }
    if variant.endswith("encrypted"):
        commentary["content"].append({"type": "encrypted_content", "encrypted_content": "synthetic-opaque"})
    bridge_quota = variant.startswith("quota_bridge")
    direct_quota = variant.startswith("quota_status")
    echo_turn_state = "turn_state" in variant or replacement_exhausted
    agent_message_history = "agent_message" in variant
    visible_failure = variant == "quota_bridge_visible_failure"
    accepted_failure = "accepted_failure" in variant or visible_failure
    exhausted_accounts = set()
    unsafe_history = any(reason in variant for reason in ("changed_prefix", "missing_output")) or (
        variant == "quota_bridge_commentary_tool_encrypted"
    )
    tool = {
        "type": "custom_tool_call",
        "id": "ct_synthetic",
        "call_id": "call_synthetic",
        "name": "apply_patch",
        "input": "*** Begin Patch\n*** End Patch",
    }
    result = {"type": "custom_tool_call_output", "call_id": "call_synthetic", "output": "Success"}
    if namespaced_tool:
        tool = {
            "type": "function_call",
            "id": "fc_synthetic",
            "call_id": "call_synthetic",
            "namespace": "functions",
            "name": "lookup",
            "arguments": "{}",
        }
        result = {"type": "function_call_output", "call_id": "call_synthetic", "output": "Success"}
    answer = {
        "type": "message",
        "id": "msg_answer",
        "role": "assistant",
        "status": "completed",
        "content": [{"type": "output_text", "text": "RECOVERED"}],
    }

    def response_events():
        item = (
            tool
            if len(calls) == 1 and not developer_block
            else {**answer, "id": f"msg_answer_{len(calls)}", "phase": "final_answer"}
        )
        rid = "resp_owner" if len(calls) == 1 else f"resp_alternate_{len(calls)}"
        if fresh_prewarm and len(calls) == 1:
            return [
                {"type": "response.created", "response": {"id": rid, "status": "in_progress"}},
                {"type": "response.completed", "response": {"id": rid, "status": "completed", "output": []}},
            ]
        events: list[dict[str, Any]] = [
            {"type": "response.created", "response": {"id": rid, "status": "in_progress"}},
        ]
        if commentary_tool and len(calls) == 1:
            events += [
                {"type": "response.output_item.added", "output_index": 0, "item": commentary},
                {"type": "response.output_item.done", "output_index": 0, "item": commentary},
            ]
        events += [
            {
                "type": "response.output_item.added",
                "output_index": 1 if commentary_tool and len(calls) == 1 else 0,
                "item": item,
            },
            {
                "type": "response.output_item.done",
                "output_index": 1 if commentary_tool and len(calls) == 1 else 0,
                "item": item,
            },
            {
                "type": "response.completed",
                "response": {
                    "id": rid,
                    "status": "completed",
                    "output": [commentary, item] if commentary_tool and len(calls) == 1 else [item],
                    "usage": {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2},
                },
            },
        ]
        return events

    async def upstream(request):
        account = request.headers.get("chatgpt-account-id")
        ws = web.WebSocketResponse()
        ws.headers["x-codex-turn-state"] = f"turn-{account}"
        await ws.prepare(request)
        async for message in ws:
            calls.append(
                {
                    "account": account,
                    "transport": "websocket",
                    "turn_state": request.headers.get("x-codex-turn-state"),
                    "body": json.loads(message.data),
                }
            )
            if ambiguous_history_recovery and account == "synthetic-alternate" and len(calls) == 3:
                await ws.send_json(
                    {"type": "response.created", "response": {"id": "resp_unknown", "status": "in_progress"}}
                )
                await ws.send_json(
                    {
                        "type": "response.output_item.added",
                        "response_id": "resp_unknown",
                        "output_index": 0,
                        "item": {"type": "message", "id": "msg_partial", "role": "assistant", "content": []},
                    }
                )
                await ws.send_json(
                    {
                        "type": "response.output_text.delta",
                        "response_id": "resp_unknown",
                        "item_id": "msg_partial",
                        "output_index": 0,
                        "content_index": 0,
                        "delta": "Partial output before transport failure",
                    }
                )
                await ws.close(code=1011)
                break
            if fresh_prewarm and account == "synthetic-owner" and len(calls) > 1:
                for sequence, event in enumerate(
                    [
                        {"type": "response.created", "response": {"id": "resp_capacity", "status": "in_progress"}},
                        {"type": "response.in_progress", "response": {"id": "resp_capacity", "status": "in_progress"}},
                        {
                            "type": "error",
                            "status": 503,
                            "error": {"code": "server_is_overloaded", "message": "Synthetic capacity rejection"},
                        },
                    ]
                ):
                    await ws.send_json({**event, "sequence_number": sequence})
                continue
            if (
                bridge_quota
                and not healthy
                and quota_armed
                and ((account == "synthetic-owner" and len(calls) > 1) or account in exhausted_accounts)
            ):
                error = {
                    "code": "usage_limit_reached",
                    "type": "usage_limit_reached",
                    "message": "Synthetic quota exhausted",
                }
                if (
                    replacement_exhausted
                    and account == "synthetic-owner"
                    and calls[-1]["body"].get("previous_response_id")
                ):
                    # A missing response does not exhaust this account. Pause
                    # it through the public API so replacement controls do not
                    # depend on random selection of an otherwise eligible owner.
                    await api("POST", f"/api/accounts/{owner}/pause")
                    error = {
                        "code": "previous_response_not_found",
                        "type": "invalid_request_error",
                        "message": "Previous response not found",
                        "param": "previous_response_id",
                    }
                if accepted_failure:
                    await ws.send_json(
                        {"type": "response.created", "response": {"id": "resp_accepted", "status": "in_progress"}}
                    )
                if replacement_exhausted and account == "synthetic-alternate":
                    if replacement_ambiguous:
                        await ws.close()
                        break
                    if replacement_accepted:
                        await ws.send_json(
                            {
                                "type": "response.created",
                                "response": {"id": "resp_replacement", "status": "in_progress"},
                            }
                        )
                if visible_failure:
                    await ws.send_json(
                        {
                            "type": "response.output_item.added",
                            "response_id": "resp_accepted",
                            "output_index": 0,
                            "item": {"id": "msg_visible", "type": "message", "role": "assistant", "content": []},
                        }
                    )
                    await ws.send_json(
                        {
                            "type": "response.output_text.delta",
                            "response_id": "resp_accepted",
                            "item_id": "msg_visible",
                            "output_index": 0,
                            "content_index": 0,
                            "delta": "Already shown",
                        }
                    )
                await ws.send_json(
                    {
                        "type": "response.failed",
                        "response": {
                            "status": "failed",
                            "error": error,
                        },
                    }
                    if variant == "quota_bridge_failed_event"
                    else {
                        "type": "error",
                        "status": 400 if error["code"] == "previous_response_not_found" else 429,
                        "error": error,
                    }
                )
                continue
            for sequence, event in enumerate(response_events()):
                if cancelled_driver_pressure and event["type"] == "response.completed":
                    async with ClientSession() as control:
                        async with control.post(f"http://127.0.0.1:{port}/__probe/cancel-driver") as result:
                            pressure = await result.json()
                            assert result.status == 200 and pressure["cancellation_deferred"], pressure
                            report.setdefault("driver_pressure", []).append(pressure)
                if writer_contention and event["type"] == "response.completed":
                    entered = threading.Event()
                    writer_tasks.append(asyncio.create_task(asyncio.to_thread(hold_writer, probe_database, entered)))
                    assert await asyncio.to_thread(entered.wait, 5), "writer pressure did not start"
                await ws.send_json({**event, "sequence_number": sequence})
            if ("reconnect" in variant and account == "synthetic-alternate") or (
                variant == "model_compaction_retry" and len(calls) == 2
            ):
                await ws.close()
        return ws

    async def upstream_http(request):
        account = request.headers.get("chatgpt-account-id")
        calls.append({"account": account, "transport": "http", "body": await request.json()})
        if bridge_quota:
            return web.json_response({"error": {"code": "unexpected_transport"}}, status=400)
        if account == "synthetic-owner" and len(calls) > 1:
            return web.json_response(
                {
                    "error": {
                        "code": "usage_limit_reached",
                        "type": "usage_limit_reached",
                        "message": "Synthetic quota exhausted",
                    }
                },
                status=429,
            )
        text = "".join(
            "data: " + json.dumps({**event, "sequence_number": index}) + "\n\n"
            for index, event in enumerate(response_events())
        )
        return web.Response(text=text, content_type="text/event-stream")

    app = web.Application()
    app.router.add_get("/backend-api/codex/responses", upstream)
    app.router.add_post("/backend-api/codex/responses", upstream_http)
    runner = web.AppRunner(app, shutdown_timeout=1)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    upstream_port = runner.addresses[0][1]
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    artifact.mkdir(parents=True, exist_ok=True)
    if (checkout / ".git").exists():
        source_identity = {
            "checkout_commit": subprocess.check_output(
                ["git", "-C", str(checkout), "rev-parse", "HEAD"], text=True
            ).strip(),
            "checkout_dirty": bool(
                subprocess.check_output(["git", "-C", str(checkout), "status", "--porcelain"], text=True).strip()
            ),
            "application_diff_sha256": hashlib.sha256(
                subprocess.check_output(
                    ["git", "-C", str(checkout), "diff", "HEAD", "--", "app", "pyproject.toml", "uv.lock"]
                )
            ).hexdigest(),
        }
    else:
        provenance = json.loads((checkout.parent / f"{checkout.name}-provenance.json").read_text())
        source_identity = {
            "checkout_commit": provenance["commit"],
            "checkout_dirty": False,
            "checkout_archive_sha256": provenance["archive_sha256"],
        }
    report: dict[str, Any] = {
        "variant": variant,
        "checkout": str(checkout),
        "calls": calls,
        "response_turn_states": response_turn_states,
        **source_identity,
        "phase": "setup",
        "probe_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    }
    with tempfile.TemporaryDirectory(prefix="lb-blackbox-") as directory:
        probe_database = Path(directory) / "store.db"
        env = {
            k: v
            for k, v in os.environ.items()
            if not any(word in k.upper() for word in ("CODEX", "OPENAI", "TOKEN", "PROXY", "T3"))
        }
        env.update(
            HOME=directory,
            NO_PROXY="127.0.0.1,localhost",
            CODEX_LB_DATA_DIR=directory,
            CODEX_LB_DATABASE_URL=f"sqlite+aiosqlite:///{directory}/store.db",
            CODEX_LB_UPSTREAM_BASE_URL=f"http://127.0.0.1:{upstream_port}/backend-api",
            PYTHONPATH=str(initial_checkout or checkout)
            + (":" + str(checkout / "tests/fixtures") if cancelled_driver_pressure else ""),
        )
        for setting in (
            "USAGE_REFRESH",
            "RATE_LIMIT_RESET_CREDITS_REFRESH",
            "AUTH_GUARDIAN",
            "MODEL_REGISTRY",
            "QUOTA_PLANNER_SCHEDULER",
            "AUTOMATIONS_SCHEDULER",
            "TELEMETRY",
        ):
            env[f"CODEX_LB_{setting}_ENABLED"] = "false"
        proc = None
        with (artifact / "server.log").open("w") as log:
            try:
                proc = await asyncio.create_subprocess_exec(
                    str((initial_checkout or checkout) / ".venv/bin/python"),
                    *(
                        ["-c", "import runpy,sqlite_driver_pressure; runpy.run_module('app.cli',run_name='__main__')"]
                        if cancelled_driver_pressure
                        else ["-m", "app.cli"]
                    ),
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                    cwd=directory,
                    env=env,
                    stdout=log,
                    stderr=log,
                )
                async with ClientSession(timeout=ClientTimeout(total=25)) as client:
                    base = f"http://127.0.0.1:{port}"
                    for _ in range(450):
                        try:
                            async with client.get(base + "/health") as response:
                                if response.status == 200:
                                    break
                        except OSError:
                            pass
                        if proc.returncode is not None:
                            raise RuntimeError("server exited; see server.log")
                        await asyncio.sleep(0.2)
                    else:
                        raise RuntimeError("server startup timed out")

                    async def restart(build):
                        nonlocal proc
                        assert proc is not None
                        proc.terminate()
                        try:
                            await asyncio.wait_for(proc.wait(), 10)
                        except TimeoutError:
                            proc.kill()
                            await proc.wait()
                        proc = await asyncio.create_subprocess_exec(
                            str(checkout / ".venv/bin/python"),
                            "-m",
                            "app.cli",
                            "--host",
                            "127.0.0.1",
                            "--port",
                            str(port),
                            cwd=directory,
                            env={**env, "PYTHONPATH": str(build)},
                            stdout=log,
                            stderr=log,
                        )
                        for _ in range(450):
                            try:
                                async with client.get(base + "/health") as response:
                                    if response.status == 200:
                                        report.setdefault("build_swaps", []).append(str(build))
                                        return
                            except OSError:
                                pass
                            if proc.returncode is not None:
                                raise RuntimeError("replacement server exited; see server.log")
                            await asyncio.sleep(0.2)
                        raise RuntimeError("replacement server startup timed out")

                    async def api(method, path, **kwargs):
                        async with client.request(method, base + path, **kwargs) as response:
                            text = await response.text()
                            assert response.status == 200, (path, response.status, text)
                            return json.loads(text)

                    async def account(name):
                        claims = {
                            "email": f"{name}@example.invalid",
                            "chatgpt_account_id": name,
                            "exp": int(time.time()) + 86400,
                            "https://api.openai.com/auth": {"chatgpt_plan_type": "plus"},
                        }
                        auth = {
                            "tokens": {
                                "idToken": jwt(claims),
                                "accessToken": jwt(claims),
                                "refreshToken": "synthetic",
                                "accountId": name,
                            }
                        }
                        form = FormData()
                        form.add_field(
                            "auth_json", json.dumps(auth), filename="auth.json", content_type="application/json"
                        )
                        return (await api("POST", "/api/accounts/import", data=form))["accountId"]

                    await api(
                        "PUT",
                        "/api/settings",
                        json={"upstreamStreamTransport": "http" if direct_quota else "websocket"},
                    )
                    owner = await account("synthetic-owner")
                    prefix: list[dict[str, object]] = [
                        {
                            "type": "additional_tools",
                            "role": "developer",
                            "tools": [{"type": "custom", "name": "apply_patch"}],
                        },
                        {"type": "message", "role": "developer", "content": "Synthetic base instructions"},
                        {"role": "user", "content": "Synthetic summarized task"},
                    ]
                    if variant != "control" and not fresh_prewarm and not variant.endswith("plain_prefix"):
                        prefix += [
                            {
                                "type": "message",
                                "id": f"msg_history_{i}",
                                "role": "developer",
                                "content": [
                                    {"type": "input_text", "text": f"Historical instruction {i}: {kind}"}
                                    for kind in kinds
                                ],
                                "internal_chat_message_metadata_passthrough": {
                                    "turn_id": "synthetic-turn",
                                    "content_item_kinds": kinds,
                                },
                            }
                            for i, kinds in enumerate(
                                [
                                    [
                                        "host_skills.instructions",
                                        "permissions.instructions",
                                        "collaboration_mode.instructions",
                                    ],
                                    ["multi_agent.role_instructions"],
                                    ["multi_agent.mode_instructions"],
                                ]
                            )
                        ]
                    body = {
                        "model": "gpt-6-astra",
                        "instructions": "Continue",
                        "stream": True,
                        "tools": [{"type": "custom", "name": "apply_patch", "description": "Apply a patch"}],
                    }
                    if namespaced_tool:
                        # Use the ordinary, non-Lite wire form for this case:
                        # base instructions live at top level, not in input.
                        prefix = prefix[2:]
                        body["instructions"] += "\nSynthetic base instructions"
                        body["tools"] = [
                            {
                                "type": "namespace",
                                "name": "functions",
                                "description": "Local tools",
                                "tools": [
                                    {
                                        "type": "function",
                                        "name": "lookup",
                                        "description": "Read local data",
                                        "parameters": {"type": "object", "properties": {}},
                                        "strict": False,
                                    }
                                ],
                            }
                        ]
                    headers: dict[str, str] = {"session_id": "synthetic-process", "thread-id": "synthetic-thread"}
                    if agent_message_history:
                        prefix.append(
                            {
                                "type": "agent_message",
                                "id": "amsg_synthetic",
                                "author": "synthetic-worker",
                                "recipient": "synthetic-parent",
                                "content": [{"type": "input_text", "text": "Synthetic research findings"}],
                                "internal_chat_message_metadata_passthrough": {
                                    "turn_id": "synthetic-earlier-turn",
                                    "create_time": 1789075583.415,
                                },
                            }
                        )
                        if "encrypted" in variant:
                            agent_content = prefix[-1]["content"]
                            assert isinstance(agent_content, list)
                            agent_content.append(
                                {"type": "encrypted_content", "encrypted_content": "synthetic-opaque-content"}
                            )

                    if compact_model:
                        prefix.extend({"role": "user", "content": f"Earlier task {i}"} for i in range(20))

                    downstream_ws = None

                    async def send(items):
                        nonlocal downstream_ws
                        if fresh_prewarm:
                            if downstream_ws is None:
                                downstream_ws = await client.ws_connect(
                                    base + "/backend-api/codex/responses", headers=headers
                                )
                            await downstream_ws.send_json({"type": "response.create", **body, "input": items})
                            events = []
                            while True:
                                event = await asyncio.wait_for(downstream_ws.receive_json(), 25)
                                events.append(event)
                                if event["type"] in {"response.completed", "response.failed", "error"}:
                                    break
                            report.setdefault("native_events", []).append(events)
                            return 200, json.dumps(events)

                        async with client.post(
                            base + "/backend-api/codex/responses", headers=headers, json={**body, "input": items}
                        ) as response:
                            response_turn_states.append(response.headers.get("x-codex-turn-state"))
                            return response.status, await response.text()

                    if fresh_prewarm:
                        body["generate"] = False
                    report["first"] = await send(prefix)
                    if fresh_prewarm:
                        body.pop("generate")
                        body["previous_response_id"] = "resp_owner"

                    initial_response = completed_response(report["first"][1])
                    assert initial_response is not None and initial_response["id"] == "resp_owner", report["first"]
                    if not fresh_prewarm and not developer_block:
                        # Replay the tool actually delivered through the public API.
                        delivered = next(item for item in initial_response["output"] if item.get("call_id"))
                        assert delivered["call_id"] == result["call_id"]
                        tool = delivered
                    if compact_model:
                        compacted: list[dict[str, Any]] = [
                            *prefix[:2],
                            {"role": "user", "content": "Compacted task summary"},
                        ]
                        body["model"] = "gpt-6.1-sol"
                        report["model_transition"] = await send(compacted)
                        context_response = completed_response(report["model_transition"][1])
                        assert context_response is not None, report["model_transition"]
                        prefix = compacted
                        tool = context_response["output"][0]
                        quota_armed = True
                        if echo_turn_state:
                            model_turn_state = response_turn_states[-1]
                            assert model_turn_state, "The model transition must establish a token"
                            headers["x-codex-turn-state"] = model_turn_state
                        if initial_checkout is not None:
                            await restart(checkout)
                    report["phase"] = "scenario"
                    if bridge_quota:
                        assert len(calls) == (2 if compact_model else 1) and calls[0]["transport"] == "websocket", calls
                    if echo_turn_state and not compact_model:
                        first_turn_state = response_turn_states[0]
                        assert first_turn_state, "The server must establish the token; never fabricate client state"
                        headers["x-codex-turn-state"] = first_turn_state
                    await account("synthetic-alternate")
                    if replacement_exhausted:
                        exhausted_accounts.add("synthetic-alternate")
                    if not direct_quota and not bridge_quota and not fresh_prewarm:
                        await api("POST", f"/api/accounts/{owner}/pause")
                    full: list[dict[str, Any]] = [*prefix, tool, result, {"role": "user", "content": "Continue"}]
                    if developer_block or compact_model:
                        if developer_block:
                            tool = initial_response["output"][0]
                            body["model"] = "gpt-6.1-sol"
                        full = [*prefix, tool]
                        if developer_block:
                            full.extend(
                                {
                                    "type": "message",
                                    "role": "developer",
                                    "content": [{"type": "input_text", "text": f"<{kind}>Synthetic control</{kind}>"}],
                                }
                                for kind in (
                                    "model_switch",
                                    "collaboration_mode",
                                    "t3_code_orchestration",
                                    "t3_code_runtime",
                                )
                            )
                        full.append({"role": "user", "content": "Continue"})
                    if commentary_tool:
                        full.insert(len(prefix), commentary)
                    if fresh_prewarm:
                        full = [*prefix, {"role": "user", "content": "First real task"}]
                    if "suffix_agent" in variant:
                        delivery = {
                            "type": "agent_message",
                            "id": "amsg_delivery",
                            "author": "synthetic-worker",
                            "recipient": "synthetic-parent",
                            "content": [{"type": "input_text", "text": "Worker finished its research"}],
                        }
                        if "encrypted" in variant:
                            delivery["content"].append(
                                {"type": "encrypted_content", "encrypted_content": "synthetic-opaque"}
                            )
                        full.insert(-1, delivery)
                    if "changed_prefix" in variant:
                        full[2] = {"role": "user", "content": "Different task"}
                    if "missing_output" in variant:
                        full.remove(result)
                    if variant == "owner_unavailable":
                        body["previous_response_id"] = "resp_owner"
                        full = [{"role": "user", "content": "Continue"}]
                    # Codex sends only the suffix when reusing a completed warmup
                    # anchor (client.rs prepare_websocket_request). A rollout's
                    # logical full request is not evidence of the wire payload.
                    report["second"] = await send(full[-1:] if fresh_prewarm else full)
                    if ambiguous_history_recovery:
                        assert terminal_error_code(report["second"][1]) == "stream_incomplete", report["second"]
                        assert [call["account"] for call in calls] == [
                            "synthetic-owner",
                            "synthetic-owner",
                            "synthetic-alternate",
                        ], calls
                        await restart(checkout)
                        prior_calls = len(calls)
                        report["retry"] = await send(full)
                        assert (report["retry"][0], terminal_error_code(report["retry"][1])) in {
                            (200, "stream_incomplete"),
                            (502, "bridge_continuity_persistence_failed"),
                            (503, "upstream_operation_status_unknown"),
                        }, report["retry"]
                        assert len(calls) == prior_calls, "Ambiguous recovery was dispatched twice"
                        report["passed"] = True
                        return True
                    if healthy:
                        assert recovered_response(report["second"][1]), report["second"]
                        assert [call["account"] for call in calls] == ["synthetic-owner", "synthetic-owner"], calls
                        if return_checkout is not None:
                            latest_token = response_turn_states[-1]
                            if latest_token:
                                headers["x-codex-turn-state"] = latest_token
                            else:
                                headers.pop("x-codex-turn-state", None)
                            body["previous_response_id"] = "resp_alternate_2"
                            await restart(return_checkout)
                            full = [
                                *full,
                                {**answer, "id": "msg_answer_2"},
                                {"role": "user", "content": "Continue after returning to the fork"},
                            ]
                            report["third"] = await send(full)
                            assert recovered_response(report["third"][1]), report["third"]
                            assert [call["account"] for call in calls] == ["synthetic-owner"] * 3
                        report["passed"] = True
                        return True
                    if replacement_exhausted:
                        # Both failures are learned from public provider responses.
                        # No failed lane/proof is installed by the harness.
                        assert [call["account"] for call in calls] == [
                            "synthetic-owner",
                            "synthetic-owner",
                            "synthetic-alternate",
                        ], calls
                        report["exhausted_error"] = response_events_from_wire(report["second"][1])
                        assert terminal_error_code(report["second"][1]) == (
                            "stream_incomplete" if replacement_ambiguous else "usage_limit_reached"
                        ), report["second"]
                        await account("synthetic-third")
                        report["retry"] = await send(full)
                        if replacement_accepted or replacement_ambiguous:
                            assert terminal_error_code(report["retry"][1]) == (
                                "stream_incomplete" if replacement_ambiguous else "previous_response_owner_unavailable"
                            ), report["retry"]
                            assert all(call["account"] != "synthetic-third" for call in calls), calls
                            report["passed"] = True
                            return True
                        assert recovered_response(report["retry"][1]), report["retry"]
                        assert calls[-1]["account"] == "synthetic-third", calls
                        assert not calls[-1]["body"].get("previous_response_id"), calls
                        assert not calls[-1].get("turn_state"), calls[-1]
                        assert calls[-1]["body"]["input"] == expected_replay_input(full), calls[-1]
                        report["passed"] = True
                        return True
                    report["recovered"] = recovered_response(report["second"][1])
                    if bridge_quota:
                        assert all(call["transport"] == "websocket" for call in calls), calls
                        if not unsafe_history:
                            assert len(calls) >= 2 and calls[1]["account"] == "synthetic-owner", calls
                    if report["recovered"]:
                        assert "response.completed" in report["second"][1]
                        assert calls[-1]["account"] == "synthetic-alternate"
                        assert not calls[-1]["body"].get("previous_response_id")
                        assert not calls[-1].get("turn_state"), "Old account token crossed the handoff"
                        assert calls[-1]["body"]["input"] == expected_replay_input(full), calls[-1]
                        if namespaced_tool:
                            assert calls[-1]["body"]["tools"] == calls[0]["body"]["tools"], calls[-1]
                        if bridge_quota or developer_block or compact_model:
                            if return_checkout is not None:
                                recovered_token = response_turn_states[-1]
                                assert recovered_token, "Recovery must return its ordinary continuity token"
                                headers["x-codex-turn-state"] = recovered_token
                                await restart(return_checkout)
                            prior_call_count = len(calls)
                            followup_answer = {
                                **answer,
                                "id": f"msg_answer_{prior_call_count}",
                                "content": [{"type": "output_text", "text": "RECOVERED"}],
                            }
                            # Codex caches the FIRST token for the whole turn.
                            # Keep echoing it even if recovery returned a new one.
                            full = [*full, followup_answer, {"role": "user", "content": "Check the findings"}]
                            report["third"] = await send(full)
                            report["followup_recovered"] = "RECOVERED" in report["third"][1]
                            assert recovered_response(report["third"][1]), report["third"]
                            assert len(calls) == prior_call_count + 1, calls
                            assert calls[-1]["account"] == "synthetic-alternate", calls
                            assert calls[-1].get("turn_state") != "turn-synthetic-owner", calls
                            if "chain" in variant:
                                await account("synthetic-third")
                                exhausted_accounts.add("synthetic-alternate")
                                previous_calls = len(calls)
                                full = [
                                    *full,
                                    {**followup_answer, "id": f"msg_answer_{previous_calls}"},
                                    {"role": "user", "content": "Continue the review"},
                                ]
                                if "suffix_agent" in variant:
                                    full.insert(-1, {**delivery, "id": "amsg_later_delivery"})
                                report["fourth"] = await send(full)
                                assert recovered_response(report["fourth"][1]), report["fourth"]
                                assert [call["account"] for call in calls[previous_calls:]] == [
                                    "synthetic-alternate",
                                    "synthetic-third",
                                ], calls
                                assert not calls[-1].get("turn_state"), calls
                                assert not calls[-1]["body"].get("previous_response_id"), calls
                                assert calls[-1]["body"]["input"] == expected_replay_input(full), calls[-1]
                                full = [
                                    *full,
                                    {**followup_answer, "id": f"msg_answer_{len(calls)}"},
                                    {"role": "user", "content": "Finish the review"},
                                ]
                                previous_calls = len(calls)
                                report["fifth"] = await send(full)
                                assert recovered_response(report["fifth"][1]), report["fifth"]
                                assert len(calls) == previous_calls + 1 and calls[-1]["account"] == "synthetic-third"
                                report["chain_recovered"] = True
                    elif variant == "owner_unavailable":
                        assert report["second"][0] == 502, report["second"]
                        assert json.loads(report["second"][1])["error"]["code"] == "previous_response_owner_unavailable"
                        assert len(calls) == 1, calls
                    elif unsafe_history:
                        assert all(call["account"] == "synthetic-owner" for call in calls), calls
                        if not bridge_quota:
                            assert len(calls) == 1, "unsafe history was dispatched again"
                        refusal = (report["second"][0], terminal_error_code(report["second"][1]))
                        # Portability controls forbid a cross-account dispatch.
                        # Forwarded owner quota and an unavailable-owner refusal
                        # are distinct documented outcomes, recorded separately.
                        # Generic 4xx/5xx errors are never accepted as success.
                        if refusal == (502, "upstream_unavailable"):
                            envelope = json.loads(report["second"][1])
                            assert (
                                envelope["error"]["message"]
                                == "Previous response owner account is unavailable; retry later."
                            )
                        else:
                            assert refusal in {
                                # Native error frames can follow a committed
                                # SSE keepalive. Check the terminal, not HTTP 200.
                                (200, "usage_limit_reached"),
                                (429, "usage_limit_reached"),
                                (502, "previous_response_owner_unavailable"),
                            }, report["second"]
                        report["refusal"] = {"status": refusal[0], "code": refusal[1], "cross_account_dispatch": False}
                    elif accepted_failure:
                        assert len(calls) == 2 and all(call["account"] == "synthetic-owner" for call in calls)
                        assert "resp_accepted" in report["second"][1] and "usage_limit_reached" in report["second"][1]
                        if visible_failure:
                            events = response_events_from_wire(report["second"][1])
                            assert [e["delta"] for e in events if e.get("type") == "response.output_text.delta"] == [
                                "Already shown"
                            ]
                    if fresh_prewarm:
                        # Preserve beta.8's documented sequence boundary. A
                        # completed prewarm sends a delta; we do not invent a
                        # transcript reconstruction/sequence-remapping contract.
                        assert not report["recovered"], report["second"]
                        assert [call["account"] for call in calls] == [
                            "synthetic-owner",
                            "synthetic-owner",
                        ]
                        events = report["native_events"][-1]
                        assert [e["sequence_number"] for e in events] == list(range(len(events)))
                        assert sum(e["type"] == "response.created" for e in events) == 1
                        assert events[-1]["type"] == "error", events
                        assert events[-1]["error"]["code"] == "server_is_overloaded", events
                        assert events[-1]["status"] == 503, events
                        assert downstream_ws is not None
                        await downstream_ws.close()
                        report["passed"] = True
                        return True
                    report["passed"] = report["recovered"] == (
                        not unsafe_history
                        and not accepted_failure
                        and (
                            variant in {"control", "historical"}
                            or developer_block
                            or compact_model
                            or direct_quota
                            or bridge_quota
                            or fresh_prewarm
                        )
                    )
                if cancelled_driver_pressure:
                    async with ClientSession() as control:
                        async with control.post(base + "/__probe/driver-result") as result:
                            recovery = await result.json()
                            assert result.status == 200 and all(recovery.values()), recovery
                            report["driver_recovery"] = recovery
                        async with control.get(base + "/health/ready") as result:
                            assert result.status == 200
                if writer_contention:
                    await asyncio.gather(*writer_tasks)
                    report["background_write_count"] = await asyncio.to_thread(check_writer, probe_database)
                    report["writer_slot_released"] = True
                    async with ClientSession() as probe_client:
                        async with probe_client.get(base + "/health/ready") as probe_response:
                            report["readiness_after_pressure"] = probe_response.status
                    assert report["readiness_after_pressure"] == 200
            except Exception as exc:
                report["passed"] = False
                report["failure"] = {"phase": report["phase"], "type": type(exc).__name__, "message": str(exc)}
                raise
            finally:
                await asyncio.gather(*writer_tasks, return_exceptions=True)
                if proc is not None and proc.returncode is None:
                    proc.terminate()
                    try:
                        await asyncio.wait_for(proc.wait(), 10)
                    except TimeoutError:
                        proc.kill()
                        await proc.wait()
                await runner.cleanup()
                (artifact / "report.json").write_text(json.dumps(report, indent=2))
    print(
        json.dumps(
            {k: v for k, v in report.items() if k not in {"calls", "first", "second", "third", "fourth", "fifth"}}
        )
    )
    return report.get("passed", False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--artifact", type=Path, required=True)
    parser.add_argument("--initial-checkout", type=Path)
    parser.add_argument("--return-checkout", type=Path)
    parser.add_argument("--writer-contention", action="store_true")
    parser.add_argument("--cancelled-driver-pressure", action="store_true")
    parser.add_argument(
        "--variant",
        choices=[
            "model_switch_developer_block",
            "model_compaction_retry",
            "model_compaction_build_swap",
            "model_compaction_build_swap_ambiguous",
            "quota_bridge_model_compaction_turn_state",
            "quota_bridge_namespace_plain_prefix",
            "quota_bridge_commentary_tool",
            "quota_bridge_commentary_tool_missing_output",
            "quota_bridge_commentary_tool_encrypted",
            "quota_bridge_visible_failure",
            "quota_bridge_plain_prefix",
            "quota_bridge_agent_message_plain_prefix",
            "quota_bridge_healthy",
            "quota_bridge_replacement_exhausted",
            "quota_bridge_replacement_accepted",
            "quota_bridge_replacement_ambiguous",
            "fresh_prewarm_capacity_refusal",
            "quota_bridge_turn_state_suffix_agent_chain",
            "quota_bridge_turn_state_suffix_agent",
            "quota_bridge_turn_state_suffix_agent_encrypted",
            "quota_bridge_turn_state_suffix_agent_missing_output",
            "owner_unavailable",
            "control",
            "historical",
            "changed_prefix",
            "missing_output",
            "quota_status",
            "quota_status_agent_message",
            "quota_bridge",
            "quota_bridge_failed_event",
            "quota_bridge_turn_state",
            "quota_bridge_agent_message",
            "quota_bridge_turn_state_agent_message",
            "quota_bridge_turn_state_agent_message_encrypted",
            "quota_bridge_turn_state_changed_prefix",
            "quota_bridge_turn_state_missing_output",
            "quota_bridge_turn_state_agent_message_chain",
            "quota_bridge_turn_state_chain_reconnect",
            "quota_bridge_turn_state_accepted_failure",
        ],
        default="historical",
    )
    args = parser.parse_args()
    raise SystemExit(
        0
        if asyncio.run(
            run(
                args.checkout.resolve(),
                args.variant,
                args.artifact.resolve(),
                args.initial_checkout.resolve() if args.initial_checkout else None,
                args.return_checkout.resolve() if args.return_checkout else None,
                args.writer_contention,
                args.cancelled_driver_pressure,
            )
        )
        else 1
    )
