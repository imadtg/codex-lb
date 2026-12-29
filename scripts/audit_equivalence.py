"""Offline differential checks for the logical account. No operator data is required."""

from __future__ import annotations

import argparse
import ast
import inspect
import itertools
import json
import random
import subprocess
import tempfile
from collections import Counter
from dataclasses import replace
from pathlib import Path
from time import perf_counter
from typing import Any, get_args

from app.core.balancer import logic
from app.core.balancer.types import FailureClass
from app.modules.proxy import replay_relocation
from scripts.check_conversation import ANSWER, ASK, CALL, NEXT, OUTPUT, PREFIX, RESULT, inputs, unanswered
from scripts.check_virtual_account import START, UNIT, audit, encode
from scripts.virtual_account import Member, predict
from scripts.virtual_conversation import BINDING, TRANSPORT, Conversation

PROFILE = Path(__file__).resolve().parents[1] / "docs/evidence/continuity-shapes-2026-12-21.json"
STATES = tuple(
    Member().change(s)
    for s in ("clear", "warning", "short", "long", "weekly", "both", "revoked", "paused", "cooldown", "expired")
)
STATES += (Member(secondary=1),)
TOTALS = ("ticks", "overlap", "stale", "completed", "refusals", "stopped", "replacement_available", "after_acceptance")


def failover_partition():
    """Certify the integer partition only while the source has one approved use."""
    tree = ast.parse(inspect.getsource(logic.failover_decision))
    uses = [n for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id == "candidates_remaining"]
    if (
        len(uses) != 1
        or not any(
            isinstance(n, ast.Compare)
            and n.left is uses[0]
            and len(n.ops) == 1
            and isinstance(n.ops[0], ast.LtE)
            and isinstance(n.comparators[0], ast.Constant)
            and n.comparators[0].value == 0
            for n in ast.walk(tree)
        )
        or any(
            isinstance(n, (ast.Call, ast.Attribute, ast.Subscript, ast.Import, ast.ImportFrom)) for n in ast.walk(tree)
        )
    ):
        raise ValueError("recheck the candidate-count partition")
    return failover_cases()


def failover_cases():
    errors = []
    count = 0
    for failure, visible, bound, retry, remaining in itertools.product(
        get_args(FailureClass), (False, True), (False, True), (False, True), (0, 1)
    ):
        same = bound and retry and failure != "account_unavailable"
        other = remaining and not bound and failure != "non_retryable"
        expected = "surface" if visible else "retry_same_account" if same else "failover_next" if other else "surface"
        got = logic.failover_decision(
            failure_class=failure,
            downstream_visible=visible,
            owner_bound=bound,
            same_account_retry_available=retry,
            candidates_remaining=remaining,
        )
        count += 1
        if got != expected:
            errors.append([failure, visible, bound, retry, remaining, expected, got])
    return {"cases": count, "violations": errors}


def select(pool):
    result = logic.select_account(
        [encode(i, member, START) for i, member in enumerate(pool)], now=START, routing_strategy="round_robin"
    )
    expected = predict(pool)
    index = int(result.account.account_id) if result.account else -1
    error = None
    if index >= 0:
        if index not in expected.allowed:
            error = "forbidden_dispatch"
    elif expected.allowed:
        error = "unused_capacity"
    elif result.error_code == "usage_limit_reached":
        if expected.retry is None:
            error = "false_exhaustion"
        elif result.resets_at != START + UNIT * expected.retry:
            error = "wrong_deadline"
    elif expected.retry is not None:
        error = "missing_deadline"
    return index, error


