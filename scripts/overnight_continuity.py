"""Spend a local time budget comparing varied conversations against packaged clients."""

from __future__ import annotations

import argparse
import json
import os
import random
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import combinations, islice, takewhile
from pathlib import Path

from scripts import continuity_environment as environment
from scripts.audit_stress import score
from scripts.compare_downstream import ROOT, isolated_env
from scripts.verify_continuity import client_version, ordered_cases, reuse_plan, stock
from scripts.virtual_lifecycle import Journey, generated


def features(plan: Journey) -> tuple:
    return (
        len(plan.delays),
        plan.scheduled,
        plan.delays.index(min(plan.delays)),
        plan.followup,
        plan.drop,
        plan.restart,
        plan.tool,
        plan.warmups,
        plan.latency,
        plan.refresh_during_quota,
    )


@dataclass(frozen=True)
class Choice:
    seed: int
    pairs: tuple[int, int]
    triples: tuple[int, int]
    fours: tuple[int, int]
    source: str
    predicted_seconds: int


# Median pair durations from the previous real-clock campaign. These rank
# marginal gains only. The admission budget still uses hard timeouts.
COST = {(False, ""): 51, (False, "before"): 70, (True, ""): 155, (True, "before"): 169, (True, "waiting"): 162}
SLOTS = (
    "coverage",
    "disagreement",
    "blind",
    "history",
    "coverage",
    "coverage",
    "disagreement",
    "coverage",
    "history",
    "coverage",
    "blind",
    "coverage",
    "disagreement",
    "coverage",
    "coverage",
    "history",
    "coverage",
    "disagreement",
    "coverage",
    "blind",
)


def diverse(first: int, count: int, priority: list[int], *, budgeted: bool = False, previous: tuple[int, ...] = ()):
    """Choose under a deterministic budget. Blind seeds never participate in ranking."""
    rng = random.Random(f"blind/{first}")
    priorities = dict.fromkeys(priority)
    archive = dict.fromkeys(seed for seed in previous if seed not in priorities)
    indexes = ({}, {}, {})

    def mask(shape):
        masks = []
        for n, index in enumerate(indexes, 2):
            bits = 0
            for key in combinations(enumerate(shape), n):
                bits |= 1 << index.setdefault(key, len(index))
            masks.append(bits)
        return tuple(masks)

    seen = set()
    candidates = {}
    costs = {}
    for seed in [*priorities, *archive, *range(first, first + count)]:
        plan = generated(seed)
        shape = features(plan)
        if shape in seen and seed not in priorities and seed not in archive:
            continue
        seen.add(shape)
        candidates[seed] = mask(shape)
        costs[seed] = COST[plan.scheduled, plan.restart]
    remaining = [(1 << len(index)) - 1 for index in indexes]

    def gain(seed):
        p, t, f = candidates[seed]
        return (
            (p & remaining[0]).bit_count(),
            (t & remaining[1]).bit_count(),
            (f & remaining[2]).bit_count() / costs[seed],
        )

    pool = dict.fromkeys(k for k in candidates if k not in priorities and k not in archive)
    blind = set()
    i = 0
    while pool or priorities or archive:
        source = SLOTS[i % len(SLOTS)] if budgeted else ("disagreement" if priorities else "coverage")
        i += 1
        if source == "blind":
            seed = rng.getrandbits(63)
            while seed in candidates or seed in blind or first <= seed < first + count:
                seed = rng.getrandbits(63)
            blind.add(seed)
            plan = generated(seed)
            yield Choice(
                seed,
                *((len(idx) - bits.bit_count(), len(idx)) for idx, bits in zip(indexes, remaining, strict=True)),
                source,
                COST[plan.scheduled, plan.restart],
            )
            continue
        if source == "disagreement" and priorities:
            seed = next(iter(priorities))
        elif source == "history" and archive:
            seed = next(iter(archive))
        elif pool:
            source = "coverage" if source == "coverage" else source + "-fallback"
            seed = max(pool, key=gain) if any(remaining) else next(iter(pool))
        else:
            source = "disagreement" if priorities else "history"
            seed = next(iter(priorities or archive))
        priorities.pop(seed, None)
        archive.pop(seed, None)
        pool.pop(seed, None)
        for n, bits in enumerate(candidates[seed]):
            remaining[n] &= ~bits
        yield Choice(
            seed,
            *((len(idx) - bits.bit_count(), len(idx)) for idx, bits in zip(indexes, remaining, strict=True)),
            source,
            costs[seed],
        )


