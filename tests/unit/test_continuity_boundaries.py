"""Compare real replay decisions with separately constructed expected histories."""

import random
from copy import deepcopy
from itertools import product
from typing import Any, cast

import pytest

from app.core.types import JsonValue
from app.modules.proxy import replay_safety as safety
from app.modules.proxy import service
from app.modules.proxy.replay_relocation import RelocationInputs, VerifiedCodexPrefix, decide_relocation
from scripts.check_conversation import ANSWER, ASK, CALL, NEXT, OUTPUT, PREFIX, RESULT
from scripts.virtual_conversation import TRANSPORT

pytestmark = pytest.mark.unit
META = "internal_chat_message_metadata_passthrough"
LOCAL = {"type": "namespace", "name": "local", "tools": [{"name": "read", "defer_loading": True}]}
BUNDLE = {**PREFIX["lite"], "tools": [LOCAL]}
MARKER = {"type": "web_search_call", "status": "completed"}


def relocate(body, count, transport):
    return decide_relocation(
        RelocationInputs(
            payload=deepcopy(body),
            transport=transport,
            evidence="definitive",
            codex_prefix=VerifiedCodexPrefix(count, {}),
        )
    )


@pytest.mark.parametrize("seed", range(12))
def test_successive_transfers(seed):
    rng = random.Random(seed)
    prefix: list[Any] = [ASK]
    transports = list(TRANSPORT)
    for hop in range(9):
        if hop % len(transports) == 0:
            rng.shuffle(transports)
        transport = transports[hop % len(transports)]
        uid = f"{seed}-{hop}"
        fingerprint = service._fingerprint_input_items(prefix)
        call = {**CALL, "call_id": uid, "arguments": uid}
        receipt = {**RESULT, "call_id": uid, "output": f"receipt-{uid}"}
        answer = {**ANSWER, "phase": "final_answer", "content": [{"type": "output_text", "text": uid}]}
        follow = {**NEXT, "content": [{"type": "input_text", "text": f"next-{uid}"}]}
        reasoning = {**OUTPUT["reasoning"], "encrypted_content": uid}
        search = rng.choice([MARKER, OUTPUT["search"]])
        # Previous operations are part of the raw prefix on the next account.
        new = [reasoning, search, answer, follow]
        raw: list[Any] = [*prefix, *[{**item, "id": f"msg_{i}"} for i, item in enumerate(new)]]
        expected = [*prefix, reasoning, *([search] if "action" in search else []), answer, follow]
        body = {"model": "gpt-5.4", "input": raw}
        count = len(prefix)
        prefixes = dict(safety.input_prefix_fingerprints(raw))
        for length in (1, count, len(raw) - 1):
            assert prefixes[length] == service._fingerprint_input_items(raw[:length])
        changed = deepcopy(raw)
        changed[rng.randrange(count)]["id"] = "edited"
        assert not service._input_prefix_matches_stored_context(
            changed, stored_count=count, stored_fingerprint=fingerprint
        )
        assert service._input_prefix_matches_stored_context(raw, stored_count=count, stored_fingerprint=fingerprint)
        verdict = relocate(body, count, transport)
        assert verdict.movable and verdict.body == {**body, "input": expected}, (seed, hop, transport)
        neutral = safety.project_responses_input_for_account_neutral_fresh_replay(deepcopy(raw), stored_count=count)
        assert neutral and neutral.input_items == [
            item for item in expected if item.get("type") not in ("reasoning", "web_search_call")
        ]
        # Simulate an additional completed local exchange before the next move.
        prefix = [*verdict.body["input"], call, receipt, answer, follow]
        if hop % 3 == 0:
            prefix.insert(0, {**PREFIX["compact"], "encrypted_content": uid})


