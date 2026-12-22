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

pytestmark = pytest.mark.unit


@pytest.fixture
def records(caplog, monkeypatch):
    caplog.set_level("INFO", logger=trace.logger.name)
    monkeypatch.setattr(trace, "time", type("Clock", (), {"time": staticmethod(lambda: 100)}))

    def read():
        lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith(MARKER)]
        assert "private" not in repr(lines)
        return [json.loads(line.removeprefix(MARKER)) for line in lines]

    return read


def exhausted(deadline):
    return {"error": {"code": "usage_limit_reached", "resets_at": deadline, "message": "private content"}}


@pytest.mark.parametrize("first,second,actual", product((150, 250), (140, 240), (None, 150, 200, 240)))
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