def historical(path: Path | None, first: int, count: int) -> tuple[list[int], tuple[int, ...]]:
    """Use only prior anonymous schedule IDs or draw by observed pool width."""
    rng = random.Random(f"history/{first}")
    if path:
        rows = json.loads(path.read_text())["clients"]
        if any(type(row["seed"]) is not int or row["seed"] < 0 for row in rows):
            raise ValueError("invalid history seed")
        failed = [r["seed"] for r in rows if r.get("status") != "passed"]
        past = [r["seed"] for r in rows if r.get("status") == "passed"]
        rng.shuffle(past)
        return failed, tuple(past)
    profile = json.loads((ROOT / "docs/evidence/continuity-shapes-2026-12-21.json").read_text())
    weights = {int(k): v for k, v in profile["pools"].items() if 2 <= int(k) <= 4}
    pools = {k: [] for k in weights}
    for seed in range(first, first + count):
        pools.get(len(generated(seed).delays), []).append(seed)
    past = []
    for width in rng.choices(list(weights), weights=list(weights.values()), k=80):
        if pools[width]:
            past.append(pools[width].pop())
    return [], tuple(past)


def write(path: Path, data: dict) -> None:
    pending = path.with_suffix(".tmp")
    pending.write_text(json.dumps(data, indent=2) + "\n")
    pending.replace(path)


def offline(module: str, *args: str, **extra: str) -> int:
    with tempfile.TemporaryDirectory(prefix="offline-") as tmp:
        env = isolated_env(ROOT, Path(tmp))
        return subprocess.run([sys.executable, "-m", module, *args], env={**env, **extra}, cwd=ROOT).returncode


def routes(folder: Path) -> dict:
    shapes = folder / "shapes.json"
    expected = 2 * len(json.loads(shapes.read_text()))
    boundary_test = "test_generated_silent_startup_boundaries"
    xml = folder / "routes.xml"
    code = offline(
        "pytest",
        "-q",
        "--tb=short",
        "--show-capture=no",
        f"--junitxml={xml}",
        "tests/integration/test_logical_account.py",
        f"tests/unit/test_responses_streaming_timeout_hardening.py::{boundary_test}",
        EQUIVALENCE_ROUTE_SHAPES=str(shapes),
    )
    cases = list(ET.parse(xml).iter("testcase")) if xml.exists() else []
    passed = {c.attrib["name"] for c in cases if not len(c)}
    boundaries = boundary_test in passed
    passed.discard(boundary_test)
    ok = not code and boundaries and expected and len(passed) == expected and len(cases) == expected + 1
    return dict(
        status="passed" if ok else "failed_or_incomplete",
        expected=expected,
        passed=len(passed),
        silent_startup_boundaries=boundaries,
    )


def paired_batch(
    folder: Path,
    seeds: list[int],
    *,
    faketime: Path | None = None,
    reuse: bool = False,
    driver: str = "packaged",
    offset: int | None = None,
) -> list[dict]:
    """Collect once. Run each control and its pool in adjacent, independent fixtures."""
    if not seeds or len(set(seeds)) != len(seeds):
        raise ValueError("expected distinct seeds")
    cases = {seed: [f"stock-control-{seed}", f"stock-generated-{seed}"] for seed in seeds}
    with tempfile.TemporaryDirectory(dir=folder) as directory:
        path = Path(directory) / "batch.json"
        ordered = (
            ordered_cases(seeds, offset) if offset is not None else [name for pair in cases.values() for name in pair]
        )
        options: dict = {}
        if reuse or driver != "packaged":
            options.update(reuse=reuse, driver=driver)
        checks = stock(required=ordered, report=path, faketime=faketime, **options)
        reports = json.loads(path.read_text()) if path.exists() else {}
    results = []
    for seed, names in cases.items():
        evidence = {name: reports[name] for name in names if name in reports}
        write(folder / f"pair-{seed}.json", evidence)
        errors = {
            name: status
            for name, status in checks.items()
            if status != "passed" and (name.split(":")[-1] in names or name.startswith("LAB_") or name == "runner")
        }
        for name in names:
            for key in (name, "client:" + name, "paired:" + name):
                if key not in checks:
                    errors[key] = "missing"
        if reuse:
            expected = reuse_plan(ordered, seeds)
            for name in names:
                if evidence.get(name, {}).get("reuse") != expected[name]:
                    errors[name + "/reuse"] = "inconclusive"
        if faketime is not None:
            for name in names:
                meta = evidence.get(name, {}).get("acceleration", {})
                if (not reuse and meta.get("restored") is not (name != ordered[0])) or "skipped_seconds" not in meta:
                    errors[name + "/acceleration"] = "inconclusive"
        comparison = evidence.get(names[1], {}).get("comparison", "inconclusive")
        ok = (
            comparison == "equivalent"
            and not errors
            and all(evidence.get(name, {}).get("status") == "passed" for name in names)
        )
        if not ok and comparison == "equivalent":
            comparison = "inconclusive"
        results.append(
            dict(
                seed=seed,
                status="passed" if ok else "failed_or_incomplete",
                comparison=comparison,
                disagreements={name: row["disagreement"] for name, row in evidence.items() if row.get("disagreement")},
                errors=errors,
            )
        )
    return results


