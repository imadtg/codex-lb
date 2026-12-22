"""Cross account health, admission, transcript ownership and provider outcomes."""

import json
from itertools import product
from types import SimpleNamespace
from typing import Any, cast
from uuid import UUID

import pytest

from app.core.balancer.logic import select_account
from app.core.clients.proxy import ProxyResponseError
from app.core.errors import openai_error
from app.core.openai.requests import ResponsesRequest
from app.core.utils.sse import format_sse_event
from app.db.models import Account
from app.modules.proxy import replay_safety as safety
from app.modules.proxy import turn_reset
from app.modules.proxy._service import support
from app.modules.proxy._service.http_bridge import rejected_encrypted_content as rejected
from app.modules.proxy._service.http_bridge import streaming as bridge
from app.modules.proxy._service.streaming.retry import _completed_raw_response
from app.modules.proxy._service.websocket.helpers import (
    _websocket_precreated_retry_error_code,
    _websocket_usage_refusal,
)
from app.modules.proxy.load_balancer import AccountSelection
from app.modules.proxy.usage_refusal import UsageRefusal
from scripts.check_conversation import ANSWER, ASK, NEXT, OUTPUT, PREFIX
from scripts.check_virtual_account import START, UNIT, encode
from scripts.continuity_shapes import profile
from scripts.virtual_account import Member
from tests.simulation.virtual_time import VirtualClock

pytestmark = pytest.mark.unit
LIMIT = "usage_limit_reached"


# Keep each four-member shard below the same timeout as the smaller pools.
WINDOWS = (*product(range(4), repeat=2), None)


@pytest.mark.parametrize("size,leading", [(n, None) for n in range(1, 4)] + [(4, i) for i in range(len(WINDOWS))])
def test_first_available(size, leading):
    # Keep account order. Returning the first or last reset can pass a
    # sorted sample, yet fail on the same pool in a different order.
    prefix = () if leading is None else (WINDOWS[leading],)
    for tail in product(WINDOWS, repeat=size - len(prefix)):
        windows = prefix + tail
        members = [Member(primary=w[0], secondary=w[1]) if w else Member("paused") for w in windows]
        rows = [encode(i, m, START) for i, m in enumerate(members)]
        first = min((max(w) for w in windows if w), default=None)
        for tick in range(4):
            now = START + tick * UNIT
            ready = {str(i) for i, w in enumerate(windows) if w and max(w) <= tick}
            chosen = select_account(rows, now=now, routing_strategy="round_robin")
            if ready:
                assert chosen.account and chosen.account.account_id in ready, (windows, tick)
            elif first is not None:
                assert (
                    chosen.account is None and chosen.error_code == LIMIT and chosen.resets_at == START + first * UNIT
                ), (windows, tick)
            else:
                assert not chosen.account and chosen.error_code != LIMIT


@pytest.mark.parametrize("end", ["ready", "blocked", "none", "quota", "bad", "unrelated"])
@pytest.mark.parametrize("order", [(3600, 7200), (7200, 3600), (7200, 3600, 10800)])
def test_refusal_chain(order, end):
    prior = None
    for delay in order:
        current = UsageRefusal.from_upstream(LIMIT, {"resets_at": START + delay}, now=START)
        assert current
        prior = current.earliest(prior)
    assert prior and prior.resets_at == START + min(order)
    ready = Account(id="ok") if end == "ready" else None
    code = {
        "blocked": "hard_affinity_saturated",
        "none": "no_accounts",
        "quota": LIMIT,
        "bad": "invalid_request_error",
        "unrelated": "server_error",
    }.get(end)
    deadline = START + 1800 if end == "quota" else None
    selection = AccountSelection(ready, None, code, deadline)
    actual = prior.after_selection(selection)
    if end in ("none", "quota"):
        assert actual.error_code == LIMIT and actual.resets_at == (deadline or START + min(order))
    else:
        assert actual is selection
    if not code:
        return
    status = 429 if end == "quota" else 503
    exc = ProxyResponseError(status, openai_error(code, "rejected", resets_at=deadline))
    outcome = prior.after_bridge_failure(exc, now=START)
    if end in ("none", "quota"):
        assert outcome.status_code == 429 and outcome.payload["error"]["resets_at"] == (deadline or START + min(order))
    else:
        assert outcome is exc


