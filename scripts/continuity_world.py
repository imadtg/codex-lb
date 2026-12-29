"""Seeded changes around a portable turn. No services, network or operator data."""

from __future__ import annotations

import json
import random
from collections import Counter
from dataclasses import dataclass
from typing import Any, Literal, get_args

from app.core.balancer import logic
from app.core.balancer.types import FailureClass
from app.modules.proxy import replay_relocation, replay_safety
from scripts import check_conversation, stress_decisions
from scripts.check_conversation import ANSWER, ASK, NEXT, OUTPUT, PREFIX, inputs
from scripts.check_virtual_account import START, encode, replay
from scripts.virtual_account import CHANGES, Member
from scripts.virtual_conversation import BINDING, HISTORY, PHASE, TRANSPORT, Conversation
from scripts.virtual_lifecycle import Journey, generated


@dataclass(frozen=True)
class World:
    seed: int
    journey: Journey
    width: int
    events: tuple[str, ...]
    timeline: tuple[str, ...]
    strategy: logic.RoutingStrategy
    history: str
    binding: str
    phase: str
    transport: str
    failure: FailureClass
    image: bool
    switched: bool
    mode: str
    traffic: Literal["foreground", "opportunistic"]


def generate(seed: int) -> World:
    # Independent streams keep the portable user actions stable when adding axes.
    plan = generated(seed)
    accounts = random.Random(f"pool/{seed}")
    user = random.Random(f"user/{seed}")
    network = random.Random(f"network/{seed}")
    provider = random.Random(f"provider/{seed}")
    events = []
    width = accounts.randint(1, 8)
    for _ in range(accounts.randint(1, 8)):
        events.append(f"{accounts.randrange(width)}/{accounts.choice(CHANGES)}")
        if accounts.randrange(3) == 0:
            events.append("tick")
    # Sample only enabled next events. Availability changes can interleave with
    # submissions, partial output, disconnects, quota refusals and continuations.
    timeline = []
    state = Conversation()
    rng = random.Random(f"events/{seed}")
    for _ in range(rng.randint(8, 32)):
        enabled = state.actions()
        choices = tuple(a for a in enabled if "/" not in a and a != "tick")
        if state.phase == "ready":
            choices += ("send",) * 10
        event = rng.choice(choices if rng.randrange(4) else enabled)
        timeline.append(event)
        state = state.step(event)
    return World(
        seed,
        plan,
        width,
        tuple(events),
        tuple(timeline),
        accounts.choice(get_args(logic.RoutingStrategy)),
        user.choice(HISTORY),
        user.choice((*BINDING, *("portable",) * 4)),
        provider.choice(PHASE),
        network.choice(TRANSPORT),
        provider.choice(get_args(FailureClass)),
        user.choice((True, False)),
        user.choice((True, False)),
        accounts.choice(("ordinary", "seeded", "probe", "denied", "backoff")),
        accounts.choice(("foreground", "opportunistic")),
    )


def availability(world: World) -> str | None:
    return replay(world.width, world.events)


def lifecycle(world: World) -> str | None:
    state = Conversation()
    for i, event in enumerate(world.timeline):
        if event in ("send", "reconnect"):
            if error := check_conversation.check(state, world.transport):
                return f"{i}/{error}"
        state = state.step(event)
    return None


def policy(w: World) -> str | None:
    rng = random.Random(f"policy/{w.seed}")
    owner, peer = (encode(i, Member(), START) for i in range(2))
    if w.mode == "denied":
        owner.usage_limit_state = logic.AccountUsageLimitState.REACHED
        r = logic.select_account([owner], now=START, traffic_class=w.traffic)
        expected = "account_usage_limit_reached" if w.traffic == "foreground" else None
        return "local_restriction" if r.account or r.error_code != expected else None
    if w.mode == "backoff":
        neighbor = rng.choice(("absent", "open", "cooldown", "weekly", "paused", "revoked"))
        other = neighbor != "absent"
        hard = not other and rng.choice((False, True))
        enabled = rng.choice((False, True))
        power = rng.randrange(6)
        elapsed = min(300, 30 * 2**power) + rng.randint(-1, 1)
        owner.error_count = logic.ERROR_BACKOFF_THRESHOLD + power
        owner.last_error_at = START
        rows = [owner]
        if other:
            rows.append(encode(1, Member() if neighbor == "open" else Member().change(neighbor), START))
        r = logic.select_account(
            rows,
            now=START + elapsed,
            hard_owner_pool=hard,
            allow_backoff_fallback=enabled,
            routing_strategy="round_robin",
        )
        allowed = {"1"} if neighbor == "open" else set()
        if elapsed >= min(300, 30 * 2**power) or (enabled and (hard or neighbor in ("weekly", "paused", "revoked"))):
            allowed.add("0")
        if (r.account and r.account.account_id not in allowed) or (not r.account and allowed):
            return "backoff"
        return None
    owner.health_tier = rng.choice((logic.HEALTH_TIER_HEALTHY, logic.HEALTH_TIER_PROBING, logic.HEALTH_TIER_DRAINING))
    owner.weekly_subscription_used, peer.weekly_subscription_used = rng.sample(range(100), 2)
    probe = w.mode == "probe" and w.strategy not in (
        "single_account",
        "weekly_first",
        "sequential_drain",
        "reset_drain",
    )
    r = logic.select_account(
        [owner, peer],
        now=START,
        routing_strategy=w.strategy,
        deterministic_probe=True,
        recovery_probe_only=probe,
        selection_seed=str(w.seed) if w.mode == "seeded" else None,
    )
    if probe:
        if r.account is not (owner if owner.health_tier == logic.HEALTH_TIER_PROBING else None):
            return "probe"
    elif r.account is None:
        return "stranded"
    return None