def challenge(folder: Path, first: int, selected: list[int]) -> dict:
    plan = folder / "sampling.json"
    write(plan, dict(first=first, selected=selected))
    path = folder / "challenge.json"
    code = offline("scripts.challenge_equivalence", "--compare-sampling", str(plan), "--report", str(path))
    if code or not path.exists():
        return dict(status="failed_or_incomplete")
    data = json.loads(path.read_text())
    detected = []
    for label in ("consecutive", "diverse"):
        rows = data[label]["rows"]
        if len({row[0] for row in rows}) != data["population"]:
            return dict(status="failed_or_incomplete")
        detected.append({row[0] for row in rows if row[1] == "detected"})
    consecutive, diverse_hits = detected
    return dict(
        status="passed" if consecutive and diverse_hits else "failed_or_incomplete",
        population=data["population"],
        budget=len(selected),
        both=len(consecutive & diverse_hits),
        consecutive_only=len(consecutive - diverse_hits),
        diverse_only=len(diverse_hits - consecutive),
        neither=data["population"] - len(consecutive | diverse_hits),
    )


def branch_trial(folder: Path, first: int, count: int) -> dict:
    """Freeze before sampling. A survivor measures checker sensitivity, not a production error."""
    args = ["--worlds", "512", "--first-world", str(first), "--branches"]
    with tempfile.TemporaryDirectory(prefix="inventory-") as tmp:
        result = subprocess.run(
            [sys.executable, "-m", "scripts.challenge_equivalence", *args],
            env=isolated_env(ROOT, Path(tmp)),
            cwd=ROOT,
            text=True,
            capture_output=True,
        )
    if result.returncode:
        return dict(status="failed_or_incomplete")
    digest, size = result.stdout.strip().splitlines()[-1].split()
    path = folder / "branch-trial.json"
    code = offline(
        "scripts.challenge_equivalence",
        *args,
        "--seed",
        str(first),
        "--count",
        str(min(count, int(size))),
        "--freeze",
        digest,
        "--report",
        str(path),
    )
    if code or not path.exists():
        return dict(status="failed_or_incomplete")
    data = json.loads(path.read_text())
    complete = (
        data["freeze"] == digest
        and data["inventory"] == "branches"
        and len({r[0] for r in data["rows"]}) == min(count, int(size))
        and data["counts"] == Counter(row[1] for row in data["rows"])
    )
    return dict(status="passed" if complete else "failed_or_incomplete", layer="decisions", counts=data["counts"])


def route_batch(folder: Path, seeds: list[int]) -> dict:
    stages = {}
    failures = []
    for driver in ("native", "v1"):
        directory = folder / driver
        directory.mkdir()
        start = time.monotonic()
        results = paired_batch(directory, seeds, driver=driver, offset=0)
        failures.extend(r["seed"] for r in results if r["status"] != "passed")
        stages[driver] = dict(
            modeled_only=["client_restart", "pre_dispatch_drop", "scheduler"],
            seconds=round(time.monotonic() - start, 3),
            results=results,
        )
    return dict(
        status="failed_or_incomplete" if failures else "passed", priority=list(dict.fromkeys(failures)), **stages
    )


