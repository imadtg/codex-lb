"""Native replay must preserve wire context without weakening general replay."""

import json
from pathlib import Path
from typing import Any

import pytest

from app.modules.proxy.replay_safety import (
    durable_tool_call_identity,
    project_codex_replay_input,
    project_codex_unanchored_input,
    responses_payload_is_account_neutral_fresh_replay,
)

pytestmark = pytest.mark.unit

USER = {"role": "user", "content": "Continue"}
CALL = {"type": "function_call", "id": "fc_1", "call_id": "one", "name": "lookup", "arguments": "{}"}
OUTPUT = {"type": "function_call_output", "call_id": "one", "output": "result"}
CALL_IDENTITY = durable_tool_call_identity(CALL)
assert CALL_IDENTITY is not None
MANIFEST = {"one": CALL_IDENTITY}
TEXT = {"type": "input_text", "text": "Findings"}
OPAQUE = {"type": "encrypted_content", "encrypted_content": "ciphertext"}
AGENT = {"type": "agent_message", "author": "worker", "recipient": "parent", "content": [TEXT, OPAQUE]}
REASONING = {"type": "reasoning", "id": "rs_1", "encrypted_content": "opaque", "summary": []}
COMMENT = {"role": "assistant", "phase": "commentary", "content": [{"type": "output_text", "text": "Checking"}]}
COMPACTION = {"type": "compaction", "encrypted_content": "compact"}
METADATA = "internal_chat_message_metadata_passthrough"


def test_native_lite_summary_preserves_local_tools_and_bookkeeping():
    fixture = Path(__file__).parents[1] / "fixtures/codex_bodies/gpt56_lite_bundle.json"
    payload = json.loads(fixture.read_text())
    expected: list[Any] = [{k: v for k, v in item.items() if k != "id"} for item in payload["input"]]
    assert project_codex_unanchored_input(payload) == expected
    assert "id" in payload["input"][0]
    assert not responses_payload_is_account_neutral_fresh_replay({**payload, "input": expected})


@pytest.mark.parametrize("delivery", [AGENT, {**AGENT, "content": [TEXT, TEXT]}])
def test_native_context_recovery_retains_all_parts_in_order(delivery):
    developer = {"role": "developer", "content": [TEXT], METADATA: {"turn_id": "t", "content_item_kinds": ["text"]}}
    items: list[Any] = [USER, developer, COMPACTION, REASONING, COMMENT, CALL, OUTPUT, delivery, USER]
    projected = project_codex_replay_input({"input": items}, stored_count=3, pending_tool_calls=MANIFEST)
    assert projected == [{k: v for k, v in item.items() if k != "id"} for item in items]
    assert not responses_payload_is_account_neutral_fresh_replay({"input": projected})


@pytest.mark.parametrize(
    "suffix",
    [
        [CALL, AGENT],
        [CALL, AGENT, OUTPUT],
        [CALL, OUTPUT, OUTPUT],
        [CALL, {**OUTPUT, "call_id": "two"}],
        [{**CALL, "arguments": "changed"}, OUTPUT],
        [CALL, {**CALL, "call_id": "two"}, {**OUTPUT, "call_id": "two"}, OUTPUT],
        [CALL, OUTPUT, {**AGENT, "content": [OPAQUE]}],
        [CALL, OUTPUT, {**AGENT, "content": [TEXT, OPAQUE, OPAQUE]}],
        [CALL, OUTPUT, {**AGENT, "other": "unknown"}],
        [{**COMMENT, "content": [OPAQUE]}, CALL, OUTPUT],
    ],
)
def test_native_projection_refuses_incomplete_or_opaque_batches(suffix):
    payload: dict[str, Any] = {"input": [USER, REASONING, *suffix, USER]}
    assert project_codex_replay_input(payload, stored_count=1, pending_tool_calls=MANIFEST) is None


def test_prefix_call_requires_identity_and_raw_result_without_id():
    items: list[Any] = [USER, CALL, OUTPUT, AGENT]
    assert project_codex_replay_input({"input": items}, stored_count=2, pending_tool_calls=MANIFEST)
    for item_id in ("out", 1, None):
        payload: dict[str, Any] = {"input": [USER, CALL, {**OUTPUT, "id": item_id}, AGENT]}
        assert project_codex_replay_input(payload, stored_count=2, pending_tool_calls=MANIFEST) is None


