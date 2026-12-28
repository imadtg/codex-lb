"""Independent, content-free quota replay and capture invariants."""

import asyncio
import json
import logging
from itertools import product

import pytest

from app.core.balancer.logic import AccountState
from app.core.runtime_logging import JsonFormatter
from app.db.models import AccountStatus
from app.modules.proxy import quota_trace as trace
from scripts.replay_quota import MARKER, inspect_lines, replay
from tests.simulation.virtual_time import VirtualClock

pytestmark = pytest.mark.unit


@pytest.fixture
def records(caplog, monkeypatch):
    caplog.set_level("INFO", logger=trace.logger.name)
    monkeypatch.setattr(trace, "REAL_CLOCK", VirtualClock(epoch_value=100))

    def read():
        lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith(MARKER)]
        assert "private" not in repr(lines)
        return [json.loads(line.removeprefix(MARKER)) for line in lines]

    return read


def exhausted(deadline):
    return {"error": {"code": "usage_limit_reached", "resets_at": deadline, "message": "private content"}}


@pytest.mark.parametrize("first,second,actual", tuple(product((150, 250), (140, 240), (None, 150, 200, 240))))
def test_replay_opening(records, first, second, actual):
    turn = trace.QuotaTrace("bridge")
    turn.refused("private warm", 200)
    with trace.bind(turn):
        other = AccountState(
            "private peer",
            AccountStatus.QUOTA_EXCEEDED,
            used_percent=100,
            primary_reset_at=first,
            secondary_used_percent=100,
            secondary_reset_at=second,
        )
        trace.capture_pool([other], restricted=False, now=100)
        turn.choice(None, actual)
        turn.terminal(exhausted(actual))
    turn.finish()
    turn.finish()
    (record,) = records()
    expected = min(200, max(first, second))
    assert replay(record) == ("matched" if actual == expected else "wrong_deadline", expected, actual)
    line = MARKER + json.dumps(record)
    assert inspect_lines([line, json.dumps({"message": line})])["counts"] == {replay(record).result: 2}


@pytest.mark.parametrize(
    "mode",
    (
        "restricted",
        "partial",
        "missing",
        "no_reset",
        "lost",
        "policy",
        "expired",
        "unknown",
        "spare",
        "reused",
        "bad_tail",
        "bad_row",
    ),
)
def test_replay_uncertainty(mode):
    rows: list[list[object]] = [[0, "active", 0, 0, False], [1, "rate_limited", 150, 0, False]]
    end = [rows[1].copy()]
    events: list[list[object]] = [
        ["pool", mode == "restricted", rows],
        ["choice", 0, None],
        ["refusal", 0, 160],
        ["pool", False, end],
        ["choice", None, None],
    ]
    record = dict(at=100, partial=mode == "partial", terminal=["quota", 150], events=events, surface="http")
    if mode == "missing":
        record["terminal"] = None
    elif mode == "no_reset":
        end[0][2] = -1
    elif mode == "lost":
        end.clear()
    elif mode == "policy":
        end[0][-1] = True
    elif mode == "expired":
        end[0][2] = 100
    elif mode == "unknown":
        end[0][3] = None
    elif mode == "spare":
        end[0][1:3] = ["active", 0]
    elif mode in ("reused", "bad_tail"):
        end.append(rows[0])
        events[-1][1] = 0
        if mode == "bad_tail":
            events.append(["truncated"])
    elif mode == "bad_row":
        end[0][0] = True
    assert replay(record).result == {"reused": "reselected_refused", "spare": "possible_unused_capacity"}.get(
        mode, "inconclusive"
    )


