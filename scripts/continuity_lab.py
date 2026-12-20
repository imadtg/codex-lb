"""Deterministic Responses conversations. Standard library only, synthetic loopback accounts."""

from __future__ import annotations

import argparse
import asyncio
import http.client
import http.server
import json
import random
import threading
import time
from collections.abc import Awaitable, Callable
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

Body = dict[str, Any]
Reply = tuple[int, list[Body]]
MARKER = "ws_request_header_x_openai_internal_codex_responses_lite"
BUNDLE = {"type": "additional_tools", "role": "developer", "tools": [{"type": "custom", "name": "shell"}]}
BASE = {"type": "message", "id": "msg_base", "role": "developer", "content": [{"type": "input_text", "text": "lab"}]}
SEARCH = {"type": "web_search", "external_web_access": False}
CASES = {
    "handoff": ("ok", "quota", "stale", "ok"),
    "catalog": ("lite", "standard", "lite"),
    "fallback": ("lite", "fallback", "lite"),
    "exhausted": ("ok", "exhausted"),
    "accepted": ("ok", "accepted"),
    "visible": ("ok", "visible"),
    "compaction": ("compact", "quota"),
    "tool": ("tool", "quota"),
    "cipher": ("ok", "cipher"),
}


def generate(seed: int, length: int) -> tuple[str, ...]:
    """One handoff or exhaustion per two-account pool. The seed fixes every transition."""
    rng = random.Random(seed)
    steps = [rng.choice(("ok", "lite", "compact", "tool"))]
    spent = False
    for _ in range(length - 2):
        choices = ["ok", "ok", "stale"]
        if steps[0] == "lite":
            choices += ["standard", "lite"]
        if not spent:
            choices.append("quota")
        steps.append(rng.choice(choices))
        spent |= steps[-1] == "quota"
    return (*steps, rng.choice(("ok", "accepted", "visible", "exhausted")))


@dataclass
class Provider:
    reset: int
    step: str = ""
    owner: str | None = None
    attempts: list[tuple[str, Body, bool]] = field(default_factory=list)
    reset_header: str | None = None
    serial: int = 0
    expired: set[str] = field(default_factory=set)
    unique_replies: bool = False

    def attempt(self, account: str, body: Body, lite: bool) -> Reply:
        self.attempts.append((account, body, lite))
        self.serial += 1
        rid = f"resp_lab_{self.serial}"
        created = {"type": "response.created", "response": {"id": rid, "status": "in_progress", "object": "response"}}
        anchor = body.get("previous_response_id")
        if self.step == "stale" and anchor:
            detail = {
                "code": "previous_response_not_found",
                "param": "previous_response_id",
                "type": "invalid_request_error",
                "message": f"Previous response with id '{anchor}' not found.",
            }
            return 400, [{"type": "error", "status": 400, "error": detail}]
        if self.step == "cipher" and any(x.get("type") == "compaction" for x in body["input"]):
            return 400, [
                {
                    "type": "error",
                    "status": 400,
                    "error": {
                        "code": "invalid_encrypted_content",
                        "type": "invalid_request_error",
                        "message": "Invalid encrypted content",
                    },
                }
            ]
        if self.step in ("quota", "fallback", "bound") and account == self.owner:
            self.expired.add(account)
        if self.step == "exhausted" or account in self.expired or self.step in ("accepted", "visible", "late"):
            error = {
                "code": "usage_limit_reached",
                "type": "usage_limit_reached",
                "message": "Window exhausted",
                "resets_at": self.reset,
            }
            if self.step in ("accepted", "visible", "late"):
                frames = [created]
                if self.step == "visible":
                    frames.append({"type": "response.output_text.delta", "delta": "partial", "output_index": 0})
                return 200, [
                    *frames,
                    {"type": "response.failed", "response": {"id": rid, "status": "failed", "error": error}},
                ]
            return 429, [{"type": "error", "status": 429, "error": error}]
        self.owner = account
        output = {
            "type": "message",
            "role": "assistant",
            "phase": "final_answer",
            "content": [{"type": "output_text", "text": f"receipt {self.serial}" if self.unique_replies else "OK"}],
        }
        if self.step == "web":
            output["content"] = [{"type": "output_text", "text": "Archive checksum 1234"}]
        if self.step == "tool":
            output = {"type": "function_call", "name": "lookup", "arguments": "{}", "call_id": "call_1"}
        response = {
            "id": rid,
            "object": "response",
            "status": "completed",
            "output": [output],
            "usage": {"input_tokens": 8, "output_tokens": 2, "total_tokens": 10},
        }
        done = {"type": "response.output_item.done", "output_index": 0, "item": output}
        added = {**done, "type": "response.output_item.added"}
        return 200, [created, added, done, {"type": "response.completed", "response": response}]


