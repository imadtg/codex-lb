"""Run independent continuity gates, keeping incomplete evidence separate from product failures."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import asdict
from pathlib import Path

from scripts.compare_downstream import ROOT, git, isolated_env
from scripts.virtual_lifecycle import client_paths, journeys, paired_plans, pool_paths, representative_seeds

CLIENT = "tests/integration/test_continuity_client.py"
FINAL_SWEEP_SECONDS = 5
REQUIRED = {
    "single",
    "handoff",
    "disconnect",
    "stock-owner",
    "stock-silent",
    *client_paths(),
    *journeys(),
}
POOL = {"stock-transfer", *pool_paths()}
TOOLS = ("LAB_CODEX", "LAB_SERVER", "LAB_BUN", "LAB_T3", "LAB_EFFECT")


def ordered_cases(seeds: list[int], offset: int = 0) -> list[str]:
    """Alternate first role to avoid aligning one role with the minute boundary."""
    return [
        f"stock-{role}-{seed}"
        for i, seed in enumerate(seeds, offset)
        for role in (("generated", "control") if i % 2 else ("control", "generated"))
    ]


def reuse_plan(cases: list[str], seeds: list[int]) -> dict[str, dict[str, bool]]:
    plans = paired_plans(seeds)
    prefix = None
    live = False
    result = {}
    for name in cases:
        plan = plans[name]
        key = (plan.tool, plan.warmups)
        result[name] = dict(warm=live and not plan.restart, branch=plan.restart == "before" and prefix == key)
        live = not plan.restart
        if plan.restart == "before":
            prefix = key
    return result


def stock(
    *,
    turn_reset: bool = False,
    required: set[str] | list[str] = REQUIRED,
    report: Path | None = None,
    faketime: Path | None = None,
    reuse: bool = False,
    driver: str = "packaged",
    fault: str | None = None,
) -> dict[str, str]:
    ordered = sorted(required) if isinstance(required, set) else required
    required = set(ordered)
    if len(ordered) != len(required):
        raise ValueError("duplicate client case")
    seeds = [int(name.removeprefix("stock-generated-")) for name in ordered if name.startswith("stock-generated-")]
    tools = TOOLS[:2] if seeds and not required.intersection(REQUIRED) else TOOLS
    if driver != "packaged":
        tools = ()
    missing = [
        k
        for k in tools
        if not os.getenv(k) or not Path(os.environ[k]).is_absolute() or not Path(os.environ[k]).exists()
    ]
    if missing:
        return {k: "missing" for k in missing}
    with tempfile.TemporaryDirectory(prefix="stock-clients-") as directory:
        state = Path(directory)
        env = isolated_env(ROOT, state)
        env.update({k: os.environ[k] for k in tools})
        env["LAB_TRACE_SEEDS"] = " ".join(map(str, sorted(seeds)))
        if driver not in ("packaged", "native", "v1"):
            raise ValueError("unknown client driver")
        if fault:
            if not report or reuse or faketime or turn_reset or not seeds or required != set(paired_plans(seeds)):
                raise ValueError("fault injection requires a cold paired report")
            env["LAB_BRANCH"] = fault
        if reuse or driver != "packaged":
            if turn_reset or not seeds or required != set(paired_plans(seeds)):
                raise ValueError("requires paired synthetic conversations")
            if driver != "packaged" and (reuse or faketime):
                raise ValueError("route checks do not use client acceleration")
            env["LAB_DRIVER"] = driver
            if reuse:
                env["LAB_REUSE"] = "1"
        if faketime is not None:
            if turn_reset or not seeds or required != set(paired_plans(seeds)):
                raise ValueError("acceleration requires paired stock clients")
            if not faketime.is_absolute() or not faketime.is_file() or any(c in str(faketime) for c in " :\t\n"):
                raise ValueError("expected absolute path to libfaketimeMT")
            clock = state / "wall-offset"
            clock.write_text("+0\n")
            env.update(
                LAB_ACCELERATE="1",
                LD_PRELOAD=str(faketime),
                FAKETIME_TIMESTAMP_FILE=str(clock),
                FAKETIME_DONT_FAKE_MONOTONIC="1",
                FAKETIME_NO_CACHE="1",
                FAKETIME_DISABLE_SHM="1",
                NO_FAKE_STAT="1",
            )
        if turn_reset:
            env["LAB_TURN_RESET"] = "1"
        xml = state / "client.xml"
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-sq",
                "--timeout=300",
                "--tb=short",
                "--show-capture=no",
                f"--junitxml={xml}",
                *(f"{CLIENT}::test_current_client[{case}]" for case in ordered),
            ],
            cwd=ROOT,
            env=env,
        )
        outcomes = stock_outcomes(xml, result.returncode, required)
        if report is not None:
            paired = paired_results(xml, seeds, outcomes, driver=driver)
            report.write_text(json.dumps(paired, indent=2) + "\n")
            for name, row in paired.items():
                outcomes["paired:" + name] = row["status"]
        return outcomes


def deadline_policy(clock: dict, reset: int) -> str | None:
    """Only the phase within the minute and scheduler latency may differ."""
    base = clock.get("base_second")
    displayed = clock.get("display_delay")
    request = clock.get("requested_delay")
    sent = clock.get("dispatch_delay")
    if not (
        isinstance(base, int)
        and 0 <= base < 60
        and isinstance(displayed, (int, float))
        and isinstance(request, (int, float))
        and isinstance(sent, (int, float))
        and displayed <= request <= sent < float("inf")
    ):
        return None
    if displayed == reset:
        return "exact"
    if displayed == reset + 60 - (base + reset) % 60:
        return "minute"
    return None


def paired_results(xml, seeds, outcomes, *, driver="packaged"):
    """Require a unique matching observation for every requested seed."""
    from scripts.paired_continuity import logical

    rows = {}
    traces = {}
    delivery = {}
    reached = set()
    diagnostics = {}
    if xml.is_file():
        for case in ET.parse(xml).iter("testcase"):
            name = case.attrib["name"].split("[")[-1].rstrip("]")
            if case.find("properties/property[@name='branch_reached']") is not None:
                reached.add(name)
            failure = case.find("failure")
            if failure is not None:
                message = failure.get("message", "")
                if "quota arrived after HTTP commitment" in message:
                    diagnostics[name] = "streamed_quota"
                if "wrong streamed reset" in message:
                    diagnostics[name] = "wrong_streamed_reset"
                if "route missing terminal" in message:
                    diagnostics[name] = "missing_terminal"
                if "route rejected" in message or "expected refusal" in message or "unexpected route status" in message:
                    diagnostics[name] = "route_status"
            for prop in case.findall("properties/property[@name='quota_delivery']"):
                delivery.setdefault(name, []).append(json.loads(prop.attrib["value"]))
            for prop in case.findall("properties/property[@name='wire_shape']"):
                traces.setdefault(name, []).append(json.loads(prop.attrib["value"]))
            for prop in case.findall("properties/property[@name='paired']"):
                rows.setdefault(name, []).append(json.loads(prop.attrib["value"]))
    report = {}
    for name, plan in paired_plans(seeds).items():
        expected = json.loads(json.dumps(asdict(logical(plan))))
        schedule = json.loads(json.dumps(asdict(plan)))
        status = outcomes.get(name, "missing")
        failed = status in CLIENT_ERRORS.values() or status == "failed"
        row = {"schedule": schedule, "status": "failed" if failed else "inconclusive", "client": status}
        if name in reached:
            row["branch_reached"] = True
        if name in diagnostics:
            row["diagnostic"] = diagnostics[name]
        if name in delivery:
            row["delivery"] = delivery[name]
        if name in traces:
            row["wire"] = traces[name]
        if len(rows.get(name, [])) == 1:
            evidence = rows[name][0]
            if evidence.get("schedule") == schedule and evidence.get("expected") == expected:
                if evidence.get("driver", "packaged") != driver:
                    report[name] = row
                    continue
                observed = evidence.get("packaged" if driver == "packaged" else "route")
                matches = evidence.get("simulation") == observed == expected
                if plan.scheduled and driver == "packaged":
                    clock = evidence.get("clock", {})
                    if not {"base_second", "display_delay", "requested_delay", "dispatch_delay"} <= clock.keys():
                        report[name] = row
                        continue
                    matches &= deadline_policy(clock, min(plan.delays)) is not None
                row.update(evidence)
                row["status"] = "passed" if matches and status == "passed" else "failed"
        report[name] = row
    for seed in seeds:
        pooled = report[f"stock-generated-{seed}"]
        control = report[f"stock-control-{seed}"]
        if pooled["status"] == control["status"] == "passed":
            pooled["comparison"] = "equivalent"
        elif control["status"] == "passed" and pooled["status"] == "failed":
            pooled["comparison"] = "pool_only_failure"
        else:
            pooled["comparison"] = "inconclusive"
    return report


CLIENT_ERRORS = {
    "missing, duplicated or incorrect T3 answer": "wrong_answer",
    "unexpected T3 turn status": "wrong_turn_status",
    "unexpected T3 error": "unexpected_error",
    "failed to expose the resume deadline": "missing_reset",
    "T3 selected the wrong reset": "wrong_reset",
    "incorrect T3 resume dispatch": "wrong_resume",
}


def stock_outcomes(xml: Path, exit_code: int, required: set[str] = REQUIRED) -> dict[str, str]:
    outcomes = dict.fromkeys(sorted(required), "missing")
    for name in sorted(required):
        if name.startswith("stock-"):
            outcomes["client:" + name] = "missing"
    if not xml.exists():
        return outcomes
    seen = set()
    for case in ET.parse(xml).iter("testcase"):
        name = case.attrib["name"].split("[")[-1].rstrip("]")
        if name not in required:
            continue
        client = "client:" + name
        duplicate = name in seen
        seen.add(name)
        if duplicate or case.find("error") is not None or case.find("skipped") is not None:
            outcomes[name] = "inconclusive"
            if client in outcomes:
                outcomes[client] = "inconclusive"
                outcomes.pop("stream:" + name, None)
            continue
        properties = {p.get("name"): p.get("value") for p in case.findall("properties/property")}
        failure = case.find("failure")
        message = failure.get("message", "") if failure is not None else ""
        error = next((reason for text, reason in CLIENT_ERRORS.items() if text in message), None)
        if client in outcomes:
            # A later history, dispatch or cleanup check can fail despite a good answer.
            passed = properties.get("client_outcome") == "passed"
            outcomes[client] = error or ("passed" if passed else "inconclusive")
            if "stream_reset_matches" in properties:
                outcomes["stream:" + name] = (
                    "passed" if properties["stream_reset_matches"] == "True" else "wire_reset_mismatch"
                )
        if failure is None:
            outcomes[name] = outcomes.get(client, "passed")
        elif "terminal stream lost the measured reset" in message:
            outcomes[name] = "wire_reset_mismatch"
        elif any(t in message for t in ("missed HTTP commitment boundary", "T3 failed to start", "TimeoutExpired")):
            outcomes[name] = "inconclusive"
        else:
            outcomes[name] = error or "failed"
    if exit_code and set(outcomes.values()) == {"passed"}:
        outcomes["runner"] = "inconclusive"
    return outcomes


def client_version() -> str:
    path = os.getenv("LAB_CODEX")
    if not path or not Path(path).is_absolute():
        return "unknown"
    try:
        version = subprocess.check_output([path, "--version"], text=True, timeout=15).strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return version.removeprefix("codex-cli ") if version.startswith("codex-cli ") else "unknown"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path, help="new report directory")
    parser.add_argument("--provider", type=Path, help="dated Free probe report, checked offline")
    parser.add_argument("--first", type=int, default=0)
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--paired", type=int, metavar="COUNT", help="compare generated conversations in both drivers")
    scope.add_argument("--stock-only", action="store_true")
    scope.add_argument("--pool-only", action="store_true", help="two transfers and nine scheduled recoveries")
    parser.add_argument("--turn-reset", action="store_true", help="test the optional T3 launcher in a private home")
    args = parser.parse_args()
    if args.first < 0:
        parser.error("negative seeds duplicate their positive counterparts")
    if args.paired is not None and not 1 <= args.paired <= 128:
        parser.error("--paired needs 1 to 128 packaged conversations per batch")
    if args.turn_reset and not args.stock_only:
        parser.error("--turn-reset requires --stock-only so the full gate always uses unmodified clients")
    folder = args.out.resolve()
    folder.mkdir(parents=True, exist_ok=False)
    first = ["--first", str(args.first)]
    version = client_version()
    full = not (args.stock_only or args.pool_only or args.paired)
    if args.paired or full:
        seeds = range(args.first, args.first + args.paired) if args.paired else representative_seeds(args.first)
        required = set(paired_plans(seeds))
        if full:
            required |= REQUIRED
        checks = stock(required=required, report=folder / "paired.json")
    elif args.turn_reset:
        checks = stock(turn_reset=True)
    elif args.pool_only:
        checks = stock(required=POOL)
    else:
        checks = stock()
    clients = {k.removeprefix("client:"): v for k, v in checks.items() if k.startswith("client:")}
    verdict = "passed"
    if not clients or any(v in ("missing", "inconclusive") for v in clients.values()):
        verdict = "incomplete"
    if set(clients.values()) - {"missing", "inconclusive", "passed"}:
        verdict = "failed"
    client_report = {"verdict": verdict, "cases": clients, "turn_reset": args.turn_reset, "pool_only": args.pool_only}
    (folder / "clients.json").write_text(json.dumps(client_report, indent=2) + "\n")
    print("Packaged T3 outcomes", client_report, flush=True)
    results = {
        ("launcher:" if args.turn_reset else "") + k: v for k, v in checks.items() if not k.startswith("client:")
    }
    if args.paired or full:
        with tempfile.TemporaryDirectory(prefix="virtual-clients-") as run:
            verification = subprocess.run(
                [sys.executable, "-m", "scripts.paired_continuity", *first],
                env=isolated_env(ROOT, Path(run)),
                cwd=ROOT,
                text=True,
                stdout=subprocess.PIPE,
            )
        (folder / "simulation.json").write_text(verification.stdout)
        results["simulation"] = "passed" if verification.returncode == 0 else "failed_or_incomplete"
    if full:
        commands = {
            "selector": [
                "audit_virtual_account",
                "--mutate",
                "--ref",
                "373cf9d26",
                "--ref",
                "39c50e508^",
                "--seeds",
                "300",
                "--length",
                "128",
                *first,
            ],
            "conversation": ["audit_conversation"],
            "stress": ["audit_stress", "--controls", *first],
            "handoffs": ["challenge_handoffs", "--ref", "b30c11cae^", *first],
            "lifecycles": ["virtual_lifecycle"],
            "routes": ["virtual_routes", "--cover", *first],
        }
        for name, (driver, *options) in commands.items():
            code = subprocess.run(
                [sys.executable, "-m", "scripts." + driver, *options, "--output", str(folder / f"{name}.json")],
                cwd=ROOT,
            ).returncode
            results[name] = "passed" if code == 0 else "failed_or_incomplete"
        results["provider"] = "missing"
        if args.provider:
            check = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "scripts.audit_provider",
                    "--report",
                    str(args.provider.resolve()),
                    "--client-version",
                    version,
                ],
                cwd=ROOT,
                text=True,
                capture_output=True,
            )
            (folder / "provider-check.txt").write_text(check.stdout + check.stderr)
            results["provider"] = "passed" if not check.returncode else "failed_or_incomplete"
    report = {
        "clients": client_report,
        "base": git("rev-parse", "HEAD").decode().strip(),
        "codex": version,
        "first": args.first,
        "paired": args.paired,
        "stock_only": args.stock_only,
        "turn_reset": args.turn_reset,
        "checks": results,
    }
    (folder / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
    print(results)
    return int(verdict != "passed" or set(results.values()) != {"passed"})


if __name__ == "__main__":
    sys.exit(main())