@pytest.mark.parametrize(
    "kind,stage", tuple(product(("error", "response.failed", "response.completed"), ("live", "stale", "absent")))
)
def test_provider_terminal(kind, stage):
    detail = {"code": LIMIT, "message": "usage"}
    if stage != "absent":
        detail["resets_at"] = START + (30 if stage == "live" else -10)
    payload: dict[str, Any] = {"type": kind}
    if kind == "error":
        payload["error"] = detail
    elif kind == "response.failed":
        payload["response"] = {"status": "failed", "error": detail}
    else:
        payload["response"] = {"id": "r", "status": "completed"}
    found = _websocket_usage_refusal(kind, payload, now=START)
    assert _completed_raw_response(format_sse_event(payload)) == (kind == "response.completed")
    if kind == "response.completed":
        assert found is None
    else:
        assert found and found.resets_at == (START + 30 if stage == "live" else None)


@pytest.mark.parametrize(
    "guard",
    ["portable", "accepted", "file", "visible", "other", "repeat", "bound", "throttle", "anchor", "limit", "pending"],
)
def test_socket_retry_guard(guard):
    count = 63 if guard == "limit" else 1
    state = support._WebSocketRequestState(
        "req",
        "gpt-5.4",
        None,
        None,
        None,
        0,
        request_text=json.dumps({"type": "response.create", "model": "gpt-5.4", "input": [ASK]}),
        awaiting_response_created=True,
        usage_refusal=UsageRefusal(START + 30),
        replay_count=count,
        excluded_account_ids={str(i) for i in range(count)},
        file_required_preferred_account=guard == "file",
        downstream_visible=guard == "visible",
        replay_required_account_id="next" if guard == "bound" else None,
        previous_response_id="resp" if guard == "anchor" else None,
    )
    code = {"throttle": "rate_limit_exceeded", "other": "invalid_request_error"}.get(guard, LIMIT)
    frame: dict[str, Any] = {"type": "error", "error": {"code": code, "message": "rejected"}}
    if guard == "accepted":
        frame["response_id"] = "r"
    actual = _websocket_precreated_retry_error_code(
        state,
        event_type="error",
        payload=frame,
        has_other_pending_requests=guard == "pending",
        current_account_id="0" if guard == "repeat" else "next",
    )
    assert actual == (LIMIT if guard == "portable" else None)


@pytest.mark.parametrize("changed", ["key", "client", "thread", "turn", "expired", "current", "replaced"])
def test_reset_scope(monkeypatch, changed):
    from collections import OrderedDict

    monkeypatch.setattr(turn_reset, "_receipts", OrderedDict())
    clock = VirtualClock(epoch_value=START)
    client, thread, turn, other = map(lambda i: str(UUID(int=i)), range(1, 5))
    metadata = {"turn_id": turn, "thread_id": thread}
    assert turn_reset.subscribe("key", "invalid", metadata, clock=clock) is None
    receipt = turn_reset.subscribe("key", client, metadata, clock=clock)
    assert receipt
    if changed == "replaced":
        assert turn_reset.subscribe("key", client, metadata, clock=clock)
    receipt.record(START + 300)
    if changed == "expired":
        clock.advance(61)
    headers = {turn_reset.CLIENT_HEADER: client, turn_reset.THREAD_HEADER: thread, turn_reset.TURN_HEADER: turn}
    if changed in ("client", "thread", "turn"):
        headers["x-codex-lb-reset-" + changed] = other
    assert turn_reset.read("other" if changed == "key" else "key", headers) == (
        START + 300 if changed == "current" else None
    )


@pytest.mark.parametrize("explicit", [True, False])
def test_operation_scope(explicit):
    def identity(key, scope="a", thread="thread"):
        return bridge._portable_history_operation_fingerprint(
            request_text=json.dumps({"input": [ASK], "prompt_cache_key": key}),
            api_key_scope=scope,
            client_scope=thread,
            preserve_prompt_cache_key=explicit,
        )

    original = identity("one")
    assert (original == identity("two")) == (not explicit)
    assert original != identity("one", "b") and original != identity("one", thread="other")


@pytest.mark.parametrize("source", ["full", "missing", "pending", "changed", "bound", "summary"])
def test_local_restart(source):
    lookup = SimpleNamespace(
        latest_input_item_count=30,
        latest_response_id="r",
        latest_input_full_fingerprint="fp",
        latest_pending_tool_calls={"a": "function_call"} if source == "pending" else {},
    )
    summary = bridge._CODEX_LOCAL_SUMMARY + (" saved" if source != "summary" else "")
    items = [{"role": "developer", "content": "Continue"}, ASK, {"role": "user", "content": summary}]
    if source == "missing":
        items[0] = NEXT
    if source == "changed":
        items[2] = ANSWER
    payload = ResponsesRequest.model_validate(dict(model="gpt-5.4", instructions="Task", input=items))
    if source == "bound":
        payload.previous_response_id = "r"
    projected = bridge._local_compaction_input(payload, cast(Any, lookup))
    assert (projected is not None) == (source == "full")


