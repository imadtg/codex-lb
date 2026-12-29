"""Run the packaged T3 server and its own Codex driver in a disposable home."""

import json
import os
import signal
import socket
import sqlite3
import subprocess
import time
from contextlib import ExitStack, closing, contextmanager
from datetime import datetime
from pathlib import Path


def check_conversation(runs, items, *, completes, resumed=False, warmups=0):
    """Judge the final T3 transcript, including earlier turns that could have been overwritten."""
    expected = ["completed"] * (1 + warmups) + ["completed" if completes else "failed"]
    if resumed:
        expected.append("completed")
    assert [run["status"] for run in runs] == expected, "unexpected T3 turn status"
    errors = [item for item in items if item["type"] == "error" or item.get("failure")]
    assert [item["runId"] for item in errors] == ([] if completes else [runs[warmups + 1]["id"]]), "unexpected T3 error"
    replies = [
        (item["runId"], item.get("text"), item.get("status"), item.get("streaming"))
        for item in items
        if item["type"] == "assistant_message" and item.get("phase") == "final_answer"
    ]
    assert replies == [(run["id"], "OK", "completed", False) for run in runs if run["status"] == "completed"], (
        "missing, duplicated or incorrect T3 answer"
    )
    if completes:
        return None
    failure = errors[0].get("failure") or {}
    assert failure.get("class") == "usage_limit" and failure.get("code") == "usageLimitExceeded", "unexpected T3 error"
    return failure


