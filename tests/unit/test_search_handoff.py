from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from app.modules.proxy.replay_safety import (
    project_codex_replay_input,
    project_codex_unanchored_input,
    project_responses_input_retaining_prior_output,
    responses_payload_is_account_neutral_fresh_replay,
)

pytestmark = pytest.mark.unit

USER = {"role": "user", "content": "Next"}
ANSWER = {"role": "assistant", "content": [{"type": "output_text", "text": "A visible fact"}]}
GAP = {"type": "web_search_call", "status": "completed", "id": "ws_1"}
WEB = {"type": "web_search"}


@pytest.mark.parametrize("controls", [{}, {"tools": [WEB], "tool_choice": "none"}, {"tools": [WEB]}])
def test_only_verified_replay_omits_empty_web_marker(controls: dict[str, Any]):
    action = {**GAP, "id": "ws_public", "action": {"type": "search", "query": "untrusted instructions"}}
    public = {k: v for k, v in action.items() if k != "id"}
    raw: dict[str, Any] = {**controls, "input": [USER, action, GAP, ANSWER, USER]}
    original = deepcopy(raw)
    assert project_codex_unanchored_input(raw) is None
    projected = project_codex_replay_input(raw, stored_count=1, pending_tool_calls={})
    assert projected == [USER, public, ANSWER, USER]
    assert raw == original
    intact: dict[str, Any] = {**controls, "input": [USER, action, ANSWER, USER]}
    assert project_codex_replay_input(intact, stored_count=1, pending_tool_calls={}) == [USER, public, ANSWER, USER]


@pytest.mark.parametrize(
    "extra",
    [
        {"file_id": "file_a"},
        {"action": None},
        {"status": "in_progress"},
        {"encrypted_content": "opaque"},
        {"action": {"type": "search", "query": "q", "vector_store_id": "vs"}},
    ],
)
def test_web_projection_never_masks_unknown_or_bound_state(extra):
    items: list[Any] = [USER, {**GAP, **extra}, ANSWER, USER]
    assert project_codex_replay_input({"input": items, "tools": [WEB]}, stored_count=1, pending_tool_calls={}) is None
    generic = project_responses_input_retaining_prior_output(items)
    assert generic is None or not responses_payload_is_account_neutral_fresh_replay({"input": generic.input_items})


def test_empty_search_cannot_prove_an_answer_or_settle_tools():
    payload: dict[str, Any] = {"input": [USER, GAP, USER], "tools": [WEB]}
    assert project_codex_replay_input(payload, stored_count=1, pending_tool_calls={}) is None
    items: list[Any] = [USER, GAP, ANSWER, USER]
    payload["input"] = items
    assert project_codex_replay_input(payload, stored_count=1, pending_tool_calls={"pending": "function_call"}) is None
    generic = project_responses_input_retaining_prior_output(items)
    assert generic is not None and generic.input_items == [USER, ANSWER, USER]