def known_controls(folder: Path) -> dict:
    """Fixed PR witnesses are a separate gate, never discoveries."""
    panel = json.loads((ROOT / "docs/evidence/continuity-controls.json").read_text())
    tests = [row["test"] for row in panel]
    if not tests or len(set(tests)) != len(tests):
        raise ValueError("empty or duplicate control panel")
    xml = folder / "controls.xml"
    code = offline("pytest", "-q", "--tb=short", "--show-capture=no", f"--junitxml={xml}", *tests)
    cases = list(ET.parse(xml).iter("testcase")) if xml.exists() else []
    clean = tests and not code and len(cases) == len(tests) and all(not len(c) for c in cases)
    return dict(
        status="passed" if clean else "failed_or_incomplete", expected=len(tests), passed=sum(not len(c) for c in cases)
    )


def environment_history(history: Path | None) -> tuple[int, ...]:
    if not history:
        return ()
    # The launcher assembles client history next to the trial directory.
    root = history.parent
    candidates = [root / "environment.json"]
    if history.name == "history.json" and root.name.startswith("run-"):
        candidates.extend(sorted(root.parent.glob("run-*/trial/environment.json"), reverse=True))
    for path in candidates:
        if path.is_file():
            seeds = json.loads(path.read_text()).get("priority", [])
            if any(type(k) is not int or k < 0 for k in seeds):
                raise ValueError("invalid environment replay seed")
            return tuple(seeds)
    return ()


