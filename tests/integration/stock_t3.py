"""Run the packaged T3 server and its own Codex driver in a disposable home."""

import json
import os
import signal
import socket
import sqlite3
import subprocess
import time
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path


def check_conversation(runs, items, *, completes, resumed=False):
    """Judge the final T3 transcript, including earlier turns that could have been overwritten."""
    expected = ["completed", "completed" if completes else "failed"]
    if resumed:
        expected.append("completed")
    assert [run["status"] for run in runs] == expected, "unexpected T3 turn status"
    errors = [item for item in items if item["type"] == "error" or item.get("failure")]
    assert [item["runId"] for item in errors] == ([] if completes else [runs[1]["id"]]), "unexpected T3 error"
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


def stock_t3(relay, tmp, case, *, completes, restart=False, turn_reset=False):
    exe = os.environ["LAB_SERVER"]
    project = tmp / "project"
    project.mkdir()
    base = tmp / "server"
    home = tmp / ".codex"
    home.mkdir()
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
    scheduled = case in ("stock-schedule", "stock-schedule-restart")
    if scheduled:
        state.mkdir(parents=True)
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

    # Always reap the owned process before reusing the same private home.
    with ExitStack() as running:
        running.enter_context(server())
        cli("project", "add", str(project))
        turn = json.loads(
            cli(
                "thread",
                "start",
                str(project),
                "Say OK.",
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
        if restart:
            running.close()
            running.enter_context(server())
        cli("thread", "send", tid, "Say OK again.", "--wait", "--json", expected=0 if completes else 1)
        if case == "stock-schedule-restart":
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
            failure = check_conversation(projection("runs"), projection("turn_items"), completes=completes)
            if scheduled:
                assert failure and failure.get("resetAt"), "stock T3 failed to expose the resume deadline"
                deadline = time.monotonic() + 105
                while time.monotonic() < deadline:
                    runs = projection("runs")
                    if len(runs) >= 3 and runs[-1]["status"] not in ("running", "queued", "starting"):
                        break
                    time.sleep(0.4)
                assert check_conversation(runs, projection("turn_items"), completes=False, resumed=True) == failure
            return failure, observed_ms
