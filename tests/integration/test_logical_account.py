"""Compare a logical account and an independently scoped pool at the HTTP boundary."""

import json
import os
import random
import time
from pathlib import Path

import pytest

from app.core.clients.proxy import ProxyResponseError
from app.core.errors import openai_error
from app.modules.proxy import api, service
from app.modules.proxy.load_balancer import LoadBalancer
from tests.integration.test_http_responses_bridge import _import_account, _install_bridge_settings
from tests.integration.test_proxy_transient_retry import _extract_events, _sse_event
from tests.integration.test_recovery_routes import ROUTES, refusal

pytestmark = pytest.mark.integration
PROFILE = Path(__file__).resolve().parents[2] / "docs/evidence/continuity-shapes-2026-12-21.json"
SHAPES = json.loads(PROFILE.read_text())["histories"]
CASES = ("success", "exhausted", "image", "audio")


def trials():
    if path := os.getenv("EQUIVALENCE_ROUTE_SHAPES"):
        for turn, p, q, width, stopped in json.loads(Path(path).read_text()):
            if width not in (2, 4) or not (1 <= p <= 1024 and 2 <= q <= 256):
                raise ValueError("invalid route shape")
            for route in ROUTES:
                yield turn, route, "exhausted" if stopped else "success", p + q, width
    else:
        for seed in range(int(os.getenv("EQUIVALENCE_PAIRS", "8"))):
            rng = random.Random(seed)
            key = rng.choices(list(SHAPES), weights=list(SHAPES.values()))[0]
            yield (
                seed,
                ROUTES[seed % 2],
                CASES[(seed // 2) % len(CASES)],
                sum(map(int, key.split("+"))),
                rng.randint(2, 4),
            )


@pytest.mark.parametrize("seed,route,kind,length,width", tuple(trials()))
async def test_logical_account(async_client, monkeypatch, seed, route, kind, length, width):
    rng = random.Random(seed)
    history = [
        {"role": "user" if i % 2 == 0 else "assistant", "content": str(i)}
        for i in range(length - 1 - int((length) % 2 == 0))
    ]
    if (length) % 2 == 0:
        history.insert(1, {"type": "compaction", "encrypted_content": "summary"})
    history.append({"role": "user", "content": "answer"})
    delays = [rng.randint(1, 12) for _ in range(width)]
    if kind != "exhausted":
        delays[-1] = 0
    _install_bridge_settings(monkeypatch, enabled=False)
    # Isolate the pre-commit path. Streaming after commitment has a separate client gate.
    for name in ("_HTTP_BRIDGE_STARTUP_ERROR_PROBE_SECONDS", "_STREAM_STARTUP_ERROR_PROBE_SECONDS"):
        monkeypatch.setattr(api, name, 15.0)
    ids = [await _import_account(async_client, f"member{i}", f"member{i}@example.com") for i in range(len(delays) + 1)]
    original = LoadBalancer.select_account
    now = int(time.time())
    scope = set()

    async def scoped(self, *args, **kwargs):
        allowed = kwargs.get("account_ids")
        kwargs["account_ids"] = scope if allowed is None else scope.intersection(allowed)
        return await original(self, *args, **kwargs)

    monkeypatch.setattr(LoadBalancer, "select_account", scoped)

    async def run(members, plan):
        nonlocal scope
        scope = set(members)
        attempts, bodies = [], []

        async def respond(payload, headers, access_token, account_id, **kwargs):
            attempts.append(account_id)
            bodies.append(json.dumps(payload.input, sort_keys=True))
            delay = plan[len(attempts) - 1]
            if delay:
                if rng.getrandbits(1):
                    raise ProxyResponseError(429, refusal(now, delay), failure_phase="status")
                yield _sse_event({"type": "response.failed", "response": refusal(now, delay)})
            elif kind in ("image", "audio"):
                raise ProxyResponseError(
                    400, openai_error("invalid_request_error", f"too much {kind}"), failure_phase="status"
                )
            else:
                item = {
                    "id": "msg_answer",
                    "type": "message",
                    "role": "assistant",
                    "status": "in_progress",
                    "content": [],
                }
                yield _sse_event(
                    {
                        "type": "response.created",
                        "response": {"id": "resp_answer", "status": "in_progress", "output": []},
                    }
                )
                yield _sse_event({"type": "response.output_item.added", "output_index": 0, "item": item})
                yield _sse_event(
                    {
                        "type": "response.output_text.delta",
                        "item_id": "msg_answer",
                        "output_index": 0,
                        "content_index": 0,
                        "delta": f"answer-{seed}",
                    }
                )
                item = {
                    **item,
                    "status": "completed",
                    "content": [{"type": "output_text", "text": f"answer-{seed}", "annotations": []}],
                }
                yield _sse_event({"type": "response.output_item.done", "output_index": 0, "item": item})
                yield _sse_event(
                    {
                        "type": "response.completed",
                        "response": {
                            "id": "resp_answer",
                            "status": "completed",
                            "output": [item],
                            "usage": {"input_tokens": 1, "output_tokens": 1},
                        },
                    }
                )

        monkeypatch.setattr(service, "core_stream_responses", respond)
        reply = await async_client.post(
            route, json=dict(model="gpt-5.4", input=history, stream=True, instructions="Continue.")
        )
        assert len(attempts) == len(set(attempts)) == len(plan), (
            seed,
            reply.status_code,
            reply.text[:450],
            len(history),
        )
        assert len(set(bodies)) == 1
        if kind == "success":
            assert reply.status_code == 200
            events = [
                e
                for e in _extract_events(reply.text.splitlines())
                if e["type"] not in ("codex.keepalive", "response.created")
            ]
            assert [e["delta"] for e in events if e["type"] == "response.output_text.delta"] == [f"answer-{seed}"]
            assert [
                e["type"]
                for e in events
                if e["type"] in ("response.completed", "response.failed", "error", "response.incomplete")
            ] == ["response.completed"]
            assert events[-1]["response"]["output"][0]["content"][0]["text"] == f"answer-{seed}"
            assert events[-1]["response"]["id"] == "resp_answer"
            return bodies[0], events
        error = reply.json()["error"]
        if kind == "exhausted":
            assert reply.status_code == 429 and error["code"] == "usage_limit_reached"
            assert error["resets_at"] == now + min(plan) * 3600
        else:
            assert reply.status_code == 400 and error["code"] == "invalid_request_error"
            assert error["message"] == f"too much {kind}"
        return bodies[0], (reply.status_code, error["code"], error["message"], error.get("resets_at"))

    control = await run(ids[:1], [min(delays)])
    pooled = await run(ids[1:], delays)
    assert control == pooled