def run(
    folder: Path,
    first: int,
    minutes: int,
    limit: int,
    batch_size: int = 4,
    *,
    faketime: Path | None = None,
    reuse: bool = False,
    layered: bool = False,
    history: Path | None = None,
    faults: int = 0,
) -> int:
    start = time.monotonic()
    seconds = minutes * 60
    deadline = start + seconds
    proxy_end = start + seconds * 120 / 300
    client_end = start + seconds * 270 / 300 if layered else deadline
    folder.mkdir(parents=True, exist_ok=False)
    stages: dict[str, dict] = {}
    clients: list[dict] = []
    batches: list[dict] = []
    report: dict[str, object] = dict(
        batches=batches,
        started=datetime.now(UTC).isoformat(),
        minutes=minutes,
        batch_size=batch_size,
        client_mode="accelerated" if faketime or reuse else "reference",
        reuse=reuse,
        clock=bool(faketime),
        layered=layered,
        target_seconds={
            name: seconds * share / 300
            for name, share in zip(("simulation", "proxy", "clients", "refinement"), (20, 100, 150, 30), strict=True)
        }
        if layered
        else {},
        history="prior_campaign" if history else "sampled_pool_width",
        first=first,
        codex=client_version(),
        server=os.environ["LAB_SERVER"],
        stages=stages,
        clients=clients,
    )

    def checkpoint(stage: str, status: str = "running"):
        report.update(
            status=status,
            stage=stage,
            elapsed_seconds=round(time.monotonic() - start),
            comparisons=dict(Counter(row["comparison"] for row in clients)),
            completed_equivalent=sum(row["status"] == "passed" for row in clients),
            sources=dict(Counter(row["source"] for row in clients)),
        )
        write(folder / "progress.json", report)
        print(stage, status, report["elapsed_seconds"], report["comparisons"], flush=True)

    checkpoint("simulation")
    code = offline("scripts.paired_continuity", "--first", str(first), "--out", str(folder / "simulation.json"))
    simulation = json.loads((folder / "simulation.json").read_text())
    failures = simulation["violations"]
    stages["simulation"] = dict(
        status="failed_or_incomplete" if code or failures else "passed",
        schedules=simulation["schedules"],
        distinct_shapes=simulation["distinct_shapes"],
    )
    priority = [witness["seed"] for witness in failures.values()]
    previous = ()
    if layered:
        checkpoint("worlds")
        world_path = folder / "worlds.json"
        code = offline("scripts.continuity_world", str(first), str(simulation["schedules"]), str(world_path))
        worlds = json.loads(world_path.read_text())
        stages["worlds"] = dict(
            status="failed_or_incomplete" if code or worlds["violations"] else "passed",
            worlds=worlds["worlds"],
            violations=worlds["violations"],
            scope="decision-only environments",
            unprojected=["credential_changes", "ownership", "strategy", "partial_output", "concurrent_events"],
        )
        past_failures, previous = historical(history, first, simulation["schedules"])
        priority.extend(worlds["violations"].values())
        priority.extend(past_failures)
    choices = list(
        islice(diverse(first, simulation["schedules"], priority, budgeted=layered, previous=previous), max(limit, 40))
    )
    report["plan"] = [
        dict(seed=c.seed, source=c.source, predicted_seconds=c.predicted_seconds) for c in choices[:limit]
    ]

    def compare_next(size: int) -> None:
        offset = len(clients)
        cold = choices[offset].source == "blind"
        batch = list(takewhile(lambda c: (c.source == "blind") == cold, choices[offset : offset + size]))
        seeds = [choice.seed for choice in batch]
        report["active_seeds"] = seeds
        checkpoint(f"pair-{seeds[0]}")
        start_batch = time.monotonic()
        results = paired_batch(
            folder, seeds, faketime=None if cold else faketime, reuse=reuse and not cold, offset=offset
        )
        if [r["seed"] for r in results] != seeds:
            raise ValueError("incomplete packaged batch")
        for choice, row in zip(batch, results, strict=True):
            row.update(source=choice.source, mode="reference" if cold else report["client_mode"])
        if cold and (reuse or faketime):
            from scripts.calibrate_clients import differences

            trial = folder / "blind-accelerated"
            trial.mkdir(exist_ok=True)
            paired = paired_batch(trial, seeds, reuse=reuse, faketime=faketime, offset=offset)

            def read(directory):
                return {
                    k: v for seed in seeds for k, v in json.loads((directory / f"pair-{seed}.json").read_text()).items()
                }

            errors = differences(seeds, read(folder), read(trial), reuse=reuse, clock=bool(faketime), offset=offset)
            for row, accelerated in zip(results, paired, strict=True):
                row["calibration"] = dict(errors=errors, comparison=accelerated["comparison"])
                if errors or accelerated["status"] != "passed":
                    row.update(status="failed_or_incomplete", comparison="inconclusive")
        clients.extend(results)
        batches.append(dict(seeds=seeds, seconds=round(time.monotonic() - start_batch, 3)))
        report.update(
            active_seeds=[],
            attempted_pairs=batch[-1].pairs,
            attempted_triples=batch[-1].triples,
            attempted_fours=batch[-1].fours,
        )
        checkpoint(f"pair-{seeds[-1]}-finished")

    checkpoint("challenge")
    challenge_seeds = [c.seed for c in choices if c.source != "blind"][:32]
    stages["challenge"] = challenge(folder, first, challenge_seeds)
    if faults:
        checkpoint("fresh-branches")
        stages["fresh-branches"] = branch_trial(folder, first, faults)
    checkpoint("workload")
    path = folder / "workload.json"
    code = offline(
        "scripts.audit_equivalence",
        "--paced",
        *(["--churn"] if layered else []),
        "--seed",
        str(first),
        "--turns",
        "460000000",
        "--samples",
        "8192",
        "--report",
        str(path),
        "--route-shapes",
        str(folder / "shapes.json"),
    )
    workload = json.loads(path.read_text())
    stages["workload"] = dict(
        status="passed" if not code else "failed_or_incomplete",
        turns=workload["workload"]["turns"],
        simulated_hours=workload["workload"]["counts"]["ticks"],
        histories=workload["history"]["samples"],
        visited_rows=workload["workload"]["counts"].get("visited_rows"),
        changes_during_dispatch=workload["workload"]["counts"].get("during_dispatch"),
    )
    checkpoint("decisions")
    path = folder / "decisions.json"
    code = offline("scripts.stress_decisions", str(path), "all", str(first), "512", "1024")
    decisions = json.loads(path.read_text())
    verdict = score(decisions, "all", set(), 512 * 1024, code, require_activity=True)
    stages["decisions"] = dict(status="passed" if verdict == "clean" else verdict, counts=decisions["counts"])
    if layered:
        report["simulation_seconds"] = round(time.monotonic() - start)
        checkpoint("journey-routes")
        selected = list(islice(diverse(first, simulation["schedules"], priority), min(limit, batch_size)))
        stages["journey-routes"] = route_batch(folder, [c.seed for c in selected])
        priority = stages["journey-routes"]["priority"] + priority
        checkpoint("known-controls")
        stages["known-controls"] = known_controls(folder)
    checkpoint("routes")
    stages["routes"] = routes(folder)
    if layered:
        checkpoint("environment")
        findings = environment.campaign(folder, first, proxy_end, prior=environment_history(history))
        stages["environment"] = {k: v for k, v in findings.items() if k not in ("violations", "differences")}
        # Re-rank only client schedules after the proxy tier. The mutation
        # sample above remains frozen and independent of these observations.
        choices = list(
            islice(diverse(first, simulation["schedules"], priority, budgeted=True, previous=previous), limit)
        )
        report["plan"] = [dict(seed=c.seed, source=c.source, predicted_seconds=c.predicted_seconds) for c in choices]
    if client_end - time.monotonic() >= 660:
        compare_next(1)
    else:
        stages["admission"] = dict(status="incomplete")
    # Reserve two pytest timeouts plus startup and teardown before admitting a pair.
    while len(clients) < min(limit, len(choices)):
        double = choices[len(clients)].source == "blind" and (reuse or faketime)
        remaining = int((client_end - time.monotonic()) // (1320 if double else 660))
        if remaining < 1:
            break
        compare_next(min(batch_size, limit - len(clients), remaining))
    if layered:
        checkpoint("refinement")
        stages["refinement"] = environment.refine(folder, findings, deadline - 15)
        # Reproduce client disagreements cold. Never replace the first result.
        for row in clients:
            if row["status"] == "passed" or deadline - time.monotonic() < 675:
                continue
            directory = folder / f"client-replay-{row['seed']}"
            directory.mkdir()
            row["cold_replay"] = paired_batch(directory, [row["seed"]])[0]
            checkpoint("client-replay")
    passed = (
        bool(clients)
        and time.monotonic() <= deadline
        and all(row["status"] == "passed" for row in [*stages.values(), *clients])
    )
    checkpoint("finished", "passed" if passed else "failed_or_incomplete")
    return int(not passed)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--first", type=int, required=True)
    parser.add_argument("--minutes", type=int, default=300)
    parser.add_argument("--faketime", type=Path, help="opt into snapshots and clock steps with trusted libfaketimeMT")
    parser.add_argument("--reuse", action="store_true", help="reuse disposable clients and completed prefixes")
    parser.add_argument("--faults", type=int, default=16, help="branch inversions to sample, zero disables")
    parser.add_argument("--history", type=Path, help="prior progress.json with anonymous comparison seeds")
    parser.add_argument("--batch-size", type=int, choices=range(1, 9), default=4, help="pairs per pytest process")
    parser.add_argument("--max-pairs", type=int, default=512)
    args = parser.parse_args()
    if args.faults < 0:
        parser.error("negative fault count")
    if not (0 <= args.first < 2**63 and 30 <= args.minutes <= 1440 and 1 <= args.max_pairs <= 512):
        parser.error("use a nonnegative 63-bit seed, 30–1440 minutes and 1–512 pairs")
    for key in ("LAB_SERVER", "LAB_CODEX"):
        path = Path(os.getenv(key, ""))
        if not path.is_absolute() or not path.is_file() or not os.access(path, os.X_OK):
            parser.error(f"set {key} to an executable absolute path")
    if args.faketime and (not args.faketime.is_absolute() or not args.faketime.is_file()):
        parser.error("supply an absolute path to libfaketimeMT")
    out = args.out.resolve()
    if out.exists():
        parser.error("use a new output directory")
    try:
        return run(
            out,
            args.first,
            args.minutes,
            args.max_pairs,
            args.batch_size,
            faketime=args.faketime,
            layered=True,
            reuse=args.reuse,
            history=args.history,
            faults=args.faults,
        )
    except (Exception, KeyboardInterrupt) as exc:
        progress = out / "progress.json"
        if progress.exists():
            write(progress, dict(json.loads(progress.read_text()), status="incomplete", error=type(exc).__name__))
        raise


if __name__ == "__main__":
    raise SystemExit(main())
