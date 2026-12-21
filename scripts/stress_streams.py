"""Generate committed provider failures and inspect the proxy's serialized SSE."""

from __future__ import annotations

import inspect
from datetime import UTC, datetime
from itertools import product
from typing import cast

from app.core.errors import OpenAIErrorEnvelope
from app.core.utils.sse import format_sse_event, parse_sse_data_json
from app.modules.proxy import api, turn_reset

NOW = 1_800_000_000
LIMIT = "usage_limit_reached"
SHAPES = {
    "coded": {"code": LIMIT},
    "typed": {"type": LIMIT},
    "plain": {},
    "throttle": {"code": "rate_limit_exceeded"},
    "invalid": {"code": "invalid_request_error"},
}
TIMES = {
    "absolute": ({"resets_at": NOW + 301}, NOW + 301),
    "relative": ({"resets_in_seconds": 120}, NOW + 120),
    "both": ({"resets_at": NOW + 42, "resets_in_seconds": 10}, NOW + 42),
    "stale": ({"resets_at": NOW - 1}, None),
    "absent": ({}, None),
}
AXES = (
    ("codex", "native", "v1", "passthrough"),
    ("silent", "created", "visible"),
    ("raised", "failed", "error"),
    ("same", "other", "missing"),
    tuple(SHAPES),
    tuple(TIMES),
)


class Clock:
    def time(self) -> float:
        return NOW

    def monotonic(self) -> float:
        return 0

    def now(self) -> datetime:
        return datetime.fromtimestamp(NOW, UTC)


async def observe(client, phase, source, identity, shape, timing):
    timing_fields, deadline = TIMES[timing]
    error = {"message": "The usage limit has been reached", "param": "model", **SHAPES[shape], **timing_fields}
    response = {} if identity == "missing" else {"id": "r" if identity == "same" else "peer"}
    clock = Clock()
    receipt = turn_reset.TurnReset(clock)

    async def frames():
        if phase != "silent":
            yield format_sse_event({"type": "response.created", "response": {"id": "r", "output": []}})
        if phase == "visible":
            yield format_sse_event({"type": "response.output_text.delta", "delta": "visible", "output_index": 0})
        if source == "raised":
            raise api.ProxyResponseError(429, cast(OpenAIErrorEnvelope, {"error": error, "response": response}))
        if source == "failed":
            yield format_sse_event({"type": "response.failed", "response": {**response, "error": error}})
        else:
            yield format_sse_event({"type": "error", "error": error})

    # Only the injection points changed on the older control build.
    convert = api._stream_response_error_events
    normalize = api._normalize_public_responses_stream
    if "clock" in inspect.signature(convert).parameters:
        stream = convert(frames(), owns_reservation=False, reservation=None, clock=clock)
    else:
        stream = convert(frames(), owns_reservation=False, reservation=None)
    subscription = (
        {"subscription_stream": client != "passthrough"}
        if "subscription_stream" in inspect.signature(normalize).parameters
        else {}
    )
    blocks = [
        line
        async for line in normalize(
            stream,
            enforce_openai_sdk_contract=client == "v1",
            codex_stream=client == "codex",
            clock=clock,
            reset_receipt=receipt,
            **subscription,
        )
    ]
    events = []
    for line in blocks:
        if line.strip() == "data: [DONE]":
            continue
        event = parse_sse_data_json(line)
        if event is None:
            return ["malformed_stream"]
        events.append(event)
    if not events:
        return ["malformed_stream"]
    terminal = [
        e for e in events if e["type"] in ("response.failed", "response.completed", "response.incomplete", "error")
    ]
    if len(terminal) != 1 or terminal[0] is not events[-1] or terminal[0]["type"] not in ("response.failed", "error"):
        return ["terminal_count"]
    issues = []
    if [e.get("delta") for e in events if e["type"] == "response.output_text.delta"] != (
        ["visible"] if phase == "visible" else []
    ):
        issues.append("changed_text")
    envelope = terminal[0].get("response", terminal[0])
    detail = envelope.get("error") if isinstance(envelope, dict) else None
    if not isinstance(detail, dict):
        return ["malformed_error"]
    if source == "failed" and client != "v1":
        if blocks[-1].strip() != "data: [DONE]" or len(blocks) != len(events) + 1:
            issues.append("done")
        if phase == "silent" and len(events) != 1:
            issues.append("extra_event")
        if terminal[0]["type"] != "response.failed" or not isinstance(terminal[0].get("response"), dict):
            issues.append("lost_failure")
        if client == "passthrough":
            if detail != error or receipt.deadline is not None:
                issues.append("subscription_leak")
            return issues
        if client == "native":
            if any(detail.get(k) != error[k] for k in ("message", "param")):
                issues.append("lost_detail")
            if shape in ("throttle", "invalid") and detail != error:
                issues.append("unrelated_failure")
    quota = shape in ("plain", "typed", "coded")
    code = ("insufficient_quota" if client == "codex" else LIMIT) if quota else error["code"]
    if detail.get("code") != code or (quota and detail.get("type") != LIMIT):
        issues.append(f"class/{client}/{source}/{shape}")
    if quota and detail.get("resets_at") != deadline:
        issues.append(f"deadline/{client}/{phase}/{source}/{shape}")
    if source == "raised" and phase != "silent":
        expected_id = "peer" if identity == "other" else "r"
        if not isinstance(envelope, dict) or envelope.get("id") != expected_id:
            issues.append(f"identity/{phase}/{identity}")
    match = phase == "silent" or identity != "other"
    if receipt.deadline != (deadline if match and quota and client == "codex" else None):
        issues.append(f"receipt/{phase}/{source}/{identity}")
    return issues


def cases():
    # Top-level error events carry no nested response id.
    for case in product(*AXES):
        if case[2] == "error" and case[3] != "missing":
            continue
        if case[0] == "passthrough" and case[2] != "failed":
            continue
        yield case
