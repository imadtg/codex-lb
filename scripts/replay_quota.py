"""Check anonymous quota decisions offline. Reads text or JSON logs from stdin."""

import argparse
import json
import sys
from collections import Counter
from collections.abc import Iterable, Iterator
from typing import NamedTuple

MARKER = "continuity_quota version=3 "
LEGACY = "continuity_quota version=2 "
EXCLUSIONS = ("request", "quarantine", "capacity_filter", "account_limit")
CONSTRAINTS = ("none", "credential", "scoped_usage", "account_limit", "policy", "cooldown", "health")
FAILURES = (
    "previous_response_owner_unavailable",
    "no_accounts",
    "bridge_continuity_persistence_failed",
    "upstream_unavailable",
    "upstream_operation_status_unknown",
    "payload_too_large",
    "stream_incomplete",
    "audio_too_large",
    "account_stream_cap",
    "continuity_owner_policy_conflict",
    "invalid_request_error",
    "server_is_overloaded",
    "previous_response_not_found",
    "unclassified",
)


class Verdict(NamedTuple):
    result: str
    expected: int | None = None
    actual: int | None = None


def _valid_member(value: object) -> bool:
    return type(value) is int and 0 <= value < 128


def _valid_time(value: object) -> bool:
    return type(value) is int and 0 < value < 2**40


def replay(record: dict, *, notes: set[str] | None = None) -> Verdict:
    """Independently evaluate the last candidate pool plus earlier distinct refusals."""
    if notes is None:
        notes = set()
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
    excluded: set[int] = set()
    incomplete_chain = False
    proof = False
    for event in events:
        if not isinstance(event, list) or len(event) != 3:
            return unknown
        tag, member, value = event
        if tag == "exclude":
            if not _valid_member(member) or value not in EXCLUSIONS:
                return unknown
            notes.add("excluded/" + value)
            if value == "request" and member in refused:
                notes.add("prior_subscription_refusal")
            elif value == "request" and member == selected:
                notes.add("previously_selected")
            excluded.add(member)
        elif tag in ("pool", "proof"):
            proof = tag == "proof"
            if proof and (member is not False or pool is None or not value or selected is not None):
                return unknown
            if type(member) is not bool or not isinstance(value, list) or len(value) > 128:
                return unknown
            if selected is not None:
                notes.add("selection_replaced")
                incomplete_chain = True
                selected = None
            previous = set(pool or ()) - refused.keys()
            restricted = False if proof else restricted or member
            if member:
                notes.add("owner_or_policy_restricted")
            if not value:
                notes.add("empty_pool")
            rows += len(value)
            if rows > 128:
                return unknown
            # A replacement snapshot supersedes earlier health observations.
            pool = {}
            for row in value:
                if not isinstance(row, list) or len(row) != 5:
                    return unknown
                index, status, primary, secondary, constrained = row
                if (
                    not _valid_member(index)
                    or index in pool
                    or (type(constrained) is not bool and constrained not in CONSTRAINTS)
                ):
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
                if constrained is True:
                    notes.add("constraint/legacy")
                elif constrained and constrained != "none":
                    notes.add("constraint/" + constrained)
                pool[index] = (status, primary, secondary, constrained)
            if not previous.issubset(pool):
                notes.add("candidate_set_changed")
                incomplete_chain = True
            if proof:
                notes.add("authorized_pool")
            else:
                awaiting_choice = True
        elif tag == "choice":
            if pool is None and member is None and (value is None or _valid_time(value)):
                notes.add("early_rejection")
                incomplete_chain = True
                continue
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
    if reselected:
        return Verdict("reselected_refused")
    if kind == "other":
        failure = record.get("failure")
        notes.add("error/" + (failure if failure in FAILURES else "unclassified"))
        return Verdict("non_quota")
    if kind == "completed":
        if selected is not None and refused and not awaiting_choice and not restricted and not incomplete_chain:
            return Verdict("handoff_completed")
        return Verdict("completed")
    if pool is None or awaiting_choice or restricted:
        notes.add("restricted_or_missing_pool")
        return unknown
    if incomplete_chain:
        return unknown
    if excluded - refused.keys() - (pool.keys() if proof else set()):
        notes.add("unverified_exclusion")
        return unknown
    if selected is not None:
        notes.add("unobserved_refusal")
        return unknown
    deadlines = list(refused.values())
    possible_spare = False
    for index, (status, primary, secondary, constrained) in pool.items():
        if index in refused or status in ("paused", "deactivated"):
            continue
        if constrained == "credential":
            continue
        if constrained not in (False, "none") and not (
            constrained in ("health", "cooldown") and status in ("rate_limited", "quota_exceeded")
        ):
            notes.add("unverified_constraint")
            return unknown
        if status == "active" and primary in (0, None) and secondary in (0, None):
            if proof:
                return unknown
            possible_spare = True
            continue
        if status == "reauth_required":
            notes.add("unverified_reauth")
            return unknown
        if status not in ("rate_limited", "quota_exceeded") or -1 in (primary, secondary):
            notes.add("unverified_window")
            return unknown
        # Both blocking windows must open. Unknown usage cannot establish an opening.
        if primary is None or secondary is None:
            notes.add("unmeasured_window")
            return unknown
        deadline = max(primary, secondary)
        if deadline <= now:
            notes.add("stale_deadline")
            return unknown
        deadlines.append(deadline)
    if possible_spare:
        return Verdict("possible_unused_capacity")
    if not deadlines:
        return unknown
    expected = min(deadlines)
    return Verdict("matched" if actual == expected else "wrong_deadline", expected, actual)