@pytest.mark.parametrize(
    "item",
    [
        {**REASONING, "status": "in_progress"},
        {**REASONING, "encrypted_content": ""},
        {**REASONING, "summary": [{"type": "summary_text", "text": "x", "file_id": "file"}]},
        {**COMPACTION, "container_id": "abc"},
        {"type": "item_reference", "id": "ref"},
        {"type": "input_file", "file_id": "file"},
        {**USER, METADATA: {"turn_id": "t", "unknown": True}},
        {**USER, METADATA: {"create_time": float("inf")}},
        {**USER, METADATA: {"create_time": True}},
        {**USER, METADATA: {"content_item_metadata": [{"provenance": {"type": "local", "file_id": "bound"}}]}},
        {**USER, METADATA: {"content_item_metadata": [{"provenance": {"type": "local", "hook": "yes"}}]}},
        {**USER, "type": []},
        {
            "type": "additional_tools",
            "role": "developer",
            "tools": [{"type": "namespace", "name": "x", "tools": [{"type": "file_search", "name": "f"}]}],
        },
    ],
)
def test_native_projection_rejects_bound_and_malformed_items(item):
    assert project_codex_unanchored_input({"input": [item, USER]}) is None


@pytest.mark.parametrize("key", ["conversation", "prompt", "previous_response_id", "unknown"])
def test_native_projection_rejects_unresolved_ownership(key):
    assert project_codex_unanchored_input({"input": [USER], key: "bound"}) is None


def test_native_runtime_update_requires_complete_repeated_manifest():
    context = {
        "role": "developer",
        "content": [TEXT],
        METADATA: {"turn_id": "t", "content_item_kinds": ["exec.command_sessions"]},
    }
    result = {**OUTPUT, "id": "out_1"}
    items: list[Any] = [USER, CALL, result, context, USER]
    assert project_codex_replay_input({"input": items}, stored_count=1, pending_tool_calls=MANIFEST) == [
        USER,
        {k: v for k, v in CALL.items() if k != "id"},
        OUTPUT,
        context,
        USER,
    ]
    for manifest in ({"one": "function_call"}, {**MANIFEST, "two": "function_call"}, None):
        assert project_codex_replay_input({"input": items}, stored_count=1, pending_tool_calls=manifest) is None
    for suffix in (
        [CALL, context, result],
        [CALL, result, {"role": "developer", "content": [TEXT]}],
        [CALL, result, {**context, "content": [{"type": "input_image", "image_url": "https://example.org/image"}]}],
        [CALL, result, {**context, METADATA: {"turn_id": "t", "content_item_kinds": [None]}}],
    ):
        items = [USER, *suffix, USER]
        assert project_codex_replay_input({"input": items}, stored_count=1, pending_tool_calls=MANIFEST) is None


SEARCH = {
    "type": "tool_search_call",
    "call_id": "s",
    "execution": "client",
    "arguments": {"query": "docs"},
    "status": "completed",
}
FOUND = {"type": "tool_search_output", "call_id": "s", "execution": "client", "tools": [], "status": "completed"}
WEB = {"type": "web_search_call", "status": "completed", "action": {"type": "search", "query": "docs"}}
ANSWER = {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "Done."}]}


def test_native_multi_query_replay_without_primary_query():
    items: list[Any] = [USER, {**WEB, "action": {"type": "search", "queries": ["one", "two"]}}, ANSWER, USER]
    assert project_codex_unanchored_input({"input": items}) == items


@pytest.mark.parametrize(
    "action",
    [
        {"type": "search", "queries": []},
        {"type": "search", "queries": ["valid", " "]},
        {"type": "search", "queries": "docs"},
        {"type": "search", "query": None, "queries": ["valid"]},
        {"type": "search", "query": "docs", "queries": [{"file_id": "bound"}]},
        {"type": "open_page", "url": "file:///private"},
        {"type": "open_page", "url": "https:///missing"},
        {"type": "open_page", "url": "https://user@example.org"},
        {"type": "open_page", "url": "https://example.org:99999"},
        {"type": "open_page", "url": "https://[bad"},
        {"type": "open_page", "url": "https://ex\nample.org"},
        {"type": "open_page", "url": "https://example.org", "file_id": "bound"},
        {"type": "find_in_page", "url": "https://example.org", "pattern": " "},
        {"type": "find_in_page", "url": "https://example.org"},
        {"type": "unknown", "url": "https://example.org"},
    ],
)
def test_native_search_rejects_invalid_web_actions(action):
    items: list[Any] = [USER, {**WEB, "action": action}, ANSWER, USER]
    assert project_codex_unanchored_input({"input": items}) is None
    assert project_codex_replay_input({"input": items}, stored_count=1, pending_tool_calls={}) is None


def test_native_search_requires_a_separate_answer():
    items: list[Any] = [USER, {**SEARCH, "id": "ts_1"}, FOUND, WEB, ANSWER, USER]
    assert project_codex_replay_input({"input": items}, stored_count=1, pending_tool_calls={}) == [
        USER,
        SEARCH,
        FOUND,
        WEB,
        ANSWER,
        USER,
    ]
    assert project_codex_replay_input({"input": [USER, WEB, USER]}, stored_count=1, pending_tool_calls={}) is None
    assert not responses_payload_is_account_neutral_fresh_replay({"input": items})


