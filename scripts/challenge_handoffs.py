"""Challenge the real bridge with generated prefixes on local builds and mutated copies."""

from __future__ import annotations

import argparse
import json
import sys
from functools import partial
from pathlib import Path

from scripts.compare_downstream import git
from scripts.continuity_benchmark import run_bridge
from scripts.virtual_routes import route_plan


def omit(root: Path, *, kind: str) -> None:
    path = root / "app/modules/proxy/replay_safety.py"
    source = path.read_text()
    site = "        wire.append(view.copy())"
    if source.count(site) != 1:
        raise ValueError("mutation site changed")
    path.write_text(source.replace(site, f"        if kind != {kind!r}:\n    {site}"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--first", type=int, default=0)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--ref", action="append", default=[])
    args = parser.parse_args()
    plans = {}
    for seed in range(args.first, args.first + 10000):
        plan, _, _, _ = route_plan(seed)
        if plan[-1] == "quota" and plan[0] not in plans:
            plans[plan[0]] = plan
        if len(plans) == 5:
            break
    if len(plans) != 5:
        raise RuntimeError("incomplete history coverage")
    refs = [git("rev-parse", "--verify", "--end-of-options", r + "^{commit}").decode().strip() for r in args.ref]
    report: dict = {"plans": plans, "runs": {}}
    failed = False
    for label in ["worktree", *refs, "web_search_call", "function_call_output", "compaction"]:
        prepare = None if label in ("worktree", *refs) else partial(omit, kind=label)
        try:
            rows = run_bridge(plans, label if label in refs else "worktree", prepare=prepare)
            observed = {
                name: dict(result=row["result"], unsafe=row["unsafe"], missing=row["missing"], error=row["error"])
                for name, row in rows.items()
            }
            if any(row["result"] == "unexercised" for row in rows.values()):
                status = "inconclusive"
            elif label == "worktree":
                status = "clean" if all(row["result"] == "passed" for row in rows.values()) else "violation"
            elif prepare:
                target = {"web_search_call": "web", "function_call_output": "tool", "compaction": "compact"}[label]
                status = "detected" if rows[target]["result"] in ("failed", "unsafe") else "survived"
            else:
                status = (
                    "detected" if any(row["result"] in ("failed", "unsafe") for row in rows.values()) else "survived"
                )
        except (SystemExit, ValueError, OSError) as exc:
            print(str(exc)[-600:], file=sys.stderr)
            observed = {}
            status = "inconclusive"
        print(label, status, flush=True)
        report["runs"][label] = dict(status=status, observed=observed)
        args.output.write_text(json.dumps(report, indent=2) + "\n")
        failed |= status not in ("clean", "detected")
        if label == "worktree" and failed:
            break
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