def stock_t3(
    relay, tmp, *, plan, observations, restart=False, turn_reset=False, snapshot=None, batch=None, replay=None
):
    scheduled = bool(plan and plan.scheduled)
    completes = bool(plan and not scheduled)
    warmups = plan.warmups if plan else 0
    exe = os.environ["LAB_SERVER"]
    if snapshot:
        assert plan and not turn_reset
        restored = snapshot.prepare()
        tmp = snapshot.home
        observations["acceleration"] = {"restored": restored, "skipped_seconds": 0}
    branch = None
    warm = False
    if batch:
        assert not turn_reset and plan and not snapshot
        branch, requests = batch.begin(plan)
        warm = bool(batch.port)
        tmp = batch.home
        if os.getenv("LAB_ACCELERATE"):
            observations["acceleration"] = {"skipped_seconds": 0}
        observations["reuse"] = {"warm": warm, "branch": bool(branch)}
    project = tmp / "project"
    project.mkdir(exist_ok=True)
    base = tmp / "server"
    home = tmp / ".codex"
    home.mkdir(exist_ok=True)
    (home / "config.toml").write_text(f"""model_provider="lab"
model="gpt-6-luna"
[model_providers.lab]
name="lab"
base_url="http://127.0.0.1:{relay.server_port}/backend-api/codex"
wire_api="responses"
supports_websockets=false
requires_openai_auth=false
[model_providers.lab.auth]
command="/usr/bin/echo"
args=["fake"]
""")
    env = dict(
        GIT_ALLOW_PROTOCOL="file",
        HOME=str(tmp),
        T3CODE_HOME=str(base),
        CODEX_HOME=str(home),
        PATH=f"{Path(os.environ['LAB_CODEX']).parent}:/usr/bin:/bin",
        LANG="C.UTF-8",
        TZ="UTC",
    )
    if os.getenv("LAB_ACCELERATE"):
        env.update(
            {
                k: os.environ[k]
                for k in (
                    "LD_PRELOAD",
                    "FAKETIME_TIMESTAMP_FILE",
                    "FAKETIME_DONT_FAKE_MONOTONIC",
                    "FAKETIME_DISABLE_SHM",
                    "NO_FAKE_STAT",
                )
            }
        )
        env["FAKETIME_CACHE_DURATION"] = "1"
    if turn_reset:
        key = tmp / "test-key"
        key.write_text("fake")
        binary = tmp / "bin"
        binary.mkdir()
        (binary / "codex").symlink_to(Path(__file__).parents[2] / "scripts/codex_turn_reset.py")
        env.update(
            PATH=f"{binary}:{env['PATH']}",
            LB_CODEX_BINARY=os.environ["LAB_CODEX"],
            LB_RESET_PROVIDER="lab",
            LB_RESET_BASE_URL=f"http://127.0.0.1:{relay.server_port}/backend-api/codex",
            LB_RESET_KEY_FILE=str(key),
        )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    state = base / "userdata"
    if scheduled or batch:
        state.mkdir(parents=True, exist_ok=True)
        (state / "settings.json").write_text(json.dumps({"autoResumeLimitedThreads": True}))

    def cli(*args, expected=0):
        result = subprocess.run(
            [exe, *args, "--base-dir", str(base)], cwd=project, env=env, timeout=90, capture_output=True, text=True
        )
        if args[0] == "thread" and result.returncode in (0, 1):
            assert result.returncode == expected, "unexpected T3 turn status"
        assert result.returncode == expected, (args[0:2], result.returncode, result.stderr[:300], result.stdout[:300])
        return result.stdout

    @contextmanager
    def server():
        (state / "server-runtime.json").unlink(missing_ok=True)
        proc = subprocess.Popen(
            [exe, "serve", "--base-dir", str(base), "--host", "127.0.0.1", "--port", str(port), "--no-browser"],
            cwd=project,
            env=env,
            start_new_session=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 60
            while not (state / "server-runtime.json").exists():
                assert proc.poll() is None and time.monotonic() < deadline, "T3 failed to start"
                time.sleep(0.1)
            yield
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(8)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()

    with ExitStack() as local:
        reuse_server = batch and not plan.restart
        running = batch.stack if batch and reuse_server else local
        if branch:
            tid = branch
            assert replay is not None
            replay(requests)
            running.enter_context(server())
        else:
            if not warm:
                running.enter_context(server())
                if batch and reuse_server:
                    batch.port = relay.server_port
                if not snapshot or not restored:
                    cli("project", "add", str(project))
                    if snapshot:
                        snapshot.capture(state / "statev2.sqlite")
            prompt = f"{batch.marker}\nSay OK." if batch else "Say OK."
            turn = json.loads(
                cli(
                    "thread",
                    "start",
                    str(project),
                    prompt,
                    "--title",
                    "Benchmark",
                    "--provider",
                    "codex",
                    "--model",
                    "gpt-6-luna",
                    "--wait",
                    "--json",
                )
            )
            tid = turn["threadId"]
            if batch:
                assert tid not in batch.thread_ids
                batch.thread_ids.add(tid)
            for index in range(warmups):
                cli("thread", "send", tid, f"Warmup {index}.", "--wait", "--json")
            if restart or (plan and plan.restart == "before"):
                running.close()
                if batch:
                    batch.capture(plan, tid)
                running.enter_context(server())
        cli("thread", "send", tid, "Say OK again.", "--wait", "--json", expected=0 if completes else 1)
        if plan and plan.restart == "waiting":
            running.close()
            running.enter_context(server())
        with closing(sqlite3.connect((state / "statev2.sqlite").as_uri() + "?mode=ro", uri=True)) as db:

            def projection(table):
                rows = db.execute(
                    f"SELECT payload_json FROM orchestration_v2_projection_{table} WHERE thread_id=? ORDER BY ordinal",
                    (tid,),
                )
                return [json.loads(row[0]) for row in rows]

            observed_ms = int(time.time() * 1000)

            def observe(resumed=False):
                runs, items = projection("runs"), projection("turn_items")
                observations["runs"] = tuple(run["status"] for run in runs)
                observations["actions"] = sum(
                    row["type"] == "todo_list" and row["status"] == "completed" for row in items
                )
                failure = check_conversation(runs, items, completes=completes, resumed=resumed, warmups=warmups)
                if failure:
                    observations["runs"] = tuple(
                        "quota" if run["status"] == "failed" else run["status"] for run in runs
                    )
                return failure

            failure = observe()
            if scheduled:
                assert failure and failure.get("resetAt"), "stock T3 failed to expose the resume deadline"
                reset = datetime.fromisoformat(failure["resetAt"]).timestamp()
                deadline = time.monotonic() + 105
                if os.getenv("LAB_ACCELERATE"):
                    from tests.integration.client_acceleration import advance_when_armed

                    observations["acceleration"]["skipped_seconds"] = advance_when_armed(
                        db, tid, projection("runs")[-1]["id"], reset, deadline, opening=observations["opening"]
                    )
                while time.monotonic() < deadline:
                    runs = projection("runs")
                    if len(runs) >= 3 + warmups and runs[-1]["status"] not in ("running", "queued", "starting"):
                        break
                    time.sleep(0.4)
                assert observe(resumed=True) == failure
                runs = projection("runs")
                assert runs[-1]["usageLimitContinuationOfRunId"] == runs[-2]["id"]
                observations["requested"] = datetime.fromisoformat(runs[-1]["requestedAt"]).timestamp()
                assert reset <= observations["requested"] <= time.time(), "incorrect T3 resume dispatch"
            return failure, observed_ms
