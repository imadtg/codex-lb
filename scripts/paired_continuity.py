"""One outcome contract for generated client actions, virtual time and loopback execution."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict, dataclass, replace
from typing import Any

from scripts.virtual_lifecycle import Journey, generated


@dataclass(frozen=True)
class Outcome:
    runs: tuple[str, ...]
    history: tuple[str, ...]
    actions: int
    attempts: tuple[int, ...]
    reset: int | None
    recipient: int | None
    submissions: int


def logical(plan: Journey) -> Outcome:
    """A combined account waits only while every window is closed."""
    reset = min(plan.delays)
    runs = ("completed",) * (plan.warmups + 1)
    prior = ("start", "call", "result") if plan.tool else ("start",)
    return Outcome(
        runs + (("quota", "completed") if reset else ("completed",)),
        (*prior, "answer", *(event for i in range(plan.warmups) for event in (f"warm-{i}", "answer")), *plan.followup),
        int(plan.tool),
        tuple(range(len(plan.delays))),
        reset or None,
        plan.delays.index(reset),
        1 + int(plan.drop) + int(bool(reset)),
    )


def compare(plan: Journey, predicted: Outcome, observed: Outcome) -> dict:
    """Independent expectations catch shared failures even if both adapters agree."""
    target = asdict(logical(plan))
    fast = asdict(predicted)
    client = asdict(observed)
    return {
        "schedule": asdict(plan),
        "expected": target,
        "simulation": fast,
        "packaged": client,
        "disagreement": [k for k in target if fast[k] != client[k]],
        "violations": [k for k in target if fast[k] != target[k] or client[k] != target[k]],
    }


def simulate(plan: Journey) -> Outcome:
    """Drive the selector, refusal policy and native projection with a logical clock."""
    from app.core.balancer.logic import AccountState, failover_decision, select_account
    from app.db.models import AccountStatus
    from app.modules.proxy.replay_relocation import VerifiedCodexPrefix, decide_relocation
    from scripts.check_conversation import ANSWER, ASK, CALL, RESULT, inputs, unanswered
    from scripts.check_virtual_account import START

    rows = [AccountState(str(i), AccountStatus.ACTIVE) for i in range(len(plan.delays))]
    attempts: list[int] = []
    order: list[int] = []
    runs = ["completed"]
    prefix = [dict(ASK, content=[{"type": "input_text", "text": "start"}])]
    answer = {**ANSWER, "phase": "final_answer"}
    actions = 0
    if plan.tool:
        prefix.extend((CALL, RESULT))
        actions += 1
    for i in range(plan.warmups):
        prefix.extend((answer, dict(ASK, content=[{"type": "input_text", "text": f"warm-{i}"}])))
        runs.append("completed")
    # Losing a connection before dispatch consumes no quota. A restart
    # recovers the last completed prefix. Neither can execute a tool again.
    now = START
    reset = None
    if plan.restart == "before":
        prefix = json.loads(json.dumps(prefix))
    remaining = iter(unanswered(plan.followup))
    tail = [next(remaining) for _ in range(plan.followup.index("request") + 1)]
    submissions = 1
    if plan.drop:
        # The first transmission never reached the service.
        submissions += 1
        tail = json.loads(json.dumps(tail))
    _, params = inputs("text", "portable", "refused", "http_bridge")
    while True:
        result = select_account(rows, now=now, routing_strategy="round_robin")
        if result.account is None:
            if reset is not None or result.error_code != "usage_limit_reached" or not result.resets_at:
                break
            runs.append("quota")
            reset = result.resets_at - START
            now = result.resets_at
            if plan.restart == "waiting":
                prefix, tail = json.loads(json.dumps((prefix, tail)))
            tail.extend(remaining)
            submissions += 1
            continue
        row = int(result.account.account_id)
        if row not in order:
            order.append(row)
        member = order.index(row)
        items: list[dict[str, Any]] = [*prefix, answer, *tail]
        if member or reset is not None:
            # After quota closes the socket even the original account can
            # have a durable input anchor but no cached output signatures.
            moved = decide_relocation(
                replace(
                    params,
                    payload={**params.payload, "input": json.loads(json.dumps(items))},
                    codex_prefix=VerifiedCodexPrefix(len(prefix), {}),
                )
            )
            if not moved.movable or not moved.body:
                if member:
                    break
                # The owner can still resolve its anchor. The bridge trimmed
                # only the stored input, so compose the provider's view from
                # the accepted turn and the entire untrimmed suffix.
                items = [*prefix, answer, *items[len(prefix) :]]
            elif moved.body["input"] != items:
                return Outcome((*runs, "changed_history"), (), actions, tuple(attempts), reset, member, submissions)
        if reset is None:
            attempts.append(member)
        if plan.delays[member] <= now - START:
            labels = []
            for item in items:
                if item["type"] == "function_call":
                    labels.append("call")
                elif item["type"] == "function_call_output":
                    labels.append("result")
                elif item.get("role") == "assistant":
                    labels.append("answer")
                else:
                    text = item["content"][0]["text"]
                    labels.append(text if text.startswith("warm-") else text.split("-")[0])
            return Outcome((*runs, "completed"), tuple(labels), actions, tuple(attempts), reset, member, submissions)
        if reset is not None or len(attempts) > len(rows):
            break
        until = START + plan.delays[member]
        rows[row] = AccountState(
            str(row), AccountStatus.RATE_LIMITED, used_percent=100, reset_at=until, primary_reset_at=until
        )
        if (
            len(attempts) < len(rows)
            and failover_decision(
                failure_class="quota",
                downstream_visible=False,
                owner_bound=False,
                candidates_remaining=len(rows) - len(attempts),
            )
            != "failover_next"
        ):
            break
    return Outcome((*runs, "stopped"), (), actions, tuple(attempts), reset, None, submissions)


def campaign(first: int, count: int) -> dict:
    """Run both the pool and its control. Retain one replay per failure signature."""
    coverage = Counter()
    shapes = set()
    violations = {}
    for seed in range(first, first + count):
        plan = generated(seed)
        # Changing a deadline by a second does not create a new kind of journey.
        first_open = min(plan.delays)
        # Provider delays are exercised by the route and packaged drivers only.
        coverage["planned_latency/" + plan.latency] += 1
        shapes.add(replace(plan, latency="prompt", delays=tuple(int(delay != first_open) for delay in plan.delays)))
        coverage["scheduled" if plan.scheduled else "transfer"] += 1
        coverage["drop"] += int(plan.drop)
        coverage["restart"] += int(bool(plan.restart))
        coverage["action"] += int(plan.tool)
        coverage["context"] += int("update" in plan.followup)
        for candidate in (plan, replace(plan, delays=(first_open,))):
            expected = logical(candidate)
            actual = simulate(candidate)
            if expected != actual:
                target, got = asdict(expected), asdict(actual)
                signature = ",".join(k for k in target if got[k] != target[k])
                violations.setdefault(
                    signature, dict(seed=seed, schedule=asdict(candidate), expected=target, simulation=got)
                )
    return dict(first=first, schedules=count, distinct_shapes=len(shapes), coverage=coverage, violations=violations)


if __name__ == "__main__":
    import argparse
    from pathlib import Path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--first", type=int, default=0)
    parser.add_argument("--count", type=int, default=10000)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.count < 1:
        parser.error("at least one schedule is required")
    report = campaign(args.first, args.count)
    if args.out:
        args.out.write_text(json.dumps(report, indent=2) + "\n")
    else:
        print(json.dumps(report, indent=2))
    raise SystemExit(int(bool(report["violations"])))