@pytest.mark.parametrize("mode", ("suppressed", "routine", "overflow", "interrupted", "many"))
def test_trace_limits(records, mode):
    turn = trace.QuotaTrace("http")
    member = AccountState("private member", AccountStatus.ACTIVE)
    turn.pool([member] * (129 if mode == "overflow" else 1), restricted=False, now=100)
    if mode == "suppressed":
        turn.suppress()
    for _ in range(150 if mode == "many" else 1):
        turn.choice(member.account_id)
    turn.terminal({"type": "response.completed"} if mode == "routine" else exhausted(150))
    turn.finish(delivered=mode != "interrupted")
    if mode in ("suppressed", "routine"):
        assert records() == []
        return
    (record,) = records()
    assert len(record["events"]) <= 136
    assert record["partial"] == (mode != "interrupted")
    assert replay(record).result == "inconclusive"


async def test_trace_isolation(records):
    async def run(index):
        with trace.bind(trace.QuotaTrace("websocket")):
            await asyncio.sleep(0)
            turn = trace.current()
            assert turn is not None
            turn.refused(f"private {index}", 200 + index)
            await asyncio.sleep(0)
            turn.pool([], restricted=False, now=100)
            turn.choice(None)
            turn.terminal(exhausted(200 + index))
            turn.finish()

    await asyncio.gather(*(run(i) for i in range(8)))
    assert trace.current() is None
    events = records()
    assert sorted(replay(item).expected or 0 for item in events) == list(range(200, 208))
    assert all(item["events"][0][1] == 0 for item in events)


def test_untrusted_log():
    lines = ["ignored", MARKER + "private", MARKER + "{}", json.dumps({"message": MARKER + "null"})]
    assert inspect_lines(lines) == {"counts": {"inconclusive": 3}, "examples": []}


def test_running_replay(capsys):
    record = dict(
        surface="http",
        at=100,
        partial=False,
        terminal=["quota", 151],
        events=[["pool", False, [[0, "quota_exceeded", 150, 0, False]]], ["choice", None, 151]],
    )
    line = JsonFormatter().format(
        logging.LogRecord(trace.logger.name, logging.INFO, "", 1, MARKER + "%s", (json.dumps(record),), None)
    )

    def source():
        yield "private unrelated log line"
        yield line
        assert json.loads(capsys.readouterr().out) == dict(line=2, result="wrong_deadline", expected=150, actual=151)
        yield MARKER + "private invalid input"

    assert inspect_lines(source(), follow=True)["counts"] == {"wrong_deadline": 1, "inconclusive": 1}
    assert "private" not in capsys.readouterr().out


@pytest.mark.parametrize("sticky,quarantined,excluded", tuple(product((False, True), range(3), range(3))))
async def test_parallel_exclusions(records, monkeypatch, sticky, quarantined, excluded):
    """Concurrent retries share quarantine but must never share caller exclusions."""
    from app.db.models import StickySessionKind
    from app.modules.proxy._load_balancer import quarantine
    from app.modules.proxy.load_balancer import LoadBalancer
    from tests.unit.test_proxy_load_balancer_refresh import (
        StubAccountsRepository,
        StubStickySessionsRepository,
        StubUsageRepository,
        _make_account,
        _repo_factory,
    )

    ids = ["private-a", "private-b"]
    accounts = StubAccountsRepository([_make_account(i) for i in ids])
    usage = StubUsageRepository(primary={}, secondary={})
    sessions = StubStickySessionsRepository()
    balancer = LoadBalancer(lambda: _repo_factory(accounts, usage, sessions))
    blocked = set(ids[:quarantined])
    monkeypatch.setattr(quarantine, "is_account_locally_routing_unavailable", blocked.__contains__)

    async def run(order):
        caller = set(order[:excluded])
        with trace.bind(trace.QuotaTrace("http")):
            await asyncio.sleep(0)
            selection = await balancer.select_account(
                sticky_key=order[0] if sticky else None,
                sticky_kind=StickySessionKind.CODEX_SESSION if sticky else None,
                exclude_account_ids=caller,
            )
            allowed = set(ids) - blocked - caller
            if allowed:
                assert selection.account and selection.account.id in allowed
            else:
                assert not selection.account and selection.error_code != "usage_limit_reached"
            observation = trace.current()
            assert observation
            observation.terminal({"error": {"code": "no_accounts" if not allowed else "private"}})
            observation.finish()

    await asyncio.gather(run(ids), run(ids[::-1]))
    from collections import Counter

    expected = Counter()
    for order in (ids, ids[::-1]):
        caller = set(order[:excluded])
        expected.update(["request"] * len(caller) + ["quarantine"] * len(blocked - caller))
    observed = records()
    assert len(observed) == 2
    assert Counter(reason for item in observed for tag, _, reason in item["events"] if tag == "exclude") == expected
    assert all(replay(item).result == "non_quota" for item in observed)