class UnsafeReplay(AssertionError):
    """Stable labels for violations that a successful response may conceal."""


def verify(step: str, sent: Body, result: Reply, provider: Provider, owner: str | None, spent: set[str]) -> None:
    """Independent safety and progress checks over observed dispatches and client events."""
    status, frames = result
    calls = provider.attempts
    assert calls and len(calls) <= 2, (step, "attempt count", len(calls))
    assert all(a not in spent for a, _, _ in calls), (step, "reused exhausted account")
    if owner:
        assert calls[0][0] == owner, (step, "lost healthy owner")
    terminals = [f for f in frames if f.get("type") in ("response.completed", "response.failed", "error")]
    assert len(terminals) == 1, (step, "terminal count", len(terminals), status)
    terminal = terminals[0]
    if step in ("accepted", "visible", "late"):
        assert len(calls) == 1 and terminal["type"] == "response.failed", "replayed an accepted operation"
        assert sum(f.get("delta") == "partial" for f in frames) == int(step == "visible")
        assert terminal["response"]["error"]["resets_at"] == provider.reset
        return
    if step == "bound":
        assert len(calls) == 1 and terminal["type"] == "error" and status == 502, "moved unverified web history"
        return
    if step == "exhausted":
        assert len({a for a, _, _ in calls} | spent) == 2 and status == 429
        assert terminal["error"]["resets_at"] == provider.reset
        return
    if step == "cipher":
        assert len(calls) == 1 and terminal["type"] != "response.completed", "dropped the only summary"
        return
    assert status == 200 and terminal["type"] == "response.completed", (step, status, terminal["type"])
    account, body, lite = calls[-1]
    if step in ("quota", "fallback"):
        assert len(calls) == 2 and account != owner
        spent.add(calls[0][0])
    if account != owner or len(calls) > 1:
        if body.get("previous_response_id"):
            raise UnsafeReplay("foreign_or_dead_anchor")
    expected = sent["input"][1:] if step in ("standard", "fallback") else sent["input"]
    if body.get("previous_response_id"):
        if not body["input"] or body["input"][-1] != expected[-1]:
            raise UnsafeReplay("lost_delta")
    else:

        def strip_ids(items):
            return [{k: v for k, v in item.items() if k != "id"} for item in items]

        if strip_ids(body["input"]) != strip_ids(expected):
            raise UnsafeReplay("lost_history")
    if step in ("standard", "fallback"):
        assert not lite and body["tools"] == [SEARCH], "historical Lite marker overrode current tools"
    if step == "lite" and not body.get("previous_response_id"):
        assert lite, "lost Lite mode"


