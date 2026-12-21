"""Run uncached decisions and stream conversions against local, isolated builds."""

from __future__ import annotations

import argparse
import io
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

from scripts.compare_downstream import ROOT, git, isolated_env

# Only score a past failure on its own boundary and matching witness.
CONTROLS = {
    "ba0866d29": ("history", {"lost_compaction"}),
    "0e68a7c5e": ("history", {"stranded/open/text/0", "stranded/find/text/0"}),
    "b638c0102": ("history", {"stranded/gap/text/0"}),
    "fd5d4cb0b": ("history", {"stranded/none/later/0", "stranded/none/text/1"}),
    "9a8642138": ("stream", {"deadline/codex/silent/raised/coded", "class/native/failed/plain"}),
    "175c93301": ("stream", {"identity/visible/missing", "receipt/visible/raised/missing"}),
}
DRIVERS = (
    "virtual_account",
    "check_virtual_account",
    "virtual_conversation",
    "check_conversation",
    "stress_decisions",
    "stress_streams",
)


def score(row, mode, required, steps, exit_code, *, require_activity=False):
    counts = row["counts"]
    failures = row["violations"]
    if exit_code != int(bool(failures)):
        return "inconclusive"
    if mode != "history" and counts.get("streams") != 1800:
        return "inconclusive"
    if mode != "stream" and counts.get("core") != 240:
        return "inconclusive"
    if mode == "all":
        if sum(counts.get(k, 0) for k in ("dispatch", "stop", "quota")) != steps:
            return "inconclusive"
        if failures:
            return "violation"
        if require_activity and not all(counts.get(k) for k in ("dispatch", "stop", "quota", "moves", "continued")):
            return "inconclusive"
        return "clean"
    if not required or not all(failures.get(rule) for rule in required):
        return "survived"
    return "detected"


def run(label, first, seeds, length, controls):
    mode, required = CONTROLS.get(label, ("all", set()))
    with tempfile.TemporaryDirectory(prefix="stress-") as tmp:
        root = Path(tmp)
        if label == "candidate":
            for folder in ("app", "config"):
                shutil.copytree(
                    ROOT / folder, root / folder, ignore=shutil.ignore_patterns("*.pyc", "__pycache__", "static")
                )
        else:
            with tarfile.open(fileobj=io.BytesIO(git("archive", label, "app", "config"))) as archive:
                archive.extractall(root, filter="data")
        (root / "scripts").mkdir()
        for name in DRIVERS:
            shutil.copy2(ROOT / "scripts" / (name + ".py"), root / "scripts")
        output = root / "row.json"
        result = subprocess.run(
            [sys.executable, "-m", "scripts.stress_decisions", str(output), mode, str(first), str(seeds), str(length)],
            cwd=root,
            env=isolated_env(root, root / "state"),
            timeout=900,
            capture_output=True,
            text=True,
        )
        if not output.is_file():
            print(result.stderr[-800:], file=sys.stderr)
            return dict(status="inconclusive")
        row = json.loads(output.read_text())
        row["status"] = score(row, mode, required, seeds * length, result.returncode, require_activity=controls)
        return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--first", type=int, default=0)
    parser.add_argument("--seeds", type=int, default=512)
    parser.add_argument("--length", type=int, default=1024)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--controls", action="store_true")
    args = parser.parse_args()
    if args.first < 0 or min(args.seeds, args.length) < 1:
        parser.error("use a nonnegative first seed and positive seeds and length")
    report: dict = dict(
        base=git("rev-parse", "HEAD").decode().strip(), first=args.first, seeds=args.seeds, length=args.length, runs={}
    )
    failed = False
    for label in ["candidate", *(CONTROLS if args.controls else ())]:
        try:
            row = run(label, args.first, args.seeds, args.length, args.controls)
        except (OSError, subprocess.SubprocessError, tarfile.TarError, ValueError, KeyError) as exc:
            print(str(exc)[-400:], file=sys.stderr)
            row = dict(status="inconclusive")
        report["runs"][label] = row
        args.output.write_text(json.dumps(report, indent=2) + "\n")
        print(label, row["status"], row.get("counts", {}), flush=True)
        failed |= row["status"] not in ("clean", "detected")
        if label == "candidate" and failed:
            break
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