def variants():
    # A legal wire object and one independently chosen invalid field at a time.
    for field, good, bad in [
        ("create_time", 123, True),
        ("content_item_kinds", ["text"], [None]),
        ("turn_id", "t", ""),
        ("unknown", None, "opaque"),
    ]:
        for valid in (True, False):
            metadata = {"turn_id": "t"}
            if not valid or good is not None:
                metadata[field] = good if valid else bad
            yield [dict(ASK, **{META: metadata})], {}, valid, "input_metadata"
    for item in [
        {**LOCAL, "tools": []},
        {**LOCAL, "tools": None},
        {**LOCAL, "tools": [{"name": "read", "type": "custom"}]},
        {**LOCAL, "tools": [{"type": "web_search"}]},
        {**LOCAL, "tools": [{"name": "read", "defer_loading": 1}]},
        {**LOCAL, "account": "owner"},
        LOCAL,
    ]:
        for inline in (True, False):
            tools = {"tools": [item]}
            yield (
                ([{**BUNDLE, **tools}, ASK] if inline else [ASK]),
                ({} if inline else tools),
                item is LOCAL or item["tools"] == [{"name": "read", "type": "custom"}],
                "tool_declarations",
            )
    for good, field, bad in [
        ({"type": "search", "query": "q"}, "query", " "),
        ({"type": "search", "queries": ["q"]}, "source", "private"),
        ({"type": "open_page", "url": "https://example.org"}, "url", "https://x y.org"),
        ({"type": "find_in_page", "url": "https://example.org", "pattern": "q"}, "pattern", ""),
    ]:
        for action in (good, {**good, field: bad}):
            yield [ASK, {**MARKER, "action": action}], {}, action == good, "projection_rejected"
    for execution, status, matching in product(("client", "server"), ("completed", "in_progress"), (True, False)):
        pair = dict(call_id="a", execution=execution, status=status)
        call = dict(pair, type="tool_search_call", arguments={"query": "lookup"})
        output = dict(pair, type="tool_search_output", tools=[LOCAL], call_id="a" if matching else "b")
        yield (
            [ASK, call, output],
            {},
            execution == "client" and status == "completed" and matching,
            "projection_rejected",
        )
    for status in ("failed", "in_progress"):
        yield [ASK, {**OUTPUT["search"], "status": status}], {}, False, "projection_rejected"
    yield [ASK], {"client_metadata": {"account_id": "bound"}}, False, "client_metadata"
    yield [ASK, {"type": "agent_message", "content": []}], {}, False, "projection_rejected"
    for key in ("conversation", "previous_response_id", "prompt", "unexpected"):
        yield [ASK], {key: "bound"}, False, "projection_rejected"
    for field in ("turn_id", "session_id", "root_turn_id", "thread_id", "originator"):
        yield [ASK], {"client_metadata": {field: " "}}, False, "client_metadata"


@pytest.mark.parametrize("transport", TRANSPORT)
@pytest.mark.parametrize("variant", list(variants()), ids=lambda v: "legal" if v[2] else v[3])
def test_history_envelope(transport, variant):
    items, controls, valid, reason = variant
    body: dict[str, Any] = {"model": "gpt-5.4", "input": [*items, ANSWER, NEXT], **controls}
    verdict = relocate(body, len(items), transport)
    assert verdict.movable == valid, (transport, verdict.decline_reason)
    assert verdict.body == (body if valid else None)
    if not valid:
        assert safety.codex_projection_rejection_reason(body) == reason


@pytest.mark.parametrize("phase", ["final_answer", "commentary"])
@pytest.mark.parametrize("bundle", [False, True])
def test_instruction_transition(phase, bundle):
    update = BUNDLE if bundle else {"role": "developer", "content": "Prefer concise replies."}
    for transport in TRANSPORT:
        body = {"model": "gpt-5.4", "input": [ASK, {**ANSWER, "phase": phase}, update, NEXT]}
        verdict = relocate(body, 1, transport)
        assert verdict.body == (body if phase == "final_answer" else None)