async def play(plan: tuple[str, ...], provider: Provider, send: Callable[[Body], Awaitable[Reply]]) -> None:
    history: list[Body] = [BUNDLE, BASE] if plan[0] == "lite" else []
    if plan[0] == "compact":
        history.append({"type": "compaction", "encrypted_content": "synthetic-summary"})
    spent: set[str] = set()
    owner = None
    for i, step in enumerate(plan):
        provider.step = step
        provider.attempts.clear()
        if i and plan[i - 1] == "web":
            url = "https://example.org/archive"
            actions = [
                {"type": "search", "query": "archive", "queries": ["archive", "hash"]},
                {"type": "open_page", "url": url},
                {"type": "find_in_page", "url": url, "pattern": "checksum"},
            ]
            if step == "bound":
                actions[-1]["file_id"] = "file_bound"
            history[-1:-1] = [
                {"type": "web_search_call", "status": "completed", "id": f"ws_{n}", "action": action}
                for n, action in enumerate(actions)
            ]
        if step == "cipher":
            history.append({"type": "compaction", "encrypted_content": "rejected-summary"})
        if history and history[-1].get("type") == "function_call":
            history.append({"type": "function_call_output", "call_id": "call_1", "output": "receipt"})
        else:
            history.append({"role": "user", "content": f"turn {i}"})
        body: Body = {"model": "gpt-5.4", "instructions": "", "stream": True, "input": list(history)}
        if step in ("standard", "fallback"):
            body.update(tools=[SEARCH], input=[{**BASE, "id": f"msg_{i}"}, *history])
        result = await send(body)
        verify(step, body, result, provider, owner, spent)
        owner = provider.attempts[-1][0]
        for event in result[1]:
            if event.get("type") == "response.completed":
                history.extend(event["response"]["output"])


def decode(status: int, data: str) -> Reply:
    if data.lstrip().startswith("{"):
        return status, [{**json.loads(data), "type": "error"}]
    return status, [
        json.loads(line[5:])
        for line in data.splitlines()
        if line.startswith("data:") and line[5:].strip() not in ("", "[DONE]")
    ]


def main() -> None:
    if not __debug__:
        raise RuntimeError("The lab requires Python assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True, help="Isolated loopback proxy Responses URL")
    parser.add_argument("--port", type=int, default=18891, help="Fake provider port")
    parser.add_argument("--case", choices=CASES, default="handoff")
    parser.add_argument("--seed", type=int)
    args = parser.parse_args()
    plan = CASES[args.case] if args.seed is None else generate(args.seed, 6)
    provider = Provider(int(time.time()) + 3600)

    with loopback(args.url, args.port, provider) as send:
        asyncio.run(play(plan, provider, send))
        print("passed", *plan)


@contextmanager
def loopback(endpoint: str, port: int, provider: Provider):
    url = urlsplit(endpoint)
    if url.scheme != "http" or url.hostname != "127.0.0.1" or not url.port or url.port == port or not 0 < port < 65536:
        raise ValueError("use two distinct loopback HTTP ports")

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:
            pass

        def do_POST(self):
            token = self.headers.get("Authorization", "").removeprefix("Bearer ")
            if token not in ("lab-a", "lab-b"):
                return self.send_error(403)
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            status, events = provider.attempt(
                token, body, self.headers.get("X-OpenAI-Internal-Codex-Responses-Lite") == "true"
            )
            self.send_response(status)
            self.send_header("Content-Type", "application/json" if status >= 400 else "text/event-stream")
            self.end_headers()
            if status >= 400:
                self.wfile.write(json.dumps({"error": events[0]["error"]}).encode())
            else:
                for event in events:
                    if provider.step == "late" and event["type"] == "response.failed":
                        time.sleep(0.15)
                    self.wfile.write(("data: " + json.dumps(event) + "\n\n").encode())

    async def send(body: Body) -> Reply:
        conn = http.client.HTTPConnection("127.0.0.1", url.port, timeout=15)
        try:
            conn.request(
                "POST",
                url.path,
                json.dumps(body),
                {
                    "Content-Type": "application/json",
                    "Authorization": "Bearer lab-client",
                    "session_id": "lab",
                    "thread-id": "lab",
                    "originator": "codex_cli_rs",
                },
            )
            response = conn.getresponse()
            provider.reset_header = response.getheader("x-codex-primary-reset-at")
            return decode(response.status, response.read().decode())
        finally:
            conn.close()

    with http.server.HTTPServer(("127.0.0.1", port), Handler) as server:
        worker = threading.Thread(target=server.serve_forever)
        worker.start()
        try:
            yield send
        finally:
            server.shutdown()
            worker.join()


if __name__ == "__main__":
    main()
