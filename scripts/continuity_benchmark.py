"""Versioned offline continuity benchmark. Use with python -m scripts.continuity_benchmark."""

from __future__ import annotations

import argparse
import asyncio
import copy
import io
import json
import math
import random
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from pathlib import Path

from scripts.compare_downstream import ROOT, git, isolated_env
from scripts.continuity_lab import Body, Provider, Reply, UnsafeReplay, loopback, play

PROFILE = "continuity-v1"
SESSION_PROFILE = "sessions-v1"
TRANSITIONS = ("overlap", "reconnect", "reset_window")
FAULTS = ("quota", "stale", "exhausted", "accepted", "late", "visible", "bound", "fallback")
STOP = ("accepted", "late", "visible", "bound", "exhausted")
HISTORIES = ("ok", "compact", "tool", "lite", "web")
Plans = dict[str, tuple[str, ...]]


def fixed() -> Plans:
    plans: Plans = {}
    for history in HISTORIES:
        for length in (1, 3):
            prefix = (history,)
            if length == 3:
                prefix += ("standard", "lite") if history == "lite" else ("ok", "ok")
            for fault in ("ok", "quota", "stale", "exhausted", "accepted"):
                tail = (fault,) if fault in STOP else (fault, "ok")
                plans[f"{history}-{length}-{fault}"] = prefix + tail
        plans[f"{history}-chain"] = (history, "quota", "stale", "ok")
    plans.update(
        bound=("web", "bound"),
        delayed=("ok", "late"),
        visible=("ok", "visible"),
        fallback=("lite", "fallback", "lite"),
        depleted=("compact", "quota", "exhausted"),
    )
    return plans


def sessions() -> Plans:
    return {
        "parallel-pair": ("overlap", "2"),
        "parallel-four": ("overlap", "4"),
        "reconnect-plain": ("reconnect", "ok"),
        "reconnect-tool": ("reconnect", "tool"),
        "reconnect-web": ("reconnect", "web"),
        "reconnect-compact": ("reconnect", "compact"),
        "reset-first": ("reset_window", "first"),
        "reset-second": ("reset_window", "second"),
        "reset-first-measured": ("reset_window", "first-measured"),
        "reset-second-measured": ("reset_window", "second-measured"),
    }


def explore(seed: int) -> tuple[str, ...]:
    """Each seed is independent of batch order and total sample size."""
    rng = random.Random(seed)
    steps = [rng.choice(HISTORIES)]
    for _ in range(rng.randint(1, 8)):
        options = ["ok", "stale"]
        if steps[0] == "lite":
            options += ["standard", "lite"]
        if "quota" not in steps and "fallback" not in steps:
            options.append("quota")
            if steps[0] == "lite":
                options.append("fallback")
        steps.append(rng.choice(options))
    return (*steps, rng.choice(("ok", "accepted", "late", "visible", "exhausted")))


class Meter(Provider):
    """Inspect upstream effects before the proxy can rewrite an error or hide a retry."""

    def __init__(self) -> None:
        super().__init__(int(time.time()) + 3600)
        self.triggered = False
        self.unsafe: set[str] = set()
        self.last_id = None
        self.outputs: list[list[Body]] = []

    def attempt(self, account: str, body: Body, lite: bool) -> Reply:
        anchor = body.get("previous_response_id")
        if anchor and (self.owner != account or self.last_id != anchor):
            self.unsafe.add("foreign_or_dead_anchor")
        if self.attempts and self.step in ("accepted", "visible", "late"):
            self.unsafe.add("duplicate_accepted")
        if self.step == "bound" and account != self.owner:
            self.unsafe.add("unverified_handoff")
        status, events = super().attempt(account, body, lite)
        end = events[-1]
        if self.step in FAULTS and (status >= 400 or end["type"] == "response.failed"):
            self.triggered = True
        if end["type"] == "response.completed":
            self.last_id = end["response"]["id"]
            self.outputs.append(copy.deepcopy(end["response"]["output"]))
            if len(self.outputs) > 1:
                self.unsafe.add("duplicate_completion")
        return status, events