@pytest.mark.parametrize(
    "before,change", tuple(product((True, False), ("correct", "wrong", "lost", "unseen", "stale", "partial", "active")))
)
def test_authorized_snapshot(before, change):
    owner = [0, "quota_exceeded", 180, 0, "none"]
    peer = [1, "rate_limited", 130, 150, "cooldown"]
    proof = ["proof", False, [owner, peer]]
    choice = ["choice", None, None]
    events = [["pool", True, [owner]], *([proof, choice] if before else [choice, proof])]
    if change == "lost":
        proof[2] = [peer]
    elif change == "unseen":
        events.insert(0, ["exclude", 2, "quarantine"])
    elif change == "stale":
        events.extend([["pool", True, [owner]], choice])
    elif change == "active":
        peer[1:] = ["active", 0, 0, "none"]
    record = dict(
        surface="bridge",
        at=100,
        partial=change == "partial",
        events=events,
        terminal=["quota", 151 if change == "wrong" else 150],
    )
    assert replay(record).result == {"correct": "matched", "wrong": "wrong_deadline"}.get(change, "inconclusive")


@pytest.mark.parametrize(
    "expired,condition", tuple(product((False, True), ("normal", "missing", "pressure", "scoped", "policy")))
)
def test_measured_windows(records, expired, condition):
    warning = AccountState(
        "private warning", AccountStatus.REAUTH_REQUIRED, access_token_expires_at=99 if expired else 101
    )
    blocked = AccountState(
        "private limited",
        AccountStatus.RATE_LIMITED,
        used_percent=100,
        primary_reset_at=150,
        secondary_used_percent=100,
        secondary_reset_at=180,
        priority_used_percent=100,
        priority_secondary_used_percent=0,
    )
    if condition == "missing":
        blocked.priority_secondary_used_percent = None
        blocked.secondary_used_percent = None
    elif condition == "pressure":
        blocked.priority_used_percent = 98
    elif condition == "scoped":
        blocked.limit_scoped_usage = True
    elif condition == "policy":
        blocked.routing_policy = "drain"
    turn = trace.QuotaTrace("bridge")
    for _ in range(4):
        turn.pool([warning, blocked], restricted=False, now=100)
    turn.choice(None, 150)
    turn.terminal(exhausted(150))
    turn.finish()
    (record,) = records()
    assert replay(record).result == ("matched" if expired and condition == "normal" else "inconclusive")


@pytest.mark.parametrize(
    "kind,mode", tuple(product(("other", "completed", "quota"), ("replaced", "narrowed", "early")))
)
def test_mixed_evidence(kind, mode, capsys):
    from scripts.replay_quota import LEGACY

    rows = [[0, "active", 0, 0, False], [1, "rate_limited", 150, 0, False]]
    events = [
        ["pool", True, rows],
        ["choice", 0 if mode == "replaced" else None, None],
        ["pool", False, rows[1:]],
        ["choice", None, None],
    ]
    if mode == "early":
        events = [["choice", None, None]]
    record = dict(
        surface="http",
        at=100,
        partial=False,
        events=events,
        terminal=[kind, 150 if kind == "quota" else None],
        failure="private",
    )
    verdict = {"other": "non_quota", "completed": "completed", "quota": "inconclusive"}[kind]
    lines = [marker + json.dumps(record) for marker in (LEGACY, MARKER)]
    report = inspect_lines(lines, follow=True)
    assert report["counts"] == {verdict: 2}
    assert "private" not in repr(report) + capsys.readouterr().out
    events.append(["bad"])
    assert replay(record).result == "inconclusive"
