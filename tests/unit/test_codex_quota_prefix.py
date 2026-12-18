"""Only a short, attributable prefix can affect the native HTTP headers."""

import json
import time

import pytest

from app.modules.proxy.api import _probe_stream_startup_error

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("middle", "terminal_id", "expected"),
    [
        (["in_progress", "output_item.added", "content_part.added", "output_text.delta"], "r", True),
        (["output_text.delta"] * 2, "r", False),
        (["in_progress"] * 7, "r", False),
        (["function_call_arguments.delta"], "r", False),
        (["in_progress"], "other", False),
        (["large"], "r", False),
    ],
)
async def test_quota_prefix_is_bounded_and_keeps_every_event(middle, terminal_id, expected):
    reset = int(time.time()) + 3600
    error = {"type": "usage_limit_reached", "code": "usage_limit_reached", "resets_at": reset}
    events = [{"type": "response.created", "response": {"id": "r"}}]
    for kind in middle:
        if kind == "large":
            events.append({"type": "response.in_progress", "padding": "x" * 16384})
        else:
            events.append({"type": "response." + kind})
    events.append({"type": "response.failed", "response": {"id": terminal_id, "error": error}})
    blocks = ["data: " + json.dumps(event) + "\n\n" for event in events]
    reads = []

    async def source():
        for block in blocks:
            reads.append(block)
            yield block

    headers = {}
    stream, refusal = await _probe_stream_startup_error(
        source(), codex_reset_headers=headers, handoff_task_sink=[], timeout_seconds=2
    )
    assert refusal is None
    assert headers.get("x-codex-primary-reset-at") == (str(reset) if expected else None)
    if not expected and terminal_id == "r":
        assert reads == blocks[:-1]
    assert [block async for block in stream] == blocks
