"""Generate reproducible cross-layer probes with no account or provider access."""

import itertools
import random

from scripts.continuity_benchmark import HISTORIES
from scripts.virtual_account import CREDENTIALS, Member
from scripts.virtual_conversation import bridge_paths, fence_paths

FAULTS = ("accepted", "visible", "late", "quota", "exhausted")
CROSS = set(itertools.product(FAULTS, CREDENTIALS, ("same", "fresh"), ("text", "image")))


def owner_paths():
    """Cross continuity evidence, session lifetime and independent pool measurements."""
    return {
        f"{history}-{session}-{owner}-{peer}-{identity}": (
            history,
            session,
            Member().change(owner),
            Member().change(peer),
            identity,
        )
        for history, session, owner, peer, identity in itertools.product(
            ("exact", "changed"),
            ("warm", "cold"),
            ("short", "long", "clear"),
            ("clear", "short", "long", "unmeasured"),
            ("thread", "token"),
        )
        # Only a matching live session promises a specific delta on the wire.
        if owner != "clear" or (history == "exact" and session == "warm")
    }


def route_plan(seed: int):
    rng = random.Random(seed)
    history = rng.choice(HISTORIES)
    initial = (
        history,
        *(rng.choice(("ok", "stale")) for _ in range(rng.randrange(3))),
        rng.choice(FAULTS),
    )
    spare = rng.choice(("valid", "warning", "paused", "removed", "revoked", "expired"))
    windows = rng.sample(("short", "long"), 2)
    pool = (Member().change(windows[0]), Member().change(windows[1]), Member(spare))
    retries = tuple(rng.choice(("text", "image")) for _ in range(rng.randint(2, 4)))
    return initial, pool, retries, rng.choice(("same", "fresh"))


def covering_seeds(first: int) -> list[int]:
    """Choose a witness for every input combination before observing any outcome."""
    remaining = CROSS.copy()
    seeds = []
    for seed in range(first, first + 10000):
        plan, pool, retries, scope = route_plan(seed)
        key = plan[-1], pool[-1].credential, scope, retries[0]
        if key in remaining:
            remaining.remove(key)
            seeds.append(seed)
            if not remaining:
                return seeds
    raise RuntimeError("generator failed to reach the requested matrix")


OWNER_CASES = (
    "test_stale_after_handoff",
    "test_native_split_tool_result_on_owner_loss[long-originator]",
    "test_native_split_tool_result_on_owner_loss[long-unknown]",
)


def witness_results(root):
    expected = {
        "test_model_dispatch": bridge_paths(),
        "test_session_fence": fence_paths(),
        "test_owner_admission": owner_paths(),
    }
    results = {f"{name}[{key}]": "missing" for name, paths in expected.items() for key in paths}
    results.update(dict.fromkeys(OWNER_CASES, "missing"))
    for case in root.iter("testcase"):
        name = case.attrib["name"]
        if name in results:
            results[name] = "passed" if not len(case) and results[name] == "missing" else "failed_or_incomplete"
    return results


def main() -> int:
    """Run the public entry point in a disposable home and retain synthetic outcomes only."""
    import argparse
    import json
    import subprocess
    import sys
    import tempfile
    import xml.etree.ElementTree as ET
    from pathlib import Path

    from scripts.compare_downstream import ROOT, git, isolated_env

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--first", type=int, default=0)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--count", type=int, default=20)
    mode.add_argument("--cover", action="store_true", help="one generated first retry per combination")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.count < 1:
        parser.error("count must be positive")
    seeds = covering_seeds(args.first) if args.cover else list(range(args.first, args.first + args.count))
    with tempfile.TemporaryDirectory(prefix="virtual-routes-") as tmp:
        state = Path(tmp)
        env = isolated_env(ROOT, state)
        env.update(LAB_ROUTE_SEEDS=json.dumps(seeds), LAB_ROUTE_REPORT=tmp)
        xml = state / "results.xml"
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "--tb=short",
                "--show-capture=no",
                f"--junitxml={xml}",
                "tests/integration/test_virtual_account.py",
                *("tests/integration/test_downstream_continuity.py::" + name for name in OWNER_CASES),
            ],
            cwd=ROOT,
            env=env,
        )
        if not xml.exists():
            return 2
        outcomes = {}
        seen = set()
        root = ET.parse(xml)
        witnesses = witness_results(root)
        for case in root.iter("testcase"):
            if not case.attrib["name"].startswith("test_virtual_account_requests["):
                continue
            seed = int(case.attrib["name"].split("[")[1].split("]")[0])
            path = state / f"{seed}.json"
            row: dict = json.loads(path.read_text()) if path.exists() else {"seed": seed, "observed": []}
            plan, pool, retries, scope = route_plan(seed)
            row.update(
                plan=plan,
                retries=retries,
                scope=scope,
                credential=pool[-1].credential,
                windows=[m.primary for m in pool],
            )
            failure = case.find("failure")
            if failure is not None:
                msg = failure.get("message", "")
                row["result"] = next(
                    (
                        tag
                        for tag in (
                            "dispatch_after_exhaustion",
                            "wrong_pool_deadline",
                            "incorrect_dispatch",
                            "missing_quota_status",
                            "changed replay",
                        )
                        if tag in msg
                    ),
                    "failed",
                )
            elif len(case) or len(row["observed"]) != len(retries) + 1:
                row["result"] = "inconclusive"
            else:
                row["result"] = "passed"
            for turn in row["observed"]:
                if not turn["after_tick"]:
                    seen.add((plan[-1], pool[-1].credential, scope, turn["input"]))
            outcomes[seed] = row
        missing = sorted(set(seeds) - outcomes.keys())
        summary = dict(
            base=git("rev-parse", "HEAD").decode().strip(),
            missing_seeds=missing,
            witnesses=witnesses,
            coverage=len(seen),
            possible=len(CROSS),
            unobserved=sorted(CROSS - seen),
            cases=outcomes,
        )
        args.output.write_text(json.dumps(summary, indent=2) + "\n")
        print("Observed fault/credential/scope/input combinations", len(seen), "of", len(CROSS))
        return int(
            bool(
                result.returncode
                or missing
                or set(witnesses.values()) != {"passed"}
                or (args.cover and seen != CROSS)
                or any(row["result"] != "passed" for row in outcomes.values())
            )
        )


if __name__ == "__main__":
    raise SystemExit(main())