def test_exchange_boundaries():
    # Truncate at every boundary of a compacted turn.
    for older, summary, phase in product(
        ([], [ASK, ANSWER]), ([], [PREFIX["compact"]]), ("final_answer", "commentary")
    ):
        answer = {**ANSWER, "phase": phase}
        exchange = [*older, ASK, *summary, answer]
        for n in range(len(exchange) + 1):
            items: list[Any] = [*exchange[:n], NEXT]
            complete = n > 0 and items[-2].get("role") == "assistant" and items[-2].get("phase") != "commentary"
            actual = safety.project_http_quota_history({"model": "gpt-5.4", "input": deepcopy(items)})
            assert actual == (items if complete else None), (n, phase, older, summary)
    for tail in ([NEXT], [PREFIX["compact"], NEXT], [PREFIX["compact"], ANSWER, NEXT]):
        assert safety.project_http_quota_history({"model": "gpt-5.4", "input": cast(list[JsonValue], tail)}) is None


@pytest.mark.parametrize(
    "length,position,field",
    tuple(product((3, 69, 81), ("first", "last", "next"), ("valid", "hook", "namespace", "resource"))),
)
def test_long_metadata(length, position, field):
    """Cross the stored boundary on either side of a two-item continuation."""
    prefix = [ASK, *[item for _ in range(length // 2) for item in (ANSWER, NEXT)]]
    items: list[dict[str, Any]] = [*prefix, ANSWER, NEXT]
    index = {"first": 0, "last": length - 1, "next": length + 1}[position]
    provenance: dict[str, Any] = {"type": "harness", "hook": False, "namespace": "clock"}
    provenance.update(
        {"valid": {}, "hook": {"hook": 1}, "namespace": {"namespace": ""}, "resource": {"file_id": "owned"}}[field]
    )
    metadata = {
        "turn_id": "turn",
        "content_item_kinds": ["model.base_instructions"],
        "content_item_metadata": [{"provenance": provenance}],
    }
    items[index] = {**items[index], META: metadata}
    body: dict[str, Any] = {"model": "gpt-5.4", "input": items, "reasoning": {"context": "all_turns"}}
    assert safety.project_codex_unanchored_input(body) == (items if field == "valid" else None)
    for transport in TRANSPORT:
        verdict = relocate(body, length, transport)
        assert verdict.movable == (field == "valid"), (transport, verdict.decline_reason)
        assert verdict.body == (body if field == "valid" else None)


@pytest.mark.parametrize(
    "kind,offset,position,anchored",
    tuple(product(("audio", "file", "tool"), (-1, 0, 1), ("history", "recent", "tail"), (False, True))),
)
def test_payload_boundaries(kind, offset, position, anchored):
    from app.core.clients import proxy as client
    from app.modules.proxy._service.streaming import helpers

    # Two-byte characters distinguish bytes from character counts at the limits.
    size = (32768 if kind == "tool" else 65536) + offset
    data = "é" * (size // 2) + "x" * (size % 2)
    target = {
        "audio": {"type": "input_audio", "input_audio": {"data": data, "format": "wav"}},
        "file": {"type": "input_file", "file_data": data, "filename": "report.txt"},
        "tool": {**RESULT, "output": data},
    }[kind]
    pairs = [CALL, target] if kind == "tool" else [target]
    tail = [dict(ANSWER, content=[{"type": "output_text", "text": str(i)}]) for i in range(4)]
    items = {"history": [ASK, *pairs, NEXT, *tail], "recent": [ASK, *pairs, *tail], "tail": [ASK, *tail, *pairs]}[
        position
    ]
    body: dict[str, Any] = {"model": "gpt-5.4", "input": items}
    if anchored:
        body["previous_response_id"] = "anchor"
    original = deepcopy(body)
    expected = (kind == "audio" or offset > 0) and (
        position == "history" or (kind == "tool" and position == "recent" and not anchored)
    )
    for module in (client, service, helpers):
        result, summary = module._slim_response_create_payload_for_upstream(body, max_bytes=256)
        assert body == original
        assert bool(summary) == expected
        if not expected:
            assert result == body
            continue
        index = items.index(target)
        changed = cast(list[Any], result["input"])
        assert changed[index] != target and data not in repr(changed[index])
        assert {**result, "input": [*changed[:index], target, *changed[index + 1 :]]} == body
