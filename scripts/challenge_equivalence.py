"""One-shot, reproducible operator substitutions in an isolated Python process.

The fault inventory uses syntax only. It is independent of coverage, test results
and the historical guard-flip list. Only explicit contract violations earn credit.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import inspect
import itertools
import json
import random
from collections import Counter
from contextlib import ExitStack
from pathlib import Path
from typing import get_args
from unittest.mock import patch

from app.core.balancer import logic
from app.modules.proxy import replay_relocation, replay_safety
from scripts import audit_equivalence as audit
from scripts import check_conversation, check_virtual_account, stress_decisions
from scripts.check_conversation import inputs
from scripts.virtual_account import Member, predict
from scripts.virtual_conversation import BINDING, HISTORY, PHASE, TRANSPORT, Conversation

# Select the scope before choosing operators, including paths outside the checker.
SCOPE = {
    logic: (
        "pool_usage_exhaustion",
        "_known_expired_reauth",
        "_credential_eligible",
        "_prepare_routing_candidates",
        "_error_backoff_seconds",
        "_backoff_fallback_allowed",
        "partition_admissible_states",
        "select_account",
        "failover_decision",
    ),
    replay_relocation: (
        "decide_relocation",
        "_ownership_decline_reason",
        "_evidence_decline_reason",
        "_relocated_body",
        "_names_a_prior_response",
        "_current_turn_payload",
    ),
    replay_safety: (
        "project_codex_replay_input",
        "project_http_quota_history",
        "_unanswered_followup_context",
        "durable_resend_retains_required_context",
    ),
}
OPERATORS = {
    ast.Lt: ast.LtE,
    ast.LtE: ast.Lt,
    ast.Gt: ast.GtE,
    ast.GtE: ast.Gt,
    ast.Eq: ast.NotEq,
    ast.Is: ast.IsNot,
    ast.In: ast.NotIn,
    ast.And: ast.Or,
}
OPERATORS.update({v: k for k, v in OPERATORS.items()})


def fingerprint():
    files = [
        Path(__file__),
        Path(audit.__file__),
        Path(audit.__file__).with_name("equivalence_events.cpp"),
        audit.PROFILE,
        audit.PROFILE.with_name("continuity-timing-2026-12-27.json"),
        Path(stress_decisions.__file__),
        *(Path(m.__file__) for m in SCOPE),
    ]
    root = Path(__file__).resolve().parents[1]
    files.extend(
        root / "scripts" / f"{name}.py"
        for name in (
            "check_virtual_account",
            "check_conversation",
            "virtual_account",
            "virtual_conversation",
            "continuity_world",
            "paired_continuity",
            "virtual_lifecycle",
        )
    )
    files.append(root / "tests/integration/test_logical_account.py")
    return hashlib.sha256(b"".join(f.read_bytes() for f in files)).hexdigest()


def inventory(*, branches=False):
    for module, names in SCOPE.items():
        for name in names:
            source, line = inspect.getsourcelines(getattr(module, name))
            tree = ast.parse("".join(source))
            for i, node in enumerate(ast.walk(tree)):
                if branches:
                    if isinstance(node, (ast.If, ast.IfExp)):
                        yield (
                            module,
                            name,
                            i,
                            f"{module.__name__}.{name}:{line + node.lineno - 1}:{node.col_offset}:branch",
                        )
                    continue
                if isinstance(node, ast.Compare) and len(node.ops) == 1:
                    op = node.ops[0]
                elif isinstance(node, ast.BoolOp):
                    op = node.op
                else:
                    continue
                if type(op) in OPERATORS:
                    yield (
                        module,
                        name,
                        i,
                        f"{module.__name__}.{name}:{line + node.lineno - 1}:{node.col_offset}:{type(op).__name__}",
                    )


def mutant(module, name, index, hit):
    # Mutate the entire operator, preserving short-circuit and operand evaluation.
    # The marker records reach even when the changed expression subsequently raises.
    tree = ast.parse(inspect.getsource(getattr(module, name)))
    node = list(ast.walk(tree))[index]
    if isinstance(node, (ast.If, ast.IfExp)):
        node.test = ast.UnaryOp(ast.Not(), node.test)
        node = node.test
    elif isinstance(node, ast.Compare):
        node.ops[0] = OPERATORS[type(node.ops[0])]()
    elif isinstance(node, ast.BoolOp):
        node.op = OPERATORS[type(node.op)]()
    else:
        raise ValueError("unsupported site")

    target = node

    class Mark(ast.NodeTransformer):
        def visit(self, node):
            if node is target:
                return ast.IfExp(ast.Call(ast.Name("_equivalence_hit", ast.Load()), [], []), node, ast.Constant(False))
            return super().visit(node)

    Mark().visit(tree)
    ns = dict(vars(module), _equivalence_hit=hit)
    exec(compile(ast.fix_missing_locations(tree), "<isolated challenge>", "exec"), ns)
    return ns[name]


def check_recovery():
    # Cross exact window boundaries with the peer's credentials. Do not require
    # a specific winner when several accounts could deliver the same result.
    for member, peer, strategy in itertools.product(
        audit.STATES, audit.STATES, ("round_robin", "capacity_weighted", "sequential_drain")
    ):
        original = (member, peer)
        expected = predict(tuple(m.change("tick") for m in original))
        rows = [audit.encode(i, m, audit.START) for i, m in enumerate(original)]
        now = audit.START + audit.UNIT
        result = logic.select_account(rows, now=now, routing_strategy=strategy)
        if result.account:
            if int(result.account.account_id) not in expected.allowed:
                return "expired_or_blocked"
        elif expected.allowed:
            return "missed_reopening"
        elif expected.retry is not None:
            if result.error_code != "usage_limit_reached" or result.resets_at != now + expected.retry * audit.UNIT:
                return "wrong_deadline"
        elif result.error_code == "usage_limit_reached":
            return "false_exhaustion"
    return None


def check_batches():
    for transport, web, batch, metadata in itertools.product(*stress_decisions.CORE):
        if issue := stress_decisions.check_move([audit.ASK], transport, web, batch, metadata, "", 2, 1):
            return issue
    for final, role, content in itertools.product(
        (True, False), ("user", "developer"), ("plain", [{"type": "input_text", "text": "plain"}])
    ):
        answer = {**audit.ANSWER, "phase": "final_answer" if final else "commentary"}
        update = {"role": "developer", "content": content}
        follow = {**audit.NEXT, "role": role}
        body = [audit.ASK, answer, update, follow]
        value = replay_safety.project_codex_replay_input(
            {"model": "gpt-5.4", "input": json.loads(json.dumps(body))}, stored_count=1, pending_tool_calls={}
        )
        if value != (body if final and role == "user" else None):
            return "context_boundary"
    return None


def check_selection():
    states = (*audit.STATES, Member().change("unmeasured"))
    for width in (1, 2):
        for pool in itertools.product(states, repeat=width):
            _, issue = audit.select(pool)
            if issue:
                return issue
    return None


def check_history():
    for history, binding, phase, transport in itertools.product(HISTORY, BINDING, PHASE, TRANSPORT):
        expected, params = inputs(history, binding, phase, transport)
        verdict = replay_relocation.decide_relocation(params)
        movable = Conversation(history=history, binding=binding, phase=phase).may_move
        if verdict.movable != movable:
            return "unexpected_move" if verdict.movable else "stranded_history"
        if verdict.body != ({"model": "gpt-5.4", "input": expected} if movable else None):
            return "changed_history"
        if verdict.requires_recovery_fence != (movable and phase == "lost"):
            return "wrong_fence"
    for kind in ("compact", "search", "pending", "settled", "text"):
        for length in (1, 41, 905):
            issue = audit.history_case(length, 4, kind, "portable", "refused", "http_bridge")
            if issue:
                return issue
    return None


def check_http():
    for length in (1, 2, 20, 250):
        prefix = [audit.ASK, audit.ANSWER] * length
        for previous in (audit.ASK, audit.ANSWER):
            body = [*prefix, audit.ASK, previous, audit.NEXT]
            result = replay_safety.project_http_quota_history(
                {"model": "gpt-5.4", "input": json.loads(json.dumps(body))}
            )
            if result != (body if previous == audit.ANSWER else None):
                return "unverified_or_changed_history"
    return None


def check_failover():
    return "wrong_failover" if audit.failover_cases()["violations"] else None


def check_backoff():
    # Vary the topology and expiry together. An owner may retry itself, but
    # an ordinary solitary candidate needs to wait out transient backoff.
    for peer, hard, over, offset, enabled in itertools.product(
        ("absent", "open", "cooldown", "paused", "revoked", "short", "weekly"),
        (False, True),
        range(5),
        (-1, 0, 1),
        (True, False),
    ):
        if hard and peer != "absent":
            continue
        owner = audit.encode(0, Member(), audit.START)
        owner.error_count = logic.ERROR_BACKOFF_THRESHOLD + over
        owner.last_error_at = audit.START
        rows = [owner]
        if peer != "absent":
            rows.append(audit.encode(1, Member() if peer == "open" else Member().change(peer), audit.START))
        now = audit.START + min(300, 30 * 2**over) + offset
        result = logic.select_account(
            rows, now=now, routing_strategy="round_robin", hard_owner_pool=hard, allow_backoff_fallback=enabled
        )
        allowed = set()
        if peer == "open":
            allowed.add("1")
        if offset >= 0 or (enabled and (hard or peer not in ("absent", "open", "cooldown"))):
            allowed.add("0")
        if result.account and result.account.account_id not in allowed:
            return "premature_backoff_retry"
        if not result.account and allowed:
            return "stranded_during_recovery"
    return None


def check_routing_modes():
    # Vary policies independently of customer requests. A seeded foreground
    # selection never carries the probe. Probe reservations are unseeded and
    # omit strategies that select before the probe stage.
    for strategy, health, mode in itertools.product(
        get_args(logic.RoutingStrategy),
        (logic.HEALTH_TIER_HEALTHY, logic.HEALTH_TIER_PROBING, logic.HEALTH_TIER_DRAINING),
        ("ordinary", "seeded", "probe"),
    ):
        probe = mode == "probe"
        if probe and strategy in ("single_account", "weekly_first", "sequential_drain", "reset_drain"):
            continue
        owner, peer = (audit.encode(i, Member(), audit.START) for i in range(2))
        owner.health_tier = health
        owner.weekly_subscription_used = 10
        peer.weekly_subscription_used = 20
        result = logic.select_account(
            [owner, peer],
            now=audit.START,
            routing_strategy=strategy,
            deterministic_probe=True,
            recovery_probe_only=probe,
            selection_seed="session" if mode == "seeded" else None,
        )
        if probe:
            if result.account is not (owner if health == logic.HEALTH_TIER_PROBING else None):
                return "wrong_probe"
        elif result.account is None:
            return "stranded_by_strategy"
    # Unmeasured availability cannot establish the spare required for
    # opportunistic work. Only a foreground request was denied by local policy.
    for traffic in ("foreground", "opportunistic"):
        row = audit.encode(0, Member(), audit.START)
        row.usage_limit_state = logic.AccountUsageLimitState.REACHED
        result = logic.select_account([row], now=audit.START, traffic_class=traffic)
        code = "account_usage_limit_reached" if traffic == "foreground" else None
        if result.account is not None or result.error_code != code:
            return "wrong_policy_denial"
    return None


def check_prefix():
    # A portable suffix alone cannot establish that the missing prefix is safe.
    for first, extra, last in itertools.product(
        ("user", "assistant"), ("plain", "summary", "search"), ("user", "assistant")
    ):
        body = [audit.ASK if first == "user" else audit.ANSWER]
        if extra != "plain":
            body.append(audit.PREFIX["compact"] if extra == "summary" else audit.OUTPUT["search"])
        body.extend((audit.ANSWER, audit.NEXT if last == "user" else audit.ANSWER))
        result = replay_safety.project_http_quota_history({"model": "gpt-5.4", "input": json.loads(json.dumps(body))})
        # Raw search metadata needs the preceding account-neutral projection.
        allowed = first == last == "user" and extra != "search"
        if result != (body if allowed else None):
            return "incomplete_or_lost_prefix"
    return None


def check_context():
    # Grow the same unanswered turn as updates and retries arrive. A refusal
    # adds no new assistant boundary. Every earlier input must survive.
    update = {"type": "message", "role": "developer", "content": "Continue."}
    for width in range(1, 6):
        for sequence in itertools.product(("user", "developer"), repeat=width):
            if "developer" not in sequence:
                continue
            tail = [audit.NEXT if role == "user" else update for role in sequence]
            for phase, manifest in (("final_answer", {}), ("commentary", {}), ("final_answer", None)):
                body = [audit.ASK, {**audit.ANSWER, "phase": phase}, *tail]
                expected = phase == "final_answer" and manifest == {} and sequence[-1] == "user"
                actual = replay_safety.project_codex_replay_input(
                    {"input": json.loads(json.dumps(body))}, stored_count=1, pending_tool_calls=manifest
                )
                if actual != (body if expected else None):
                    return "unanswered_context"
                ordinary = replay_safety.durable_resend_retains_required_context(
                    json.loads(json.dumps(body)),
                    stored_count=1,
                    pending_tool_calls=manifest,
                    hoisted_instruction_positions=(),
                    client_anchored=False,
                )
                if ordinary != expected:
                    return "ordinary_unanswered_context"
    variants = (
        {"status": "in_progress"},
        {"extra": True},
        {"content": [{"type": "input_image", "image_url": "data:image/png;base64,AA=="}]},
    )
    for phase, variant, count in itertools.product(("final_answer", "commentary"), variants, (1, 2)):
        update = {"role": "developer", "content": "instruction", **variant}
        body = [audit.ASK, {**audit.ANSWER, "phase": phase}, update, audit.NEXT]
        result = replay_safety.project_codex_replay_input(
            {"model": "gpt-5.4", "input": json.loads(json.dumps(body))}, stored_count=count, pending_tool_calls={}
        )
        if result is not None or replay_safety.durable_resend_retains_required_context(
            json.loads(json.dumps(body)),
            stored_count=count,
            pending_tool_calls={},
            hoisted_instruction_positions=(),
            client_anchored=False,
        ):
            return "unverified_context"

    # These inputs differ only in evidence that is absent from the portable client model.
    for anchored, lite, hoisted in itertools.product((False, True), repeat=3):
        prefix = [audit.PREFIX["lite"], audit.ASK] if lite else [audit.ASK]
        body = [
            *prefix,
            {**audit.ANSWER, "phase": "final_answer"},
            {"role": "developer", "content": "Update"},
            audit.NEXT,
        ]
        allowed = replay_safety.durable_resend_retains_required_context(
            json.loads(json.dumps(body)),
            stored_count=len(prefix),
            pending_tool_calls={},
            hoisted_instruction_positions=(len(prefix) + 1,) if hoisted else (),
            client_anchored=anchored,
        )
        if allowed != (not anchored and not lite and not hoisted):
            return "unverified_ordinary_context"
    return None


def check_paired(seeds=range(128)):
    """Replay identical conversations for each substitution. Keep the first disagreement."""
    from scripts.paired_continuity import logical, simulate
    from scripts.virtual_lifecycle import paired_plans

    for case, plan in paired_plans(seeds).items():
        if simulate(plan) != logical(plan):
            return case
    return None


def checks(module, name, suite):
    if suite == "paired":
        return (check_paired,)
    if name == "failover_decision":
        return (check_failover,)
    if module is logic:
        group = (check_selection, check_recovery, check_backoff)
        if suite == "full":
            return (*group, check_routing_modes)
    elif name == "project_http_quota_history":
        group = (check_http, check_prefix)
        if suite == "expanded":
            return group[:1]
    else:
        group = (check_history, check_batches, check_context)
    return group[: {"base": 1, "expanded": 2, "full": 3}[suite]]


def trial(site, *, suite="full", probe=None):
    module, name, index, label = site
    fired = False

    def hit():
        nonlocal fired
        fired = True
        return True

    altered = mutant(module, name, index, hit)
    original = getattr(module, name)
    with ExitStack() as patches:
        # Imports by value outlive a patch on the defining module. Replace all
        # bound references used by the checked entry points, then restore them.
        check_conversation.select.cache_clear()
        patches.callback(check_conversation.select.cache_clear)
        for namespace in (*SCOPE, audit, stress_decisions, check_virtual_account, check_conversation):
            for alias, value in list(vars(namespace).items()):
                if value is original:
                    patches.enter_context(patch.object(namespace, alias, altered))
        try:
            for check in (probe,) if probe else checks(module, name, suite):
                if issue := check():
                    break
        except Exception as exc:
            return [label, "exception", type(exc).__name__]
    if issue and not fired:
        raise RuntimeError("unreached fault changed an outcome")
    return [label, "detected" if issue else "survived" if fired else "unreached", issue]


def compare_sampling(first: int, selected: list[int]) -> dict:
    """Compare equal budgets on the same sites. Use only fast, isolated executions."""
    digest = fingerprint()
    sites = list(inventory())
    results = {}
    for label, seeds in (("consecutive", list(range(first, first + len(selected)))), ("diverse", selected)):

        def probe(seeds=seeds):
            return check_paired(seeds)

        if issue := probe():
            raise RuntimeError(f"invalid clean control {issue}")
        rows = [trial(site, probe=probe) for site in sites]
        results[label] = dict(seeds=seeds, counts=Counter(row[1] for row in rows), rows=rows)
    if fingerprint() != digest:
        raise RuntimeError("candidate changed mid-campaign")
    return dict(freeze=digest, population=len(sites), **results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int)
    parser.add_argument("--freeze")
    parser.add_argument("--report", type=Path)
    parser.add_argument("--compare-sampling", type=Path, help="JSON with first and selected conversation seeds")
    parser.add_argument("--count", type=int, default=128)
    parser.add_argument("--suite", choices=("base", "expanded", "full", "paired"), default="full")
    parser.add_argument("--worlds", type=int, help="generate this many environmental traces per site")
    parser.add_argument("--first-world", type=int, default=0)
    parser.add_argument("--branches", action="store_true", help="independent branch inversion inventory")
    parser.add_argument("--remaining", action="store_true", help="test the complement of the original draw")
    args = parser.parse_args()
    exceptions: dict[str, str] = {}
    active = ""
    if args.worlds is not None:
        from scripts.continuity_world import CHECKS, generate

        if args.worlds < 1 or args.compare_sampling:
            parser.error("supply a positive separate environment budget")
        worlds = [generate(i) for i in range(args.first_world, args.first_world + args.worlds)]

        def probe():
            for w in worlds:
                for check in CHECKS:
                    try:
                        issue = check(w)
                    except Exception as exc:
                        # Independent worlds have no shared fixtures. A crash cannot
                        # earn credit or suppress an explicit violation elsewhere.
                        if not active:
                            raise
                        exceptions.setdefault(active, f"{w.seed}/{check.__name__}/{type(exc).__name__}")
                        continue
                    if issue:
                        return f"{w.seed}/{check.__name__}/{issue}"
            return None

        if error := probe():
            raise RuntimeError(f"clean world failed {error}")
    else:
        probe = None
    if args.compare_sampling:
        if not args.report:
            parser.error("--compare-sampling requires --report")
        plan = json.loads(args.compare_sampling.read_text())
        if not plan["selected"] or len(plan["selected"]) != len(set(plan["selected"])):
            parser.error("expected distinct seeds")
        args.report.write_text(json.dumps(compare_sampling(plan["first"], plan["selected"]), indent=2) + "\n")
        return
    digest = fingerprint()
    sites = list(inventory(branches=args.branches))
    controls = dict.fromkeys(check for module, name, _, _ in sites for check in checks(module, name, args.suite))
    for check in () if probe else controls:
        if issue := check():
            raise RuntimeError(f"invalid clean control {check.__name__}: {issue}")
    if args.seed is None:
        print(digest, len(sites))
        return
    if args.freeze != digest or not args.report or not 0 < args.count <= len(sites):
        parser.error("supply the frozen digest, report and a valid sample size")
    selected = random.Random(args.seed).sample(sites, args.count)
    if args.remaining:
        selected = [site for site in sites if site not in selected]
    if not selected:
        parser.error("empty sample")
    rows = []
    for site in selected:
        active = site[-1]
        row = trial(site, suite=args.suite, probe=probe)
        if active in exceptions and row[1] != "detected":
            row = [active, "exception", exceptions[active]]
        rows.append(row)
    if fingerprint() != digest:
        raise RuntimeError("candidate changed mid-campaign")
    counts = Counter(row[1] for row in rows)
    args.report.write_text(
        json.dumps(
            dict(
                seed=args.seed,
                freeze=digest,
                population=len(sites),
                suite="world" if probe else args.suite,
                worlds=args.worlds,
                first_world=args.first_world,
                exceptions=exceptions,
                inventory="branches" if args.branches else "operators",
                remaining=args.remaining,
                count=args.count,
                counts=counts,
                rows=rows,
            ),
            indent=2,
        )
        + "\n"
    )
    print(dict(counts))


if __name__ == "__main__":
    main()
