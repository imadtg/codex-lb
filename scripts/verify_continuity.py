"""Run independent continuity gates, keeping incomplete evidence separate from product failures."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from scripts.compare_downstream import ROOT, git, isolated_env
from scripts.virtual_lifecycle import client_paths, pool_paths, transfer_paths

CLIENT = "tests/integration/test_continuity_client.py"
REQUIRED = {
    "single",
    "handoff",
    "disconnect",
    "stock-owner",
    "stock-silent",
    "stock-schedule",
    "stock-schedule-restart",
    *client_paths(),
    *transfer_paths(),
    *pool_paths(),
}
POOL = {"stock-transfer", *pool_paths()}
TOOLS = ("LAB_CODEX", "LAB_SERVER", "LAB_BUN", "LAB_T3", "LAB_EFFECT")


def stock(*, turn_reset: bool = False, required: set[str] = REQUIRED) -> dict[str, str]:
    missing = [
        k
        for k in TOOLS
        if not os.getenv(k) or not Path(os.environ[k]).is_absolute() or not Path(os.environ[k]).exists()
    ]
    if missing:
        return {k: "missing" for k in missing}
    with tempfile.TemporaryDirectory(prefix="stock-clients-") as directory:
        state = Path(directory)
        env = isolated_env(ROOT, state)
        env.update({k: os.environ[k] for k in TOOLS})
        if turn_reset:
            env["LAB_TURN_RESET"] = "1"
        xml = state / "client.xml"
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-sq",
                "--timeout=210",
                "--tb=short",
                "--show-capture=no",
                f"--junitxml={xml}",
                *(f"{CLIENT}::test_current_client[{case}]" for case in sorted(required)),
            ],
            cwd=ROOT,
            env=env,
        )
        return stock_outcomes(xml, result.returncode, required)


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
    scope.add_argument("--stock-only", action="store_true")
    scope.add_argument("--pool-only", action="store_true", help="two transfers and three pool reset orders")
    parser.add_argument("--turn-reset", action="store_true", help="test the optional T3 launcher in a private home")
    args = parser.parse_args()
    if args.turn_reset and not args.stock_only:
        parser.error("--turn-reset requires --stock-only so the full gate always uses unmodified clients")
    folder = args.out.resolve()
    folder.mkdir(parents=True, exist_ok=False)
    first = ["--first", str(args.first)]
    version = client_version()
    if args.turn_reset:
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
    if not (args.stock_only or args.pool_only):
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
        "stock_only": args.stock_only,
        "turn_reset": args.turn_reset,
        "checks": results,
    }
    (folder / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
    print(results)
    return int(verdict != "passed" or set(results.values()) != {"passed"})


if __name__ == "__main__":
    sys.exit(main())