@pytest.mark.parametrize("single,kind", tuple(product((False, True), ("reasoning", "compact"))))
def test_rejected_context(single, kind):
    item = (OUTPUT | PREFIX)[kind]
    rejected.reset()
    try:
        body = json.dumps({"input": item if single else [item]})
        assert rejected.record_rejected(body) == int(kind == "reasoning")
        cleaned, count = rejected.strip_rejected(json.dumps({"input": [ASK, item, NEXT]}))
        assert count == int(kind == "reasoning")
        assert json.loads(cleaned)["input"] == ([ASK, NEXT] if kind == "reasoning" else [ASK, item, NEXT])
    finally:
        rejected.reset()


@pytest.mark.parametrize(
    "kind,change",
    tuple(product(("function_call", "custom_tool_call"), ("same", "edited", "missing", "duplicate", "foreign"))),
)
def test_tool_ownership(kind, change):
    field = "input" if kind == "custom_tool_call" else "arguments"
    call = {"type": kind, "name": "exec", "call_id": "id", field: "{}"}
    output = {"type": kind + "_output", "call_id": "id", "output": "receipt"}
    identity = safety.durable_tool_call_identity(call)
    assert identity
    items: list[Any] = [ASK, call, output]
    if change == "edited":
        items[1] = {**call, field: "changed"}
    if change == "missing":
        items.pop()
    if change == "duplicate":
        items.append(output)
    if change == "foreign":
        items[2] = {**output, "call_id": "other"}
    got = safety.project_codex_replay_input(
        {"model": "gpt-5.4", "input": items}, stored_count=2, pending_tool_calls={"id": identity}
    )
    assert got == (items if change == "same" else None)


def test_profile_redaction():
    marker = "observed_at_ns=1 monotonic_ns=2 process=3 "
    selected = marker + "continuity_selection version=1 candidates=4 request=private"
    shape = marker + "continuity_decision version=1 stage=payload_portability input_count=908 stored_count=905"
    assert profile(
        [selected, shape, shape.replace("908", "invalid"), selected.replace("selection", "unknown"), "arbitrary"]
    ) == {"events": {"continuity_selection": 1, "continuity_decision": 2}, "histories": {"905+3": 1}, "pools": {"4": 1}}


@pytest.mark.parametrize("prefix,suffix", [(1, 2), (2, 4), (401, 3), (905, 3), (753, 130)])
def test_profile_sizes(prefix, suffix):
    from scripts.replay_shapes import check_shape

    for invalid in (False, True):
        assert check_shape(prefix, suffix, invalid=invalid)


@pytest.mark.parametrize("catalog,admitted", tuple(product(("listed", "omitted"), (True, False))))
def test_owner_admission(monkeypatch, catalog, admitted):
    registry = SimpleNamespace(
        plan_types_for_model=lambda _: {"plus"},
        get_snapshot=lambda: SimpleNamespace(account_plans={"owner": "plus"}),
        account_ids_for_model=lambda _: {"owner"} if catalog == "listed" else {"other"},
    )
    monkeypatch.setattr(support, "get_model_registry", lambda: registry)
    session = SimpleNamespace(
        account=Account(id="owner", plan_type="plus"),
        catalog_omission_quota_admission=SimpleNamespace(matches=lambda **kwargs: admitted),
    )
    allowed = support._http_bridge_session_supports_service_tier(
        cast(Any, session), request_model="gpt-5.4", request_service_tier=None
    )
    assert allowed == (catalog == "listed" or admitted)


@pytest.mark.parametrize("phase", ["final_answer", "commentary", None])
def test_switch_evidence(phase):
    for count in (1, 2):
        items: list[Any] = [ASK, {**ANSWER, "phase": phase}, *([{"role": "developer", "content": "new"}] * count), NEXT]
        projected = safety.project_codex_replay_input(
            {"model": "gpt-5.4", "input": items}, stored_count=1, pending_tool_calls={}
        )
        assert projected == (items if phase == "final_answer" else None)
