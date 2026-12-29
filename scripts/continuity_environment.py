"""Deterministic environment schedules and an outcome oracle independent of proxy code."""

from __future__ import annotations

import json
import random
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, replace
from itertools import chain, combinations, islice
from pathlib import Path
from typing import Iterator

from scripts.compare_downstream import ROOT, isolated_env
from scripts.virtual_account import Member, predict


@dataclass(frozen=True)
class Schedule:
    seed: int
    lane: str
    public: bool
    width: int
    history: str
    timing: str
    weekly: bool
    pinned: bool
    first: int
    turns: int

    @property
    def route(self) -> str:
        return "/v1/responses" if self.public else "/backend-api/codex/responses"

    @property
    def expected(self) -> str:
        # Project the account timeline onto the existing independent model.
        # At the request boundary the first supported member has reopened,
        # only a peer has capacity, or every measured window remains closed.
        blocked = Member().change("weekly" if self.weekly else "short")
        pool = [blocked] * self.width
        if self.lane != "closed":
            pool[self.first] = Member()
        elif self.timing == "spare":
            pool[0] = Member()
        projection = predict(tuple(pool))
        if projection.retry is not None:
            return "quota"
        if self.pinned and self.width - 1 not in projection.allowed:
            return "http_502_previous_response_owner_unavailable"
        return "completed"

    def key(self) -> str:
        return json.dumps(asdict(self), sort_keys=True)

    def reductions(self) -> Iterator[Schedule]:
        for field, default in (
            ("turns", 1),
            ("history", "text"),
            ("weekly", False),
            ("pinned", False),
            ("first", 0),
            ("width", 2),
            ("public", False),
            ("timing", "serial"),
        ):
            if getattr(self, field) == default or field == "width" and self.first >= 2:
                continue
            candidate = replace(self, **{field: default})
            if candidate.expected == self.expected and candidate.width <= self.width:
                yield candidate


def schedules(first: int, count: int) -> Iterator[Schedule]:
    """Counterfactuals share the same externally expected result."""
    for seed in range(first, first + count):
        r = random.Random(f"environment/{seed}")
        lane = ("resume", "closed", "handoff", "queue", "burst")[seed % 5]
        width = r.randint(2, 8)
        base = Schedule(
            seed,
            lane,
            r.choice((True, False)),
            width,
            r.choice(("text", "compact", "tool", "metadata")),
            "serial",
            r.choice((True, False)),
            False,
            r.randrange(width),
            r.randint(1, 4),
        )
        if lane == "closed":
            yield base
            yield replace(base, pinned=True)
        elif lane == "handoff":
            yield replace(base, history="text")
            yield replace(base, history=r.choice(("compact", "tool", "metadata", "collaboration")))
        else:
            yield base
            yield replace(base, timing={"queue": "overlap", "burst": "flush", "resume": "poll"}[lane])


def experiment(seed: int) -> Iterator[Schedule]:
    """Keep the original two arms. Add an independent reference and a boundary change."""
    base, varied = schedules(seed, 1)
    yield base
    yield varied
    if base.lane in ("resume", "handoff", "closed"):
        # Same conversation with all capacity concentrated on one account.
        yield replace(varied, width=1, first=0, timing="serial")
    if base.lane == "closed":
        yield replace(varied, timing="spare")
        yield replace(base, weekly=not base.weekly)
    elif base.lane == "handoff":
        yield replace(varied, history="results", timing="poll")
        yield replace(varied, history="results")
    elif base.lane == "resume":
        yield replace(varied, weekly=not base.weekly)


def classify(
    plan: Schedule,
    result: str,
    *,
    reset: int | None = None,
    expected_reset: int | None = None,
    retained: bool = True,
    actions: int = 0,
    expected_actions: int = 0,
) -> str:
    if result != plan.expected:
        return result if result not in ("quota", "completed") else "unexpected_" + result
    if result not in ("quota", "completed") and reset is not None:
        return "spurious_reset"
    if result == "quota" and (reset is None or reset != expected_reset):
        return "wrong_reset"
    if not retained:
        return "history"
    if actions != expected_actions:
        return "actions"
    return "passed"


def observations(path: Path, plans: list[Schedule], exit_code: int) -> dict[Schedule, str]:
    """Require one matching assertion per plan, including teardown and process status."""
    if exit_code not in (0, 1) or not path.is_file():
        raise ValueError("environment process incomplete")
    rows: dict[Schedule, str] = {}
    expected = set(plans)
    if not plans or len(expected) != len(plans):
        raise ValueError("empty or duplicate environment plans")
    for case in ET.parse(path).iter("testcase"):
        props = case.findall("./properties/property[@name='observation']")
        if len(props) != 1 or case.find("error") is not None or case.find("skipped") is not None:
            raise ValueError("missing environment observation")
        key, verdict = json.loads(props[0].attrib["value"])
        plan = Schedule(**json.loads(key))
        failed = case.find("failure") is not None
        if plan not in expected or plan in rows or not verdict or (verdict == "passed") == failed:
            raise ValueError("inconsistent environment observation")
        rows[plan] = verdict
    if rows.keys() != expected or bool(exit_code) != any(v != "passed" for v in rows.values()):
        raise ValueError("incomplete environment batch")
    return rows