@pytest.mark.parametrize(
    "records",
    [
        [SEARCH],
        [FOUND],
        [SEARCH, {**FOUND, "call_id": "other"}],
        [SEARCH, WEB, FOUND],
        [SEARCH, FOUND, SEARCH, FOUND],
        [{**WEB, "status": "in_progress"}],
        [{**WEB, "action": {"type": "search", "query": "docs", "file_id": "file_bound"}}],
        [{**SEARCH, "arguments": {"container_id": "bound"}}, FOUND],
        [SEARCH, {**FOUND, "tools": [{"type": "file_search", "vector_store_ids": ["bound"]}]}],
        [SEARCH, FOUND, {**CALL, "call_id": "s"}, {**OUTPUT, "call_id": "s"}],
    ],
)
def test_native_search_refuses_unverified_state(records):
    items: list[Any] = [USER, *records, ANSWER, USER]
    assert project_codex_unanchored_input({"input": items}) is None


@pytest.mark.parametrize(
    "invalid",
    [
        "commentary",
        "pending",
        "answer_in_prefix",
        "unmarked_answer_with_plain_update",
        "option",
        "file",
        "summary",
        "no_user",
        "missing_manifest",
        "scoped_bundle",
    ],
)
def test_resume_context_cannot_supply_missing_proof(invalid):
    update = {"type": "message", "role": "developer", "id": "msg_update", "content": [TEXT]}
    answer = {**COMMENT, "phase": "final_answer"}
    search = {"type": "web_search", "external_web_access": True}
    items: list[Any] = [USER, answer, update, USER]
    payload: dict[str, Any] = {"input": items, "tools": [search]}
    assert project_codex_replay_input(payload, stored_count=1, pending_tool_calls={}) is not None
    if invalid == "commentary":
        items[1] = COMMENT
    elif invalid == "pending":
        items.insert(2, CALL)
    elif invalid == "unmarked_answer_with_plain_update":
        del update["id"]
        del answer["phase"]
    elif invalid == "option":
        search["external_web_access"] = 1
    elif invalid == "file":
        search["file_id"] = "file_private"
    elif invalid == "summary":
        items[1] = COMPACTION
    elif invalid == "scoped_bundle":
        items[2] = {
            "type": "additional_tools",
            "role": "developer",
            "tools": [{"type": "file_search", "vector_store_ids": ["private"]}],
        }
    elif invalid == "no_user":
        items.pop()
    assert (
        project_codex_replay_input(
            payload,
            stored_count=2 if invalid == "answer_in_prefix" else 1,
            pending_tool_calls=None if invalid == "missing_manifest" else {},
        )
        is None
    )


def test_restore_lite_catalog_between_answer_and_user():
    bundle = {"type": "additional_tools", "role": "developer", "tools": [{"type": "custom", "name": "shell"}]}
    update = {"type": "message", "role": "developer", "id": "msg_1", "content": [TEXT]}
    items: list[Any] = [USER, {**COMMENT, "phase": "final_answer"}, bundle, update, USER]
    assert project_codex_replay_input({"input": items}, stored_count=1, pending_tool_calls={}) == [
        {k: v for k, v in item.items() if k != "id"} for item in items
    ]


def test_ordinary_followup_proof_uses_raw_positions_and_plain_instructions_only():
    from app.modules.proxy.replay_safety import durable_resend_retains_required_context

    answer = {**ANSWER, "phase": "final_answer"}
    update = {"type": "message", "role": "developer", "content": [TEXT]}
    body: list[Any] = [USER, answer, update, USER, update, USER]

    def accepts(items, **changes):
        options: dict[str, Any] = dict(
            stored_count=1, pending_tool_calls={}, hoisted_instruction_positions=(), client_anchored=False
        )
        return durable_resend_retains_required_context(items, **{**options, **changes})

    assert accepts(body)
    assert body == [USER, answer, update, USER, update, USER]
    assert not accepts(body, client_anchored=True)
    assert not accepts(body, pending_tool_calls=None)
    assert not accepts(body, pending_tool_calls=MANIFEST)
    assert not accepts(body, stored_count=2)
    assert not accepts(body, hoisted_instruction_positions=(3,))
    assert not accepts([{"type": "additional_tools", "role": "developer", "tools": []}, *body], stored_count=2)
    for replacement in (COMMENT, ANSWER, CALL, COMPACTION, None):
        assert not accepts([USER, replacement, *body[2:]])
    for invalid in (
        {"id": "msg_scoped"},
        {"type": None},
        {"status": "in_progress"},
        {METADATA: {"turn_id": "t"}},
        {"content": [{"type": "input_file", "file_id": "private"}]},
        {"content": [{**TEXT, "file_id": "private"}]},
        {"extra": True},
    ):
        assert not accepts([USER, answer, {**update, **invalid}, USER])
    for item in (REASONING, COMMENT, CALL, AGENT, {"type": "input_text", "text": "raw"}):
        assert not accepts([USER, answer, update, item, USER])
