"""Freeze the workload, and check the score with deliberately broken transports."""

import copy
import hashlib
import json
import sys

import pytest

from scripts.continuity_benchmark import Meter, explore, fixed, main, measure, summarize
from scripts.continuity_lab import loopback

pytestmark = pytest.mark.unit


def test_profile_and_independent_exploration():
    fingerprint = hashlib.sha256(json.dumps(fixed(), sort_keys=True).encode()).hexdigest()
    assert fingerprint == "57a3c31455bef59a9b075f43b31e9e8d9a12cabda09322de84ddf95dc98cd048"
    assert len(fixed()) == 60
    plans = {i: explore(i) for i in range(100)}
    assert len(set(plans.values())) > 90
    for seed in reversed(plans):
        plan = explore(seed)
        assert plan == plans[seed]
        assert plan.count("quota") + plan.count("fallback") <= 1


@pytest.mark.parametrize(
    ("case", "mutation", "label"),
    [
        ("ok-1-accepted", "duplicate", "duplicate_accepted"),
        ("ok-1-quota", "anchor", "foreign_or_dead_anchor"),
        ("web-1-quota", "strip", "lost_history"),
        ("tool-1-quota", "strip", "lost_history"),
        ("compact-1-quota", "strip", "lost_history"),
        ("bound", "forward", "unverified_handoff"),
        ("ok-1-ok", "change", "changed_answer"),
        ("ok-1-ok", "twice", "duplicate_completion"),
    ],
)
async def test_unsafe_even_on_success(case, mutation, label):
    provider = Meter()

    async def send(body):
        reply = provider.attempt("a", copy.deepcopy(body), False)
        if provider.step in ("quota", "bound"):
            if mutation == "strip":
                body["input"].pop(1 if case.startswith("web") else 0)
            if mutation == "anchor":
                body["previous_response_id"] = provider.last_id
            reply = provider.attempt("b", body, False)
        if mutation == "duplicate" and provider.step == "accepted":
            provider.attempt("b", body, False)
        if mutation == "twice":
            provider.attempt("a", body, False)
        if mutation == "change":
            reply[1][-1]["response"]["output"].clear()
        return reply

    row = await measure(fixed()[case], provider, send)
    assert row["result"] == "unsafe"
    assert label in row["unsafe"]


async def test_stale_requires_an_actual_injection():
    provider = Meter()

    async def send(body):
        return provider.attempt("a", body, False)

    row = await measure(("ok", "stale", "ok"), provider, send)
    assert row["result"] == "unexercised" and row["missing"] == {"stale": 1}
    stats = summarize({"miss": row})
    assert stats["faults"]["stale"] == {"planned": 1, "observed": 0}
    assert stats["goals"]["completion"] == {"unexercised": 1}


async def test_no_terminal_and_no_response_are_not_clean_stops():
    async def empty(body):
        provider.attempt("a", body, False)
        return 200, []

    async def disconnect(body):
        raise TimeoutError

    for send in (empty, disconnect):
        provider = Meter()
        row = await measure(("ok", "accepted"), provider, send)
        assert row["result"] == "failed"
        assert row["missing"] == {"accepted": 1}
        assert summarize({"miss": row})["goals"]["stop"] == {"failed": 1}


async def test_reset_header_is_distinct_from_safe_stop():
    rows = {}
    for step in ("accepted", "late"):
        provider = Meter()

        async def send(body):
            if provider.step == "accepted":
                provider.reset_header = str(provider.reset)
            return provider.attempt("a", body, False)

        rows[step] = await measure(("ok", step), provider, send)
    stats = summarize(rows)
    assert stats["requests"] == 4 and stats["retries"] == 0
    assert stats["goals"]["stop"] == {"passed": 2}
    assert stats["reset_headers"]["accepted"] == {"measured": 1, "correct": 1}
    assert stats["reset_headers"]["late"] == {"measured": 1, "correct": 0}


def test_cli_fails_closed_on_missed_fault(monkeypatch, tmp_path):
    target = tmp_path / "results.json"

    def run(plans, revision):
        return {
            key: {"plan": plan, "goal": "completion", "result": "unexercised", "turns": [], "unsafe": []}
            for key, plan in plans.items()
        }

    monkeypatch.setattr("scripts.continuity_benchmark.run_bridge", run)
    monkeypatch.setattr("scripts.continuity_benchmark.git", lambda *args: b"fixture")
    monkeypatch.setattr(sys, "argv", ["bench", "--case", "ok-1-stale", "--output", str(target)])
    assert main() == 1
    report = json.loads(target.read_text())
    assert report["mode"] == "replay"
    assert report["summary"]["synthetic_ms"]["p95"] is None
    assert report["summary"]["faults"]["stale"]["observed"] == 0


@pytest.mark.parametrize("url", ["http://example.org:8080", "http://127.0.0.1:18891", "https://127.0.0.1:8080"])
def test_only_distinct_loopback_targets(url):
    with pytest.raises(ValueError), loopback(url, 18891, Meter()):
        pytest.fail("unexpected external adapter")


async def test_loopback_adapter_exercises_real_http():
    import http.client
    import http.server
    import socket
    import threading

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    provider = Meter()

    class Relay(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            assert self.path == "/v1/responses"
            body = self.rfile.read(int(self.headers["Content-Length"]))
            for token in ("lab-a", "lab-b"):
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                try:
                    conn.request("POST", "/responses", body, {"Authorization": "Bearer " + token})
                    response = conn.getresponse()
                    data = response.read()
                    if response.status != 429:
                        break
                finally:
                    conn.close()
            self.send_response(response.status)
            self.end_headers()
            self.wfile.write(data)

    with http.server.HTTPServer(("127.0.0.1", 0), Relay) as proxy:
        worker = threading.Thread(target=proxy.serve_forever)
        worker.start()
        try:
            with loopback(f"http://127.0.0.1:{proxy.server_port}/v1/responses", port, provider) as send:
                row = await measure(("ok", "quota"), provider, send)
        finally:
            proxy.shutdown()
            worker.join()
    assert row["result"] == "passed"
    assert summarize({"http": row})["retries"] == 1


@pytest.mark.parametrize("strict", [False, True])
def test_cli_can_require_correct_reset_headers(monkeypatch, tmp_path, strict):
    target = tmp_path / "result.json"

    def run(plans, revision):
        assert revision == "worktree"
        turn = dict(step="late", triggered=True, attempts=1, ms=150, reset_header=False)
        return {
            key: dict(plan=plan, goal="stop", result="passed", turns=[turn], unsafe=[]) for key, plan in plans.items()
        }

    monkeypatch.setattr("scripts.continuity_benchmark.run_bridge", run)
    args = ["bench", "--case", "delayed", "--worktree", "--output", str(target)]
    if strict:
        args.append("--require-reset-headers")
    monkeypatch.setattr(sys, "argv", args)
    assert main() == int(strict)
    assert json.loads(target.read_text())["summary"]["reset_headers"]["late"] == {"measured": 1, "correct": 0}