def campaign(seed, turns, samples, *, paced=False, churn=False):
    if churn and not paced:
        raise ValueError("churn requires paced execution")
    profile = json.loads(PROFILE.read_text())
    shapes = [key.replace("+", " ") for key, weight in profile["histories"].items() for _ in range(weight)]
    widths = [key for key, weight in profile["pools"].items() for _ in range(weight)]
    rows = {}
    wire = [f"{seed} {turns} {samples} {len(shapes)} {len(widths)}", *shapes, *widths]
    for width in (1, 2, 4):
        for key, pool in enumerate(itertools.product(STATES, repeat=width)):
            index, error = select(pool)
            rows[width, key] = error
            wire.append(str(index))
    wire.extend(str(STATES.index(m.change("tick"))) for m in STATES)
    timings = []
    if paced:
        data = json.loads(PROFILE.with_name("continuity-timing-2026-12-27.json").read_text())
        timings = [key for key, weight in data["timing"].items() for _ in range(weight)]
        if len(timings) != data["requests"] or not timings:
            raise ValueError("invalid timing profile")
    wire.extend([str(len(timings)), *timings, str(int(churn))])
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "events"
        subprocess.run(
            ["c++", "-std=c++20", "-O3", Path(__file__).with_name("equivalence_events.cpp"), "-o", exe], check=True
        )
        start = perf_counter()
        output = subprocess.run([exe], input="\n".join(wire) + "\n", capture_output=True, text=True, check=True).stdout
        elapsed = perf_counter() - start
    counts = Counter()
    examples = []
    frequencies = Counter()
    violations = {}
    for line in output.splitlines():
        kind, *values = line.split()
        numbers = list(map(int, values))
        if kind == "P":
            width, key, visits = numbers
            counts["visited_rows"] += 1
            counts["lookups"] += visits
            if error := rows[width, key]:
                violations.setdefault(error, [width, key])
        elif kind == "H":
            frequencies[shapes[numbers[0]]] += numbers[1]
        elif kind in ("S", "R"):
            counts["rare" if kind == "R" else "regular"] += 1
            examples.append(numbers)
        elif kind == "C":
            counts["changes"], counts["during_dispatch"] = numbers
        elif kind == "T":
            counts.update(dict(zip(TOTALS, numbers, strict=True)))
    if (
        "changes" not in counts
        or frequencies.total() != turns
        or counts["regular"] != samples
        or counts["completed"] + counts["refusals"] + counts["stopped"] != turns
    ):
        raise ValueError("incomplete campaign")
    counts["shapes"] = len(frequencies)
    weights = Counter(shapes)
    distance = 0.5 * sum(abs(frequencies[key] / turns - weight / len(shapes)) for key, weight in weights.items())
    return dict(
        seed=seed,
        paced=paced,
        churn=churn,
        turns=turns,
        shape_total_variation=distance,
        compiled_seconds=elapsed,
        rows=len(rows),
        counts=counts,
        violations=violations,
    ), examples


def history_case(prefix, suffix, kind, binding, phase, transport, steps=()):
    """Give every visible message a distinct position and an independent expected copy."""
    _, params = inputs("text", binding, phase, transport)
    items = []
    for i in range(prefix):
        template: dict[str, Any] = ASK if (prefix - i) % 2 else ANSWER
        items.append({**template, "content": [{**template["content"][0], "text": str(i)}]})
    if kind == "compact" and prefix >= 3:
        items[1] = PREFIX["compact"]
    # Reserve room for every retained input before filling the measured gap.
    spare = suffix - 1 - (len(steps) or 1)
    if spare < int(kind == "search"):
        raise ValueError("history does not fit")
    extras: list[dict[str, Any]] = [{**OUTPUT["reasoning"], "encrypted_content": str(i)} for i in range(spare)]
    if kind == "search" and extras:
        extras[0] = OUTPUT["search"]
    manifest = {}
    if kind in ("pending", "settled"):
        manifest = {"call_one": "function_call"}
        items.extend([*extras, CALL, RESULT if kind == "settled" else NEXT])
    elif steps:
        items.extend([*extras, {**ANSWER, "phase": "final_answer"}, *unanswered(steps)])
    else:
        items.extend([*extras, ANSWER, NEXT])
    payload = {**params.payload, "input": items}
    proof = replay_relocation.VerifiedCodexPrefix(prefix, manifest)
    params = replace(params, payload=json.loads(json.dumps(payload)), codex_prefix=proof)
    expected_move = Conversation(history=kind, binding=binding, phase=phase).may_move
    verdict = replay_relocation.decide_relocation(params)
    if expected_move != verdict.movable:
        return "unsafe_replay" if verdict.movable else "stranded_history"
    if verdict.body != (payload if expected_move else None):
        return "changed_history"
    if verdict.requires_recovery_fence:
        return "unexpected_fence"
    return None


