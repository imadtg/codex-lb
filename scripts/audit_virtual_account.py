"""Run the same finite contract against isolated local trees. No live accounts or network."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

from scripts.compare_downstream import ROOT, git, isolated_env

LOGIC = "app/core/balancer/logic.py"
MUTATIONS = {
    "count_dead_credentials": ("and _credential_eligible(state, current)", "and state.status != AccountStatus.PAUSED"),
    "reject_warning": ("not _known_expired_reauth(state, current)", "state.status != AccountStatus.REAUTH_REQUIRED"),
    "admit_revoked": ("return deactivation_reason in ROUTING_BLOCKED_REAUTH_REASONS", "return False"),
    "expiry_off_by_one": ("state.access_token_expires_at <= current", "state.access_token_expires_at < current"),
    "latest_pool_reset": ("int(min(reset_candidates))", "int(max(reset_candidates))"),
    "first_window_reset": ("return max(candidates)", "return min(candidates)"),
    "trust_unmeasured": (
        "return any(value is not None and float(value) >= 100.0 for value in usage_values)",
        "return True",
    ),
    "ignore_cooldown": ("if state.cooldown_until and current < state.cooldown_until:", "if False:"),
    "miss_reset_boundary": (
        "if state.reset_at and current >= state.reset_at:",
        "if state.reset_at and current > state.reset_at:",
    ),
}


def mutate(source: str, name: str) -> str:
    old, new = MUTATIONS[name]
    if source.count(old) != (2 if name == "miss_reset_boundary" else 1):
        raise ValueError(f"mutation site changed for {name}")
    return source.replace(old, new)


def run(ref: str | None, mutation: str | None, seeds: int, length: int, first: int) -> dict:
    with tempfile.TemporaryDirectory(prefix="pool-model-") as tmp:
        root = Path(tmp)
        if ref:
            with tarfile.open(fileobj=io.BytesIO(git("archive", ref, "app", "config"))) as archive:
                archive.extractall(root, filter="data")
        else:
            for name in ("app", "config"):
                shutil.copytree(
                    ROOT / name, root / name, ignore=shutil.ignore_patterns("*.pyc", "__pycache__", "static")
                )
        (root / "scripts").mkdir()
        for name in ("virtual_account.py", "check_virtual_account.py"):
            shutil.copy2(ROOT / "scripts" / name, root / "scripts" / name)
        logic = root / LOGIC
        if mutation:
            logic.write_text(mutate(logic.read_text(), mutation))
        env = isolated_env(root, root / "state")
        result = subprocess.run(
            [sys.executable, "-m", "scripts.check_virtual_account", str(seeds), str(length), str(first)],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            timeout=240,
        )
        if result.returncode:
            print(result.stderr[-1200:], file=sys.stderr)
            raise RuntimeError("adapter failed")
        row = json.loads(result.stdout)
        if row["missing"] or row["states"] != 96**2 or row["edges"] != 96**2 * 30:
            raise RuntimeError("incomplete graph")
        return dict(row, selector_sha256=hashlib.sha256(logic.read_bytes()).hexdigest())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--ref", action="append", default=[], help="local historical build expected to violate the contract"
    )
    parser.add_argument("--mutate", action="store_true")
    parser.add_argument("--first", type=int, default=0)
    parser.add_argument("--seeds", type=int, default=100)
    parser.add_argument("--length", type=int, default=100)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if min(args.seeds, args.length) < 1:
        parser.error("seeds and length must be positive")
    refs = [git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode().strip() for ref in args.ref]
    report = {"base": git("rev-parse", "HEAD").decode().strip(), "runs": {}}
    problems = False
    for label in ["candidate", *refs, *(MUTATIONS if args.mutate else [])]:
        try:
            row = run(
                label if label in refs else None,
                label if label in MUTATIONS else None,
                args.seeds,
                args.length,
                args.first,
            )
            status = "violation" if row["violations"] else "clean"
            if label != "candidate":
                status = "detected" if row["violations"] else "survived"
        except (ValueError, RuntimeError, subprocess.SubprocessError, OSError) as exc:
            row = {"error": str(exc)}
            status = "inconclusive"
        problems |= status not in ("clean", "detected")
        report["runs"][label] = dict(row, status=status)
        print(label, status, list(row.get("violations", {})), flush=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n")
        if label == "candidate" and problems:
            break
    return int(problems)


if __name__ == "__main__":
    sys.exit(main())
