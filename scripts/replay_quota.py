"""Check anonymous quota decisions offline. Reads text or JSON logs from stdin."""

import argparse
import json
import sys
from collections import Counter
from collections.abc import Iterable, Iterator
from typing import NamedTuple

MARKER = "continuity_quota version=2 "


class Verdict(NamedTuple):
    result: str
    expected: int | None = None
    actual: int | None = None


def _valid_member(value: object) -> bool:
    return type(value) is int and 0 <= value < 128


def _valid_time(value: object) -> bool:
    return type(value) is int and 0 < value < 2**40


def replay(record: dict) -> Verdict:
    """Independently evaluate the last candidate pool plus earlier distinct refusals."""
    unknown = Verdict("inconclusive")
    if record.get("partial") is not False or record.get("surface") not in ("http", "bridge", "websocket"):
        return unknown
    terminal = record.get("terminal")
    events = record.get("events")
    now = record.get("at")
    if not isinstance(terminal, list) or len(terminal) != 2 or not _valid_time(now):
        return unknown
    if not isinstance(events, list) or not 1 <= len(events) <= 136:
        return unknown
    kind, actual = terminal
    if actual is not None and not _valid_time(actual):
        return unknown
    if kind not in ("completed", "quota", "other") or (kind != "quota" and actual is not None):
        return unknown
    refused: dict[int, int] = {}
    reselected = False
    rows = 0
    pool = None
    selected = None
    awaiting_choice = False
    restricted = False
    for event in events:
        if not isinstance(event, list) or len(event) != 3:
            return unknown
        tag, member, value = event
        if tag == "pool":
            if type(member) is not bool or not isinstance(value, list) or len(value) > 128:
                return unknown
            if selected is not None:
                return unknown
            previous = set(pool or ()) - refused.keys()
            restricted |= member
            rows += len(value)
            if rows > 128:
                return unknown
            # A replacement snapshot supersedes earlier health observations.
            pool = {}
            for row in value:
                if not isinstance(row, list) or len(row) != 5:
                    return unknown
                index, status, primary, secondary, constrained = row
                if not _valid_member(index) or index in pool or type(constrained) is not bool:
                    return unknown
                if any(w is not None and (type(w) is not int or not -1 <= w < 2**40) for w in (primary, secondary)):
                    return unknown
                if status not in (
                    "active",
                    "paused",
                    "deactivated",
                    "reauth_required",
                    "rate_limited",
                    "quota_exceeded",
                ):
                    return unknown
                pool[index] = (status, primary, secondary, constrained)
            if not previous.issubset(pool):
                return unknown
            awaiting_choice = True
        elif tag == "choice":
            if pool is None or not awaiting_choice or (value is not None and not _valid_time(value)):
                return unknown
            if member is not None:
                if not _valid_member(member) or member not in pool:
                    return unknown
                reselected |= member in refused
            selected = member
            awaiting_choice = False
        elif tag == "refusal":
            # A warm bridge can start on an existing connection before its first selection.
            if awaiting_choice or not _valid_member(member) or (pool is not None and member != selected):
                return unknown
            if not _valid_time(value) or value <= now or (member in refused and not reselected):
                return unknown
            refused[member] = value
            selected = None
        else:
            return unknown
    if pool is None or awaiting_choice or restricted:
        return unknown
    if reselected:
        return Verdict("reselected_refused")
    if kind == "completed" and selected is not None and refused:
        return Verdict("handoff_completed")
    if kind != "quota" or selected is not None:
        return unknown
    deadlines = list(refused.values())
    possible_spare = False
    for index, (status, primary, secondary, constrained) in pool.items():
        if index in refused or status in ("paused", "deactivated"):
            continue
        if constrained:
            return unknown
        if status == "active" and primary in (0, None) and secondary in (0, None):
            possible_spare = True
            continue
        if status not in ("rate_limited", "quota_exceeded") or -1 in (primary, secondary):
            return unknown
        # Both blocking windows must open. Unknown usage cannot establish an opening.
        if primary is None or secondary is None:
            return unknown
        deadline = max(primary, secondary)
        if deadline <= now:
            return unknown
        deadlines.append(deadline)
    if possible_spare:
        return Verdict("possible_unused_capacity")
    if not deadlines:
        return unknown
    expected = min(deadlines)
    return Verdict("matched" if actual == expected else "wrong_deadline", expected, actual)


def observations(lines: Iterable[str]) -> Iterator[tuple[int, Verdict]]:
    for number, line in enumerate(lines, 1):
        if MARKER not in line:
            continue
        verdict = Verdict("inconclusive")
        try:
            if line.lstrip().startswith("{"):
                line = json.loads(line)["message"]
            if isinstance(line, str) and MARKER in line:
                record = json.loads(line.partition(MARKER)[2])
                if isinstance(record, dict):
                    verdict = replay(record)
        except (ValueError, TypeError, KeyError, RecursionError):
            pass
        yield number, verdict


def inspect_lines(lines: Iterable[str], *, follow: bool = False) -> dict:
    counts: Counter[str] = Counter()
    examples = []
    for number, verdict in observations(lines):
        if follow:
            print(json.dumps(dict(line=number, **verdict._asdict())), flush=True)
        counts[verdict.result] += 1
        if (
            verdict.result in ("wrong_deadline", "possible_unused_capacity", "reselected_refused")
            and len(examples) < 20
        ):
            examples.append(dict(line=number, **verdict._asdict()))
    return {"counts": dict(counts), "examples": examples}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--follow", action="store_true", help="also print each verdict as its turn arrives")
    result = inspect_lines(sys.stdin, follow=parser.parse_args().follow)
    print(json.dumps(result))
    counts = result["counts"]
    if counts.get("wrong_deadline") or counts.get("reselected_refused"):
        sys.exit(1)
    if not counts or counts.get("inconclusive") or counts.get("possible_unused_capacity"):
        sys.exit(2)
