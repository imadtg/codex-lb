"""Run the same local tests against the working tree and a local upstream commit."""

from __future__ import annotations

import argparse
import io
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BRIDGE = "tests/integration/test_http_responses_bridge.py::"
RETRY = "tests/integration/test_proxy_transient_retry.py::"
LAB = "tests/integration/test_continuity_lab.py"
TESTS = (
    LAB,
    BRIDGE + "test_local_compaction_after_bridge_bypass",
    BRIDGE + "test_native_bridge_quota_handoff_before_acceptance_only",
    RETRY + "test_stream_previsible_429_does_not_replay_unanchored_delta_owner_state",
    RETRY + "test_stream_previsible_429_does_not_replay_malformed_scheduled_heartbeat",
    "tests/integration/test_downstream_continuity.py",
    "tests/integration/test_http_bridge_invalid_encrypted_content.py",
    "tests/unit/test_http_bridge_event_batcher_backlog.py::test_paced_events_wait_for_explicit_drain_before_deadline",
)


def git(*args: str) -> bytes:
    return subprocess.check_output(["git", *args], cwd=ROOT)


def isolated_env(root: Path, state: Path) -> dict[str, str]:
    state.mkdir(exist_ok=True)
    db = f"sqlite+aiosqlite:///{state}/test.db"
    env = {
        "PATH": os.defpath,
        "HOME": str(state),
        "TMPDIR": str(state),
        "PYTHONPATH": str(root),
        "PYTHONDONTWRITEBYTECODE": "1",
        "CODEX_LB_DATABASE_URL": db,
        "CODEX_LB_TEST_DATABASE_URL": db,
        "CODEX_LB_ENCRYPTION_KEY_FILE": str(state / "test.key"),
        "CODEX_LB_DATA_DIR": str(state),
    }
    # Fail before test collection if an editable install shadows the snapshot.
    check = "import app, pathlib; assert pathlib.Path(app.__file__).resolve() == pathlib.Path.cwd() / 'app/__init__.py'"
    subprocess.run([sys.executable, "-c", check], cwd=root, env=env, check=True)
    return env


def run_build_swap(fork: Path, upstream: Path) -> None:
    state = fork.parent / "swap"
    for phase, root in (("seed", upstream), ("recover", fork), ("retry", fork), ("return", upstream)):
        env = isolated_env(root, state)
        env["DOWNSTREAM_SWAP_PHASE"] = phase
        print(f"Build swap {phase} ({root.name})", flush=True)
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "--tb=short",
                "--show-capture=no",
                "--timeout=90",
                "tests/integration/downstream_build_swap.py",
            ],
            cwd=root,
            env=env,
        )
        if result.returncode:
            raise SystemExit(f"Build swap failed at {phase} ({root.name})")


def run_suite(root: Path, *, verbose: bool, lab_only: bool) -> dict[str, str]:
    state = root / "state"
    env = isolated_env(root, state)
    report = state / "report.xml"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "--tb=short",
            "--show-capture=no",
            "--timeout=90",
            f"--junitxml={report}",
            *((LAB,) if lab_only else TESTS),
        ],
        cwd=root,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    if result.returncode not in (0, 1) or not report.exists():
        raise SystemExit(result.stdout)
    outcomes = {}
    for case in ET.parse(report).iter("testcase"):
        name = case.attrib["name"]
        skipped = case.find("skipped")
        if case.find("error") is not None or name in outcomes:
            raise SystemExit(result.stdout)
        if skipped is not None:
            if skipped.get("type") != "pytest.xfail":
                raise SystemExit(result.stdout)
            outcomes[name] = "gap"
        else:
            outcomes[name] = "fail" if case.find("failure") is not None else "pass"
    if not outcomes or (result.returncode and "fail" not in outcomes.values()):
        raise SystemExit(result.stdout)
    if verbose or (result.returncode and root.name == "fork"):
        print(result.stdout)
    return outcomes


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream", default="upstream/main", help="Already fetched Git ref or commit")
    parser.add_argument("--verbose", action="store_true", help="Include both pytest reports")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--lab-only", action="store_true", help="Compare only the generated conversation suite")
    mode.add_argument("--swap-only", action="store_true", help="Only run the cross-build continuity test")
    args = parser.parse_args()
    sha = git("rev-parse", "--verify", "--end-of-options", args.upstream + "^{commit}").decode().strip()
    print(f"Working tree vs {sha}", flush=True)
    with tempfile.TemporaryDirectory(prefix="codex-lb-compare-") as directory:
        fork, upstream = (Path(directory) / name for name in ("fork", "upstream"))
        for root in (fork, upstream):
            root.mkdir()
            shutil.copy2(ROOT / "pyproject.toml", root)
            (root / "scripts").mkdir()
            shutil.copy2(ROOT / "scripts" / "continuity_lab.py", root / "scripts")
            shutil.copytree(ROOT / "tests", root / "tests", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        for name in ("app", "config"):
            shutil.copytree(ROOT / name, fork / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "static"))
        with tarfile.open(fileobj=io.BytesIO(git("archive", sha, "app", "config"))) as archive:
            archive.extractall(upstream, filter="data")
        if not args.lab_only:
            run_build_swap(fork, upstream)
        if args.swap_only:
            return 0
        local = run_suite(fork, verbose=args.verbose, lab_only=args.lab_only)
        reference = run_suite(upstream, verbose=args.verbose, lab_only=args.lab_only)
    if local.keys() != reference.keys():
        raise SystemExit(f"Different cases collected: {local.keys() ^ reference.keys()}")
    print("Fork   Upstream  Case")
    for name in local:
        print(f"{local[name]:6} {reference[name]:9} {name}")
    return int("fail" in local.values() or any(local[k] == "gap" and reference[k] == "pass" for k in local))


if __name__ == "__main__":
    raise SystemExit(main())