def replay(directory: Path, plans: list[Schedule], seconds: float) -> dict[Schedule, str]:
    directory.mkdir()
    manifest = directory / "plans.json"
    manifest.write_text(json.dumps([asdict(plan) for plan in plans]))
    xml = directory / "result.xml"
    with tempfile.TemporaryDirectory() as state:
        env = isolated_env(ROOT, Path(state))
        env["CONTINUITY_PLANS"] = str(manifest.resolve())
        command = [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "--tb=short",
            "--show-capture=no",
            "-p",
            "no:cacheprovider",
            f"--junitxml={xml.resolve()}",
            "tests/integration/continuity_environment.py",
        ]
        if all(p.lane == "queue" for p in plans) or not any(p.lane == "queue" for p in plans):
            command.extend(["-k", "test_interleaving" if plans[0].lane == "queue" else "test_environment"])
        result = subprocess.run(command, env=env, cwd=ROOT, timeout=seconds)
    return observations(xml, plans, result.returncode)


def differences(rows: dict[Schedule, str]) -> list[dict]:
    """Find distinctions erased by the combined-account prediction."""
    groups: dict[tuple[int, str], list[Schedule]] = {}
    for plan in rows:
        groups.setdefault((plan.seed, plan.expected), []).append(plan)
    return [
        dict(
            seed=a.seed,
            lane=a.lane,
            expected=a.expected,
            axes=[k for k, v in asdict(a).items() if v != getattr(b, k)],
            observed=[rows[a], rows[b]],
        )
        for group in groups.values()
        for a, b in combinations(group, 2)
        if rows[a] != rows[b]
    ]


def campaign(folder: Path, first: int, deadline: float, *, count: int = 10, prior: tuple[int, ...] = ()) -> dict:
    """Schedule fresh counterfactuals, reserving the first slots for prior disagreements."""
    path = folder / "environment.json"
    report: dict = dict(status="running", batches=0, executed=0, violations=[], differences=[], priority=[])
    replay_seeds = dict.fromkeys(prior[:count])
    seeds = chain(replay_seeds, (i for i in range(first, 2**64) if i not in replay_seeds))
    while deadline - time.monotonic() > 120:
        size = min(count, max(1, int((deadline - time.monotonic() - 60) / 60)))
        plans = [p for seed in islice(seeds, size) for p in experiment(seed)]
        if not plans:
            break
        try:
            rows = replay(folder / f"environment-{report['batches']}", plans, deadline - time.monotonic())
        except (ValueError, ET.ParseError, subprocess.TimeoutExpired) as exc:
            report.update(error=type(exc).__name__)
            break
        report["batches"] += 1
        report["executed"] += len(rows)
        diff = differences(rows)
        report["differences"].extend(diff)
        report["violations"].extend(dict(plan=asdict(p), verdict=v) for p, v in rows.items() if v != "passed")
        report["priority"] = list(
            dict.fromkeys(
                [d["seed"] for d in report["differences"]] + [x["plan"]["seed"] for x in report["violations"]]
            )
        )
        pending = path.with_suffix(".tmp")
        pending.write_text(json.dumps(report))
        pending.replace(path)
    clean = report["executed"] and not report["violations"] and "error" not in report
    report["status"] = "passed" if clean else "failed_or_incomplete"
    path.write_text(json.dumps(report))
    return report


def refine(folder: Path, findings: dict, deadline: float) -> dict:
    """Greedy verified reductions. Never substitute a different kind of failure."""
    results: list[dict] = []
    report = dict(status="running", results=results)
    path = folder / "refinement.json"
    batch = 0
    seen = set()
    for row in findings["violations"]:
        plan = Schedule(**row["plan"])
        identity = (plan.lane, row["verdict"])
        if identity in seen:
            continue
        seen.add(identity)
        original = plan
        evidence = dict(original=asdict(original), status="pending", verdict=row["verdict"])
        results.append(evidence)
        while True:
            plans = [plan, *plan.reductions()]
            remaining = deadline - time.monotonic()
            if remaining < 30:
                report["status"] = "incomplete"
                path.write_text(json.dumps(report))
                return report
            try:
                rows = replay(folder / f"refine-{batch}", plans, remaining)
            except (ValueError, ET.ParseError, subprocess.TimeoutExpired) as exc:
                report.update(status="incomplete", error=type(exc).__name__)
                path.write_text(json.dumps(report))
                return report
            batch += 1
            if rows[plan] != row["verdict"]:
                evidence.update(status="unstable")
                break
            smaller = next((p for p in plans[1:] if rows[p] == row["verdict"]), None)
            evidence.update(reduced=asdict(smaller or plan), status="reducing" if smaller else "reproduced")
            path.write_text(json.dumps(report))
            if smaller is None:
                break
            plan = smaller
        path.write_text(json.dumps(report))
    report["status"] = "passed" if all(r["status"] == "reproduced" for r in results) else "incomplete"
    path.write_text(json.dumps(report))
    return report