def replays(seed, examples):
    rng = random.Random(seed)
    errors = {}
    checks = Counter()
    # Keep the existing draw of shape, history class and transport stable.
    messages = random.Random(f"followups-{seed}")
    for turn, p, q, active, owner, chosen, width, failure in examples:
        kind = rng.choice(("text", "search", "compact", "settled", "pending"))
        if (kind == "search" and q < 3) or (kind == "compact" and p < 3):
            kind = "text"
        phase = (
            "accepted" if failure == 5 else "refused" if failure else rng.choice(("ready", "visible", "stale", "ready"))
        )
        binding = rng.choice(BINDING) if active and owner >= 0 and rng.randrange(3) == 0 else "portable"
        case = [kind, binding, phase, rng.choice(TRANSPORT)]
        room = q - 1 - int(kind == "search")
        minimum = 2 + int(kind == "search")
        if kind not in ("pending", "settled") and room >= 2 and messages.getrandbits(1):
            steps = messages.choices(("request", "update"), k=messages.randint(1, room - 1))
            steps[messages.randrange(len(steps))] = "request"
            steps.append("continue")
            case.append(steps)
            minimum += len(steps) - 1
            checks["resumed"] += 1
            checks["with_update"] += int("update" in steps)
            checks["multiple_unanswered"] += int(steps.count("request") > 1)
        checks[kind] += 1
        checks["long" if p >= 40 else "short"] += 1
        if chosen >= 0 and owner >= 0 and chosen != owner:
            checks["owner_change"] += 1
        issue = history_case(p, q, *case)
        if issue and issue not in errors:
            # Keep a direct witness, then reduce the two independent lengths.
            a, b = p, q
            for x, y in ((1, q), (3, q), (p, minimum), (1, minimum), (3, minimum)):
                if (kind != "compact" or x >= 3) and x <= a and y <= b and history_case(x, y, *case) == issue:
                    a, b = x, y
            errors[issue] = dict(turn=turn, original=[p, q, *case], reduced=[a, b, *case])
    return dict(samples=len(examples), counts=checks, violations=errors)


def route_shapes(examples):
    """One measured shape per width, contention, ownership change and pre-acceptance outcome."""
    selected = {}
    for turn, p, q, active, owner, chosen, width, failure in examples:
        if width == 1 or failure == 5:
            continue
        key = (width, active > 0, owner >= 0 and chosen >= 0 and owner != chosen, chosen < 0, failure)
        selected.setdefault(key, [turn, p, q, width, chosen < 0])
    return list(selected.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--churn", action="store_true", help="inject independent changes during the paced workload")
    parser.add_argument("--paced", action="store_true", help="sample joint gaps, durations and session reuse")
    parser.add_argument("--seed", type=int, default=1228)
    parser.add_argument("--turns", type=int, default=1000000)
    parser.add_argument("--samples", type=int, default=1024)
    parser.add_argument("--route-shapes", type=Path, help="save representative lengths and pool dimensions for ASGI")
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    if not (0 <= args.seed < 2**64 and 1 <= args.samples <= min(1000000, args.turns) and args.turns <= 10**12):
        parser.error("invalid workload size or seed")
    start = perf_counter()
    workload, examples = campaign(args.seed, args.turns, args.samples, paced=args.paced, churn=args.churn)
    if args.route_shapes:
        args.route_shapes.write_text(json.dumps(route_shapes(examples)) + "\n")
    results = dict(
        workload=workload, history=replays(args.seed, examples), failover=failover_partition(), graph=audit(0, 0)
    )
    args.report.write_text(json.dumps(dict(**results, seconds=perf_counter() - start), indent=2) + "\n")
    return int(any(section["violations"] for section in results.values()) or bool(results["graph"]["missing"]))


if __name__ == "__main__":
    raise SystemExit(main())