def _observations(lines: Iterable[str]) -> Iterator[tuple[int, Verdict, set[str]]]:
    for number, line in enumerate(lines, 1):
        if MARKER not in line and LEGACY not in line:
            continue
        notes: set[str] = set()
        verdict = Verdict("inconclusive")
        try:
            if line.lstrip().startswith("{"):
                line = json.loads(line)["message"]
            if isinstance(line, str):
                marker = MARKER if MARKER in line else LEGACY
                record = json.loads(line.partition(marker)[2])
                if isinstance(record, dict):
                    verdict = replay(record, notes=notes)
        except (ValueError, TypeError, KeyError, RecursionError):
            pass
        yield number, verdict, notes


def observations(lines: Iterable[str]) -> Iterator[tuple[int, Verdict]]:
    for number, verdict, _ in _observations(lines):
        yield number, verdict


def inspect_lines(lines: Iterable[str], *, follow: bool = False) -> dict:
    counts: Counter[str] = Counter()
    examples = []
    diagnostics: Counter[str] = Counter()
    for number, verdict, notes in _observations(lines):
        diagnostics.update(notes)
        if follow:
            item = dict(line=number, **verdict._asdict())
            if notes:
                item["diagnostics"] = sorted(notes)
            print(json.dumps(item), flush=True)
        counts[verdict.result] += 1
        if (
            verdict.result in ("wrong_deadline", "possible_unused_capacity", "reselected_refused")
            and len(examples) < 20
        ):
            examples.append(dict(line=number, **verdict._asdict()))
    report = {"counts": dict(counts), "examples": examples}
    if diagnostics:
        report["diagnostics"] = dict(sorted(diagnostics.items()))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--follow", action="store_true", help="also print each verdict as its turn arrives")
    result = inspect_lines(sys.stdin, follow=parser.parse_args().follow)
    print(json.dumps(result))
    counts = result["counts"]
    if counts.get("wrong_deadline") or counts.get("reselected_refused"):
        sys.exit(1)
    if (
        not (counts.get("matched") or counts.get("handoff_completed"))
        or counts.get("inconclusive")
        or counts.get("possible_unused_capacity")
    ):
        sys.exit(2)
