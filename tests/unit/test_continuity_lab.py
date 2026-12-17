"""Exercise the real replay decision under generated histories."""

import copy
import json
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.modules.proxy.replay_safety import durable_tool_call_identity, project_codex_replay_input

pytestmark = pytest.mark.unit


@settings(max_examples=500, derandomize=True, deadline=None)
@given(
    st.lists(st.sampled_from(["reply", "compact", "reason", "tool", "search"]), max_size=16),
    st.lists(st.text(alphabet="abc123", min_size=1, max_size=12), min_size=1, max_size=4),
    st.sampled_from(["ok", "drop", "mutate", "orphan", "repeat", "pinned", "swap", "type"]),
)
def test_history(prefix, arguments, fault):
    items: list[Any] = [{"role": "user", "content": "start"}]
    for index, kind in enumerate(prefix):
        if kind == "tool":
            items.extend(
                [
                    {"type": "function_call", "name": "lookup", "call_id": f"h{index}", "arguments": "{}"},
                    {"type": "function_call_output", "call_id": f"h{index}", "output": "receipt"},
                ]
            )
        elif kind == "search":
            items.append({"type": "web_search_call", "status": "completed", "action": {"type": "search", "query": "q"}})
        elif kind == "reply":
            items.extend(
                [
                    {"role": "assistant", "content": [{"type": "output_text", "text": "reply"}]},
                    {"role": "user", "content": "more"},
                ]
            )
        else:
            items.append(
                {"type": "reasoning" if kind == "reason" else "compaction", "encrypted_content": f"opaque{index}"}
            )
    count = len(items)
    manifest: dict[str, str] = {}
    calls = []
    results = []
    for i, text in enumerate(arguments):
        cid = f"c{i}"
        call = {"type": "function_call", "name": "lookup", "arguments": json.dumps({"q": text}), "call_id": cid}
        identity = durable_tool_call_identity(call)
        assert identity
        manifest[cid] = identity
        calls.append(call)
        results.append({"type": "function_call_output", "call_id": cid, "output": f"receipt-{i}"})
    if fault == "drop":
        results.pop()
    elif fault == "mutate":
        calls[0]["arguments"] = "{}"
    elif fault == "orphan":
        results[-1]["call_id"] = "unseen"
    elif fault == "repeat":
        results.extend(results[:1])
    elif fault == "pinned":
        results[0]["file_id"] = "file_local"
    elif fault == "swap":
        results.reverse()
    elif fault == "type":
        results[0]["type"] = "custom_tool_call_output"
    items.extend([*calls, *results])
    before = copy.deepcopy(items)
    actual = project_codex_replay_input({"input": items}, stored_count=count, pending_tool_calls=manifest)
    if fault == "ok" or (fault == "swap" and len(arguments) == 1):
        assert actual == before
    else:
        assert actual is None
    assert items == before