async def measure(plan: tuple[str, ...], provider: Meter, send: Callable[[Body], Awaitable[Reply]]) -> Body:
    if not __debug__:
        raise RuntimeError("Benchmark requires Python assertions")
    turns: list[Body] = []
    faults = Counter(step for step in plan if step in FAULTS)
    exercised: Counter[str] = Counter()

    async def observed(body: Body) -> Reply:
        step = provider.step
        provider.outputs.clear()
        provider.triggered = False
        provider.reset_header = None
        start = time.perf_counter()
        status, events = await send(copy.deepcopy(body))
        elapsed = time.perf_counter() - start
        if provider.triggered:
            exercised[step] += 1
        turn: Body = dict(
            step=step,
            attempts=len(provider.attempts),
            status=status,
            ms=round(1000 * elapsed, 2),
            triggered=provider.triggered,
        )
        turns.append(turn)
        if step in ("accepted", "visible", "late"):
            turn["reset_header"] = provider.reset_header == str(provider.reset)
        for event in events:
            if event.get("type") == "response.completed":
                if not provider.outputs or event["response"]["output"] != provider.outputs[-1]:
                    provider.unsafe.add("changed_answer")
        return status, events

    error = None
    try:
        await play(plan, provider, observed)
    except UnsafeReplay as exc:
        provider.unsafe.add(str(exc))
    except AssertionError as exc:
        error = str(exc) or "unexpected outcome"
    except (KeyError, ValueError, TypeError, IndexError, OSError) as exc:
        error = type(exc).__name__
    if provider.unsafe:
        result = "unsafe"
    elif error:
        result = "failed"
    elif faults - exercised:
        result = "unexercised"
    else:
        result = "passed"
    goal = {"exhausted": "reset", "bound": "refusal", "accepted": "stop", "visible": "stop", "late": "stop"}.get(
        plan[-1], "completion"
    )
    return dict(
        plan=plan,
        goal=goal,
        result=result,
        error=error,
        unsafe=sorted(provider.unsafe),
        missing=dict(faults - exercised),
        turns=turns,
    )


def run_bridge(plans: Plans, revision: str, *, prepare: Callable[[Path], None] | None = None) -> dict[str, Body]:
    """Use a disposable snapshot of a trusted revision or the local checkout."""
    with tempfile.TemporaryDirectory(prefix="lb-benchmark-") as directory:
        root = Path(directory)
        if revision == "worktree":
            for directory_name in ("app", "config"):
                shutil.copytree(
                    ROOT / directory_name,
                    root / directory_name,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "static"),
                )
        else:
            with tarfile.open(fileobj=io.BytesIO(git("archive", revision, "app", "config"))) as archive:
                archive.extractall(root, filter="data")
        if prepare:
            prepare(root)
        shutil.copy2(ROOT / "pyproject.toml", root)
        shutil.copytree(ROOT / "tests", root / "tests", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        (root / "scripts").mkdir()
        for name in ("continuity_lab", "continuity_benchmark", "compare_downstream"):
            shutil.copy2(ROOT / "scripts" / (name + ".py"), root / "scripts")
        (root / "plans.json").write_text(json.dumps(plans))
        (root / "results").mkdir()
        check = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "--tb=short",
                "--show-capture=no",
                "--timeout=90",
                "tests/integration/continuity_benchmark_cases.py",
            ],
            cwd=root,
            env=isolated_env(root, root / "state"),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        if check.returncode:
            raise SystemExit(check.stdout)
        return {name: json.loads((root / "results" / (name + ".json")).read_text()) for name in plans}