def handoff(w: World) -> str | None:
    expected, params = inputs(w.history, w.binding, w.phase, w.transport, w.image, w.switched)
    movable = Conversation(history=w.history, binding=w.binding, phase=w.phase).may_move
    verdict = replay_relocation.decide_relocation(params)
    if verdict.movable != movable:
        return "unsafe_transfer" if verdict.movable else "stranded_history"
    if verdict.body != ({"model": params.payload["model"], "input": expected} if movable else None):
        return "changed_history"
    if verdict.requires_recovery_fence != (movable and w.phase == "lost"):
        return "missing_or_extra_fence"
    bound = w.binding != "portable"
    visible = w.phase == "visible"
    retry = w.journey.drop
    spares = int(w.journey.delays[-1] == 0)
    decision = logic.failover_decision(
        failure_class=w.failure,
        downstream_visible=visible,
        owner_bound=bound,
        same_account_retry_available=retry,
        candidates_remaining=spares,
    )
    expected_action = "surface"
    if not visible:
        if bound and retry and w.failure != "account_unavailable":
            expected_action = "retry_same_account"
        if not bound and spares and w.failure != "non_retryable":
            expected_action = "failover_next"
    return "replayed_or_refused" if decision != expected_action else None


def transcript(w: World) -> str | None:
    rng = random.Random(f"history/{w.seed}")
    if w.transport == "http_stream":
        first = rng.choice((ASK, ANSWER))
        extra = rng.choice(([], [PREFIX["compact"]], [OUTPUT["search"]]))
        previous = rng.choice((ANSWER, NEXT))
        last = rng.choice((ANSWER, NEXT))
        body = [first, *extra, previous, last]
        allowed = first is ASK and previous is ANSWER and last is NEXT and OUTPUT["search"] not in extra
        actual = replay_safety.project_http_quota_history({"model": "gpt-5.4", "input": json.loads(json.dumps(body))})
        if actual != (body if allowed else None):
            return "http_prefix"
    elif w.journey.tool:
        return stress_decisions.check_move(
            [ASK],
            w.transport,
            rng.choice(("none", *stress_decisions.WEB)),
            rng.choice(stress_decisions.BATCHES),
            w.image,
            "",
            rng.randint(1, 4),
            int(w.binding == "portable"),
        )
    else:
        # Steers, a manual retry or a scheduled continuation may extend the
        # same unanswered group. A context update alone cannot start a turn.
        final = rng.choice((True, False))
        manifest = {} if rng.choice((True, False)) else None
        tail: list[dict[str, Any]] = [{**NEXT, "content": f"input-{i}"} for i in range(rng.randrange(1, 7))]
        update = {"type": "message", "role": "developer", "content": "update"}
        malformed = rng.choice(
            (
                {},
                {},
                {"extra": True},
                {"status": "in_progress"},
                {"content": [{"type": "input_image", "image_url": "data:image/png;base64,AA=="}]},
            )
        )
        for i in rng.sample(range(len(tail)), rng.randint(1, len(tail))):
            tail[i] = {**update, **malformed}
        body = [ASK, {**ANSWER, "phase": "final_answer" if final else "commentary"}, *tail]
        allowed = final and manifest == {} and tail[-1]["role"] == "user" and not malformed
        observed = replay_safety.project_codex_replay_input(
            {"model": "gpt-5.4", "input": json.loads(json.dumps(body))}, stored_count=1, pending_tool_calls=manifest
        )
        if observed != (body if allowed else None):
            return "unanswered_input"
    return None


CHECKS = (availability, policy, handoff, transcript, lifecycle)


def audit(first: int, count: int) -> dict:
    if count <= 0:
        raise ValueError("empty environment campaign")
    failures = {}
    coverage = Counter()
    for seed in range(first, first + count):
        w = generate(seed)
        for field in ("mode", "strategy", "phase", "history", "binding", "transport", "failure"):
            coverage[f"{field}/{getattr(w, field)}"] += 1
        coverage[f"width/{w.width}"] += 1
        coverage.update("event/" + event for event in w.timeline)
        for check in CHECKS:
            if error := check(w):
                failures.setdefault(error, seed)
    return dict(first=first, worlds=count, coverage=coverage, violations=failures)


if __name__ == "__main__":
    import sys
    from pathlib import Path

    report = audit(int(sys.argv[1]), int(sys.argv[2]))
    Path(sys.argv[3]).write_text(json.dumps(report, indent=2) + "\n")
    raise SystemExit(int(bool(report["violations"])))
