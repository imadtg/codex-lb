"""Challenge real layers in separate disposable interpreters, using a clean paired control first."""

import argparse
import json
from pathlib import Path

from scripts.overnight_continuity import write
from scripts.verify_continuity import CLIENT_ERRORS, ordered_cases, stock


def classify(clean: dict, altered: dict, checks: dict, *, driver: str) -> str:
    if not clean or any(row["status"] != "passed" for row in clean.values()):
        return "invalid_control"
    if set(clean) != set(altered) or "runner" in checks:
        return "incomplete"
    if not any(row.get("branch_reached") for row in altered.values()):
        return "unreached" if all(row["status"] == "passed" for row in altered.values()) else "incomplete"
    key = "packaged" if driver == "packaged" else "route"
    for name, row in altered.items():
        if not row.get("branch_reached"):
            continue
        if (
            row.get("diagnostic") in ("route_status", "missing_terminal", "streamed_quota", "wrong_streamed_reset")
            or row["client"] in CLIENT_ERRORS.values()
        ):
            return "detected"
        if row.get(key) and row[key] != clean[name][key]:
            return "detected"
    return "survived" if all(row["status"] == "passed" for row in altered.values()) else "incomplete"


def run(folder: Path, seed: int, faults: list[str], drivers: list[str]):
    folder.mkdir(parents=True, exist_ok=False)
    cases = ordered_cases([seed])
    results = {}
    for driver in drivers:
        path = folder / f"{driver}-reference.json"
        control = stock(required=cases, report=path, driver=driver)
        clean = json.loads(path.read_text()) if path.exists() and set(control.values()) == {"passed"} else {}
        results[driver] = {}
        for i, fault in enumerate(faults):
            if not clean:
                results[driver][fault] = "invalid_control"
            else:
                path = folder / f"{driver}-{i}.json"
                checks = stock(required=cases, report=path, driver=driver, fault=fault)
                altered = json.loads(path.read_text()) if path.exists() else {}
                results[driver][fault] = classify(clean, altered, checks, driver=driver)
            write(folder / "scores.json", dict(seed=seed, results=results))
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--driver", action="append", choices=("native", "v1", "packaged"), required=True)
    parser.add_argument("branches", nargs="+")
    args = parser.parse_args()
    if len(set(args.driver)) != len(args.driver) or len(set(args.branches)) != len(args.branches):
        parser.error("duplicate case")
    result = run(args.out.resolve(), args.seed, args.branches, args.driver)
    print(result)
    raise SystemExit(int(any(v != "detected" for rows in result.values() for v in rows.values())))