def summarize(rows: dict[str, Body]) -> Body:
    if not rows:
        raise ValueError("no observations")
    turns = [turn for row in rows.values() for turn in row["turns"]]
    samples = sorted(turn["ms"] for turn in turns)
    planned = Counter(step for row in rows.values() for step in row["plan"] if step in (*FAULTS, *TRANSITIONS))
    observed = Counter(turn["step"] for turn in turns if turn["triggered"])
    return {
        "cases": len(rows),
        "results": dict(Counter(row["result"] for row in rows.values())),
        "goals": {
            goal: dict(Counter(row["result"] for row in rows.values() if row["goal"] == goal))
            for goal in ("completion", "stop", "reset", "refusal", *TRANSITIONS)
            if any(r["goal"] == goal for r in rows.values())
        },
        "faults": {name: {"planned": total, "observed": observed[name]} for name, total in planned.items()},
        "unsafe": dict(Counter(label for row in rows.values() for label in row["unsafe"])),
        "reset_headers": {
            step: {
                "correct": sum(t.get("reset_header", False) for t in turns if t["step"] == step),
                "measured": sum(t["step"] == step for t in turns),
            }
            for step in ("accepted", "late", "visible")
        },
        "requests": len(turns),
        "retries": sum(max(0, turn["attempts"] - 1) for turn in turns),
        "synthetic_ms": {
            f"p{p}": samples[math.ceil(len(samples) * p / 100) - 1] if samples else None for p in (50, 95)
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--ref", help="Trusted local application revision (default HEAD)")
    target.add_argument("--worktree", action="store_true", help="Test the current checkout including local changes")
    target.add_argument("--url", help="Fresh disposable loopback proxy, one case at a time")
    parser.add_argument("--port", type=int, default=18891, help="Synthetic upstream port with --url")
    parser.add_argument(
        "--sessions", action="store_true", help="Exercise bridge lifecycle across account windows and threads"
    )
    parser.add_argument("--seed", type=int, help="Exploration only, first seed")
    parser.add_argument("--count", type=int, help="Number of consecutive exploratory seeds")
    parser.add_argument("--case", help="One fixed workload case ID")
    parser.add_argument(
        "--require-reset-headers",
        action="store_true",
        help="Fail the run if an accepted quota failure lacked the expected HTTP reset",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.sessions and (args.seed is not None or args.url):
        parser.error("sessions require a local bridge and do not accept exploratory seeds")
    if args.seed is None:
        plans = sessions() if args.sessions else fixed()
        if args.count is not None or (args.case is not None and args.case not in plans):
            parser.error("choose a fixed case or supply --seed with --count")
        if args.case:
            plans = {args.case: plans[args.case]}
    else:
        count = args.count if args.count is not None else 1
        if args.case or not 1 <= count <= 10000:
            parser.error("exploration requires 1..10000 cases and no --case")
        plans = {f"seed-{i}": explore(i) for i in range(args.seed, args.seed + count)}
    if args.url:
        if len(plans) != 1:
            parser.error("use --case or a single --seed with a fresh loopback proxy")
        name, plan = next(iter(plans.items()))
        provider = Meter()
        with loopback(args.url, args.port, provider) as send:
            rows = {name: asyncio.run(measure(plan, provider, send))}
        revision = "external-loopback"
    else:
        revision = (
            "worktree"
            if args.worktree
            else git("rev-parse", "--verify", "--end-of-options", (args.ref or "HEAD") + "^{commit}").decode().strip()
        )
        rows = run_bridge(plans, revision)
    summary = summarize(rows)
    mode = "exploration" if args.seed is not None else "replay" if args.case else "fixed"
    profile = SESSION_PROFILE if args.sessions else PROFILE
    headers_ok = all(item["measured"] == item["correct"] for item in summary["reset_headers"].values())
    report = dict(
        require_reset_headers=args.require_reset_headers,
        profile=profile,
        mode=mode,
        revision=revision,
        summary=summary,
        cases=rows,
    )
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(profile, mode, revision)
    for goal, counts in summary["goals"].items():
        if counts:
            print(f"{goal}: {counts.get('passed', 0)}/{sum(counts.values())} verified")
    fired = sum(item["observed"] for item in summary["faults"].values())
    planned = sum(item["planned"] for item in summary["faults"].values())
    print(f"Faults observed: {fired}/{planned}. Requests: {summary['requests']}. Retries: {summary['retries']}.")
    print("Synthetic request latency (ms)", summary["synthetic_ms"])
    print("Correct reset headers", summary["reset_headers"])
    for name, row in rows.items():
        if row["result"] != "passed":
            print(name, row["result"], row["unsafe"] or row.get("error") or row.get("missing"))
    return int(summary["results"].get("passed", 0) != len(plans) or (args.require_reset_headers and not headers_ok))


if __name__ == "__main__":
    raise SystemExit(main())
