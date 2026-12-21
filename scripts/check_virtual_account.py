"""Adapter for the selector under test. Executed in a disposable snapshot by audit_virtual_account."""

from __future__ import annotations

import json
import sys
from collections import Counter
from dataclasses import asdict

from app.core.balancer.logic import AccountState, select_account
from app.db.models import AccountStatus as Status
from scripts.virtual_account import Member, Pool, Trace, advance, alphabet, generate, graph, predict, shrink

START = 1_800_000_000
UNIT = 3600
CREDENTIAL = {
    "valid": Status.ACTIVE,
    "warning": Status.REAUTH_REQUIRED,
    "expired": Status.REAUTH_REQUIRED,
    "revoked": Status.REAUTH_REQUIRED,
    "paused": Status.PAUSED,
    "removed": Status.DEACTIVATED,
}


def encode(index: int, member: Member, now: int) -> AccountState:
    p, s = member.primary, member.secondary
    status = CREDENTIAL[member.credential]
    if member.credential in ("valid", "warning") and (p or s):
        status = Status.QUOTA_EXCEEDED if s else Status.RATE_LIMITED
    return AccountState(
        str(index),
        status,
        deactivation_reason="Authentication token revoked - re-login required"
        if member.credential == "revoked"
        else None,
        access_token_expires_at={"expired": now, "warning": now + UNIT}.get(member.credential),
        used_percent=100 if p and member.measured else None,
        secondary_used_percent=100 if s else None,
        primary_reset_at=now + p * UNIT if p and member.measured else None,
        secondary_reset_at=now + s * UNIT if s else None,
        reset_at=now + max(p, s) * UNIT if p or s else None,
        cooldown_until=now + UNIT if member.cooling else None,
    )


class Adapter:
    def __init__(self, pool: Pool):
        self.now = START
        self.selected: int | None = None
        self.rows = [encode(i, m, self.now) for i, m in enumerate(pool)]

    def step(self, pool: Pool, action: str) -> tuple[str, str | None]:
        if action == "tick":
            self.now += UNIT
            # A new credential event supersedes a quota status in the single
            # status column. Let the selector expire ordinary windows itself.
            for i, row in enumerate(self.rows):
                if row.access_token_expires_at == self.now and row.status in (
                    Status.RATE_LIMITED,
                    Status.QUOTA_EXCEEDED,
                ):
                    self.rows[i] = encode(i, pool[i], self.now)
        elif action != "request":
            i = int(action.split("/")[0])
            self.rows[i] = encode(i, pool[i], self.now)
        wanted = predict(pool)
        result = select_account(self.rows, now=self.now, routing_strategy="round_robin")
        self.selected = int(result.account.account_id) if result.account else None
        if result.account:
            if int(result.account.account_id) not in wanted.allowed:
                return "dispatch", "forbidden_dispatch"
            return "dispatch", None
        if wanted.allowed:
            return "stop", "unused_capacity"
        if result.error_code == "usage_limit_reached":
            if wanted.retry is None:
                return "quota", "false_exhaustion"
            if result.resets_at != self.now + wanted.retry * UNIT:
                return "quota", "wrong_deadline"
            return "quota", None
        return "stop", "missing_exhaustion" if wanted.retry is not None else None


def replay(size: int, trace: Trace) -> str | None:
    pool = (Member(),) * size
    target = Adapter(pool)
    for action in trace:
        pool = advance(pool, action)
        _, error = target.step(pool, action)
        if error:
            return error
    return None


def audit(seeds: int, length: int, first: int = 0) -> dict:
    states = set()
    counts: Counter[str] = Counter()
    examples = {}
    actions: Counter[str] = Counter()
    for source, path, event, dest in graph():
        states.add(source)
        outcome, error = Adapter(source).step(dest, event)
        actions[event] += 1
        counts[outcome] += 1
        if error and error not in examples:
            trace = (*path, event)
            examples[error] = dict(source=[asdict(m) for m in source], action=event, trace=trace)
    for seed in range(first, first + seeds):
        size = 1 + seed % 8
        trace = generate(seed, size, length)
        error = replay(size, trace)
        if error and error not in examples:
            reduced = shrink(trace, lambda t: replay(size, t) == error)
            examples[error] = dict(size=size, seed=seed, trace=reduced)
    missing = {a: len(states) - actions[a] for a in alphabet(2) if actions[a] != len(states)}
    return dict(
        states=len(states),
        edges=counts.total(),
        outcomes=counts,
        missing=missing,
        seeds=seeds,
        first=first,
        length=length,
        violations=examples,
    )


if __name__ == "__main__":
    print(json.dumps(audit(*map(int, sys.argv[1:]))))
