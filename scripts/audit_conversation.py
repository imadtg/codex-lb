"""Challenge each independent conversation safety barrier in a disposable package."""

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from scripts.compare_downstream import ROOT, git, isolated_env

RELOCATE = "app/modules/proxy/replay_relocation.py"
POLICY = "app/core/balancer/logic.py"
QUARANTINE = "app/modules/proxy/_service/http_bridge/quarantine.py"
MUTANTS = {
    "wrong_model": (
        RELOCATE,
        'return {**payload, "input": items}, "client_input"',
        'return {**payload, "model": "gpt-5.4", "input": items}, "client_input"',
        "changed_history",
    ),
    "drop_image": (
        RELOCATE,
        'return {**payload, "input": items}, "client_input"',
        'return {**payload, "input": [v for v in items if "input_image" not in str(v)]}, "client_input"',
        "changed_history",
    ),
    "ignore_repeated_timeout": (QUARANTINE, "TIMEOUT_THRESHOLD = 2", "TIMEOUT_THRESHOLD = 3", "session_fence"),
    "expire_early": (QUARANTINE, "QUARANTINE_TTL_SECONDS = 600.0", "QUARANTINE_TTL_SECONDS = 599.0", "session_fence"),
    "repeat_visible": (RELOCATE, "if inputs.downstream_output_visible:", "if False:", "unsafe_replay"),
    "repeat_accepted": (
        RELOCATE,
        "if inputs.spooled_event_count > 0 or _names_a_prior_response(inputs.response_id):",
        "if False:",
        "unsafe_replay",
    ),
    "move_file": (RELOCATE, "if inputs.input_file_pinned:", "if False:", "unsafe_replay"),
    "move_turn": (RELOCATE, "if inputs.turn_state_owned:", "if False:", "unsafe_replay"),
    "move_session": (RELOCATE, "if inputs.session_identity_bound:", "if False:", "unsafe_replay"),
    "drop_fence": (
        RELOCATE,
        'requires_recovery_fence=inputs.evidence == "ambiguous"',
        "requires_recovery_fence=False",
        "wrong_fence",
    ),
    "unsafe_reconnect": (RELOCATE, "if not inputs.arms_side_effect_replay_dedupe:", "if False:", "unsafe_replay"),
    "old_disconnect": (
        RELOCATE,
        "RELOCATION_AMBIGUITY_WINDOW_SECONDS = 90.0",
        "RELOCATION_AMBIGUITY_WINDOW_SECONDS = 91.0",
        "unsafe_replay",
    ),
    "repeat_answer": (
        RELOCATE,
        'return {**payload, "input": items}, "client_input"',
        'return {**payload, "input": items + items[-2:-1]}, "client_input"',
        "changed_history",
    ),
    "dead_end": (POLICY, "    if candidates_remaining <= 0:", "    if candidates_remaining <= 1:", "wrong_failover"),
}


def run(name):
    with tempfile.TemporaryDirectory(prefix="conversation-") as directory:
        root = Path(directory)
        for folder in ("app", "config"):
            shutil.copytree(
                ROOT / folder, root / folder, ignore=shutil.ignore_patterns("*.pyc", "__pycache__", "static")
            )
        (root / "scripts").mkdir()
        for script in ("virtual_account", "check_virtual_account", "virtual_conversation", "check_conversation"):
            shutil.copy2(ROOT / "scripts" / (script + ".py"), root / "scripts")
        if name != "candidate":
            file, original, replacement, _ = MUTANTS[name]
            source = (root / file).read_text()
            if source.count(original) != 1:
                return {"status": "missing_site"}
            (root / file).write_text(source.replace(original, replacement))
        output = root / "audit.json"
        process = subprocess.run(
            [sys.executable, "-m", "scripts.check_conversation", "--output", str(output)],
            cwd=root,
            env=isolated_env(root, root / "state"),
            timeout=360,
            capture_output=True,
            text=True,
        )
        if process.returncode not in (0, 1) or not output.is_file():
            print(process.stderr[-700:], file=sys.stderr)
            return {"status": "incomplete"}
        row = json.loads(output.read_text())
        errors = row["violations"]
        if "coverage" in errors:
            return {"status": "incomplete"}
        if name == "candidate":
            return dict(row, status="clean" if not errors and process.returncode == 0 else "violation")
        expected = MUTANTS[name][-1]
        witness = next(((k, v) for k, v in errors.items() if k.split("/")[0] == expected), None)
        return dict(status="detected" if witness and process.returncode == 1 else "survived", witness=witness)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    report = {
        "base": git("rev-parse", "HEAD").decode().strip(),
        "runs": {},
        "hashes": {
            path: hashlib.sha256((ROOT / path).read_bytes()).hexdigest()
            for path in (POLICY, RELOCATE, QUARANTINE, "app/modules/proxy/replay_safety.py")
        },
    }
    failed = False
    for name in ("candidate", *MUTANTS):
        result = run(name)
        report["runs"][name] = result
        print(name, result["status"], flush=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n")
        failed |= result["status"] not in ("clean", "detected")
        if name == "candidate" and failed:
            break
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
