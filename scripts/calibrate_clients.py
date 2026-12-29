"""Compare real-time and accelerated executions of the same packaged conversations."""

import argparse
import json
import os
import time
from dataclasses import asdict
from pathlib import Path

from scripts.overnight_continuity import write
from scripts.paired_continuity import logical
from scripts.verify_continuity import (
    FINAL_SWEEP_SECONDS,
    client_version,
    deadline_policy,
    ordered_cases,
    reuse_plan,
    stock,
)
from scripts.virtual_lifecycle import paired_plans


def differences(
    seeds: list[int], reference: dict, accelerated: dict, *, reuse: bool = False, clock: bool = True, offset: int = 0
) -> list[str]:
    """Compare completed stock() reports. Never normalize away a different reset policy."""
    plans = paired_plans(seeds)
    if not plans or len(plans) != 2 * len(seeds) or set(reference) != set(accelerated) or set(reference) != set(plans):
        return ["incomplete"]
    errors = []
    expected_reuse = reuse_plan(ordered_cases(seeds, offset), seeds)
    for name, plan in plans.items():
        original, fast = reference[name], accelerated[name]
        metadata = fast.get("acceleration", {})
        skipped = metadata.get("skipped_seconds") if clock else 0
        if "reuse" in original or (fast.get("reuse") != (expected_reuse[name] if reuse else None)):
            errors.append(name + "/reuse")
        if any(row.get("driver", "packaged") != "packaged" for row in (original, fast)):
            errors.append(name + "/driver")
        if (
            "acceleration" in original
            or (not clock and "acceleration" in fast)
            or (reuse and "restored" in metadata)
            or (clock and not reuse and metadata.get("restored") is not (name != ordered_cases(seeds, offset)[0]))
            or type(skipped) is not int
            or skipped < 0
        ):
            errors.append(name + "/snapshot")
            continue

        for result in (original, fast):
            canonical = json.loads(json.dumps(asdict(logical(plan))))
            if json.loads(json.dumps(result.get("schedule"))) != json.loads(json.dumps(asdict(plan))) or any(
                json.loads(json.dumps(result.get(k))) != canonical for k in ("expected", "simulation", "packaged")
            ):
                errors.append(name + "/contract")
                break
            if result.get("status") != "passed" or result.get("client") != "passed":
                errors.append(name + "/incomplete")
                break
        for key in ("schedule", "expected", "simulation", "packaged"):
            if not original.get(key) or original[key] != fast.get(key):
                errors.append(name + "/" + key)
        if plan.scheduled:
            reset = min(plan.delays)
            policy = deadline_policy(original.get("clock", {}), reset)
            if (
                not policy
                or policy != deadline_policy(fast.get("clock", {}), reset)
                or skipped > max(0, fast["clock"]["display_delay"] - reset - FINAL_SWEEP_SECONDS)
            ):
                errors.append(name + "/deadline")
        elif skipped or "clock" in original or "clock" in fast:
            errors.append(name + "/unexpected-clock")
    return errors


def calibrate(folder: Path, seeds: list[int], library: Path | None, *, reuse: bool = False) -> int:
    folder.mkdir(parents=True, exist_ok=False)
    cases = ordered_cases(seeds)
    result: dict[str, object] = dict(
        status="incomplete",
        seeds=seeds,
        reuse=reuse,
        clock=bool(library),
        codex=client_version(),
        server=os.environ["LAB_SERVER"],
    )
    summary = folder / "calibration.json"
    write(summary, result)
    reports = {}
    errors = []
    for mode, clock in (("reference", None), ("accelerated", library)):
        start = time.monotonic()
        path = folder / (mode + ".json")
        checks = stock(required=cases, report=path, faketime=clock, reuse=reuse and mode == "accelerated")
        result[mode] = dict(seconds=round(time.monotonic() - start, 3), checks=checks)
        write(summary, result)
        reports[mode] = json.loads(path.read_text()) if path.exists() else {}
        required = {prefix + case for case in cases for prefix in ("", "client:", "paired:")}
        if set(checks.values()) != {"passed"} or not required <= set(checks):
            errors.append(mode + "/runner")
    errors.extend(differences(seeds, reports["reference"], reports["accelerated"], reuse=reuse, clock=bool(library)))
    skipped = sum(row.get("acceleration", {}).get("skipped_seconds", 0) for row in reports["accelerated"].values())
    if reuse:
        counts = {
            k: sum(int(row.get("reuse", {}).get(k) is True) for row in reports["accelerated"].values())
            for k in ("warm", "branch")
        }
        result["executed"] = counts
        if not any(counts.values()):
            errors.append("no-client-reuse")
    if library and not skipped:
        errors.append("no-clock-advance")
    result.update(status="failed_or_incomplete" if errors else "equivalent", errors=errors, skipped_seconds=skipped)
    write(summary, result)
    print(result["status"], summary)
    return int(bool(errors))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--reuse", action="store_true", help="reuse servers and completed synthetic prefixes")
    parser.add_argument("--faketime", type=Path, help="absolute path to trusted libfaketimeMT")
    parser.add_argument("seeds", type=int, nargs="+")
    args = parser.parse_args()
    if not 1 <= len(args.seeds) <= 8 or len(set(args.seeds)) != len(args.seeds) or min(args.seeds) < 0:
        parser.error("supply one to eight distinct nonnegative seeds")
    if not (args.reuse or args.faketime):
        parser.error("choose --reuse, --faketime or both")
    if args.faketime and not any(plan.scheduled for plan in paired_plans(args.seeds).values()):
        parser.error("include at least one scheduled continuation")
    if args.faketime and (not args.faketime.is_absolute() or not args.faketime.is_file()):
        parser.error("supply an absolute path to libfaketimeMT")
    return calibrate(args.out, args.seeds, args.faketime, reuse=args.reuse)


if __name__ == "__main__":
    raise SystemExit(main())
