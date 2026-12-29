"""Drive the real relocation and selection functions with a separate conversation oracle."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from functools import cache
from pathlib import Path
from types import SimpleNamespace
from typing import cast

from app.core.balancer.logic import failover_decision, select_account
from app.modules.proxy.replay_relocation import RelocationInputs, VerifiedCodexPrefix, decide_relocation
from scripts.check_virtual_account import START, UNIT, Adapter, encode
from scripts.virtual_account import Pool, predict, shrink
from scripts.virtual_conversation import (
    ANSWERED,
    BINDING,
    HISTORY,
    PHASE,
    RESUMES,
    TRANSPORT,
    WINDOW,
    Conversation,
    graph,
    replay,
)

# Synthetic, distinct content lets exact equality expose both loss and duplication.
ASK = {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "one"}]}
ANSWER = {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "two"}]}
NEXT = {**ASK, "content": [{"type": "input_text", "text": "three"}]}
CALL = {"type": "function_call", "name": "read", "arguments": "{}", "call_id": "call_one"}
RESULT = {"type": "function_call_output", "call_id": "call_one", "output": "four"}
PREFIX = {
    "lite": {"type": "additional_tools", "role": "developer", "tools": [{"type": "custom", "name": "shell"}]},
    "compact": {"type": "compaction", "encrypted_content": "summary"},
}
OUTPUT = {
    "reasoning": {"type": "reasoning", "encrypted_content": "private"},
    "search": {"type": "web_search_call", "status": "completed", "action": {"type": "search", "query": "five"}},
}


def unanswered(steps):
    """Distinct values expose reordering even between two identical roles."""
    for index, step in enumerate(steps):
        yield {
            "type": "message",
            "role": "developer" if step == "update" else "user",
            "content": [{"type": "input_text", "text": f"{step}-{index}"}],
        }


def inputs(history, binding, phase, transport, image=False, switched=False, followup=""):
    ask = ASK
    if image:
        ask = {**ASK, "content": [*ASK["content"], {"type": "input_image", "image_url": "data:image/png;base64,AA=="}]}
    prefix = [PREFIX[history], ask] if history in PREFIX else [ask]
    answer = {**ANSWER, "phase": "final_answer"} if followup else ANSWER
    reply = [OUTPUT[history], answer] if history in OUTPUT else [answer]
    manifest = {}
    if history in ("pending", "settled"):
        reply = [CALL]
        manifest = {"call_one": "function_call"}
    suffix = [RESULT] if history == "settled" else [NEXT]
    if followup:
        assert history in ANSWERED
        suffix = list(unanswered(RESUMES[followup]))
    expected = [*prefix, *reply, *suffix]
    # Do not share mutable wire values with the expected transcript.
    body = {"model": "gpt-6.3-astra" if switched else "gpt-5.4", "input": json.loads(json.dumps(expected))}
    chain = ()
    proof = VerifiedCodexPrefix(len(prefix), manifest)
    if history in ("delta", "missing"):
        proof = None
        body.update(previous_response_id="resp_one", input=json.loads(json.dumps(suffix)))
        frame = {"type": "response.create", "model": "gpt-5.4", "input": prefix}
        event = {"type": "response.completed", "response": {"id": "resp_one", "output": reply}}
        chain = (
            SimpleNamespace(
                operation=SimpleNamespace(
                    request_text=json.dumps(frame),
                    response_id="resp_one",
                    parent_response_id=None,
                    event_spool_complete=history == "delta",
                ),
                events=("data: " + json.dumps(event) + "\n\n",),
            ),
        )
    ambiguous = phase in ("lost", "expired", "uncertain")
    return expected, RelocationInputs(
        transport=transport,
        payload=body,
        durable_transcript=chain,
        codex_prefix=proof,
        evidence="ambiguous" if ambiguous else "none" if phase in ("sent", "stopped", "waiting") else "definitive",
        routing_strategy="single_account" if binding == "single" else "round_robin",
        input_file_pinned=binding == "file",
        turn_state_owned=binding == "turn",
        session_identity_bound=binding == "session",
        response_id="resp_started" if phase == "accepted" and transport != "http_bridge" else None,
        spooled_event_count=int(phase == "accepted" and transport == "http_bridge"),
        downstream_output_visible=phase == "visible",
        seconds_since_dispatch=91 if phase == "expired" else 90,
        arms_side_effect_replay_dedupe=phase != "uncertain",
    )


@cache
def relocation(history, binding, phase, transport, image, switched, followup):
    expected, params = inputs(history, binding, phase, transport, image, switched, followup)
    verdict = decide_relocation(params)
    if not verdict.movable:
        return False, None if verdict.body is None else "body_on_decline"
    if verdict.body != {"model": "gpt-6.3-astra" if switched else "gpt-5.4", "input": expected}:
        return True, "changed_history"
    if verdict.requires_recovery_fence != (phase == "lost"):
        return True, "wrong_fence"
    return True, None


@cache
def select(pool: Pool, ids: tuple[int, ...]):
    rows = [encode(i, pool[i], START) for i in ids]
    result = select_account(rows, now=START, routing_strategy="round_robin")
    deadline = result.resets_at if result.error_code == "usage_limit_reached" else None
    return (int(result.account.account_id) if result.account else None, deadline)


def check(state: Conversation, transport: str):
    movable, error = relocation(
        state.history, state.binding, state.phase, transport, state.image, state.switched, state.followup
    )
    if movable != state.may_move:
        return "unsafe_replay" if movable else "stranded_history"
    if error:
        return error
    if state.phase != "ready":
        spare, _ = select(state.pool, (1 - state.owner,))
        action = failover_decision(
            failure_class="retryable_transient" if state.phase in ("lost", "expired", "uncertain") else "quota",
            downstream_visible=state.phase == "visible",
            owner_bound=not movable,
            candidates_remaining=int(spare is not None),
        )
        if (action == "failover_next") != (state.may_move and 1 - state.owner in predict(state.pool).allowed):
            return "wrong_failover"
        if state.phase in ("sent", "accepted", "visible", "stopped", "waiting"):
            return None
    # Dispatch only to a current owner or to an eligible replacement.
    # A refused owner still contributes evidence to a pooled deadline.
    ids = (state.owner,) if state.phase == "ready" else ()
    account, _ = select(state.pool, ids)
    if account is None and movable:
        account, _ = select(state.pool, (1 - state.owner,))
    event = "send" if state.phase == "ready" else "reconnect"
    target = state.step(event)
    if account != (target.owner if target.phase == "sent" else None):
        return "wrong_dispatch"
    # A binding limits dispatch. It does not erase a proven pool deadline.
    if account is None and (movable or predict((state.pool[state.owner],)).retry is not None):
        _, deadline = select(state.pool, (0, 1))
        ticks = predict(state.pool).retry
        if deadline != (START + ticks * UNIT if ticks else None):
            return "wrong_deadline"
    return None


@cache
def observe_edge(pool, owner, event, dest_pool):
    # Start with the original rows. Logical ticks let the selector release
    # windows itself, instead of giving it the oracle's already released rows.
    action = event
    if event == "quota":
        action = f"{owner}/short"
    elif event != "tick" and "/" not in event:
        action = "request"
    _, error = Adapter(pool).step(dest_pool, action)
    return error


def reduce_witness(path, transport, error):
    def reproduces(candidate):
        try:
            return check(replay(candidate), transport) == error
        except ValueError:
            return False

    return shrink(path, reproduces)


def check_fences(errors):
    """Check every prefix of five events, including one second before expiry."""
    from itertools import product
    from unittest.mock import patch

    from app.modules.proxy._service.http_bridge import quarantine as q
    from app.modules.proxy._service.support import _HTTPBridgeSession, _HTTPBridgeSessionKey
    from scripts.virtual_conversation import Fence

    key = _HTTPBridgeSessionKey("thread_header", "lab", None)

    class Socket:
        request_model = None
        account = SimpleNamespace(id="lab")
        quarantined = False

        def __init__(self):
            self.key = key

    alphabet = ("silence", "poison", "complete", "599", "1", "600")
    count = 0
    with patch.object(q, "_log_http_bridge_event", lambda *a, **kw: None):
        for trace in product(alphabet, repeat=5):
            state = Fence()
            session = cast(_HTTPBridgeSession, Socket())
            now = 1000
            service = SimpleNamespace(
                _clock=SimpleNamespace(monotonic=lambda: now), _http_bridge_sessions={key: session}
            )
            for i, event in enumerate(trace):
                state = state.step(event)
                if event == "silence":
                    q._record_http_bridge_quarantine_eventless_timeout(service, session)
                elif event == "poison":
                    q._quarantine_http_bridge_session(
                        service, session, reason=q._HTTP_BRIDGE_QUARANTINE_POISONED_ANCHOR_REASON
                    )
                elif event == "complete":
                    q._clear_http_bridge_quarantine(
                        service, session, key_generation=q._http_bridge_quarantine_clear_fence(service, key)
                    )
                else:
                    now += int(event)
                observed = (
                    q._http_bridge_session_key_quarantined(service, key),
                    q._http_bridge_session_key_has_poisoned_anchor(service, key),
                )
                if observed != (state.blocked, bool(state.poison)):
                    if i + 1 < len(errors.get("session_fence", trace + ("",))):
                        errors["session_fence"] = trace[: i + 1]
                count += 1
    return count


def audit():
    seen = set()
    edges = Counter()
    errors = {}
    transitions = Counter()
    for state, path, event, dest in graph():
        edges[event] += 1
        mismatch = observe_edge(state.pool, state.owner, event, dest.pool)
        if mismatch:
            errors.setdefault("edge/" + mismatch, (*path, event))
        transitions[state.phase + "->" + dest.phase] += 1
        # Equivalent histories have the same observable decision. Visit all
        # edges, evaluate each distinct post-state once on every transport.
        if dest in seen:
            continue
        seen.add(dest)
        for transport in TRANSPORT:
            error = check(dest, transport)
            if error:
                key = error + "/" + transport + "/" + dest.history + ("/" + dest.followup if dest.followup else "")
                if key not in errors:
                    errors[key] = reduce_witness((*path, event), transport, error)
    combinations = len(BINDING) * 2 * len(WINDOW) ** 2 * 4
    expected = combinations * len(PHASE) * (len(HISTORY) + len(ANSWERED) * len(RESUMES))
    expected += combinations * len(ANSWERED)  # waiting for manual or automatic continuation
    if len(seen) != expected or any(edges[event] != combinations * len(ANSWERED) for event in RESUMES):
        errors["coverage"] = ()
    return dict(
        fence_checks=check_fences(errors),
        states=len(seen),
        expected_states=expected,
        edges=edges.total(),
        events=edges,
        checks=len(seen) * len(TRANSPORT),
        transitions=transitions,
        violations=errors,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit()
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(result["states"], result["edges"], list(result["violations"])[:8])
    raise SystemExit(int(bool(result["violations"]) or result["states"] != result["expected_states"]))
